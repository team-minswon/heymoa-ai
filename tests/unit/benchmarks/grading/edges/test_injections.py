from benchmarks.grading.edges.edges import Edge, Endpoint, read_candidates
from benchmarks.grading.edges.injections import Injection, inject
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.policies.loading import load_policies
from tests.unit.benchmarks.grading.edges.trace import ACTION, DECISION, ISSUE, STATUS, trace_row

RULES = load_policies().relations.relations
CANDIDATES = read_candidates(trace_row())


def _edge(source: str, relation: str, target: str) -> Edge:
    (found,) = [
        e
        for e in CANDIDATES
        if (e.source.id, e.relation, e.target.id) == (source, relation, target)
    ]
    return found


def _variants(edge: Edge, candidates: tuple[Edge, ...] = CANDIDATES) -> dict[Injection, Edge]:
    return {variant.injection: variant.edge for variant in inject(edge, candidates, RULES)}


def test_대상_바꿔치기는_그_출발이_물은_적_없는_명제로_바꾼다() -> None:
    variant = _variants(_edge(DECISION, "ADDRESSES", ISSUE))[Injection.SWAP_TARGET]
    assert variant.target.id in {ACTION, STATUS}


def test_물은_적_없는_명제가_없으면_대상_바꿔치기를_내지_않는다() -> None:
    assert Injection.SWAP_TARGET not in _variants(_edge(ACTION, "IMPLEMENTS", DECISION))


def test_대상_바꿔치기는_원래_도착과_같은_종류를_먼저_고른다() -> None:
    edge = _edge(DECISION, "ADDRESSES", ISSUE)
    other_issue = Endpoint("I2", "ISSUE", "다른 이슈")
    extra = Edge("N1", "DETAILS", other_issue, other_issue, "", 0.1, 99)
    assert _variants(edge, (*CANDIDATES, extra))[Injection.SWAP_TARGET].target == other_issue


def test_방향_뒤집기는_출발과_도착을_바꾼다() -> None:
    edge = _edge(DECISION, "ADDRESSES", ISSUE)
    variant = _variants(edge)[Injection.FLIP_DIRECTION]
    assert (variant.source, variant.target) == (edge.target, edge.source)


def test_종류_바꾸기는_다른_관계_이름을_단다() -> None:
    assert _variants(_edge(DECISION, "ADDRESSES", ISSUE))[Injection.CHANGE_RELATION].relation != (
        "ADDRESSES"
    )


def test_종류_바꾸기는_두_명제_종류가_받는_관계를_먼저_고른다() -> None:
    status = Endpoint(STATUS, "STATUS_REPORT", "결제 실패는 하루 34건이다.")
    decision = Endpoint(DECISION, "DECISION", "타임아웃을 5초로 올린다.")
    edge = Edge("N1", "UPDATES", status, decision, "", 0.5, 0)
    relation = _variants(edge)[Injection.CHANGE_RELATION].relation
    assert RULES[relation].accepts(ProposalKind.STATUS_REPORT, ProposalKind.DECISION)
