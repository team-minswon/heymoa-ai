"""프롬프트가 지시를 지키는가. 골든 데이터셋 전부를 같은 규칙으로 봅니다.

규칙 본체는 `analysis_rules.py`에 있습니다 (Langfuse 평가자와 공유). 여기는 그 규칙을
실제 분석 결과에 적용하는 pytest 게이트입니다. 손으로 돌립니다 (`-m eval`).
"""

from collections.abc import Awaitable, Callable

import pytest

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript
from tests.evaluation.analysis.loading import CASES, IDS, Case
from tests.evaluation.analysis.rules import RULES, Fields

Analyze = Callable[[Transcript], Awaitable[AnalysisResult]]

pytestmark = pytest.mark.parametrize("case", CASES, ids=IDS)


def _fields(result: AnalysisResult) -> Fields:
    return {
        "overview": result.overview,
        "action_items": result.action_items,
        "insights": result.insights,
    }


@pytest.mark.parametrize("rule_name,rule", RULES, ids=[name for name, _ in RULES])
async def test_규칙을_지킨다(
    analyze: Analyze,
    case: Case,
    rule_name: str,
    rule: Callable[..., bool | None],
) -> None:
    result = await analyze(case.transcript)
    verdict = rule(_fields(result), case.expect)
    if verdict is None:
        pytest.skip("이 케이스에는 해당 없는 규칙이다")
    assert verdict, f"규칙 위반 [{rule_name}] {case.name}"
