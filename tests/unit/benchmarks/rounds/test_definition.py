from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from benchmarks.rounds.definition import Axis, Round, Workflow, load_round
from tests.paths import ROOT

EXAMPLE = ROOT / "benchmarks" / "rounds" / "examples" / "v001-analysis-prompt.yaml"


def _definition(**overrides: Any) -> dict[str, Any]:
    """규격을 지킨 정의입니다. 어긴 자리만 덮습니다."""
    return dict(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))) | overrides


def test_예시_정의를_읽는다() -> None:
    assert load_round(EXAMPLE).workflow is Workflow.ANALYSIS


def test_흔드는_축이_하나다() -> None:
    assert load_round(EXAMPLE).axis is Axis.PROMPT


def test_기준선은_덮어쓰는_것이_없다() -> None:
    assert load_round(EXAMPLE).arms[0].overrides == {}


def test_팔이_하나면_거부한다() -> None:
    with pytest.raises(ValidationError):
        Round.model_validate(_definition(arms=[{"name": "혼자"}]))


def test_표본_하한이_낮으면_거부한다() -> None:
    prereg = dict(_definition()["prereg"]) | {"n_min": 30}
    with pytest.raises(ValidationError):
        Round.model_validate(_definition(prereg=prereg))


def test_사전등록_필드가_빠지면_거부한다() -> None:
    prereg = {k: v for k, v in dict(_definition()["prereg"]).items() if k != "decision"}
    with pytest.raises(ValidationError):
        Round.model_validate(_definition(prereg=prereg))


def test_모르는_필드는_거부한다() -> None:
    with pytest.raises(ValidationError):
        Round.model_validate(_definition(낯선=1))
