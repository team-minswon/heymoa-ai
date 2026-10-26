import pytest

from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.analysis.outputs.summary_text import clean_summary_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("(P1, P2) 캐시를 도입합니다 [D3·D4].", "캐시를 도입합니다."),
        ("T3 캐시 도입", "캐시 도입"),
        ("[OVERVIEW] 캐시를 도입합니다. [/OVERVIEW]", "캐시를 도입합니다."),
        (
            "1. 캐시를 도입합니다.\n2) 배포는 다음 주입니다.",
            "캐시를 도입합니다. 배포는 다음 주입니다.",
        ),
        ("캐시를 도입합니다. {broken_tail 뒤에 생성한 내용", "캐시를 도입합니다."),
        ("캐시를 도입합니다. }[/OVERVIEW]", "캐시를 도입합니다."),
        ("캐시を 도입합니다 😀. Пример", "캐시 도입합니다."),
        ("캐시를 도입합니다. Let me explain the answer.", "캐시를 도입합니다."),
        ("We should return JSON. 캐시를 도입합니다.", "캐시를 도입합니다."),
        ("캐시를 도입합니다. I should stop here", "캐시를 도입합니다."),
        ("캐시를 도입합니다. I'm done", "캐시를 도입합니다."),
        ("Let me think\nP1 캐시를 도입합니다.", "캐시를 도입합니다."),
        ("I am", ""),
        ("Done.", ""),
        ("[OVERVIEW] {broken", ""),
        (
            "Redis 7.2와 API v2의 p95를 1.5초·20%로 줄입니다.",
            "Redis 7.2와 API v2의 p95를 1.5초·20%로 줄입니다.",
        ),
        (
            "PDF 파일은 https://example.com/v2에서 공유합니다.",
            "PDF 파일은 https://example.com/v2에서 공유합니다.",
        ),
        ("예산은 ₩3,000이고 x+y ≤ 5입니다.", "예산은 ₩3,000이고 x+y ≤ 5입니다."),
        (
            "설정은 {mode: safe}로 유지합니다. 배포는 다음 주입니다.",
            "설정은 {mode: safe}로 유지합니다. 배포는 다음 주입니다.",
        ),
        ("설정 {cache: {ttl: 30}}을 유지합니다.", "설정 {cache: {ttl: 30}}을 유지합니다."),
        ("배열 arr[0] 값을 유지합니다.", "배열 arr[0] 값을 유지합니다."),
        ("漢字·café·Redis", "漢字·café·Redis"),
        ("Redis", "Redis"),
        ("API v2", "API v2"),
        ("  캐시를   도입합니다 . ", "캐시를 도입합니다."),
        pytest.param("캐시를 도입합니다. /", "캐시를 도입합니다.", id="punctuation-tail"),
        pytest.param(" / ", "", id="punctuation-only"),
        pytest.param(
            "설정은 /srv/models/rag_v2/config.yml에 저장합니다.",
            "설정은 /srv/models/rag_v2/config.yml에 저장합니다.",
            id="file-path",
        ),
    ],
)
def test_요약_출력의_누출만_거르고_정상_내용은_보존합니다(text: str, expected: str) -> None:
    assert clean_summary_text(text, Language.KO) == expected


def test_영어_회의는_영어_문장을_남깁니다() -> None:
    text = "The team agreed to launch on Friday."

    assert clean_summary_text(text, Language.EN) == text


def test_한국어_회의는_같은_영어_문장을_지웁니다() -> None:
    assert clean_summary_text("The team agreed to launch on Friday.", Language.KO) == ""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("We ship v2 on Friday. 출시를 금요일로 정했습니다.", "We ship v2 on Friday."),
        ("결론을 정리하겠습니다.\nP1 The team agreed.", "The team agreed."),
        ("Keep 漢字 labels in the UI.", "Keep 漢字 labels in the UI."),
        ("[OVERVIEW] Launch moves to Q3. {broken", "Launch moves to Q3."),
        ("p95 drops to 1.5s (20%).", "p95 drops to 1.5s (20%)."),
        ("출시는 금요일입니다.", ""),
    ],
)
def test_영어_회의는_한글만으로_쓴_문장을_지우고_섞인_문장은_남깁니다(
    text: str, expected: str
) -> None:
    assert clean_summary_text(text, Language.EN) == expected
