"""명제 변경 피드 관측 — 무엇을 남기고 무엇을 접는가.

**주기가 5초라 빈 tick 로그는 하루 17,000줄입니다.** 그 안에 진짜 신호가 묻힙니다.
"""

import logging
from typing import Any, cast

from opentelemetry.metrics import Meter

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.proposal_changes import FeedNoteReport, FeedTickReport
from heymoa.infrastructure.observability.proposal_changes import ProposalChangeObserver

NOTE = parse_tsid("0K9GVJT2C4Q2A")


class Counter:
    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[str, Any]]] = []

    def add(self, value: int, attributes: dict[str, Any] | None = None) -> None:
        self.calls.append((value, attributes or {}))


class Histogram:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def record(self, value: int, attributes: dict[str, Any] | None = None) -> None:
        self.calls.append(value)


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


def _observer(meter: RecordingMeter) -> ProposalChangeObserver:
    return ProposalChangeObserver(cast(Meter, meter))


def test_소비도_실패도_없는_회의는_로그를_안_냅니다(caplog: Any) -> None:
    """5초마다 도는 주기라 활성 회의 수만큼 빈 줄이 쌓입니다."""
    meter = RecordingMeter()

    with caplog.at_level(logging.INFO):
        _observer(meter).report_tick(FeedTickReport((FeedNoteReport(NOTE),)))

    assert caplog.records == []


def test_로그를_접어도_지표는_그대로_셉니다() -> None:
    """개수를 잃으면 접은 것이 아니라 버린 것입니다."""
    meter = RecordingMeter()

    _observer(meter).report_tick(FeedTickReport((FeedNoteReport(NOTE),)))

    assert len(meter.counters["heymoa.candidate_feed.note"].calls) == 1


def test_소비가_있으면_로그를_냅니다(caplog: Any) -> None:
    meter = RecordingMeter()

    with caplog.at_level(logging.INFO):
        _observer(meter).report_tick(FeedTickReport((FeedNoteReport(NOTE, drained=3),)))

    assert "drained=3" in caplog.text


def test_주기_소요를_로그에_싣습니다(caplog: Any) -> None:
    """**성공·건수만으로는 6초짜리 HTTP 지연이 안 보입니다.**"""
    meter = RecordingMeter()
    report = FeedTickReport((FeedNoteReport(NOTE, drained=3),), elapsed_ms=6000)

    with caplog.at_level(logging.INFO):
        _observer(meter).report_tick(report)

    assert "elapsed_ms=6000" in caplog.text


def test_주기_소요를_지표로_남깁니다() -> None:
    """로그는 활동이 있을 때만 나므로 분포는 지표가 들고 있어야 합니다."""
    meter = RecordingMeter()

    _observer(meter).report_tick(FeedTickReport((), elapsed_ms=120))

    assert meter.histograms["heymoa.candidate_feed.tick.duration"].calls == [120]


def test_실패는_소비가_없어도_로그를_냅니다(caplog: Any) -> None:
    meter = RecordingMeter()
    report = FeedTickReport((FeedNoteReport(NOTE, error_type="LiveContractError"),))

    with caplog.at_level(logging.INFO):
        _observer(meter).report_tick(report)

    assert "LiveContractError" in caplog.text


def test_다른_인스턴스에_양보한_회의를_실패와_갈라_셉니다() -> None:
    """**인스턴스가 둘이면 매 주기 나는 일입니다.** 실패에 섞이면 경합이 장애로 보이고,
    안 세면 잠금이 실제로 겹침을 막고 있는지 운영에서 못 봅니다."""
    meter = RecordingMeter()

    _observer(meter).report_tick(FeedTickReport((FeedNoteReport(NOTE, lock_missed=True),)))

    [(_, attributes)] = meter.counters["heymoa.candidate_feed.note"].calls
    assert (attributes["lock_missed"], attributes["error_type"]) == (True, "none")
