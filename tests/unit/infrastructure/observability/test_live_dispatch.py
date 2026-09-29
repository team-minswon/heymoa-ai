import logging
from typing import Any, cast

from opentelemetry.metrics import Meter

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.live_dispatch.reports import (
    DispatchNoteReport,
    DispatchTickReport,
    DispatchTimings,
    ShortlistReport,
)
from heymoa.application.services.relations.stage import RelationCounts
from heymoa.domain.value_objects.live_batching import BatchGate
from heymoa.domain.value_objects.live_dispatch import AttemptStatus, LaneStatus
from heymoa.infrastructure.observability.live_dispatch import LiveDispatchObserver


class Counter:
    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[str, Any]]] = []

    def add(self, value: int, attributes: dict[str, Any] | None = None) -> None:
        self.calls.append((value, attributes or {}))


class Histogram:
    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[str, Any]]] = []

    def record(self, value: int, attributes: dict[str, Any]) -> None:
        self.calls.append((value, attributes))


class RecordingMeter:
    def __init__(self) -> None:
        self.counters: dict[str, Counter] = {}
        self.histograms: dict[str, Histogram] = {}

    def create_counter(self, name: str, **_: object) -> Counter:
        counter = Counter()
        self.counters[name] = counter
        return counter

    def create_histogram(self, name: str, **_: object) -> Histogram:
        histogram = Histogram()
        self.histograms[name] = histogram
        return histogram


class ExplodingCounter:
    def add(self, _value: int, _attributes: dict[str, Any]) -> None:
        raise RuntimeError("metric exporter failure")


class ExplodingMeter:
    def create_counter(self, _name: str, **_: object) -> ExplodingCounter:
        return ExplodingCounter()

    def create_histogram(self, _name: str, **_: object) -> ExplodingCounter:
        return ExplodingCounter()


def test_note_식별정보는_로그에만_남기고_metric은_저_cardinality로_남긴다(
    caplog: Any,
) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    run_key = parse_tsid("0K9GVJT2C4Q2B")
    report = DispatchTickReport(
        (
            DispatchNoteReport(
                note_id,
                run_key,
                3,
                7,
                BatchGate.TOKEN,
                AttemptStatus.PROCESSED,
            ),
        )
    )

    with caplog.at_level(logging.INFO):
        observer.report_tick(report)

    assert str(note_id) in caplog.text
    assert str(run_key) in caplog.text
    assert "from_sequence=3" in caplog.text
    assert "to_sequence=7" in caplog.text
    attributes = meter.counters["heymoa.live_context.note"].calls[0][1]
    assert attributes == {
        "gate": "TOKEN",
        "attempt_status": "PROCESSED",
        "lane_status": "none",
        "lock_missed": False,
        "delivery": "none",
        "error_type": "none",
        "unit_record_error_type": "none",
        "cycle_record_error_type": "none",
        "index_error_type": "none",
        "relation_error_type": "none",
        "judge_error_type": "none",
    }
    assert not {"note_id", "run_key", "from_sequence", "to_sequence"} & attributes.keys()


def test_주기_기록_조립_실패는_로그와_지표에_따로_남는다(caplog: Any) -> None:
    """attempt 는 성공했는데 기록만 빠진 note 가 성공한 note 와 똑같이 보이면 안 됩니다."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    report = DispatchTickReport(
        (
            DispatchNoteReport(
                parse_tsid("0K9GVJT2C4Q2A"),
                attempt_status=AttemptStatus.PROCESSED,
                cycle_record_error_type="RuntimeError",
            ),
        )
    )

    with caplog.at_level(logging.INFO):
        observer.report_tick(report)

    attributes = meter.counters["heymoa.live_context.note"].calls[0][1]
    assert (
        "cycle_record_error_type=RuntimeError" in caplog.text,
        attributes["cycle_record_error_type"],
    ) == (True, "RuntimeError")


def test_worker_실패는_예외_종류만_남기고_본문은_남기지_않는다(caplog: Any) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))

    with caplog.at_level(logging.WARNING):
        observer.report_failure(RuntimeError("private transcript"))

    assert "RuntimeError" in caplog.text
    assert "private transcript" not in caplog.text
    assert meter.counters["heymoa.live_context.tick_failure"].calls == [
        (1, {"error_type": "RuntimeError"})
    ]


def test_허용되지_않은_error_type은_본문을_안_싣고_other로_모은다(
    caplog: Any,
) -> None:
    """**본문은 안 싣되 실패한 사실은 남깁니다.**

    `none` 으로 내리면 실패한 note 가 성공한 note 와 지표에서 똑같아 보입니다. 컨테이너로
    띄워 보니 `AuthenticationError` 로 매 cycle 죽는 note 가 그렇게 찍히고 있었습니다.
    """
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    report = DispatchTickReport(
        (
            DispatchNoteReport(
                parse_tsid("0K9GVJT2C4Q2A"),
                error_type="private transcript payload",
            ),
        )
    )

    with caplog.at_level(logging.INFO):
        observer.report_tick(report)

    assert "private transcript payload" not in caplog.text
    attributes = meter.counters["heymoa.live_context.note"].calls[0][1]
    assert attributes["error_type"] == "other"


def test_metric_exporter_실패가_worker_경계로_새지_않는다() -> None:
    observer = LiveDispatchObserver(cast(Meter, ExplodingMeter()))

    observer.report_tick(DispatchTickReport())
    observer.report_failure(RuntimeError("tick failure"))


def test_단계별_시간은_고정된_stage_metric과_한줄_로그로_남긴다(caplog: Any) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    timings = DispatchTimings(
        batch_wait_ms=5000,
        segments_fetch_ms=10,
        snapshot_ms=20,
        model_ms=1200,
        payload_prepare_ms=2,
        apply_ms=30,
        total_ms=1266,
    )
    report = DispatchTickReport(
        (
            DispatchNoteReport(
                parse_tsid("0K9GVJT2C4Q2A"),
                parse_tsid("0K9GVJT2C4Q2B"),
                1,
                3,
                BatchGate.TIME,
                AttemptStatus.PROCESSED,
                timings=timings,
            ),
        )
    )

    with caplog.at_level(logging.INFO):
        observer.report_tick(report)

    assert "batch_wait_ms=5000" in caplog.text
    assert "model_ms=1200" in caplog.text
    assert "recovery_ms=none" in caplog.text
    assert "total_ms=1266" in caplog.text
    calls = meter.histograms["heymoa.live_context.stage.duration"].calls
    assert calls == [
        (5000, {"stage": "batch_wait", "attempt_status": "PROCESSED"}),
        (10, {"stage": "segments_fetch", "attempt_status": "PROCESSED"}),
        (20, {"stage": "snapshot", "attempt_status": "PROCESSED"}),
        (1200, {"stage": "model", "attempt_status": "PROCESSED"}),
        (2, {"stage": "payload_prepare", "attempt_status": "PROCESSED"}),
        (30, {"stage": "apply", "attempt_status": "PROCESSED"}),
        (1266, {"stage": "total", "attempt_status": "PROCESSED"}),
    ]
    assert all(
        "note_id" not in attributes and "run_key" not in attributes for _, attributes in calls
    )


def test_체감_지연은_배치_대기와_적용까지의_시간을_더해_stage_metric으로_남긴다() -> None:
    """발화가 확정된 때부터 서버 적용이 끝난 때까지입니다. 목표는 임시 p95 30 초입니다(ADR 2026-09-28)."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    timings = DispatchTimings(batch_wait_ms=5000, until_applied_ms=1250, total_ms=1300)
    note = DispatchNoteReport(
        parse_tsid("0K9GVJT2C4Q2A"), attempt_status=AttemptStatus.PROCESSED, timings=timings
    )

    observer.report_tick(DispatchTickReport((note,)))

    assert (6250, {"stage": "perceived", "attempt_status": "PROCESSED"}) in meter.histograms[
        "heymoa.live_context.stage.duration"
    ].calls


def test_같은_실패가_이어지면_로그는_한_줄이고_지표는_매번이다(caplog: Any) -> None:
    """**1초마다 도는 루프입니다.** server가 내려가 있으면 같은 줄이 하루 86,400개 쌓이고,
    그러면 진짜 신호가 그 안에 묻힙니다. 개수는 지표가 갖습니다.
    """
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))

    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            observer.report_failure(RuntimeError("끊김"))

    logged = caplog.text.count("실시간 dispatch tick에 실패했습니다")
    counted = len(meter.counters["heymoa.live_context.tick_failure"].calls)
    assert (logged, counted) == (1, 5)


def test_실패_종류가_바뀌면_다시_남긴다(caplog: Any) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))

    with caplog.at_level(logging.WARNING):
        observer.report_failure(RuntimeError("하나"))
        observer.report_failure(TimeoutError("둘"))

    assert caplog.text.count("실시간 dispatch tick에 실패했습니다") == 2


def test_회복하면_몇_번_이어졌는지_갚는다(caplog: Any) -> None:
    """**실패가 조용히 끝나면 얼마나 오래였는지 로그만 봐서는 모릅니다.**"""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))

    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            observer.report_failure(RuntimeError("끊김"))
        observer.report_tick(DispatchTickReport())

    assert "repeated=3" in caplog.text


def test_실패가_없으면_error_type은_none이다() -> None:
    """`other` 가 성공까지 덮으면 반대쪽으로 거짓말합니다."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))

    observer.report_tick(DispatchTickReport((DispatchNoteReport(parse_tsid("0K9GVJT2C4Q2A")),)))

    assert meter.counters["heymoa.live_context.note"].calls[0][1]["error_type"] == "none"


def test_shortlist를_축별로_세고_제외_건수를_따로_남긴다(caplog: Any) -> None:
    """**총 개수만 보면 한 축이 죽은 것이 안 드러납니다.**

    임베딩이 안 채워진 회의는 의미 축이 0 인 채로 조용히 두 축으로 돕니다. 제외 건수는
    피드가 뒤처졌다는 신호라 축 개수와 갈라 둡니다.
    """
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    report = DispatchTickReport(
        (
            DispatchNoteReport(
                parse_tsid("0K9GVJT2C4Q2A"),
                shortlist=ShortlistReport(
                    size=3, unindexed=2, channels=(("IDENTIFIER", 1), ("SURFACE", 2))
                ),
            ),
        )
    )

    with caplog.at_level(logging.INFO):
        observer.report_tick(report)

    assert meter.counters["heymoa.live_context.shortlist"].calls == [
        (1, {"channel": "IDENTIFIER"}),
        (2, {"channel": "SURFACE"}),
    ]


def test_신선도_제외_건수를_지표로_낸다() -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    report = DispatchTickReport(
        (
            DispatchNoteReport(
                parse_tsid("0K9GVJT2C4Q2A"),
                shortlist=ShortlistReport(size=0, unindexed=5, channels=()),
            ),
        )
    )

    observer.report_tick(report)

    assert meter.counters["heymoa.live_context.shortlist_unindexed"].calls == [(5, {})]


def test_아무_일도_없던_note는_로그를_안_남기고_지표만_센다(caplog: Any) -> None:
    """1초 루프라 빈 tick 을 매번 찍으면 하루 86,400줄입니다. 지표는 그대로 셉니다."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    idle = DispatchNoteReport(parse_tsid("0K9GVJT2C4Q2A"), timings=DispatchTimings(total_ms=17))

    with caplog.at_level(logging.INFO, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((idle,)))

    assert not [
        record for record in caplog.records if "실시간 dispatch 결과" in record.getMessage()
    ]
    assert meter.counters["heymoa.live_context.note"].calls[0][1]["attempt_status"] == "none"


def test_lock을_놓친_note는_아무_일도_없던_것이_아니라_로그를_남긴다(caplog: Any) -> None:
    """`_idle` 과 달리 줄은 남습니다. 다만 `DEBUG` 라 평소에는 안 보입니다."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    missed = DispatchNoteReport(parse_tsid("0K9GVJT2C4Q2A"), lock_missed=True)

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((missed,)))

    assert _levels(caplog) == [logging.DEBUG]
    assert meter.counters["heymoa.live_context.note"].calls[0][1]["attempt_status"] == "none"


def test_lock_경합만_있는_tick은_INFO로_안_올라간다(caplog: Any) -> None:
    """태스크가 둘이라 매초 한쪽은 집니다. 24시간 10,501줄, 전체 로그의 41% 였습니다."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    missed = DispatchNoteReport(parse_tsid("0K9GVJT2C4Q2A"), lock_missed=True)

    with caplog.at_level(logging.INFO, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((missed,)))

    assert _levels(caplog) == []


def test_거른_새_명제와_판정_관계_색인_실패가_로그와_지표에_남는다(caplog: Any) -> None:
    """거름과 판정·관계·색인 실패는 시도 결과와 갈라 보여야 과잉 생성과 장애를 가를 수 있습니다."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    note = DispatchNoteReport(
        parse_tsid("0K9GVJT2C4Q2A"),
        parse_tsid("0K9GVJT2C4Q2B"),
        1,
        1,
        BatchGate.TOKEN,
        AttemptStatus.PROCESSED,
        screened_answers=2,
        screened_judge=1,
        judge_error_type="ReadTimeout",
        relation_error_type="TimeoutError",
        index_error_type="OperationalError",
    )

    with caplog.at_level(logging.INFO):
        observer.report_tick(DispatchTickReport((note,)))

    assert "screened_answers=2 screened_judge=1" in caplog.text
    assert "judge_error_type=ReadTimeout" in caplog.text
    assert "relation_error_type=TimeoutError" in caplog.text
    assert meter.counters["heymoa.live_context.screened"].calls == [
        (2, {"reason": "answer"}),
        (1, {"reason": "judge"}),
    ]


_RELATIONS = RelationCounts(judged=3, failed=1, deferred=2, questions=10, truncated_questions=4)


def _report_relations(meter: RecordingMeter) -> None:
    note = DispatchNoteReport(parse_tsid("0K9GVJT2C4Q2A"), relations=_RELATIONS)
    LiveDispatchObserver(cast(Meter, meter)).report_tick(DispatchTickReport((note,)))


def test_관계_도착을_답함_실패_넘김으로_갈라_셉니다() -> None:
    meter = RecordingMeter()
    _report_relations(meter)
    assert meter.counters["heymoa.live_context.relation_arrival"].calls == [
        (2, {"outcome": "answered"}),
        (1, {"outcome": "failed"}),
        (2, {"outcome": "deferred"}),
    ]


def test_관계_물음을_물음과_잘림으로_갈라_셉니다() -> None:
    meter = RecordingMeter()
    _report_relations(meter)
    assert meter.counters["heymoa.live_context.relation_question"].calls == [
        (10, {"outcome": "asked"}),
        (4, {"outcome": "truncated"}),
    ]


def test_관계_단계가_한_일은_로그에_남습니다(caplog: Any) -> None:
    with caplog.at_level(logging.INFO):
        _report_relations(RecordingMeter())
    assert (
        "relation_judged=3 relation_failed=1 relation_deferred=2 relation_questions=10 "
        "relation_truncated=4" in caplog.text
    )


def test_lock을_놓쳐도_다른_것이_있으면_INFO로_올라간다(caplog: Any) -> None:
    """**내린 것은 「락 경합만 있는」 tick 뿐입니다.**

    lane 전이·기록 오류·shortlist 가 같이 있으면 그것이 신호입니다. 실측에서 이런 줄이
    24시간에 40건 있었는데, `attempt_status is None` 만 보고 내렸다면 같이 묻혔을 것입니다.
    """
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    note_id = parse_tsid("0K9GVJT2C4Q2A")

    with caplog.at_level(logging.INFO, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(
            DispatchTickReport(
                (DispatchNoteReport(note_id, lock_missed=True, lane_status=LaneStatus.ACTIVE),)
            )
        )
        observer.report_tick(
            DispatchTickReport(
                (
                    DispatchNoteReport(
                        note_id, lock_missed=True, cycle_record_error_type="RuntimeError"
                    ),
                )
            )
        )
        observer.report_tick(
            DispatchTickReport(
                (
                    DispatchNoteReport(
                        note_id,
                        lock_missed=True,
                        shortlist=ShortlistReport(size=3, unindexed=0, channels=()),
                    ),
                )
            )
        )

    assert _levels(caplog) == [logging.INFO, logging.INFO, logging.INFO]


def test_lock_경합_없이_비어있으면_줄이_아예_안_생긴다(caplog: Any) -> None:
    """`_idle` 은 `DEBUG` 로도 안 남깁니다 — 내려간 것과 없는 것을 섞지 않습니다."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    idle = DispatchNoteReport(parse_tsid("0K9GVJT2C4Q2A"))

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((idle,)))

    assert _levels(caplog) == []


def _levels(caplog: Any) -> list[int]:
    return [
        record.levelno for record in caplog.records if "실시간 dispatch 결과" in record.getMessage()
    ]


def test_실패한_구간은_성공과_같은_레벨로_안_찍힌다(caplog: Any) -> None:
    """`FAILED` 는 다시 들지만 그 구간의 분석이 늦습니다. 옛 `ABANDONED` 는 결과물에 구멍을
    뚫는 동안 아무도 못 봤습니다 (APP-645)."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    failed = DispatchNoteReport(
        parse_tsid("0K9GVJT2C4Q2A"),
        from_sequence=101,
        to_sequence=140,
        attempt_status=AttemptStatus.FAILED,
    )

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((failed,)))

    assert _levels(caplog) == [logging.WARNING]


def test_처리한_구간은_INFO다(caplog: Any) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    processed = DispatchNoteReport(
        parse_tsid("0K9GVJT2C4Q2A"), attempt_status=AttemptStatus.PROCESSED
    )

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((processed,)))

    assert _levels(caplog) == [logging.INFO]


def test_lane_차단은_ERROR이고_반복은_한_번만_올린다(caplog: Any) -> None:
    """막힌 note 는 discovery 에 계속 걸려 1초마다 같은 줄이 옵니다.

    그대로 ERROR 를 내면 한 회의가 하루 86,400줄을 쌓아 진짜 신호를 묻습니다.
    """
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    blocked = DispatchNoteReport(
        parse_tsid("0K9GVJT2C4Q2A"), lane_status=LaneStatus.BLOCKED_CONTRACT
    )

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((blocked,)))
        observer.report_tick(DispatchTickReport((blocked,)))
        observer.report_tick(DispatchTickReport((blocked,)))

    assert _levels(caplog) == [logging.ERROR, logging.DEBUG, logging.DEBUG]


def test_차단_상태가_바뀌면_다시_올린다(caplog: Any) -> None:
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    note_id = parse_tsid("0K9GVJT2C4Q2A")

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(
            DispatchTickReport((DispatchNoteReport(note_id, lane_status=LaneStatus.BLOCKED_AUTH),))
        )
        observer.report_tick(
            DispatchTickReport(
                (DispatchNoteReport(note_id, lane_status=LaneStatus.BLOCKED_CONTRACT),)
            )
        )

    assert _levels(caplog) == [logging.ERROR, logging.ERROR]


def test_차단이_풀린_note는_다음_차단을_다시_올린다(caplog: Any) -> None:
    """`BLOCKED_AUTH` 는 재기동으로 되살아납니다. 되살아난 뒤 또 막히면 그것은 새 사건입니다."""
    meter = RecordingMeter()
    observer = LiveDispatchObserver(cast(Meter, meter))
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    blocked = DispatchNoteReport(note_id, lane_status=LaneStatus.BLOCKED_AUTH)
    active = DispatchNoteReport(note_id, lane_status=LaneStatus.ACTIVE)

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((blocked,)))
        observer.report_tick(DispatchTickReport((active,)))
        observer.report_tick(DispatchTickReport((blocked,)))

    assert _levels(caplog) == [logging.ERROR, logging.INFO, logging.ERROR]


def _truncated_note() -> DispatchNoteReport:
    return DispatchNoteReport(
        parse_tsid("0K9GVJT2C4Q2A"),
        parse_tsid("0K9GVJT2C4Q2B"),
        1,
        1,
        BatchGate.TOKEN,
        AttemptStatus.PROCESSED,
        judge_truncated=3,
    )


def test_판정_상한에_잘린_물음_수가_로그에_남는다(caplog: Any) -> None:
    """잘린 물음의 명제는 판정 없이 통과하므로, 상한을 올릴 때를 이 수로 가립니다."""
    observer = LiveDispatchObserver(cast(Meter, RecordingMeter()))

    with caplog.at_level(logging.INFO):
        observer.report_tick(DispatchTickReport((_truncated_note(),)))

    assert "judge_truncated=3" in caplog.text


def test_판정_상한에_잘린_물음_수가_지표에_남는다() -> None:
    meter = RecordingMeter()

    LiveDispatchObserver(cast(Meter, meter)).report_tick(DispatchTickReport((_truncated_note(),)))

    assert meter.counters["heymoa.live_context.judge_truncated"].calls == [(3, {})]


def test_지운_노트의_404는_INFO이고_ERROR가_아니다(caplog: Any) -> None:
    """server 가 노트를 지웠고 삭제 표식이 있습니다. 경보를 울릴 일이 아닙니다 (APP-711)."""
    observer = LiveDispatchObserver(cast(Meter, RecordingMeter()))
    stopped = DispatchNoteReport(
        parse_tsid("0K9GVJT2C4Q2A"), lane_status=LaneStatus.STOPPED_NOT_FOUND, note_deleted=True
    )

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((stopped,)))
        observer.report_tick(DispatchTickReport((stopped,)))

    assert _levels(caplog) == [logging.INFO, logging.DEBUG]


def test_표식_없는_404는_WARN이고_ERROR가_아니다(caplog: Any) -> None:
    """삭제 메시지가 아직 안 온 정상 경합입니다. 빈도만 봅니다."""
    observer = LiveDispatchObserver(cast(Meter, RecordingMeter()))
    stopped = DispatchNoteReport(
        parse_tsid("0K9GVJT2C4Q2A"), lane_status=LaneStatus.STOPPED_NOT_FOUND
    )

    with caplog.at_level(logging.DEBUG, logger="heymoa.infrastructure.observability.live_dispatch"):
        observer.report_tick(DispatchTickReport((stopped,)))
        observer.report_tick(DispatchTickReport((stopped,)))

    assert _levels(caplog) == [logging.WARNING, logging.DEBUG]
