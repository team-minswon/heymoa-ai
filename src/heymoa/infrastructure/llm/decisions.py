"""`PropositionJudge` 의 OpenRouter decisions 구현입니다."""

from collections.abc import Mapping, Sequence

import httpx

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.interfaces.live.judge import (
    JudgeQuestion,
    JudgeUnavailableError,
    PropositionJudge,
)
from heymoa.infrastructure.llm.gateway.client_factory import NO_TRAINING

__all__ = ["DECISIONS_PATH", "JevDecisions"]

DECISIONS_PATH = "/api/alpha/decisions"
"""게이트웨이 원점 기준의 decisions 경로입니다."""


class JevDecisions(PropositionJudge):
    def __init__(self, client: httpx.AsyncClient, *, model: str, timeout_seconds: float) -> None:
        self._client = client
        self._model = model
        self._timeout = timeout_seconds

    async def score(
        self, state: Mapping[str, JsonValue], questions: Sequence[JudgeQuestion]
    ) -> Mapping[str, float]:
        if not questions:
            return {}
        body = {
            "model": self._model,
            "state": dict(state),
            "questions": {
                item.key: {
                    "type": "noul",
                    "instructions": item.instruction,
                    "criteria": {"true": item.holds, "false": item.not_holds},
                }
                for item in questions
            },
            "provider": NO_TRAINING,
        }
        try:
            response = await self._client.post(DECISIONS_PATH, json=body, timeout=self._timeout)
            response.raise_for_status()
            answers = response.json()["answers"]
            return {
                item.key: float(answers[item.key]["noul"])
                for item in questions
                if item.key in answers
            }
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            raise JudgeUnavailableError(type(error).__name__) from error
