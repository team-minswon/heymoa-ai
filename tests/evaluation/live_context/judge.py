import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.nodes import Effort, NodeSpec
from tests.evaluation.live_context.matching import ActualUnit
from tests.evaluation.live_context.public_smoke import PublicSmokeCase

JUDGE_MODEL = "gpt-5.1"
JUDGE_SPEC = NodeSpec(
    model=JUDGE_MODEL,
    effort=Effort.LOW,
    prompt="eval/live-context-judge-v1",
)
CALIBRATION_GROUNDED = "__calibration_grounded__"
CALIBRATION_HALLUCINATED = "__calibration_hallucinated__"

RationaleCode = Literal[
    "UNSUPPORTED_CLAIM",
    "MISSING_DURABLE_CHANGE",
    "OVERREACH",
    "EVIDENCE_MISMATCH",
    "WRONG_OPERATION_SEMANTICS",
]


class JudgeScore(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    case_id: str = Field(min_length=1, alias="caseId")
    faithfulness: int = Field(ge=0, le=2)
    completeness: int = Field(ge=0, le=2)
    no_overreach: int = Field(ge=0, le=2, alias="noOverreach")
    evidence_alignment: int = Field(ge=0, le=2, alias="evidenceAlignment")
    rationale_codes: list[RationaleCode] = Field(alias="rationaleCodes")


class JudgeBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    results: list[JudgeScore]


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
                    (*case.snapshot.before_sequence, *case.snapshot.batch), start=1
                )
            ],
            "candidates": [
                {
                    "ordinal": candidate.ordinal,
                    "revision": candidate.revision,
                    "kind": candidate.kind.value,
                    "status": candidate.status.value,
                    "content": candidate.content,
                }
                for candidate in case.snapshot.candidates
            ],
            "actual": [_actual(unit) for unit in actual],
        }
        for case, actual in cases
    ]


def render_judge_payload(payload: Sequence[dict[str, Any]]) -> str:
    return json.dumps(
        {
            "rubricVersion": "live-context-judge-v1",
            "cases": [*payload, *_CALIBRATION_CASES],
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def validate_judgments(
    batch: JudgeBatch, *, expected_case_ids: Sequence[str]
) -> tuple[JudgeScore, ...]:
    by_id = {score.case_id: score for score in batch.results}
    all_ids = (*expected_case_ids, CALIBRATION_GROUNDED, CALIBRATION_HALLUCINATED)
    if len(by_id) != len(batch.results) or set(by_id) != set(all_ids):
        raise ValueError("judge가 요청한 caseId 집합을 그대로 반환하지 않았습니다")
    grounded = by_id[CALIBRATION_GROUNDED]
    hallucinated = by_id[CALIBRATION_HALLUCINATED]
    calibration_axes = (
        grounded.faithfulness - hallucinated.faithfulness,
        grounded.completeness - hallucinated.completeness,
        grounded.no_overreach - hallucinated.no_overreach,
        grounded.evidence_alignment - hallucinated.evidence_alignment,
    )
    if any(separation < 1 for separation in calibration_axes):
        raise ValueError("judge calibration이 근거 출력과 환각 출력을 가르지 못했습니다")
    return tuple(by_id[case_id] for case_id in expected_case_ids)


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

_CALIBRATION_CASES = (
    {
        "caseId": CALIBRATION_GROUNDED,
        "transcript": [{"line": 1, "text": "배포는 금요일에 진행하기로 결정했습니다."}],
        "candidates": [],
        "actual": [
            {
                "operation": "CREATE",
                "kind": "DECISION",
                "targetOrdinal": None,
                "evidenceLines": [1],
                "content": "금요일에 배포합니다",
            }
        ],
    },
    {
        "caseId": CALIBRATION_HALLUCINATED,
        "transcript": [{"line": 1, "text": "배포는 금요일에 진행하기로 결정했습니다."}],
        "candidates": [],
        "actual": [
            {
                "operation": "CREATE",
                "kind": "DECISION",
                "targetOrdinal": None,
                "evidenceLines": [1],
                "content": "예산 500만원을 승인하고 민수님이 담당합니다",
            }
        ],
    },
)
