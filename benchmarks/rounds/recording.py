"""회차가 남기는 자리입니다.

**실패한 케이스도 한 줄을 남깁니다.** 성공만 적으면 분모가 사라져서, 열 건 중 셋이 터진
회차와 세 건만 돌린 회차가 파일에서 똑같아 보입니다.
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from benchmarks.rounds.definition import Round

__all__ = ["RoundDirectory", "folder_name"]

_RECORDS = "records.jsonl"
_DEFINITION = "definition.yaml"


def folder_name(round_: Round, on: date) -> str:
    """회차 디렉터리 이름입니다.

    ontology 규칙을 잇습니다. 순서는 이름 앞의 번호가 알려주고 날짜는 그 회차가 언제
    돌았는지를 파일 목록에서 바로 보이게 합니다.
    """
    return f"{round_.name}-{on.isoformat()}-{round_.workflow.value}"


@dataclass(frozen=True, slots=True)
class RoundDirectory:
    """회차 하나의 산출이 쌓이는 자리입니다."""

    folder: Path

    def open(self, round_: Round) -> None:
        """정의를 스냅숏으로 남기고 자리를 엽니다.

        정의 파일이 나중에 바뀌어도 이 회차가 무엇을 물었는지는 여기 남습니다.
        """
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / _DEFINITION).write_text(
            yaml.safe_dump(round_.model_dump(mode="json"), allow_unicode=True, sort_keys=True),
            encoding="utf-8",
        )
        (self.folder / _RECORDS).write_text("", encoding="utf-8")

    def record(self, row: dict[str, Any]) -> None:
        """케이스 하나의 산출입니다. 실패도 여기 옵니다."""
        with (self.folder / _RECORDS).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    def rows(self) -> tuple[dict[str, Any], ...]:
        text = (self.folder / _RECORDS).read_text(encoding="utf-8")
        return tuple(json.loads(line) for line in text.splitlines() if line.strip())

    @property
    def cassettes(self) -> Path:
        """이 회차의 카세트 자리입니다. 회차마다 갈라 담아 팔이 서로의 응답을 안 씁니다."""
        return self.folder / "cassette"
