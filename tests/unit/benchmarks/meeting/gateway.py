"""회의 분석 호출이 나가는 게이트웨이 대역입니다."""

from tests.unit.benchmarks.gateway import StructuredGateway

__all__ = ["MeetingGateway"]

_REPLIES: dict[str, object] = {
    "LinksOutput": {"parents": [], "challenges": []},
    "AssignmentOutput": {"assignments": []},
    "EvaluationOutput": {
        "observations": [],
        "scope": "회의 전체",
        "criteria": "결정의 명확성",
        "unavailable_reason": "평가할 근거가 없습니다",
    },
}
"""출력 스키마마다 그 스키마가 받는 작은 답입니다. 선별을 통과하는지는 이 대역의 관심이 아닙니다."""


class MeetingGateway(StructuredGateway):
    """회의 분석의 출력 스키마마다 정해 둔 작은 답을 냅니다."""

    def _reply(self, schema: str) -> object:
        return _REPLIES.get(schema, {})
