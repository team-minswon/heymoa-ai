"""주장 단위 판정 테스트가 같이 쓰는 입력과 판정자 대역입니다."""

import httpx
from langchain_openai import ChatOpenAI

from benchmarks.experiment.definition import Workflow
from benchmarks.grading.claims.model_io.inputs import (
    CoverageInput,
    DecompositionInput,
    EvidenceScope,
    Exchange,
    LabelInput,
    Numbered,
    PairInput,
    Proposition,
    RelationFamily,
    RelationInput,
    SourceText,
    Span,
    Summary,
)
from benchmarks.grading.claims.model_io.outputs import ClaimKind
from benchmarks.grading.models.client import build_judge_model
from tests.unit.benchmarks.gateway import ToolCallGateway


def judge_model(gateway: ToolCallGateway) -> ChatOpenAI:
    """게이트웨이 대역을 끼운 판정자입니다. 녹음한 도구 호출 답을 그대로 냅니다."""
    return build_judge_model(
        "google/gemini-2.5-flash",
        "sk-test",
        "http://gateway.test/v1",
        timeout_seconds=5.0,
        max_retries=0,
        http_async_client=httpx.AsyncClient(transport=gateway),
    )


EVIDENCE = (
    Numbered(1, "민수: 배포는 금요일에 합니다."),
    Numbered(2, "지영: 그럼 배포는 민수 님이 맡아 주세요."),
    Numbered(3, "민수: 네, 제가 맡겠습니다."),
)
FULL = EvidenceScope(required=Span(1, 3), loaded=Span(1, 3))

DECOMPOSITION = DecompositionInput(
    (
        SourceText("D1", (Numbered(1, "민수가 금요일까지 배포한다"),)),
        SourceText("T2", (Numbered(1, "배포 확인"), Numbered(2, "배포 공지"))),
    ),
    Workflow.ANALYSIS,
)

COVERAGE = CoverageInput(
    "배포를 민수가 맡는다",
    ClaimKind.ACTION_ITEM,
    (Numbered(1, "배포는 금요일에 한다."), Numbered(2, "민수가 배포를 맡는다.")),
    total_sentences=2,
)

EMPTY_CANDIDATE = CoverageInput(
    "배포를 민수가 맡는다", ClaimKind.ACTION_ITEM, (), total_sentences=0
)

PAIR = PairInput(
    EVIDENCE,
    FULL,
    Summary("summary-a", "배포는 금요일이고 민수가 맡는다."),
    Summary("summary-b", "배포 일정이 논의됐다."),
)


def label(lane: Workflow = Workflow.ANALYSIS, history: tuple[Exchange, ...] = ()) -> LabelInput:
    return LabelInput(lane, FULL, EVIDENCE, "배포 기한은 금요일이다", (1,), history)


def relation(
    family: RelationFamily = RelationFamily.MEETING,
    kind: str = "IMPLEMENTS",
    *,
    version: int = 1,
    conditions: str | None = None,
) -> RelationInput:
    return RelationInput(
        family=family,
        kind=kind,
        definition_version=version,
        judgment="PROPOSED",
        conditions=conditions,
        reason="결정을 할 일로 옮겼습니다",
        citations=(1, 2),
        source=Proposition("결정", "배포는 금요일에 한다", "OPEN", (1,)),
        target=Proposition("할 일", "민수가 배포한다", "OPEN", (2, 3)),
        scope=FULL,
        reference_point="회의 끝",
        evidence=EVIDENCE,
    )
