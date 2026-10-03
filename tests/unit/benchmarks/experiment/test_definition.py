from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from benchmarks.experiment.definition import Experiment, Variable, Workflow, load_experiment
from tests.paths import ROOT

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "live-prompt.yaml"


def _definition(**overrides: Any) -> dict[str, Any]:
    """규격을 지킨 정의입니다. 어긴 자리만 덮습니다."""
    return dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))) | overrides


def test_예시_정의를_읽는다() -> None:
    assert load_experiment(EXAMPLE).workflow is Workflow.LIVE


def test_바꾸는_것이_하나다() -> None:
    assert load_experiment(EXAMPLE).variable is Variable.PROMPT


def test_기준선은_덮어쓰는_것이_없다() -> None:
    assert load_experiment(EXAMPLE).conditions[0].overrides == {}


def test_비교인데_조건이_하나면_거부한다() -> None:
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(conditions=[{"name": "혼자"}]))


def test_상한이_0_이하면_거부한다() -> None:
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(max_usd="0"))


def test_상한은_문자열로_적어도_정확히_읽는다() -> None:
    assert Experiment.model_validate(_definition(max_usd="0.1")).max_usd == Decimal("0.1")


def test_표본_수가_1_미만이면_거부한다() -> None:
    criteria = dict(_definition()["criteria"]) | {"n_min": 0}
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(criteria=criteria))


def test_판정_기준_필드가_빠지면_거부한다() -> None:
    criteria = {k: v for k, v in dict(_definition()["criteria"]).items() if k != "decision"}
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(criteria=criteria))


def test_모르는_필드는_거부한다() -> None:
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(낯선=1))


def test_조건_이름이_겹치면_거부한다() -> None:
    definition = dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8")))
    definition["conditions"] = [
        {"name": "baseline"},
        {"name": "baseline", "overrides": {"live.context.effort": "low"}},
    ]
    with pytest.raises(ValidationError, match="겹칩니다"):
        Experiment.model_validate(definition)


def test_케이스_수_상한은_0보다_커야_한다() -> None:
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(max_cases=0))


def test_초기값이_아닌_구간은_이유가_없으면_거부한다() -> None:
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(bands="bands-tuned.yaml"))


_REFERENCE = {"lane": "live", "run": "e001-live-prompt-2026-09-14-live", "code_rev": "c4727bc8"}


def test_판정_기준_없는_기준선_참조_정의는_거부한다() -> None:
    definition = _definition(conditions=[{"name": "candidate"}], baseline=_REFERENCE, criteria=None)
    with pytest.raises(ValidationError, match="판정 기준"):
        Experiment.model_validate(definition)


def test_요약_손실은_analysis_기준선_결과를_요구한다() -> None:
    definition = _definition(
        workflow="summary_loss",
        conditions=[{"name": "candidate"}],
        baseline=_REFERENCE | {"lane": "analysis"},
    )
    baseline = Experiment.model_validate(definition).baseline
    assert baseline is not None
    assert baseline.lane is Workflow.ANALYSIS


def test_요약_손실은_같은_자리_기준선을_거부한다() -> None:
    definition = _definition(
        workflow="summary_loss", conditions=[{"name": "candidate"}], baseline=_REFERENCE
    )
    with pytest.raises(ValidationError, match="analysis"):
        Experiment.model_validate(definition)


def test_요약_손실이_아니면_다른_자리_기준선을_거부한다() -> None:
    definition = _definition(
        workflow="meeting_summary",
        conditions=[{"name": "candidate"}],
        baseline=_REFERENCE | {"lane": "meeting_relation"},
    )
    with pytest.raises(ValidationError, match="같은 자리"):
        Experiment.model_validate(definition)


_RETIRED_EMPTY = {
    "candidate_bundle": None,
    "design_review": None,
    "experimental_lane": None,
    "phase": None,
    "holdout": "none",
    "comparison_identity": None,
}


def _saved(tmp_path: Path, definition: dict[str, Any]) -> Path:
    path = tmp_path / "definition.yaml"
    path.write_text(yaml.safe_dump(definition, allow_unicode=True), encoding="utf-8")
    return path


def test_지운_candidate_칸이_빈_값으로_남은_옛_정의를_읽는다(tmp_path: Path) -> None:
    baseline = _REFERENCE | {"runtime_binding_sha256": None, "result_artifact": None}
    definition = _definition(conditions=[{"name": "candidate"}], baseline=baseline)
    assert load_experiment(_saved(tmp_path, definition | _RETIRED_EMPTY)).baseline is not None


def test_지운_candidate_칸에_값이_차_있으면_거부한다(tmp_path: Path) -> None:
    definition = _definition(candidate_bundle="bundles/candidate.yaml")
    with pytest.raises(ValidationError):
        load_experiment(_saved(tmp_path, definition))


def test_빈_정의_파일은_정의_검사가_거절한다(tmp_path: Path) -> None:
    """CLI 는 `ValidationError` 를 받아 exit 2 로 끝냅니다. 다른 오류면 traceback 으로 죽습니다."""
    path = tmp_path / "definition.yaml"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_experiment(path)
