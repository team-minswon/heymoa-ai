"""실행 폴더 하나에서 지표를 셉니다.

**결측을 0 으로 세지 않습니다.** 유효 범위 밖 단위는 분모에서 빼고 사유를 붙이며, 이 이슈에서 셀 수
없는 지표도 행을 두고 사유를 적습니다. 빈 칸을 0 으로 채우면 안 잰 것이 잘한 것처럼 보입니다.

**비용의 정본은 실비입니다.** 실비가 안 온 호출은 그 실행의 호출당 추정으로 채우고 그 수를 붙입니다.
추정은 막는 데 맞춘 최고가라 그대로 지표로 쓰면 부풀립니다.
"""

import json
import re
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from benchmarks.datasets.card import load_card
from benchmarks.datasets.references import load_references
from benchmarks.experiment.definition import (
    INITIAL_BANDS,
    MINIMUM_SAMPLES,
    Workflow,
    load_experiment,
)
from benchmarks.experiment.manifest import NOT_BILLED, ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import GradeLog, GradeRecord
from benchmarks.grading.rubric import FixTag

__all__ = ["BANDS", "Band", "Measure", "Measured", "is_short", "load_bands", "measure_folder"]

BANDS = Path(__file__).with_name(INITIAL_BANDS)

_LANGUAGE = re.compile(r"language:\s*(\w+)")


class Band(BaseModel):
    """지표 하나의 해석 구간입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    good: float
    bad: float
    higher_is_better: bool
    relative: bool = False
    source: str

    def verdict(self, value: float) -> str:
        """양호·주의·불량 중 하나입니다."""
        if self.higher_is_better:
            return "양호" if value >= self.good else "불량" if value < self.bad else "주의"
        return "양호" if value <= self.good else "불량" if value > self.bad else "주의"


def load_bands(path: Path = BANDS) -> dict[str, Band]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {name: Band.model_validate(band) for name, band in raw.items()}


@dataclass(frozen=True, slots=True)
class Measure:
    """지표 하나의 값입니다."""

    name: str
    layer: int
    unit: str
    value: float | None
    """셀 수 없으면 해당 없음이고, 그 사유가 `reason` 에 있습니다."""

    valid: int
    """분모에 든 단위 수입니다."""

    missing: int
    """결측으로 뺀 단위 수입니다."""

    reason: str = ""
    samples: int | None = None
    """표본 하한을 잴 관측 수입니다. 분모가 관측이 아닌 지표(토큰 비율)만 따로 적고, 비면 `valid` 를 씁니다."""


@dataclass(frozen=True, slots=True)
class Measured:
    """실행 폴더 하나에서 센 것 전부입니다."""

    folder: str
    run: str
    workflow: str
    dataset: str
    mode: str
    language: str
    bands: str
    """정의가 사전등록한 구간 파일 이름입니다."""

    bands_reason: str | None
    verification: str
    """판정자 검증 상태입니다. 검증됨·미검증·검증 안 함 중 하나입니다."""

    judge_check: dict[str, Any] | None
    """`verification.json` 그대로입니다. 보고서가 잡음 바닥·앵커·주입별 반응을 여기서 옮깁니다."""

    measures: tuple[Measure, ...]


def measure_folder(folder: Path, datasets: Path) -> Measured:
    """폴더의 manifest·records·grades·grading 을 읽어 지표를 셉니다. 모델을 부르지 않습니다."""
    experiment = load_experiment(folder / "definition.yaml")
    record = ExperimentRecord.read(folder)
    grades = GradeLog(folder).read()
    grading = _grading(folder)
    workflow = experiment.workflow
    measures = (
        *_structure(record, grading),
        *_quality(grades, workflow),
        *_not_computed(workflow, datasets, experiment.dataset),
        _latency(workflow, record.mode),
        *(_violations(folder) if workflow is Workflow.LIVE else ()),
    )
    check = _judge_check(folder)
    return Measured(
        folder.name,
        record.run,
        record.workflow,
        record.dataset,
        record.mode,
        _language(datasets, experiment.dataset),
        experiment.bands,
        experiment.bands_reason,
        _verification(check),
        check,
        measures,
    )


def _grading(folder: Path) -> dict[str, Any] | None:
    path = folder / "grading.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _judge_check(folder: Path) -> dict[str, Any] | None:
    path = folder / "verification.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _verification(check: dict[str, Any] | None) -> str:
    if check is None:
        return "검증 안 함"
    return "검증됨" if check.get("verified") else "미검증"


def _language(datasets: Path, dataset: str) -> str:
    found = _LANGUAGE.search(load_card(dataset, root=datasets).description)
    return found.group(1) if found else "미상"


def _structure(record: ExperimentRecord, grading: dict[str, Any] | None) -> tuple[Measure, ...]:
    ran = record.actual + record.failed
    failures = record.failed + record.aborted
    product: dict[str, Any] = dict(record.usage.get("product", {}))
    return (
        Measure("실패율", 0, "케이스", _ratio(failures, record.expected), record.expected, 0),
        _cost("케이스당 비용", "케이스", product, ran),
        _tokens(product, ran),
        _cache_ratio(record.mode, product, ran),
        _judge_cost(grading),
        Measure("결측 건수", 0, "케이스", float(record.aborted), record.expected, record.aborted),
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
    tokens = _ratio(int(product.get("input_tokens", 0)), cases)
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
        _ratio(int(product.get("cache_read_tokens", 0)), inputs),
        inputs,
        0,
        samples=cases,
    )


def _quality(grades: tuple[GradeRecord, ...], workflow: Workflow) -> tuple[Measure, ...]:
    if not grades:
        return tuple(
            Measure(name, 2, "판정 단위", None, 0, 0, "채점 안 함") for name in _QUALITY_NAMES
        )
    valid = [grade for grade in grades if grade.grade is not None]
    missing = len(grades) - len(valid)
    count = len(valid)
    values = [grade.grade or 0 for grade in valid]

    def share(predicate: Any) -> Measure:
        return Measure(
            "", 2, "판정 단위", _ratio(sum(1 for g in valid if predicate(g)), count), count, missing
        )

    kind = (
        _named(share(lambda g: g.fix_tag == FixTag.KIND.value), "종류 오류율")
        if workflow in (Workflow.ANALYSIS, Workflow.LIVE)
        else Measure("종류 오류율", 2, "판정 단위", None, 0, 0, "채팅에는 종류가 없음")
    )
    return (
        _named(share(lambda g: g.grade >= 4), "채택률"),
        Measure("등급 평균", 2, "판정 단위", _ratio(sum(values), count), count, missing),
        _named(share(lambda g: g.grade == 1), "폐기율"),
        _named(share(lambda g: g.grade == 1 and g.fix_tag == FixTag.EVIDENCE.value), "헛것률"),
        _misattribution(valid, missing, workflow),
        kind,
    )


_QUALITY_NAMES = ("채택률", "등급 평균", "폐기율", "헛것률", "오귀속률", "종류 오류율")


def _named(measure: Measure, name: str) -> Measure:
    return Measure(name, measure.layer, measure.unit, measure.value, measure.valid, measure.missing)


_OWNERLESS = "overview-"
"""담당이 없는 회의 분석 섹션의 판정 단위 접두사입니다(`benchmarks/grading/subjects.py`)."""


def _misattribution(valid: list[GradeRecord], missing: int, workflow: Workflow) -> Measure:
    """담당 태그의 비율입니다. spec 은 담당이 있는 항목만 유효로 셉니다 — 담당 없는 개요를 넣으면 희석됩니다."""
    if workflow is Workflow.LIVE:
        return Measure(
            "오귀속률", 2, "판정 단위", None, 0, 0, "실시간 배치에는 담당 판정 단위가 없음"
        )
    owned = [grade for grade in valid if not grade.unit_id.startswith(_OWNERLESS)]
    excluded = len(valid) - len(owned)
    wrong = sum(1 for grade in owned if grade.fix_tag == FixTag.OWNER.value)
    reason = f"담당 없는 개요 항목 {excluded}건은 뺌" if excluded else ""
    value = _ratio(wrong, len(owned))
    return Measure("오귀속률", 2, "판정 단위", value, len(owned), missing + excluded, reason)


def _not_computed(workflow: Workflow, datasets: Path, dataset: str) -> tuple[Measure, ...]:
    """이 이슈에서 셀 수 없는 지표입니다. 행을 두고 사유를 적습니다."""
    if workflow is Workflow.LIVE:
        reason = "명제가 배치 사이에 안 쌓이는 스모크 adapter 라 셀 수 없음"
        return (
            Measure("안 이음률", 2, "배치", None, 0, 0, reason),
            Measure("안 고침률", 2, "배치", None, 0, 0, reason),
            Measure("놓침률", 2, "참조 명제", None, 0, 0, "참조 명제 없음"),
        )
    if workflow is Workflow.ANALYSIS:
        references = load_references(load_card(dataset, root=datasets), root=datasets)
        reason = "참조 대응 판정이 아직 없음" if references else "참조 없음"
        return (Measure("놓침률", 2, "참조 항목", None, 0, 0, reason),)
    return (
        Measure("도구 정확도", 2, "턴", None, 0, 0, "아직 계산하지 않음. 규칙 게이트가 맡음"),
        Measure("거절 오류율", 2, "턴", None, 0, 0, "아직 계산하지 않음. 규칙 게이트가 맡음"),
    )


def _violations(folder: Path) -> tuple[Measure, ...]:
    """모델 출력 중 계약을 어겨 버린 비율입니다. 규칙 층이라 판정자를 안 거칩니다."""
    batches = [
        batch
        for row in ExperimentFolder(folder).rows()
        for batch in row.get("batches", [])
        if "changes" in batch
    ]
    drops = sum(int(batch["drops"]) for batch in batches)
    outputs = sum(int(batch["raw_delta_count"]) for batch in batches)
    return (Measure("원장 위반률", 1, "모델 출력", _ratio(drops, outputs), outputs, 0),)


_LATENCY = {
    Workflow.CHAT: "채팅 첫 토큰 p95",
    Workflow.ANALYSIS: "분석 섹션 지연 p95",
    Workflow.LIVE: "실시간 cycle 지연 p95",
}

_LATENCY_GAP = {
    Workflow.CHAT: "녹음 transport 가 응답 전체를 받은 뒤 넘겨 first_token_ms 가 생성 끝까지 밀림",
    Workflow.ANALYSIS: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
    Workflow.LIVE: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
}
"""자리마다 지연을 못 재는 이유입니다. 재려면 스트리밍 전달 시점을 보존하는 transport 와 adapter 계측이 필요합니다."""


def _latency(workflow: Workflow, mode: str) -> Measure:
    """spec 층 0 의 지연 p95 입니다. 이 하네스가 충실히 잴 수 없어 셋 다 사유를 붙인 결측입니다.

    **채팅 첫 토큰도 계산하지 않습니다.** 녹음·실황 transport 가 응답 전체를 받은 뒤 SDK 에 넘겨, 기록된
    `first_token_ms` 에 뒤 토큰 생성 시간이 섞입니다. 그대로 재면 답이 길어진 것을 반응이 느려진 것으로 판정합니다.
    """
    name = _LATENCY[workflow]
    if mode == "replay":
        return Measure(name, 0, "ms", None, 0, 0, "재생")
    return Measure(name, 0, "ms", None, 0, 0, _LATENCY_GAP[workflow])


def _ratio(part: int | float, whole: int | float) -> float | None:
    return float(part) / float(whole) if whole else None


def is_short(measure: Measure) -> bool:
    """표본 하한 아래인가입니다. 그 값은 후보 판정에 쓰지 않습니다."""
    observed = measure.valid if measure.samples is None else measure.samples
    return measure.value is not None and observed < MINIMUM_SAMPLES
