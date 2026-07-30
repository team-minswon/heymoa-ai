"""한 실행이 얼마나 걸렸나를 재는 자리.

**남는 지연 수치가 접수→완료 하나뿐이면 아무것도 못 고칩니다.** 유저가 느끼는 것은
완료까지가 아니라 화면에 뭔가 처음 뜨기까지인데, 그 값이 없으면 "3분 걸린다"는 제보를
숫자로 확인할 방법이 없습니다.

`agent-design.md`가 요구하는 내역이 여섯입니다.

```
context_fetch_ms · assemble_ms       조회와 조립
prefill_tokens · cache_read_tokens   프리필 크기와 캐시 적중
first_token_ms · model_ms            모델 구간
```

병목이 모델 호출이라 `first_token_ms`를 `cache_read_tokens`와 붙여 봐야 원인이 갈립니다.
캐시 미스가 많으면 프롬프트 순서가 흔들린 것이고, 적중인데도 느리면 컨텍스트 크기 자체를
줄일 차례입니다.

내용 품질(`tests/eval`)과 섞지 않습니다. 여기는 **언제**와 **얼마나**만 봅니다.

관측이 본 기능을 죽이면 안 됩니다. 이 모듈의 어떤 실패도 스트림이나 분석을 끊지 않습니다.
"""

import logging
import time
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ABORTED",
    "ANALYSIS",
    "ASSEMBLE",
    "CHAT",
    "CONTEXT_FETCH",
    "ERROR",
    "MODEL",
    "OK",
    "TurnMetrics",
    "measure",
]

logger = logging.getLogger(__name__)

CHAT = "chat"
ANALYSIS = "analysis"
"""Langfuse 프로젝트 하나에 둘이 같이 쌓입니다. 이 값으로 갈라 봅니다."""

OK = "ok"
ERROR = "error"
ABORTED = "aborted"
"""**기본값이 `aborted`입니다.** 종료 사건을 못 보고 끝났으면 그게 사실입니다 —
클라이언트가 끊고 간 턴을 `ok`로 세면 이탈률이 지표에서 사라집니다.
"""

CONTEXT_FETCH = "context_fetch"
ASSEMBLE = "assemble"
MODEL = "model"
"""단계 이름이 곧 로그 필드 이름입니다 — `context_fetch`는 `context_fetch_ms`로 나갑니다.

단계를 늘리려면 이름 하나를 더하고 그 구간을 `stage()`로 감쌉니다. 이 파일의 나머지도
호출부도 안 고칩니다.
"""

NONE = "없음"
"""**0으로 남기지 않습니다.** 0은 "즉시"로 읽혀서 분포가 거짓말을 합니다."""


@dataclass(slots=True)
class TurnMetrics:
    """한 실행의 시각과 토큰을 모읍니다. 시작할 때 만들고 끝에서 한 줄로 냅니다.

    실행 하나에 모델 호출이 여러 번입니다(도구 왕복). 그래서 단계 시간과 토큰은
    **누적**이고, 첫 산출물 시각만 처음 것을 지킵니다.
    """

    feature: str
    run_key: str
    """로그와 trace를 잇는 열쇠입니다. 없으면 trace가 익명 실행 더미가 됩니다."""

    started: float = field(default_factory=time.perf_counter)
    first_output: float | None = None
    """**내용이 있는 첫 산출물**이 나온 시각입니다.

    채팅은 첫 토큰, 분석은 첫 섹션 완료입니다. `message_start`처럼 모델을 부르기도 전에
    나가는 것은 세지 않습니다 — 항상 0에 가까워서 아무것도 안 알려줍니다.
    """

    stages: dict[str, float] = field(default_factory=dict)
    """단계 이름 → 누적 초. `stage()`만 여기 씁니다."""

    prefill_tokens: int = 0
    cache_read_tokens: int = 0
    events: int = 0
    tools: int = 0
    outcome: str = ABORTED
    """끝을 본 쪽이 덮어씁니다. 안 덮이면 끊긴 것입니다."""

    trace_id: str | None = None
    """이 실행이 만든 Langfuse trace입니다. 없으면 점수를 안 남깁니다 (키가 없는 환경)."""

    @contextmanager
    def stage(self, name: str) -> Generator[None]:
        """그 구간에 쓴 시간을 누적합니다. **실패한 구간도 셉니다** — 느려서 터진 것인지를
        보려면 그 시간이 필요합니다.
        """
        start = time.perf_counter()
        try:
            yield
        finally:
            self.stages[name] = self.stages.get(name, 0.0) + (time.perf_counter() - start)

    def mark_output(self) -> None:
        """첫 산출물에만 반응합니다. 이후 호출은 무시합니다."""
        if self.first_output is None:
            self.first_output = time.perf_counter()

    def record_usage(self, usage: Mapping[str, Any] | None) -> None:
        """이 호출이 쓴 프리필과 그중 캐시에서 읽은 몫을 더합니다.

        provider마다 안 주는 값이 있어서 없으면 0으로 셉니다.
        """
        if not usage:
            return
        self.prefill_tokens += int(usage.get("input_tokens", 0))
        details = usage.get("input_token_details")
        if isinstance(details, Mapping):
            self.cache_read_tokens += int(details.get("cache_read", 0))

    def count_event(self) -> None:
        self.events += 1

    def count_tool(self) -> None:
        self.tools += 1

    def bind_trace(self, callbacks: list[Any]) -> None:
        """이 실행이 만든 trace를 콜백에서 받아둡니다. 없으면 그냥 넘어갑니다.

        콜백이 trace를 남기는 종류가 아닐 수도 있어서 있으면 쓰고 없으면 안 씁니다.
        """
        for callback in callbacks:
            trace_id = getattr(callback, "last_trace_id", None)
            if trace_id:
                self.trace_id = trace_id
                return

    def done(self) -> None:
        """끝났음을 알리고 한 줄을 냅니다. **성공·실패 양쪽에서 부릅니다** —
        실패한 실행이야말로 얼마나 기다렸는지가 궁금합니다.

        결과를 인자로 안 받습니다. 승인 때문에 실행이 여러 조각으로 나뉘어서, 끝을 본
        조각과 이것을 부르는 자리가 다릅니다. 본 쪽이 `outcome`을 덮어씁니다.

        **이 메서드는 절대 예외를 올리지 않습니다.** 호출부가 `finally`라, 여기서 예외가
        새면 관측이 채팅 스트림과 분석을 통째로 죽입니다. 부가 기능이 본 기능을 끌고
        내려가는 구조를 만들지 않습니다.
        """
        try:
            self._emit()
        except Exception as exc:  # noqa: BLE001 — 관측이 본 기능을 끊으면 안 됩니다.
            logger.debug("실행 지표를 남기지 못했습니다: %s", exc)

    def as_metadata(self) -> dict[str, Any]:
        """trace metadata에 실을 형태입니다. 로그와 같은 사실을 같은 이름으로 냅니다."""
        return {"feature": self.feature, "run_key": self.run_key}

    def _emit(self) -> None:
        total = time.perf_counter() - self.started
        logger.info(
            "실행 지표: feature=%s run_key=%s first_token_ms=%s total_ms=%d %s"
            " prefill_tokens=%d cache_read_tokens=%d events=%d tools=%d outcome=%s",
            self.feature,
            self.run_key,
            NONE if self.first_output is None else _ms(self.first_output - self.started),
            _ms(total),
            self._stage_fields(),
            self.prefill_tokens,
            self.cache_read_tokens,
            self.events,
            self.tools,
            self.outcome,
        )
        self._score(total)

    def _stage_fields(self) -> str:
        """`context_fetch_ms=120 assemble_ms=3 model_ms=1840`처럼 냅니다."""
        return " ".join(
            f"{name}_ms={_ms(seconds)}" for name, seconds in sorted(self.stages.items())
        )

    def _score(self, total: float) -> None:
        """분포로 봐야 하는 값은 trace에도 남깁니다. **실패해도 조용히 넘어갑니다.**

        trace를 못 잡았으면 아무 일도 안 합니다. 실행이 이미 끝난 뒤라 "지금 이 trace"로
        붙이는 방법은 안 씁니다. 잡아둔 id로 직접 붙입니다.
        """
        if self.trace_id is None:
            return
        try:
            from langfuse import get_client

            client = get_client()
            for name, value in self._scores(total):
                client.create_score(name=name, value=value, trace_id=self.trace_id)
        except Exception as exc:  # noqa: BLE001 — 관측이 본 기능을 끊으면 안 됩니다.
            logger.debug("실행 지표를 Langfuse에 못 남겼습니다: %s", exc)

    def _scores(self, total: float) -> list[tuple[str, float]]:
        """점수로 남길 것들입니다. 캐시 적중률을 여기서 내는 이유는 분포로 봐야 하는 값이라
        로그 한 줄로는 추세가 안 보이기 때문입니다."""
        scores = [("total_seconds", total), ("tool_roundtrips", float(self.tools))]
        if self.first_output is not None:
            scores.append(("ttft_seconds", self.first_output - self.started))
        if self.prefill_tokens:
            scores.append(("cache_hit_ratio", self.cache_read_tokens / self.prefill_tokens))
        return scores


@contextmanager
def measure(feature: str, run_key: str, callbacks: list[Any]) -> Generator[TurnMetrics]:
    """실행 하나를 재는 구간입니다. **끝을 여기가 책임집니다.**

    `bind_trace` → `done` 짝을 부르는 쪽이 들고 있으면, 새로 재기 시작하는 자리가
    생길 때 한쪽을 빠뜨립니다. 그러면 그 실행은 지표에도 trace 점수에도 안 남고,
    빠뜨렸다는 사실을 알려주는 것이 아무것도 없습니다.

    `async`가 아닌 이유는 안에서 기다리는 것이 없어서입니다. `async with` 블록을 감싸는
    자리에서도 `with`로 그냥 씁니다.
    """
    metrics = TurnMetrics(feature=feature, run_key=run_key)
    try:
        yield metrics
    finally:
        metrics.bind_trace(callbacks)
        metrics.done()


def _ms(seconds: float) -> int:
    return round(seconds * 1000)
