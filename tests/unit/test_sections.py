"""항목 정의와 프롬프트 조립."""

from heymoa_ai.infrastructure.analysis.sections import SECTIONS
from heymoa_ai.infrastructure.llm import CachedPrompt


def test_전사가_앞이고_지시가_뒤다() -> None:
    prompt = CachedPrompt(prefix="전사 본문", instruction="요약하라")

    text = prompt.render()

    assert text.index("전사 본문") < text.index("요약하라")


def test_지시가_달라도_접두는_같다() -> None:
    """접두가 갈리면 OpenAI 캐시가 한 번도 안 걸립니다."""
    a = CachedPrompt(prefix="전사 본문", instruction="요약").render()
    b = CachedPrompt(prefix="전사 본문", instruction="할 일").render()

    boundary = a.index("요약")
    assert a[:boundary] == b[:boundary]


def test_항목_키는_서로_겹치지_않는다() -> None:
    keys = [s.key for s in SECTIONS]

    assert len(keys) == len(set(keys))


def test_지시문은_markdown_형식을_요구한다() -> None:
    """모델이 뱉은 게 그대로 callback payload가 되니 형식은 프롬프트가 잡아야 합니다."""
    for section in SECTIONS:
        assert "markdown" in section.instruction.lower()


def test_목록_항목은_빈_결과를_허용한다() -> None:
    """계약이 빈 문자열을 허용합니다. 없는 항목을 지어내면 그게 더 나쁩니다."""
    by_key = {s.key: s for s in SECTIONS}

    for key in ("action_items", "insights"):
        assert "없으면" in by_key[key].instruction or "없으면" in by_key[key].instruction
