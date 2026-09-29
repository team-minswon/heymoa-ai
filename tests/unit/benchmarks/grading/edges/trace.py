"""재생 흔적 한 줄의 모양입니다. 흔적 감싸기가 `g8trace` 에 남기는 칸만 채웁니다."""

from typing import Any

DECISION, ISSUE, ACTION, STATUS = "D1", "I1", "A1", "S1"


def trace_row() -> dict[str, Any]:
    """결정 하나가 이슈 하나를 ADDRESSES 로 물었고, 할 일 하나가 두 관계를 물은 회의입니다."""
    return {
        "session": "s1",
        "g8trace": {
            "note_id": "N1",
            "evidence": {
                DECISION: {"kind": "DECISION", "last": 17},
                ISSUE: {"kind": "ISSUE", "last": 18},
                ACTION: {"kind": "ACTION_ITEM", "last": 20},
                STATUS: {"kind": "STATUS_REPORT", "last": 4},
            },
            "asked": [
                {
                    "source_id": DECISION,
                    "kind": "DECISION",
                    "source_content": "타임아웃을 5초로 올린다.",
                    "utterance": "[17] 민수: 그 카드사만 5초로 올리죠.",
                    "questions": [
                        {"relation": "ADDRESSES", "candidates": [ISSUE]},
                        {"relation": "DETAILS", "candidates": []},
                    ],
                    "scores": {"ADDRESSES": [0.8], "DETAILS": []},
                    "contents": {ISSUE: "카드사별 타임아웃 설정 기능이 없다."},
                },
                {
                    "source_id": ACTION,
                    "kind": "ACTION_ITEM",
                    "source_content": "설정 기능을 목요일까지 추가한다.",
                    "utterance": "[20] 지현: 목요일까지 넣을게요.",
                    "questions": [
                        {"relation": "ADDRESSES", "candidates": [ISSUE, STATUS]},
                        {"relation": "IMPLEMENTS", "candidates": [DECISION]},
                    ],
                    "scores": {"ADDRESSES": [0.25, 0.45], "IMPLEMENTS": [0.55]},
                    "contents": {
                        ISSUE: "카드사별 타임아웃 설정 기능이 없다.",
                        STATUS: "결제 실패는 하루 34건이다.",
                        DECISION: "타임아웃을 5초로 올린다.",
                    },
                },
            ],
        },
    }
