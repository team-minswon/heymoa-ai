"""층 0 구조 지표입니다. 실패율·결측 건수와 비용·입력 토큰·캐시 읽기 비율을 셉니다.

**비용의 정본은 실비입니다.** 실비가 안 온 호출은 그 실행의 호출당 추정으로 채우고 그 수를 붙입니다.
추정은 막는 데 맞춘 최고가라 그대로 지표로 쓰면 부풀립니다.
"""

from dataclasses import replace
from decimal import Decimal
from typing import Any

from benchmarks.experiment.manifest import NOT_BILLED, ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.meeting.outputs import region_result
from benchmarks.report.measures.measure import Measure, ratio
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion

__all__ = ["fallback_measures", "structure_measures"]


def structure_measures(
    record: ExperimentRecord, grading: dict[str, Any] | None
) -> tuple[Measure, ...]:
    ran = record.actual + record.failed
    failures = record.failed + record.aborted
    product: dict[str, Any] = dict(record.usage.get("product", {}))
    return (
        Measure("실패율", 0, "케이스", ratio(failures, record.expected), record.expected, 0),
        _cost("케이스당 비용", "케이스", product, ran),
        _tokens(product, ran),
        _cache_ratio(record.mode, product, ran),
        _judge_cost(grading),
        Measure("결측 건수", 0, "케이스", float(record.aborted), record.expected, record.aborted),
    )


def fallback_measures(directory: ExperimentFolder) -> tuple[Measure, ...]:
    """회의 요약 기록의 `agenda` 에서 안건 확정·해석·회의 정리가 대체로 끝난 수와 버린 해석 항목 수를 셉니다.

    대체는 영역으로는 성공이라 등급·주장 판정에 실패로 드러나지 않아 채점 없이 기록에서 셉니다. 요약이 성공했는데
    `agenda` 가 없는 줄은 셀 수 없어 결측이고, 결측이 있거나 셀 줄이 없으면 0 이 아니라 값을 비웁니다.
    """
    summarized = [
        row for row in directory.rows() if region_result(row, AnalysisRegion.SUMMARY) is not None
    ]
    agendas = [row["agenda"] for row in summarized if "agenda" in row]
    missing = len(summarized) - len(agendas)
    fallbacks = sum(
        (agenda["segmentation"] is not None)
        + sum(reading is not None for reading in agenda["readings"])
        + (agenda["overview"] is not None)
        for agenda in agendas
    )
    dropped = sum(int(agenda["dropped_readings"]) for agenda in agendas)
    reason = (
        f"요약이 성공했는데 대체 기록이 없는 회의 {missing}개"
        if missing
        else ("" if agendas else "요약이 성공한 회의가 없음")
    )
    countable = bool(agendas) and not missing
    return tuple(
        Measure(name, 0, "회의", float(value) if countable else None, len(agendas), missing, reason)
        for name, value in (("대체 발생 수", fallbacks), ("버린 해석 항목 수", dropped))
    )


def _cost(name: str, unit: str, usage: dict[str, Any], count: int) -> Measure:
    """실비 합을 `count` 로 나눕니다. 실비가 안 온 호출은 그 호출의 추정으로 채웁니다."""
    actual = usage.get("actual_usd")
    if actual in (None, NOT_BILLED) or count == 0:
        return Measure(name, 0, unit, None, count, 0, "과금 없음")
    unreadable = int(usage.get("unreadable_calls", 0))
    if unreadable:
        return Measure(name, 0, unit, None, count, unreadable, _unreadable(unreadable))
    without = int(usage.get("calls_without_actual", 0))
    filled = Decimal(str(actual))
    if without:
        estimated = usage.get("estimated_without_actual_usd")
        if estimated in (None, NOT_BILLED):
            missing = f"실비가 안 온 {without}회의 추정 합이 기록에 없음"
            return Measure(name, 0, unit, None, count, without, missing)
        filled += Decimal(str(estimated))
    reason = f"실비가 안 온 {without}회를 그 호출의 추정으로 채움" if without else ""
    return Measure(name, 0, unit, float(filled / count), count, without, reason)


def _tokens(product: dict[str, Any], cases: int) -> Measure:
    unreadable = int(product.get("unreadable_calls", 0))
    if unreadable:
        return Measure(
            "케이스당 입력 토큰", 0, "케이스", None, cases, unreadable, _unreadable(unreadable)
        )
    tokens = ratio(int(product.get("input_tokens", 0)), cases)
    return Measure("케이스당 입력 토큰", 0, "케이스", tokens, cases, 0)


def _judge_cost(grading: dict[str, Any] | None) -> Measure:
    if grading is None:
        return Measure("판정자 비용", 0, "실행", None, 0, 0, "채점 안 함")
    measure = _cost("판정자 비용", "실행", grading.get("usage", {}).get("judge", {}), 1)
    stopped = grading.get("stopped_by")
    return replace(measure, reason=f"채점 멈춤: {stopped}") if stopped else measure


def _unreadable(calls: int) -> str:
    """사용량을 못 읽은 호출이 있으면 합이 모자라 0 이나 평균으로 채우지 않고 결측으로 둡니다."""
    return f"사용량을 못 읽은 호출 {calls}회"


def _cache_ratio(mode: str, product: dict[str, Any], cases: int) -> Measure:
    if mode == "replay":
        return Measure("캐시 읽기 비율", 0, "토큰", None, 0, 0, "재생")
    unreadable = int(product.get("unreadable_calls", 0))
    if unreadable:
        return Measure("캐시 읽기 비율", 0, "토큰", None, 0, unreadable, _unreadable(unreadable))
    inputs = int(product.get("input_tokens", 0))
    return Measure(
        "캐시 읽기 비율",
        0,
        "토큰",
        ratio(int(product.get("cache_read_tokens", 0)), inputs),
        inputs,
        0,
        samples=cases,
    )
