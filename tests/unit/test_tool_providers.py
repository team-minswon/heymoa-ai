"""provider 수집 규약 검사.

**이 파일이 자동 수집의 조건입니다.** `providers/`를 훑어 모으는 방식은 오타 하나로
도구가 조용히 사라집니다 — 명시 목록이었다면 import 에러로 즉시 드러날 것이 런타임에
"그 도구가 없네"로만 나타납니다. 여기서 막지 못하면 명시 목록으로 되돌려야 합니다.
"""

import importlib

import pytest

from heymoa_ai.infrastructure.chat.tools import providers
from heymoa_ai.infrastructure.chat.tools.registry import (
    MODEL_NAME_PATTERN,
    TOOLS,
    WRITE_TOOLS,
    contract_name,
)
from heymoa_ai.infrastructure.chat.tools.spec import ToolSpec


def test_provider_폴더가_비어있지_않다() -> None:
    """수집이 통째로 실패해도 아래 검사들이 공허하게 통과하지 않게 먼저 봅니다."""
    assert providers.MODULES, "provider 모듈을 하나도 못 찾았습니다"
    assert len(TOOLS) >= len(providers.MODULES)


@pytest.mark.parametrize("module_name", providers.MODULES)
def test_모든_provider가_SPECS를_내놓는다(module_name: str) -> None:
    """`SPECS`를 안 내놓거나 이름을 틀리면 그 파일의 도구가 통째로 사라집니다."""
    module = importlib.import_module(f"{providers.__name__}.{module_name}")

    specs = getattr(module, "SPECS", None)

    assert specs is not None, f"{module_name}에 SPECS가 없습니다. 도구가 조용히 빠집니다"
    assert isinstance(specs, tuple), f"{module_name}의 SPECS가 튜플이 아닙니다"
    assert specs, f"{module_name}의 SPECS가 비었습니다"
    assert all(isinstance(spec, ToolSpec) for spec in specs)


def test_계약_이름은_provider_점_동작_형식이다() -> None:
    """SSE `tool` 필드에 이 값이 그대로 나갑니다."""
    for spec in TOOLS:
        provider, _, action = spec.name.partition(".")
        assert provider and action, f"{spec.name}이 `provider.action` 형식이 아닙니다"


def test_모델_이름은_provider가_받는_형식이다() -> None:
    """**OpenAI가 점을 거절합니다.** 여기서 안 막으면 첫 요청이 400으로 죽습니다."""
    for spec in TOOLS:
        assert MODEL_NAME_PATTERN.match(spec.model_name), (
            f"{spec.model_name}을 provider가 거절합니다"
        )


def test_이름이_겹치지_않는다() -> None:
    """겹치면 뒤에 모인 것이 앞의 것을 덮어 도구 하나가 조용히 사라집니다."""
    names = [spec.name for spec in TOOLS]
    model_names = [spec.model_name for spec in TOOLS]

    assert len(set(names)) == len(names), f"계약 이름이 겹칩니다: {names}"
    assert len(set(model_names)) == len(model_names), f"모델 이름이 겹칩니다: {model_names}"


def test_계약_이름과_모델_이름이_왕복한다() -> None:
    for spec in TOOLS:
        assert contract_name(spec.model_name) == spec.name


def test_쓰기_도구는_승인_집합에_자동으로_들어간다() -> None:
    """provider가 쓰기 도구를 더할 때 게이트 등록을 따로 안 해도 됩니다."""
    declared = {spec.model_name for spec in TOOLS if spec.kind == "write"}

    assert declared == WRITE_TOOLS
    assert declared, "쓰기 도구가 하나도 없으면 승인 게이트 검사가 공허해집니다"


def test_외부_도구는_자격_키를_갖는다() -> None:
    """자격이 없으면 `tools_for`가 못 걸러서 연동 안 된 도구가 모델에게 보입니다."""
    for spec in TOOLS:
        provider = spec.name.split(".")[0]
        if provider in ("notes", "transcripts"):
            assert spec.credential is None, f"{spec.name}은 내부 도구입니다"
        else:
            assert spec.credential == provider, f"{spec.name}의 자격 키가 provider와 다릅니다"
