"""Content fingerprinting used to invalidate stale evidence."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from doneproof_mcp.models import Fingerprint


class WorkspaceFingerprint:
    def __init__(self) -> None:
        self.maximum_bytes = int(os.getenv("DONEPROOF_MAX_FINGERPRINT_BYTES", "50000000"))
        self.maximum_files = int(os.getenv("DONEPROOF_MAX_FINGERPRINT_FILES", "20000"))

    def calculate(self, root: Path) -> Fingerprint:
        files = self._files(root)
        digest = hashlib.sha256()
        total = 0
        count = 0
        truncated = False
        for relative in files:
            if count >= self.maximum_files:
                truncated = True
                break
            path = root / relative
            if not path.is_file() or path.is_symlink():
                continue
            data = path.read_bytes()
            remaining = self.maximum_bytes - total
            if remaining <= 0:
                truncated = True
                break
            digest.update(str(relative).encode())
            digest.update(b"\0")
            digest.update(data[:remaining])
            total += min(len(data), remaining)
            count += 1
            if len(data) > remaining:
                truncated = True
                break
        digest.update(f"files={count};bytes={total};truncated={truncated}".encode())
        return Fingerprint(
            value=digest.hexdigest(),
            file_count=count,
            content_bytes=total,
            truncated=truncated,
        )

    def _files(self, root: Path) -> list[Path]:
        git = shutil.which("git")
        if git:
            result = subprocess.run(  # noqa: S603 - absolute executable, fixed arguments
                [git, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                return sorted(
                    Path(item)
                    for item in result.stdout.split("\0")
                    if item and not item.startswith(".doneproof/")
                )
        ignored = {".git", ".doneproof", ".venv", "node_modules", "build", "dist", "target"}
        files: list[Path] = []
        for directory, names, filenames in os.walk(root, followlinks=False):
            names[:] = [name for name in names if name not in ignored]
            base = Path(directory)
            files.extend(
                (base / name).relative_to(root)
                for name in filenames
                if not (base / name).is_symlink()
            )
        return sorted(files)
