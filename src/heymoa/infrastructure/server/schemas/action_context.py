from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictStr

from heymoa.application.dto.action_context import ActionContext, ActionSegmentBinding
from heymoa.application.dto.meeting_analysis.input import (
    MeetingSpeaker,
    MeetingUtterance,
    OriginalCitation,
    ProposalReference,
)
from heymoa.application.dto.meeting_analysis.review import ReviewItem, ReviewReference
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.server.schemas.base import ServerBody
from heymoa.infrastructure.server.schemas.project_knowledge import KnowledgeTsid
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

type _Revision = Annotated[int, Field(strict=True, ge=1, le=INT64_MAX)]


class _Citation(ServerBody):
    segment_id: KnowledgeTsid
    role: CitationRole


class _Original(ServerBody):
    proposal_id: KnowledgeTsid
    revision: _Revision


class _Item(ServerBody):
    item_id: KnowledgeTsid
    revision: _Revision
    kind: Literal["ACTION_ITEM"]
    content: StrictStr
    included: StrictBool
    citations: tuple[_Citation, ...]
    original_proposal_ref: _Original | None
    assignee_text: StrictStr | None
    due_text: StrictStr | None

    def to_value(self) -> ReviewItem:
        return ReviewItem(
            ReviewReference(parse_tsid(self.item_id), self.revision),
            ProposalKind.ACTION_ITEM,
            self.content,
            self.included,
            tuple(OriginalCitation(parse_tsid(c.segment_id), c.role) for c in self.citations),
            None
            if self.original_proposal_ref is None
            else ProposalReference(
                parse_tsid(self.original_proposal_ref.proposal_id),
                self.original_proposal_ref.revision,
            ),
        )


class _Utterance(ServerBody):
    id: KnowledgeTsid
    sequence: _Revision
    text: StrictStr


class _Binding(ServerBody):
    segment_id: KnowledgeTsid
    speaker_label: StrictStr | None
    confirmed: StrictBool
    participant_id: KnowledgeTsid | None
    user_id: KnowledgeTsid | None
    name: StrictStr | None

    def to_value(self) -> ActionSegmentBinding:
        return ActionSegmentBinding(
            parse_tsid(self.segment_id),
            self.speaker_label,
            self.confirmed,
            None if self.participant_id is None else parse_tsid(self.participant_id),
            None if self.user_id is None else parse_tsid(self.user_id),
            self.name,
        )


class ActionContextBody(ServerBody):
    project_id: KnowledgeTsid
    note_id: KnowledgeTsid
    review_id: KnowledgeTsid
    review_revision: _Revision
    item: _Item
    utterances: tuple[_Utterance, ...]
    segment_bindings: tuple[_Binding, ...]
    history: tuple[_Item, ...] | None
    meeting_time: StrictStr | None
    truncated: StrictBool

    def to_value(self) -> ActionContext:
        bindings = tuple(binding.to_value() for binding in self.segment_bindings)
        labels = {binding.segment_id: binding.speaker_label for binding in bindings}
        speakers = tuple(dict.fromkeys(label for label in labels.values() if label is not None))
        return ActionContext(
            project_id=parse_tsid(self.project_id),
            note_id=parse_tsid(self.note_id),
            item=self.item.to_value(),
            utterances=tuple(
                MeetingUtterance(
                    parse_tsid(item.id), item.sequence, item.text, labels.get(parse_tsid(item.id))
                )
                for item in self.utterances
            ),
            speakers=tuple(MeetingSpeaker(label, None) for label in speakers),
            history=None
            if self.history is None
            else tuple(item.to_value() for item in self.history),
            meeting_time=None
            if self.meeting_time is None
            else datetime.fromisoformat(self.meeting_time),
            truncated=self.truncated,
            bindings=bindings,
            review_id=parse_tsid(self.review_id),
            review_revision=self.review_revision,
            assignee_text=self.item.assignee_text,
            due_text=self.item.due_text,
        )
