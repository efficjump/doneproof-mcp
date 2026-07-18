"""Dynamic verifier discovery from project manifests."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path

from doneproof_mcp.models import CandidateVerifier, VerifierProfile

_MAKE_TARGET = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*):(?:\s|$)")


class VerifierDiscovery:
    def discover(self, task_id: str, root: Path) -> VerifierProfile:
        candidates: list[CandidateVerifier] = []
        warnings: list[str] = []
        manifests = sorted(
            path
            for path in root.rglob("*")
            if path.is_file()
            and not any(
                part in {".git", ".doneproof", ".venv", "node_modules", "build", "target"}
                for part in path.relative_to(root).parts
            )
            and path.name
            in {
                "package.json",
                "pyproject.toml",
                "Cargo.toml",
                "go.mod",
                "pom.xml",
                "build.gradle",
                "build.gradle.kts",
                "Makefile",
                "makefile",
            }
        )
        for path in manifests:
            relative = path.relative_to(root)
            cwd = str(relative.parent)
            if path.name == "package.json":
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    scripts = payload.get("scripts", {}) if isinstance(payload, dict) else {}
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    warnings.append(f"Could not parse {relative}.")
                    continue
                runner = (
                    "pnpm"
                    if (path.parent / "pnpm-lock.yaml").exists()
                    else ("yarn" if (path.parent / "yarn.lock").exists() else "npm")
                )
                if isinstance(scripts, dict):
                    for name in sorted(scripts):
                        candidates.append(
                            self._candidate([runner, "run", str(name)], relative, cwd)
                        )
            elif path.name == "pyproject.toml":
                try:
                    payload = tomllib.loads(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
                    warnings.append(f"Could not parse {relative}.")
                    continue
                if "pytest" in json.dumps(payload, default=str).lower():
                    candidates.append(self._candidate(["uv", "run", "pytest"], relative, cwd))
            elif path.name in {"Makefile", "makefile"}:
                text = path.read_text(encoding="utf-8", errors="replace")
                for line in text.splitlines():
                    match = _MAKE_TARGET.match(line)
                    if match and not match.group(1).startswith("."):
                        candidates.append(self._candidate(["make", match.group(1)], relative, cwd))
            else:
                commands = {
                    "Cargo.toml": ["cargo", "test"],
                    "go.mod": ["go", "test", "./..."],
                    "pom.xml": ["./mvnw", "test"]
                    if (path.parent / "mvnw").is_file()
                    else ["mvn", "test"],
                    "build.gradle": ["./gradlew", "test"]
                    if (path.parent / "gradlew").is_file()
                    else ["gradle", "test"],
                    "build.gradle.kts": ["./gradlew", "test"]
                    if (path.parent / "gradlew").is_file()
                    else ["gradle", "test"],
                }
                candidates.append(self._candidate(commands[path.name], relative, cwd))
        unique = {tuple([item.relative_cwd, *item.argv]): item for item in candidates}
        return VerifierProfile(
            task_id=task_id,
            discovered_at=datetime.now(UTC).isoformat(),
            candidates=sorted(unique.values(), key=lambda item: (item.relative_cwd, item.argv)),
            warnings=warnings,
        )

    @staticmethod
    def _candidate(argv: list[str], source: Path, cwd: str) -> CandidateVerifier:
        digest = hashlib.sha256(f"{cwd}\0{json.dumps(argv)}".encode()).hexdigest()[:16]
        return CandidateVerifier(
            verifier_id=f"verifier-{digest}",
            argv=argv,
            source=str(source),
            relative_cwd=cwd,
            purpose=f"Run verifier discovered from {source}",
            workspace_write_likely=True,
        )
