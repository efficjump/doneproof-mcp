import pytest

from doneproof_mcp.fingerprint import WorkspaceFingerprint
from doneproof_mcp.ledger import EvidenceLedger
from doneproof_mcp.models import TaskRecord, VerifierProfile
from doneproof_mcp.runner import VerificationRunner
from doneproof_mcp.store import TaskStore


def verifier(profile: VerifierProfile, argv: list[str]) -> str:
    return next(item.verifier_id for item in profile.candidates if item.argv == argv)


@pytest.mark.asyncio
async def test_runner_records_observed_evidence(
    store: TaskStore, task: TaskRecord, profile: VerifierProfile
) -> None:
    ledger = EvidenceLedger(store)
    runner = VerificationRunner(store, ledger, WorkspaceFingerprint())
    planned = runner.prepare(
        task.task_id,
        verifier(profile, ["make", "verify"]),
        ["criterion-1"],
    )
    with pytest.raises(PermissionError, match="workspace"):
        await runner.execute(task.task_id, planned["plan"]["plan_id"], planned["approval_token"])
    result = await runner.execute(
        task.task_id,
        planned["plan"]["plan_id"],
        planned["approval_token"],
        allow_workspace_write=True,
    )
    assert result["evidence"]["result"] == "pass"
    assert ledger.verify(task.task_id)
    with pytest.raises(PermissionError, match="consumed"):
        await runner.execute(
            task.task_id,
            planned["plan"]["plan_id"],
            planned["approval_token"],
            allow_workspace_write=True,
        )


@pytest.mark.asyncio
async def test_runner_failure_timeout_and_guards(
    store: TaskStore, task: TaskRecord, profile: VerifierProfile
) -> None:
    runner = VerificationRunner(store, EvidenceLedger(store), WorkspaceFingerprint())
    failure = runner.prepare(
        task.task_id,
        verifier(profile, ["make", "fail"]),
        ["criterion-1"],
    )
    with pytest.raises(PermissionError, match="invalid approval"):
        await runner.execute(task.task_id, failure["plan"]["plan_id"], "wrong")
    failed = await runner.execute(
        task.task_id,
        failure["plan"]["plan_id"],
        failure["approval_token"],
        allow_workspace_write=True,
    )
    assert failed["evidence"]["result"] == "fail"
    assert "hidden" not in failed["evidence"]["details"]["stdout"]

    slow = runner.prepare(
        task.task_id,
        verifier(profile, ["make", "slow"]),
        ["criterion-1"],
        timeout_seconds=0.1,
    )
    timed = await runner.execute(
        task.task_id,
        slow["plan"]["plan_id"],
        slow["approval_token"],
        allow_workspace_write=True,
    )
    assert timed["evidence"]["details"]["timed_out"] is True
    assert timed["evidence"]["details"]["elapsed_ms"] < 1000


def test_prepare_validates_policy(
    store: TaskStore, task: TaskRecord, profile: VerifierProfile
) -> None:
    runner = VerificationRunner(store, EvidenceLedger(store), WorkspaceFingerprint())
    with pytest.raises(KeyError, match="unknown verifier"):
        runner.prepare(task.task_id, "missing", ["criterion-1"])
    with pytest.raises(ValueError, match="criterion"):
        runner.prepare(task.task_id, profile.candidates[0].verifier_id, ["missing"])
    with pytest.raises(ValueError, match="timeout"):
        runner.prepare(
            task.task_id, profile.candidates[0].verifier_id, ["criterion-1"], timeout_seconds=0
        )
