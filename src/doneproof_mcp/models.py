"""Versioned DoneProof contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class TaskRecord(BaseModel):
    schema_version: int = 1
    task_id: str
    name: str
    objective: str
    project_root: str
    created_at: str
    updated_at: str


class CriterionInput(BaseModel):
    statement: str = Field(min_length=1, description="Observable acceptance condition.")
    required: bool = Field(default=True, description="Whether this criterion blocks completion.")
    required_evidence_kinds: list[str] = Field(
        default_factory=lambda: ["command"],
        description="Evidence kinds that must each have fresh passing evidence.",
    )
    minimum_passes: int = Field(default=1, ge=1, le=20)
    rationale: str | None = None

    @field_validator("required_evidence_kinds")
    @classmethod
    def validate_kinds(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().lower() for item in value if item.strip()})
        if not normalized:
            raise ValueError("required_evidence_kinds cannot be empty")
        return normalized


class Criterion(CriterionInput):
    criterion_id: str


class CandidateVerifier(BaseModel):
    verifier_id: str
    argv: list[str]
    source: str
    relative_cwd: str = "."
    purpose: str
    workspace_write_likely: bool = True


class VerifierProfile(BaseModel):
    schema_version: int = 1
    task_id: str
    discovered_at: str
    candidates: list[CandidateVerifier]
    warnings: list[str] = Field(default_factory=list)


class Fingerprint(BaseModel):
    value: str
    file_count: int
    content_bytes: int
    truncated: bool


class VerificationPlan(BaseModel):
    schema_version: int = 1
    plan_id: str
    task_id: str
    verifier_id: str
    criterion_ids: list[str]
    argv: list[str]
    relative_cwd: str
    expected_exit_codes: list[int]
    timeout_seconds: float
    workspace_write: bool
    created_at: str
    token_salt: str
    token_hash: str
    consumed_at: str | None = None


class EvidenceRecord(BaseModel):
    schema_version: int = 1
    evidence_id: str
    task_id: str
    criterion_ids: list[str]
    kind: str
    provenance: Literal["observed", "attested"]
    result: Literal["pass", "fail", "unknown"]
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    workspace_fingerprint: str
    observed_at: str
    previous_hash: str
    record_hash: str


class CriterionAssessment(BaseModel):
    criterion_id: str
    statement: str
    required: bool
    status: Literal["satisfied", "failed", "insufficient"]
    fresh_evidence_ids: list[str]
    stale_evidence_ids: list[str]
    missing_evidence_kinds: list[str]
    reason: str


class CompletionAssessment(BaseModel):
    task_id: str
    complete: bool
    ledger_valid: bool
    current_fingerprint: Fingerprint
    criteria: list[CriterionAssessment]
    blocking_criterion_ids: list[str]
