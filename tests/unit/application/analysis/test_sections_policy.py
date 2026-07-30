"""분석 항목 정의. **잘못된 정책은 기동을 막아야 합니다.**

순환이나 없는 의존을 런타임까지 들고 가면 그래프 컴파일이 알아보기 어려운 예외로 죽거나,
더 나쁘게는 노드 하나가 영영 안 돌고 섹션이 빈 채로 callback이 나갑니다.
"""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.sections import AnalysisLimits, AnalysisPolicy, SectionPolicy

LIMITS = {"retry": 1, "timeout_seconds": 25}


def _section(key: str, **overrides: object) -> dict[str, object]:
    return {
        "key": key,
        "prompt": f"analysis/{key}",
        "model": "gpt-5-mini",
        "instruction": "무언가를 뽑아라",
        **overrides,
    }


def _policy(*sections: dict[str, object]) -> AnalysisPolicy:
    return AnalysisPolicy.model_validate({"limits": LIMITS, "sections": list(sections)})


def test_섹션이_없으면_거절한다() -> None:
    """노드가 하나도 없는 그래프는 접수만 하고 빈 결과를 보냅니다."""
    with pytest.raises(ValidationError):
        AnalysisPolicy.model_validate({"limits": LIMITS, "sections": []})


def test_키가_겹치면_거절한다() -> None:
    """상태의 칸 이름이라 늦게 쓴 쪽이 앞의 것을 덮습니다. 조용히 하나가 사라집니다."""
    with pytest.raises(ValidationError, match="중복"):
        _policy(_section("overview"), _section("overview"))


def test_없는_섹션에_의존하면_거절한다() -> None:
    with pytest.raises(ValidationError, match="없는 섹션"):
        _policy(_section("overview", depends_on=["없음"]))


def test_의존이_순환하면_거절한다() -> None:
    """LangGraph가 컴파일은 하고 그 노드들만 영영 안 돕니다."""
    with pytest.raises(ValidationError, match="순환"):
        _policy(_section("a", depends_on=["b"]), _section("b", depends_on=["a"]))


def test_자기를_의존해도_순환이다() -> None:
    with pytest.raises(ValidationError, match="순환"):
        _policy(_section("a", depends_on=["a"]))


def test_섹션이_안_적으면_기본_예산을_쓴다() -> None:
    policy = _policy(_section("overview"))

    assert policy.limits_for(policy.sections[0]) == AnalysisLimits(retry=1, timeout_seconds=25)


def test_섹션이_적으면_그것이_기본을_덮는다() -> None:
    """**여기가 섹션별 조절점입니다.** 흔들리는 섹션만 올리고 전체는 그대로 둡니다."""
    policy = _policy(_section("overview", retry=3, timeout_seconds=60))

    assert policy.limits_for(policy.sections[0]) == AnalysisLimits(retry=3, timeout_seconds=60)


def test_재시도를_0으로_둘_수_있다() -> None:
    """한 번만 부르고 끝냅니다. 예산이 빡빡한 섹션에 씁니다."""
    policy = _policy(_section("overview", retry=0))

    assert policy.limits_for(policy.sections[0]).retry == 0


def test_타임아웃은_0보다_커야_한다() -> None:
    """0이면 첫 시도가 시작도 못 하고 타임아웃으로 끝납니다."""
    with pytest.raises(ValidationError):
        _policy(_section("overview", timeout_seconds=0))


def test_지시가_비면_거절한다() -> None:
    """빈 지시로 모델을 부르면 무엇을 만들지 모르는 채로 돈을 씁니다."""
    with pytest.raises(ValidationError):
        _policy(_section("overview", instruction=""))


def test_기본_의존은_비어_있다() -> None:
    """**비우는 것이 기본입니다.** 걸면 전체 시간이 가장 느린 하나가 아니라 사슬의 합이 됩니다."""
    assert SectionPolicy.model_validate(_section("overview")).depends_on == ()
