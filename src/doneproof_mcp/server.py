"""FastMCP surface for evidence-bound completion proofs."""

from __future__ import annotations

import hashlib
import json
import mimetypes
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.session import ServerSession
from mcp.types import SamplingMessage, TextContent, ToolAnnotations
from pydantic import Field

from doneproof_mcp.assessment import CompletionAssessor
from doneproof_mcp.discovery import VerifierDiscovery
from doneproof_mcp.fingerprint import WorkspaceFingerprint
from doneproof_mcp.ledger import EvidenceLedger
from doneproof_mcp.models import CriterionInput
from doneproof_mcp.reporting import build_report
from doneproof_mcp.runner import VerificationRunner
from doneproof_mcp.security import resolve_file
from doneproof_mcp.store import TaskStore, utc_now

INSTRUCTIONS = """
Treat criteria proposals as drafts until set_criteria activates them. Evidence can be observed or
attested; do not present attestation as automated verification. Completion comes only from
assess_completion. Re-run verifiers whenever the workspace fingerprint makes evidence stale.
""".strip()

TaskId = Annotated[str, Field(min_length=1, description="Identifier returned by create_task.")]
TaskName = Annotated[
    str, Field(min_length=1, description="Human-readable implementation task name.")
]
Objective = Annotated[str, Field(min_length=1, description="Requested behavior and constraints.")]
ProjectRoot = Annotated[str, Field(description="Project directory inside DONEPROOF_ALLOWED_ROOTS.")]
VerifierId = Annotated[str, Field(description="Candidate identifier from discover_verifiers.")]
CriterionIds = Annotated[
    list[str], Field(min_length=1, description="Active criteria this evidence verifies.")
]
ExitCodes = Annotated[list[int] | None, Field(description="Passing exit codes; defaults to zero.")]
Timeout = Annotated[float, Field(ge=0.1, le=3600, description="Verifier timeout in seconds.")]
PlanId = Annotated[str, Field(description="Identifier returned by prepare_verification.")]
Token = Annotated[str, Field(description="One-time approval token from prepare_verification.")]
WriteApproval = Annotated[bool, Field(description="Explicit workspace-write approval.")]
RelativePath = Annotated[str, Field(description="Project-relative regular file evidence path.")]
ExpectedHash = Annotated[
    str | None, Field(description="Expected SHA-256; omission records an unknown observation.")
]
EvidenceKind = Annotated[str, Field(min_length=1, description="Policy evidence kind.")]
EvidenceResult = Annotated[
    Literal["pass", "fail", "unknown"],
    Field(description="Attested or observed outcome; unknown never satisfies a criterion."),
]
CriteriaInput = Annotated[
    list[CriterionInput],
    Field(min_length=1, description="Reviewed acceptance criteria to activate for this task."),
]
EvidenceDetails = Annotated[
    dict[str, Any] | None,
    Field(
        description="Optional structured context; secret-like values are redacted before storage."
    ),
]
Summary = Annotated[str, Field(min_length=1, description="Concise evidence observation.")]


def create_server(
    *, host: str = "127.0.0.1", port: int = 8767, store: TaskStore | None = None
) -> FastMCP:
    task_store = store or TaskStore()
    discovery = VerifierDiscovery()
    fingerprints = WorkspaceFingerprint()
    ledger = EvidenceLedger(task_store)
    runner = VerificationRunner(task_store, ledger, fingerprints)
    assessor = CompletionAssessor(task_store, ledger, fingerprints)
    mcp = FastMCP(
        "DoneProof MCP",
        instructions=INSTRUCTIONS,
        host=host,
        port=port,
        json_response=True,
        stateless_http=True,
    )

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def create_task(
        name: TaskName, objective: Objective, project_root: ProjectRoot
    ) -> dict[str, Any]:
        """Create a bounded task and persist a redacted objective."""

        return task_store.create(name, objective, project_root).model_dump(mode="json")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
    def list_tasks() -> list[dict[str, Any]]:
        """List persisted proof tasks without reading their projects."""

        return [item.model_dump(mode="json") for item in task_store.list_tasks()]

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
    def get_task(task_id: TaskId) -> dict[str, Any]:
        """Return task, active criteria, verifier profile, evidence, and current assessment."""

        task = task_store.get(task_id)
        try:
            profile = task_store.get_profile(task_id).model_dump(mode="json")
        except KeyError:
            profile = None
        return {
            "task": task.model_dump(mode="json"),
            "criteria": [item.model_dump(mode="json") for item in task_store.get_criteria(task_id)],
            "profile": profile,
            "evidence": [item.model_dump(mode="json") for item in ledger.list(task_id)],
            "assessment": assessor.assess(task_id).model_dump(mode="json"),
        }

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    async def derive_criteria(
        task_id: TaskId,
        ctx: Context[ServerSession, None],
    ) -> dict[str, Any]:
        """Ask the host model for observable criteria and persist only a draft proposal."""

        task = task_store.get(task_id)
        source = "host-sampling"
        try:
            response = await ctx.session.create_message(
                messages=[
                    SamplingMessage(
                        role="user",
                        content=TextContent(
                            type="text",
                            text=(
                                "Derive non-overlapping, observable acceptance criteria from this "
                                "objective. Do not claim verification. Return JSON with a criteria "
                                "array; each item needs statement, required, "
                                "required_evidence_kinds, minimum_passes, and rationale.\n"
                                + json.dumps(
                                    {"name": task.name, "objective": task.objective},
                                    ensure_ascii=False,
                                )
                            ),
                        ),
                    )
                ],
                max_tokens=2200,
                temperature=0.1,
                include_context="thisServer",
            )
            content = response.content
            text = content.text if getattr(content, "type", None) == "text" else str(content)
            payload = _parse_json(text)
            validated = [
                CriterionInput.model_validate(item) for item in payload.get("criteria", [])
            ]
            payload["criteria"] = [item.model_dump(mode="json") for item in validated]
        except Exception as exc:
            source = "sampling-unavailable"
            payload = {
                "criteria": [],
                "unknowns": [
                    "No criteria were inferred because host sampling was unavailable.",
                    f"Sampling error type: {type(exc).__name__}",
                ],
            }
        proposal = {
            "proposal_id": f"proposal-{uuid4().hex[:16]}",
            "task_id": task_id,
            "created_at": utc_now(),
            "source": source,
            "payload": payload,
            "activation_required": True,
        }
        task_store.atomic_json(
            task_store.task_dir(task_id) / "proposals" / f"{proposal['proposal_id']}.json",
            proposal,
        )
        return proposal

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def set_criteria(task_id: TaskId, criteria: CriteriaInput) -> list[dict[str, Any]]:
        """Replace active criteria with the user-reviewed statements and evidence policies."""

        return [item.model_dump(mode="json") for item in task_store.set_criteria(task_id, criteria)]

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def discover_verifiers(task_id: TaskId) -> dict[str, Any]:
        """Derive verifier argv and working directories from live project manifests."""

        task = task_store.get(task_id)
        profile = discovery.discover(task_id, Path(task.project_root))
        task_store.save_profile(profile)
        return profile.model_dump(mode="json")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def prepare_verification(
        task_id: TaskId,
        verifier_id: VerifierId,
        criterion_ids: CriterionIds,
        expected_exit_codes: ExitCodes = None,
        timeout_seconds: Timeout = 120,
    ) -> dict[str, object]:
        """Create an evidence-linked verifier plan and a one-time execution token."""

        return runner.prepare(
            task_id,
            verifier_id,
            criterion_ids,
            expected_exit_codes=expected_exit_codes,
            timeout_seconds=timeout_seconds,
        )

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True))
    async def execute_verification(
        task_id: TaskId,
        plan_id: PlanId,
        approval_token: Token,
        allow_workspace_write: WriteApproval = False,
    ) -> dict[str, object]:
        """Consume one token, run the candidate verifier, and append observed command evidence."""

        return await runner.execute(
            task_id,
            plan_id,
            approval_token,
            allow_workspace_write=allow_workspace_write,
        )

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def record_file_evidence(
        task_id: TaskId,
        criterion_ids: CriterionIds,
        relative_path: RelativePath,
        expected_sha256: ExpectedHash = None,
    ) -> dict[str, Any]:
        """Hash a project file; only an explicit expected hash produces observed pass or fail."""

        task = task_store.get(task_id)
        root = Path(task.project_root)
        path = resolve_file(root, relative_path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        result: EvidenceResult = "unknown"
        if expected_sha256:
            result = (
                "pass" if __import__("hmac").compare_digest(digest, expected_sha256) else "fail"
            )
        fingerprint = fingerprints.calculate(root)
        evidence = ledger.append(
            task_id,
            criterion_ids,
            kind="file",
            provenance="observed",
            result=result,
            summary=f"Captured file evidence for {relative_path}.",
            details={
                "relative_path": str(path.relative_to(root)),
                "sha256": digest,
                "expected_sha256": expected_sha256,
                "size_bytes": path.stat().st_size,
                "media_type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
            },
            workspace_fingerprint=fingerprint.value,
        )
        return evidence.model_dump(mode="json")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def record_attestation(
        task_id: TaskId,
        criterion_ids: CriterionIds,
        kind: EvidenceKind,
        result: EvidenceResult,
        summary: Summary,
        details: EvidenceDetails = None,
    ) -> dict[str, Any]:
        """Record a human-reviewed claim, explicitly labelled as attested rather than observed."""

        task = task_store.get(task_id)
        fingerprint = fingerprints.calculate(Path(task.project_root))
        evidence = ledger.append(
            task_id,
            criterion_ids,
            kind=kind,
            provenance="attested",
            result=result,
            summary=summary,
            details=details or {},
            workspace_fingerprint=fingerprint.value,
        )
        return evidence.model_dump(mode="json")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False))
    def assess_completion(task_id: TaskId) -> dict[str, Any]:
        """Compute completion from fresh evidence policies and ledger integrity."""

        return assessor.assess(task_id).model_dump(mode="json")

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def build_proof_report(task_id: TaskId) -> dict[str, Any]:
        """Write a Markdown proof report containing the matrix and hash-linked evidence ledger."""

        markdown, path = build_report(task_id, task_store, ledger, assessor)
        return {"task_id": task_id, "report_path": str(path), "characters": len(markdown)}

    @mcp.resource("doneproof://task/{task_id}", mime_type="application/json")
    def task_resource(task_id: str) -> str:
        return json.dumps(get_task(task_id), ensure_ascii=False, indent=2)

    @mcp.prompt(title="Prove implementation completion")
    def proof_prompt(task_id: str) -> str:
        return (
            f"Build a completion proof for {task_id}. Review and activate observable criteria, "
            "discover verifiers, request execution approval, record evidence, reassess after every "
            "workspace change, and never call the task complete unless assess_completion does."
        )

    return mcp


def _parse_json(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        stripped = "\n".join(lines[1:-1]).strip()
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        start, end = stripped.find("{"), stripped.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("sampling response did not contain JSON") from None
        value = json.loads(stripped[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("sampling response must be an object")
    return value
