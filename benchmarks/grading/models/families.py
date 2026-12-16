"""두 계열(gpt-6-sol, Sonnet)에 구조화된 답 하나를 묻습니다. 정답 생성·정답 대조·번역이 같이 씁니다.

둘 다 구독 경로라 과금도 카세트도 없습니다. 같은 물음을 다시 부르지 않도록 지시문·입력·스키마 지문을
키로 레포 밖 캐시에 남기고, 다시 채점하면 캐시에서 같은 답을 읽습니다.
"""

import asyncio
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from benchmarks.meeting_links.cache import JsonCache, fingerprint
from benchmarks.meeting_links.codex import CodexRegistry
from benchmarks.meeting_links.judge import ask_sonnet
from benchmarks.settings import UnitJudgeSettings

__all__ = ["Ask", "Family", "SubscriptionFamilies"]

_CODEX_ATTEMPTS = 2


class Family(StrEnum):
    SOL = "sol"
    SONNET = "sonnet"

    def other(self) -> "Family":
        return Family.SONNET if self is Family.SOL else Family.SOL


type Ask = Callable[[Family, str, str, dict[str, Any]], Awaitable[Any]]
"""(계열, 지시문, 입력, 스키마) → 답입니다. 끝내 답을 못 받으면 None 이고, 부르는 쪽이 판정 빠짐으로 셉니다."""


class SubscriptionFamilies:
    def __init__(self, settings: UnitJudgeSettings, cache: str) -> None:
        """Args:
        cache: 캐시 파일 이름입니다. 쓰임(정답·대조·번역)마다 따로 둡니다.
        """
        self._settings = settings
        self._cache = JsonCache(cache)
        self._codex = CodexRegistry(settings.sol_model, effort=settings.sol_effort)
        self._gates = {family: asyncio.Semaphore(settings.concurrency) for family in Family}

    async def ask(self, family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        model = (
            f"{self._settings.sol_model}/{self._settings.sol_effort}"
            if family is Family.SOL
            else self._settings.sonnet_model
        )
        key = fingerprint(family.value, model, system, human, schema)
        if (cached := self._cache.get(key)) is not None:
            return cached
        async with self._gates[family]:
            got = await (
                self._ask_sol(system, human, schema)
                if family is Family.SOL
                else ask_sonnet(system, human, schema, self._settings.sonnet_model)
            )
        if got:
            self._cache.put(key, got)
        return got

    async def _ask_sol(self, system: str, human: str, schema: dict[str, Any]) -> Any:
        bound = self._codex.chat_model(None).with_structured_output(schema)
        for _ in range(_CODEX_ATTEMPTS):
            try:
                return await bound.ainvoke([SystemMessage(system), HumanMessage(human)])
            except Exception:  # noqa: BLE001, S112 — 다음 시도로 갑니다
                continue
        return None
