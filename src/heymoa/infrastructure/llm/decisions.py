"""`PropositionJudge` 의 OpenRouter decisions 구현입니다(Jev, alpha 엔드포인트).

한 호출에 전사 하나와 물음 묶음을 싣고, 물음마다 Noul 점수를 받습니다. 채팅과 같은
게이트웨이 키로 나갑니다.
"""

from collections.abc import Mapping, Sequence

import httpx

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.interfaces.live.judge import (
    JudgeQuestion,
    JudgeUnavailableError,
    PropositionJudge,
)
from heymoa.infrastructure.llm.models import NO_RETENTION

__all__ = ["DECISIONS_PATH", "JevDecisions"]

DECISIONS_PATH = "/api/alpha/decisions"
"""게이트웨이 원점 기준 경로입니다. 채팅의 `/api/v1` 과 판이 다릅니다."""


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
            "provider": NO_RETENTION,
        }
        try:
            response = await self._client.post(DECISIONS_PATH, json=body, timeout=self._timeout)
            response.raise_for_status()
            answers = response.json()["answers"]
            # 답이 빠진 물음은 뺍니다. 하나 때문에 나머지 점수까지 버리지 않습니다.
            return {
                item.key: float(answers[item.key]["noul"])
                for item in questions
                if item.key in answers
            }
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            raise JudgeUnavailableError(type(error).__name__) from error
