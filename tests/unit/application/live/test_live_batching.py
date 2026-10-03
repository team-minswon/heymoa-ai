from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import pytest

from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.live_batching import BatchSelection, WaitingTail
from heymoa.application.policies.live_batching import select_batch as _select_batch
from heymoa.domain.value_objects.live_batching import BatchGate
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec

NOW = datetime(2026, 8, 22, 1, 0, tzinfo=UTC)
TOKEN_THRESHOLD = 150
TIME_THRESHOLD = timedelta(seconds=15)


def select_batch(
    page: SegmentPageDto,
    *,
    now: datetime,
    tokenizer: TokenCodec,
    token_threshold: int = TOKEN_THRESHOLD,
    time_threshold: timedelta = TIME_THRESHOLD,
) -> BatchSelection | None:
    """manifest 의 `live` 절과 같은 문턱으로 부릅니다."""
    return _select_batch(
        page,
        now=now,
        tokenizer=tokenizer,
        token_threshold=token_threshold,
        time_threshold=time_threshold,
    )


@lru_cache(maxsize=1)
def _tokenizer() -> TiktokenCodec:
    """**모듈 수집 때 만들지 않습니다.** 생성이 encoding 파일을 받아 오므로, 캐시가 비고
    바깥이 막힌 곳에서는 이 파일 하나가 수집 단계에서 전체 실행을 멈춥니다."""
    return TiktokenCodec()


def _segment(sequence: int, text: str, *, age: timedelta = timedelta()) -> CommittedSegmentDto:
    return CommittedSegmentDto(
        segment_id=parse_tsid(f"0K9GVJT2C4Q{sequence:02d}"),
        sequence=sequence,
        text=text,
        finalized_at=NOW - age,
    )


def _page(
    *segments: CommittedSegmentDto,
    meeting_ended: bool = False,
    boundary_sequence: int | None = None,
) -> SegmentPageDto:
    return SegmentPageDto(
        note_id=parse_tsid("0K9GVJT2C4Q2A"),
        meeting_ended=meeting_ended,
        boundary_sequence=boundary_sequence,
        segments=segments,
    )


def test_150_token에_처음_닿은_prefix를_묶습니다() -> None:
    page = _page(_segment(10, "가" * 149), _segment(11, "가"))

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer())

    assert selection is not None
    assert selection.gate is BatchGate.TOKEN
    assert tuple(segment.sequence for segment in selection.segments) == (10, 11)


def test_token은_segment별로_따로_세어_합산합니다() -> None:
    page = _page(_segment(10, "a"), _segment(11, "a"))

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer(), token_threshold=2)

    assert selection is not None
    assert selection.gate is BatchGate.TOKEN
    assert selection.segments == page.segments


def test_단일_oversize_segment는_자르지_않고_묶습니다() -> None:
    page = _page(_segment(10, "가" * 151))

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer())

    assert selection is not None
    assert selection.gate is BatchGate.TOKEN
    assert selection.segments == page.segments


def test_첫_segment가_15초_지나면_threshold_미달이어도_묶습니다() -> None:
    page = _page(_segment(10, "가" * 149, age=timedelta(seconds=15)))

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer())

    assert selection is not None
    assert selection.gate is BatchGate.TIME
    assert selection.segments == page.segments


def test_활성_회의의_threshold_미달_tail은_기다립니다() -> None:
    page = _page(_segment(10, "가" * 149))

    assert select_batch(page, now=NOW, tokenizer=_tokenizer()) is None


def test_종료_backlog는_평시_token_prefix로_반복_분할합니다() -> None:
    page = _page(
        _segment(10, "가" * 75),
        _segment(11, "가" * 75),
        _segment(12, "가" * 75),
        _segment(13, "가" * 75),
        meeting_ended=True,
        boundary_sequence=13,
    )

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer())

    assert selection is not None
    assert selection.gate is BatchGate.TOKEN
    assert tuple(segment.sequence for segment in selection.segments) == (10, 11)

    remaining = _page(
        _segment(12, "가" * 75),
        _segment(13, "가" * 75),
        meeting_ended=True,
        boundary_sequence=13,
    )
    next_selection = select_batch(remaining, now=NOW, tokenizer=_tokenizer())

    assert next_selection is not None
    assert next_selection.gate is BatchGate.TOKEN
    assert tuple(segment.sequence for segment in next_selection.segments) == (12, 13)


def test_종료_회의의_threshold_미달_final_tail은_경계에서_묶습니다() -> None:
    page = _page(
        _segment(10, "가" * 149),
        meeting_ended=True,
        boundary_sequence=10,
    )

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer())

    assert selection is not None
    assert selection.gate is BatchGate.BOUNDARY
    assert selection.segments == page.segments


def test_종료_partial_page는_threshold_미달이어도_줄_한도만큼_소비합니다() -> None:
    """**한 cycle 에 전부가 아니라 40줄씩입니다.** 남은 것은 다음 cycle 이 봅니다.

    전부 보내면 41번째부터 모델이 근거로 가리킬 문법이 없습니다.
    """
    page = _page(
        *(replace(_segment(1, "가"), sequence=sequence) for sequence in range(1, 501)),
        meeting_ended=True,
        boundary_sequence=600,
    )

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer(), token_threshold=10_000)

    assert selection is not None
    assert tuple(segment.sequence for segment in selection.segments) == tuple(range(1, 41))


def test_boundary_0은_segment없이_묶지_않습니다() -> None:
    page = _page(meeting_ended=True, boundary_sequence=0)

    assert select_batch(page, now=NOW, tokenizer=_tokenizer()) is None


def test_batch는_출력_스키마의_줄_한도를_넘지_않는다() -> None:
    """**41번째 줄부터는 모델이 근거로 가리킬 문법이 없습니다.**

    `line` enum 상한이 40이라, 넘겨 보내면 거기서 나온 명제는 근거 없이 버려지거나
    엉뚱한 줄에 붙습니다.
    """
    page = _page(*(_segment(i, "짧") for i in range(1, 61)))

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer(), token_threshold=10_000)

    assert selection is None or len(selection.segments) <= 40


def test_줄_한도로_자른_종료_batch는_경계가_아니다() -> None:
    """자르면 더 이상 종료 경계에서 끝나지 않습니다. `BOUNDARY` 로 남기면 거짓말입니다."""
    page = _page(
        *(_segment(i, "짧") for i in range(1, 61)), meeting_ended=True, boundary_sequence=60
    )

    selection = select_batch(page, now=NOW, tokenizer=_tokenizer(), token_threshold=10_000)

    assert selection is not None and selection.gate is BatchGate.BACKLOG_PAGE


@pytest.mark.parametrize(
    ("watermark", "max_sequence", "now", "waiting"),
    [
        (1, 2, NOW + TIME_THRESHOLD - timedelta(milliseconds=1), True),
        (1, 2, NOW + TIME_THRESHOLD, False),
        (1, 3, NOW, False),
        (2, 2, NOW, False),
    ],
)
def test_안_찬_꼬리는_같은_구간이고_시간_조건_전일_때만_기다립니다(
    watermark: int, max_sequence: int, now: datetime, waiting: bool
) -> None:
    tail = WaitingTail.after(_page(_segment(2, "가")), 1, 2, TIME_THRESHOLD)

    assert tail.is_waiting(watermark, max_sequence, now) is waiting


QUIET = timedelta(seconds=3)


def _select_quiet(page: SegmentPageDto) -> BatchSelection | None:
    return _select_batch(
        page,
        now=NOW,
        tokenizer=_tokenizer(),
        token_threshold=TOKEN_THRESHOLD,
        time_threshold=TIME_THRESHOLD,
        quiet=QUIET,
    )


def test_발화가_조용함_문턱만큼_끊기면_시간_상한_전에_섭니다() -> None:
    page = _page(
        _segment(10, "결정합시다", age=timedelta(seconds=5)), _segment(11, "네", age=QUIET)
    )

    selection = _select_quiet(page)

    assert selection is not None and selection.gate is BatchGate.QUIET


def test_마지막_발화가_아직_이어지는_중이면_서지_않습니다() -> None:
    page = _page(
        _segment(10, "결정합시다", age=timedelta(seconds=5)), _segment(11, "네", age=QUIET / 2)
    )

    assert _select_quiet(page) is None


def test_조용함을_끄면_시간_상한까지_기다립니다() -> None:
    page = _page(_segment(10, "결정합시다", age=timedelta(seconds=5)))

    assert select_batch(page, now=NOW, tokenizer=_tokenizer()) is None


def test_기다리는_꼬리는_조용함이_먼저_차는_때에_깹니다() -> None:
    first = _segment(10, "가", age=timedelta(seconds=5))
    last = _segment(11, "나", age=timedelta(seconds=1))

    tail = WaitingTail.after(_page(first, last), 9, 11, TIME_THRESHOLD, QUIET)

    assert tail.ready_at == last.finalized_at + QUIET
