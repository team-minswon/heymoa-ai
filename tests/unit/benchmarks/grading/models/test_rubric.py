import pytest
from pydantic import ValidationError

from benchmarks.grading.models.rubric import Rubric, judge_resources, load_rubric
from heymoa.domain.value_objects.language import Language

RUBRICS = judge_resources(Language.KO) / "rubrics"
NAMES = tuple(sorted(path.stem for path in RUBRICS.glob("*.yaml") if path.stem != "scale"))


@pytest.mark.parametrize("name", NAMES)
def test_루브릭을_읽는다(name: str) -> None:
    assert load_rubric(name).grades[3]


@pytest.mark.parametrize("name", NAMES)
def test_실행하지_않는_자리는_사유를_적는다(name: str) -> None:
    rubric = load_rubric(name)
    assert rubric.executed or rubric.not_executed_reason


def test_등급이_빠진_루브릭은_거절한다() -> None:
    with pytest.raises(ValidationError, match="다섯"):
        Rubric.model_validate(
            {
                "workflow": "x",
                "unit": "x",
                "grades": {1: "a", 2: "b"},
                "missing": [],
                "executed": True,
            }
        )


def test_판정자가_답할_칸이_없는_gate_는_거절한다() -> None:
    with pytest.raises(ValidationError, match="gate"):
        Rubric.model_validate(
            {
                "workflow": "x",
                "unit": "x",
                "grades": {1: "a", 2: "b", 3: "c", 4: "d", 5: "e"},
                "missing": [],
                "executed": True,
                "gates": {"invented": "질문"},
            }
        )


@pytest.mark.parametrize("name", ["live-batch", "meeting-summary"])
def test_영어_루브릭은_한국어_루브릭과_칸이_같다(name: str) -> None:
    korean, english = load_rubric(name), load_rubric(name, Language.EN)

    assert (
        english.workflow,
        english.grades.keys(),
        len(english.missing),
        english.gates.keys(),
    ) == (
        korean.workflow,
        korean.grades.keys(),
        len(korean.missing),
        korean.gates.keys(),
    )
