"""골든 데이터셋을 읽습니다.

전사는 전부 합성입니다. 실제 회의 녹취를 넣지 마세요 — 개인정보이고 저장소에 남습니다.

기대값은 정답 문장이 아니라 **검증 가능한 명제**로만 적습니다. LLM은 같은 입력에
매번 다른 문장을 주기 때문에 "이 문장이 나와야 한다"는 검사는 통과할 수가 없습니다.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment

CASE_DIR = Path(__file__).parent / "cases"
SEGMENT_MS = 3000
"""세그먼트 하나의 길이입니다. 실제 값이 아니라 순서를 만들기 위한 자리표시입니다."""


@dataclass(frozen=True)
class Case:
    name: str
    why: str
    transcript: Transcript
    expect: dict[str, Any]

    @property
    def wants_action_items(self) -> bool:
        return bool(self.expect["action_items"] == "present")


def build_transcript(raw: dict[str, Any]) -> Transcript:
    """raw dict를 Transcript로 복원합니다. 업로드·실행·로딩이 함께 씁니다.

    `start_ms`는 실제 값이 아니라 순서를 만들기 위한 자리표시입니다 (`SEGMENT_MS` 간격).
    """
    return Transcript(
        segments=tuple(
            TranscriptSegment(
                segment_id=parse_tsid(f"01JSEG{i:07d}"),
                text=text,
                start_ms=i * SEGMENT_MS,
                end_ms=(i + 1) * SEGMENT_MS,
                speaker=speaker,
            )
            for i, (speaker, text) in enumerate(raw["segments"])
        ),
        language=raw["language"],
        participants=tuple(raw["participants"]),
    )


def _load(path: Path) -> Case:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Case(
        name=path.stem,
        why=raw["why"],
        transcript=build_transcript(raw),
        expect=raw["expect"],
    )


CASES = tuple(_load(path) for path in sorted(CASE_DIR.glob("*.json")))
IDS = tuple(case.name for case in CASES)
