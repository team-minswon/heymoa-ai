"""프롬프트를 어디서 가져오고, 그 호출을 Langfuse 버전에 어떻게 붙이는가.

실제 Langfuse도 실제 모델도 부르지 않습니다. `get_client`와 모델을 갈아끼웁니다.
"""

import hashlib
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableLambda

from heymoa.application.policies.runtime import PromptFetchPolicy
from heymoa.infrastructure.llm import prompts as prompts_module
from heymoa.infrastructure.llm.prompts import (
    LangfusePrompts,
    ProductionPrompts,
    ResolvedPrompt,
    StaticPrompts,
    call_linked,
    per_run,
    stable,
)

FETCH = PromptFetchPolicy(timeout_seconds=2, max_retries=1, audit_interval_seconds=600)
FALLBACKS = {"chat/meeting": "코드-상수"}


async def test_코드_상수_구현은_담긴_값을_그대로_돌려준다() -> None:
    resolved = await StaticPrompts(FALLBACKS).resolve("chat/meeting")

    assert (resolved.text, resolved.langfuse_prompt) == ("코드-상수", None)
    digest = hashlib.sha256("코드-상수".encode()).hexdigest()
    assert resolved.version == f"sha256:{digest}"


async def test_모르는_이름은_조용히_비우지_않는다() -> None:
    """빈 지시로 모델을 부르면 답이 엉뚱해지고 원인을 찾을 자리가 없습니다."""
    with pytest.raises(KeyError):
        await StaticPrompts(FALLBACKS).resolve("chat/없음")


class _Prompt:
    def __init__(self, text: str, *, is_fallback: bool) -> None:
        self.prompt = text
        self.is_fallback = is_fallback


class _Client:
    """Langfuse 클라이언트 자리입니다. 받은 인자를 `seen`에 남깁니다."""

    def __init__(self, prompt: _Prompt, seen: dict[str, Any]) -> None:
        self._prompt = prompt
        self._seen = seen

    def get_prompt(self, name: str, /, **kwargs: Any) -> _Prompt:
        self._seen["name"] = name
        self._seen.update(kwargs)
        return self._prompt


def _langfuse(
    monkeypatch: pytest.MonkeyPatch, prompt: _Prompt
) -> tuple[LangfusePrompts, dict[str, Any]]:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(prompts_module, "get_client", lambda: _Client(prompt, seen))
    return LangfusePrompts(FALLBACKS, FETCH), seen


async def test_링크로_client_객체를_그대로_준다(monkeypatch: pytest.MonkeyPatch) -> None:
    """텍스트가 아니라 객체여야 Langfuse가 이 호출을 그 버전에 붙입니다."""
    prompt = _Prompt("langfuse-에서-온-값", is_fallback=False)
    source, _ = _langfuse(monkeypatch, prompt)

    assert (await source.resolve("chat/meeting")).langfuse_prompt is prompt


async def test_조회_인자가_계약대로다(monkeypatch: pytest.MonkeyPatch) -> None:
    """**타임아웃과 재시도가 곧 첫 토큰 지연입니다.** 기본값(수 초 × 여러 번)이면 사람이 기다립니다."""
    source, seen = _langfuse(monkeypatch, _Prompt("값", is_fallback=False))

    await source.resolve("chat/meeting")

    assert (seen["label"], seen["type"], seen["fallback"]) == ("production", "text", "코드-상수")
    assert (seen["max_retries"], seen["fetch_timeout_seconds"]) == (
        FETCH.max_retries,
        FETCH.timeout_seconds,
    )


async def test_fallback이_쓰이면_링크를_만들지_않는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """Langfuse가 죽어 fallback으로 답하면 그 텍스트는 코드 상수라 링크할 버전이 없습니다."""
    source, _ = _langfuse(monkeypatch, _Prompt("코드-상수", is_fallback=True))

    resolved = await source.resolve("chat/meeting")

    assert (resolved.text, resolved.langfuse_prompt) == ("코드-상수", None)


async def test_prompt_version은_source가_아니라_실제_본문으로_고정한다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, _ = _langfuse(monkeypatch, _Prompt("같은 본문", is_fallback=False))
    remote = await source.resolve("chat/meeting")
    static = await StaticPrompts({"chat/meeting": "같은 본문"}).resolve("chat/meeting")

    assert remote.version == static.version
    assert remote.version == f"sha256:{hashlib.sha256('같은 본문'.encode()).hexdigest()}"


async def test_대조용_원본은_캐시를_건너뛴다(monkeypatch: pytest.MonkeyPatch) -> None:
    """캐시된 옛 값은 지금 production이 아닙니다. 그것으로 대조하면 갈림이 안 보입니다."""
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        prompts_module, "get_client", lambda: _Client(_Prompt("값", is_fallback=False), seen)
    )

    await ProductionPrompts(FETCH).resolve("chat/meeting")

    assert seen["cache_ttl_seconds"] == 0


async def test_대조용_원본은_fallback을_안_준다(monkeypatch: pytest.MonkeyPatch) -> None:
    """fallback을 주면 조회가 실패해도 코드 상수가 돌아와 `같음`으로 보입니다."""
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        prompts_module, "get_client", lambda: _Client(_Prompt("값", is_fallback=False), seen)
    )

    await ProductionPrompts(FETCH).resolve("chat/meeting")

    assert "fallback" not in seen


async def test_대조용_원본은_조회가_실패하면_예외를_낸다() -> None:
    """부르는 쪽(`drift.audit`)이 이것을 "확인 못 함"으로 셉니다."""

    class _Broken:
        def get_prompt(self, name: str, /, **kwargs: Any) -> Any:
            raise RuntimeError(name)

    with pytest.raises(RuntimeError):
        await ProductionPrompts(FETCH, client=_Broken()).resolve("chat/meeting")


async def test_대조용_원본은_받은_클라이언트를_쓴다() -> None:
    """스크립트는 전역이 아니라 자기가 만든 클라이언트로 봅니다."""
    seen: dict[str, Any] = {}
    prompt = _Prompt("langfuse-에서-온-값", is_fallback=False)

    resolved = await ProductionPrompts(FETCH, client=_Client(prompt, seen)).resolve("chat/meeting")

    assert (resolved.text, resolved.langfuse_prompt) == ("langfuse-에서-온-값", prompt)


STABLE = stable(SystemMessage("지시"))
PER_RUN = per_run(SystemMessage("전사"))
HISTORY = [HumanMessage("질문")]


def _capture() -> tuple[Runnable[Any, Any], list[Any]]:
    """모델 자리입니다. 받은 입력을 그대로 모아 둡니다."""
    seen: list[Any] = []

    async def run(value: Any) -> AIMessage:
        seen.append(value)
        return AIMessage("답")

    return RunnableLambda(run), seen


async def test_배포마다_바뀌는_것이_실행마다_바뀌는_것보다_앞에_간다() -> None:
    """**캐시가 앞에서부터 일치하는 구간만 먹습니다.** 뒤집혀도 오류가 안 나고 요금만 오릅니다."""
    model, seen = _capture()

    await call_linked(model, ResolvedPrompt("chat/note", "지시"), STABLE, PER_RUN, HISTORY)

    assert [m.content for m in seen[0]] == ["지시", "전사", "질문"]


async def test_링크가_없으면_모델을_바로_부른다() -> None:
    """template을 끼우면 전사에 섞인 `{}`를 변수로 오해할 위험만 늘고 얻는 것이 없습니다."""
    model, seen = _capture()

    await call_linked(model, ResolvedPrompt("chat/note", "지시"), STABLE, PER_RUN, HISTORY)

    assert isinstance(seen[0], list)


async def test_링크가_있으면_template을_거쳐_부른다() -> None:
    """링크는 template의 `on_chain_start`에서만 등록됩니다. 모델 config로 넣으면 벗겨집니다."""
    model, seen = _capture()

    await call_linked(
        model, ResolvedPrompt("chat/note", "지시", object()), STABLE, PER_RUN, HISTORY
    )

    assert [m.content for m in seen[0].to_messages()] == ["지시", "전사", "질문"]
