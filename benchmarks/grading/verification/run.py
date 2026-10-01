"""판정자를 실험에 쓰기 전에 확인합니다. 셋입니다 — 잡음 바닥, 회귀 주입 반응, 앵커 재현.

전부 제품 실패 유형에 묶여 있고 제품 모델은 부르지 않습니다. 판정자와 앵커 주석 모델의 호출은 채점과 같은
계측을 지나고 원장 키는 `<실험>:verify` 입니다. **먼저 `grade` 로 채점한 폴더에서만 돕니다** — 잡음 바닥은
두 번째 채점과 비교하고, 주입의 기준은 원래 채점의 등급입니다.

앵커는 `--anchors` 로 주거나, 안 주면 두 계열 주석 모델이 후보를 따로 매겨 일치한 것을 확정해 폴더의
`anchors.jsonl` 에 남깁니다. 끝나면 두 주석이 갈린 것·1·5 경계·불확실 표시·주입을 못 잡은 단위를 사람 큐에 씁니다.
"""

from pathlib import Path

import httpx

from benchmarks.budget.meter import Budget, Meter
from benchmarks.cassette.store import Mode
from benchmarks.cassette.transport import Gateway, Touched
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import GradeLog, GradeRecord
from benchmarks.grading.run import Graded, judge_meter, judging, load_graded
from benchmarks.grading.verification.anchors import (
    Anchor,
    AnchorCheck,
    check_anchors,
    confirm_anchors,
    read_anchors,
    write_anchors,
)
from benchmarks.grading.verification.injections import INJECTIONS
from benchmarks.grading.verification.noise import grade_until_refused, noise_floor
from benchmarks.grading.verification.reaction import (
    InjectionReaction,
    ReactionBaseline,
    check_injection,
)
from benchmarks.grading.verification.state import Verification, write_verification
from benchmarks.review.agreement import measure_agreement
from benchmarks.review.annotation import AnchorAnnotation
from benchmarks.review.candidates import annotate_candidates
from benchmarks.review.queue import select_review_items, write_review_queue
from benchmarks.settings import BenchmarkSettings, JudgeSource, ReviewQueueSettings

__all__ = ["verify_judge"]

_INTERRUPTED = "검증이 끝나기 전에 중단됐습니다"


async def verify_judge(
    folder: Path,
    datasets: Path,
    *,
    settings: BenchmarkSettings,
    budget: Budget | None,
    gateway: Gateway = httpx.AsyncHTTPTransport,
    anchors: Path | None = None,
) -> Verification:
    """채점한 폴더로 판정자를 검증하고 `verification.json` 과 사람 큐에 남깁니다.

    Args:
        budget: 게이트웨이 호출의 상한입니다. Codex 판정자에 앵커를 주면 게이트웨이를 안 불러 비웁니다.
        anchors: 등급을 아는 산출의 jsonl 입니다. 비우면 두 계열 주석 모델이 앵커를 확정합니다.

    Raises:
        ValueError: 아직 채점하지 않았거나, 채점한 판정자를 알 수 없거나 그와 다른 모델로 검증하려 합니다.
            앵커를 만들어야 하는데 주석 모델이 판정자와 같은 계열이거나, 게이트웨이를 부르는데 예산이 없습니다.
    """
    if anchors is None:
        settings.require_annotators_apart_from_judge_in_use()
    if budget is None and not (settings.judge_source is JudgeSource.CODEX and anchors is not None):
        raise ValueError("게이트웨이를 부르는 검증은 예산 없이 돌지 않습니다")
    # 30줄을 넘깁니다. 중단돼도 이미 잰 결과를 finally 가 남기려면 결과가 이 함수의 지역 변수에 있어야 합니다.
    thresholds = settings.verification
    graded = load_graded(folder, datasets, settings.grading)
    first = _read_first_grading(folder, settings.judge_in_use.model)
    meter = judge_meter(graded, "verify", budget)
    _remove_previous(ExperimentFolder(folder))
    floor: float | None = None
    reactions: list[InjectionReaction] = []
    anchor_checks: tuple[AnchorCheck, ...] = ()
    annotations: tuple[AnchorAnnotation, ...] = ()
    finished = False
    try:
        # 잡음 바닥은 같은 입력으로 판정자를 실제로 다시 불러 재므로 채점 녹음을 재생하지도 덮지도 않습니다.
        async with judging(
            graded,
            settings=settings,
            meter=meter,
            gateway=gateway,
            mode=Mode.LIVE,
            touched=Touched(),
        ) as judge:
            second = await grade_until_refused(graded, judge, meter, graded.ok_rows())
            floor = noise_floor(first, second)
            baseline = ReactionBaseline(
                first,
                floor,
                thresholds.reaction_gap,
                thresholds.gate_flip_share,
                thresholds.gate_flip_lower,
                thresholds.gate_false_alarm,
            )
            for injection in INJECTIONS:
                if meter.refusal is not None:
                    break
                reactions.append(await check_injection(graded, judge, meter, injection, baseline))
            known, annotations = await _collect_anchors(graded, settings, meter, gateway, anchors)
            anchor_checks = await check_anchors(judge, known, thresholds.anchor_tolerance)
        _record_review_queue(folder, annotations, reactions, settings.review_queue)
        finished = True
    finally:
        stopped = meter.refusal or ""
        if not finished:
            stopped = f"{_INTERRUPTED}: {meter.refusal}" if meter.refusal else _INTERRUPTED
        checks = tuple(reaction.check for reaction in reactions)
        agreement = measure_agreement(annotations) if annotations else None
        ceiling = thresholds.noise_ceiling
        result = Verification(floor, ceiling, anchor_checks, checks, stopped, agreement)
        write_verification(folder, result, meter, settings.judge_in_use.model)
    return result


def _remove_previous(directory: ExperimentFolder) -> None:
    """앞 검증과 사람 큐는 다시 검증하는 동안 이 폴더의 것이 아닙니다. 검증은 어떻게 끝나든 이번 결과로 채웁니다."""
    for stale in (directory.verification, directory.review_queue):
        stale.unlink(missing_ok=True)


async def _collect_anchors(
    graded: Graded,
    settings: BenchmarkSettings,
    meter: Meter,
    gateway: Gateway,
    anchors: Path | None,
) -> tuple[tuple[Anchor, ...], tuple[AnchorAnnotation, ...]]:
    """`--anchors` 를 주면 그 앵커를 씁니다. 안 주면 두 계열 주석이 확정한 앵커를 만들어 폴더에 남깁니다."""
    if anchors is not None:
        return read_anchors(anchors), ()
    annotations = await annotate_candidates(
        graded, settings.annotation, meter=meter, gateway=gateway
    )
    subjects = {
        (row["condition"], row["case_id"], subject.unit_id): subject
        for row, subject in graded.units(graded.ok_rows())
    }
    markers = settings.review_queue.uncertainty_markers
    confirmed = confirm_anchors(annotations, subjects, markers)
    write_anchors(ExperimentFolder(graded.folder).anchors, confirmed)
    return confirmed, annotations


def _record_review_queue(
    folder: Path,
    annotations: tuple[AnchorAnnotation, ...],
    reactions: list[InjectionReaction],
    settings: ReviewQueueSettings,
) -> None:
    injected = [unit for reaction in reactions for unit in reaction.units]
    write_review_queue(folder, select_review_items(annotations, injected, settings))


def _read_first_grading(folder: Path, judge_model: str) -> tuple[GradeRecord, ...]:
    """검증의 기준인 첫 채점입니다.

    Raises:
        ValueError: 아직 채점하지 않았거나, 채점한 판정자를 알 수 없거나 검증할 판정자와 다릅니다.
    """
    first = GradeLog(folder).read()
    if not first:
        raise ValueError("먼저 grade 로 채점해야 합니다. 잡음 바닥은 두 번째 채점과 비교합니다")
    graded_by = _read_grading_judge(folder)
    if graded_by is None:
        raise ValueError(
            "채점한 판정자를 알 수 없습니다(grading.json 이 없거나 판정자가 비었습니다). 다시 채점하세요"
        )
    if graded_by != judge_model:
        raise ValueError(
            f"채점한 판정자({graded_by})와 검증할 판정자({judge_model})가 다릅니다. "
            "같은 판정자로 다시 채점하거나 --judge-model 을 맞추세요"
        )
    return first


def _read_grading_judge(folder: Path) -> str | None:
    """이 폴더를 채점한 판정자입니다. 두 판정자의 차이를 잡음으로 세지 않으려고 대조합니다."""
    grading = ExperimentFolder(folder).read_grading()
    model = grading.get("judge_model") if grading is not None else None
    return model if isinstance(model, str) else None
