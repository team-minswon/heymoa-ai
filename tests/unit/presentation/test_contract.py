"""새 진입점이 내는 OpenAPI가 계약과 같은가.

옛 패키지의 같은 검사(`test_contract_parity.py`)와 나란히 둡니다. 둘이 한 파일에 있으면
옛 패키지를 지울 때 새 것까지 같이 지워집니다.

본문의 타입까지 대조하지는 않습니다. 계약은 사람이 쓴 yml이고 우리 건 pydantic이 만든
것이라 표현이 달라서, 전부 맞추면 의미 없는 실패만 납니다. 대신 넷을 봅니다 — 경로,
operationId, 계약에 없는 응답, 필드 제약입니다.
"""

import json
from typing import Any

import pytest
from fastapi import FastAPI
from pydantic import BaseModel

from heymoa.infrastructure.server.schemas.meeting_callback import MeetingAnalysisCallback
from heymoa.infrastructure.server.schemas.project_callback import ProjectAnalysisCallback
from heymoa.main import build
from heymoa.presentation.schemas.meeting_analysis import CreateMeetingAnalysisRequest
from heymoa.presentation.schemas.project_analysis import CreateProjectAnalysisRequest
from tests.contracts import read_contract

CONTRACT = "contracts/specs/openapi3-ai.yml"
"""docs 저장소가 `develop/MVP2/` 를 `legacy/` 로 내리면서 옮긴 자리입니다.

**옛 경로를 가리키면 파일이 없어 검사가 통째로 건너뛰어집니다** — `REQUIRE_CONTRACT_TESTS`
없이는 실패도 안 나고, 대조가 안 도는 채로 초록불이 뜹니다."""

CONSTRAINTS = ("minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum")
"""우리가 실제로 쓰는 제약만 봅니다. 전부 훑으면 계약이 안 쓰는 키워드까지 요구합니다."""

ALIASES = {
    "ProjectTaskStatus": "TaskStatus",
    "ProjectApprovedEvidenceBody": "_ApprovedEvidenceBody",
    "ProjectApprovedItemBody": "_ApprovedItemBody",
    "ProjectInputApprovedReferenceBody": "_ApprovedReferenceBody",
    "ProjectApprovedRelationBody": "_ApprovedRelationBody",
    "ProjectOriginalProposalBody": "_ProjectOriginalProposalBody",
    "ProjectSnapshotBody": "_ProjectSnapshotBody",
    "ProjectApprovedReferenceBody": "ApprovedReferenceBody",
    "ProjectSummarySection": "SummarySection",
    "ProjectApprovedSourceBody": "_ApprovedSourceBody",
    "ProjectDescriptionSourceBody": "_DescriptionSourceBody",
    "ProjectErrorBody": "_ProjectErrorBody",
    "ProjectSummaryStatementBody": "_SummaryStatementBody",
    "MeetingAnalysisRegion": "AnalysisRegion",
    "MeetingAppliedRangeBody": "_AppliedRangeBody",
    "MeetingApplyStatus": "ApplyStatus",
    "MeetingCitationRole": "CitationRole",
    "MeetingCloseReason": "CloseReason",
    "MeetingContextAdditionBody": "_ContextAdditionBody",
    "MeetingEvaluationAxis": "EvaluationAxis",
    "MeetingEvaluationObservationBody": "_EvaluationObservationBody",
    "MeetingEvaluationSucceededBody": "_EvaluationSucceededBody",
    "MeetingNonNegative": "_NonNegative",
    "MeetingOriginalCitationBody": "_OriginalCitationBody",
    "MeetingPositive": "_Positive",
    "MeetingProposalBody": "_MeetingProposalBody",
    "MeetingProposalKind": "ProposalKind",
    "MeetingProposalReferenceBody": "_ProposalReferenceBody",
    "MeetingProposalStatus": "ProposalStatus",
    "MeetingRegionBody": "_RegionBody",
    "MeetingRegionErrorBody": "_MeetingRegionErrorBody",
    "MeetingRegionErrorReceipt": "_RegionErrorReceipt",
    "MeetingRegionFailedBody": "_RegionFailedBody",
    "MeetingRegionReceipt": "_MeetingRegionReceipt",
    "MeetingRelationJudgment": "RelationJudgment",
    "MeetingRelationReferenceBody": "RelationReferenceBody",
    "MeetingRelationsSucceededBody": "_RelationsSucceededBody",
    "MeetingSourceReadBody": "_SourceReadBody",
    "MeetingSpeakerBody": "_MeetingSpeakerBody",
    "MeetingTsidWire": "TsidWire",
    "MeetingUtteranceBody": "_MeetingUtteranceBody",
    "MeetingSummarySucceededBody": "_SummarySucceededBody",
    "MeetingClusterBody": "_ClusterBody",
    "MeetingClusterMemberBody": "_ClusterMemberBody",
    "MeetingRelationKeyBody": "_RelationKeyBody",
    "MeetingClusterSignalsBody": "_ClusterSignalsBody",
    "MeetingHeadlineBody": "_ClusterSentenceBody",
    "MeetingLeadSentenceBody": "_ClusterSentenceBody",
    "MeetingSummaryParagraphBody": "_SummaryParagraphBody",
    "MeetingParagraphSlotsBody": "_ParagraphSlotsBody",
    "MeetingDecisionSlotBody": "_DecisionSlotBody",
    "MeetingActionSlotBody": "_ActionSlotBody",
    "MeetingIssueSlotBody": "_IssueSlotBody",
    "MeetingSummarySentenceBody": "_SummarySentenceBody",
    "MeetingParticipantKind": "ParticipantKind",
    "MeetingParticipantBody": "_MeetingParticipantBody",
    "MeetingAgendaBody": "_MeetingAgendaBody",
    "MeetingAssignmentBody": "_AssignmentBody",
    "MeetingAssigneeBody": "_Assignee",
    "MeetingSpeakerAssigneeBody": "_SpeakerAssigneeBody",
    "MeetingParticipantAssigneeBody": "_ParticipantAssigneeBody",
    "MeetingProjectRelationBody": "_ProjectRelationBody",
    "MeetingTaskChangeBody": "_TaskChangeBody",
    "MeetingAssigneeChangeBody": "_AssigneeChangeBody",
    "MeetingDueChangeBody": "_DueChangeBody",
    "ProjectAssigneeBody": "_ProjectAssigneeBody",
    "ProjectPersonAssigneeBody": "_PersonAssigneeBody",
    "ProjectSpeakerLabelAssigneeBody": "_SpeakerLabelAssigneeBody",
}
"""계약과 구현의 이름이 다른 것입니다.

**이 표가 없으면 그 스키마가 대조에서 통째로 빠집니다.** `name in ours`가 거짓이라
조용히 건너뜁니다.
"""

OUTBOUND: dict[str, type[BaseModel]] = {
    "ProjectAnalysisCallback": ProjectAnalysisCallback,
    "MeetingAnalysisCallback": MeetingAnalysisCallback,
    "CreateMeetingAnalysisRequest": CreateMeetingAnalysisRequest,
    "CreateProjectAnalysisRequest": CreateProjectAnalysisRequest,
}
"""OpenAPI에 안 나오는 본문입니다. pydantic 모델이 그 자리를 대신합니다.

callback 둘은 **우리가 보내는** 것이고, 회의·프로젝트 분석 요청은 큐 메시지를 받고 server 에
되물어 읽는 것입니다 (APP-751, APP-786). 라우트가 없어도 그 본문을 이 모델로 검사합니다."""


def _contract() -> dict[str, Any]:
    return read_contract(CONTRACT)


@pytest.fixture(scope="module")
def app() -> FastAPI:
    """스키마만 뽑습니다. lifespan을 안 열어서 DB도 모델도 안 건드립니다."""
    return build()


def _schemas(document: dict[str, Any]) -> dict[str, Any]:
    schemas: dict[str, Any] = document["components"]["schemas"]
    return schemas


def _ours_schemas(app: FastAPI) -> dict[str, Any]:
    """출력 모델과 중첩 스키마도 이름으로 찾아 계약의 대조 대상에 포함합니다."""
    schemas = _schemas(app.openapi()).copy()
    for name, model in OUTBOUND.items():
        schema = model.model_json_schema()
        schemas.update(schema.pop("$defs", {}))
        schemas[name] = schema
    return schemas


def _constraints(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """`필드 → {제약: 값}`으로 폅니다. 제약이 없는 필드는 안 담습니다."""
    return {
        name: found
        for name, spec in schema.get("properties", {}).items()
        if (found := {key: value for key, value in _flatten(spec).items() if key in CONSTRAINTS})
    }


def _flatten(spec: dict[str, Any]) -> dict[str, Any]:
    """**`anyOf` 안을 봅니다.** optional 필드는 pydantic 이 `anyOf: [실제, null]` 로 냅니다.

    겉만 보면 제약이 통째로 안 보여서, 구현이 계약보다 느슨해도 대조가 통과합니다.
    """
    merged = dict(spec)
    for branch in spec.get("anyOf", ()):
        if isinstance(branch, dict) and branch.get("type") != "null":
            merged |= {key: value for key, value in branch.items() if key in CONSTRAINTS}
    return merged


def test_계약의_모든_경로가_구현에_있다(app: FastAPI) -> None:
    contracted = set(_contract()["paths"])
    implemented = set(app.openapi()["paths"])

    assert contracted - implemented == set()


def test_operationId가_계약과_같다(app: FastAPI) -> None:
    """생성 클라이언트의 메서드 이름이 여기서 나옵니다. 어긋나면 server가 못 붙입니다."""
    contract = _contract()

    for path, methods in app.openapi()["paths"].items():
        for method, spec in methods.items():
            expected = contract["paths"].get(path, {}).get(method, {}).get("operationId")
            if expected:
                assert spec["operationId"] == expected, f"{method.upper()} {path}"


def test_계약에_없는_응답을_내보내지_않는다(app: FastAPI) -> None:
    """FastAPI가 자동으로 붙이는 422가 대표적입니다. 문서가 거짓말을 하면 안 됩니다."""
    contract = _contract()

    for path, methods in app.openapi()["paths"].items():
        for method, spec in methods.items():
            contracted = contract["paths"].get(path, {}).get(method, {}).get("responses")
            if contracted:
                assert set(spec["responses"]) == set(contracted), (
                    f"{method.upper()} {path}: {json.dumps(sorted(spec['responses']))}"
                )


def test_필드_제약이_계약과_같다(app: FastAPI) -> None:
    """**구현이 계약보다 엄격해도 계약 위반입니다.** 계약상 유효한 payload를 우리가
    400으로 거절하면 server는 왜 거절됐는지 계약만 보고는 알 수 없습니다."""
    contracted, ours = _schemas(_contract()), _ours_schemas(app)
    mismatched = {
        name: (_constraints(ours[key]), _constraints(schema))
        for name, schema in contracted.items()
        if (key := ALIASES.get(name, name)) in ours
        if _constraints(ours[key]) != _constraints(schema)
    }

    assert not mismatched


def test_계약의_모든_스키마가_대조된다(app: FastAPI) -> None:
    """조용히 건너뛰는 것이 없어야 합니다.

    구현 쪽 이름을 바꾸고 `ALIASES`를 안 고치면 그 스키마의 제약이 검사에서 통째로
    빠지는데 테스트는 초록입니다. 뺄 것은 명시적으로만 뺍니다.
    """
    contracted = set(_schemas(_contract()))
    ours = set(_ours_schemas(app))
    unmapped = {name for name in contracted if ALIASES.get(name, name) not in ours}

    assert unmapped == set()


def test_경로_파라미터_이름이_계약과_같다(app: FastAPI) -> None:
    """코드는 snake_case로 쓰고 별칭으로 잇습니다. 이름이 어긋나면 경로가 안 잡힙니다."""
    contract = _contract()

    for path, methods in app.openapi()["paths"].items():
        for method, spec in methods.items():
            expected = contract["paths"].get(path, {}).get(method)
            if expected is None:
                continue
            ours = {p["name"] for p in spec.get("parameters", []) if p["in"] == "path"}
            theirs = {p["name"] for p in expected.get("parameters", []) if p.get("in") == "path"}
            assert ours == theirs, f"{method.upper()} {path}"


def test_형식_지정이_계약과_같다(app: FastAPI) -> None:
    """`format`이 빠지면 server의 생성 클라이언트가 URL을 평범한 문자열로 받습니다."""
    contracted, ours = _schemas(_contract()), _ours_schemas(app)
    mismatched = {
        name: (_formats(ours[key]), _formats(schema))
        for name, schema in contracted.items()
        if (key := ALIASES.get(name, name)) in ours
        if _formats(ours[key]) != _formats(schema)
    }

    assert not mismatched


def _formats(schema: dict[str, Any]) -> dict[str, str]:
    formats: dict[str, str] = {}
    for name, spec in schema.get("properties", {}).items():
        for branch in (spec, *spec.get("anyOf", ())):
            if branch.get("type") != "null" and "format" in branch:
                formats[name] = branch["format"]
    return formats


def test_내부_전용이라_cors_미들웨어가_없다(app: FastAPI) -> None:
    """브라우저는 heymoa-server를 거쳐서만 옵니다. CORS가 붙으면 경계가 무너진 것입니다."""
    names = {getattr(middleware.cls, "__name__", "") for middleware in app.user_middleware}

    assert "CORSMiddleware" not in names
