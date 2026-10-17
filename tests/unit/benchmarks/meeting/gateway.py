"""회의 분석 호출이 나가는 게이트웨이 대역입니다."""

from tests.unit.benchmarks.gateway import StructuredGateway

__all__ = ["MeetingGateway"]

_REPLIES: dict[str, object] = {
    "AssignmentOutput": {"assignments": []},
    "RelationPairOutput": {
        "answers": [
            {
                "h": "H1",
                "same_target": "아니오",
                "team_decided": "아니오",
                "incompatible": "아니오",
                "replaces": "아니오",
                "cancels": "아니오",
                "closed": "아니오",
                "continues": "아니오",
                "reason": "서로 다른 업무입니다.",
            }
        ]
    },
    "SettleOutput": {
        "agendas": [{"id": 1, "title": "배포 준비", "status": "OPEN"}],
        "members": [
            {"p": "P1", "agenda": 1},
            {"p": "P2", "agenda": 1},
            {"p": "P3", "agenda": 1},
        ],
    },
    "AgendaProseOutput": {
        "title": "배포 준비",
        "agenda_summary": "배포 일정과 준비할 일을 확인했습니다.",
        "proposals": ["P1", "P2", "P3"],
    },
    "MeetingOverviewOutput": {
        "headline": "배포 준비 일정 확정",
        "summary": "배포 준비에 필요한 일정과 할 일을 정했습니다.",
    },
}
"""출력 스키마마다 그 스키마가 받는 작은 답입니다. 선별을 통과하는지는 이 대역의 관심이 아닙니다."""


class MeetingGateway(StructuredGateway):
    """회의 분석의 출력 스키마마다 정해 둔 작은 답을 냅니다."""

    def _reply(self, schema: str) -> object:
        return _REPLIES.get(schema, {})
