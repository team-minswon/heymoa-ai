"""한 실행이 어디서 얼마나 걸렸나. 실행마다 한 줄을 냅니다.

무엇을 왜 재는지는 `agent-design.md`의 "렌더 순서와 조회 계측"에 있습니다.
답의 품질은 안 봅니다. 그쪽은 `tests/eval`입니다.

**이 모듈의 어떤 실패도 스트림이나 분석을 끊지 않습니다.**
"""

import logging
import time
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from heymoa.domain.value_objects.tool_call import fingerprint

__all__ = [
    "ABORTED",
    "ANALYSIS",
    "ASSEMBLE",
    "CHAT",
    "CONTEXT_FETCH",
    "ERROR",
    "MODEL",
    "OK",
    "TOOL",
    "TurnMetrics",
    "measure",
]

logger = logging.getLogger(__name__)

CHAT = "chat"
ANALYSIS = "analysis"
"""채팅과 분석이 한 곳에 쌓입니다. 이 값으로 갈라 봅니다."""

OK = "ok"
ERROR = "error"
ABORTED = "aborted"
"""기본값입니다. 끝을 못 보고 닫혔으면 그게 사실입니다. 끊고 간 턴을 `ok`로 세지 않습니다."""

CONTEXT_FETCH = "context_fetch"
ASSEMBLE = "assemble"
MODEL = "model"
TOOL = "tool"
"""단계 이름이 로그 필드 이름이 됩니다. `context_fetch`는 `context_fetch_ms`로 나갑니다.

늘릴 때는 이름 하나를 더하고 그 구간을 `stage()`로 감쌉니다.
"""

NONE = "없음"
"""아직 안 나온 값입니다. 0으로 남기면 "즉시"로 읽혀서 분포가 거짓말을 합니다."""

SEQUENCE_LIMIT = 12
"""로그 한 줄에 적는 도구 이름의 수입니다. 나머지는 `+N`으로 접습니다."""


@dataclass(slots=True)
class TurnMetrics:
    """한 실행의 시각과 토큰. 시작할 때 만들고 끝에서 한 줄로 냅니다.

    도구 왕복 때문에 실행 하나에 모델 호출이 여러 번입니다. 단계 시간과 토큰은 그래서
    누적이고, 첫 산출물 시각만 처음 것을 지킵니다.
    """

    feature: str
    run_key: str
    """로그와 trace를 잇는 열쇠입니다. 비면 어느 실행의 것인지 알 수 없습니다."""

    started: float = field(default_factory=time.perf_counter)
    first_output: float | None = None
    """사용자가 처음 뭔가 볼 수 있게 된 시각입니다.

    채팅은 첫 토큰, 분석은 첫 섹션 완료입니다. 모델을 부르기도 전에 나가는 사건은
    안 셉니다. 항상 0에 가까워서 아무것도 안 알려줍니다.
    """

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

    approval_wait: float = 0.0
    approval_since: float | None = None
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
        있습니다. 지금 노드 배치가 그것을 막고 있고, 계산식이 막는 것이 아닙니다.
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

    def record_usage(self, usage: Mapping[str, Any] | None) -> None:
        """이 호출이 쓴 프리필과 그중 캐시에서 읽은 몫, 내놓은 출력 토큰을 더합니다.

        provider마다 안 주는 값이 있어서 없으면 0으로 셉니다.
        """
        if not usage:
            return
        self.prefill_tokens += _count(usage.get("input_tokens"))
        details = usage.get("input_token_details")
        # 접두사를 무시하고 셉니다 — `service_tier` 가 붙으면 키가 `priority_cache_read` 가
        # 됩니다. 이 경로는 지금 tier 를 안 쓰지만, 쓰기 시작하면 `cache_write_ratio` 가
        # 조용히 0 으로 굳고 그것이 되돌리기 판정의 근거입니다.
        self.cache_read_tokens += cache_tokens(details, "cache_read")
        self.cache_write_tokens += cache_tokens(details, "cache_creation")
        self.output_tokens += _count(usage.get("output_tokens"))
        output = usage.get("output_token_details")
        if isinstance(output, Mapping):
            self.reasoning_tokens += _count(output.get("reasoning"))

    def count_items(self, items: int, evidence: int) -> None:
        """섹션 하나가 낸 항목과 근거를 더합니다. 셋이 모여 실행 하나의 값이 됩니다."""
        self.items += items
        self.evidence += evidence

    def count_saturated_section(self) -> None:
        """항목이 설정 상한까지 찬 섹션 하나를 셉니다."""
        self.saturated_sections += 1

    def count_dropped(self, unknown: int, duplicated: int, overflowed: int) -> None:
        """섹션 하나가 버린 근거를 사유별로 더합니다."""
        self.dropped_unknown += unknown
        self.dropped_duplicated += duplicated
        self.dropped_overflowed += overflowed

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
        try:
            self._emit()
        except Exception as exc:  # noqa: BLE001 — 계측이 본 기능을 끊으면 안 됩니다.
            logger.debug("실행 지표를 남기지 못했습니다: %s", exc)

    def as_metadata(self) -> dict[str, Any]:
        """trace에 실을 형태입니다. 로그와 같은 이름을 씁니다."""
        return {"feature": self.feature, "run_key": self.run_key}

    def _emit(self) -> None:
        # 승인만 받고 사용자가 안 돌아온 턴입니다. 세션이 닫힐 때까지가 대기입니다.
        self.approval_resolved()
        total = time.perf_counter() - self.started
        logger.info(
            "실행 지표: feature=%s run_key=%s first_token_ms=%s total_ms=%d entry_ms=%d %s %s"
            " approval_wait_ms=%d residual_ms=%d prefill_tokens=%d cache_read_tokens=%d"
            " cache_write_tokens=%d reasoning_tokens=%d output_tokens=%d dropped_unknown=%d"
            " dropped_duplicated=%d dropped_overflowed=%d saturated_sections=%d"
            " events=%d tools=%d tool_batches=%d"
            " tool_seq=%s tool_repeats=%d refusals=%d outcome=%s",
            self.feature,
            self.run_key,
            NONE if self.first_output is None else _ms(self.first_output - self.started),
            _ms(total),
            _ms(self.entry or 0.0),
            self._stage_fields(),
            self._ttft_fields(),
            _ms(self.approval_wait),
            _ms(total - (self.entry or 0.0) - sum(self.stages.values()) - self.approval_wait),
            self.prefill_tokens,
            self.cache_read_tokens,
            self.cache_write_tokens,
            self.reasoning_tokens,
            self.output_tokens,
            self.dropped_unknown,
            self.dropped_duplicated,
            self.dropped_overflowed,
            self.saturated_sections,
            self.events,
            self.tools,
            self.tool_batches,
            self._sequence(),
            self._repeats(),
            self.refusals,
            self.outcome,
        )
        self._score(total)

    def _sequence(self) -> str:
        """`transcripts.search>notes.read`처럼 냅니다. 길어지면 뒤를 `+N`으로 접습니다."""
        head = self.tool_names[:SEQUENCE_LIMIT]
        rest = len(self.tool_names) - len(head)
        return ">".join([*head, *([f"+{rest}"] if rest else [])])

    def _repeats(self) -> int:
        """같은 도구를 같은 인자로 다시 부른 횟수입니다. 첫 호출은 안 셉니다."""
        return len(self.tool_marks) - len(set(self.tool_marks))

    def _stage_fields(self) -> str:
        """`context_fetch_ms=120 assemble_ms=3 model_ms=1840`처럼 냅니다."""
        return " ".join(
            f"{name}_ms={_ms(seconds)}" for name, seconds in sorted(self.stages.items())
        )

    def _ttft_fields(self) -> str:
        """첫 산출물까지의 층입니다. `entry_ms`와 더하면 `first_token_ms`가 됩니다.

        산출물이 없으면 아무것도 안 냅니다. 0으로 내면 "즉시"로 읽힙니다.

        `ttft_model_ms`는 남은 몫입니다. 모델이 첫 토큰을 내기까지에 더해 노드 사이
        오버헤드가 여기 섞입니다. 그래서 이 값만으로 모델을 탓하지 않습니다.
        """
        if self.first_output is None:
            return ""
        others = sorted((name, _ms(sec)) for name, sec in self.ttft_stages.items() if name != MODEL)
        left = (
            _ms(self.first_output - self.started)
            - _ms(self.entry or 0.0)
            - sum(ms for _, ms in others)
        )
        fields = [f"ttft_{name}_ms={ms}" for name, ms in others]
        fields.append(f"ttft_{MODEL}_ms={left}")
        return " ".join(fields)

    def _score(self, total: float) -> None:
        """분포로 봐야 하는 값은 trace에도 남깁니다. 실패하면 조용히 넘어갑니다.

        실행이 이미 끝난 뒤라 "지금 이 trace"로 붙는 방법은 안 씁니다. 잡아둔 id로
        직접 붙입니다.
        """
        if self.trace_id is None:
            return
        try:
            from langfuse import get_client

            client = get_client()
            for name, value in self._scores(total):
                client.create_score(name=name, value=value, trace_id=self.trace_id)
        except Exception as exc:  # noqa: BLE001 — 계측이 본 기능을 끊으면 안 됩니다.
            logger.debug("실행 지표를 trace에 못 남겼습니다: %s", exc)

    def _scores(self, total: float) -> list[tuple[str, float]]:
        """점수로 남길 것들입니다. 캐시 비율은 추세로 봐야 해서 로그로는 안 보입니다.

        적중과 쓰기를 같이 남깁니다. 되돌리는 기준이 두 비율에 걸려 있습니다
        (`docs/decisions/2026-08-03-responses-api-without-server-state.md`).
        """
        scores = [
            ("total_seconds", total),
            # 사람을 기다린 시간을 뺀 몫입니다. `total_seconds`는 안 건드립니다.
            # 그것을 고치면 이미 쌓인 분포와 비교가 끊깁니다.
            ("busy_seconds", total - self.approval_wait),
            # 호출 수입니다. 이름과 달리 왕복이 아니지만 정의를 안 바꿉니다 —
            # 바꾸면 이미 쌓인 분포와 비교가 끊깁니다. 왕복은 아래 값이 갖습니다.
            ("tool_roundtrips", float(self.tools)),
            ("tool_batches", float(self.tool_batches)),
        ]
        if self.first_output is not None:
            scores.append(("ttft_seconds", self.first_output - self.started))
        if self.output_tokens:
            scores.append(("output_tokens", float(self.output_tokens)))
        if self.prefill_tokens:
            scores.append(("cache_hit_ratio", self.cache_read_tokens / self.prefill_tokens))
            scores.append(("cache_write_ratio", self.cache_write_tokens / self.prefill_tokens))
        if self.items:
            scores.append(("evidence_per_item", self.evidence / self.items))
        if self.saturated_sections:
            scores.append(("saturated_sections", float(self.saturated_sections)))
        dropped = self.dropped_unknown + self.dropped_duplicated + self.dropped_overflowed
        if dropped:
            # 0을 늘 남기면 분포가 "드롭 없음"으로 눌립니다. 사유는 로그가 갖습니다.
            scores.append(("evidence_dropped", float(dropped)))
        return scores


@contextmanager
def measure(feature: str, run_key: str, callbacks: list[Any]) -> Generator[TurnMetrics]:
    """실행 하나를 재는 구간입니다. 끝을 여기가 책임집니다.

    부르는 쪽이 마무리를 들고 있으면 새로 재는 자리가 생길 때 빠뜨립니다. 그 실행은
    지표에도 trace에도 안 남고, 빠뜨렸다는 것을 알려주는 것이 없습니다.

    안에서 기다리는 것이 없어서 `async`가 아닙니다. `async with`를 감싸는 자리에서도
    `with`로 씁니다.
    """
    metrics = TurnMetrics(feature=feature, run_key=run_key)
    try:
        yield metrics
    finally:
        metrics.bind_trace(callbacks)
        metrics.done()


def cache_tokens(details: Any, kind: str) -> int:
    """`input_token_details` 에서 캐시 토큰을 셉니다. **접두사를 무시합니다.**

    langchain-openai 는 `service_tier` 가 `priority` 나 `flex` 면 키에 tier 이름을 붙입니다 —
    `priority_cache_read` · `priority_cache_creation`. live 는 8초 deadline 때문에 `priority`
    를 쓰므로, `cache_read` 를 그대로 찾으면 **언제나 0** 입니다.

    실측에서 정확히 그랬습니다. 캐시가 실제로 걸린 호출의 usage 가 이렇게 왔습니다.

        {'priority_cache_creation': 31, 'priority_cache_read': 1200, 'priority': 34}

    D1 의 `cacheReadTokens: 0` 은 그래서 "안 걸렸다"가 아니라 **읽지 못했다**입니다. 키가
    안 실려서 실제로도 안 걸렸지만, 걸렸더라도 0 으로 보였을 것입니다.

    tier 를 바꾸면 접두사도 바뀌므로 이름으로 찾지 않고 꼬리로 찾습니다.
    """
    if not isinstance(details, Mapping):
        return 0
    return sum(
        _count(value)
        for key, value in details.items()
        if isinstance(key, str) and (key == kind or key.endswith(f"_{kind}"))
    )


def _count(value: Any) -> int:
    """모르는 값은 0으로 셉니다. 계측이 응답을 받은 뒤에 붙어서, 여기서 터지면 그 응답을 버립니다."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _ms(seconds: float) -> int:
    return round(seconds * 1000)
