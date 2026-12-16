"""Codex 구독으로 모델을 부르는 대역입니다. 게이트웨이 비용 없이 품질·오류율을 잴 때 씁니다.

공식 Python SDK(`openai-codex`)로 앱 서버 하나를 띄워 두고, 호출마다 일회용 스레드를 열어
`output_schema` 로 스키마를 강제합니다. 시스템 프롬프트는 Codex 기본 지시를 대신하고, 작업 폴더는
빈 임시 폴더라 레포의 지시 파일이 섞이지 않습니다.

**지연은 운영과 비교할 수 없고**, 벤치마크 계측(원장·카세트)을 지나지 않습니다. 모델도 운영 학생과
같은 계열의 다른 모델입니다. 결과를 읽을 때 이 셋을 같이 적습니다.
"""

import json
import tempfile
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from openai_codex import ApprovalMode, AsyncCodex, CodexConfig, Sandbox

from heymoa.application.policies.nodes import NodeSpec

__all__ = ["CodexRegistry"]

# 앱 서버는 일회용 스레드를 닫아도 메모리를 돌려주지 않아 호출당 ~13MB 씩 쌓입니다(10-01 실측, 구독 해지로도 안 줄어듦).
# 이만큼 쓴 앱 서버는 새 호출을 안 받고, 진행 중인 호출이 끝나면 닫습니다. 한 대가 ~2.6GB 를 넘지 않습니다.
_CALLS_PER_SERVER = 200


_CODEX_EFFORT = {"minimal": "low"}
"""Codex 의 gpt-6-luna 가 안 받는 값을 받는 값으로 옮깁니다. 운영 게이트웨이(OpenRouter)도 `minimal` 을
`low` 와 같은 추론량으로 돌립니다(10-22 실측: 추론 토큰 평균 610·601, `none` 은 0)."""


class CodexRegistry:
    """`ModelRegistry.chat_model` 자리를 대신합니다. 자리(spec)와 상관없이 같은 Codex 모델입니다."""

    def __init__(self, model_name: str, effort: str | None = "low") -> None:
        """Args:
        effort: 모든 자리에 쓸 추론 강도입니다. None 이면 자리(spec)마다 그 자리의 강도를 씁니다.
        """
        self._folder = tempfile.mkdtemp(prefix="codex-bench-")
        self._servers = _Servers(self._folder)
        self._model_name = model_name
        self._effort = effort

    def chat_model(self, spec: NodeSpec | None, **kwargs: object) -> BaseChatModel:
        effort = self._effort or (spec.effort.value if spec is not None else None)
        if effort is None:
            raise ValueError("추론 강도를 정하지 않은 구독 학생에는 자리(spec)를 줘야 합니다")
        effort = _CODEX_EFFORT.get(effort, effort)
        return _CodexModel(self._servers, self._folder, self._model_name, effort)  # type: ignore[return-value]


class _Servers:
    """앱 서버를 `_CALLS_PER_SERVER` 호출마다 갈아 끼웁니다. 다 쓴 서버는 마지막 호출이 끝날 때 닫습니다."""

    def __init__(self, folder: str) -> None:
        self._folder = folder
        self._current = AsyncCodex(CodexConfig(cwd=folder))
        self._calls = 0
        self._in_flight: dict[int, int] = {}

    @asynccontextmanager
    async def lease(self) -> AsyncIterator[AsyncCodex]:
        if self._calls >= _CALLS_PER_SERVER:
            retired = self._current
            self._current, self._calls = AsyncCodex(CodexConfig(cwd=self._folder)), 0
            await self._close_if_idle(retired)
        codex = self._current
        self._calls += 1
        self._in_flight[id(codex)] = self._in_flight.get(id(codex), 0) + 1
        try:
            yield codex
        finally:
            self._in_flight[id(codex)] -= 1
            if codex is not self._current:
                await self._close_if_idle(codex)

    async def _close_if_idle(self, codex: AsyncCodex) -> None:
        if not self._in_flight.get(id(codex)):
            self._in_flight.pop(id(codex), None)
            await codex.close()


class _CodexModel:
    """회의 모듈과 현행 생성기가 쓰는 `with_structured_output(...).ainvoke(메시지)` 만 흉내 냅니다."""

    def __init__(self, servers: _Servers, folder: str, model_name: str, effort: str) -> None:
        self._servers = servers
        self._folder = folder
        self._model_name = model_name
        self._effort = effort

    def with_structured_output(self, schema: Any, **kwargs: Any) -> "_Bound":
        bare = schema.get("schema", schema) if isinstance(schema, dict) else schema
        return _Bound(self, bare, bool(kwargs.get("include_raw", False)))

    async def run(self, messages: Sequence[BaseMessage], schema: dict[str, Any]) -> str:
        system = "\n\n".join(str(m.content) for m in messages if m.type == "system")
        human = "\n\n".join(str(m.content) for m in messages if m.type != "system")
        async with self._servers.lease() as codex:
            return await self._run_on(codex, system, human, schema)

    async def _run_on(
        self, codex: AsyncCodex, system: str, human: str, schema: dict[str, Any]
    ) -> str:
        thread = await codex.thread_start(
            approval_mode=ApprovalMode.deny_all,
            base_instructions=system or None,
            cwd=self._folder,
            ephemeral=True,
            sandbox=Sandbox.read_only,
        )
        result = await thread.run(
            human,
            effort=self._effort,  # type: ignore[arg-type]
            model=self._model_name,
            output_schema=schema,
        )
        if result.final_response is None:
            raise RuntimeError(f"Codex 턴이 응답 없이 끝났습니다: status={result.status}")
        return str(result.final_response)


class _Bound:
    def __init__(self, model: _CodexModel, schema: dict[str, Any], include_raw: bool) -> None:
        self._model = model
        self._schema = schema
        self._include_raw = include_raw

    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        text = await self._model.run(_as_messages(messages), self._schema)
        parsed = json.loads(text)
        if not self._include_raw:
            return parsed
        return {"raw": AIMessage(content=text), "parsed": parsed, "parsing_error": None}


def _as_messages(value: Any) -> list[BaseMessage]:
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [m for m in value if isinstance(m, BaseMessage)]
    return []
