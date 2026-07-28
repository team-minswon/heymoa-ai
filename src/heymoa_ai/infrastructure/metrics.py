"""한 실행이 얼마나 걸렸나를 재는 자리 (APP-199).

**남는 지연 수치가 접수→완료 하나뿐이었습니다.** 유저가 실제로 느끼는 것은 완료까지가
아니라 화면에 뭔가 처음 뜨기까지인데, 그 값을 아무 데서도 안 쟀습니다. 그래서 "3분
걸린다"는 제보를 숫자로 확인할 방법이 없었습니다.

내용 품질(`tests/eval`)과 섞지 않습니다. 여기는 **언제**만 봅니다.

관측이 본 기능을 죽이면 안 됩니다. 이 모듈의 어떤 실패도 스트림이나 분석을 끊지
않습니다 — 그래서 Langfuse 전송이 `except Exception`으로 덮여 있습니다.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any

__all__ = ["TurnMetrics"]

logger = logging.getLogger(__name__)

NONE = "없음"
"""**0으로 남기지 않습니다.** 0은 "즉시 응답"으로 읽혀서 분포가 거짓말을 합니다."""


@dataclass(slots=True)
class TurnMetrics:
    """한 턴의 시각을 모읍니다. 시작 시점에 만들고 끝에서 한 줄로 냅니다.

    `feature`는 분석과 채팅을 가르는 값입니다. `run_key`는 로그와 trace를 잇습니다.
    """

    feature: str
    run_key: str
    started: float = field(default_factory=time.perf_counter)
    first_output: float | None = None
    """**내용이 있는 첫 산출물**이 나온 시각입니다.

    채팅은 첫 토큰, 분석은 첫 섹션 완료입니다. `message_start`처럼 LLM을 부르기도 전에
    나가는 것은 세지 않습니다 — 항상 0에 가까워서 아무것도 안 알려줍니다.
    """
    events: int = 0
    tools: int = 0
    outcome: str = "unknown"
    trace_id: str | None = None
    """이 턴이 만든 Langfuse trace입니다. 없으면 점수를 안 남깁니다 (키가 없는 환경)."""

    def bind_trace(self, callbacks: list[Any]) -> None:
        """이 턴이 만든 Langfuse trace를 콜백 핸들러에서 받아둡니다.

        핸들러가 **턴마다 새로 만들어지므로** `last_trace_id`는 이 턴의 것입니다
        (`build_tracing_callback_factory` 참고). 핸들러를 나눠 쓰면 이 값이 남의 턴을
        가리킬 수 있습니다.

        `getattr`로 꺼내는 이유는 콜백이 Langfuse 것이 아닐 수도 있어서입니다. 이 모듈이
        핸들러 타입을 알 필요는 없습니다.
        """
        for callback in callbacks:
            trace_id = getattr(callback, "last_trace_id", None)
            if trace_id:
                self.trace_id = trace_id
                return

    def mark_output(self) -> None:
        """첫 산출물에만 반응합니다. 이후 호출은 무시합니다."""
        if self.first_output is None:
            self.first_output = time.perf_counter()

    def count_event(self) -> None:
        self.events += 1

    def count_tool(self) -> None:
        self.tools += 1

    def done(self, outcome: str) -> None:
        """끝났음을 알리고 한 줄을 냅니다. **성공·실패 양쪽에서 부릅니다** —
        실패한 턴이야말로 얼마나 기다렸는지가 궁금합니다.

        **이 메서드는 절대 예외를 올리지 않습니다.** 호출부가 `finally`라, 여기서 예외가
        새면 관측이 채팅 스트림과 분석을 통째로 죽입니다. 부가 기능이 본 기능을 끌고
        내려가는 구조를 만들지 않습니다.
        """
        try:
            self._emit(outcome)
        except Exception as exc:  # noqa: BLE001 — 관측이 본 기능을 끊으면 안 됩니다.
            logger.debug("턴 지표를 남기지 못했습니다: %s", exc)

    def _emit(self, outcome: str) -> None:
        self.outcome = outcome
        total = time.perf_counter() - self.started
        ttft = NONE if self.first_output is None else f"{self.first_output - self.started:.2f}s"
        logger.info(
            "턴 지표: feature=%s run_key=%s ttft=%s total=%.2fs events=%d tools=%d outcome=%s",
            self.feature,
            self.run_key,
            ttft,
            total,
            self.events,
            self.tools,
            self.outcome,
        )
        self._score(total)

    def _score(self, total: float) -> None:
        """Langfuse trace에도 남겨 분포를 봅니다. **실패해도 조용히 넘어갑니다.**

        `trace_id`가 없으면(키가 없는 로컬·테스트) 아무 일도 안 합니다.
        여기서 예외가 새면 관측이 채팅을 죽입니다.

        **`score_current_trace`를 쓰지 않습니다.** 이 메서드는 턴이 끝난 뒤 `finally`에서
        불리는데, 그 시점엔 그래프 실행이 이미 끝나서 활성 span이 없습니다. 그래서
        SDK가 매 턴 "No active span" 경고를 뱉었고 점수는 하나도 안 붙었습니다.
        turn 중에 잡아둔 `trace_id`로 직접 붙이면 문맥이 필요 없습니다.
        """
        if self.trace_id is None:
            return
        try:
            from langfuse import get_client

            client = get_client()
            if self.first_output is not None:
                client.create_score(
                    name="ttft_seconds",
                    value=self.first_output - self.started,
                    trace_id=self.trace_id,
                )
            client.create_score(name="total_seconds", value=total, trace_id=self.trace_id)
            client.create_score(
                name="tool_roundtrips", value=float(self.tools), trace_id=self.trace_id
            )
        except Exception as exc:  # noqa: BLE001 — 관측이 본 기능을 끊으면 안 됩니다.
            logger.debug("턴 지표를 Langfuse에 못 남겼습니다: %s", exc)

    def as_metadata(self) -> dict[str, Any]:
        """trace metadata에 실을 형태입니다. 로그와 같은 사실을 같은 이름으로 냅니다."""
        return {"feature": self.feature, "run_key": self.run_key}
