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
        """Langfuse에도 남겨 분포를 봅니다. **실패해도 조용히 넘어갑니다.**

        키가 없으면(대부분의 테스트·로컬) 클라이언트가 비활성이라 아무 일도 안 합니다.
        여기서 예외가 새면 관측이 채팅을 죽입니다.
        """
        try:
            from langfuse import get_client

            client = get_client()
            # **활성 trace가 없으면 부르지 않습니다.** 그냥 부르면 SDK가 "No active span"
            # 경고를 stderr로 뱉어서, 키가 없는 환경(테스트·로컬)의 로그가 매 턴 더러워집니다.
            if not client.get_current_trace_id():
                return
            if self.first_output is not None:
                client.score_current_trace(
                    name="ttft_seconds", value=self.first_output - self.started
                )
            client.score_current_trace(name="total_seconds", value=total)
            client.score_current_trace(name="tool_roundtrips", value=float(self.tools))
        except Exception as exc:  # noqa: BLE001 — 관측이 본 기능을 끊으면 안 됩니다.
            logger.debug("턴 지표를 Langfuse에 못 남겼습니다: %s", exc)

    def as_metadata(self) -> dict[str, Any]:
        """trace metadata에 실을 형태입니다. 로그와 같은 사실을 같은 이름으로 냅니다."""
        return {"feature": self.feature, "run_key": self.run_key}
