"""Approved verifier execution that appends observed evidence."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import secrets
import shutil
import signal
import time
from pathlib import Path
from uuid import uuid4

from doneproof_mcp.fingerprint import WorkspaceFingerprint
from doneproof_mcp.ledger import EvidenceLedger
from doneproof_mcp.models import VerificationPlan
from doneproof_mcp.security import redact
from doneproof_mcp.store import TaskStore, utc_now


class VerificationRunner:
    def __init__(
        self,
        store: TaskStore,
        ledger: EvidenceLedger,
        fingerprints: WorkspaceFingerprint,
    ) -> None:
        self.store = store
        self.ledger = ledger
        self.fingerprints = fingerprints
        self.maximum_output = int(os.getenv("DONEPROOF_MAX_OUTPUT_BYTES", "1000000"))

    def prepare(
        self,
        task_id: str,
        verifier_id: str,
        criterion_ids: list[str],
        *,
        expected_exit_codes: list[int] | None = None,
        timeout_seconds: float = 120,
    ) -> dict[str, object]:
        profile = self.store.get_profile(task_id)
        candidate = next(
            (item for item in profile.candidates if item.verifier_id == verifier_id), None
        )
        if candidate is None:
            raise KeyError(f"unknown verifier: {verifier_id}")
        active = {item.criterion_id for item in self.store.get_criteria(task_id)}
        if not criterion_ids or not set(criterion_ids).issubset(active):
            raise ValueError("criterion_ids must reference active criteria")
        if not 0.1 <= timeout_seconds <= 3600:
            raise ValueError("timeout_seconds must be between 0.1 and 3600")
        expected = sorted(set(expected_exit_codes or [0]))
        if any(code < 0 or code > 255 for code in expected):
            raise ValueError("expected exit codes must be between 0 and 255")
        token = secrets.token_urlsafe(24)
        salt = secrets.token_hex(16)
        plan = VerificationPlan(
            plan_id=f"plan-{uuid4().hex[:16]}",
            task_id=task_id,
            verifier_id=verifier_id,
            criterion_ids=sorted(set(criterion_ids)),
            argv=candidate.argv,
            relative_cwd=candidate.relative_cwd,
            expected_exit_codes=expected,
            timeout_seconds=timeout_seconds,
            workspace_write=candidate.workspace_write_likely,
            created_at=utc_now(),
            token_salt=salt,
            token_hash=hashlib.sha256(f"{salt}:{token}".encode()).hexdigest(),
        )
        self.store.save_plan(plan)
        public = plan.model_dump(mode="json")
        public.pop("token_salt")
        public.pop("token_hash")
        return {
            "plan": public,
            "approval_token": token,
            "warning": "Review argv and workspace-write intent; token allows one attempt.",
        }

    async def execute(
        self,
        task_id: str,
        plan_id: str,
        approval_token: str,
        *,
        allow_workspace_write: bool = False,
    ) -> dict[str, object]:
        plan = self.store.get_plan(task_id, plan_id)
        if plan.consumed_at:
            raise PermissionError("approval token has already been consumed")
        supplied = hashlib.sha256(f"{plan.token_salt}:{approval_token}".encode()).hexdigest()
        if not hmac.compare_digest(supplied, plan.token_hash):
            raise PermissionError("invalid approval token")
        if plan.workspace_write and not allow_workspace_write:
            raise PermissionError("plan requires allow_workspace_write=true")
        task = self.store.get(task_id)
        root = Path(task.project_root)
        cwd = (root / plan.relative_cwd).resolve(strict=True)
        if not cwd.is_relative_to(root):
            raise PermissionError("verifier working directory escapes project_root")
        executable = self._executable(cwd, plan.argv[0])
        plan.consumed_at = utc_now()
        self.store.save_plan(plan)
        started = time.perf_counter()
        process = await asyncio.create_subprocess_exec(
            executable,
            *plan.argv[1:],
            cwd=cwd,
            env=self._environment(),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=os.name != "nt",
        )
        assert process.stdout and process.stderr
        out_task = asyncio.create_task(self._read(process.stdout))
        err_task = asyncio.create_task(self._read(process.stderr))
        timed_out = False
        try:
            await asyncio.wait_for(process.wait(), timeout=plan.timeout_seconds)
        except TimeoutError:
            timed_out = True
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
            await process.wait()
        stdout, stdout_truncated = await out_task
        stderr, stderr_truncated = await err_task
        safe_out = redact(stdout.decode(errors="replace"))[0]
        safe_err = redact(stderr.decode(errors="replace"))[0]
        passed = not timed_out and process.returncode in plan.expected_exit_codes
        fingerprint = self.fingerprints.calculate(root)
        evidence = self.ledger.append(
            task_id,
            plan.criterion_ids,
            kind="command",
            provenance="observed",
            result="pass" if passed else "fail",
            summary=f"Verifier {'passed' if passed else 'failed'}: {' '.join(plan.argv)}",
            details={
                "plan_id": plan.plan_id,
                "verifier_id": plan.verifier_id,
                "argv": plan.argv,
                "relative_cwd": plan.relative_cwd,
                "exit_code": process.returncode,
                "expected_exit_codes": plan.expected_exit_codes,
                "timed_out": timed_out,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
                "stdout": safe_out,
                "stderr": safe_err,
                "stdout_truncated": stdout_truncated,
                "stderr_truncated": stderr_truncated,
            },
            workspace_fingerprint=fingerprint.value,
        )
        return {
            "evidence": evidence.model_dump(mode="json"),
            "fingerprint": fingerprint.model_dump(),
        }

    async def _read(self, stream: asyncio.StreamReader) -> tuple[bytes, bool]:
        captured = bytearray()
        truncated = False
        while chunk := await stream.read(64 * 1024):
            remaining = self.maximum_output - len(captured)
            if remaining > 0:
                captured.extend(chunk[:remaining])
            if len(chunk) > remaining:
                truncated = True
        return bytes(captured), truncated

    @staticmethod
    def _executable(cwd: Path, value: str) -> str:
        if value.startswith("./"):
            raw = cwd / value
            if raw.is_symlink():
                raise PermissionError("verifier executable is a symlink")
            resolved = raw.resolve(strict=True)
            if not resolved.is_relative_to(cwd) or not os.access(resolved, os.X_OK):
                raise PermissionError("invalid project verifier executable")
            return str(resolved)
        if "/" in value or "\\" in value:
            raise PermissionError("verifier executable must be a PATH name or project wrapper")
        found = shutil.which(value)
        if found is None:
            raise FileNotFoundError(f"verifier executable not found: {value}")
        return found

    @staticmethod
    def _environment() -> dict[str, str]:
        names = {"HOME", "LANG", "LC_ALL", "PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR"}
        return {name: os.environ[name] for name in sorted(names) if name in os.environ}
