from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from heymoa.application.dto.live_dispatch import (
    CommittedSegment,
    LiveProgress,
    PreparedApply,
    PreparedAttempt,
    SegmentPage,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.payloads import ApplyPayloadCodec
from heymoa.application.policies.live_batching import select_batch
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, BatchGate, LaneStatus
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from tests.doubles.live_context import FakeApplyPayloadCodec, FakeLiveProgressRepository

NOW = datetime(2026, 8, 22, 1, 0, tzinfo=UTC)
TOKENIZER = TiktokenCodec()


def _segment(sequence: int, text: str, *, age: timedelta = timedelta()) -> CommittedSegment:
    return CommittedSegment(
        segment_id=parse_tsid(f"0K9GVJT2C4Q{sequence:02d}"),
        sequence=sequence,
        text=text,
        finalized_at=NOW - age,
    )


def _page(
    *segments: CommittedSegment,
    meeting_ended: bool = False,
    boundary_sequence: int | None = None,
) -> SegmentPage:
    return SegmentPage(
        note_id=parse_tsid("0K9GVJT2C4Q2A"),
        meeting_ended=meeting_ended,
        boundary_sequence=boundary_sequence,
        segments=segments,
    )


def test_연속하지_않은_sequence는_묶지_않습니다() -> None:
    page = _page(_segment(4, "가"), _segment(6, "나"))

    with pytest.raises(ValueError, match="연속"):
        select_batch(page, now=NOW, tokenizer=TOKENIZER)


def test_150_token에_처음_닿은_prefix를_묶습니다() -> None:
    page = _page(_segment(10, "가" * 149), _segment(11, "가"))

    selection = select_batch(page, now=NOW, tokenizer=TOKENIZER)

    assert selection is not None
    assert selection.gate is BatchGate.TOKEN
    assert tuple(segment.sequence for segment in selection.segments) == (10, 11)


def test_token은_segment별로_따로_세어_합산합니다() -> None:
    page = _page(_segment(10, "a"), _segment(11, "a"))

    selection = select_batch(page, now=NOW, tokenizer=TOKENIZER, token_threshold=2)

    assert selection is not None
    assert selection.gate is BatchGate.TOKEN
    assert selection.segments == page.segments


def test_단일_oversize_segment는_자르지_않고_묶습니다() -> None:
    page = _page(_segment(10, "가" * 151))

    selection = select_batch(page, now=NOW, tokenizer=TOKENIZER)

    assert selection is not None
    assert selection.gate is BatchGate.TOKEN
    assert selection.segments == page.segments


def test_첫_segment가_15초_지나면_threshold_미달이어도_묶습니다() -> None:
    page = _page(_segment(10, "가" * 149, age=timedelta(seconds=15)))

    selection = select_batch(page, now=NOW, tokenizer=TOKENIZER)

    assert selection is not None
    assert selection.gate is BatchGate.TIME
    assert selection.segments == page.segments


def test_활성_회의의_threshold_미달_tail은_기다립니다() -> None:
    page = _page(_segment(10, "가" * 149))

    assert select_batch(page, now=NOW, tokenizer=TOKENIZER) is None


def test_종료_backlog는_평시_token_prefix로_반복_분할합니다() -> None:
    page = _page(
        _segment(10, "가" * 75),
        _segment(11, "가" * 75),
        _segment(12, "가" * 75),
        _segment(13, "가" * 75),
        meeting_ended=True,
        boundary_sequence=13,
    )

    selection = select_batch(page, now=NOW, tokenizer=TOKENIZER)

    assert selection is not None
    assert selection.gate is BatchGate.TOKEN
    assert tuple(segment.sequence for segment in selection.segments) == (10, 11)

    remaining = _page(
        _segment(12, "가" * 75),
        _segment(13, "가" * 75),
        meeting_ended=True,
        boundary_sequence=13,
    )
    next_selection = select_batch(remaining, now=NOW, tokenizer=TOKENIZER)

    assert next_selection is not None
    assert next_selection.gate is BatchGate.TOKEN
    assert tuple(segment.sequence for segment in next_selection.segments) == (12, 13)


def test_종료_회의의_threshold_미달_final_tail은_경계에서_묶습니다() -> None:
    page = _page(
        _segment(10, "가" * 149),
        meeting_ended=True,
        boundary_sequence=10,
    )

    selection = select_batch(page, now=NOW, tokenizer=TOKENIZER)

    assert selection is not None
    assert selection.gate is BatchGate.BOUNDARY
    assert selection.segments == page.segments


def test_종료_partial_page는_threshold_미달이어도_page_전체를_소비합니다() -> None:
    page = _page(
        *(replace(_segment(1, "가"), sequence=sequence) for sequence in range(1, 501)),
        meeting_ended=True,
        boundary_sequence=600,
    )

    selection = select_batch(
        page,
        now=NOW,
        tokenizer=TOKENIZER,
        token_threshold=10_000,
    )

    assert selection is not None
    assert selection.gate is BatchGate.BACKLOG_PAGE
    assert tuple(segment.sequence for segment in selection.segments) == tuple(range(1, 501))


def test_boundary_0은_segment없이_묶지_않습니다() -> None:
    page = _page(meeting_ended=True, boundary_sequence=0)

    assert select_batch(page, now=NOW, tokenizer=TOKENIZER) is None


def test_종료_boundary를_초과한_segment는_거부합니다() -> None:
    page = _page(
        _segment(10, "가"),
        _segment(11, "나"),
        meeting_ended=True,
        boundary_sequence=10,
    )

    with pytest.raises(ValueError, match="경계"):
        select_batch(page, now=NOW, tokenizer=TOKENIZER)


def test_공용_payload_fake는_준비된_bytes를_계약_유형으로_보관합니다() -> None:
    prepared = PreparedApply(payload=b"{}", payload_hash="a" * 64)
    codec = FakeApplyPayloadCodec(prepared)

    assert isinstance(codec, ApplyPayloadCodec)
    assert codec.prepared is prepared


async def test_progress_fake는_boundary_0을_watermark와_독립적으로_저장합니다() -> None:
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    repository = FakeLiveProgressRepository()

    saved = await repository.save_boundary(note_id, 0)

    assert saved == LiveProgress(note_id=note_id, watermark_sequence=0, boundary_sequence=0)
    assert await repository.get(note_id) == saved


async def test_progress_fake의_terminal_commit은_watermark를_전진하고_boundary를_보존합니다() -> (
    None
):
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    attempt = PreparedAttempt(
        run_key=parse_tsid("0K9GVJT2C4Q2B"),
        note_id=note_id,
        from_sequence=10,
        to_sequence=12,
        snapshot_key="a" * 64,
        payload=b"{}",
        payload_hash="b" * 64,
        status=AttemptStatus.PREPARED,
        retry_count=0,
        failure=None,
    )
    repository = FakeLiveProgressRepository(
        progress={note_id: LiveProgress(note_id, watermark_sequence=9, boundary_sequence=20)},
        attempts={note_id: attempt},
    )

    await repository.commit_terminal(
        attempt,
        status=AttemptStatus.PROCESSED,
        failure=None,
        watermark_sequence=12,
    )

    assert await repository.get(note_id) == LiveProgress(
        note_id, watermark_sequence=12, boundary_sequence=20
    )


async def test_progress_fake는_저장하지_않은_attempt의_terminal_commit을_거부합니다() -> None:
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    attempt = PreparedAttempt(
        run_key=parse_tsid("0K9GVJT2C4Q2B"),
        note_id=note_id,
        from_sequence=10,
        to_sequence=12,
        snapshot_key="a" * 64,
        payload=b"{}",
        payload_hash="b" * 64,
        status=AttemptStatus.PREPARED,
        retry_count=0,
        failure=None,
    )
    repository = FakeLiveProgressRepository(
        progress={note_id: LiveProgress(note_id, watermark_sequence=9, boundary_sequence=20)}
    )

    with pytest.raises(ValueError, match="저장된 attempt"):
        await repository.commit_terminal(
            attempt,
            status=AttemptStatus.PROCESSED,
            failure=None,
            watermark_sequence=12,
        )


async def test_progress_fake는_UNKNOWN_APPLY_RESULT를_unresolved로_보존합니다() -> None:
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    attempt = PreparedAttempt(
        run_key=parse_tsid("0K9GVJT2C4Q2B"),
        note_id=note_id,
        from_sequence=10,
        to_sequence=12,
        snapshot_key="a" * 64,
        payload=b"{}",
        payload_hash="b" * 64,
        status=AttemptStatus.PREPARED,
        retry_count=1,
        failure=None,
    )
    repository = FakeLiveProgressRepository(
        progress={note_id: LiveProgress(note_id, 9, 20)}, attempts={note_id: attempt}
    )

    await repository.commit_terminal(
        attempt,
        status=AttemptStatus.UNKNOWN_APPLY_RESULT,
        failure="apply 결과 미확정",
        watermark_sequence=None,
    )

    assert await repository.unresolved(note_id) == replace(
        attempt,
        status=AttemptStatus.UNKNOWN_APPLY_RESULT,
        failure="apply 결과 미확정",
    )
    assert await repository.get(note_id) == LiveProgress(note_id, 9, 20)


async def test_progress_fake의_lane_block과_resume은_진행과_attempt를_보존합니다() -> None:
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    attempt = PreparedAttempt(
        run_key=parse_tsid("0K9GVJT2C4Q2B"),
        note_id=note_id,
        from_sequence=10,
        to_sequence=12,
        snapshot_key="a" * 64,
        payload=b"{}",
        payload_hash="b" * 64,
        status=AttemptStatus.PREPARED,
        retry_count=0,
        failure=None,
    )
    repository = FakeLiveProgressRepository(
        progress={note_id: LiveProgress(note_id, 9, 20)}, attempts={note_id: attempt}
    )

    blocked = await repository.block_lane(
        note_id, status=LaneStatus.BLOCKED_AUTH, failure="자격증명을 확인해 주세요"
    )
    resumed = await repository.resume_lane(note_id)

    assert blocked == LiveProgress(
        note_id, 9, 20, LaneStatus.BLOCKED_AUTH, "자격증명을 확인해 주세요"
    )
    assert resumed == LiveProgress(note_id, 9, 20, LaneStatus.ACTIVE, None)
    assert await repository.unresolved(note_id) == attempt


async def test_progress_fake는_retry_row를_같은_run_key로_PREPARED로_승격합니다() -> None:
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    retry = PreparedAttempt(
        run_key=parse_tsid("0K9GVJT2C4Q2B"),
        note_id=note_id,
        from_sequence=10,
        to_sequence=12,
        snapshot_key=None,
        payload=None,
        payload_hash=None,
        status=AttemptStatus.RETRYABLE_FAILURE,
        retry_count=1,
        failure="일시 실패",
    )
    prepared = PreparedAttempt(
        run_key=retry.run_key,
        note_id=note_id,
        from_sequence=10,
        to_sequence=12,
        snapshot_key="a" * 64,
        payload=b"{}",
        payload_hash="b" * 64,
        status=AttemptStatus.PREPARED,
        retry_count=1,
        failure=None,
    )
    repository = FakeLiveProgressRepository()

    await repository.save_retryable_failure(retry)
    await repository.promote_prepared(prepared)

    assert await repository.unresolved(note_id) == prepared
