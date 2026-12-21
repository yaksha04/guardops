"""Small, explicit file edits. Each function returns a new file body or None.

The diff is produced with difflib so the sandbox applies the same text the
critic inspected. Inputs are normalized to a trailing newline first, which
keeps the hunks free of "No newline at end of file" markers.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FileChange:
    """One allowed edit and the validation command that checks it."""

    path: str
    new_text: str
    summary: str
    validation_command: str


def unified_diff(path: str, old: str, new: str) -> str:
    """Standard unified diff. Empty when the body did not change."""
    old_lines = _normalize(old).splitlines(keepends=True)
    new_lines = _normalize(new).splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )


def _normalize(text: str) -> str:
    if text == "":
        return ""
    return text if text.endswith("\n") else text + "\n"


def workflow_paths(workspace: dict[str, str]) -> list[str]:
    return sorted(
        path
        for path in workspace
        if path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml"))
    )


def manifest_paths(workspace: dict[str, str]) -> list[str]:
    """Kubernetes-looking YAML, skipping GitHub workflow files."""
    return sorted(
        path
        for path in workspace
        if path.endswith((".yml", ".yaml")) and not path.startswith(".github/")
    )


def first_workflow(workspace: dict[str, str]) -> str | None:
    found = workflow_paths(workspace)
    return found[0] if found else None


def insert_after_steps(text: str, block: str) -> str:
    """Insert `block` immediately after the first `steps:` line."""
    lines = text.splitlines(keepends=True)
    addition = block if block.endswith("\n") else block + "\n"
    for index, line in enumerate(lines):
        if line.strip() == "steps:":
            lines.insert(index + 1, addition)
            return "".join(lines)
    return text


def replace_image_tag(dockerfile: str) -> FileChange | None:
    """Swap a known-bad Python tag for python:3.11-slim."""
    match = re.search(r"^FROM\s+(\S+)", dockerfile, re.M)
    if match is None:
        return None
    image = match.group(1)
    if not re.search(r":(?:latest|0\.0\.1|3\.99[\w.-]*|not-a-tag|does-not-exist)$", image):
        return None
    new = dockerfile.replace(f"FROM {image}", "FROM python:3.11-slim", 1)
    return FileChange(
        path="Dockerfile",
        new_text=new,
        summary=f"Replace the unpublished base image {image} with python:3.11-slim.",
        validation_command="file-contains Dockerfile FROM python:3.11-slim",
    )


def replace_alpine_base(dockerfile: str) -> FileChange | None:
    if not re.search(r"^FROM\s+alpine\b", dockerfile, re.M):
        return None
    new = re.sub(r"^FROM\s+alpine[^\n]*", "FROM python:3.11-slim", dockerfile, count=1, flags=re.M)
    return FileChange(
        path="Dockerfile",
        new_text=new,
        summary="Use python:3.11-slim so pip and python exist in the image.",
        validation_command="file-contains Dockerfile FROM python:3.11-slim",
    )


def fix_runs_typo(dockerfile: str) -> FileChange | None:
    if not re.search(r"^RUNS\s", dockerfile, re.M):
        return None
    new = re.sub(r"^RUNS\s", "RUN ", dockerfile, count=1, flags=re.M)
    return FileChange(
        path="Dockerfile",
        new_text=new,
        summary="Replace the unknown Dockerfile instruction RUNS with RUN.",
        validation_command="file-contains Dockerfile RUN",
    )


def retarget_copy(dockerfile: str, workspace: dict[str, str]) -> FileChange | None:
    """Point COPY at the single Python file that actually exists in the snapshot."""
    copies = re.findall(r"^COPY\s+(\S+)\s+\S+", dockerfile, re.M)
    missing = [src for src in copies if src not in workspace and not src.startswith("-")]
    python_files = [path for path in sorted(workspace) if path.endswith(".py")]
    if len(missing) != 1 or len(python_files) != 1 or not missing[0].endswith(".py"):
        return None
    source = missing[0]
    target = python_files[0]
    new = dockerfile.replace(f"COPY {source} ", f"COPY {target} ", 1)
    return FileChange(
        path="Dockerfile",
        new_text=new,
        summary=f"COPY {source} is not in the build context. Copy {target} instead.",
        validation_command=f"file-contains Dockerfile COPY {target}",
    )


_PACKAGE_FOR_IMPORT = {
    "yaml": "pyyaml",
    "PIL": "pillow",
    "sklearn": "scikit-learn",
    "cv2": "opencv-python-headless",
}


def add_requirement(requirements: str, import_name: str) -> FileChange | None:
    package = _PACKAGE_FOR_IMPORT.get(import_name, import_name)
    if re.search(rf"(?im)^{re.escape(package)}(\s|==|>=|~=|$)", requirements):
        return None
    new = _normalize(requirements) + package + "\n"
    return FileChange(
        path="requirements.txt",
        new_text=new,
        summary=f"Add {package} to requirements.txt. The log imports {import_name} and the file does not install it.",
        validation_command=f"file-contains requirements.txt {package}",
    )


def raise_memory_limit(path: str, text: str) -> FileChange | None:
    if not re.search(r"memory:\s*\"?(?:32|64)Mi\"?", text):
        return None
    new = re.sub(r"memory:\s*\"?(?:32|64)Mi\"?", "memory: 256Mi", text, count=1)
    return FileChange(
        path=path,
        new_text=new,
        summary="Raise the container memory limit from a 32/64Mi cap to 256Mi after an OOM kill.",
        validation_command=f"file-contains {path} memory: 256Mi",
    )


def replace_suggested_image(path: str, text: str, bad: str, suggested: str) -> FileChange | None:
    if bad not in text:
        return None
    return FileChange(
        path=path,
        new_text=text.replace(bad, suggested, 1),
        summary=f"Use the image tag the registry suggested ({suggested}).",
        validation_command=f"file-contains {path} {suggested}",
    )


def expand_yaml_tabs(path: str, text: str) -> FileChange | None:
    if "\t" not in text:
        return None
    return FileChange(
        path=path,
        new_text=text.replace("\t", "  "),
        summary=f"Replace tab characters in {path} with spaces so the YAML parser can read it.",
        validation_command=f"yaml-parse {path}",
    )


def add_checkout(path: str, text: str) -> FileChange | None:
    if "actions/checkout" in text or "steps:" not in text:
        return None
    new = insert_after_steps(text, "      - uses: actions/checkout@v4")
    return FileChange(
        path=path,
        new_text=new,
        summary="Add actions/checkout@v4 so the job has a repository to read.",
        validation_command=f"file-contains {path} actions/checkout@v4",
    )


def add_setup_python(path: str, text: str) -> FileChange | None:
    if "actions/setup-python" in text or "steps:" not in text:
        return None
    block = '      - uses: actions/setup-python@v4\n        with:\n          python-version: "3.11"'
    return FileChange(
        path=path,
        new_text=insert_after_steps(text, block),
        summary="Add actions/setup-python@v4. The runner log says python is not installed.",
        validation_command=f"file-contains {path} actions/setup-python@v4",
    )


def bump_known_action(path: str, text: str) -> FileChange | None:
    new = text
    for name in ("actions/checkout", "actions/setup-python", "actions/setup-node"):
        new = re.sub(rf"{re.escape(name)}@v[12]\b", f"{name}@v4", new)
    if new == text:
        return None
    return FileChange(
        path=path,
        new_text=new,
        summary="Pin the unresolved GitHub Action to the v4 major.",
        validation_command=f"file-contains {path} @v4",
    )


def bump_node_version(path: str, text: str) -> FileChange | None:
    if not re.search(r"node-version:\s*[\"']?10[\"']?", text):
        return None
    new = re.sub(r"node-version:\s*[\"']?10[\"']?", 'node-version: "20"', text, count=1)
    return FileChange(
        path=path,
        new_text=new,
        summary='Move the workflow off Node.js 10 to node-version: "20".',
        validation_command=f'file-contains {path} node-version: "20"',
    )
