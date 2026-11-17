"""정밀 판정의 구조화 출력입니다. 스키마는 정책 상한으로만 정해져 모든 cycle 에서 같습니다."""

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, StrictInt, ValidationError

from heymoa.application.services.live.precision import PrecisionJudgement, PrecisionVerdict
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["build_precision_schema", "parse_precision_output"]

_Kind = Literal["DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT"]
"""새 명제가 될 수 있는 종류입니다."""
_KINDS = list(get_args(_Kind))
_VERDICTS = [verdict.value for verdict in PrecisionVerdict]


class _VerdictOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: StrictInt
    verdict: PrecisionVerdict
    kind: _Kind | None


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
    """정밀 판정 출력을 항목 번호별 판정으로 읽습니다. 같은 번호가 둘이면 첫 판정을 씁니다.

    Raises:
        pydantic.ValidationError: 봉투가 어겼거나, 항목이 있었는데 전부 어겼을 때 던집니다.
    """
    raw = _PrecisionOutput.model_validate(body).verdicts
    valid = [item for value in raw if (item := _verdict(value)) is not None]
    if raw and not valid:
        _VerdictOutput.model_validate(raw[0])
    judged: dict[int, PrecisionJudgement] = {}
    for item in valid:
        kind = None if item.kind is None else ProposalKind(item.kind)
        judged.setdefault(item.item, PrecisionJudgement(item.verdict, kind))
    return judged


def _verdict(value: object) -> _VerdictOutput | None:
    try:
        return _VerdictOutput.model_validate(value)
    except ValidationError:
        return None
