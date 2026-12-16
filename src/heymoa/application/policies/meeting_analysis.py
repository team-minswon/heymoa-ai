from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.application.policies.retry import RetryPolicy
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = [
    "AgendaSummaryPolicy",
    "MeetingAnalysisPolicy",
    "MeetingRetryPolicy",
    "ProjectCandidatePolicy",
    "require_input_budget",
    "MeetingInputTooLargeError",
]


class MeetingInputTooLargeError(ValueError):
    pass


class MeetingCall(NodeSpec):
    timeout_seconds: float = Field(gt=0)

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class MeetingRetryPolicy(RetryPolicy):
    """회의 모델의 일시 실패를 같은 호출 안에서 복구하는 제한입니다."""


class AgendaSummaryPolicy(BaseModel):
    """확정한 안건마다 병렬로 해석하는 요약 경로의 값입니다."""

    model_config = ConfigDict(frozen=True)

    min_agenda_proposals: int = Field(gt=0)
    """안건 확정이 없어 개수로 자를 때, 명제가 이보다 적은 자투리는 앞 안건에 붙입니다."""
    fallback_agenda_proposals: int = Field(gt=0)
    """안건 확정이 없어 명제 개수로 묶을 때의 기준 크기입니다."""
    unit_timeout_seconds: float = Field(gt=0)
    """안건 해석·회의 정리 단위 하나의 시간 상한(초)입니다. 넘으면 그 단위만 대체합니다."""
    max_concurrency: int = Field(gt=0)
    """회의 분석이 함께 부르는 모델 호출 수의 상한입니다."""


class ProjectCandidatePolicy(BaseModel):
    """프로젝트 대비가 도착 항목을 모으는 한계선입니다."""

    model_config = ConfigDict(frozen=True)

    max_candidates: int = Field(gt=0)
    """이번 회의 명제 하나에 고르는 후보 수입니다."""
    trigram_threshold: float = Field(gt=0, le=1)
    """표면형 축(trigram 유사도)의 문턱입니다."""
    semantic_threshold: float = Field(ge=-1, le=1)
    """의미 축(코사인 유사도)의 문턱입니다. 두 축 중 하나라도 넘은 항목만 순위에 오릅니다."""
    expansion_depth: int = Field(gt=0)
    """후보에서 저장된 관계를 따라 넓히는 단계 수입니다."""
    max_source_proposals: int = Field(gt=0)
    """프로젝트와 견줄 이번 회의 명제 수입니다. 후보가 가까운 순으로 이만큼만 남깁니다."""
    index_conflict_attempts: int = Field(gt=0)
    """색인 따라잡기 중 판이 충돌할 때 처음부터 다시 읽는 횟수의 상한입니다."""
    index_embedding_batch: int = Field(gt=0)
    """색인이 임베딩을 한 번에 요청하는 항목 수입니다."""


class ReadinessWaitPolicy(BaseModel):
    """회의 뒤 분석이 AI 진행 기록을 요청의 종료 경계까지 기다리는 상한과 다시 보는 간격입니다."""

    model_config = ConfigDict(frozen=True)

    timeout_seconds: float = Field(ge=0)
    interval_seconds: float = Field(gt=0)


class MeetingLinksPolicy(BaseModel):
    """회의 간 연결의 호출과 묶음 크기입니다."""

    model_config = ConfigDict(frozen=True)

    candidate: MeetingCall
    verify: MeetingCall
    agenda: MeetingCall
    pairs: MeetingCall
    target_kinds: tuple[ProposalKind, ...]
    """이번 회의에서 앞선 회의와 이을 명제 종류입니다."""
    past_kinds: tuple[ProposalKind, ...]
    """앞선 회의에서 도착점이 될 명제 종류입니다."""
    candidates_per_proposal: int = Field(gt=0)
    """명제마다 RRF 순위로 모델에 보이는 앞선 항목 수입니다."""
    trigram_threshold: float = Field(gt=0, le=1)
    semantic_threshold: float = Field(ge=-1, le=1)
    """두 축 가운데 하나라도 문턱을 넘은 항목만 순위에 올립니다."""
    within_candidates: int = Field(gt=0)
    """같은 회의의 앞 명제 중 글자 순위로 고르는 수입니다."""
    pair_batch: int = Field(gt=0)
    """같은 회의의 직접 판정 호출 하나에 싣는 쌍의 상한입니다."""
    max_candidate_calls: int = Field(gt=0)
    min_candidate_chunk: int = Field(gt=0)
    """후보 호출 하나에 싣는 명제 수의 하한입니다. 명제가 많으면 호출 상한에 맞춰 늘어납니다."""
    max_verify_calls: int = Field(gt=0)
    min_verify_batch: int = Field(gt=0)
    evidence_lines: int = Field(gt=0)
    evidence_chars: int = Field(gt=0)
    agenda_members: int = Field(gt=0)
    """안건 이어짐 판정에 안건마다 보이는 소속 명제 수입니다."""
    agenda_candidates: int = Field(gt=0)
    """이번 안건마다 제목 임베딩으로 고르는 앞선 안건 수입니다."""
    agenda_batch: int = Field(gt=0)
    """안건 이어짐 호출 하나에 묶는 이번 회의 안건 수입니다."""


class MeetingAnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    readiness_wait: ReadinessWaitPolicy
    retry: MeetingRetryPolicy
    max_input_characters: int = Field(gt=0)
    run_timeout_seconds: float = Field(gt=0)
    """한 판 전체 기한(초)입니다. 넘으면 도는 호출을 취소하고 남은 영역을 `GENERATION_TIMEOUT` 으로 닫습니다."""
    lease_seconds: float = Field(gt=0)
    """갱신 정책이 없을 때 실행 소유자가 쥐는 담당 기한(초)입니다. 한 판 기한보다 길어야 합니다."""
    assignments: MeetingCall
    deletion_reconnection: MeetingCall
    agenda_prose: MeetingCall
    meeting_overview: MeetingCall
    agenda_summary: AgendaSummaryPolicy
    project_candidates: ProjectCandidatePolicy
    meeting_links: MeetingLinksPolicy
    assignment_window: int = Field(gt=0)
    """할 일 인용 발화 앞뒤로 함께 싣는 발화 수입니다."""

    @model_validator(mode="after")
    def _require_lease_beyond_run(self) -> "MeetingAnalysisPolicy":
        """갱신 없는 담당 기한이 한 판 기한보다 긴지 확인합니다."""
        if self.lease_seconds <= self.run_timeout_seconds:
            raise ValueError("실행 담당이 한 판 기한보다 길어야 합니다")
        return self

    @model_validator(mode="after")
    def _require_unit_within_run(self) -> "MeetingAnalysisPolicy":
        if self.agenda_summary.unit_timeout_seconds >= self.run_timeout_seconds:
            raise ValueError("안건 요약의 단위 시간이 한 판 기한보다 짧아야 합니다")
        return self

    @model_validator(mode="after")
    def _require_attempt_within_node(self) -> "MeetingAnalysisPolicy":
        """호출 한 번의 시간 상한이 그 호출을 감싼 기한보다 짧은지 확인합니다."""
        links = self.meeting_links
        regions = (
            self.assignments,
            self.deletion_reconnection,
            links.candidate,
            links.verify,
            links.agenda,
            links.pairs,
        )
        agendas = (
            self.agenda_prose,
            self.meeting_overview,
        )
        if any(call.timeout_seconds >= self.run_timeout_seconds for call in regions):
            raise ValueError("영역 호출 한 번의 시간이 한 판 기한보다 짧아야 합니다")
        unit = self.agenda_summary.unit_timeout_seconds
        if any(call.timeout_seconds >= unit for call in agendas):
            raise ValueError("안건 요약 호출 한 번의 시간이 단위 시간보다 짧아야 합니다")
        return self


def require_input_budget(rendered: str, policy: MeetingAnalysisPolicy) -> None:
    """렌더한 전체 입력이 글자 수 한도를 넘으면 거절합니다.

    Raises:
        MeetingInputTooLargeError: 한도를 넘었을 때입니다.
    """
    if len(rendered) > policy.max_input_characters:
        raise MeetingInputTooLargeError("회의 전체 입력이 처리 한도를 넘었습니다")
