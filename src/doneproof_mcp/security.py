"""Path validation and model-facing text redaction."""

from __future__ import annotations

import os
import re
from pathlib import Path

_SECRET = re.compile(r"(?i)(\b(?:password|passwd|secret|token|api[_-]?key)\b\s*[:=]\s*)([^\s,;]+)")
_AUTH = re.compile(r"(?i)\b(?:bearer|basic)\s+[a-z0-9._~+/=-]{8,}")


def validate_root(value: str) -> Path:
    root = Path(value).expanduser().resolve(strict=True)
    configured = os.getenv("DONEPROOF_ALLOWED_ROOTS")
    candidates = configured.split(os.pathsep) if configured else [str(Path.cwd())]
    allowed = [Path(item).expanduser().resolve() for item in candidates if item]
    if not root.is_dir():
        raise ValueError("project_root must be a directory")
    if not any(root == item or root.is_relative_to(item) for item in allowed):
        raise ValueError("project_root is outside DONEPROOF_ALLOWED_ROOTS")
    return root


def resolve_file(root: Path, relative_path: str) -> Path:
    raw = root / relative_path
    if raw.is_symlink():
        raise ValueError("symlink evidence is not allowed")
    path = raw.resolve(strict=False)
    if not path.is_relative_to(root):
        raise ValueError("evidence path escapes project_root")
    if not path.is_file():
        raise ValueError("evidence path must be a regular file")
    return path


def redact(value: str) -> tuple[str, int]:
    value, auth_count = _AUTH.subn("[REDACTED_AUTH]", value)
    value, secret_count = _SECRET.subn(lambda match: f"{match.group(1)}[REDACTED]", value)
    return value, auth_count + secret_count
