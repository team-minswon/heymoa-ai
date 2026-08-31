"""모델 이름이 게이트웨이 slug 인가.

**맨이름은 기동까지 안 걸립니다.** 허용 provider 목록이 비어 있으면 기동 검증이 그
앞에서 끝나서, 접두사가 빠진 자리가 검사를 통과한 채로 남습니다. 그래서 타입이 봅니다.
"""

import pytest
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import ValidationError

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.application.policies.nodes import Capability, Effort, ModelSpec, NodeSpec
from heymoa.infrastructure.llm.models import ClientOptions, build


def test_접두사가_없으면_거절한다() -> None:
    """접두사는 provider 소유자입니다. 없으면 게이트웨이가 404 를 냅니다."""
    with pytest.raises(ValidationError, match="slug"):
        ModelSpec(model="gpt-5.6-luna")


def test_소유자가_비면_거절한다() -> None:
    with pytest.raises(ValidationError, match="slug"):
        ModelSpec(model="/gpt-5.6-luna")


def test_이름이_비면_거절한다() -> None:
    with pytest.raises(ValidationError, match="slug"):
        ModelSpec(model="openai/")


def test_slug_는_통과한다() -> None:
    assert ModelSpec(model="openai/gpt-5.6-luna").model == "openai/gpt-5.6-luna"


def test_호출_자리도_같은_규칙을_받는다() -> None:
    """`NodeSpec` 과 `EmbeddingSpec` 이 같은 자리에서 이름을 받습니다."""
    with pytest.raises(ValidationError, match="slug"):
        NodeSpec(model="gpt-5.6-luna", prompt="chat/scoped")


def test_임베딩도_같은_규칙을_받는다() -> None:
    with pytest.raises(ValidationError, match="slug"):
        EmbeddingSpec(model="text-embedding-3-small", timeout_seconds=20)


def test_추론_강도를_끈_자리도_추론_기능을_요구한다() -> None:
    """**`none` 은 인자를 빼는 것이 아니라 값이 `none` 인 인자를 싣는 것입니다.**

    빼 두면 그 기능 없는 provider 가 기동을 통과하고 첫 호출에서 거절됩니다 —
    검증이 통과하면 전송도 통과해야 합니다.
    """
    spec = NodeSpec(model="openai/gpt-5.6-luna", effort=Effort.NONE, prompt="live/context")

    assert Capability.REASONING in spec.required_capabilities()


def test_요구하는_추론_기능의_이름이_실제로_싣는_인자와_같다() -> None:
    """기동 검증은 게이트웨이가 신고하는 이름으로 대조합니다. 우리가 싣는 것과 달라지면
    검증이 다른 것을 보고 통과시킵니다."""
    spec = NodeSpec(model="openai/gpt-5.6-luna", effort=Effort.LOW, prompt="live/context")
    model = build(
        ClientOptions.of(spec, ("openai",)),
        "sk-test",
        "https://gw.example/api/v1",
        timeout_seconds=1,
    )
    assert isinstance(model, ChatOpenAI)
    payload = model._get_request_payload([HumanMessage("안녕하세요")], stop=None)  # noqa: SLF001

    assert Capability.REASONING.value in payload


def test_자리별_provider_는_기본이_비어_있다() -> None:
    """비면 전역 허용 목록을 씁니다. 채운 자리만 좁아집니다."""
    assert ModelSpec(model="openai/gpt-5.6-luna").providers == ()
