"""Turn a model's proposed patch into a unified diff that applies to the snapshot."""

from __future__ import annotations

import re

from app.agent.fixers import unified_diff
from app.sandbox.verifier import PatchError, apply_unified_diff


def normalize_model_patch(patch: str, files: dict[str, str]) -> tuple[str, str]:
    """Return (unified diff, format). Raise PatchError when the patch cannot be applied."""
    text = patch
    stripped = patch.strip().splitlines()
    fenced = False
    if len(stripped) >= 2 and stripped[0].startswith(chr(96) * 3) and stripped[-1].strip() == chr(96) * 3:
        text = "\n".join(stripped[1:-1]) + "\n"
        fenced = True

    lines = text.strip().splitlines()
    if lines and (
        lines[0].strip() == "*** Begin Patch"
        or lines[0].startswith("*** Update File:")
        or lines[0].startswith("*** Add File:")
    ):
        converted = _convert_begin_patch(lines, files)
        fmt = "begin_patch"
    else:
        converted = text
        fmt = "fenced_unified_diff" if fenced else "unified_diff"

    applied = apply_unified_diff(files, converted)
    if not converted.strip() or all(applied.get(path) == files.get(path) for path in applied if applied.get(path) is not None):
        raise PatchError("patch does not change any file")
    return converted, fmt


def _check_path(path: str) -> None:
    if not path or path.startswith("/") or ".." in path.split("/") or "\\" in path:
        raise PatchError(f"unsafe path {path}")


def _convert_begin_patch(lines: list[str], files: dict[str, str]) -> str:
    if lines and lines[0].strip() == "*** Begin Patch":
        if len(lines) < 2 or lines[-1].strip() != "*** End Patch":
            raise PatchError("patch is missing *** End Patch")
        lines = lines[1:-1]

    sections: list[dict] = []
    for line in lines:
        marker = re.match(r"^\*\*\* (Update|Add) File:\s*(.*?)\s*$", line)
        if marker:
            path = marker.group(2)
            _check_path(path)
            sections.append({"kind": marker.group(1), "path": path, "lines": []})
            continue
        if line.startswith("*** Delete File:") or line.startswith("*** Move to:"):
            raise PatchError("deleting or moving a file is outside the fix scope")
        if line.strip() == "*** End of File":
            if not sections:
                raise PatchError("patch has no file headers")
            sections[-1]["lines"].append(line.strip())
            continue
        if not sections:
            if not line.strip():
                continue
            raise PatchError("patch has no file headers")
        sections[-1]["lines"].append(line)

    if not sections:
        raise PatchError("patch has no file headers")

    updated = dict(files)
    for section in sections:
        path = section["path"]
        body_lines: list[str] = section["lines"]
        if section["kind"] == "add":
            if path in updated:
                raise PatchError(f"cannot add existing file {path}")
            added: list[str] = []
            for line in body_lines:
                if not line.startswith("+"):
                    raise PatchError("malformed added file content")
                added.append(line[1:])
            updated[path] = "\n".join(added) + "\n" if added else ""
            continue
        if path not in updated:
            raise PatchError(f"{path} is not in the workspace")
        updated[path] = _apply_update(updated[path], body_lines)

    diffs: list[str] = []
    for path in dict.fromkeys(section["path"] for section in sections):
        diff = unified_diff(path, files.get(path, ""), updated[path])
        if diff:
            diffs.append(diff)
    return "".join(diffs)


def _apply_update(original: str, lines: list[str]) -> str:
    hunks: list[dict] = []
    current: dict | None = None
    for line in lines:
        if line.startswith("@@"):
            anchor = line[2:].strip()
            if re.match(r"^-\d", anchor):
                anchor = ""
            current = {"anchor": anchor, "old": [], "new": [], "eof": False}
            hunks.append(current)
            continue
        if line == "*** End of File":
            if current is None:
                raise PatchError("malformed hunk line")
            current["eof"] = True
            continue
        if current is None:
            current = {"anchor": "", "old": [], "new": [], "eof": False}
            hunks.append(current)
        if line.startswith("+"):
            current["new"].append(line[1:])
        elif line.startswith("-"):
            current["old"].append(line[1:])
        elif line.startswith(" "):
            current["old"].append(line[1:])
            current["new"].append(line[1:])
        elif line == "":
            current["old"].append("")
            current["new"].append("")
        else:
            raise PatchError("malformed hunk line")

    if not hunks:
        raise PatchError("patch has no hunks")

    body = original.splitlines()
    output: list[str] = []
    cursor = 0
    for hunk in hunks:
        old: list[str] = hunk["old"]
        new: list[str] = hunk["new"]
        if not old and not new:
            continue
        start = cursor
        anchor = hunk["anchor"]
        anchor_index = None
        if anchor:
            for index in range(cursor, len(body)):
                if body[index].strip() == anchor:
                    anchor_index = index
                    break
            if anchor_index is not None:
                start = anchor_index

        if not old:
            if anchor_index is not None and not hunk["eof"]:
                found = anchor_index + 1
            else:
                found = len(body)
        else:
            found = _find(body, old, start, hunk["eof"])
            if found is None and start != cursor:
                found = _find(body, old, cursor, hunk["eof"])
        if found is None:
            raise PatchError("hunk context did not match the file")
        output.extend(body[cursor:found])
        output.extend(new)
        cursor = found + len(old)

    output.extend(body[cursor:])
    return "\n".join(output) + "\n" if output else ""


def _find(body: list[str], chunk: list[str], start: int, eof: bool) -> int | None:
    last = len(body) - len(chunk)
    if eof:
        return last if last >= start and body[last:] == chunk else None
    for index in range(start, last + 1):
        if body[index : index + len(chunk)] == chunk:
            return index
    return None
