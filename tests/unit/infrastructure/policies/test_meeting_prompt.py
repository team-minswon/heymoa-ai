import pytest

from heymoa.infrastructure.policies.loading import load_policies


@pytest.mark.parametrize("name", ["meeting/relations", "meeting/evaluation"])
def test_사용자가_읽는_글에는_명제_label과_전사_번호를_적지_않게_합니다(name: str) -> None:
    prompt = load_policies().prompt_fallbacks[name]

    assert "명제 label(D1·T1 등)이나 전사 번호를 글에 적지 말고" in prompt
