"""Atomic task persistence."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar
from uuid import uuid4

from pydantic import BaseModel

from doneproof_mcp.models import (
    Criterion,
    CriterionInput,
    TaskRecord,
    VerificationPlan,
    VerifierProfile,
)
from doneproof_mcp.security import redact, validate_root

T = TypeVar("T", bound=BaseModel)
_ID = re.compile(r"[a-z0-9-]{1,100}")


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class TaskStore:
    def __init__(self, state_dir: Path | None = None) -> None:
        configured = os.getenv("DONEPROOF_STATE_DIR")
        self.state_dir = (state_dir or Path(configured or ".doneproof")).expanduser().resolve()
        self.tasks_dir = self.state_dir / "tasks"
        self.tasks_dir.mkdir(parents=True, exist_ok=True)

    def create(self, name: str, objective: str, project_root: str) -> TaskRecord:
        if not name.strip() or not objective.strip():
            raise ValueError("name and objective cannot be empty")
        root = validate_root(project_root)
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:36] or "task"
        now = utc_now()
        task = TaskRecord(
            task_id=f"{slug}-{uuid4().hex[:12]}",
            name=name.strip(),
            objective=redact(objective.strip())[0],
            project_root=str(root),
            created_at=now,
            updated_at=now,
        )
        directory = self.task_dir(task.task_id, create=True)
        for child in ("evidence", "plans", "proposals", "reports"):
            (directory / child).mkdir(exist_ok=True)
        self.write_model(directory / "task.json", task)
        return task

    def task_dir(self, task_id: str, *, create: bool = False) -> Path:
        if not _ID.fullmatch(task_id):
            raise ValueError("invalid identifier")
        path = self.tasks_dir / task_id
        if create:
            path.mkdir(parents=True, exist_ok=False)
        elif not path.is_dir():
            raise KeyError(f"unknown task: {task_id}")
        return path

    def get(self, task_id: str) -> TaskRecord:
        return self.read_model(self.task_dir(task_id) / "task.json", TaskRecord)

    def list_tasks(self) -> list[TaskRecord]:
        return [
            self.read_model(path, TaskRecord) for path in sorted(self.tasks_dir.glob("*/task.json"))
        ]

    def set_criteria(self, task_id: str, inputs: list[CriterionInput]) -> list[Criterion]:
        if not inputs:
            raise ValueError("at least one criterion is required")
        criteria = [
            Criterion(criterion_id=f"criterion-{index + 1}", **item.model_dump())
            for index, item in enumerate(inputs)
        ]
        self.atomic_json(
            self.task_dir(task_id) / "criteria.json",
            [item.model_dump(mode="json") for item in criteria],
        )
        self.touch(task_id)
        return criteria

    def get_criteria(self, task_id: str) -> list[Criterion]:
        path = self.task_dir(task_id) / "criteria.json"
        if not path.is_file():
            return []
        return [Criterion.model_validate(item) for item in json.loads(path.read_text())]

    def save_profile(self, profile: VerifierProfile) -> None:
        self.write_model(self.task_dir(profile.task_id) / "profile.json", profile)
        self.touch(profile.task_id)

    def get_profile(self, task_id: str) -> VerifierProfile:
        path = self.task_dir(task_id) / "profile.json"
        if not path.is_file():
            raise KeyError("verifiers have not been discovered")
        return self.read_model(path, VerifierProfile)

    def save_plan(self, plan: VerificationPlan) -> None:
        self.write_model(self.task_dir(plan.task_id) / "plans" / f"{plan.plan_id}.json", plan)
        self.touch(plan.task_id)

    def get_plan(self, task_id: str, plan_id: str) -> VerificationPlan:
        if not _ID.fullmatch(plan_id):
            raise ValueError("invalid identifier")
        path = self.task_dir(task_id) / "plans" / f"{plan_id}.json"
        if not path.is_file():
            raise KeyError(f"unknown plan: {plan_id}")
        return self.read_model(path, VerificationPlan)

    def touch(self, task_id: str) -> None:
        task = self.get(task_id)
        task.updated_at = utc_now()
        self.write_model(self.task_dir(task_id) / "task.json", task)

    @staticmethod
    def read_model(path: Path, model: type[T]) -> T:
        return model.model_validate_json(path.read_text(encoding="utf-8"))

    @staticmethod
    def write_model(path: Path, model: BaseModel) -> None:
        TaskStore.atomic_json(path, model.model_dump(mode="json"))

    @staticmethod
    def atomic_json(path: Path, payload: object) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
