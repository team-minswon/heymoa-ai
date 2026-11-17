"""탐색 agent 와 오케스트레이터의 지시문이 붙는 도구·지도·보고 칸과 맞는가.

문장을 통째로 못 박지 않습니다. 지시문이 부르는 이름이 실제로 있는가만 봅니다.
"""

import pytest

from heymoa.infrastructure.llm.prompts.template import slot_names
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.tools import default_catalog

POLICIES = load_policies()
PROMPTS = POLICIES.prompt_fallbacks
EXPLORERS = POLICIES.chat.explorers
CATALOG = default_catalog(POLICIES.chat.limits.rendering)


@pytest.mark.parametrize(
    ("name", "slots"),
    [("meetings", ("scope", "notes")), ("knowledge", ("projects", "knowledge"))],
)
def test_탐색_지시문은_자기_지도_절만_부른다(name: str, slots: tuple[str, ...]) -> None:
    """탐색 agent 는 오케스트레이터가 조립한 절 중 지시문이 부른 것만 싣습니다. 이름이 틀리면 빈 절이 됩니다."""
    assert slot_names(PROMPTS[EXPLORERS[name].prompt]) == slots


@pytest.mark.parametrize("name", list(EXPLORERS))
def test_탐색_지시문은_자기_도구를_다_이름으로_안다(name: str) -> None:
    """도구가 붙었는데 지시문이 모르면 절차의 열기 걸음이 그 도구로 이어지지 않습니다."""
    body = PROMPTS[EXPLORERS[name].prompt]
    tools = CATALOG.model_names(EXPLORERS[name].tools, ())

    assert sorted(tool for tool in tools if tool not in body) == []


@pytest.mark.parametrize("name", list(EXPLORERS))
def test_탐색_지시문은_보고의_경로_칸을_채우게_한다(name: str) -> None:
    assert "chain" in PROMPTS[EXPLORERS[name].prompt]
