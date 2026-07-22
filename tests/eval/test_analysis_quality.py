"""프롬프트가 지시를 지키는가.

규칙으로 잡히는 것만 봅니다: 형식, 없는 것을 만들지 않기, 화자 지어내지 않기.
"요약이 좋은가"는 여기서 못 잡습니다. 그건 judge가 필요하고 트리거는 roadmap에 있습니다.

전사는 손으로 쓴 거라 실제 회의보다 짧고 깨끗합니다. **실제 전사로 교체해야 합니다.**
"""

from collections.abc import Awaitable, Callable

import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript, TranscriptSegment

Analyze = Callable[[Transcript], Awaitable[AnalysisResult]]


def _t(*lines: tuple[str, str]) -> Transcript:
    return Transcript(
        segments=tuple(
            TranscriptSegment(text=text, start_ms=i * 1000, end_ms=(i + 1) * 1000, speaker=speaker)
            for i, (speaker, text) in enumerate(lines)
        ),
        language="ko",
        participants=tuple({s for s, _ in lines}),
    )


ACTION_ITEMS_PRESENT = _t(
    ("민수", "배포가 계속 수동이라 실수가 나요."),
    ("지원", "그럼 민수님이 배포 스크립트를 이번 주에 고쳐주실 수 있나요?"),
    ("민수", "네, 금요일까지 하겠습니다."),
    ("지원", "저는 배포 문서를 다시 쓸게요."),
)
"""담당자가 분명한 할 일이 둘 나옵니다: 민수(스크립트), 지원(문서)."""

NO_ACTION_ITEMS = _t(
    ("민수", "지난 분기 지표를 봤는데 리텐션이 좀 떨어졌네요."),
    ("지원", "그러게요. 원인이 뭔지는 아직 모르겠어요."),
    ("민수", "일단 더 지켜보죠."),
)
"""할 일이 없습니다. 여기서 무언가 뽑아내면 없는 일을 만든 겁니다."""

DECISION_MADE = _t(
    ("민수", "Redis를 넣을지 말지 정해야 해요."),
    ("지원", "지금 트래픽이면 필요 없지 않나요? 운영 부담만 늘어요."),
    ("민수", "동의합니다. 응답 시간이 실제로 문제가 되면 그때 넣죠."),
)
"""결정과 그 근거가 있습니다. 인사이트에 잡혀야 합니다."""

ALL_CASES = (ACTION_ITEMS_PRESENT, NO_ACTION_ITEMS, DECISION_MADE)


async def test_할_일이_있으면_담당자와_함께_나온다(analyze: Analyze) -> None:
    result = await analyze(ACTION_ITEMS_PRESENT)

    lines = [line for line in result.action_items.splitlines() if line.strip()]
    assert len(lines) >= 2, f"둘 다 잡혀야 한다:\n{result.action_items}"
    assert "민수" in result.action_items
    assert "지원" in result.action_items


async def test_할_일이_없으면_비워둔다(analyze: Analyze) -> None:
    """없는 일을 만들면 유저가 하지 않아도 될 일을 하게 됩니다."""
    result = await analyze(NO_ACTION_ITEMS)

    lines = [line for line in result.action_items.splitlines() if line.strip()]
    assert lines == [], f"할 일이 없는 회의인데 뽑았다:\n{result.action_items}"


async def test_결정과_근거가_인사이트에_남는다(analyze: Analyze) -> None:
    result = await analyze(DECISION_MADE)

    assert result.insights.strip(), "결정이 있었는데 인사이트가 비었다"
    assert "redis" in result.insights.lower()


async def test_목록은_markdown_형식이다(analyze: Analyze) -> None:
    """모델이 뱉은 게 그대로 server로 갑니다. 형식이 깨지면 web에서 렌더가 무너집니다."""
    result = await analyze(ACTION_ITEMS_PRESENT)

    for field in (result.action_items, result.insights):
        for line in field.splitlines():
            if line.strip():
                assert line.lstrip().startswith("-"), f"목록이 아닌 줄: {line!r}"


async def test_개요는_제목_없이_본문만_쓴다(analyze: Analyze) -> None:
    result = await analyze(ACTION_ITEMS_PRESENT)

    assert not result.overview.lstrip().startswith("#"), f"제목을 붙였다:\n{result.overview}"


@pytest.mark.parametrize("case", ALL_CASES, ids=("action_items", "no_action", "decision"))
async def test_전사에_없는_사람을_지어내지_않는다(analyze: Analyze, case: Transcript) -> None:
    result = await analyze(case)

    known = set(case.participants)
    text = f"{result.overview}\n{result.action_items}\n{result.insights}"
    for name in ("민수", "지원", "철수", "영희"):
        if name in text:
            assert name in known, f"전사에 없는 이름이 나왔다: {name}"
