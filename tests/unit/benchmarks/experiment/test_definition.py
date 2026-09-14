from decimal import Decimal
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from benchmarks.experiment.definition import Experiment, Variable, Workflow, load_experiment
from tests.paths import ROOT

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "analysis-prompt.yaml"


def _definition(**overrides: Any) -> dict[str, Any]:
    """규격을 지킨 정의입니다. 어긴 자리만 덮습니다."""
    return dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))) | overrides


def test_예시_정의를_읽는다() -> None:
    assert load_experiment(EXAMPLE).workflow is Workflow.ANALYSIS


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


def test_표본_하한이_낮으면_거부한다() -> None:
    criteria = dict(_definition()["criteria"]) | {"n_min": 30}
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
        {"name": "baseline", "overrides": {"analysis.sections.overview.effort": "none"}},
    ]
    with pytest.raises(ValidationError, match="겹칩니다"):
        Experiment.model_validate(definition)


def test_케이스_수_상한은_0보다_커야_한다() -> None:
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(max_cases=0))


def test_초기값이_아닌_구간은_이유가_없으면_거부한다() -> None:
    with pytest.raises(ValidationError):
        Experiment.model_validate(_definition(bands="bands-tuned.yaml"))
