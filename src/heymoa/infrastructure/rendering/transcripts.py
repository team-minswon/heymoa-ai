"""전사 검색 결과를 모델이 읽는 텍스트로 옮깁니다."""

from collections.abc import Sequence
from typing import NamedTuple

from heymoa.application.dto.notes import NoteBriefDto, SpokenLineDto
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.interfaces.transcript_search import RetrievedHitDto
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.entities.transcript import Transcript, TranscriptSegmentVo

__all__ = [
    "LINES_FOUND",
    "LINES_OMITTED",
    "NOTHING_FOUND",
    "Rendered",
    "found_lines",
    "hits",
    "markdown",
    "opened",
    "parse_stamp",
    "stamp",
]

NOTHING_FOUND = (
    "검색한 범위에서 대목을 찾지 못했습니다. 0건은 그런 말이 없었다는 뜻이 아닙니다. "
    "새 항목·인용 위치·관계·미확인 회의처럼 구체적인 단서가 있을 때만 그 범위를 확인합니다. "
    "단서가 없으면 표현만 바꿔 재검색하거나 다른 자료를 모두 읽지 않고 확인한 범위를 보고합니다."
)

LINES_FOUND = (
    "질의에 맞는 말을 찾은 조각마다 한 줄씩, 회의마다 관련도 순서로 실었습니다. 긴 줄은 잘렸습니다. "
    "앞뒤 발언과 전문은 transcript_hop 에 그 줄의 회의 번호와 시각, 찾는 것을 주어 읽습니다. "
    "같은 것에 대한 말이 여러 번이면 시각이 늦은 것이 지금 기준입니다."
)
LINES_OMITTED = (
    "글자 상한에 걸려 {count}개 줄은 싣지 않았습니다. 일부만 본 것이니, 질의를 좁히거나 "
    "notes 로 회의를 좁혀 다시 찾습니다."
)

GAP = "…"
"""떨어진 구간 사이에 두는 줄입니다. 사이에 실리지 않은 발언이 있다는 표시입니다."""


def found_lines(
    groups: Sequence[tuple[NoteBriefDto, Sequence[SpokenLineDto]]], references: ChatReferences
) -> str:
    """회의마다 번호·제목·날짜를 머리에 달고 후보 줄을 받은 순서대로 싣습니다.

    줄마다 `[N1 41:20]` 처럼 회의 번호와 시각을 앞에 답니다. 그 둘이 그 줄을 읽어 읽는 인자입니다.
    """
    return "\n\n".join(_line_block(brief, lines, references) for brief, lines in groups)


def _line_block(
    brief: NoteBriefDto, lines: Sequence[SpokenLineDto], references: ChatReferences
) -> str:
    label = references.notes.label_of(brief.note_id)
    date = f" ({brief.created_at[:10]})" if brief.created_at else ""
    rows = [f"[{label} {stamp(line.start_ms)}] {_spoken(line)}" for line in lines]
    return f"### [{label}] {brief.title}{date}\n" + "\n".join(rows)


def _spoken(line: SpokenLineDto) -> str:
    return f"{line.speaker}: {line.text}" if line.speaker else line.text


def opened(head: str, windows: Sequence[Sequence[SpokenLineDto]]) -> str:
    """읽은 구간들을 `[분:초] 화자: 말` 줄로 시간순으로 싣습니다. 떨어진 구간 사이에는 `…` 줄을 둡니다."""
    blocks = [
        "\n".join(f"[{stamp(line.start_ms)}] {_spoken(line)}" for line in window)
        for window in windows
    ]
    return f"{head}\n" + f"\n{GAP}\n".join(blocks)


def parse_stamp(text: str) -> int | None:
    """`분:초`·`시:분:초` 시각을 초로 읽습니다. 앞에 붙은 회의 번호와 꺾쇠는 떼고, 시각이 아니면 없습니다.

    `stamp` 의 거꾸로입니다. 분은 60 을 넘을 수 있습니다(`83:00`).
    """
    token = text.strip().strip("[]").split()[-1:] if text.strip() else []
    parts = token[0].split(":") if token else []
    if len(parts) not in (2, 3) or not all(part.isdigit() for part in parts):
        return None
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return seconds


def hits(found: list[RetrievedHitDto], references: ChatReferences) -> str:
    """회의록 번호를 같이 씁니다. 모델이 그 번호로 노트를 통째로 읽을 수 있어야 합니다.

    히트 하나가 한 줄입니다. 본문에 줄바꿈이 있으면 빈칸으로 접습니다 -- 둘째 줄부터는
    회의록 번호가 없어 다음 히트와 한 덩어리로 읽히고, 행 단위 절단이 히트 중간을 자릅니다.
    """
    return "\n".join(
        f"- [{references.notes.label_of(retrieved.hit.note_id)}] "
        f"[{stamp(retrieved.hit.start_ms)}] {_one_line(retrieved.hit.text)}"
        for retrieved in found
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def stamp(start_ms: int) -> str:
    """전사 시각을 `분:초` 로 씁니다. 검색 결과와 명제의 인용 구간이 같은 표기를 씁니다."""
    minutes, seconds = divmod(start_ms // 1000, 60)
    return f"{minutes:02d}:{seconds:02d}"


class Rendered(NamedTuple):
    """모델이 읽는 전사와, 그 줄 번호가 가리키는 세그먼트입니다."""

    text: str
    segments: OrdinalTable[str]


def markdown(transcript: Transcript) -> Rendered:
    """분석 모델이 읽는 전사입니다. 줄마다 1부터의 번호를 달고 화자는 그 뒤에 답니다.

    검색 결과 렌더(`hits`)와 모양이 다른 이유는 쓰임이 달라서입니다. 저쪽은 "어느
    노트의 몇 분"을 찾게 하는 목록이고, 이쪽은 회의 전체를 읽히게 하는 본문입니다.

    **번호는 정렬과 폐기가 끝난 뒤의 순서입니다.** `Transcript`가 시각으로 다시 세우고
    못 쓰는 행이 빠지므로, 그 뒤에 매겨야 모델이 본 번호와 표가 같은 발화를 가리킵니다.
    세그먼트 id를 그대로 보이지 않는 것은 토큰 낭비이고 모델이 정확히 옮기지도 못해서입니다.
    """
    usable = [segment for segment in transcript.segments if segment.usable]
    segments = OrdinalTable(str(segment.segment_id) for segment in usable)
    return Rendered(
        "\n".join(
            f"[{segments.number_of(str(segment.segment_id))}] {_line(segment)}"
            for segment in usable
        ),
        segments,
    )


def _line(segment: TranscriptSegmentVo) -> str:
    return f"{segment.speaker}: {segment.text}" if segment.speaker else segment.text
