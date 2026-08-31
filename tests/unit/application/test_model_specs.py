"""모델 이름이 게이트웨이 slug 인가.

**맨이름은 기동까지 안 걸립니다.** 허용 provider 목록이 비어 있으면 기동 검증이 그
앞에서 끝나서, 접두사가 빠진 자리가 검사를 통과한 채로 남습니다. 그래서 타입이 봅니다.
"""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.gateway import EmbeddingSpec
from heymoa.application.policies.nodes import ModelSpec, NodeSpec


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
