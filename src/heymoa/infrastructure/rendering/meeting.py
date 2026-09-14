import json
from typing import Any

from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.application.dto.meeting_analysis.review import ReviewItem
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_references import label_of
from heymoa.infrastructure.rendering.meeting_transcript import render_speakers

__all__ = ["render_meeting"]


def render_meeting(inputs: MeetingInput) -> str:
    return json.dumps(_meeting_content(inputs), ensure_ascii=False, separators=(",", ":"))


# 모델 입력 한 덩어리의 모양을 한 자리에서 읽히게 두려고 쪼개지 않습니다.
def _meeting_content(inputs: MeetingInput) -> dict[str, Any]:
    """명제를 종류별로 묶어 싣습니다. 라벨은 이번 입력에서만 의미가 있습니다.

    명제 라벨은 종류마다 따로 매깁니다(`D1`·`T1`…). 관계 출력이 종류별 칸을 채우는 구조라 라벨의
    글자가 곧 칸의 종류이고, 같은 종류를 한 목록에 모아 라벨이 1부터 차례로 오르게 보여 주면 모델이
    셀 것이 없습니다. 종류 안에서는 원본 순서이고, revision 은 코드가 표에서 꺼내 모델에게 보이지
    않습니다. 발화·화자는 원본 순서의 번호입니다. 사전 안건은 번호 없이 본문만 실어 맥락으로만 읽게 하고,
    없으면 키를 두지 않아 전과 같은 입력입니다.
    """
    utterances = inputs.utterance_numbers()
    speakers = inputs.speaker_numbers()

    def reference(item: ProposalReference | None) -> str | None:
        return None if item is None else label_of(inputs, item)

    proposals = (
        _review_items(inputs, utterances)
        if inputs.review is not None
        else [
            {
                "label": reference(item.reference),
                "kind": item.kind,
                "content": item.content,
                "status": item.status,
                "close_reason": item.close_reason,
                "citations": [
                    {"number": utterances.number_of(c.segment_id), "role": c.role}
                    for c in item.citations
                ],
                "resolves": reference(item.resolves),
            }
            for item in inputs.proposals
        ]
    )
    return {
        "proposals": _grouped_by_kind(proposals),
        "utterances": [
            {
                "number": utterances.number_of(item.id),
                "sequence": item.sequence,
                "text": item.text,
                "speaker": speakers.number_of(item.speaker_id)
                if item.speaker_id and item.speaker_id in speakers
                else None,
            }
            for item in inputs.utterances
        ],
        "speakers": render_speakers(inputs),
        **({"agendas": [item.content for item in inputs.agendas]} if inputs.agendas else {}),
    }


def _grouped_by_kind(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """종류 값을 키로 묶습니다. 없는 종류는 키도 없습니다. 목록 안 순서는 원본 순서라 라벨이 오릅니다."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        grouped.setdefault(str(item["kind"]), []).append(item)
    return grouped


def _review_items(inputs: MeetingInput, utterances: OrdinalTable[Tsid]) -> list[dict[str, Any]]:
    if inputs.review is None:
        return []
    originals = {item.reference: item for item in inputs.proposals}
    rendered = []
    for item in inputs.analysis_items:
        if not isinstance(item, ReviewItem):
            continue
        original = originals[item.original] if item.original is not None else None
        rendered.append(
            {
                "label": label_of(inputs, item.reference),
                "kind": item.kind,
                "content": item.content,
                "status": "REVIEW",
                "citations": [
                    {"number": utterances.number_of(c.segment_id), "role": c.role}
                    for c in item.citations
                ],
                "original_source_only": None
                if original is None
                else {
                    "kind": original.kind,
                    "content": original.content,
                    "revision": original.reference.revision,
                    "status": original.status,
                    "close_reason": original.close_reason,
                },
            }
        )
    return rendered
