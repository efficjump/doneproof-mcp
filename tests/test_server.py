import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from doneproof_mcp.models import CriterionInput
from doneproof_mcp.server import _parse_json, create_server
from doneproof_mcp.store import TaskStore


def structured(result: object) -> Any:
    assert isinstance(result, tuple)
    payload = result[1]
    assert isinstance(payload, dict)
    return payload["result"] if set(payload) == {"result"} else payload


@pytest.mark.asyncio
async def test_complete_server_workflow(tmp_path: Path, project: Path) -> None:
    store = TaskStore(tmp_path / "server-state")
    server = create_server(store=store)
    task = structured(
        await server.call_tool(
            "create_task",
            {"name": "Proof", "objective": "Verify behavior", "project_root": str(project)},
        )
    )
    task_id = task["task_id"]
    assert structured(await server.call_tool("list_tasks", {}))[0]["task_id"] == task_id
    proposal = structured(await server.call_tool("derive_criteria", {"task_id": task_id}))
    assert proposal["source"] == "sampling-unavailable"
    criteria = structured(
        await server.call_tool(
            "set_criteria",
            {
                "task_id": task_id,
                "criteria": [
                    {
                        "statement": "Command and file are verified.",
                        "required": True,
                        "required_evidence_kinds": ["command", "file"],
                        "minimum_passes": 2,
                    }
                ],
            },
        )
    )
    criterion_id = criteria[0]["criterion_id"]
    profile = structured(await server.call_tool("discover_verifiers", {"task_id": task_id}))
    verify = next(item for item in profile["candidates"] if item["argv"] == ["make", "verify"])
    planned = structured(
        await server.call_tool(
            "prepare_verification",
            {
                "task_id": task_id,
                "verifier_id": verify["verifier_id"],
                "criterion_ids": [criterion_id],
            },
        )
    )
    command = structured(
        await server.call_tool(
            "execute_verification",
            {
                "task_id": task_id,
                "plan_id": planned["plan"]["plan_id"],
                "approval_token": planned["approval_token"],
                "allow_workspace_write": True,
            },
        )
    )
    assert command["evidence"]["result"] == "pass"
    digest = hashlib.sha256((project / "result.txt").read_bytes()).hexdigest()
    file_evidence = structured(
        await server.call_tool(
            "record_file_evidence",
            {
                "task_id": task_id,
                "criterion_ids": [criterion_id],
                "relative_path": "result.txt",
                "expected_sha256": digest,
            },
        )
    )
    assert file_evidence["result"] == "pass"
    assessment = structured(await server.call_tool("assess_completion", {"task_id": task_id}))
    report = structured(await server.call_tool("build_proof_report", {"task_id": task_id}))
    snapshot = structured(await server.call_tool("get_task", {"task_id": task_id}))
    resource = await server.read_resource(f"doneproof://task/{task_id}")

    assert assessment["complete"] is True
    assert Path(report["report_path"]).is_file()
    assert len(snapshot["evidence"]) == 2
    assert task_id in resource[0].content


@pytest.mark.asyncio
async def test_attestation_and_unknown_file(tmp_path: Path, project: Path) -> None:
    store = TaskStore(tmp_path / "attestation-state")
    task = store.create("Attested", "Review UI", str(project))
    store.set_criteria(
        task.task_id,
        [CriterionInput(statement="UI is reviewed", required_evidence_kinds=["screenshot"])],
    )
    server = create_server(store=store)
    unknown = structured(
        await server.call_tool(
            "record_file_evidence",
            {
                "task_id": task.task_id,
                "criterion_ids": ["criterion-1"],
                "relative_path": "result.txt",
            },
        )
    )
    assert unknown["result"] == "unknown"
    attested = structured(
        await server.call_tool(
            "record_attestation",
            {
                "task_id": task.task_id,
                "criterion_ids": ["criterion-1"],
                "kind": "screenshot",
                "result": "pass",
                "summary": "Human reviewed screenshot",
            },
        )
    )
    assert attested["provenance"] == "attested"
    assert (
        structured(await server.call_tool("assess_completion", {"task_id": task.task_id}))[
            "complete"
        ]
        is True
    )


@pytest.mark.asyncio
async def test_criteria_sampling_success(tmp_path: Path, project: Path) -> None:
    store = TaskStore(tmp_path / "sampling-state")
    task = store.create("Sampling", "Observable behavior", str(project))
    server = create_server(store=store)
    tool = server._tool_manager.get_tool("derive_criteria")
    assert tool is not None

    class Session:
        async def create_message(self, **_: Any) -> Any:
            return SimpleNamespace(
                content=SimpleNamespace(
                    type="text",
                    text=(
                        '{"criteria":[{"statement":"Works","required":true,'
                        '"required_evidence_kinds":["command"],"minimum_passes":1}]}'
                    ),
                )
            )

    result = await tool.run(
        {"task_id": task.task_id},
        context=SimpleNamespace(session=Session()),  # type: ignore[arg-type]
        convert_result=False,
    )
    assert result["source"] == "host-sampling"
    assert result["payload"]["criteria"][0]["statement"] == "Works"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('{"a":1}', {"a": 1}),
        ('```json\n{"b":2}\n```', {"b": 2}),
        ('prefix {"c":3} suffix', {"c": 3}),
    ],
)
def test_parse_json(value: str, expected: dict[str, int]) -> None:
    assert _parse_json(value) == expected


@pytest.mark.parametrize("value", ["[]", "none"])
def test_parse_json_rejects(value: str) -> None:
    with pytest.raises(ValueError):
        _parse_json(value)
