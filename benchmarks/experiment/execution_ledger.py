"""후보의 차단·시작·종료를 한 파일에 남기는 실행 원장입니다."""

import fcntl
import json
import os
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import TextIO

__all__ = ["AlreadyConsumedError", "ExecutionEntry", "ExecutionLedger", "ExecutionStatus"]


class AlreadyConsumedError(RuntimeError):
    """같은 bundle hash의 holdout을 이미 예약했습니다."""


class ExecutionStatus(StrEnum):
    BLOCKED = "blocked"
    RESERVED = "reserved"
    STARTED = "started"
    FINISHED = "finished"
    FAILED = "failed"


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


@dataclass(frozen=True, slots=True)
class ExecutionLedger:
    path: Path

    def append(self, entry: ExecutionEntry) -> None:
        """한 시도의 상태를 append-only JSONL로 남깁니다."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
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
