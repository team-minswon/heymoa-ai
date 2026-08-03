"""분석 그래프. 섹션이 독립으로 돌고 **재시도도 섹션마다 독립입니다.**

전체를 다시 도는 것과 다릅니다 — 그건 이미 성공한 섹션의 돈을 다시 씁니다. 흔들리는
섹션이 어느 것인지는 Langfuse가 알려주고, 그때 그 섹션의 `retry:` 한 줄만 올립니다.

**타임아웃이 재시도되는지 반드시 봅니다.** LangGraph 기본 `retry_on`은 `OSError` 하위를
코드 버그로 보고 거르는데 `TimeoutError`가 거기 듭니다. 기본값으로 두면 가장 다시 해볼
값이 있는 실패에서 재시도가 한 번도 안 일어납니다.
"""

import asyncio
from typing import Any

import pytest

from heymoa.application.policies.sections import AnalysisLimits, AnalysisPolicy, SectionPolicy
from heymoa.infrastructure.agent.analysis import build_analysis_graph, retry_policy
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.state import SECTIONS, TRANSCRIPT
from heymoa.infrastructure.agent.analysis.timeouts import is_timeout, worth_retrying
from heymoa.infrastructure.llm.prompts import PromptSource, ResolvedPrompt
from heymoa.infrastructure.observability import ANALYSIS, TurnMetrics

KEYS = ("overview", "action_items", "insights")


class _Prompts(PromptSource):
    async def resolve(self, name: str) -> ResolvedPrompt:
        return ResolvedPrompt("지시", None)


class _Reply:
    def __init__(self, content: str) -> None:
        self.content = content


class _Model:
    """`fails`에 적힌 시도 번호에서만 던지고, `delay`만큼 걸립니다."""

    def __init__(
        self, key: str, calls: dict[str, int], fails: dict[str, set[int]], delay: float
    ) -> None:
        self.key = key
        self.calls = calls
        self.fails = fails
        self.delay = delay

    async def ainvoke(self, messages: object, config: object = None) -> _Reply:
        self.calls[self.key] = self.calls.get(self.key, 0) + 1
        await asyncio.sleep(self.delay)
        if self.calls[self.key] in self.fails.get(self.key, set()):
            raise TimeoutError(f"{self.key} 시도 {self.calls[self.key]} 실패")
        return _Reply(f"{self.key} 결과")


class _Registry:
    def __init__(self, calls: dict[str, int], fails: dict[str, set[int]], delay: float) -> None:
        self.calls = calls
        self.fails = fails
        self.delay = delay

    def chat_model(self, spec: SectionPolicy) -> _Model:
        return _Model(spec.key, self.calls, self.fails, self.delay)


def _policy(timeouts: dict[str, float] | None = None, **retries: int) -> AnalysisPolicy:
    return AnalysisPolicy(
        limits=AnalysisLimits(retry=1, timeout_seconds=25),
        sections=tuple(
            SectionPolicy(
                key=key,
                prompt="analysis/x",
                model="m",
                instruction="i",
                retry=retries.get(key),
                timeout_seconds=(timeouts or {}).get(key),
            )
            for key in KEYS
        ),
    )


async def _run(
    policy: AnalysisPolicy,
    fails: dict[str, set[int]] | None = None,
    delay: float = 0.0,
) -> tuple[dict[str, Any], dict[str, int], AnalysisContext]:
    calls: dict[str, int] = {}
    graph = build_analysis_graph(policy, _Registry(calls, fails or {}, delay), _Prompts())  # type: ignore[arg-type]
    context = AnalysisContext(run_key="r-1", metrics=TurnMetrics(feature=ANALYSIS, run_key="r-1"))
    result = await graph.ainvoke({TRANSCRIPT: "회의 전사"}, context=context)
    return result, calls, context


async def test_섹션이_전부_돈다() -> None:
    result, _, _ = await _run(_policy())
    assert sorted(result[SECTIONS]) == sorted(KEYS)


async def test_실패가_없으면_섹션마다_한_번만_부른다() -> None:
    _, calls, _ = await _run(_policy())
    assert calls == dict.fromkeys(KEYS, 1)


async def test_흔들린_섹션만_다시_부른다() -> None:
    """이게 섹션별 재시도입니다. 전체를 다시 돌면 셋이 다 2가 됩니다."""
    _, calls, _ = await _run(_policy(), fails={"action_items": {1}})
    assert calls == {"overview": 1, "action_items": 2, "insights": 1}


async def test_타임아웃이_재시도된다() -> None:
    """기본 `retry_on`은 `TimeoutError`를 `OSError`로 보고 거릅니다."""
    result, _, _ = await _run(_policy(), fails={"overview": {1}})
    assert result[SECTIONS]["overview"] == "overview 결과"


async def test_섹션마다_재시도_횟수를_다르게_준다() -> None:
    """Langfuse에서 그 섹션만 흔들리는 게 보일 때 여기만 올립니다."""
    _, calls, _ = await _run(_policy(insights=2), fails={"insights": {1, 2}})
    assert calls["insights"] == 3


async def test_넉넉한_예산이면_오래_걸려도_섹션이_다_찬다() -> None:
    """아래 테스트와 짝입니다. 같은 지연에서 예산만 달라지는 것을 봅니다."""
    result, _, _ = await _run(_policy(), delay=0.2)
    assert sorted(result[SECTIONS]) == sorted(KEYS)


async def test_섹션마다_제한_시간을_다르게_준다() -> None:
    """**예산이 정책에서 끝나지 않고 노드까지 닿습니다.** 짧게 준 섹션만 잘립니다."""
    with pytest.raises(TimeoutError):
        await _run(_policy(timeouts={"insights": 0.05}, insights=0), delay=0.2)


async def test_재시도를_0으로_두면_한_번만_부른다() -> None:
    with pytest.raises(Exception, match="시도 1 실패"):
        await _run(_policy(overview=0), fails={"overview": {1}})


async def test_재시도까지_실패하면_올라간다() -> None:
    """부분 성공을 안 내보냅니다. callback 계약에 부분이라는 상태가 없습니다."""
    with pytest.raises(Exception, match="시도 2 실패"):
        await _run(_policy(), fails={"insights": {1, 2}})


async def test_attempts를_섹션별로_센다() -> None:
    """trace에 싣는 값입니다. 안 세면 재시도가 늘어도 조용합니다."""
    _, _, context = await _run(_policy(), fails={"action_items": {1}})
    assert context.attempts == {"overview": 1, "action_items": 2, "insights": 1}


def test_재시도_0이면_정책을_안_단다() -> None:
    assert retry_policy(AnalysisLimits(retry=0, timeout_seconds=25)) is None


def test_max_attempts는_첫_시도를_포함한다() -> None:
    policy = retry_policy(AnalysisLimits(retry=1, timeout_seconds=25))
    assert policy is not None and policy.max_attempts == 2


def test_우리_버그는_다시_부르지_않는다() -> None:
    """두 번 불러도 같습니다. LangGraph의 판정을 그대로 씁니다."""
    assert not worth_retrying(ValueError("우리 실수"))


def test_감싼_타임아웃도_알아본다() -> None:
    """LangChain이 원인을 감싸서 올려보내는 경우가 있습니다."""
    wrapped = RuntimeError("모델 호출 실패")
    wrapped.__cause__ = TimeoutError()
    assert is_timeout(wrapped)
