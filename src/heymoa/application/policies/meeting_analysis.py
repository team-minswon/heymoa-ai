from pydantic import BaseModel, ConfigDict, Field, model_validator

from heymoa.application.dto.meeting_analysis.result import EvaluationAxis
from heymoa.application.policies.nodes import Capability, NodeSpec

__all__ = [
    "AgendaSummaryPolicy",
    "EvaluationCall",
    "EvaluationRubric",
    "MeetingAnalysisPolicy",
    "MeetingRetryPolicy",
    "ProjectCandidatePolicy",
    "RelationGraphPolicy",
    "SummaryLimits",
    "require_input_budget",
    "MeetingInputTooLargeError",
]


class MeetingInputTooLargeError(ValueError):
    pass


class MeetingCall(NodeSpec):
    timeout_seconds: float = Field(gt=0)

    def required_capabilities(self) -> frozenset[Capability]:
        return super().required_capabilities() | {Capability.STRUCTURED_OUTPUTS}


class RubricAxis(BaseModel):
    """평가 축 하나에서 관찰로 낼 문제 두 갈래입니다. 잘된 점은 관찰로 내지 않습니다."""

    model_config = ConfigDict(frozen=True)

    label: str = Field(min_length=1)
    needs_fix: str = Field(min_length=1)
    """회의 기록을 고쳐야 하는 문제입니다."""
    check: str = Field(min_length=1)
    """기록은 맞지만 사람이 확인해 채울 것이 있는 문제입니다."""


class EvaluationRubric(BaseModel):
    """회의마다 같은 기준으로 평가하려고 고정한 축별 기준입니다. 문장을 바꾸면 `version` 을 올립니다."""

    model_config = ConfigDict(frozen=True)

    version: str = Field(min_length=1)
    axes: dict[EvaluationAxis, RubricAxis]

    @model_validator(mode="after")
    def _require_every_axis(self) -> "EvaluationRubric":
        if set(self.axes) != set(EvaluationAxis):
            raise ValueError("루브릭은 평가 축마다 기준이 하나씩 있어야 합니다")
        return self


class EvaluationCall(MeetingCall):
    rubric: EvaluationRubric
    fixed_rubric: bool = False
    """켜면 루브릭을 지시에 붙이고 scope·criteria 를 코드가 채웁니다. 끄면 모델이 기준을 서술하는 예전 평가입니다.
    루브릭 평가의 품질을 재기 전까지 끕니다."""


class MeetingRetryPolicy(BaseModel):
    """회의 모델의 일시 실패를 같은 호출 안에서 복구하는 제한입니다."""

    model_config = ConfigDict(frozen=True)

    max_attempts: int = Field(gt=0)
    initial_backoff_seconds: float = Field(ge=0)
    max_backoff_seconds: float = Field(ge=0)


class RelationGraphPolicy(BaseModel):
    """관계 그래프의 차수 상한입니다. 목표가 아니라 한계선이고 실측으로 조입니다.

    출발 명제 하나가 같은 종류의 관계를 몇 개까지 가질 수 있는지입니다. 넘치면 우선순위(근거 겹침 →
    판단 → 발화 순)가 낮은 것부터 내립니다.
    """

    model_config = ConfigDict(frozen=True)

    max_progress_targets: int = Field(gt=0)
    """현황 보고 하나가 진행을 보고하는 결정·할 일·이슈 수."""
    max_supported_decisions: int = Field(gt=0)
    """인사이트 하나가 근거가 되는 결정 수."""
    max_agenda_memberships: int = Field(gt=0)
    """명제 하나가 속하는 안건 수. spec 이 다중 소속을 허용합니다."""
    max_resolvers: int = Field(gt=0)
    """이슈·질문 하나를 해결하거나 답하는 결정 수. 도착 명제 기준입니다."""
    max_explanations: int = Field(gt=0)
    """이슈·질문 하나의 원인·답이 되는 인사이트 수. 도착 명제 기준입니다."""


class SummaryLimits(BaseModel):
    """요약 서술의 개수·길이 상한과, 검증에 걸린 요약을 버리기 전에 해 보는 복구입니다.

    상한은 목표가 아니라 한계선이고 eval 로 조입니다. 출력 스키마가 이 값을 읽어 모델에게 상한으로
    보냅니다. 넘친 출력은 자르지 않고 거절합니다. 복구를 끄면 첫 출력 그대로의 합격률이 보입니다.
    """

    model_config = ConfigDict(frozen=True)

    max_lead_sentences: int = Field(gt=0)
    max_paragraph_sentences: int = Field(gt=0)
    max_sentence_characters: int = Field(gt=0)
    max_headline_characters: int = Field(gt=0)
    max_cluster_members: int = Field(gt=0)
    """이 수를 넘는 묶음은 모델이 주제로 나눌 수 있습니다. 단락 하나가 감당할 명제 수입니다."""
    max_regenerations: int = Field(ge=0)
    """검증에 걸린 요약을 걸린 규칙과 함께 다시 만드는 횟수입니다. 한 판 기한 안에서만 합니다."""
    merge_rejected_splits: bool
    """나눈 단락이 나누기 규칙에 걸리면 요약을 버리지 않고 그 묶음만 안 나눈 단락 하나로 합칩니다."""


class AgendaSummaryPolicy(BaseModel):
    """안건 경계로 명제를 나눠 안건마다 병렬로 해석하는 요약 경로의 값입니다.

    경계·병합·분할은 이 값과 입력만으로 정해집니다. 동시 실행 수와 단위 시간은 운영 모델의
    Summary 시간을 재며 고르는 값이라 정책에 둡니다.
    """

    model_config = ConfigDict(frozen=True)

    min_agenda_proposals: int = Field(gt=0)
    """명제가 이보다 적은 안건은 앞 안건에 붙입니다. 모델 경계의 한두 명제짜리 자투리를 막습니다."""
    max_unit_proposals: int = Field(gt=0)
    """해석 호출 하나에 싣는 명제 수 상한입니다. 넘는 안건은 처리 단위로만 고르게 나누고 안건은 그대로입니다."""
    unit_timeout_seconds: float = Field(gt=0)
    """경계·해석·종합 호출 하나의 시간 상한입니다. 넘으면 그 단위만 대체 결과로 채웁니다."""
    max_concurrency: int = Field(gt=0)
    """동시에 나가는 해석·종합 호출 수입니다. 큰 회의의 안건 수를 덮어야 나눠 기다리지 않습니다."""
    synthesize_with_reading: bool
    """결정 종합을 안건 해석과 동시에 돌립니다. 끄면 해석이 끝난 뒤에 돕니다."""
    max_lead_decisions: int = Field(gt=0)
    """도입에 싣는 결정 수 상한입니다. 나머지는 안건 단락에 남습니다."""
    screen_lead_candidates: bool
    """결정 종합에 합의 신호(다른 사람이 받았거나 신호 있는 할 일이 뒤따름)가 있는 결정·할 일만 싣습니다.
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
    max_recollections: int = Field(ge=0)
    """모으는 도중 다른 확정이 승인 버전을 올리거나 다른 분석이 색인을 옮겨 서버의 현재 버전으로 다시 모으는 횟수 상한입니다.
    넘으면 프로젝트 대비가 실패하고 RELATIONS 도 실패합니다."""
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


class MeetingAnalysisPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    readiness_wait: ReadinessWaitPolicy
    retry: MeetingRetryPolicy
    max_input_characters: int = Field(gt=0)
    run_timeout_seconds: float = Field(gt=0)
    """한 판 전체 기한입니다. 넘으면 도는 호출을 취소하고 남은 영역을 `GENERATION_TIMEOUT` 으로 닫습니다."""
    lease_seconds: float = Field(gt=0)
    """실행 소유자의 임대입니다. 시작 때 한 번 적고 늘리지 않습니다(ShedLock 의 `lockAtMostFor`).
    한 판 기한이 코드로 강제되므로 기한에 보관 쓰기 여유를 더한 이 시각을 넘긴 실행은 소유자가 죽은
    것이고, 다른 태스크가 재시작·중단 경로로 넘겨받습니다. 준비 대기는 소유자를 세우기 전이라 들지
    않습니다. 소유자가 살아 있다는 신호는 큐 메시지의 가시성 연장이 이미 냅니다."""
    relations: MeetingCall
    assignments: MeetingCall
    project_relations: MeetingCall
    evaluation: EvaluationCall
    summary: MeetingCall
    agenda_segmentation: MeetingCall
    agenda_reading: MeetingCall
    decision_synthesis: MeetingCall
    agenda_reconciliation: MeetingCall
    graph: RelationGraphPolicy
    summary_limits: SummaryLimits
    agenda_summary: AgendaSummaryPolicy
    project_candidates: ProjectCandidatePolicy
    assignment_window: int = Field(gt=0)
    """할 일 인용 발화 앞뒤로 함께 싣는 발화 수입니다. 한계선이고 담당·기한 골든 셋으로 조입니다."""
    shared_input_first: bool
    """같은 회의 입력을 나누는 호출(관계·평가)이 입력을 지시 앞에 둡니다. 두 호출이 앞부분 캐시를
    나누려는 배치이고, 끄면 지시가 앞에 서는 예전 순서입니다. 캐시 적중을 재며 고르는 값입니다."""

    @model_validator(mode="after")
    def _require_lease_beyond_run(self) -> "MeetingAnalysisPolicy":
        if self.lease_seconds <= self.run_timeout_seconds:
            raise ValueError("실행 임대가 한 판 기한보다 길어야 합니다")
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
        regions = (self.relations, self.assignments, self.project_relations, self.evaluation)
        agendas = (
            self.agenda_segmentation,
            self.agenda_reading,
            self.decision_synthesis,
            self.agenda_reconciliation,
        )
        if any(
            call.timeout_seconds >= self.run_timeout_seconds for call in (*regions, self.summary)
        ):
            raise ValueError("영역 호출 한 번의 시간이 한 판 기한보다 짧아야 합니다")
        unit = self.agenda_summary.unit_timeout_seconds
        if any(call.timeout_seconds >= unit for call in agendas):
            raise ValueError("안건 요약 호출 한 번의 시간이 단위 시간보다 짧아야 합니다")
        return self


def require_input_budget(rendered: str, policy: MeetingAnalysisPolicy) -> None:
    """전체 입력이 한도를 넘으면 자르지 않고 거절합니다. 토큰 용량 보증은 아닙니다."""
    if len(rendered) > policy.max_input_characters:
        raise MeetingInputTooLargeError("회의 전체 입력이 처리 한도를 넘었습니다")
