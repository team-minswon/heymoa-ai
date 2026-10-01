"""정밀 판정의 구조화 출력입니다. **스키마는 정책 상한으로만 정해져 모든 cycle 에서 같습니다.**

항목 번호는 이번 호출에 실은 명제의 1부터 세는 번호이고, enum 에는 상한까지만 들어갑니다.
항목은 하나씩 검증해 어긴 것만 버리고, 버린 항목의 명제는 판정 없이 남습니다. 회의 뒤 분석의
`ItemListOutput` 과 같은 규약입니다 — 항목이 있었는데 전부 어겼으면 호출이 실패한 것으로 봅니다.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictInt, ValidationError

from heymoa.application.dto.live.precision import PrecisionJudgement, PrecisionVerdict
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["build_precision_schema", "parse_precision_output"]

_VERDICTS = [verdict.value for verdict in PrecisionVerdict]
_KINDS = ["DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT"]
"""새 명제가 될 수 있는 종류입니다. 추출 프롬프트가 AGENDA·QUESTION 을 새로 만들지 않습니다."""


class _VerdictOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: StrictInt
    verdict: Literal["KEEP", "RECLASSIFY", "DROP"]
    kind: Literal["DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT"] | None


class _PrecisionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdicts: list[object]


def build_precision_schema(max_items: int) -> dict[str, object]:
    verdict = {
        "type": "object",
        "properties": {
            "item": {"type": "integer", "enum": list(range(1, max_items + 1))},
            "verdict": {"type": "string", "enum": _VERDICTS},
            "kind": {"type": ["string", "null"], "enum": [*_KINDS, None]},
        },
        "required": ["item", "verdict", "kind"],
        "additionalProperties": False,
    }
    return {
        "name": "live_precision",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"verdicts": {"type": "array", "items": verdict}},
            "required": ["verdicts"],
            "additionalProperties": False,
        },
    }


def parse_precision_output(body: object) -> dict[int, PrecisionJudgement]:
    """항목 번호 → 판정입니다. 같은 번호가 둘이면 첫 판정을 씁니다.

    Raises:
        pydantic.ValidationError: 봉투가 어겼거나 항목이 있었는데 전부 어겼을 때입니다.
    """
    raw = _PrecisionOutput.model_validate(body).verdicts
    valid = [item for value in raw if (item := _verdict(value)) is not None]
    if raw and not valid:
        _VerdictOutput.model_validate(raw[0])
    judged: dict[int, PrecisionJudgement] = {}
    for item in valid:
        kind = None if item.kind is None else ProposalKind(item.kind)
        judged.setdefault(item.item, PrecisionJudgement(PrecisionVerdict(item.verdict), kind))
    return judged


def _verdict(value: object) -> _VerdictOutput | None:
    try:
        return _VerdictOutput.model_validate(value)
    except ValidationError:
        return None
