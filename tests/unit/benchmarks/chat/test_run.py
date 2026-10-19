"""제품 채팅 경로가 카세트를 지나는지 봅니다. 분석 왕복과 같은 모양입니다.

손으로 만든 게이트웨이 응답이라 모델 답은 비고, 여기서 보는 것은 나가는 경로와 사용량입니다.
"""

import logging
from dataclasses import asdict, replace
from pathlib import Path

import httpx
import pytest

from benchmarks.budget.ledger import Role
from benchmarks.budget.meter import Meter
from benchmarks.cassette.registry import CassetteRegistry
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.cassette.transport import build_cassette_transport
from benchmarks.chat.cases import load_cases
from benchmarks.chat.checks import check_case
from benchmarks.chat.expectations import build_expectation
from benchmarks.chat.run import TurnRun, _case_turn, _ToolTrace, run_case
from benchmarks.chat.runtime.metrics import METRIC_LOGGER
from benchmarks.grading.rule_checks import Verdict
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from heymoa.application.dto.turn_events import ToolStarted
from heymoa.infrastructure.llm.prompts import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import SseGateway, StructuredGateway

CASE = load_cases(DATASETS / "samples" / "chatbot-golden-11")["note-refuses-absent"]
POLICIES = load_policies()


async def _run_chat(
    mode: Mode, cassette: FileCassette, inner: httpx.AsyncBaseTransport | None, meter: Meter
) -> list[TurnRun]:
    client = httpx.AsyncClient(
        transport=build_cassette_transport(mode, cassette, inner, meter=meter)
    )
    models = CassetteRegistry(
        "benchmark",
        "http://gateway.benchmark/v1",
        timeout_seconds=5.0,
        providers=("openai",),
        client=client,
    )
    try:
        return await run_case(
            CASE,
            policies=POLICIES,
            models=models,
            prompts=StaticPrompts(POLICIES.prompt_fallbacks),
            settings=load_settings(DEFAULT_SETTINGS).chat,
        )
    finally:
        await client.aclose()


async def test_채팅이_게이트웨이로_나간다(tmp_path: Path) -> None:
    gateway = SseGateway()
    await _run_chat(Mode.RECORD, FileCassette(tmp_path), gateway, Meter("chat", 1, budget=None))
    assert gateway.calls > 0


async def test_채팅_재생은_게이트웨이로_안_나간다(tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _run_chat(Mode.RECORD, cassette, SseGateway(), Meter("chat", 1, budget=None))
    gateway = SseGateway()
    await _run_chat(Mode.REPLAY, cassette, gateway, Meter("chat", 1, budget=None))
    assert gateway.calls == 0


async def test_채팅_녹음이_제품_토큰을_센다(tmp_path: Path) -> None:
    meter = Meter("chat", 1, budget=None)
    await _run_chat(Mode.RECORD, FileCassette(tmp_path), SseGateway(), meter)
    assert meter.tallies[Role.PRODUCT].input_tokens > 0


async def test_턴마다_결과를_낸다(tmp_path: Path) -> None:
    runs = await _run_chat(
        Mode.RECORD, FileCassette(tmp_path), SseGateway(), Meter("chat", 1, budget=None)
    )
    assert len(runs) == len(CASE.turns)


async def test_채팅_실행이_끝나면_지표_로거_레벨을_되돌린다(tmp_path: Path) -> None:
    logger = logging.getLogger(METRIC_LOGGER)
    before = logger.level
    await _run_chat(
        Mode.RECORD, FileCassette(tmp_path), SseGateway(), Meter("chat", 1, budget=None)
    )
    assert logger.level == before


CITED = "맡기로 했습니다[N1]."


async def test_턴_기록에_표식_있는_전문이_실린다(tmp_path: Path) -> None:
    """화면 답은 표식을 걷었으므로, 주장 판정이 인용을 보려면 checkpoint 의 전문이 따로 필요합니다."""
    runs = await _run_chat(
        Mode.RECORD, FileCassette(tmp_path), StructuredGateway(CITED), Meter("chat", 1, budget=None)
    )
    assert "[N1]" in runs[0].cited_answer


async def test_턴_기록의_화면_답에는_표식이_없다(tmp_path: Path) -> None:
    runs = await _run_chat(
        Mode.RECORD, FileCassette(tmp_path), StructuredGateway(CITED), Meter("chat", 1, budget=None)
    )
    assert "[N1]" not in runs[0].answer


def _traced(args: dict[str, object], tool: str = "project.knowledge_read") -> list[str]:
    started = ToolStarted(tool_call_id="k1", tool=tool, args=args)
    return _ToolTrace.from_events([started]).names  # noqa: SLF001 — 기록 이름이 기대와 맞닿는 자리입니다


def test_승인_지식_읽기는_항목_번호가_있으면_상세로_기록한다() -> None:
    """데이터셋 기대는 목록과 상세를 갈라 적습니다(`list-due` 는 목록을 기대하고 상세를 막습니다)."""
    assert _traced({"item": "K1"}) == ["project.knowledge_detail"]


def test_승인_지식_읽기는_항목_번호가_없으면_목록으로_기록한다() -> None:
    assert _traced({"project": "P1"}) == ["project.knowledge_list"]


@pytest.mark.parametrize(
    ("tool", "expected"),
    [
        ("workspace.project_knowledge", "project.knowledge_list"),
        ("workspace.project_item", "project.knowledge_detail"),
    ],
)
@pytest.mark.parametrize("forbidden", [False, True])
def test_새_승인_조회도_기존_필수와_금지_호출로_채점한다(
    tool: str, expected: str, forbidden: bool
) -> None:
    trace = _ToolTrace.from_events(
        [ToolStarted(tool_call_id="k1", tool=tool, args={"project": "P1", "item": "K1"})]
    )
    run = TurnRun("답", trace.names, [], None, [], trace.args)
    expect = (
        {"tool_counts": {expected: {"exact": 0}}} if forbidden else {"ordered_tools": [expected]}
    )
    verdict = check_case({"turns": [asdict(run)]}, build_expectation({"turn": 1, **expect}))

    assert verdict.verdict is (Verdict.VIOLATION if forbidden else Verdict.SATISFIED)


def test_회의_요약은_옛_회의록_읽기로_기록한다() -> None:
    assert _traced({"note": "N1"}, "meeting.summary") == ["notes.read"]


def test_회의_안으로_좁힌_전사_검색은_옛_회의록_읽기로_기록한다() -> None:
    """범위 회의 안을 찾은 것을 워크스페이스 검색으로 기록하면 `forbid: transcripts.search` 가 잘못 걸립니다."""
    assert _traced({"queries": ["제출"], "notes": ["N1"]}, "transcripts.search") == ["notes.read"]


def test_좁히지_않은_전사_검색은_그대로_기록한다() -> None:
    assert _traced({"queries": ["제출"]}, "transcripts.search") == ["transcripts.search"]


def test_실험_조건의_노트_상태가_범위_회의마다_실린다() -> None:
    """같은 질문을 회의 중·검토 가능 상황으로 다시 재는 조건입니다(APP-928). 범위 회의 전부에 붙습니다."""
    turn = _case_turn(replace(CASE, note_state="meeting"), "질문")

    assert [(each.meeting_status, each.analysis_flow_status) for each in turn.note_states] == [
        ("IN_PROGRESS", "DIARIZING")
    ] * len(turn.note_ids)


def test_노트_상태_조건이_없으면_상태_없이_돈다() -> None:
    assert _case_turn(CASE, "질문").note_states == ()


async def test_모델이_받은_근거가_턴_기록에_모인다(tmp_path: Path) -> None:
    """근거 기록 콜백은 제품 runner 를 거치지 않고 케이스 동안의 모든 실행에 붙습니다."""
    runs = await _run_chat(
        Mode.RECORD, FileCassette(tmp_path), SseGateway(), Meter("chat", 1, budget=None)
    )
    assert runs[0].contexts
