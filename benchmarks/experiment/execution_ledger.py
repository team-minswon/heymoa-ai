"""후보의 차단·시작·종료를 한 파일에 남기는 실행 원장입니다."""

import json
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

__all__ = ["ExecutionEntry", "ExecutionLedger", "ExecutionStatus"]


class ExecutionStatus(StrEnum):
    BLOCKED = "blocked"
    STARTED = "started"
    FINISHED = "finished"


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
            handle.write(json.dumps(asdict(entry), ensure_ascii=False, sort_keys=True) + "\n")

    def entries(self, candidate_bundle: str, bundle_hash: str) -> tuple[ExecutionEntry, ...]:
        """현재 후보 hash의 이력만 읽습니다."""
        if not self.path.is_file():
            return ()
        return tuple(
            entry
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
            and (entry := ExecutionEntry(**json.loads(line))).candidate_bundle == candidate_bundle
            and entry.bundle_hash == bundle_hash
        )
