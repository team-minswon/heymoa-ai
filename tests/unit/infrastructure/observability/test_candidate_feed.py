"""후보 피드 관측 — 무엇을 남기고 무엇을 접는가.

**주기가 5초라 빈 tick 로그는 하루 17,000줄입니다.** 그 안에 진짜 신호가 묻힙니다.
"""

import logging
from typing import Any, cast

from opentelemetry.metrics import Meter

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.candidate_feed import FeedNoteReport, FeedTickReport
from heymoa.infrastructure.observability.candidate_feed import CandidateFeedObserver

NOTE = parse_tsid("0K9GVJT2C4Q2A")


class Counter:
    def __init__(self) -> None:
        self.calls: list[tuple[int, dict[str, Any]]] = []

    def add(self, value: int, attributes: dict[str, Any] | None = None) -> None:
        self.calls.append((value, attributes or {}))


class RecordingMeter:
    def __init__(self) -> None:
        self.counters: dict[str, Counter] = {}

    def create_counter(self, name: str, **_: object) -> Counter:
        counter = Counter()
        self.counters[name] = counter
        return counter


def _observer(meter: RecordingMeter) -> CandidateFeedObserver:
    return CandidateFeedObserver(cast(Meter, meter))


def test_소비도_실패도_없는_회의는_로그를_안_냅니다(caplog: Any) -> None:
    """5초마다 도는 주기라 활성 회의 수만큼 빈 줄이 쌓입니다."""
    meter = RecordingMeter()

    with caplog.at_level(logging.INFO):
        _observer(meter).report(FeedTickReport((FeedNoteReport(NOTE),)))

    assert caplog.records == []


def test_로그를_접어도_지표는_그대로_셉니다() -> None:
    """개수를 잃으면 접은 것이 아니라 버린 것입니다."""
    meter = RecordingMeter()

    _observer(meter).report(FeedTickReport((FeedNoteReport(NOTE),)))

    assert len(meter.counters["heymoa.candidate_feed.note"].calls) == 1


def test_소비가_있으면_로그를_냅니다(caplog: Any) -> None:
    meter = RecordingMeter()

    with caplog.at_level(logging.INFO):
        _observer(meter).report(FeedTickReport((FeedNoteReport(NOTE, drained=3),)))

    assert "drained=3" in caplog.text


def test_실패는_소비가_없어도_로그를_냅니다(caplog: Any) -> None:
    meter = RecordingMeter()
    report = FeedTickReport((FeedNoteReport(NOTE, error_type="LiveContractError"),))

    with caplog.at_level(logging.INFO):
        _observer(meter).report(report)

    assert "LiveContractError" in caplog.text
