"""회의 명제 사이와 안건 사이의 연결을 모델에 묻습니다."""

from collections.abc import Mapping

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkInputDto,
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkHypothesisDraftDto,
    LinkVerifyInputDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationPairsDto
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import MeetingLinksPolicy
from heymoa.infrastructure.agent.analysis.meeting.call import MeetingModelCall
from heymoa.infrastructure.agent.analysis.meeting_links import (
    agenda_link_output,
    link_candidate_output,
    render_agenda_link,
    render_link_candidates,
    render_link_verify,
)
from heymoa.infrastructure.agent.analysis.outputs.relation_pairs import relation_pair_output
from heymoa.infrastructure.rendering.meeting_relation_pairs import render_relation_pairs

__all__ = ["LangChainLinkJudge"]


class LangChainLinkJudge:
    def __init__(
        self,
        call: MeetingModelCall,
        policy: MeetingLinksPolicy,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        """Args:
        labels: 영어 회의에서 입력 라벨을 바꿔 끼울 문구입니다. `MeetingModelCall` 과 같은 값입니다.
        """
        self._call = call
        self._policy = policy
        self._labels = labels

    async def propose_links(
        self, inputs: LinkCandidateInputDto, run_id: Tsid
    ) -> tuple[LinkHypothesisDraftDto, ...]:
        return await self._call.generate(
            render_link_candidates(inputs, labels=self._labels),
            self._policy.candidate,
            link_candidate_output(len(inputs.proposals), len(inputs.past)),
            AnalysisRegion.RELATIONS,
            run_id,
            "link_candidate",
            lambda output: output.to_drafts(),
        )

    async def verify_links(
        self, inputs: LinkVerifyInputDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        return await self._call.generate(
            render_link_verify(inputs, labels=self._labels),
            self._policy.verify,
            relation_pair_output(len(inputs.hypotheses)),
            AnalysisRegion.RELATIONS,
            run_id,
            "link_verify",
            lambda output: output.to_drafts(),
        )

    async def link_agendas(
        self, inputs: AgendaLinkInputDto, run_id: Tsid
    ) -> tuple[AgendaLinkDraftDto, ...]:
        return await self._call.generate(
            render_agenda_link(inputs, labels=self._labels),
            self._policy.agenda,
            agenda_link_output(inputs),
            AnalysisRegion.SUMMARY,
            run_id,
            "agenda_link",
            lambda output: output.to_drafts(),
        )

    async def judge_pairs(
        self, inputs: RelationPairsDto, run_id: Tsid
    ) -> tuple[LinkAnswerDraftDto, ...]:
        return await self._call.generate(
            render_relation_pairs(inputs, labels=self._labels),
            self._policy.pairs,
            relation_pair_output(len(inputs.pairs)),
            AnalysisRegion.RELATIONS,
            run_id,
            "relation_pairs",
            lambda output: output.to_drafts(),
        )
