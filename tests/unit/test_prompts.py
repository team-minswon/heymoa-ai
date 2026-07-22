"""프롬프트 순서가 캐시를 결정한다. transcript가 뒤로 가면 접두 공유가 깨진다."""

from heymoa_ai.infrastructure.analysis.prompts import ACTION_ITEMS, INSIGHTS, OVERVIEW
from heymoa_ai.infrastructure.llm import CachedPrompt


def test_transcript가_앞이고_지시가_뒤다() -> None:
    prompt = CachedPrompt(prefix="전사 본문", instruction="개요를 써라")

    text = prompt.render()

    assert text.index("전사 본문") < text.index("개요를 써라")


def test_지시가_달라도_접두는_같다() -> None:
    """접두가 갈리면 OpenAI 캐시가 안 먹는다."""
    a = CachedPrompt(prefix="전사 본문", instruction="개요").render()
    b = CachedPrompt(prefix="전사 본문", instruction="할 일").render()

    boundary = a.index("개요")
    assert a[:boundary] == b[:boundary]


def test_지시문_셋은_서로_다르다() -> None:
    assert len({OVERVIEW, ACTION_ITEMS, INSIGHTS}) == 3


def test_지시문은_markdown을_요구한다() -> None:
    for instruction in (OVERVIEW, ACTION_ITEMS, INSIGHTS):
        assert "markdown" in instruction.lower()
