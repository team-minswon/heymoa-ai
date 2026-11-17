import pytest

from heymoa.application.identifiers.tsid import new_tsid
from heymoa.application.services.live_link.relation_link import RelationLinkDto
from heymoa.domain.value_objects.relations.lifecycle import RelationEdgeVo
from heymoa.infrastructure.agent.live.link.relation_graph import _from_state, _to_state


@pytest.mark.parametrize(
    "kind", ["SUPPORTS", "CHALLENGES", "EXPLAINS", "ADDRESSES", "IMPLEMENTS", "DETAILS", "UPDATES"]
)
def test_checkpoint를_왕복해도_종류와_방향을_유지한다(kind: str) -> None:
    source, target = new_tsid(), new_tsid()
    link = RelationLinkDto((source,), (RelationEdgeVo(str(source), str(target), kind),), ())
    assert _from_state(_to_state(link)) == link


def test_구형_끝점_둘의_checkpoint는_기존_SUPPORTS로_읽는다() -> None:
    source, target = str(new_tsid()), str(new_tsid())
    link = _from_state({"new": [], "edges": [[source, target]], "changes": []})
    assert link.edges == (RelationEdgeVo(source, target, "SUPPORTS"),)
