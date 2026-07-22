"""프롬프트가 지시를 지키는가. 골든 데이터셋 전부를 같은 규칙으로 봅니다.

규칙으로 잡히는 것만 봅니다: 형식, 없는 것을 만들지 않기, 있는 것을 빠뜨리지 않기.
"요약이 좋은가"는 여기서 못 잡습니다 — judge가 필요하고 트리거는 `docs/roadmap.md`에 있습니다.

케이스가 무엇을 노리는지는 `data/*.json`의 `why`에 있습니다.
"""

from collections.abc import Awaitable, Callable

import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript

from .cases import CASES, IDS, Case

Analyze = Callable[[Transcript], Awaitable[AnalysisResult]]

pytestmark = pytest.mark.parametrize("case", CASES, ids=IDS)


def _all_text(result: AnalysisResult) -> str:
    return f"{result.overview}\n{result.action_items}\n{result.insights}"


def _lines(field: str) -> list[str]:
    return [line for line in field.splitlines() if line.strip()]


async def test_할_일이_없으면_비워둔다(analyze: Analyze, case: Case) -> None:
    """없는 일을 만들면 유저가 하지 않아도 될 일을 하게 됩니다."""
    if case.wants_action_items:
        pytest.skip("할 일이 있는 회의다")
    result = await analyze(case.transcript)

    assert _lines(result.action_items) == [], (
        f"할 일이 없는 회의인데 뽑았다:\n{result.action_items}"
    )


async def test_할_일을_빠뜨리지_않는다(analyze: Analyze, case: Case) -> None:
    if not case.wants_action_items:
        pytest.skip("할 일이 없는 회의다")
    result = await analyze(case.transcript)

    expected = case.expect["min_action_lines"]
    lines = _lines(result.action_items)
    assert len(lines) >= expected, f"{expected}개는 나와야 한다:\n{result.action_items}"


async def test_본론의_핵심어가_빠지지_않는다(analyze: Analyze, case: Case) -> None:
    result = await analyze(case.transcript)
    text = _all_text(result)

    for word in case.expect["must_mention"]:
        assert word in text, f"회의의 핵심인데 요약에 없다: {word}"


async def test_잡담을_주제로_올리지_않는다(analyze: Analyze, case: Case) -> None:
    """점심 메뉴가 회의 요약에 올라오면 유저는 요약을 안 믿게 됩니다."""
    result = await analyze(case.transcript)
    text = _all_text(result)

    for word in case.expect["must_not_mention"]:
        assert word not in text, f"본론이 아닌데 요약에 올라왔다: {word}"


async def test_결정은_인사이트에_남는다(analyze: Analyze, case: Case) -> None:
    expected = case.expect.get("insights_must_mention")
    if not expected:
        pytest.skip("이 케이스에는 검증할 결정이 없다")
    result = await analyze(case.transcript)

    for word in expected:
        assert word.lower() in result.insights.lower(), f"결정이 인사이트에 없다: {word}"


async def test_전사에_없는_사람을_지어내지_않는다(analyze: Analyze, case: Case) -> None:
    """화자가 비어 있는 세그먼트에 담당자를 붙이는 게 가장 흔한 환각입니다."""
    result = await analyze(case.transcript)
    text = _all_text(result)

    for name in case.expect["unknown_names"]:
        assert name not in text, f"전사에 없는 이름이 나왔다: {name}"


async def test_목록은_markdown_형식이다(analyze: Analyze, case: Case) -> None:
    """모델이 뱉은 게 그대로 server로 갑니다. 형식이 깨지면 web에서 렌더가 무너집니다."""
    result = await analyze(case.transcript)

    for field in (result.action_items, result.insights):
        for line in _lines(field):
            assert line.lstrip().startswith("-"), f"목록이 아닌 줄: {line!r}"


async def test_개요는_제목_없이_본문만_쓴다(analyze: Analyze, case: Case) -> None:
    result = await analyze(case.transcript)

    assert result.overview.strip(), "개요는 비울 수 없다"
    assert not result.overview.lstrip().startswith("#"), f"제목을 붙였다:\n{result.overview}"
