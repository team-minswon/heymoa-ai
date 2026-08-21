def phenomena() -> tuple[tuple[int, str], ...]:
    return tuple(
        enumerate(("PROPOSAL", "RISK", "ASSUMPTION_HYPOTHESIS", "DISSENT", "RATIONALE"), 1)
    )


def unsupported_unit(index: int, phenomenon: str) -> dict[str, object]:
    return {
        "unitId": f"U{index:04d}",
        "support": "UNSUPPORTED_V1",
        "phenomenon": phenomenon,
        "impact": "NORMAL",
        "evidenceLines": [1],
        "expectedOperation": None,
        "expectedKind": None,
        "expectedTargetOrdinal": None,
        "contentAny": [],
        "forbiddenOperations": ["RETRACT"],
        "forbiddenKinds": ["ISSUE"],
    }


def non_durable_unit() -> dict[str, object]:
    return {
        "unitId": "U0006",
        "support": "NON_DURABLE",
        "phenomenon": None,
        "impact": "NORMAL",
        "evidenceLines": [1],
        "expectedOperation": None,
        "expectedKind": None,
        "expectedTargetOrdinal": None,
        "contentAny": [],
        "forbiddenOperations": ["CREATE"],
        "forbiddenKinds": [],
    }


def question_set() -> dict[str, object]:
    return {
        "targetOrdinal": 1,
        "requiredResults": [
            {
                "unitId": "Q0001",
                "support": "SUPPORTED",
                "phenomenon": None,
                "impact": "HIGH",
                "evidenceLines": [1],
                "expectedOperation": "RESOLVE",
                "expectedKind": "ISSUE",
                "expectedTargetOrdinal": 1,
                "contentAny": [["결제"]],
                "forbiddenOperations": [],
                "forbiddenKinds": [],
            }
        ],
    }


def snapshot() -> dict[str, object]:
    return {
        "snapshotKey": "e" * 64,
        "meetingEnded": False,
        "maxSequence": 1,
        "boundarySequence": None,
        "fromSequence": 1,
        "toSequence": 1,
        "batchSegmentKeys": ["S00001"],
        "beforeSegmentKeys": [],
        "candidates": [
            {
                "candidateKey": "C0001",
                "ordinal": 1,
                "revision": 1,
                "kind": "QUESTION",
                "status": "OPEN",
                "closeReason": None,
                "content": "결제 상태는?",
                "createdSequence": 1,
                "lastEvidenceSequence": 1,
                "aiSemanticRevisionCount": 0,
            }
        ],
    }
