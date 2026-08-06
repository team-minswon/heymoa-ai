"""분석 그래프. 섹션이 독립으로 돌고 **재시도도 섹션마다 독립입니다.**

전체를 다시 도는 것과 다릅니다 — 그건 이미 성공한 섹션의 돈을 다시 씁니다. 흔들리는
섹션이 어느 것인지는 Langfuse가 알려주고, 그때 그 섹션의 `retry:` 한 줄만 올립니다.

**무엇을 다시 부르는지 반드시 봅니다.** 판정은 `timeouts.py`의 목록 둘이 갖습니다.
타임아웃과 429가 빠지면 가장 다시 해볼 값이 있는 실패에서 재시도가 안 일어나고,
400이 들어가면 같은 요청에 과금만 세 번 납니다.
"""

import asyncio
from typing import Any

import httpx
import openai
import pytest
from litellm import exceptions as litellm_errors

from heymoa.application.policies.sections import AnalysisLimits, AnalysisPolicy, SectionPolicy
from heymoa.domain.entities.analysis import MeetingItem
from heymoa.infrastructure.agent.analysis import build_analysis_graph, retry_policy
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.state import SECTIONS, TRANSCRIPT, Items
from heymoa.infrastructure.agent.analysis.timeouts import is_timeout, worth_retrying
from heymoa.infrastructure.llm.prompts import PromptSource, ResolvedPrompt
from heymoa.infrastructure.observability import ANALYSIS, TurnMetrics
from tests.doubles.models import Structured, reply

KEYS = ("overview", "action_items", "decisions")


def _made(key: str) -> tuple[MeetingItem, ...]:
    """그 섹션이 만들어 낸 항목입니다. 근거는 이 파일이 보는 것이 아닙니다."""
    return (MeetingItem(content=f"{key} 결과"),)


class _Prompts(PromptSource):
    async def resolve(self, name: str) -> ResolvedPrompt:
        return ResolvedPrompt("지시", None)


class _Model(Structured):
    """`fails`에 적힌 시도 번호에서만 던지고, `delay`만큼 걸립니다."""

    def __init__(
        self, key: str, calls: dict[str, int], fails: dict[str, set[int]], delay: float
    ) -> None:
        self.key = key
        self.calls = calls
        self.fails = fails
        self.delay = delay

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, Any]:
        self.calls[self.key] = self.calls.get(self.key, 0) + 1
        await asyncio.sleep(self.delay)
        if self.calls[self.key] in self.fails.get(self.key, set()):
            raise TimeoutError(f"{self.key} 시도 {self.calls[self.key]} 실패")
        return reply(f"{self.key} 결과")


class _Registry:
    """섹션마다 다른 지연을 줍니다. 빠른 섹션과 잘리는 섹션을 한 실행에 섞으려면 필요합니다."""

    def __init__(
        self, calls: dict[str, int], fails: dict[str, set[int]], delays: dict[str, float]
    ) -> None:
        self.calls = calls
        self.fails = fails
        self.delays = delays

    def chat_model(self, spec: SectionPolicy) -> _Model:
        return _Model(spec.key, self.calls, self.fails, self.delays.get(spec.key, 0.0))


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


def _context() -> AnalysisContext:
    return AnalysisContext(run_key="r-1", metrics=TurnMetrics(feature=ANALYSIS, run_key="r-1"))


def _graph(
    policy: AnalysisPolicy,
    calls: dict[str, int],
    fails: dict[str, set[int]] | None = None,
    delays: dict[str, float] | None = None,
) -> Any:
    return build_analysis_graph(policy, _Registry(calls, fails or {}, delays or {}), _Prompts())  # type: ignore[arg-type]


async def _run(
    policy: AnalysisPolicy,
    fails: dict[str, set[int]] | None = None,
    delay: float = 0.0,
) -> tuple[dict[str, Any], dict[str, int], AnalysisContext]:
    calls: dict[str, int] = {}
    context = _context()
    result = await _graph(policy, calls, fails, dict.fromkeys(KEYS, delay)).ainvoke(
        {TRANSCRIPT: "회의 전사"}, context=context
    )
    return result, calls, context


async def _stream_into(
    done: Items,
    context: AnalysisContext,
    policy: AnalysisPolicy,
    delays: dict[str, float],
    calls: dict[str, int] | None = None,
) -> None:
    """끝난 섹션을 끝나는 대로 `done`에 모읍니다.

    한 노드가 던지면 `ainvoke`는 결과 dict 자체를 안 돌려줘서, 나머지 섹션이 자기 결과를
    채웠는지를 볼 자리가 여기밖에 없습니다.
    """
    graph = _graph(policy, calls if calls is not None else {}, delays=delays)
    async for chunk in graph.astream({TRANSCRIPT: "회의 전사"}, context=context):
        for update in chunk.values():
            done.update(update[SECTIONS])


async def test_섹션이_전부_돈다() -> None:
    result, _, _ = await _run(_policy())
    assert sorted(result[SECTIONS]) == sorted(KEYS)


async def test_실패가_없으면_섹션마다_한_번만_부른다() -> None:
    _, calls, _ = await _run(_policy())
    assert calls == dict.fromkeys(KEYS, 1)


async def test_흔들린_섹션만_다시_부른다() -> None:
    """이게 섹션별 재시도입니다. 전체를 다시 돌면 셋이 다 2가 됩니다."""
    _, calls, _ = await _run(_policy(), fails={"action_items": {1}})
    assert calls == {"overview": 1, "action_items": 2, "decisions": 1}


async def test_타임아웃이_재시도된다() -> None:
    """기본 `retry_on`은 `TimeoutError`를 `OSError`로 보고 거릅니다."""
    result, _, _ = await _run(_policy(), fails={"overview": {1}})
    assert result[SECTIONS]["overview"] == _made("overview")


async def test_섹션마다_재시도_횟수를_다르게_준다() -> None:
    """Langfuse에서 그 섹션만 흔들리는 게 보일 때 여기만 올립니다."""
    _, calls, _ = await _run(_policy(decisions=2), fails={"decisions": {1, 2}})
    assert calls["decisions"] == 3


async def test_넉넉한_예산이면_오래_걸려도_섹션이_다_찬다() -> None:
    """아래 테스트와 짝입니다. 같은 지연에서 예산만 달라지는 것을 봅니다."""
    result, _, _ = await _run(_policy(), delay=0.2)
    assert sorted(result[SECTIONS]) == sorted(KEYS)


async def test_섹션마다_제한_시간을_다르게_준다() -> None:
    """**예산이 정책에서 끝나지 않고 노드까지 닿습니다.** 짧게 준 섹션만 잘립니다."""
    with pytest.raises(TimeoutError):
        await _run(_policy(timeouts={"decisions": 0.05}, decisions=0), delay=0.2)


async def test_잘린_섹션_말고_나머지는_자기_결과를_채운다() -> None:
    """짧은 예산은 그 섹션만 끊습니다. 프로덕션에서 overview·action_items가 8초에 끝나고
    decisions만 60초에 잘리는 모양입니다."""
    done: Items = {}
    with pytest.raises(TimeoutError):
        await _stream_into(
            done, _context(), _policy(timeouts={"decisions": 0.05}, decisions=0), {"decisions": 0.3}
        )
    assert done == {"overview": _made("overview"), "action_items": _made("action_items")}


async def test_잘린_섹션은_산출물로_세지_않는다() -> None:
    """`mark_output`·`record_usage`가 예산 안쪽에 있으면 안 받은 응답을 지표에 싣습니다."""
    context = _context()
    with pytest.raises(TimeoutError):
        await _stream_into(
            {}, context, _policy(timeouts={"decisions": 0.05}, decisions=0), {"decisions": 0.3}
        )
    assert context.metrics.events == 2


async def test_섹션별_예산으로_잘려도_재시도한다() -> None:
    """decisions 최악이 예산 두 배 + 백오프인 근거입니다. 여기서 1이 되면 최악은 절반입니다."""
    calls: dict[str, int] = {}
    with pytest.raises(TimeoutError):
        await _stream_into(
            {}, _context(), _policy(timeouts={"decisions": 0.05}), {"decisions": 0.3}, calls
        )
    assert calls == {"overview": 1, "action_items": 1, "decisions": 2}


async def test_재시도를_0으로_두면_한_번만_부른다() -> None:
    with pytest.raises(Exception, match="시도 1 실패"):
        await _run(_policy(overview=0), fails={"overview": {1}})


async def test_재시도까지_실패하면_올라간다() -> None:
    """부분 성공을 안 내보냅니다. callback 계약에 부분이라는 상태가 없습니다."""
    with pytest.raises(Exception, match="시도 2 실패"):
        await _run(_policy(), fails={"decisions": {1, 2}})


async def test_attempts를_섹션별로_센다() -> None:
    """trace에 싣는 값입니다. 안 세면 재시도가 늘어도 조용합니다."""
    _, _, context = await _run(_policy(), fails={"action_items": {1}})
    assert context.attempts == {"overview": 1, "action_items": 2, "decisions": 1}


def test_재시도_0이면_정책을_안_단다() -> None:
    assert retry_policy(AnalysisLimits(retry=0, timeout_seconds=25)) is None


def test_max_attempts는_첫_시도를_포함한다() -> None:
    policy = retry_policy(AnalysisLimits(retry=1, timeout_seconds=25))
    assert policy is not None and policy.max_attempts == 2


def test_우리_버그는_다시_부르지_않는다() -> None:
    """두 번 불러도 같습니다."""
    assert not worth_retrying(ValueError("우리 실수"))


def _openai_error(kind: type[openai.APIStatusError], status: int) -> openai.APIStatusError:
    request = httpx.Request("POST", "http://gateway/v1/chat")
    return kind("오류", response=httpx.Response(status, request=request), body=None)


def test_429는_다시_부른다() -> None:
    """섹션 셋이 같이 돌면 게이트웨이가 이걸 냅니다. 안 부르면 섹션이 빈 채로 나갑니다."""
    assert worth_retrying(_openai_error(openai.RateLimitError, 429))


def test_감싼_연결_실패도_알아본다() -> None:
    """LangChain이 원인을 감싸도 사슬을 걷습니다."""
    wrapped = RuntimeError("모델 호출 실패")
    wrapped.__cause__ = openai.APIConnectionError(request=httpx.Request("POST", "http://x"))

    assert worth_retrying(wrapped)


def test_400은_다시_부르지_않는다() -> None:
    """요청이 잘못된 것이라 두 번 불러도 같습니다. 과금만 늡니다."""
    assert not worth_retrying(_openai_error(openai.BadRequestError, 400))


def _litellm_error(kind: type[Any], status: int) -> Exception:
    """게이트웨이 응답이 `ChatLiteLLM`을 거쳐 도착하는 모양입니다. `bedrock/*` 경로입니다."""
    request = httpx.Request("POST", "http://gateway/v1/chat")
    error: Exception = kind(
        "게이트웨이", "openai", "gpt-5", response=httpx.Response(status, request=request)
    )
    return error


def test_게이트웨이_429가_litellm_타입으로_와도_다시_부른다() -> None:
    """**`bedrock/*`는 `ChatLiteLLM`으로 나갑니다.** 그 경로의 429는 litellm 타입으로
    도착하는데, 그것이 openai 타입의 하위가 아니면 목록이 통째로 헛돕니다."""
    assert worth_retrying(_litellm_error(litellm_errors.RateLimitError, 429))


def test_게이트웨이_503도_다시_부른다() -> None:
    """**5xx는 타입이 아니라 상태 코드로 봅니다.**

    litellm은 503을 `ServiceUnavailableError`로 올리고, 그것은 `openai.APIStatusError`
    바로 아래라 `openai.InternalServerError`를 찾는 방식으로는 샙니다.
    """
    assert worth_retrying(_litellm_error(litellm_errors.ServiceUnavailableError, 503))


def test_원인을_지운_400은_다시_부르지_않는다() -> None:
    """**`from None`은 "이 원인은 내 것이 아니다"라는 선언입니다.**

    429를 처리하다가 400을 올리는 자리(fallback·router)가 있고, 사슬이 그것을
    같이 세면 같은 잘못된 요청에 과금이 세 번 납니다.
    """
    try:
        try:
            raise _openai_error(openai.RateLimitError, 429)
        except openai.RateLimitError:
            raise _openai_error(openai.BadRequestError, 400) from None
    except openai.BadRequestError as exc:
        assert not worth_retrying(exc)


def test_감싼_타임아웃도_알아본다() -> None:
    """LangChain이 원인을 감싸서 올려보내는 경우가 있습니다."""
    wrapped = RuntimeError("모델 호출 실패")
    wrapped.__cause__ = TimeoutError()
    assert is_timeout(wrapped)
