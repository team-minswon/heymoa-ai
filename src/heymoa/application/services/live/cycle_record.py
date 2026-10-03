"""한 주기의 판정 결과를 시도 원장에 남길 기록 문서로 옮깁니다. 모양은 `CycleRecord` 가 정합니다."""

from heymoa.application.dto.live.change import ChangeDto, DroppedDto
from heymoa.application.dto.live.cycle_record import (
    CycleRecord,
    CycleRecordFailure,
    Provenance,
    RecordedChange,
    RecordedDrop,
    ShownProposal,
)
from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposalDto
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["record_cycle", "record_failure"]


def record_cycle(result: ClassificationResultDto) -> CycleRecord:
    shown = result.model_input
    slots = {item.proposal.id: slot for slot, item in enumerate(shown.proposals, start=1)}
    return CycleRecord(
        window=_segment_ids(shown.window),
        batch=_segment_ids(shown.batch),
        proposals=[_shown_proposal(item) for item in shown.proposals],
        unindexed=shown.unindexed,
        over_budget=shown.over_budget,
        changes=[_recorded_change(change, slots) for change in result.changes],
        drops=[_recorded_drop(dropped) for dropped in result.drops],
        produced_by=Provenance(
            model=result.model_version,
            prompt=result.prompt_version,
            shortlist=result.shortlist_version,
        ),
    )


def record_failure(error: Exception) -> CycleRecordFailure:
    return CycleRecordFailure(error=type(error).__name__)


def _segment_ids(utterances: tuple[UtteranceDto, ...]) -> list[str]:
    return [str(item.segment_id) for item in utterances]


def _shown_proposal(item: ShortlistedProposalDto) -> ShownProposal:
    return ShownProposal(
        id=str(item.proposal.id),
        revision=item.proposal.revision,
        channel=item.channel,
        said=_segment_ids(item.said),
    )


def _recorded_change(change: ChangeDto, slots: dict[Tsid, int]) -> RecordedChange:
    return RecordedChange(
        output_ordinal=change.output_ordinal,
        operation=change.operation,
        target_slot=None if change.target is None else slots.get(change.target.id),
        kind=change.kind,
    )


def _recorded_drop(dropped: DroppedDto) -> RecordedDrop:
    return RecordedDrop(
        output_ordinal=dropped.output_ordinal,
        reason=dropped.reason,
        target_slot=dropped.target_slot,
    )
