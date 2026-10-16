import pytest

from heymoa.infrastructure.agent.analysis.agenda import reading_output, synthesis_output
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
    ],
)
def test_요약_출력의_누출만_거르고_정상_내용은_보존합니다(text: str, expected: str) -> None:
    assert clean_summary_text(text) == expected


def test_안건_제목과_문장에_같은_거르기를_적용합니다() -> None:
    output = reading_output(1).model_validate(
        {
            "title": "[AGENDA] 캐시 도입 {broken",
            "description": [{"text": "캐시를 도입합니다. Let me think.", "proposals": ["P1"]}],
            "conclusions": [],
            "open_items": [],
        }
    )
    draft = output.to_draft()

    assert (draft.title, draft.description[0].text, draft.description[0].proposals) == (
        "캐시 도입",
        "캐시를 도입합니다.",
        (1,),
    )


def test_회의_헤드라인과_안건_요약에_같은_거르기를_적용합니다() -> None:
    output = synthesis_output(1, 1, 1).model_validate(
        {
            "headline": "[OVERVIEW] 캐시 도입 {broken",
            "decisions": [],
            "topic_lines": [{"topic": "T1", "text": "캐시를 도입합니다. We should stop."}],
        }
    )
    draft = output.to_draft()

    assert (draft.headline, draft.topic_lines[0].text) == ("캐시 도입", "캐시를 도입합니다.")


def test_거른_뒤_빈_헤드라인은_정상_종합으로_받지_않습니다() -> None:
    output = synthesis_output(1, 1, 0).model_validate(
        {"headline": "We should return JSON.", "decisions": [], "topic_lines": []}
    )

    with pytest.raises(ValueError, match="헤드라인"):
        output.to_draft()
