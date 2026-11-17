"""옮긴 회의 하나를 제품 실시간 분류기로 돌려 명제를 얻고, 제품 회의 요약(SUMMARY 영역)으로 안건을 나눕니다.

조립은 `live` workflow 와 같습니다 — `benchmarks.assembly.subjects` 가 제품 빌더로 분류기(정밀 판정 포함)를
세우고, 배치마다 스냅숏 → 분류 → 답변 규칙(`screen_changes`) → 메모리 원장 적용 순서로 돕니다. 다른 것은
모델 레지스트리 자리에 Codex 구독 대역을 끼운 것뿐입니다. 정밀 판정이 모델이면 운영도 Jev 를 안 부르므로
판정자는 비웁니다. 관계 단계는 돌리지 않습니다.

요약은 `summary_loss` workflow 와 같이 누적 원장을 `meeting_input_from_session` 으로 옮겨 `analyze_meeting` 의
SUMMARY 영역 하나를 돌립니다(`LangGraphMeetingGeneration`).

결과는 `classified/<세션>.json` 에 남겨 다시 돌리지 않습니다. 실패한 배치나 요약이 있으면 남기지 않아
다음 실행이 다시 돌립니다.
"""

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from benchmarks.assembly import Subjects, subjects
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.workflows.meeting import region_row
from benchmarks.live.ledger import ProposalLedger
from benchmarks.meeting.cases import MeetingCase, meeting_input_from_session
from benchmarks.meeting.run import analyze_meeting
from benchmarks.meeting_links.data import EXPERIMENT_HOME
from benchmarks.server.responses import note_id_of
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion
from heymoa.application.services.live.screening import screen_changes
from heymoa.domain.value_objects.proposals.proposal import CloseReason
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import Policies

__all__ = ["CountingRegistry", "classify_session", "classified_path"]

_ATTEMPTS = 2
"""Codex 호출이 한 번 실패해도 배치를 잃지 않게 한 번 더 부릅니다."""


def classified_path(session_id: str) -> Path:
    return EXPERIMENT_HOME / "classified" / f"{session_id.replace('/', '__')}.json"


async def classify_session(
    models: "CountingRegistry", policies: Policies, session: TranscriptSession
) -> dict[str, Any]:
    """캐시가 있으면 읽고, 없으면 분류·요약해 `{"proposals", "sections", "summary", "errors", ...}` 를 씁니다.

    `proposals` 는 `[id, kind, content, [인용 sequence...]]` 이고 철회된 것은 뺍니다. `sections` 는
    `[{"title", "members": [명제 id...]}]`, `summary` 는 SUMMARY 영역 결과 그대로입니다. `uncovered`·`outside` 는
    철회 뺀 명제가 정확히 한 안건에 놓인다는 불변식을 어긴 명제 id 입니다.
    """
    path = classified_path(session.session_id)
    if path.exists():
        return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    started, calls_before = time.monotonic(), models.calls
    ledger = ProposalLedger()
    # 표본 만들기는 호출을 줄이려고 운영(6줄)보다 큰 배치로 돌 수 있습니다. 큰 그림 평가용이라 받아들인 차이입니다
    size = (
        int(os.environ.get("MEETING_LINKS_BATCH_LINES", "0"))
        or load_settings(DEFAULT_SETTINGS).live.batch_lines
    )
    sequences = sorted(line.sequence for line in session.utterances)
    errors: list[str] = []
    async with subjects(
        (session,),
        models=cast(ModelRegistry, models),
        policies=policies,
        proposals=ledger.open_proposals,
    ) as built:
        for start in range(0, len(sequences), size):
            first, last = sequences[start], sequences[min(start + size, len(sequences)) - 1]
            if error := await _run_batch(built, ledger, policies, session, first, last):
                errors.append(error)
    proposals = _proposals(ledger, session)
    summary, error = await _summarize(models, policies, ledger, session)
    if error:
        errors.append(error)
    sections = [
        {"title": s["title"], "members": [m["id"] for m in s["members"]]}
        for s in (summary or {}).get("sections", ())
    ]
    kept = {p[0] for p in proposals}
    placed = [m for s in sections for m in s["members"]]
    result = {
        "session_id": session.session_id,
        "proposals": proposals,
        "sections": sections,
        "summary": summary,
        "uncovered": sorted(kept - set(placed)),
        "outside": sorted({m for m in placed if m not in kept or placed.count(m) > 1}),
        "batches": -(-len(sequences) // size),
        "errors": errors,
        "calls": models.calls - calls_before,
        "seconds": round(time.monotonic() - started, 1),
    }
    if not errors:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


async def _summarize(
    models: "CountingRegistry",
    policies: Policies,
    ledger: ProposalLedger,
    session: TranscriptSession,
) -> tuple[dict[str, Any] | None, str | None]:
    """누적 원장으로 SUMMARY 영역 하나를 돌립니다. 영역 실패는 (None, 사유) 입니다."""
    heads = ledger.proposals(note_id_of(session))
    case = MeetingCase(
        meeting_input_from_session(session, tuple(h.to_meeting_proposal() for h in heads)), None
    )
    outcomes = await analyze_meeting(
        case,
        frozenset({AnalysisRegion.SUMMARY}),
        policies=policies,
        models=cast(ModelRegistry, models),
        prompts=StaticPrompts(policies.prompt_fallbacks),
    )
    row = region_row(outcomes)
    region = row["regions"][AnalysisRegion.SUMMARY.value]
    return region.get("result"), row.get("error")


async def _run_batch(
    built: Subjects,
    ledger: ProposalLedger,
    policies: Policies,
    session: TranscriptSession,
    first: int,
    last: int,
) -> str | None:
    """배치 하나를 원장에 적용합니다. 끝내 실패하면 사유를 돌려주고 다음 배치로 갑니다."""
    note_id = note_id_of(session)
    error = ""
    for attempt in range(_ATTEMPTS):
        try:
            snapshot = await built.live_runs.load_snapshot(
                note_id, from_sequence=first, to_sequence=last
            )
            result = await built.classifier.classify(
                built.shortlist.mirror(snapshot),
                run_key=f"links-{session.session_id}-{first}-{attempt}",
            )
            screened = await screen_changes(snapshot, result, None, policies.live.judge)
            ledger.apply_changes(note_id, screened.result.changes, from_sequence=first)
            return None
        except Exception as caught:  # noqa: BLE001 — 배치 하나를 잃고 다음 배치로 갑니다.
            error = f"{first}~{last}: {type(caught).__name__}: {caught}"
    return error


def _proposals(ledger: ProposalLedger, session: TranscriptSession) -> list[list[Any]]:
    sequence_of = {
        segment_id_of(session.session_id, line.sequence): line.sequence
        for line in session.utterances
    }
    return [
        [
            head.id.to_string(),
            head.kind.value,
            head.content,
            sorted({sequence_of[c.segment_id] for c in head.citations}),
        ]
        for head in ledger.proposals(note_id_of(session))
        if head.close_reason is not CloseReason.RETRACTED
    ]


@dataclass
class CountingRegistry:
    """모델 레지스트리를 감싸 호출 수를 셉니다. 회의 하나가 얼마나 부르는지 보고에 씁니다."""

    inner: Any
    calls: int = 0

    def chat_model(self, spec: object, **kwargs: object) -> Any:
        return _CountingModel(self, self.inner.chat_model(spec, **kwargs))


@dataclass
class _CountingModel:
    registry: CountingRegistry
    inner: Any

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        return _CountingBound(self.registry, self.inner.with_structured_output(schema, **kwargs))


@dataclass
class _CountingBound:
    registry: CountingRegistry
    inner: Any

    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        self.registry.calls += 1
        return await self.inner.ainvoke(messages, config)
