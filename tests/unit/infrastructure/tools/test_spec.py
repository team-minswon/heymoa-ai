"""도구 선언의 불변식. 실제로 등록된 것 전부를 훑습니다.

**여기서 어긋나면 런타임에 "그 도구가 없네"로만 나타납니다.** 이름이 겹치거나 형식이
틀리면 도구 하나가 조용히 사라지고, 모델은 그걸 모른 채 답을 지어냅니다.
"""

import pytest

from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.spec import MODEL_NAME_PATTERN, ToolSpec, to_one_line
from tests.factories.policies import RENDERING

INTERNAL = (
    "meeting",
    "meetings",
    "knowledge",
    "transcript",
    "transcripts",
    "project",
    "proposal",
    "proposals",
    "agendas",
    "plan",
    "workspace",
    "web",
)
"""연동 없이 쓰는 우리 도구입니다. 나머지는 외부 provider라 자격이 필요합니다."""

SPECS = default_catalog(RENDERING)._specs  # noqa: SLF001 — 등록된 것 전부가 검증 대상입니다
IDS = [spec.name for spec in SPECS]

SERVER_NAMED = "heymoa_"
"""server 가 이름을 정한 heymoa 쓰기 도구입니다(`AgentWriteOperation.toolName`). 승인 행의 `tool` 이 그 이름과
같아야 server 쓰기 가드를 지나므로 `provider.동작` 꼴이 아니라 server 이름 그대로입니다."""


def test_등록된_도구가_있다() -> None:
    """수집이 통째로 실패해도 아래 검사들이 공허하게 통과하지 않게 먼저 봅니다."""
    assert SPECS


@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_계약_이름은_provider_점_동작_형식이다(spec: ToolSpec) -> None:
    """SSE `tool` 필드에 이 값이 그대로 나갑니다."""
    if spec.name.startswith(SERVER_NAMED):
        return
    provider, _, action = spec.name.partition(".")

    assert provider and action


@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_모델_이름은_provider가_받는_형식이다(spec: ToolSpec) -> None:
    """**OpenAI가 점을 거절합니다.** 여기서 안 막으면 첫 요청이 400으로 죽습니다."""
    assert MODEL_NAME_PATTERN.match(spec.model_name)


def test_계약_이름이_겹치지_않는다() -> None:
    """겹치면 뒤에 모인 것이 앞의 것을 덮어 도구 하나가 조용히 사라집니다."""
    names = [spec.name for spec in SPECS]

    assert len(set(names)) == len(names)


def test_모델_이름이_겹치지_않는다() -> None:
    """점을 밑줄로 바꾸므로 `a.b_c`와 `a_b.c`가 같은 이름이 됩니다."""
    names = [spec.model_name for spec in SPECS]

    assert len(set(names)) == len(names)


@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_계약_이름과_모델_이름이_왕복한다(spec: ToolSpec) -> None:
    assert default_catalog(RENDERING).contract_name(spec.model_name) == spec.name


@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_외부_도구는_자격_키가_provider와_같다(spec: ToolSpec) -> None:
    """자격 키가 어긋나면 연동했는데도 도구가 안 보이거나, 안 했는데 보입니다."""
    provider = spec.name.split(".")[0]
    expected = None if provider in INTERNAL or provider.startswith(SERVER_NAMED) else provider

    assert spec.credential == expected


def test_쓰기_도구가_하나는_있다() -> None:
    """하나도 없으면 승인 게이트 검사가 전부 공허해집니다."""
    assert any(spec.kind == "write" for spec in SPECS)


@pytest.mark.parametrize("spec", [s for s in SPECS if s.kind == "write"], ids=lambda s: s.name)
def test_쓰기_도구는_승인_카드_문구를_갖는다(spec: ToolSpec) -> None:
    """없으면 카드에 도구 이름만 떠서 무엇을 승인하는지 모른 채 누르게 됩니다."""
    assert spec.summarize is not None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("배포  스크립트\n고치기", "배포 스크립트 고치기"),
        ("", ""),
        (None, ""),
        (12345, "12345"),
        ({"제목": "값"}, "{'제목': '값'}"),
    ],
)
def test_카드_한_줄은_무엇이_와도_문자열이다(value: object, expected: str) -> None:
    """**받는 인자는 모델이 만든 검증 전 JSON입니다.** 타입을 가정하면 승인이 터집니다."""
    assert to_one_line(value) == expected


def test_카드_한_줄은_길이가_제한된다() -> None:
    """카드는 한 줄입니다. 넘치면 승인 화면이 무너집니다."""
    assert len(to_one_line("가" * 500)) < 500
