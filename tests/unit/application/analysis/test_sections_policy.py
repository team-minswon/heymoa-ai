"""분석 항목 정의. **잘못된 정책은 기동을 막아야 합니다.**

순환이나 없는 의존을 런타임까지 들고 가면 그래프 컴파일이 알아보기 어려운 예외로 죽거나,
더 나쁘게는 노드 하나가 영영 안 돌고 섹션이 빈 채로 callback이 나갑니다.
"""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.sections import AnalysisPolicy
from heymoa.domain.entities.analysis import MAX_EVIDENCE
from heymoa.domain.value_objects.speaker_state import SpeakerState
from tests.factories.policies import limits

LIMITS = {"retry": 1, "timeout_seconds": 25, "max_items": 5, "max_evidence": 3}


def _section(key: str, **overrides: object) -> dict[str, object]:
    return {
        "key": key,
        "prompt": f"analysis/{key}",
        "model": "openai/gpt-5-mini",
        "instruction": "무언가를 뽑아라",
        **overrides,
    }


def _policy(*sections: dict[str, object]) -> AnalysisPolicy:
    return AnalysisPolicy.model_validate({"limits": LIMITS, "sections": list(sections)})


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

    assert policy.limits_for(policy.sections[0]) == limits()


def test_섹션이_적으면_그것이_기본을_덮는다() -> None:
    """**여기가 섹션별 조절점입니다.** 흔들리는 섹션만 올리고 전체는 그대로 둡니다."""
    policy = _policy(_section("overview", retry=3, timeout_seconds=60))

    assert policy.limits_for(policy.sections[0]) == limits(retry=3, timeout_seconds=60)


def test_재시도를_0으로_둘_수_있다() -> None:
    """한 번만 부르고 끝냅니다. 예산이 빡빡한 섹션에 씁니다."""
    policy = _policy(_section("overview", retry=0))

    assert policy.limits_for(policy.sections[0]).retry == 0


def test_섹션이_항목_수를_덮으면_그것을_쓴다() -> None:
    """`overview`만 5개인 자리입니다. 안 덮으면 기본값이 조용히 이깁니다."""
    policy = _policy(_section("overview", max_items=2))

    assert policy.limits_for(policy.sections[0]).max_items == 2


def test_섹션이_안_덮으면_기본_항목_수를_쓴다() -> None:
    policy = _policy(_section("overview"))

    assert policy.limits_for(policy.sections[0]).max_items == LIMITS["max_items"]


def _with_limits(**overrides: object) -> AnalysisPolicy:
    return AnalysisPolicy.model_validate(
        {"limits": {**LIMITS, **overrides}, "sections": [_section("overview")]}
    )


def test_근거_상한이_계약을_넘으면_기동에서_거절한다() -> None:
    """`MAX_EVIDENCE`는 계약(`openapi3-ai.yml`)의 사본입니다. 설정이 그 위로 올라가면
    server가 앞 3개만 저장하고 나머지는 조용히 사라집니다."""
    with pytest.raises(ValidationError):
        _with_limits(max_evidence=MAX_EVIDENCE + 1)


def test_항목_수가_0이면_기동에서_거절한다() -> None:
    """0이면 모든 섹션이 빈 채로 성공합니다. 실패가 아니라 빈 결과라 아무도 안 봅니다."""
    with pytest.raises(ValidationError):
        _with_limits(max_items=0)


def test_화자_문구가_없으면_지시가_그대로다() -> None:
    """이것을 쓰는 섹션은 담당자를 뽑는 하나뿐입니다. 나머지는 상태와 무관하게 지시가 하나입니다."""
    section = _policy(_section("decisions")).sections[0]

    assert section.instruction_for(SpeakerState.NAMED) == "무언가를 뽑아라"


def test_화자_문구는_지시_뒤에_이어_붙는다() -> None:
    """**갈아 끼우지 않습니다.** 프롬프트를 상태별로 두 벌 만들면 한쪽만 고쳐집니다."""
    section = _policy(
        _section("action_items", speaker_instructions={"NAMED": "담당자에 화자 이름을 적는다."})
    ).sections[0]

    rendered = section.instruction_for(SpeakerState.NAMED)

    assert rendered.startswith("무언가를 뽑아라")
    assert rendered.endswith("담당자에 화자 이름을 적는다.")


def test_안_적은_상태는_지시가_그대로다() -> None:
    """셋을 다 채울 의무가 없습니다."""
    section = _policy(
        _section("action_items", speaker_instructions={"NAMED": "담당자에 화자 이름을 적는다."})
    ).sections[0]

    assert section.instruction_for(SpeakerState.NONE) == "무언가를 뽑아라"
