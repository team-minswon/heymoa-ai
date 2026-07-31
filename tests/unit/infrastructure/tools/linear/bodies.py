"""Linear가 실제로 돌려주는 응답 모양. 세 테스트 파일이 같이 씁니다.

실패 경로는 이것을 복사해 한 군데만 망가뜨려서 만듭니다. 그래서 한 벌만 둡니다.
"""

from typing import Any

__all__ = [
    "TEAM_OPTIONS_BODY",
    "SEARCH_BODY",
    "ISSUE_BY_ID_BODY",
    "CREATE_BODY",
    "UPDATE_BODY",
]

TEAM_OPTIONS_BODY: dict[str, Any] = {
    "data": {
        "team": {
            "projects": {"nodes": [{"id": "P1", "name": "Sprint 2", "state": "planned"}]},
            "members": {"nodes": [{"id": "U1", "name": "한지원"}]},
            "states": {"nodes": [{"id": "S1", "name": "Todo"}]},
        },
        "issueLabels": {"nodes": [{"id": "L1", "name": "heymoa-ai"}, {"id": "L2", "name": "Bug"}]},
    }
}

SEARCH_BODY: dict[str, Any] = {
    "data": {
        "issueSearch": {
            "nodes": [
                {
                    "id": "6deed810-feda-4d43-aca7-dfcdabb4d400",
                    "identifier": "APP-249",
                    "title": "루프백 전사 조사",
                    "state": {"name": "In Progress"},
                    "url": "https://linear.app/minswon/issue/APP-249",
                    "labels": {"nodes": [{"id": "L1", "name": "heymoa-ai"}]},
                }
            ]
        }
    }
}

ISSUE_BY_ID_BODY: dict[str, Any] = {
    "data": {
        "issue": {
            "id": "6deed810-feda-4d43-aca7-dfcdabb4d400",
            "identifier": "APP-249",
            "title": "루프백 전사 조사",
            "state": {"name": "In Progress"},
            "url": "https://linear.app/minswon/issue/APP-249",
            "labels": {"nodes": [{"id": "L1", "name": "heymoa-ai"}]},
        }
    }
}

CREATE_BODY: dict[str, Any] = {
    "data": {"issueCreate": {"issue": {"identifier": "APP-300", "url": "https://linear.app/x"}}}
}

UPDATE_BODY: dict[str, Any] = {
    "data": {"issueUpdate": {"issue": {"identifier": "APP-249", "url": "https://linear.app/y"}}}
}
