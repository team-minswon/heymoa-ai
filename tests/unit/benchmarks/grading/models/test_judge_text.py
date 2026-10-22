"""판정 문장 파일이 내부 값마다 라벨 하나를 빠짐없이, 겹치지 않게 주는가."""

import pytest
from pydantic import ValidationError

from benchmarks.grading.models.judge_text import JudgeText, load_judge_text
from benchmarks.grading.models.rubric import FixTag
from heymoa.domain.value_objects.language import Language


def _english(**labels: str) -> JudgeText:
    raw = load_judge_text(Language.EN).model_dump()
    raw["fix_tags"] |= labels
    return JudgeText.model_validate(raw)


def test_태그_라벨이_빠진_판정_문장은_읽지_않는다() -> None:
    raw = load_judge_text(Language.EN).model_dump()
    del raw["fix_tags"]["OWNER"]
    with pytest.raises(ValidationError):
        JudgeText.model_validate(raw)


@pytest.mark.xfail(
    strict=True,
    reason="결함: 두 태그에 같은 라벨을 주면 뒤 태그로 조용히 옮깁니다(judge_text.py to_judgment)",
)
def test_두_태그가_같은_라벨이면_판정을_다른_태그로_옮기지_않는다() -> None:
    try:
        text = _english(OWNER="target")
    except ValidationError:
        return
    judgment = text.to_judgment({"grade": 3, "fix_tag": "target", "reason": "r"})
    assert judgment.fix_tag is FixTag.TARGET
