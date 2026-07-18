from pathlib import Path
from shutil import copytree

import pytest

from doneproof_mcp.discovery import VerifierDiscovery
from doneproof_mcp.models import CriterionInput, TaskRecord, VerifierProfile
from doneproof_mcp.store import TaskStore


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    source = Path(__file__).parent / "fixtures" / "sample_project"
    target = tmp_path / "project"
    copytree(source, target)
    monkeypatch.setenv("DONEPROOF_ALLOWED_ROOTS", str(tmp_path))
    return target


@pytest.fixture
def store(tmp_path: Path) -> TaskStore:
    return TaskStore(tmp_path / "state")


@pytest.fixture
def task(store: TaskStore, project: Path) -> TaskRecord:
    task = store.create("Feature", "Implement token=secret behavior", str(project))
    store.set_criteria(
        task.task_id,
        [
            CriterionInput(
                statement="The verifier succeeds.",
                required_evidence_kinds=["command"],
            )
        ],
    )
    return task


@pytest.fixture
def profile(store: TaskStore, task: TaskRecord, project: Path) -> VerifierProfile:
    profile = VerifierDiscovery().discover(task.task_id, project)
    store.save_profile(profile)
    return profile
