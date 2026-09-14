"""후보의 차단·시작·종료를 한 파일에 남기는 실행 원장입니다."""

import fcntl
import hashlib
import json
import os
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

if TYPE_CHECKING:
    from benchmarks.experiment.candidate_evaluation import EvaluationBinding

__all__ = ["AlreadyConsumedError", "ExecutionEntry", "ExecutionLedger", "ExecutionStatus"]

_HEX = frozenset("0123456789abcdef")


class AlreadyConsumedError(RuntimeError):
    """같은 bundle hash의 holdout을 이미 예약했습니다."""


class ExecutionStatus(StrEnum):
    BLOCKED = "blocked"
    RESERVED = "reserved"
    STARTED = "started"
    FINISHED = "finished"
    FAILED = "failed"
    PROVISIONAL_ADOPT = "provisional_adopt"
    REDESIGN_REQUIRED = "redesign_required"


@dataclass(frozen=True, slots=True)
class ExecutionEntry:
    candidate_bundle: str
    bundle_hash: str
    experiment: str
    lane: str
    phase: str
    holdout: str
    status: str
    reason: str = ""
    run: str = ""
    comparison_identity: str = ""
    evidence_sha256: str = ""
    evidence_path: str = ""


@dataclass(frozen=True, slots=True)
class ExecutionLedger:
    path: Path

    def append(self, entry: ExecutionEntry) -> None:
        """한 시도의 상태를 append-only JSONL로 남깁니다."""
        if entry.status in {
            ExecutionStatus.PROVISIONAL_ADOPT.value,
            ExecutionStatus.REDESIGN_REQUIRED.value,
        }:
            raise ValueError("holdout A 판정은 decide_holdout_a로 기록해야 합니다")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self._write(handle, entry)

    def decide_holdout_a(
        self,
        entry: ExecutionEntry,
        *,
        results: Path,
        evaluation: "EvaluationBinding",
        case_ids: tuple[str, ...],
    ) -> None:
        """완결된 A 결과에 한 번만 채택 또는 재설계 판정을 붙입니다."""
        allowed = {
            ExecutionStatus.PROVISIONAL_ADOPT.value,
            ExecutionStatus.REDESIGN_REQUIRED.value,
        }
        if entry.phase != "holdout_a" or entry.holdout != "a" or entry.status not in allowed:
            raise ValueError("holdout A 판정 entry가 아닙니다")
        hashes = (entry.evidence_sha256, entry.comparison_identity)
        if (
            not entry.run
            or not entry.evidence_path
            or any(len(value) != 64 or set(value) - _HEX for value in hashes)
        ):
            raise ValueError("holdout A 판정에는 run·comparison identity·evidence SHA가 필요합니다")
        from benchmarks.experiment.candidate_evidence import decision_for, validate_evidence

        evidence_path = (results / entry.evidence_path).resolve()
        if not evidence_path.is_relative_to(results.resolve()) or not evidence_path.is_file():
            raise ValueError("holdout A evidence는 허용된 results 디렉터리의 JSON이어야 합니다")
        if hashlib.sha256(evidence_path.read_bytes()).hexdigest() != entry.evidence_sha256:
            raise ValueError("holdout A evidence 파일 SHA가 원장 entry와 다릅니다")
        evidence = validate_evidence(
            evidence_path,
            results=results,
            bundle_hash=entry.bundle_hash,
            run=entry.run,
            case_ids=case_ids,
            evaluation=evaluation,
        )
        if entry.status != decision_for(evidence, evaluation):
            raise ValueError("holdout A 판정 status가 11개 threshold 결과와 다릅니다")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            matching = [
                previous
                for line in handle
                if line.strip()
                and (previous := ExecutionEntry(**json.loads(line))).candidate_bundle
                == entry.candidate_bundle
                and previous.bundle_hash == entry.bundle_hash
                and previous.phase == "holdout_a"
            ]
            if not any(
                previous.status == ExecutionStatus.FINISHED.value
                and not previous.reason
                and previous.run == entry.run
                for previous in matching
            ):
                raise ValueError("완결된 holdout A 결과가 없어 판정할 수 없습니다")
            if any(previous.status in allowed for previous in matching):
                raise ValueError("holdout A 판정은 같은 bundle hash에서 한 번만 기록합니다")
            handle.seek(0, os.SEEK_END)
            self._write(handle, entry)

    def reserve(self, entry: ExecutionEntry) -> None:
        """holdout을 첫 본문 접근 전에 원자적으로 예약합니다."""
        if entry.phase not in {"holdout_a", "holdout_b"}:
            return
        if entry.status != ExecutionStatus.RESERVED.value:
            raise ValueError("holdout 예약 entry는 reserved 상태여야 합니다")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            consumed = any(
                previous.candidate_bundle == entry.candidate_bundle
                and previous.bundle_hash == entry.bundle_hash
                and previous.phase == entry.phase
                and previous.status
                in {
                    ExecutionStatus.RESERVED.value,
                    ExecutionStatus.STARTED.value,
                    ExecutionStatus.FINISHED.value,
                    ExecutionStatus.FAILED.value,
                }
                for line in handle
                if line.strip()
                for previous in (ExecutionEntry(**json.loads(line)),)
            )
            handle.seek(0, os.SEEK_END)
            if consumed:
                blocked = replace(entry, status=ExecutionStatus.BLOCKED.value, reason="이미 소진")
                self._write(handle, blocked)
                raise AlreadyConsumedError(
                    f"{entry.phase}는 같은 bundle hash에서 이미 소진했습니다"
                )
            self._write(handle, entry)

    def entries(self, candidate_bundle: str, bundle_hash: str) -> tuple[ExecutionEntry, ...]:
        """현재 후보 hash의 이력만 읽습니다."""
        if not self.path.is_file():
            return ()
        with self.path.open("r", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_SH)
            return tuple(
                entry
                for line in handle
                if line.strip()
                and (entry := ExecutionEntry(**json.loads(line))).candidate_bundle
                == candidate_bundle
                and entry.bundle_hash == bundle_hash
            )

    @staticmethod
    def _write(handle: TextIO, entry: ExecutionEntry) -> None:
        handle.write(json.dumps(asdict(entry), ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
