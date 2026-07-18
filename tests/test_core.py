import json
from pathlib import Path

import pytest

from doneproof_mcp.fingerprint import WorkspaceFingerprint
from doneproof_mcp.models import CriterionInput
from doneproof_mcp.security import redact, resolve_file, validate_root
from doneproof_mcp.store import TaskStore


def test_security_boundaries(project: Path, tmp_path: Path) -> None:
    assert validate_root(str(project)) == project.resolve()
    with pytest.raises(ValueError, match="outside"):
        validate_root(str(tmp_path.parent))
    assert resolve_file(project, "result.txt").is_file()
    with pytest.raises(ValueError, match="escapes"):
        resolve_file(project, "../outside")
    safe, count = redact("token=secret Bearer abcdefghijklmnop")
    assert "secret" not in safe and "abcdefghijklmnop" not in safe
    assert count == 2


def test_task_store_and_criteria(store: TaskStore, project: Path) -> None:
    task = store.create("Task", "password=hidden objective", str(project))
    criteria = store.set_criteria(
        task.task_id,
        [
            CriterionInput(
                statement="Works",
                required_evidence_kinds=[" File ", "command", "file"],
                minimum_passes=2,
            )
        ],
    )
    assert "hidden" not in task.objective
    assert criteria[0].required_evidence_kinds == ["command", "file"]
    assert store.get_criteria(task.task_id) == criteria
    assert store.list_tasks() == [store.get(task.task_id)]
    with pytest.raises(ValueError, match="criterion"):
        store.set_criteria(task.task_id, [])


def test_fingerprint_changes_with_content(project: Path) -> None:
    calculator = WorkspaceFingerprint()
    before = calculator.calculate(project)
    (project / "result.txt").write_text("changed")
    after = calculator.calculate(project)
    assert before.value != after.value
    assert before.file_count >= 3


def test_fingerprint_truncates(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DONEPROOF_MAX_FINGERPRINT_BYTES", "1")
    result = WorkspaceFingerprint().calculate(project)
    assert result.truncated is True
    assert result.content_bytes == 1


def test_store_rejects_invalid(store: TaskStore, project: Path) -> None:
    with pytest.raises(ValueError, match="empty"):
        store.create("", "objective", str(project))
    with pytest.raises(ValueError, match="identifier"):
        store.get("../escape")
    with pytest.raises(KeyError, match="unknown"):
        store.get("missing-task")
    assert json.loads(json.dumps(store.list_tasks())) == []
