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
    RECENT = "RECENT"
    KIND_LEXICAL = "KIND_LEXICAL"
    HYBRID = "HYBRID"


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
