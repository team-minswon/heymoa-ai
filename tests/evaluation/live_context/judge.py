import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from benchmarks.grading.models.client import build_judge_model
from tests.evaluation.live_context._judge_contract import (
    CALIBRATION_CASES,
    JudgeBatch,
    JudgeScore,
    validate_judgments,
)
from tests.evaluation.live_context._judge_contract import (
    CALIBRATION_GROUNDED as CALIBRATION_GROUNDED,
)
from tests.evaluation.live_context._judge_contract import (
    CALIBRATION_HALLUCINATED as CALIBRATION_HALLUCINATED,
)
from tests.evaluation.live_context._judge_contract import (
    CALIBRATION_OMITTED as CALIBRATION_OMITTED,
)
from tests.evaluation.live_context.matching import ActualUnit
from tests.evaluation.live_context.public_smoke import PublicSmokeCase

JUDGE_MODEL = "google/gemini-2.5-flash"
"""판정자입니다. **대상과 다른 family를 씁니다** — 대상은 OpenAI 계열입니다.

ragas 쪽 판정자와 같은 이유로 골랐습니다(`chatbot/test_generation_quality.py`의
`JUDGE_MODEL` 설명에 실측이 있습니다). **다만 이 경로는 따로 재지 않았습니다** —
여기는 구조화 출력과 배치 판정을 쓰는 다른 배선입니다.

재는 자리는 이미 있습니다. `_judge_contract.validate_judgments` 가 매 실행마다
calibration 케이스로 근거·환각·누락을 가르는지 보고, 못 가르면 올립니다.
**그 게이트가 이 모델의 첫 판정입니다.**

**이 모델은 허용 provider 목록 밖의 family입니다.** 그래서 클라이언트를 `ModelRegistry`가
아니라 `judges.build_judge_model`로 세웁니다 — 이유는 그쪽 설명에 있습니다.
"""

JUDGE_TIMEOUT_SECONDS = 120.0
"""판정 한 번의 상한입니다. 한 번에 dataset 전체를 배치로 매기므로 짧게 잡지 않습니다.

게이트웨이 정책의 한 호출 상한과 지금은 같은 값이지만, 그쪽이 바뀌어도 자는 안 움직이게
따로 둡니다.
"""


@dataclass(frozen=True, slots=True)
class JudgeRun:
    scores: tuple[JudgeScore, ...]
    judge_ms: int
    input_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    reasoning_tokens: int
    output_tokens: int

    def report(self) -> dict[str, Any]:
        return {
            "model": JUDGE_MODEL,
            "judgeMs": self.judge_ms,
            "inputTokens": self.input_tokens,
            "cacheReadTokens": self.cache_read_tokens,
            "cacheWriteTokens": self.cache_write_tokens,
            "reasoningTokens": self.reasoning_tokens,
            "outputTokens": self.output_tokens,
            "scores": [score.model_dump(by_alias=True) for score in self.scores],
        }


def build_live_context_judge(api_key: str, base_url: str) -> "LiveContextJudge":
    """판정자를 세웁니다. **재시도를 끕니다** — 배치 한 번이 dataset 전체라 다시 부르면
    같은 회차를 두 번 과금합니다.
    """
    return LiveContextJudge(
        build_judge_model(
            JUDGE_MODEL,
            api_key,
            base_url,
            timeout_seconds=JUDGE_TIMEOUT_SECONDS,
            max_retries=0,
        )
    )


class LiveContextJudge:
    def __init__(
        self,
        model: BaseChatModel,
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._model = model.with_structured_output(
            JudgeBatch,
            method="function_calling",
            strict=False,
            include_raw=True,
        )
        self._monotonic = monotonic

    async def judge(
        self,
        cases: Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]],
    ) -> JudgeRun:
        payload = build_judge_payload(cases)
        started = self._monotonic()
        response = await self._model.ainvoke(
            [
                SystemMessage(_RUBRIC),
                HumanMessage(render_judge_payload(payload)),
            ]
        )
        judge_ms = max(0, round((self._monotonic() - started) * 1000))
        parsed, raw = _response(response)
        expected_ids = tuple(case.name for case, _ in cases)
        scores = validate_judgments(parsed, expected_case_ids=expected_ids)
        usage = _usage(raw)
        return JudgeRun(
            scores,
            judge_ms,
            usage["input"],
            usage["cache_read"],
            usage["cache_write"],
            usage["reasoning"],
            usage["output"],
        )


def build_judge_payload(
    cases: Sequence[tuple[PublicSmokeCase, Sequence[ActualUnit]]],
) -> list[dict[str, Any]]:
    return [
        {
            "caseId": case.name,
            "transcript": [
                {"line": line, "text": segment.text}
                for line, segment in enumerate(
                    (*case.snapshot.window, *case.snapshot.batch), start=1
                )
            ],
            "candidates": [
                {
                    "ordinal": ordinal,
                    "revision": proposal.revision,
                    "kind": proposal.kind.value,
                    "closed": proposal.closed,
                    "content": proposal.content,
                }
                for ordinal, proposal in enumerate(case.snapshot.proposals, 1)
            ],
            "actual": [_actual(unit) for unit in actual],
        }
        for case, actual in cases
    ]


def render_judge_payload(payload: Sequence[dict[str, Any]]) -> str:
    return json.dumps(
        {
            "rubricVersion": "live-context-judge-v1",
            "cases": [*payload, *CALIBRATION_CASES],
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _actual(unit: ActualUnit) -> dict[str, Any]:
    return {
        "operation": unit.operation,
        "kind": unit.kind,
        "targetOrdinal": unit.target_ordinal,
        "evidenceLines": sorted(unit.evidence_lines),
        "content": unit.content,
    }


def _response(response: Any) -> tuple[JudgeBatch, AIMessage | None]:
    if not isinstance(response, dict):
        raise ValueError("judge structured output 응답이 object가 아닙니다")
    parsed = response.get("parsed")
    if not isinstance(parsed, JudgeBatch):
        error = response.get("parsing_error")
        if isinstance(error, Exception):
            raise error
        raise ValueError("judge structured output을 읽지 못했습니다")
    raw = response.get("raw")
    return parsed, raw if isinstance(raw, AIMessage) else None


def _usage(message: AIMessage | None) -> dict[str, int]:
    usage = message.usage_metadata if message is not None else None
    values = cast(Mapping[str, Any], usage) if isinstance(usage, Mapping) else {}
    input_details = values.get("input_token_details")
    output_details = values.get("output_token_details")
    return {
        "input": _count(values.get("input_tokens")),
        "cache_read": _detail(input_details, "cache_read"),
        "cache_write": _detail(input_details, "cache_creation"),
        "reasoning": _detail(output_details, "reasoning"),
        "output": _count(values.get("output_tokens")),
    }


def _detail(value: Any, key: str) -> int:
    return _count(value.get(key)) if isinstance(value, Mapping) else 0


def _count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


_RUBRIC = """당신은 회의 중 실시간 의미 분류의 독립 판정자입니다.
각 case마다 다음 네 축을 0, 1, 2로 채점하세요.
- faithfulness: 출력의 모든 사실과 상태 변경이 transcript 및 기존 candidate에 의해 뒷받침됩니다.
- completeness: transcript에 명시된 durable 변경을 빠뜨리지 않았습니다. 단순 맞장구는 출력하지 않는 것이 완전합니다.
- noOverreach: 날짜, 담당자, 합의, 완료 상태를 추측하거나 과장하지 않았습니다.
- evidenceAlignment: evidence line이 operation과 content를 직접 뒷받침합니다. 출력이 없고 없어야 하는 경우에는 2점입니다.
2는 결함 없음, 1은 의미를 깨지 않는 경미한 결함, 0은 배포를 막아야 하는 결함입니다.
자유 서술은 쓰지 말고 해당하는 rationaleCodes만 반환하세요.
모든 caseId를 정확히 한 번씩 반환하세요."""
