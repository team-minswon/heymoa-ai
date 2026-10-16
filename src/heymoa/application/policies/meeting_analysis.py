from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.policies.nodes import Capability, NodeSpec
from heymoa.domain.value_objects.proposal import ProposalKind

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


class MeetingRetryPolicy(BaseModel):
    """회의 모델의 일시 실패를 같은 호출 안에서 복구하는 제한입니다."""

    model_config = ConfigDict(frozen=True)

    max_attempts: int = Field(gt=0)
    initial_backoff_seconds: float = Field(ge=0)
    max_backoff_seconds: float = Field(ge=0)


class AgendaSummaryPolicy(BaseModel):
    """확정한 안건마다 병렬로 해석하는 요약 경로의 값입니다.

    개수 경계·병합·분할은 이 값과 입력만으로 정해집니다. 동시 실행 수와 단위 시간은 운영 모델의
    Summary 시간을 재며 고르는 값이라 정책에 둡니다.
    """

    model_config = ConfigDict(frozen=True)

    min_agenda_proposals: int = Field(gt=0)
    """안건 확정이 없어 개수로 자를 때 명제가 이보다 적은 자투리는 앞 안건에 붙입니다."""
    max_unit_proposals: int = Field(gt=0)
    """해석 호출 하나에 싣는 명제 수 상한입니다. 넘는 안건은 처리 단위로만 고르게 나누고 안건은 그대로입니다."""
    unit_timeout_seconds: float = Field(gt=0)
    """해석·종합 호출 하나의 시간 상한입니다. 넘으면 그 단위만 대체 결과로 채웁니다."""
    max_concurrency: int = Field(gt=0)
    """동시에 나가는 해석·종합 호출 수입니다. 큰 회의의 안건 수를 덮어야 나눠 기다리지 않습니다."""
    synthesize_with_reading: bool
    """결정 종합을 안건 해석과 동시에 돌립니다. 끄면 해석이 끝난 뒤에 돕니다."""
    max_lead_decisions: int = Field(gt=0)
    """회의 결정에 싣는 결정 수 상한입니다. 나머지는 안건 결론에 남습니다."""
    screen_lead_candidates: bool
    """결정 종합에 할 일 전부와 합의 신호(다른 사람이 받았거나 신호 있는 할 일이 뒤따름)가 있는 결정만 싣습니다.
    실험으로 검증하지 않은 규칙이라 끈 것과 맞대어 잴 수 있게 둡니다."""
    reconcile_split_conclusions: bool
    """여러 처리 단위로 나뉜 안건의 조각 결론을 한 호출로 대조해, 같은 대상에 다른 결론이 있으면 뒤의 것만
    결론으로 남깁니다. 호출이 하나 늘어 품질과 시간을 끈 것과 맞대어 잴 수 있게 둡니다."""


class ProjectCandidatePolicy(BaseModel):
    """프로젝트 대비가 도착 항목을 모으는 한계선입니다. 목표가 아니라 한계선이고 충돌 골든 셋으로 조입니다."""

    model_config = ConfigDict(frozen=True)

    max_candidates: int = Field(gt=0)
    """이번 회의 명제 하나에 고르는 후보 수입니다."""
    trigram_threshold: float = Field(gt=0, le=1)
    """표면형 축(trigram 유사도)의 문턱입니다. 실시간 전사 검색의 같은 이름 값과 따로 잽니다."""
    semantic_threshold: float = Field(ge=-1, le=1)
    """의미 축(코사인 유사도)의 문턱입니다. 두 축 중 하나라도 넘은 항목만 순위에 오릅니다."""
    expansion_depth: int = Field(gt=0)
    """후보에서 저장된 관계를 따라 넓히는 단계 수입니다. 지식 그래프 예산의 깊이 상한을 넘으면 그 상한까지만 읽습니다."""
    max_source_proposals: int = Field(gt=0)
    """프로젝트와 견줄 이번 회의 명제 수입니다. 후보가 가까운 순으로 이만큼만 남깁니다.
    판정 호출 하나의 입력과 관계 확장 읽기가 이 수에 비례해 늘어 회의 크기와 따로 묶습니다."""
    index_conflict_attempts: int = Field(gt=0)
    """색인 따라잡기가 이어 읽는 사이 확정이 끼어 판이 충돌할 때 처음부터 다시 읽는 횟수 상한입니다.
    곧바로 다시 읽습니다. 일꾼 둘이 같은 프로젝트를 따라잡아도 서로는 충돌을 내지 않고 확정만 냅니다."""
    index_embedding_batch: int = Field(gt=0)
    """색인이 임베딩을 한 번에 사는 항목 수입니다. 제공자의 요청 크기 상한 아래로 둡니다."""


class ReadinessWaitPolicy(BaseModel):
    """회의 뒤 분석이 AI 진행 기록을 요청의 종료 경계까지 기다리는 상한과 다시 보는 간격입니다.

    목표는 요청에 실린 최종 경계이고 상한은 lane 이 막혔을 때 끝내는 안전장치입니다. 이 대기는 실행
    소유자를 세우기 전에 돌고, 한 판 기한(`run_timeout_seconds`)과 같은 상한으로 따로 끊습니다.
    """

    model_config = ConfigDict(frozen=True)

    timeout_seconds: float = Field(ge=0)
    interval_seconds: float = Field(gt=0)


class MeetingLinksPolicy(BaseModel):
    """회의 간 연결(APP-827)의 호출과 묶음 크기입니다. 값은 실험 채택 구성(CDLM, `exp/cross-meeting-links-1010`)입니다."""

    model_config = ConfigDict(frozen=True)

    candidate: MeetingCall
    verify: MeetingCall
    agenda: MeetingCall
    target_kinds: tuple[ProposalKind, ...]
    """이번 회의에서 앞선 회의와 이을 명제 종류입니다."""
    past_kinds: tuple[ProposalKind, ...]
    """앞선 회의에서 도착점이 될 명제 종류입니다."""
    candidates_per_proposal: int = Field(gt=0)
    """명제마다 표면 일치 순위로 모델에 보이는 앞선 항목 수입니다."""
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
    agenda_batch: int = Field(gt=0)
    """안건 이어짐 호출 하나에 묶는 이번 회의 안건 수입니다. 안건이 많은 회의는 이만큼씩 나눠 병렬로 부릅니다."""
    """이번 안건마다 제목 임베딩으로 고르는 앞선 안건 수입니다. 3 으로 자르면 이어진 쌍의 40% 를 놓쳤습니다."""


class MeetingAnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    readiness_wait: ReadinessWaitPolicy
    retry: MeetingRetryPolicy
    max_input_characters: int = Field(gt=0)
    run_timeout_seconds: float = Field(gt=0)
    """한 판 전체 기한입니다. 넘으면 도는 호출을 취소하고 남은 영역을 `GENERATION_TIMEOUT` 으로 닫습니다."""
    lease_seconds: float = Field(gt=0)
    """갱신 정책이 없는 실행 소유자의 담당입니다(운영은 항상 `analysis_queue.lease_renewal`). 시작 때 한 번 적고
    늘리지 않으므로(ShedLock 의 `lockAtMostFor`) 한 판 기한에 보관 쓰기 여유를 더한 길이여야 살아 있는
    실행이 선점되지 않습니다. 갱신이 켜지면 `analysis_queue.lease_renewal` 의 TTL 을 주기마다 늘리므로
    이 값과 한 판 기한의 관계는 뜻이 없습니다. 준비 대기는 소유자를 세우기 전이라 들지 않습니다."""
    assignments: MeetingCall
    project_relations: MeetingCall
    agenda_reading: MeetingCall
    agenda_prose: MeetingCall
    meeting_overview: MeetingCall
    decision_synthesis: MeetingCall
    agenda_reconciliation: MeetingCall
    agenda_summary: AgendaSummaryPolicy
    project_candidates: ProjectCandidatePolicy
    meeting_links: MeetingLinksPolicy
    assignment_window: int = Field(gt=0)
    """할 일 인용 발화 앞뒤로 함께 싣는 발화 수입니다. 한계선이고 담당·기한 골든 셋으로 조입니다."""

    @model_validator(mode="after")
    def _require_lease_beyond_run(self) -> "MeetingAnalysisPolicy":
        """갱신을 끈 임대에만 뜻이 있는 검사입니다. 갱신이 켜지면 TTL 은 살아 있음을 확인하는 간격입니다."""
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
        """시도 하나의 상한이 그 시도를 감싼 자리의 상한보다 짧아야 재시도가 설 자리가 있습니다.

        같으면 첫 시도가 시간을 다 쓰는 순간 자리도 함께 끝나 재시도 예산이 말뿐입니다.
        """
        links = self.meeting_links
        regions = (
            self.assignments,
            self.project_relations,
            links.candidate,
            links.verify,
            links.agenda,
        )
        agendas = (
            self.agenda_reading,
            self.agenda_prose,
            self.meeting_overview,
            self.decision_synthesis,
            self.agenda_reconciliation,
        )
        if any(call.timeout_seconds >= self.run_timeout_seconds for call in regions):
            raise ValueError("영역 호출 한 번의 시간이 한 판 기한보다 짧아야 합니다")
        unit = self.agenda_summary.unit_timeout_seconds
        if any(call.timeout_seconds >= unit for call in agendas):
            raise ValueError("안건 요약 호출 한 번의 시간이 단위 시간보다 짧아야 합니다")
        return self


def require_input_budget(rendered: str, policy: MeetingAnalysisPolicy) -> None:
    """전체 입력이 한도를 넘으면 자르지 않고 거절합니다. 토큰 용량 보증은 아닙니다."""
    if len(rendered) > policy.max_input_characters:
        raise MeetingInputTooLargeError("회의 전체 입력이 처리 한도를 넘었습니다")
