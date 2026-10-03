from dataclasses import replace

import pytest
from pydantic import ValidationError

from heymoa.application.dto.knowledge_graph import (
    FrontierExpansionDto,
    FrontierReadDto,
    GraphTraversalDto,
    TraversalResultDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.dto.project_knowledge import MAX_PAGE_SIZE
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.knowledge_graph import KnowledgeGraphPolicy
from heymoa.domain.value_objects.knowledge_graph import TraversalDirection, TraversalOutcome
from tests.unit.application.knowledge_graph.graph_double import item, policy, relation

TASK, DECISION = item(1), item(2, revision=3)
LINK = relation(9, TASK, DECISION)


def traversal() -> GraphTraversalDto:
    return GraphTraversalDto(Tsid(7), 4, (TASK.reference,), TraversalDirection.OUTGOING, 3)


def result(
    outcome: TraversalOutcome, unread: tuple[ApprovedReferenceDto, ...] = ()
) -> TraversalResultDto:
    return TraversalResultDto(4, outcome, (TASK, DECISION), (LINK,), unread, 1, 1, 1, 1)


def test_탐색은_시작_항목이_하나는_있어야_합니다() -> None:
    with pytest.raises(ValueError, match="읽을 항목"):
        replace(traversal(), start=())


def test_같은_항목을_두_번_시작하지_않습니다() -> None:
    with pytest.raises(ValueError, match="중복"):
        replace(traversal(), start=(TASK.reference, TASK.reference))


def test_탐색_깊이는_양수입니다() -> None:
    with pytest.raises(ValueError, match="깊이"):
        replace(traversal(), depth=0)


def test_음수_승인_버전으로는_읽지_않습니다() -> None:
    with pytest.raises(ValueError, match="음수"):
        FrontierReadDto(Tsid(7), -1, (TASK.reference,), TraversalDirection.BOTH, 50)


def test_확장_응답의_관계_끝점은_돌려준_항목_안에_있어야_합니다() -> None:
    with pytest.raises(ValueError, match="끝점"):
        FrontierExpansionDto(4, (LINK,), (TASK,))


def test_확장_응답은_같은_관계를_두_번_담지_않습니다() -> None:
    with pytest.raises(ValueError, match="관계 ID"):
        FrontierExpansionDto(4, (LINK, LINK), (TASK, DECISION))


def test_같은_항목의_같은_revision_은_한_번만_듭니다() -> None:
    with pytest.raises(ValueError, match="ID/revision"):
        FrontierExpansionDto(4, (), (TASK, TASK))


def test_관계가_가리키지_않는_항목은_끝점으로_받지_않습니다() -> None:
    """받아 두면 결과에 섞이고 한 단계 더 읽혀 예산을 씁니다. 여분은 어댑터가 거릅니다."""
    with pytest.raises(ValueError, match="가리키지 않는 항목"):
        FrontierExpansionDto(4, (LINK,), (TASK, DECISION, item(3)))


def test_완료된_결과에는_읽지_못한_frontier_가_없습니다() -> None:
    with pytest.raises(ValueError, match="부분 결과"):
        result(TraversalOutcome.COMPLETE, unread=(DECISION.reference,))


def test_깊이_제한으로_끝났으면_읽지_못한_frontier_가_남습니다() -> None:
    with pytest.raises(ValueError, match="부분 결과"):
        result(TraversalOutcome.DEPTH_LIMIT)


def test_관계가_있으면_빈_관계_종료가_아닙니다() -> None:
    with pytest.raises(ValueError, match="빈 관계"):
        result(TraversalOutcome.NO_RELATIONS)


def test_계약_상한을_넘는_페이지는_기동에서_거절합니다() -> None:
    """넘겨 두면 기동은 통과하고 첫 탐색이 `KnowledgePage` 에서 거절됩니다."""
    with pytest.raises(ValidationError):
        policy(page_limit=MAX_PAGE_SIZE + 1)


def test_계약_상한과_같은_페이지는_받습니다() -> None:
    assert policy(page_limit=MAX_PAGE_SIZE).page_limit == MAX_PAGE_SIZE


def test_서버_상한을_넘는_frontier_조각은_기동에서_거절합니다() -> None:
    """넘겨 두면 기동은 통과하고 넓은 단계마다 서버가 400 으로 거절합니다."""
    with pytest.raises(ValidationError):
        policy(max_frontier=21)


def test_조회_횟수와_도달_깊이는_음수일_수_없습니다() -> None:
    with pytest.raises(ValueError, match="음수"):
        TraversalResultDto(4, TraversalOutcome.COMPLETE, (TASK, DECISION), (LINK,), (), -1, 1, 1, 1)


def test_예산_정책은_모든_값이_필수입니다() -> None:
    with pytest.raises(ValidationError):
        KnowledgeGraphPolicy.model_validate({"max_depth": 3})


def test_예산은_전부_양수입니다() -> None:
    with pytest.raises(ValidationError):
        policy(max_reads=0)
