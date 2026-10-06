"""채점이 남긴 `claims.jsonl`·`rule-checks.jsonl` 에서 지표를 세는지 봅니다. 판정자는 도구 호출 대역입니다."""

import json
from pathlib import Path

from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.claims.sampling import ClaimSampling
from benchmarks.grading.grades import ClaimLog, ClaimRecord, RuleCheckRecord
from benchmarks.report.comparison.compare import compare
from benchmarks.report.measures.folder import measure_folder
from benchmarks.report.measures.measure import Measure
from benchmarks.report.measures.quality import rule_measures
from benchmarks.report.publication.contents import Sources
from benchmarks.report.publication.reading import build_publication
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import ToolRouteGateway
from tests.unit.benchmarks.grading.claims.fixtures.judged import (
    grade_recorded,
    reference_answers,
    summary_folder,
    tiny_datasets,
)
from tests.unit.benchmarks.report.folders import make_folder

MEETING = "synthetic-meeting-proposal-cases-22"
PROJECT = "synthetic-meeting-project-relation-cases-26"


def _named(measures: tuple[Measure, ...], name: str) -> Measure:
    return next(measure for measure in measures if measure.name == name)


async def _summary_measures(tmp_path: Path) -> tuple[Measure, ...]:
    datasets = tiny_datasets(tmp_path)
    folder = summary_folder(tmp_path)
    await grade_recorded(tmp_path, folder, datasets, ToolRouteGateway(reference_answers()))
    return measure_folder(folder, datasets).measures


async def test_회의_요약_폴더에서_주장_헛것률을_센다(tmp_path: Path) -> None:
    assert _named(await _summary_measures(tmp_path), "주장 헛것률").value == 0.0


async def test_회의_요약_폴더에서_정보_손실률을_센다(tmp_path: Path) -> None:
    assert _named(await _summary_measures(tmp_path), "정보 손실률").value == 1.0


async def test_전사가_뒷받침하지_않는_기준_주장은_기준_오류로_센다(tmp_path: Path) -> None:
    assert _named(await _summary_measures(tmp_path), "기준 주장 오류 수").value == 1.0


def test_주장_판정을_하지_않은_폴더에는_주장_지표_행이_없다(tmp_path: Path) -> None:
    folder = make_folder(tmp_path, "e1", grades=(5,))
    names = {measure.name for measure in measure_folder(folder, DATASETS).measures}
    assert "주장 헛것률" not in names


async def test_등급만_채점한_폴더에는_주장_지표_행이_없다(tmp_path: Path) -> None:
    datasets = tiny_datasets(tmp_path)
    folder = summary_folder(tmp_path)
    gateway = ToolRouteGateway(reference_answers())
    await grade_recorded(tmp_path, folder, datasets, gateway, ClaimSampling(cases=0))
    names = {measure.name for measure in measure_folder(folder, datasets).measures}
    assert "주장 헛것률" not in names


async def test_표본으로_판정한_주장_지표는_건너뛴_케이스를_사유에_적는다(tmp_path: Path) -> None:
    datasets = tiny_datasets(tmp_path)
    folder = summary_folder(tmp_path)
    await grade_recorded(tmp_path, folder, datasets, ToolRouteGateway(reference_answers()))
    summary = json.loads(ExperimentFolder(folder).grading.read_text(encoding="utf-8"))
    summary["claims"] |= {"skipped_cases": 2, "sample": {"cases": 1, "seed": 0}}
    ExperimentFolder(folder).grading.write_text(json.dumps(summary), encoding="utf-8")
    measure = _named(measure_folder(folder, datasets).measures, "주장 헛것률")
    assert "건너뛴 케이스 2" in measure.reason


def _check(verdict: str, *, needs_judge: bool = False) -> RuleCheckRecord:
    return RuleCheckRecord("baseline", "c", "rule", "row", verdict, "", needs_judge)


def test_판정자_몫인_규칙_판정은_통과로_세지_않는다() -> None:
    measures = rule_measures((_check("satisfied", needs_judge=True),))
    assert _named(measures, "규칙 통과 수").value == 0.0


def test_판정자_몫인_규칙_판정을_따로_센다() -> None:
    measures = rule_measures((_check("satisfied", needs_judge=True), _check("violation")))
    assert _named(measures, "규칙 판정자 몫 수").value == 1.0


def test_규칙_미적용을_따로_센다() -> None:
    assert _named(rule_measures((_check("not_applied"),)), "규칙 미적용 수").value == 1.0


def _relation_folder(root: Path, name: str, *, judged: bool) -> Path:
    folder = make_folder(root, name, workflow="project_relation", dataset=PROJECT)
    if judged:
        output = {
            "reason": "[1]",
            "status": "판정함",
            "label": "타당함",
            "confirmed_kind": None,
            "judgment_fit": "맞음",
            "conditions_fit": None,
            "evidence_numbers": [1],
        }
        record = ClaimRecord(
            "baseline", "c", "relation-1", "relation", "candidate", None, None, "판정함", "[1]",
            output, None, None,
        )  # fmt: skip
        log = ClaimLog(folder)
        log.reset()
        log.append(record)
    return folder


def _compared_names(tmp_path: Path, *, baseline_judged: bool) -> set[str]:
    baseline = _relation_folder(tmp_path, "e1", judged=baseline_judged)
    candidate = _relation_folder(tmp_path, "e2", judged=True)
    report = compare(baseline, candidate, DATASETS, notes={}, minimum_samples=100)
    return {line.candidate.name for line in report.lines}


def test_두_결과_모두_주장_판정이_있으면_비교_보고서에_싣는다(tmp_path: Path) -> None:
    assert "관계 타당성률" in _compared_names(tmp_path, baseline_judged=True)


def test_한쪽만_주장_판정이_있으면_비교_보고서에_싣지_않는다(tmp_path: Path) -> None:
    assert "관계 타당성률" not in _compared_names(tmp_path, baseline_judged=False)


def _summary_loss_folder(root: Path, baseline: Path) -> Path:
    """교차 자리 보고서에 쓸 합성 요약 손실 결과 폴더입니다."""
    folder = root / "summary-loss"
    experiment = Experiment.model_validate(
        {
            "name": "summary-loss",
            "kind": "comparison",
            "workflow": "summary_loss",
            "variable": "prompt",
            "dataset": "synthetic-meetings-2",
            "conditions": [{"name": "candidate"}],
            "baseline": {"lane": "analysis", "run": baseline.name, "code_rev": "aaaaaaa"},
            "criteria": {
                "question": "누적 명제 요약이 기준 요약을 보존했나",
                "metric": "정보 손실률",
                "unit": "기준 주장",
                "decision": "손실 원인을 확인합니다",
                "n_min": 1,
                "measurable": True,
                "baseline_measured": True,
            },
        }
    )
    directory = ExperimentFolder(folder)
    directory.open(experiment)
    ExperimentRecord(
        "summary-loss",
        2,
        "comparison",
        "summary_loss",
        "prompt",
        "synthetic-meetings-2",
        "record",
        1,
        started_at="2026-09-15T00:00:00+00:00",
    ).write(folder)
    log = ClaimLog(folder)
    log.reset()
    claim = "금요일에 배포합니다"
    label = {
        "reason": "[1]이 뒷받침합니다",
        "status": "판정함",
        "label": "인용이 뒷받침함",
        "evidence_numbers": [1],
    }
    coverage = {
        "reason": "후보 요약에서 빠졌습니다",
        "status": "판정함",
        "label": "빠짐",
        "sentence_numbers": [],
    }
    pair = {"result": "승리", "winner": "candidate", "answers": []}
    log.append(
        ClaimRecord(
            "candidate",
            "c",
            "reference",
            "label",
            "reference",
            "claim-1",
            claim,
            "판정함",
            "[1]",
            label,
            None,
            None,
        )  # fmt: skip
    )
    log.append(
        ClaimRecord(
            "candidate",
            "c",
            "reference",
            "coverage",
            "reference",
            "claim-1",
            claim,
            "판정함",
            "빠짐",
            coverage,
            None,
            None,
            True,
        )  # fmt: skip
    )
    log.append(
        ClaimRecord(
            "candidate",
            "c",
            "summary-pair",
            "pair",
            "candidate",
            None,
            None,
            "판정함",
            "승리",
            pair,
            None,
            None,
        )  # fmt: skip
    )
    return folder


def test_교차_자리_결과_폴더가_손실_원인과_짝비교를_보고한다(tmp_path: Path) -> None:
    baseline = make_folder(tmp_path, "analysis-baseline", workflow="analysis")
    candidate = _summary_loss_folder(tmp_path, baseline)
    report = compare(baseline, candidate, DATASETS, notes={}, minimum_samples=1)
    names = {line.candidate.name for line in report.lines}
    assert "손실 원인: 요약 단계 누락 비율" in names
    assert "요약 짝비교 후보 선호율" in names


def test_교차_자리_결과_폴더로_연구_보고서를_조립한다(tmp_path: Path) -> None:
    baseline = make_folder(tmp_path, "analysis-baseline", workflow="analysis")
    candidate = _summary_loss_folder(tmp_path, baseline)
    publication = build_publication(
        Sources(candidate, baseline),
        datasets=DATASETS,
        notes={},
        settings=load_settings(DEFAULT_SETTINGS),
    )
    assert publication.alignment is not None
