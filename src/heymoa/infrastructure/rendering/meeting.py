import json
from typing import Any

from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["render_meeting"]


def render_meeting(inputs: MeetingInput) -> str:
    """원본 순서와 내용을 유지합니다. 번호는 이번 입력에서만 의미가 있습니다."""
    proposals = {item.reference: index for index, item in enumerate(inputs.proposals, 1)}
    utterances = {item.id: index for index, item in enumerate(inputs.utterances, 1)}
    speakers = {item.id: index for index, item in enumerate(inputs.speakers, 1)}

    def reference(item: ProposalReference | None) -> dict[str, int] | None:
        return None if item is None else {"number": proposals[item], "revision": item.revision}

    # 명제·발화·화자의 번호표는 모두 같은 원본 순서입니다. 이력을 제외해 번호를 당기지 않습니다.
    return json.dumps(
        {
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
                        {"number": utterances[c.segment_id], "role": c.role} for c in item.citations
                    ],
                    "resolves": reference(item.resolves),
                }
                for item in inputs.proposals
            ],
            "utterances": [
                {
                    "number": index,
                    "sequence": item.sequence,
                    "text": item.text,
                    "speaker": speakers.get(item.speaker_id) if item.speaker_id else None,
                }
                for index, item in enumerate(inputs.utterances, 1)
            ],
            "speakers": [
                {"number": index, "name": item.name}
                for index, item in enumerate(inputs.speakers, 1)
            ],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _review_items(inputs: MeetingInput, utterances: dict[Tsid, int]) -> list[dict[str, Any]]:
    if inputs.review is None:
        return []
    originals = {item.reference: item for item in inputs.proposals}
    rendered = []
    included = (item for item in inputs.review.items if item.included)
    for index, item in enumerate(included, 1):
        original = originals[item.original] if item.original is not None else None
        rendered.append(
            {
                "number": index,
                "revision": item.reference.revision,
                "kind": item.kind,
                "content": item.content,
                "status": "REVIEW",
                "citations": [
                    {"number": utterances[c.segment_id], "role": c.role} for c in item.citations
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
