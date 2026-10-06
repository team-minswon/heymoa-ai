import logging
from typing import cast

import pytest
from opentelemetry.metrics import Meter

from heymoa.application.dto.relations import RelationCountsDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.relations.live_relation_service import (
    RelationRunReport,
    RelationSkip,
    RelationTickReport,
    RelationTrigger,
)
from heymoa.infrastructure.observability.live_relations import LiveRelationObserver
from tests.unit.infrastructure.observability.test_live_dispatch import RecordingMeter

_COUNTS = RelationCountsDto(
    judged=3,
    failed=1,
    deferred=2,
    questions=10,
    truncated_questions=4,
    failure_types=("TimeoutError",),
    ledger_rejections=("UNKNOWN_REVISION", "UNKNOWN_REVISION"),
    dropped_history=3,
)


def _report(meter: RecordingMeter) -> None:
    run = RelationRunReport(parse_tsid("0K9GVJT2C4Q2A"), RelationTrigger.APPLIED, 12, _COUNTS)
    LiveRelationObserver(cast(Meter, meter)).report_tick(
        RelationTickReport((run,), skipped={RelationSkip.RUNNING: 1})
    )


def test_관계_도착을_답함_실패_넘김으로_갈라_셉니다() -> None:
    meter = RecordingMeter()
    _report(meter)
    assert meter.counters["heymoa.live_context.relation_arrival"].calls == [
        (2, {"outcome": "answered"}),
        (1, {"outcome": "failed"}),
        (2, {"outcome": "deferred"}),
    ]


def test_관계_물음을_물음과_잘림으로_갈라_셉니다() -> None:
    meter = RecordingMeter()
    _report(meter)
    assert meter.counters["heymoa.live_context.relation_question"].calls == [
        (10, {"outcome": "asked"}),
        (4, {"outcome": "truncated"}),
    ]


def test_관계_없음으로_닫은_도착의_사유를_셉니다() -> None:
    meter = RecordingMeter()
    _report(meter)
    assert meter.counters["heymoa.live_context.relation_judge_failure"].calls == [
        (1, {"error_type": "TimeoutError"})
    ]


def test_원장이_거절한_사건을_사유별로_셉니다() -> None:
    meter = RecordingMeter()
    _report(meter)
    assert meter.counters["heymoa.live_context.relation_ledger_rejection"].calls == [
        (2, {"reason": "UNKNOWN_REVISION"})
    ]


def test_모르는_거절_사유는_OTHER_로_묶습니다() -> None:
    """서버가 사유를 늘려도 지표의 계열 수가 늘지 않게 합니다."""
    meter = RecordingMeter()
    counts = RelationCountsDto(ledger_rejections=("PROPOSAL_NOT_FOUND",))
    run = RelationRunReport(parse_tsid("0K9GVJT2C4Q2A"), RelationTrigger.APPLIED, 1, counts)
    LiveRelationObserver(cast(Meter, meter)).report_tick(RelationTickReport((run,)))
    assert meter.counters["heymoa.live_context.relation_ledger_rejection"].calls == [
        (1, {"reason": "OTHER"})
    ]


def test_원장_이력에서_뺀_사건_수를_셉니다() -> None:
    meter = RecordingMeter()
    _report(meter)
    assert meter.counters["heymoa.live_context.relation_history_dropped"].calls == [(3, {})]


def test_끝난_회의마다_남은_도착_수를_그립니다() -> None:
    meter = RecordingMeter()
    LiveRelationObserver(cast(Meter, meter)).report_tick(RelationTickReport(ended_unjudged=(4, 0)))
    assert meter.histograms["heymoa.live_context.relation_ended_unjudged"].calls == [
        (4, {}),
        (0, {}),
    ]


def test_원장_인증_실패는_오류로_남깁니다(caplog: pytest.LogCaptureFixture) -> None:
    """분류 lane 의 BLOCKED_AUTH 처럼 사람이 토큰을 고쳐야 풀립니다."""
    run = RelationRunReport(
        parse_tsid("0K9GVJT2C4Q2A"),
        RelationTrigger.POLL,
        1,
        error_type="RelationLedgerAuthError",
    )
    with caplog.at_level(logging.WARNING):
        LiveRelationObserver(cast(Meter, RecordingMeter())).report_tick(RelationTickReport((run,)))
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
