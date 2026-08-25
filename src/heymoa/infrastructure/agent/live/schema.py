from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    StrictStr,
    model_validator,
)

__all__ = [
    "AmendDelta",
    "EvidenceRoleError",
    "CorrectDelta",
    "CreateDelta",
    "Evidence",
    "ModelDelta",
    "ModelResolveResult",
    "RawModelOutput",
    "ReaffirmDelta",
    "ResolveDelta",
    "RetractDelta",
]

STRICT = ConfigDict(extra="forbid", strict=True)


class EvidenceRoleError(ValueError):
    """operation이 허락하지 않는 evidence role입니다."""


type EvidenceRole = Literal["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS", "REFERENCES"]
type CandidateKind = Literal[
    "AGENDA",
    "DECISION",
    "ACTION_ITEM",
    "ISSUE",
    "QUESTION",
    "STATUS_REPORT",
    "INSIGHT",
]
type ResolveResultKind = Literal[
    "AGENDA",
    "DECISION",
    "ACTION_ITEM",
    "ISSUE",
    "STATUS_REPORT",
    "INSIGHT",
]


def _normalize_content(value: object) -> object:
    return normalize("NFC", value) if isinstance(value, str) else value


type Content = Annotated[
    StrictStr,
    BeforeValidator(_normalize_content),
    Field(min_length=1, max_length=500),
]


class Evidence(BaseModel):
    model_config = STRICT

    role: EvidenceRole
    line: StrictInt


class RawModelOutput(BaseModel):
    model_config = STRICT

    deltas: list[JsonValue] = Field(max_length=7)


class CreateDelta(BaseModel):
    model_config = STRICT

    operation: Literal["CREATE"]
    result_kind: CandidateKind = Field(alias="resultKind")
    content: Content
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )

    @model_validator(mode="after")
    def _validate_evidence_roles(self) -> "CreateDelta":
        _validate_roles(
            self.evidence,
            allowed={"SUPPORTS", "REFERENCES"},
            required={"SUPPORTS"},
        )
        return self


class AmendDelta(BaseModel):
    model_config = STRICT

    operation: Literal["AMEND"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    content: Content
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )

    @model_validator(mode="after")
    def _validate_evidence_roles(self) -> "AmendDelta":
        _validate_roles(
            self.evidence,
            allowed={"SUPPORTS", "CONDITIONS", "REFERENCES"},
            required_any={"SUPPORTS", "CONDITIONS"},
        )
        return self


class CorrectDelta(BaseModel):
    model_config = STRICT

    operation: Literal["CORRECT"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    content: Content
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )

    @model_validator(mode="after")
    def _validate_evidence_roles(self) -> "CorrectDelta":
        _validate_roles(
            self.evidence,
            allowed={"SUPPORTS", "REFUTES", "REFERENCES"},
            required={"SUPPORTS", "REFUTES"},
        )
        return self


class RetractDelta(BaseModel):
    model_config = STRICT

    operation: Literal["RETRACT"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )

    @model_validator(mode="after")
    def _validate_evidence_roles(self) -> "RetractDelta":
        _validate_roles(self.evidence, allowed={"RETRACTS"}, required={"RETRACTS"})
        return self


class ModelResolveResult(BaseModel):
    model_config = STRICT

    result_kind: ResolveResultKind = Field(alias="resultKind")
    content: Content
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )

    @model_validator(mode="after")
    def _validate_evidence_roles(self) -> "ModelResolveResult":
        _validate_roles(
            self.evidence,
            allowed={"SUPPORTS", "REFERENCES"},
            required={"SUPPORTS"},
        )
        return self


class ResolveDelta(BaseModel):
    model_config = STRICT

    operation: Literal["RESOLVE"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    results: list[ModelResolveResult] = Field(min_length=1, max_length=3)


class ReaffirmDelta(BaseModel):
    model_config = STRICT

    operation: Literal["REAFFIRM"]
    target_ordinal: StrictInt = Field(alias="targetOrdinal")
    expected_target_revision: StrictInt = Field(alias="expectedTargetRevision")
    evidence: list[Evidence] = Field(min_length=1, max_length=3)
    context_anchors: list[StrictInt] = Field(
        default_factory=list, alias="contextAnchors", max_length=3
    )

    @model_validator(mode="after")
    def _validate_evidence_roles(self) -> "ReaffirmDelta":
        _validate_roles(
            self.evidence,
            allowed={"SUPPORTS", "REFERENCES"},
            required={"SUPPORTS"},
        )
        return self


ModelDelta = Annotated[
    CreateDelta | AmendDelta | CorrectDelta | RetractDelta | ResolveDelta | ReaffirmDelta,
    Field(discriminator="operation"),
]


def _validate_roles(
    evidence: list[Evidence],
    *,
    allowed: set[str],
    required: set[str] | None = None,
    required_any: set[str] | None = None,
) -> None:
    roles = {item.role for item in evidence}
    if roles - allowed:
        raise EvidenceRoleError("evidence role이 operation과 맞지 않습니다")
    if required is not None and not required.issubset(roles):
        raise EvidenceRoleError("evidence role이 operation과 맞지 않습니다")
    if required_any is not None and roles.isdisjoint(required_any):
        raise EvidenceRoleError("evidence role이 operation과 맞지 않습니다")
