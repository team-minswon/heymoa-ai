"""역할을 어떻게 고르나, 그리고 잘못된 정책이 기동을 막나.

**고를 축이 없어졌습니다.** 예전에는 `(scope, kind)`로 셋 중 하나를 골랐는데 공유 챗봇이
사라지면서 `kind`가, 범위가 턴에 붙으면서 `scope`가 없어졌습니다. 그래서 여기서 보는 것은
"어느 역할로 가나"가 아니라 **"역할이 하나뿐인가"** 와 provider 검증입니다.
"""

import pytest
from pydantic import ValidationError

from tests.factories.chat import turn as _turn
from tests.factories.policies import chat_policy, profile


def test_역할이_하나뿐이다() -> None:
    """조건 0개인 선택 기구는 분기 없는 분기라 `when:`과 함께 지웠습니다."""
    assert chat_policy().select_profile(_turn()).key == "chat"


def test_범위가_있든_없든_같은_역할이다() -> None:
    """갈림은 리트리버(`context: scoped`) 안으로 갔습니다.

    되살릴 신호는 **범위 유무로 지시가 실제로 달라져야 할 때**입니다.
    """
    policy = chat_policy()

    assert (
        policy.select_profile(_turn()).key
        == policy.select_profile(_turn(note_ids=("0NOTE00000001",))).key
    )


def test_역할이_둘이면_거절한다() -> None:
    """**기동 때 막습니다.** 고를 축이 없으므로 둘이면 어느 것이 도는지 파일만 봐서는 모릅니다."""
    with pytest.raises(ValidationError, match="역할은 하나여야"):
        chat_policy(a=profile(), b=profile())


def test_없는_provider를_가리키면_거절한다() -> None:
    """모델에게 안 보이는 핸드오프 도구가 생겨서 그 역할이 조용히 아무것도 못 합니다."""
    with pytest.raises(ValidationError, match="없는 provider"):
        chat_policy(chat=profile(providers=["없음"]))


def test_안_쓰는_provider를_덮어쓰면_거절한다() -> None:
    """덮어쓴 값이 아무 데도 안 닿는데 고친 사람은 먹었다고 믿습니다."""
    with pytest.raises(ValidationError, match="안 쓰는 provider"):
        chat_policy(chat=profile(overrides={"linear": {"max_steps": 2}}))


def test_역할별_override가_provider에_얹힌다() -> None:
    policy = chat_policy(chat=profile(providers=["linear"], overrides={"linear": {"max_steps": 2}}))

    assert policy.select_profile(_turn()).providers["linear"].max_steps == 2


def test_override가_원본을_바꾸지_않는다() -> None:
    """**한 번 얹은 값이 다음 요청에 남으면** 다음 대화가 남의 예산으로 돕니다."""
    policy = chat_policy(chat=profile(providers=["linear"], overrides={"linear": {"max_steps": 2}}))

    policy.select_profile(_turn())

    assert policy.providers["linear"].max_steps == 8


def test_연동_안_된_provider는_안_내놓는다() -> None:
    """자격증명이 없는 곳으로 핸드오프하면 도구가 401로 실패합니다. 아예 안 보여줍니다."""
    assert (
        chat_policy(chat=profile(providers=["linear"]))
        .select_profile(_turn())
        .connected_providers(())
        == {}
    )


def test_연동된_provider만_남긴다() -> None:
    resolved = chat_policy(chat=profile(providers=["linear"])).select_profile(_turn())

    assert set(resolved.connected_providers(("linear", "github"))) == {"linear"}


def test_override의_모델_이름도_slug여야_한다() -> None:
    """**`model_copy(update=...)`는 validator를 안 돕니다.** 여기서 안 막으면 기동은
    통과하고 첫 handoff가 404입니다 — override 는 기동 검증의 대조 대상도 아니었습니다."""
    with pytest.raises(ValidationError, match="slug"):
        chat_policy(
            chat=profile(providers=["linear"], overrides={"linear": {"model": "gpt-5-mini"}})
        )


def test_override가_얹힌_provider가_기동_검증_대상이다() -> None:
    """대조가 기본값만 보면, 실제로 부르는 이름은 아무도 안 봅니다."""
    policy = chat_policy(
        chat=profile(providers=["linear"], overrides={"linear": {"model": "openai/gpt-5-mini"}})
    )

    assert "openai/gpt-5-mini" in {spec.model for spec in policy.call_specs()}
