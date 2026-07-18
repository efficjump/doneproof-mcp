import json
from pathlib import Path

from doneproof_mcp.assessment import CompletionAssessor
from doneproof_mcp.fingerprint import WorkspaceFingerprint
from doneproof_mcp.ledger import EvidenceLedger
from doneproof_mcp.models import TaskRecord
from doneproof_mcp.store import TaskStore


def append_command(store: TaskStore, task: TaskRecord, result: str = "pass"):
    ledger = EvidenceLedger(store)
    fingerprint = WorkspaceFingerprint().calculate(Path(task.project_root))
    return ledger.append(
        task.task_id,
        ["criterion-1"],
        kind="command",
        provenance="observed",
        result=result,
        summary="token=hidden result",
        details={"Authorization": "Bearer abcdefghijklmnop"},
        workspace_fingerprint=fingerprint.value,
    )


def test_hash_chain_and_completion(store: TaskStore, task: TaskRecord) -> None:
    evidence = append_command(store, task)
    second = append_command(store, task)
    ledger = EvidenceLedger(store)
    evidence_dir = store.task_dir(task.task_id) / "evidence"
    (evidence_dir / f"{evidence.evidence_id}.json").rename(evidence_dir / "z-first.json")
    (evidence_dir / f"{second.evidence_id}.json").rename(evidence_dir / "a-second.json")
    assessment = CompletionAssessor(store, ledger, WorkspaceFingerprint()).assess(task.task_id)
    assert ledger.verify(task.task_id) is True
    assert evidence.previous_hash == "GENESIS"
    assert [item.evidence_id for item in ledger.list(task.task_id)] == [
        evidence.evidence_id,
        second.evidence_id,
    ]
    assert "hidden" not in evidence.summary
    assert assessment.complete is True
    assert assessment.criteria[0].status == "satisfied"


def test_failing_and_stale_evidence(store: TaskStore, task: TaskRecord) -> None:
    append_command(store, task, "fail")
    assessor = CompletionAssessor(store, EvidenceLedger(store), WorkspaceFingerprint())
    failed = assessor.assess(task.task_id)
    assert failed.complete is False
    assert failed.criteria[0].status == "failed"

    (Path(task.project_root) / "result.txt").write_text("new revision")
    stale = assessor.assess(task.task_id)
    assert stale.criteria[0].status == "insufficient"
    assert stale.criteria[0].stale_evidence_ids


def test_ledger_detects_tampering(store: TaskStore, task: TaskRecord) -> None:
    evidence = append_command(store, task)
    path = store.task_dir(task.task_id) / "evidence" / f"{evidence.evidence_id}.json"
    payload = json.loads(path.read_text())
    payload["summary"] = "tampered"
    path.write_text(json.dumps(payload))
    ledger = EvidenceLedger(store)
    assessment = CompletionAssessor(store, ledger, WorkspaceFingerprint()).assess(task.task_id)
    assert ledger.verify(task.task_id) is False
    assert assessment.complete is False
    assert "integrity" in assessment.criteria[0].reason
    try:
        append_command(store, task)
    except ValueError as exc:
        assert "invalid evidence ledger" in str(exc)
    else:
        raise AssertionError("tampered ledgers must reject new evidence")
