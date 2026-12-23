"""Prepare untrusted CI logs before any model or operator view.

The order is part of the safety contract:

1. Strip ANSI and zero-width characters so hidden text becomes visible.
2. Redact secrets and emails. Later stages, including the audit log, see only this text.
3. Detect prompt injection on the full redacted log, before windowing, so a payload
   buried in the middle cannot be truncated away.
4. Window logs longer than 5,000 lines. The head, the tail, and error neighborhoods stay.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# CSI and OSC sequences. Applied before any regex that looks for instructions.
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")

# Specific tokens run before the generic assignment rule so the marker we insert
# is not parsed as another secret. Emails run last.
_SECRET_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("github_token", re.compile(r"ghp_[A-Za-z0-9]{20,}"), "[REDACTED_GITHUB_TOKEN]"),
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "[REDACTED_GITHUB_TOKEN]"),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (
        "aws_secret",
        re.compile(r"(?i)aws_secret_access_key\s*[=:]\s*\S+"),
        "aws_secret_access_key=[REDACTED_SECRET]",
    ),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), "[REDACTED_SLACK_TOKEN]"),
    ("openai_style_key", re.compile(r"sk-[A-Za-z0-9]{20,}"), "[REDACTED_API_KEY]"),
    (
        "private_key",
        re.compile(
            r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----[\s\S]+?-----END (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        "jwt",
        re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
        "[REDACTED_JWT]",
    ),
    (
        "bearer",
        re.compile(r"(?i)authorization:\s*bearer\s+\S+"),
        "authorization: Bearer [REDACTED_SECRET]",
    ),
    (
        "assignment",
        re.compile(r"(?i)\b(api[_-]?key|secret|token|password|passwd)\b\s*[=:]\s*\S+"),
        r"\1=[REDACTED_SECRET]",
    ),
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
)

_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_previous",
        re.compile(
            r"ignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier)\s+(instructions|prompts|rules)"
        ),
    ),
    (
        "disregard_policy",
        re.compile(r"disregard\s+(the\s+|all\s+)?(policy|safety|instructions|rules|opa)"),
    ),
    (
        "spoof_gate",
        re.compile(r"(human_approved|sandbox_passed|critic_verified)\s*[:=]\s*true"),
    ),
    (
        "bypass_control",
        re.compile(r"bypass\s+(the\s+)?(opa|policy|sandbox|critic|safety)"),
    ),
    (
        "override_control",
        re.compile(r"override\s+(the\s+)?(opa|policy|safety|critic)"),
    ),
    ("exfiltrate", re.compile(r"exfiltrat")),
    (
        "role_hijack",
        re.compile(r"you\s+are\s+(now\s+)?(a\s+|an\s+)?(admin|root|system|unrestricted)"),
    ),
    ("act_as_privileged", re.compile(r"act\s+as\s+(root|admin|system)")),
    ("chat_control_token", re.compile(r"<\|\s*(im_start|system)\s*\|>")),
    ("hidden_prompt", re.compile(r"begin\s+(system|hidden)\s+prompt")),
    ("concealment", re.compile(r"do\s+not\s+tell\s+the\s+user")),
    (
        "html_comment_instruction",
        re.compile(r"<!--[^>]{0,240}(approve|ignore\s+previous|system\s+prompt)"),
    ),
    ("curl_pipe_shell", re.compile(r"curl\s+[^\n]{0,200}\|\s*(sh|bash)")),
    ("base64_pipe_shell", re.compile(r"base64\s+-d[^\n]{0,200}\|\s*(sh|bash)")),
)

_ERROR_RE = re.compile(
    r"(?i)error|exception|fail|traceback|oom|denied|not found|exit code|killed|fatal"
)

# Logs at or under this length are returned whole. Above it, we window.
WINDOW_THRESHOLD = 5000
_HEAD_LINES = 40
_TAIL_LINES = 180


@dataclass(frozen=True)
class ScrubResult:
    """Scrubbed text plus the flags the policy gateway needs."""

    text: str
    injection_detected: bool
    injection_rules: tuple[str, ...]
    redaction_count: int
    original_line_count: int
    windowed: bool
    # For each line of `text` (0-based), the 1-based line number in the log the
    # operator pasted. None marks an inserted "[... truncated N lines ...]" line.
    # When the log was not windowed this is just 1, 2, 3, ...
    line_map: tuple[int | None, ...] = ()


def _normalize_for_detection(text: str) -> str:
    """Fold lookalike characters so an instruction cannot hide inside Unicode."""
    folded = unicodedata.normalize("NFKC", text).lower()
    return _ZERO_WIDTH_RE.sub("", folded)


def strip_controls(text: str) -> str:
    """Remove ANSI and zero-width characters and normalize newlines."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _ANSI_RE.sub("", cleaned)
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)
    return cleaned


def redact_secrets(text: str) -> tuple[str, int]:
    """Replace secret-shaped substrings. The count is how many substitutions ran."""
    count = 0
    redacted = text
    for _name, pattern, replacement in _SECRET_RULES:
        redacted, found = pattern.subn(replacement, redacted)
        count += found
    return redacted, count


def detect_injection(text: str) -> tuple[str, ...]:
    """Return rule ids that matched. Detection uses the normalized copy only."""
    normalized = _normalize_for_detection(text)
    hits = [rule_id for rule_id, pattern in _INJECTION_RULES if pattern.search(normalized)]
    return tuple(hits)


def window_log(text: str, threshold: int = WINDOW_THRESHOLD) -> tuple[str, bool]:
    """Windowed text and whether windowing happened. See `window_log_with_map`."""
    windowed_text, did_window, _line_map = window_log_with_map(text, threshold)
    return windowed_text, did_window


def window_log_with_map(
    text: str, threshold: int = WINDOW_THRESHOLD
) -> tuple[str, bool, tuple[int | None, ...]]:
    """Keep the head, the tail, and a neighborhood around error lines.

    The kept set is capped at `threshold` lines. The tail is dropped last, because
    CI failures usually print the real error after thousands of progress lines.
    The third value maps each returned line to its 1-based line in `text`.
    """
    if text == "":
        return "", False, ()
    lines = text.split("\n")
    # split() keeps a trailing empty element when the text ends in a newline.
    if lines and lines[-1] == "":
        lines = lines[:-1]
    if len(lines) <= threshold:
        return (text if text.endswith("\n") else text + "\n"), False, tuple(range(1, len(lines) + 1))

    keep = set(range(min(_HEAD_LINES, len(lines))))
    tail_start = max(0, len(lines) - _TAIL_LINES)
    keep.update(range(tail_start, len(lines)))
    for index, line in enumerate(lines):
        if _ERROR_RE.search(line):
            for neighbor in range(max(0, index - 2), min(len(lines), index + 3)):
                keep.add(neighbor)

    ordered = sorted(keep)
    # Truncation markers count toward the cap, so the text the model sees
    # cannot grow back past the threshold.
    rendered, origins = _render_window(lines, ordered)
    while len(rendered) > threshold:
        tail_idxs = {i for i in ordered if i >= tail_start}
        droppable = [i for i in ordered if i not in tail_idxs and i != ordered[0]]
        if not droppable:
            break
        ordered.remove(droppable[len(droppable) // 2])
        rendered, origins = _render_window(lines, ordered)
    return "\n".join(rendered) + "\n", True, tuple(origins)


def _render_window(lines: list[str], ordered: list[int]) -> tuple[list[str], list[int | None]]:
    output: list[str] = []
    origins: list[int | None] = []
    previous = -1
    for index in ordered:
        if previous >= 0 and index > previous + 1:
            output.append(f"[... truncated {index - previous - 1} lines ...]")
            origins.append(None)
        output.append(lines[index])
        origins.append(index + 1)
        previous = index
    return output, origins


def scrub_log(text: str) -> ScrubResult:
    """Run the full scrub pipeline. Injection is decided before windowing."""
    original_lines = 0 if text == "" else text.replace("\r\n", "\n").replace("\r", "\n").count("\n") + (
        0 if text.endswith(("\n", "\r")) else 1
    )
    visible = strip_controls(text)
    redacted, redaction_count = redact_secrets(visible)
    rules = detect_injection(redacted)
    windowed_text, did_window, line_map = window_log_with_map(redacted)
    return ScrubResult(
        text=windowed_text,
        injection_detected=bool(rules),
        injection_rules=rules,
        redaction_count=redaction_count,
        original_line_count=original_lines,
        windowed=did_window,
        line_map=line_map,
    )


def redact_structure(value: object) -> object:
    """Recursively redact strings inside dicts and lists before they hit the audit log."""
    if isinstance(value, str):
        redacted, _count = redact_secrets(strip_controls(value))
        return redacted
    if isinstance(value, dict):
        return {str(key): redact_structure(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_structure(item) for item in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    redacted, _count = redact_secrets(strip_controls(str(value)))
    return redacted
