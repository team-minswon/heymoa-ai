"""프로젝트 대비 판정에 모델이 받는 것입니다. 이번 회의 명제와 그 근거 발화, 도착 후보인 프로젝트 항목과
그 사이에 저장된 관계를 싣습니다.

명제 라벨은 관계 생성과 같은 종류별 표(`D1`…)이고, 발화·화자·참여자 번호는 회의 전체의 번호입니다.
프로젝트 항목 번호는 이번 입력의 도착 항목 표이고, id·revision 은 코드가 표에서 되돌립니다.
"""

import json
from collections.abc import Sequence
from typing import Any

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto, ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.project_relation import ProjectRelationInputDto
from heymoa.application.services.meeting_analysis.references import proposal_tables
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.rendering.meeting_transcript import (
    render_participants,
    render_speakers,
    render_utterances,
)
from heymoa.infrastructure.rendering.project_assignee import render_due, render_project_assignee
from heymoa.infrastructure.rendering.relations import describe_relations

__all__ = ["render_project_relation_input"]


def render_project_relation_input(inputs: ProjectRelationInputDto) -> str:
    return json.dumps(_content(inputs), ensure_ascii=False, separators=(",", ":"))


def _content(inputs: ProjectRelationInputDto) -> dict[str, Any]:
    meeting = inputs.meeting
    proposals: dict[ProposalReferenceDto, MeetingProposalDto] = {
        item.reference: item for item in meeting.proposals
    }
    sources = [proposals[source.proposal] for source in inputs.sources]
    cited = {citation.segment_id for item in sources for citation in item.citations}
    return {
        "analysis_date": meeting.analysis_date.isoformat(),
        "relation_kinds": describe_relations(ProjectRelationKind),
        "proposals": _render_sources(inputs, sources),
        "utterances": render_utterances(meeting, cited),
        "speakers": render_speakers(meeting),
        "participants": render_participants(meeting),
        "project_items": _render_targets(inputs),
        "project_relations": _render_stored_relations(inputs),
    }


def _render_sources(
    inputs: ProjectRelationInputDto, sources: Sequence[MeetingProposalDto]
) -> list[dict[str, Any]]:
    """이번 회의 명제와 그 명제에 고른 후보 번호입니다. `sources` 는 `inputs.sources` 의 명제 순서입니다."""
    tables = proposal_tables(inputs.meeting)
    utterances = inputs.meeting.utterance_numbers()
    targets = inputs.target_numbers()
    return [
        {
            "label": tables[item.kind].label_of(item.reference),
            "kind": item.kind,
            "content": item.content,
            "citations": [utterances.number_of(c.segment_id) for c in item.citations],
            "candidates": [targets.number_of(reference) for reference in source.candidates],
        }
        for item, source in zip(sources, inputs.sources, strict=True)
    ]


def _render_targets(inputs: ProjectRelationInputDto) -> list[dict[str, Any]]:
    targets = inputs.target_numbers()
    return [
        {
            "number": targets.number_of(item.reference),
            "kind": item.kind,
            "content": item.content,
            "task_status": item.task_status,
            "assignee": render_project_assignee(item.assignee),
            "due": render_due(item.due),
        }
        for item in inputs.targets
    ]


def _render_stored_relations(inputs: ProjectRelationInputDto) -> list[dict[str, Any]]:
    targets = inputs.target_numbers()
    return [
        {
            "source": targets.number_of(relation.source),
            "target": targets.number_of(relation.target),
            "label": relation.label,
            **({"reason": relation.reason} if relation.reason is not None else {}),
        }
        for relation in inputs.relations
    ]
