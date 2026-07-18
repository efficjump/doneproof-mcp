"""Deterministic completion assessment."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from doneproof_mcp.fingerprint import WorkspaceFingerprint
from doneproof_mcp.ledger import EvidenceLedger
from doneproof_mcp.models import (
    CompletionAssessment,
    CriterionAssessment,
)
from doneproof_mcp.store import TaskStore


class CompletionAssessor:
    def __init__(
        self,
        store: TaskStore,
        ledger: EvidenceLedger,
        fingerprints: WorkspaceFingerprint,
    ) -> None:
        self.store = store
        self.ledger = ledger
        self.fingerprints = fingerprints

    def assess(self, task_id: str) -> CompletionAssessment:
        task = self.store.get(task_id)
        current = self.fingerprints.calculate(Path(task.project_root))
        ledger_valid = self.ledger.verify(task_id)
        evidence = self.ledger.list(task_id)
        assessments: list[CriterionAssessment] = []
        for criterion in self.store.get_criteria(task_id):
            related = [item for item in evidence if criterion.criterion_id in item.criterion_ids]
            fresh = [item for item in related if item.workspace_fingerprint == current.value]
            stale = [item for item in related if item.workspace_fingerprint != current.value]
            passing = [item for item in fresh if item.result == "pass"]
            failed = [item for item in fresh if item.result == "fail"]
            passing_kinds = {item.kind for item in passing}
            missing = sorted(set(criterion.required_evidence_kinds) - passing_kinds)
            status: Literal["satisfied", "failed", "insufficient"]
            if not ledger_valid:
                status, reason = "insufficient", "Evidence ledger integrity check failed."
            elif failed:
                status, reason = "failed", "Fresh failing evidence exists."
            elif not missing and len(passing) >= criterion.minimum_passes:
                status, reason = "satisfied", "Fresh evidence meets the declared policy."
            else:
                status, reason = "insufficient", "Fresh passing evidence does not meet the policy."
            assessments.append(
                CriterionAssessment(
                    criterion_id=criterion.criterion_id,
                    statement=criterion.statement,
                    required=criterion.required,
                    status=status,
                    fresh_evidence_ids=[item.evidence_id for item in fresh],
                    stale_evidence_ids=[item.evidence_id for item in stale],
                    missing_evidence_kinds=missing,
                    reason=reason,
                )
            )
        blocking = [
            item.criterion_id
            for item in assessments
            if item.required and item.status != "satisfied"
        ]
        return CompletionAssessment(
            task_id=task_id,
            complete=bool(assessments) and ledger_valid and not blocking,
            ledger_valid=ledger_valid,
            current_fingerprint=current,
            criteria=assessments,
            blocking_criterion_ids=blocking,
        )
