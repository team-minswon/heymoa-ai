from collections.abc import Iterable

from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["describe_relations"]


def describe_relations(kinds: Iterable[MeetingRelationKind | ProjectRelationKind]) -> str:
    """검증에 사용하는 관계 정의에서 모델용 이름과 허용 방향을 읽습니다."""
    return "\n".join(
        f"{kind.value}({kind.definition.label}): {_directions(kind)}" for kind in kinds
    )


def _directions(kind: MeetingRelationKind | ProjectRelationKind) -> str:
    groups: dict[tuple[ProposalKind, ...], list[ProposalKind]] = {}
    for source in ProposalKind:
        targets = tuple(target for target in ProposalKind if kind.accepts(source, target))
        if targets:
            groups.setdefault(targets, []).append(source)
    return "; ".join(
        f"{'·'.join(sources)}→{'·'.join(targets)}" for targets, sources in groups.items()
    )
