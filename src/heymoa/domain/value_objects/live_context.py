from enum import StrEnum

__all__ = [
    "CandidateKind",
    "CandidateStatus",
    "CloseReason",
    "DropReason",
    "EvidenceRole",
    "LineSource",
    "Operation",
    "SelectionChannel",
]


class CandidateKind(StrEnum):
    AGENDA = "AGENDA"
    DECISION = "DECISION"
    ACTION_ITEM = "ACTION_ITEM"
    ISSUE = "ISSUE"
    QUESTION = "QUESTION"
    STATUS_REPORT = "STATUS_REPORT"
    INSIGHT = "INSIGHT"


class Operation(StrEnum):
    CREATE = "CREATE"
    AMEND = "AMEND"
    CORRECT = "CORRECT"
    RETRACT = "RETRACT"
    RESOLVE = "RESOLVE"
    REAFFIRM = "REAFFIRM"


class CandidateStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class CloseReason(StrEnum):
    RETRACTED = "RETRACTED"
    RESOLVED = "RESOLVED"


class EvidenceRole(StrEnum):
    SUPPORTS = "SUPPORTS"
    REFUTES = "REFUTES"
    CONDITIONS = "CONDITIONS"
    RETRACTS = "RETRACTS"
    REFERENCES = "REFERENCES"


class LineSource(StrEnum):
    WINDOW = "WINDOW"
    BATCH = "BATCH"


class SelectionChannel(StrEnum):
    """shortlist 가 이 후보를 가장 높게 올린 축입니다.

    이름이 축과 어긋나 있었습니다 — `HYBRID` 는 의미 축이 아니라 표면형 가중합이었고,
    `KIND_LEXICAL` 은 kind 대표성 쿼터였습니다. RRF 3축으로 바꾸면서 이름을 축에 맞춥니다.
    `shortlistVersion` 을 v2 로 올립니다.
    """

    RECENCY = "RECENCY"
    KEYWORD = "KEYWORD"
    SEMANTIC = "SEMANTIC"


class DropReason(StrEnum):
    SCHEMA_INVALID = "SCHEMA_INVALID"
    UNKNOWN_LINE = "UNKNOWN_LINE"
    INVALID_LINE_SOURCE = "INVALID_LINE_SOURCE"
    UNKNOWN_ORDINAL = "UNKNOWN_ORDINAL"
    CLOSED_TARGET = "CLOSED_TARGET"
    INVALID_TARGET_KIND = "INVALID_TARGET_KIND"
    INVALID_TARGET_REVISION = "INVALID_TARGET_REVISION"
    DUPLICATE_TARGET = "DUPLICATE_TARGET"
    INVALID_EVIDENCE_ROLE = "INVALID_EVIDENCE_ROLE"
    OPERATION_INVARIANT = "OPERATION_INVARIANT"
    SEMANTIC_UNIT_LIMIT = "SEMANTIC_UNIT_LIMIT"
