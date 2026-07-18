"""Append-only, hash-linked evidence ledger."""

from __future__ import annotations

import builtins
import hashlib
import hmac
import json
from typing import Any, Literal
from uuid import uuid4

from doneproof_mcp.models import EvidenceRecord
from doneproof_mcp.security import redact
from doneproof_mcp.store import TaskStore, utc_now


class EvidenceLedger:
    def __init__(self, store: TaskStore) -> None:
        self.store = store

    def append(
        self,
        task_id: str,
        criterion_ids: list[str],
        *,
        kind: str,
        provenance: Literal["observed", "attested"],
        result: Literal["pass", "fail", "unknown"],
        summary: str,
        details: dict[str, Any],
        workspace_fingerprint: str,
    ) -> EvidenceRecord:
        criteria = {item.criterion_id for item in self.store.get_criteria(task_id)}
        if not criterion_ids or not set(criterion_ids).issubset(criteria):
            raise ValueError("evidence criterion_ids must reference active criteria")
        if self._read_all(task_id) and not self.verify(task_id):
            raise ValueError("cannot append to an invalid evidence ledger")
        records = self.list(task_id)
        previous = records[-1].record_hash if records else "GENESIS"
        payload = {
            "schema_version": 1,
            "evidence_id": f"evidence-{uuid4().hex[:16]}",
            "task_id": task_id,
            "criterion_ids": sorted(set(criterion_ids)),
            "kind": kind.strip().lower(),
            "provenance": provenance,
            "result": result,
            "summary": redact(summary.strip())[0],
            "details": self._redact_details(details),
            "workspace_fingerprint": workspace_fingerprint,
            "observed_at": utc_now(),
            "previous_hash": previous,
        }
        record_hash = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        record = EvidenceRecord(**payload, record_hash=record_hash)
        path = self.store.task_dir(task_id) / "evidence" / f"{record.evidence_id}.json"
        self.store.write_model(path, record)
        self.store.touch(task_id)
        return record

    def list(self, task_id: str) -> list[EvidenceRecord]:
        records = self._read_all(task_id)
        ordered, remaining = self._order_chain(records)
        return ordered + sorted(remaining, key=lambda item: item.evidence_id)

    def _read_all(self, task_id: str) -> builtins.list[EvidenceRecord]:
        directory = self.store.task_dir(task_id) / "evidence"
        return [
            self.store.read_model(path, EvidenceRecord) for path in sorted(directory.glob("*.json"))
        ]

    @staticmethod
    def _order_chain(
        records: builtins.list[EvidenceRecord],
    ) -> tuple[builtins.list[EvidenceRecord], builtins.list[EvidenceRecord]]:
        """Reconstruct insertion order from the hash chain, not random UUID filenames."""

        ordered: builtins.list[EvidenceRecord] = []
        remaining: builtins.list[EvidenceRecord] = builtins.list(records)
        previous = "GENESIS"
        while remaining:
            candidates = [item for item in remaining if item.previous_hash == previous]
            if len(candidates) != 1:
                break
            current = candidates[0]
            ordered.append(current)
            remaining.remove(current)
            previous = current.record_hash
        return ordered, remaining

    def verify(self, task_id: str) -> bool:
        records = self._read_all(task_id)
        ordered, remaining = self._order_chain(records)
        if remaining or len(ordered) != len(records):
            return False
        previous = "GENESIS"
        for record in ordered:
            payload = record.model_dump(mode="json")
            record_hash = payload.pop("record_hash")
            if payload["previous_hash"] != previous:
                return False
            actual = hashlib.sha256(
                json.dumps(
                    payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode()
            ).hexdigest()
            if not hmac.compare_digest(actual, record_hash):
                return False
            previous = record_hash
        return True

    @staticmethod
    def _redact_details(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {
                str(item_key): EvidenceLedger._redact_details(item_value, str(item_key))
                for item_key, item_value in value.items()
            }
        if isinstance(value, list):
            return [EvidenceLedger._redact_details(item, key) for item in value]
        if isinstance(value, str):
            return redact(value)[0]
        return value
