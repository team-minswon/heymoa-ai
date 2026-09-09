"""`TranscriptAnalyzer` 구현. 그래프를 기동 때 한 번 컴파일해 두고 요청마다 돌립니다."""

import logging
from typing import Any

from langchain_core.runnables import RunnableConfig

from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.interfaces.analyzer import TranscriptAnalyzer
from heymoa.application.policies.sections import AnalysisPolicy
from heymoa.domain.entities.analysis import AnalysisResult, SourceCandidate
from heymoa.domain.entities.ledger import CandidateLedger
from heymoa.domain.entities.transcript import Transcript
from heymoa.domain.exceptions import AnalysisFailedError, AnalysisTimeoutError
from heymoa.infrastructure.agent.analysis import build_analysis_graph
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.state import (
    LEDGER,
    SECTIONS,
    TRANSCRIPT,
    AnalysisState,
    Items,
)
from heymoa.infrastructure.agent.analysis.timeouts import is_timeout
from heymoa.infrastructure.llm.prompts import PromptSource
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.observability import ANALYSIS, ERROR, OK, Callbacks, measure
from heymoa.infrastructure.rendering import ledgers, transcripts

__all__ = ["RUN_NAME", "LangGraphAnalyzer"]

logger = logging.getLogger(__name__)

RUN_NAME = "analyze-transcript"
"""동사가 앞에 오고 실행마다 바뀌는 값은 안 넣습니다. 넣으면 이름으로 필터가 안 됩니다."""


class LangGraphAnalyzer(TranscriptAnalyzer):
    def __init__(
        self,
        policy: AnalysisPolicy,
        models: ModelRegistry,
        prompts: PromptSource,
        callbacks: Callbacks = list,
    ) -> None:
        self._policy = policy
        self._callbacks = callbacks
        self._graph = build_analysis_graph(policy, models, prompts)

    async def analyze(
        self, transcript: Transcript, *, ledger: CandidateLedger | None = None, run_key: str
    ) -> AnalysisResult:
        """섹션 하나라도 끝내지 못하면 던집니다. **부분 성공을 내보내지 않습니다.**

        타임아웃과 그 밖을 갈라서 던집니다. server가 재시도할 가치를 그것으로 판단합니다.
        """
        # 전사와 함께 줄 번호 표가 나옵니다. 모델은 번호로 근거를 답하고 노드가 그 표로
        # 세그먼트 id를 되찾습니다.
        rendered = transcripts.markdown(transcript)
        payload: AnalysisState = {TRANSCRIPT: rendered.text}
        # 원장은 검토 대상이라 없으면 그 자리가 통째로 빕니다. 전사만으로 도는 실행과
        # 프롬프트가 정확히 같아집니다.
        candidates: OrdinalTable[SourceCandidate] = OrdinalTable()
        if ledger is not None and ledger.candidates:
            reviewed = ledgers.markdown(ledger)
            payload[LEDGER] = reviewed.text
            candidates = reviewed.candidates
        # 이 실행 전용 콜백입니다. 끝난 뒤 `measure`가 여기서 trace id를 되받습니다.
        callbacks = self._callbacks()
        with measure(ANALYSIS, run_key, callbacks) as metrics:
            context = AnalysisContext(
                run_key=run_key,
                metrics=metrics,
                speaker_state=transcript.speaker_state,
                segments=rendered.segments,
                segment_texts={str(s.segment_id): s.text for s in transcript.segments},
                candidates=candidates,
            )
            try:
                final = await self._graph.ainvoke(
                    payload, config=_config(run_key, callbacks), context=context
                )
                # 검사도 try 안입니다. 밖에 두면 섹션이 비어 실패한 실행이 지표에서
                # `ok`가 됩니다.
                sections = self._complete(final.get(SECTIONS, {}))
            except AnalysisFailedError:
                # 이미 분류된 것입니다. 다시 감싸면 타임아웃이 일반 실패로 내려갑니다.
                metrics.outcome = ERROR
                raise
            except Exception as exc:
                metrics.outcome = ERROR
                failure = AnalysisTimeoutError if is_timeout(exc) else AnalysisFailedError
                raise failure(str(exc) or type(exc).__name__) from exc
            else:
                metrics.outcome = OK
            finally:
                self._log_attempts(context)
        return AnalysisResult(sections=sections)

    def _complete(self, sections: Items) -> Items:
        """정책이 요구한 섹션이 다 있는지 봅니다.

        `ainvoke`가 조용히 덜 돌아오는 경우(reducer 실수, 노드 이름 충돌)를 여기서
        잡습니다. 안 잡으면 빈 섹션이 성공 callback으로 나갑니다.
        """
        expected = {section.key for section in self._policy.sections}
        if missing := expected - sections.keys():
            raise AnalysisFailedError(f"섹션이 비었습니다: {sorted(missing)}")
        return sections

    def _log_attempts(self, context: AnalysisContext) -> None:
        """재시도가 늘고 있다는 것을 여기서만 봅니다. 안 남기면 조용히 예산을 넘깁니다."""
        retried = {key: count for key, count in context.attempts.items() if count > 1}
        if retried:
            logger.warning(
                "재시도한 섹션이 있습니다: run_key=%s %s", context.run_key, sorted(retried.items())
            )


def _config(run_key: str, callbacks: list[Any]) -> RunnableConfig:
    return {
        "run_name": RUN_NAME,
        "metadata": {"feature": ANALYSIS, "run_key": run_key, "langfuse_tags": [ANALYSIS]},
        "callbacks": callbacks,
    }
