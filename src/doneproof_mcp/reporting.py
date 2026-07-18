"""Human-readable proof reports."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from doneproof_mcp.assessment import CompletionAssessor
from doneproof_mcp.ledger import EvidenceLedger
from doneproof_mcp.store import TaskStore


def build_report(
    task_id: str,
    store: TaskStore,
    ledger: EvidenceLedger,
    assessor: CompletionAssessor,
) -> tuple[str, Path]:
    task = store.get(task_id)
    assessment = assessor.assess(task_id)
    evidence = ledger.list(task_id)
    lines = [
        f"# DoneProof: {task.name}",
        "",
        f"- Task: `{task.task_id}`",
        f"- Generated: `{datetime.now(UTC).isoformat()}`",
        f"- Complete: `{assessment.complete}`",
        f"- Ledger valid: `{assessment.ledger_valid}`",
        f"- Workspace fingerprint: `{assessment.current_fingerprint.value}`",
        "",
        "## Objective",
        "",
        task.objective,
        "",
        "## Acceptance matrix",
        "",
        "| Criterion | Required | Status | Fresh evidence | Stale evidence | Missing kinds |",
        "|---|---:|---|---:|---:|---|",
    ]
    for assessment_item in assessment.criteria:
        lines.append(
            f"| {assessment_item.statement} | {assessment_item.required} | "
            f"{assessment_item.status} | {len(assessment_item.fresh_evidence_ids)} | "
            f"{len(assessment_item.stale_evidence_ids)} | "
            f"{', '.join(assessment_item.missing_evidence_kinds) or '-'} |"
        )
    lines.extend(["", "## Evidence ledger", ""])
    for evidence_item in evidence:
        lines.extend(
            [
                f"### `{evidence_item.evidence_id}` · {evidence_item.result}",
                "",
                f"- Kind: `{evidence_item.kind}`",
                f"- Provenance: `{evidence_item.provenance}`",
                f"- Criteria: `{', '.join(evidence_item.criterion_ids)}`",
                f"- Fingerprint: `{evidence_item.workspace_fingerprint}`",
                f"- Record hash: `{evidence_item.record_hash}`",
                "",
                evidence_item.summary,
                "",
            ]
        )
    markdown = "\n".join(lines)
    report_dir = store.task_dir(task_id) / "reports"
    path = report_dir / f"proof-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}.md"
    path.write_text(markdown, encoding="utf-8")
    return markdown, path
