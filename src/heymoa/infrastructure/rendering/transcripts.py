"""전사 검색 결과를 모델이 읽는 텍스트로 옮깁니다."""

from collections.abc import Sequence
from typing import NamedTuple

from heymoa.application.dto.notes import NoteBriefDto, SpokenLineDto
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto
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

NOTHING_FOUND = "chat/transcripts/nothing_found"
LINES_FOUND = "chat/transcripts/lines_found"
LINES_OMITTED = "chat/transcripts/lines_omitted"
"""검색 결과 안내의 문구 이름입니다. 셋째는 `{count}` 를 채웁니다."""

GAP = "…"
"""떨어진 구간 사이에 두는 줄입니다."""


def found_lines(
    groups: Sequence[tuple[NoteBriefDto, Sequence[SpokenLineDto]]], references: ChatReferences
) -> str:
    """회의마다 번호·제목·날짜를 머리에 달고 후보 줄을 받은 순서대로 싣습니다. 줄마다 회의 번호와 시각을 앞에 답니다."""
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
    """`분:초`·`시:분:초` 시각을 초로 읽습니다. `stamp` 의 반대입니다.

    앞에 붙은 회의 번호와 꺾쇠는 뗍니다. 분은 60 을 넘을 수 있습니다(`83:00`).

    Returns:
        시각이 아니면 None 입니다.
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
    """전사 검색 결과를 히트 하나에 한 줄로 싣습니다. 줄마다 회의록 번호를 달고, 본문의 줄바꿈은 빈칸으로 접습니다."""
    return "\n".join(
        f"- [{references.notes.label_of(retrieved.hit.note_id)}] "
        f"[{stamp(retrieved.hit.start_ms)}] {_one_line(retrieved.hit.text)}"
        for retrieved in found
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def stamp(start_ms: int) -> str:
    """전사 시각을 `분:초` 로 씁니다."""
    minutes, seconds = divmod(start_ms // 1000, 60)
    return f"{minutes:02d}:{seconds:02d}"


class Rendered(NamedTuple):
    """모델이 읽는 전사와 그 줄 번호가 가리키는 세그먼트입니다."""

    text: str
    segments: OrdinalTable[str]


def markdown(transcript: Transcript) -> Rendered:
    """분석 모델이 읽는 전사를 씁니다. 정렬과 폐기가 끝난 순서로 줄마다 1부터 번호를 달고 화자를 붙입니다."""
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
