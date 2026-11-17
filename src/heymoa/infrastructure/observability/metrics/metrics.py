import time
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from heymoa.domain.value_objects.chat.tool_call import fingerprint
from heymoa.infrastructure.llm.gateway.usage import normalize
from heymoa.infrastructure.observability.metrics.names import ABORTED
from heymoa.infrastructure.observability.metrics.report import emit

__all__ = ["TurnMetrics", "measure"]


@dataclass(slots=True)
class TurnMetrics:
    """한 실행의 시각과 토큰입니다. 시작할 때 만들고 끝에서 로그 한 줄로 냅니다."""

    feature: str
    run_key: str
    """로그와 trace 를 잇는 키입니다."""

    started: float = field(default_factory=time.perf_counter)
    first_output: float | None = None
    """사용자가 처음 뭔가 볼 수 있게 된 시각입니다. 채팅은 첫 토큰, 분석은 첫 섹션 완료입니다."""

    first_answer: float | None = None
    """채팅 답 본문의 첫 글자가 나간 시각입니다."""

    stages: dict[str, float] = field(default_factory=dict)
    """단계 이름별 누적 초입니다."""

    open_stages: dict[str, int] = field(default_factory=dict)
    stage_started: dict[str, float] = field(default_factory=dict)
    """지금 열려 있는 구간의 수와 그 이름이 처음 열린 시각입니다."""

    entry: float | None = None
    """첫 단계가 시작되기까지 걸린 초입니다."""

    ttft_stages: dict[str, float] = field(default_factory=dict)
    """첫 산출물이 나온 시점의 `stages` 사본입니다."""

    prefill_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    """캐시에 새로 써 넣은 토큰 수입니다."""

    reasoning_tokens: int = 0
    output_tokens: int = 0
    """모델이 낸 토큰 전부입니다. 추론 토큰과 겹칠 수 있습니다."""

    provider_request_ids: list[str] = field(default_factory=list)
    """이 실행이 낸 게이트웨이 호출의 id 목록입니다."""

    unreadable_usage_calls: int = 0
    """사용량을 읽지 못한 호출 수입니다."""

    items: int = 0
    evidence: int = 0
    """뽑은 항목 수와 거기 붙은 근거 수입니다. 분석만 씁니다."""

    saturated_sections: int = 0
    """항목이 설정 상한까지 찬 분석 섹션 수입니다."""

    dropped_unknown: int = 0
    dropped_duplicated: int = 0
    dropped_overflowed: int = 0
    dropped_unsupported: int = 0
    """버린 근거 수입니다. 사유별로 셉니다."""

    events: int = 0
    tools: int = 0
    """실행된 도구 호출 수입니다. 왕복 수가 아닙니다."""

    tool_batches: int = 0
    """도구를 부른 모델 응답 수입니다. 사용자가 기다린 왕복 수입니다."""

    tool_names: list[str] = field(default_factory=list)
    tool_marks: list[str] = field(default_factory=list)
    """부른 순서대로 쌓은 도구 이름과 인자 지문입니다."""

    refusals: int = 0
    """맡을 갈래가 없어 거절로 답한 모델 호출 수입니다."""
    tool_failures: int = 0
    """실행했지만 실패해 `UNAVAILABLE` 로 답한 도구 호출 수입니다."""

    writes: list[str] = field(default_factory=list)
    """heymoa 쓰기의 `도구:결과` 를 순서대로 담습니다. 결과는 `ok`·`rejected`·server 거절 코드 같은 값입니다."""

    claims: int = 0
    uncited_claims: int = 0
    unknown_marks: int = 0
    """채팅 답의 인용 검사가 센 답 줄 수, 표식 없는 줄 수, 번호표에 없는 번호를 가리킨 표식 수입니다."""

    narration_leaked: int = 0
    """답으로 흘리기 시작한 오케스트레이터 응답이 도구를 부르고 끝난 수입니다."""

    reference_numbers_shown: int = 0
    internal_terms_shown: int = 0
    """화면에 낸 진행 줄·단계 줄에 섞인 회의록 번호 수와 내부 말 수입니다."""

    repairs: int = 0
    repairs_passed: int = 0
    """인용 실패로 답을 고쳐 쓰게 한 수와 고친 답이 인용 검사를 넘은 수입니다."""

    repair_prefill_tokens: int = 0
    repair_output_tokens: int = 0
    """고쳐 쓴 호출이 쓴 토큰입니다. 합계에도 들어 있습니다."""

    delegations: int = 0
    """탐색 agent 에 맡긴 수입니다."""

    explorer_calls: int = 0
    explorer_prefill_tokens: int = 0
    explorer_output_tokens: int = 0
    """탐색 agent 안의 모델 호출 수와 토큰입니다. 합계에도 들어 있습니다."""

    dropped_findings: int = 0
    """근거 번호가 없거나 틀려 버린 탐색 agent 의 발견 수입니다."""

    web_searches: int = 0
    web_blocked: int = 0
    """게이트웨이에 보낸 웹 검색 수와 검사에 걸려 보내지 않은 수입니다."""

    web_cost: float = 0.0
    """웹 검색에 든 게이트웨이 청구액(USD)입니다."""

    approval_wait: float = 0.0
    approval_since: float | None = None
    closed_awaiting: bool = False
    """이 조각이 승인을 기다리는 채로 닫혔는지입니다."""
    """사람이 승인하기까지 기다린 시간입니다."""

    outcome: str = ABORTED
    """실행 결과입니다. 끝을 본 조각이 덮어씁니다."""

    @contextmanager
    def stage(self, name: str) -> Generator[None]:
        """구간에 쓴 시간을 이름별로 누적합니다. 같은 이름이 겹쳐 열리면 겹친 몫은 한 번만 셉니다."""
        start = time.perf_counter()
        if self.entry is None:
            self.entry = start - self.started
        if self.open_stages.get(name, 0) == 0:
            self.stage_started[name] = start
        self.open_stages[name] = self.open_stages.get(name, 0) + 1
        try:
            yield
        finally:
            self.open_stages[name] -= 1
            if self.open_stages[name] == 0:
                spent = time.perf_counter() - self.stage_started[name]
                self.stages[name] = self.stages.get(name, 0.0) + spent

    def mark_output(self) -> None:
        """첫 산출물 시각과 그때의 단계 시간을 남깁니다. 처음 부른 것만 남습니다."""
        if self.first_output is None:
            self.first_output = time.perf_counter()
            self.ttft_stages = dict(self.stages)

    def count_narration_leak(self) -> None:
        """계획 문장이 답으로 흘러간 횟수를 셉니다."""
        self.narration_leaked += 1

    def count_wording(self, numbers: int, terms: int) -> None:
        """화면에 낸 줄 하나에 섞인 회의록 번호 수와 내부 말 수를 더합니다."""
        self.reference_numbers_shown += numbers
        self.internal_terms_shown += terms

    def mark_answer(self) -> None:
        """답 본문의 첫 글자 시각을 남깁니다. 처음 부른 것만 남습니다."""
        if self.first_answer is None:
            self.first_answer = time.perf_counter()

    def record_usage(
        self, usage: Mapping[str, Any] | None, provider_request_id: str | None = None
    ) -> None:
        """모델 호출 하나의 프리필·캐시 읽기·출력 토큰을 더합니다.

        Args:
            usage: provider 가 준 사용량입니다. 읽지 못하면 못 읽은 호출로 따로 셉니다.
            provider_request_id: 게이트웨이가 이 호출에 붙인 id 입니다. 사용량이 없어도 남깁니다.
        """
        if provider_request_id:
            self.provider_request_ids.append(provider_request_id)
        counted = normalize(usage)
        if counted.unreadable:
            self.unreadable_usage_calls += 1
        self.prefill_tokens += counted.input_tokens
        self.cache_read_tokens += counted.cache_read_tokens
        self.cache_write_tokens += counted.cache_write_tokens
        self.output_tokens += counted.output_tokens
        self.reasoning_tokens += counted.reasoning_tokens

    def count_items(self, items: int, evidence: int) -> None:
        """섹션 하나가 낸 항목과 근거 수를 더합니다."""
        self.items += items
        self.evidence += evidence

    def count_saturated_section(self) -> None:
        """항목이 설정 상한까지 찬 섹션 하나를 셉니다."""
        self.saturated_sections += 1

    def count_dropped(
        self, unknown: int, duplicated: int, overflowed: int, unsupported: int = 0
    ) -> None:
        """섹션 하나가 버린 근거를 사유별로 더합니다."""
        self.dropped_unknown += unknown
        self.dropped_duplicated += duplicated
        self.dropped_overflowed += overflowed
        self.dropped_unsupported += unsupported

    def count_event(self) -> None:
        self.events += 1

    def count_tool(self, name: str, args: Any = None) -> None:
        """도구 호출 하나의 이름과 인자 지문을 쌓습니다."""
        self.tools += 1
        self.tool_names.append(name)
        self.tool_marks.append(fingerprint(name, args))

    def count_tool_batch(self) -> None:
        """도구를 부른 모델 응답 하나를 셉니다."""
        self.tool_batches += 1

    def count_refusal(self) -> None:
        self.refusals += 1

    def count_tool_failure(self) -> None:
        self.tool_failures += 1

    def record_write(self, tool: str, outcome: str) -> None:
        self.writes.append(f"{tool}:{outcome}")

    def count_delegation(self) -> None:
        """탐색 agent 에 맡긴 횟수를 셉니다."""
        self.delegations += 1

    def record_explorer_usage(
        self, usage: Mapping[str, Any] | None, provider_request_id: str | None = None
    ) -> None:
        """탐색 agent 의 모델 호출 하나를 턴 합계와 탐색 몫에 함께 더합니다."""
        self.record_usage(usage, provider_request_id)
        counted = normalize(usage)
        self.explorer_calls += 1
        self.explorer_prefill_tokens += counted.input_tokens
        self.explorer_output_tokens += counted.output_tokens

    def count_dropped_findings(self, dropped: int) -> None:
        self.dropped_findings += dropped

    def record_web_search(self, cost: float) -> None:
        self.web_searches += 1
        self.web_cost += cost

    def count_web_blocked(self) -> None:
        self.web_blocked += 1

    def record_citations(self, claims: int, uncited: int, unknown: int) -> None:
        """이 턴 답의 인용 검사 수를 남깁니다."""
        self.claims = claims
        self.uncited_claims = uncited
        self.unknown_marks = unknown

    def count_repair(self) -> None:
        """답을 고쳐 쓰게 한 횟수를 셉니다."""
        self.repairs += 1

    def count_repair_passed(self) -> None:
        """고친 답이 인용 검사를 넘은 횟수를 셉니다."""
        self.repairs_passed += 1

    def record_repair_usage(
        self, usage: Mapping[str, Any] | None, provider_request_id: str | None = None
    ) -> None:
        """고쳐 쓴 호출의 사용량을 턴 합계와 고쳐 쓰기 몫에 함께 더합니다."""
        self.record_usage(usage, provider_request_id)
        counted = normalize(usage)
        self.repair_prefill_tokens += counted.input_tokens
        self.repair_output_tokens += counted.output_tokens

    def approval_requested(self) -> None:
        """사용자에게 승인을 물은 시각을 남깁니다. 이미 기다리는 중이면 그대로 둡니다."""
        if self.approval_since is None:
            self.approval_since = time.perf_counter()

    def approval_resolved(self) -> None:
        """사용자가 답하고 턴이 이어진 시각을 남깁니다."""
        if self.approval_since is not None:
            self.approval_wait += time.perf_counter() - self.approval_since
            self.approval_since = None

    def done(self) -> None:
        """실행 결과와 상관없이 로그 한 줄을 냅니다. 예외는 삼킵니다."""
        emit(self)


@contextmanager
def measure(feature: str, run_key: str) -> Generator[TurnMetrics]:
    """실행 하나를 재는 구간을 엽니다. 구간이 끝나면 로그 한 줄을 냅니다.

    Args:
        feature: `chat` 이나 `analysis` 입니다.
        run_key: 로그와 trace 를 잇는 키입니다.
    """
    metrics = TurnMetrics(feature=feature, run_key=run_key)
    try:
        yield metrics
    finally:
        metrics.done()
