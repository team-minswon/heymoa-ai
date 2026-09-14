"""판정 결과를 실행 폴더에 남깁니다.

**판정을 못 한 단위도 한 줄입니다.** 등급이 비고 무엇이 터졌는지 적습니다. 빼면 결측이 분모에서
조용히 사라집니다. 보고서는 이 파일만 읽고 판정자를 다시 부르지 않습니다.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

__all__ = ["GradeLog", "GradeRecord"]

_FILE = "grades.jsonl"


@dataclass(frozen=True, slots=True)
class GradeRecord:
    """판정 단위 하나입니다."""

    condition: str
    case_id: str
    unit_id: str
    rubric: str
    grade: int | None
    """판정을 못 했으면 해당 없음입니다."""

    fix_tag: str | None
    reason: str
    """판정 이유이거나, 판정을 못 했으면 무엇이 터졌는지입니다."""


class GradeLog:
    """실행 폴더의 `grades.jsonl` 입니다."""

    def __init__(self, folder: Path) -> None:
        self._path = folder / _FILE

    def reset(self) -> None:
        """새로 채점합니다. 앞 채점을 이어 붙이면 판정자가 바뀐 줄이 섞입니다."""
        self._path.write_text("", encoding="utf-8")

    def append(self, record: GradeRecord) -> None:
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(record), ensure_ascii=False, sort_keys=True) + "\n")

    def read(self) -> tuple[GradeRecord, ...]:
        if not self._path.is_file():
            return ()
        lines = self._path.read_text(encoding="utf-8").splitlines()
        return tuple(GradeRecord(**json.loads(line)) for line in lines if line.strip())
