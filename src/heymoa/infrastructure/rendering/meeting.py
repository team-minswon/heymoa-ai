import json
from typing import Any

from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.application.dto.meeting_analysis.review import ReviewItem
from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["render_meeting", "meeting_content"]


def render_meeting(inputs: MeetingInput) -> str:
    return json.dumps(meeting_content(inputs), ensure_ascii=False, separators=(",", ":"))


def meeting_content(inputs: MeetingInput) -> dict[str, Any]:
    """원본 순서와 내용을 유지합니다. 번호는 이번 입력에서만 의미가 있습니다."""
    proposals = inputs.proposal_numbers()
    utterances = inputs.utterance_numbers()
    speakers = inputs.speaker_numbers()

    def reference(item: ProposalReference | None) -> dict[str, int] | None:
        if item is None:
            return None
        return {"number": proposals.number_of(item), "revision": item.revision}

    # 명제·발화·화자의 번호표는 모두 같은 원본 순서입니다. 이력을 제외해 번호를 당기지 않습니다.
    return {
        "proposals": _review_items(inputs, utterances)
        if inputs.review is not None
        else [
            {
                **(reference(item.reference) or {}),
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
        ],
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
        "speakers": [
            {"number": speakers.number_of(item.id), "name": item.name} for item in inputs.speakers
        ],
    }


def _review_items(inputs: MeetingInput, utterances: OrdinalTable[Tsid]) -> list[dict[str, Any]]:
    if inputs.review is None:
        return []
    originals = {item.reference: item for item in inputs.proposals}
    rendered = []
    for index, item in enumerate(inputs.analysis_items, 1):
        if not isinstance(item, ReviewItem):
            continue
        original = originals[item.original] if item.original is not None else None
        rendered.append(
            {
                "number": index,
                "revision": item.reference.revision,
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
