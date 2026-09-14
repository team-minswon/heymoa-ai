"""요약 생성에 모델이 받는 것입니다. 클러스터마다 명제·관계·골격·신호와 구성원이 인용한 발화만 싣습니다.

명제 라벨은 관계 생성과 같은 종류별 표(`D1`·`T1`…)이고 관계 번호는 클러스터 표 안의 번호입니다.
클러스터 밖 명제와 전사 전체는 싣지 않습니다.
"""

import json
from typing import Any

from heymoa.application.dto.meeting_analysis.input import MeetingProposal, ProposalReference
from heymoa.application.dto.meeting_analysis.summary import MeetingCluster, SummaryInput
from heymoa.application.services.meeting_references import label_of
from heymoa.application.services.meeting_skeleton import build_skeleton
from heymoa.infrastructure.rendering.meeting_transcript import render_speakers

__all__ = ["render_summary_input", "summary_content"]


def render_summary_input(inputs: SummaryInput) -> str:
    return json.dumps(summary_content(inputs), ensure_ascii=False, separators=(",", ":"))


# 모델 입력 한 덩어리의 모양을 한 자리에서 읽히게 두려고 쪼개지 않습니다.
def summary_content(inputs: SummaryInput) -> dict[str, Any]:
    meeting = inputs.meeting
    relations = {(r.source, r.target, r.kind): r for r in inputs.relations.relations}
    speakers = meeting.speaker_numbers()

    def label(reference: ProposalReference) -> str:
        return label_of(meeting, reference)

    def cluster(item: MeetingCluster) -> dict[str, Any]:
        items: dict[ProposalReference, MeetingProposal] = {
            i.reference: i for i in meeting.proposals
        }
        skeleton = build_skeleton(meeting, item)
        agenda = None if item.agenda is None else items[item.agenda]
        cited = {c.segment_id for reference in item.references for c in items[reference].citations}
        return {
            "ordinal": item.ordinal,
            "agenda": None
            if agenda is None
            else {"label": label(agenda.reference), "content": agenda.content},
            "center": None if item.center is None else label(item.center),
            "split": item.ordinal in inputs.splittable,
            "signals": {
                "proposals": item.signals.proposals,
                "conclusions": item.signals.conclusions,
                "open": item.signals.open,
                "agenda_sequence": item.signals.agenda_sequence,
            },
            "members": [
                {
                    "label": label(member.proposal),
                    "kind": member.kind,
                    "content": items[member.proposal].content,
                    "uncertain": member.uncertain,
                }
                for member in item.members
            ],
            "relations": [
                {
                    "number": number,
                    "kind": key.kind,
                    "meaning": key.kind.definition.label,
                    "source": label(key.source),
                    "target": label(key.target),
                    "judgment": relations[key.source, key.target, key.kind].judgment,
                    "reason": relations[key.source, key.target, key.kind].reason,
                }
                for number, key in enumerate(item.relations, start=1)
            ],
            "skeleton": {
                "decisions": [
                    {"proposal": label(s.proposal), "insights": [label(r) for r in s.insights]}
                    for s in skeleton.slots.decisions
                ],
                "actions": [
                    {"proposal": label(s.proposal), "progress": [label(r) for r in s.progress]}
                    for s in skeleton.slots.actions
                ],
                "issues": [
                    {
                        "proposal": label(s.proposal),
                        "background": [label(r) for r in s.background],
                        "resolved_by": [label(r) for r in s.resolved_by],
                    }
                    for s in skeleton.slots.issues
                ],
                "observations": [label(r) for r in skeleton.slots.observations],
            },
            "open": [label(r) for r in skeleton.open],
            "also": [label(r) for r in item.also],
            "utterances": [
                {
                    "sequence": u.sequence,
                    "text": u.text,
                    "speaker": speakers.number_of(u.speaker_id)
                    if u.speaker_id and u.speaker_id in speakers
                    else None,
                }
                for u in meeting.utterances
                if u.id in cited
            ],
        }

    return {
        "clusters": [cluster(item) for item in inputs.clustering.clusters],
        "speakers": render_speakers(meeting),
    }
