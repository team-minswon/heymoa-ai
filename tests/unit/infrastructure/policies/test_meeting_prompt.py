import pytest

from heymoa.infrastructure.policies.loading import load_policies


def test_사용자가_읽는_평가_글에는_명제_label과_전사_번호를_적지_않게_합니다() -> None:
    prompt = load_policies().prompt_fallbacks["meeting/evaluation"]

    assert "명제 label(D1·T1 등)이나 전사 번호를 글에 적지 말고" in prompt


@pytest.mark.parametrize(
    "name", ["meeting/relation-refine", "meeting/relation-attach", "meeting/relation-connect"]
)
def test_사용자가_읽는_관계_이유에는_명제_번호와_발화_번호를_적지_않게_합니다(name: str) -> None:
    prompt = load_policies().prompt_fallbacks[name]

    assert "P 번호나 발화 번호를 쓰지 말고" in prompt
