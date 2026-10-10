import time
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from heymoa.domain.value_objects.tool_call import fingerprint
from heymoa.infrastructure.llm.usage import normalize
from heymoa.infrastructure.observability.metrics.names import ABORTED
from heymoa.infrastructure.observability.metrics.report import emit

__all__ = ["TurnMetrics", "measure"]


@dataclass(slots=True)
class TurnMetrics:
    """한 실행의 시각과 토큰. 시작할 때 만들고 끝에서 한 줄로 냅니다.

    도구 왕복 때문에 실행 하나에 모델 호출이 여러 번입니다. 단계 시간과 토큰은 그래서
    누적이고, 첫 산출물 시각만 처음 것을 지킵니다.
    """

    feature: str
    run_key: str
    """로그와 trace를 잇는 열쇠입니다. 비면 어느 실행의 것인지 알 수 없습니다."""

    session: str = ""
    """이 실행이 속한 대화입니다. 비면 trace가 낱개로 흩어집니다.

    실행 하나가 trace 하나인데, 사용자가 보는 것은 대화입니다. 이 값이 있어야 Langfuse가
    같은 대화의 trace들을 한 줄로 세워 줍니다.
    """

    started: float = field(default_factory=time.perf_counter)
    first_output: float | None = None
    """사용자가 처음 뭔가 볼 수 있게 된 시각입니다.

    채팅은 첫 토큰, 분석은 첫 섹션 완료입니다. 모델을 부르기도 전에 나가는 사건은
    안 셉니다. 항상 0에 가까워서 아무것도 안 알려줍니다.
    """

    first_answer: float | None = None
    """채팅 답 본문의 첫 글자가 나간 시각입니다. `first_output` 은 진행 줄도 세어 더 이를 수 있습니다."""

    stages: dict[str, float] = field(default_factory=dict)
    """단계 이름 → 누적 초. `stage()`만 씁니다."""

    open_stages: dict[str, int] = field(default_factory=dict)
    stage_started: dict[str, float] = field(default_factory=dict)
    """지금 열려 있는 구간의 수와, 그 이름이 처음 열린 시각입니다.

    겹친 구간을 한 번만 세려고 둡니다. 세는 규칙은 `stage()`에 있습니다.
    """

    entry: float | None = None
    """첫 단계가 시작되기까지 걸린 초입니다.

    세션을 열고 그래프에 들어가기까지가 여기 들어갑니다. 안 재면 이 시간이 뺄셈에서
    모델 몫으로 넘어가서, 느린 원인을 모델이라고 잘못 읽습니다.
    """

    ttft_stages: dict[str, float] = field(default_factory=dict)
    """첫 산출물이 나온 **그 시점**의 `stages` 사본입니다.

    `stages`는 누적이라 도구 왕복이 뒤에서 값을 더 쌓습니다. 첫 산출물까지 무엇이
    얼마나 먹었나는 그 시점에 얼려 두지 않으면 나중에 흔들립니다.
    """

    prefill_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    """캐시에 새로 써 넣은 몫입니다. 적중률만으로는 캐시가 남는 장사였는지 안 갈립니다."""

    reasoning_tokens: int = 0
    output_tokens: int = 0
    """모델이 낸 토큰 전부입니다. 추론 몫과 겹칠 수 있어서 둘을 따로 남깁니다."""

    provider_request_ids: list[str] = field(default_factory=list)
    """이 실행이 낸 게이트웨이 호출의 id 집합입니다. 섹션이 동시에 돌아 순서는 뜻이 없습니다.

    비용과 upstream provider는 게이트웨이가 갖고 있고, 그 호출이 어느 자리였는지는
    우리만 압니다. 두 기록을 잇는 것이 이 값 하나뿐이라 접지 않습니다.
    """

    unreadable_usage_calls: int = 0
    """사용량을 못 읽은 호출의 수입니다. 0보다 크면 위 토큰 합계를 믿으면 안 됩니다."""

    items: int = 0
    evidence: int = 0
    """뽑은 항목 수와 거기 붙은 근거 수입니다. 분석만 씁니다.

    항목당 근거 개수를 추세로 봅니다. 근거가 왜 비는지는 아래 드롭 수가 갈라 줍니다.
    """

    saturated_sections: int = 0
    """항목이 설정 상한까지 찬 분석 섹션 수입니다.

    초과 응답만 세면 스키마가 정확히 상한에서 잘라 낸 정상 모양의 포화를 놓칩니다.
    """

    dropped_unknown: int = 0
    dropped_duplicated: int = 0
    dropped_overflowed: int = 0
    dropped_unsupported: int = 0
    """우리가 버린 근거 수입니다. 사유마다 고칠 자리가 달라서 따로 셉니다.

    없는 번호는 프롬프트나 인덱스 표의 문제이고, 중복은 모델이 같은 줄을 두 번 댄 것이고,
    초과는 개수 지시를 안 따른 것입니다. 어느 섹션이었는지는 로그만 알려줍니다.
    """

    events: int = 0
    tools: int = 0
    """실행된 도구 호출의 수입니다. **왕복 수가 아닙니다.**

    한 모델 응답이 도구를 넷 부르면 여기는 4이고 왕복은 1입니다. 근거를 몇 개
    읽었나가 이 값이고, 그것은 왕복을 줄여도 유지돼야 하는 값입니다.
    """

    tool_batches: int = 0
    """도구를 부른 모델 응답의 수입니다. 사용자가 기다린 왕복이 이것입니다.

    병렬 호출을 켠 이득이 여기서만 보입니다. `tools`로 재면 호출 넷을 한 번에 묶은
    턴이 넷을 차례로 돈 턴과 같은 값으로 남습니다.
    """

    tool_names: list[str] = field(default_factory=list)
    tool_marks: list[str] = field(default_factory=list)
    """부른 순서대로의 이름과 지문입니다.

    개수만으로는 왕복이 왜 늘었는지 안 보입니다. 같은 조회를 다시 한 것인지 다른 것을
    이어서 부른 것인지가 갈리는 자리라 순서를 남깁니다.
    """

    refusals: int = 0
    """맡을 갈래가 없어 거절로 답한 모델 호출의 수입니다.

    병렬 도구 호출을 켜면 서로 다른 갈래의 호출이 한 메시지에 섞일 수 있고, 그러면
    거절 왕복이 하나 더 붙습니다. 줄이려던 것을 늘리는 자리라 세어 둡니다.
    """
    tool_failures: int = 0
    """실행했지만 실패해 `UNAVAILABLE` 로 답한 도구 호출 수입니다."""

    writes: list[str] = field(default_factory=list)
    """heymoa 쓰기의 `도구:결과` 입니다(결과는 `ok`, 사람의 `rejected`, server 거절 코드 같은 것). 쓰기가 어디서
    막히는지(권한·상태 규칙·한도·승인 불일치)가 도구별로 보이게 순서대로 남깁니다."""

    claims: int = 0
    uncited_claims: int = 0
    unknown_marks: int = 0
    """채팅 답의 인용 그림자 관문이 센 수입니다(`application/services/chat/citation_check.py`).

    답의 줄 수, 그중 표식 없는 줄 수, 번호표에 없는 번호를 가리킨 표식 수입니다. 막지 않고
    세기만 합니다.
    """

    narration_leaked: int = 0
    """답으로 흘리기 시작한 오케스트레이터 응답이 도구를 부르고 끝난 수입니다. 긴 계획 문장이 답에 샌 것입니다."""

    reference_numbers_shown: int = 0
    internal_terms_shown: int = 0
    """화면에 낸 진행 줄·단계 줄에 섞인 회의록 번호 수와 내부 말(전사·명제·걸음·홉·후보 구간) 수입니다(APP-848).

    지시문이 지켜지는지 보는 값입니다. 코드는 글을 고치지 않으므로 0 이 아니면 지시문을 고칠 자리입니다.
    """

    repairs: int = 0
    repairs_passed: int = 0
    """인용 실패로 답을 고쳐 쓰게 한 수와, 고친 답이 관문을 넘은 수입니다(`orchestrator/repair.py`).

    둘의 차이가 고쳐도 안 된 답입니다. 시간이 넘었거나 호출이 실패해 처음 답을 낸 것도 여기 듭니다.
    """

    repair_prefill_tokens: int = 0
    repair_output_tokens: int = 0
    """고쳐 쓴 호출이 쓴 토큰입니다. 합계(`prefill_tokens`·`output_tokens`)에도 들어 있습니다."""

    delegations: int = 0
    """탐색 agent 에 맡긴 수입니다. 한 응답에 둘을 맡기면 2입니다."""

    explorer_calls: int = 0
    explorer_prefill_tokens: int = 0
    explorer_output_tokens: int = 0
    """탐색 agent 안의 모델 호출 수와 토큰입니다. 합계(`prefill_tokens`·`output_tokens`)에도 들어 있습니다.

    맡기는 구조의 값은 오케스트레이터 맥락이 주는 대신 호출이 느는 것이라, 늘어난 몫을 따로 봐야 판정합니다.
    """

    dropped_findings: int = 0
    """근거 번호가 없거나 틀려 버린 탐색 agent 의 발견 수입니다."""

    web_searches: int = 0
    web_blocked: int = 0
    """게이트웨이에 보낸 웹 검색 수와, 문·검색어 검사에 걸려 안 보낸 수입니다."""

    web_cost: float = 0.0
    """웹 검색에 든 비용(USD)입니다. 검색과 도구 안 모델 호출을 합친 게이트웨이 청구액입니다."""

    approval_wait: float = 0.0
    approval_since: float | None = None
    closed_awaiting: bool = False
    """이 조각이 **승인을 기다리는 채로** 닫혔나입니다.

    승인이 스트림을 가르면서(APP-487) 사람의 대기가 조각 **사이**로 갔습니다. 여기서
    닫혔다는 사실을 남겨야 다음 조각이 그 사이를 잴 수 있습니다.
    """
    """사람이 승인 버튼을 누르기까지 기다린 시간입니다.

    이 시간은 우리가 줄일 수 있는 것이 아닙니다. 총 소요에 섞인 채로는 "왕복을 줄여
    몇 초를 얻었나"를 잴 수가 없어서 따로 셉니다.
    """

    outcome: str = ABORTED
    """끝을 본 쪽이 덮어씁니다."""

    trace_id: str | None = None
    """이 실행이 만든 trace입니다. 못 잡았으면 점수를 안 남깁니다."""

    @contextmanager
    def stage(self, name: str) -> Generator[None]:
        """그 구간에 쓴 시간을 누적합니다. 실패한 구간도 셉니다.

        같은 이름이 겹쳐 열리면 겹친 몫을 한 번만 셉니다. 병렬 도구 호출 둘이 각자
        지속 시간을 더하면 벽시계보다 커져서 `residual_ms`가 음수가 됩니다.

        **이름끼리는 안 섞습니다.** 서로 다른 이름이 겹치면 합이 총소요를 넘을 수
        있습니다. 탐색 agent 둘이 함께 돌면 한쪽의 모델 구간과 다른 쪽의 도구 구간이 겹쳐
        `residual_ms` 가 음수가 될 수 있습니다. 계산식이 막지 않습니다.
        """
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
        """처음 부른 것만 남습니다. 그 시점의 단계 시간도 같이 얼립니다."""
        if self.first_output is None:
            self.first_output = time.perf_counter()
            self.ttft_stages = dict(self.stages)

    def count_narration_leak(self) -> None:
        """붙잡는 앞머리보다 긴 계획 문장이 답으로 흘렀습니다."""
        self.narration_leaked += 1

    def count_wording(self, numbers: int, terms: int) -> None:
        """화면에 낸 줄 하나에 섞인 회의록 번호 수와 내부 말 수를 더합니다."""
        self.reference_numbers_shown += numbers
        self.internal_terms_shown += terms

    def mark_answer(self) -> None:
        """처음 부른 것만 남습니다."""
        if self.first_answer is None:
            self.first_answer = time.perf_counter()

    def record_usage(
        self, usage: Mapping[str, Any] | None, provider_request_id: str | None = None
    ) -> None:
        """이 호출이 쓴 프리필과 그중 캐시에서 읽은 몫, 내놓은 출력 토큰을 더합니다.

        provider마다 안 주는 값이 있어서 없으면 0으로 셉니다. 대신 못 읽은 호출은
        따로 세어서, 0이 진짜 0인지 파서가 이름을 못 찾은 것인지 갈리게 합니다.

        `provider_request_id`는 게이트웨이가 이 호출에 붙인 id입니다. 사용량이 없어도
        남깁니다 — 비용은 게이트웨이가 갖고 있고 이 값이 그리로 가는 열쇠입니다.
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
        """섹션 하나가 낸 항목과 근거를 더합니다. 셋이 모여 실행 하나의 값이 됩니다."""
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
        """도구 호출 하나입니다. 이름과 인자 지문을 순서대로 쌓습니다."""
        self.tools += 1
        self.tool_names.append(name)
        self.tool_marks.append(fingerprint(name, args))

    def count_tool_batch(self) -> None:
        """도구를 부른 모델 응답 하나입니다. 그 응답에 호출이 몇 개든 왕복은 하나입니다."""
        self.tool_batches += 1

    def count_refusal(self) -> None:
        self.refusals += 1

    def count_tool_failure(self) -> None:
        self.tool_failures += 1

    def record_write(self, tool: str, outcome: str) -> None:
        self.writes.append(f"{tool}:{outcome}")

    def count_delegation(self) -> None:
        """탐색 agent 에 하나를 맡겼습니다."""
        self.delegations += 1

    def record_explorer_usage(
        self, usage: Mapping[str, Any] | None, provider_request_id: str | None = None
    ) -> None:
        """탐색 agent 의 모델 호출 하나입니다. 턴 합계에 더하고 탐색 몫으로도 따로 둡니다."""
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
        """이 턴 답의 인용 관문 수입니다. 턴을 끝낸 조각이 한 번 부릅니다."""
        self.claims = claims
        self.uncited_claims = uncited
        self.unknown_marks = unknown

    def count_repair(self) -> None:
        """답 하나를 고쳐 쓰게 했습니다."""
        self.repairs += 1

    def count_repair_passed(self) -> None:
        """고친 답이 인용 관문을 넘었습니다."""
        self.repairs_passed += 1

    def record_repair_usage(
        self, usage: Mapping[str, Any] | None, provider_request_id: str | None = None
    ) -> None:
        """고쳐 쓴 호출의 사용량입니다. 턴 합계에 더하고 고쳐 쓰기 몫으로도 따로 둡니다."""
        self.record_usage(usage, provider_request_id)
        counted = normalize(usage)
        self.repair_prefill_tokens += counted.input_tokens
        self.repair_output_tokens += counted.output_tokens

    def approval_requested(self) -> None:
        """사용자에게 승인을 물은 시각입니다. 이미 기다리는 중이면 그대로 둡니다."""
        if self.approval_since is None:
            self.approval_since = time.perf_counter()

    def approval_resolved(self) -> None:
        """사용자가 답하고 턴이 이어진 시각입니다."""
        if self.approval_since is not None:
            self.approval_wait += time.perf_counter() - self.approval_since
            self.approval_since = None

    def bind_trace(self, callbacks: list[Any]) -> None:
        """콜백이 남긴 trace id를 받아둡니다. 없으면 넘어갑니다."""
        for callback in callbacks:
            trace_id = getattr(callback, "last_trace_id", None)
            if trace_id:
                self.trace_id = trace_id
                return

    def done(self) -> None:
        """한 줄을 냅니다. 성공한 실행도 실패한 실행도 부릅니다.

        결과를 인자로 안 받습니다. 승인이 끼면 실행이 조각으로 나뉘어서, 끝을 본 조각과
        이것을 부르는 자리가 다릅니다.

        **예외를 올리지 않습니다.** 부르는 자리가 `finally`라, 새면 계측이 채팅과 분석을
        통째로 죽입니다.
        """
        emit(self)

    def as_metadata(self) -> dict[str, Any]:
        """trace에 실을 형태입니다. 로그와 같은 이름을 씁니다.

        `langfuse_session_id`만 이름이 다릅니다. Langfuse가 이 키를 보고 trace들을 한
        대화로 묶습니다. 비었으면 아예 안 싣습니다 — 빈 문자열을 실으면 세션 없는 실행이
        전부 같은 세션으로 뭉칩니다.
        """
        metadata: dict[str, Any] = {"feature": self.feature, "run_key": self.run_key}
        if self.session:
            metadata["langfuse_session_id"] = self.session
        return metadata


@contextmanager
def measure(
    feature: str, run_key: str, callbacks: list[Any], session: str = ""
) -> Generator[TurnMetrics]:
    """실행 하나를 재는 구간입니다. 끝을 여기가 책임집니다.

    부르는 쪽이 마무리를 들고 있으면 새로 재는 자리가 생길 때 빠뜨립니다. 그 실행은
    지표에도 trace에도 안 남고, 빠뜨렸다는 것을 알려주는 것이 없습니다.

    `session`은 이 실행이 속한 대화입니다. 안 주면 trace가 낱개로 흩어집니다.

    안에서 기다리는 것이 없어서 `async`가 아닙니다. `async with`를 감싸는 자리에서도
    `with`로 씁니다.
    """
    metrics = TurnMetrics(feature=feature, run_key=run_key, session=session)
    try:
        yield metrics
    finally:
        metrics.bind_trace(callbacks)
        metrics.done()
