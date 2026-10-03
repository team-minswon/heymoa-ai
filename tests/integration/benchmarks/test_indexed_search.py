"""채팅 실험의 실물 색인 — 실제 Postgres + pgvector.

마이그레이션부터 올리고 운영 색인기로 넣은 뒤 운영 조립의 검색으로 찾습니다. 임베딩은 가짜입니다.
"""

from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text

from benchmarks.budget.meter import Meter
from benchmarks.cassette.store import FileCassette, Mode
from benchmarks.chat.cases import ChatCase, build_case
from benchmarks.chat.runtime.indexed_search import CaseIndex, open_case_index
from benchmarks.commands.index import IndexReport, fill_index
from benchmarks.experiment.runner import Outcome, run_experiment
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.config.settings import LlmSettings
from heymoa.infrastructure.persistence.search import DIMENSIONS
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.assembly import FakeEmbeddings
from tests.unit.benchmarks.experiment.execution import scenario
from tests.unit.benchmarks.gateway import EmbeddingGateway

_PAYMENT = "0NOTE0000001"
_LUNCH = "0NOTE0000002"


def _case(payment_line: str = "하나: 결제 환불 한도는 50만 원입니다.") -> ChatCase:
    bodies: dict[str, Any] = {
        _PAYMENT: {"title": "결제 회의", "transcript": [payment_line]},
        _LUNCH: {"title": "점심", "transcript": ["지원: 점심은 국수로 하죠."]},
    }
    return build_case(
        {"name": "c", "why": "w", "profile": "workspace", "turns": [], "note_bodies": bodies}
    )


def _truncate(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.begin() as conn:
        if inspect(conn).has_table("transcript_units"):
            conn.execute(text("TRUNCATE transcript_units CASCADE"))
    engine.dispose()


@pytest.fixture
def empty_db(database_url: str) -> Iterator[str]:
    _truncate(database_url)
    yield database_url


@pytest.fixture
def embeddings() -> FakeEmbeddings:
    return FakeEmbeddings()


@pytest.fixture
async def index(empty_db: str, embeddings: FakeEmbeddings) -> AsyncIterator[CaseIndex]:
    async with open_case_index(empty_db, embeddings, load_policies(), 1000) as opened:
        yield opened


async def _top(index: CaseIndex, case: ChatCase, query: str) -> tuple[str, str]:
    search = await index.search_for(case)
    found = await search.find_similar(NoteScopeVo("0WS", (_PAYMENT, _LUNCH)), query, 1)
    return found[0].hit.note_id, found[0].hit.text


async def test_질의에_맞는_회의록이_케이스의_id_로_맨_위에_온다(index: CaseIndex) -> None:
    assert await _top(index, _case(), "결제 한도") == (
        _PAYMENT,
        "하나: 결제 환불 한도는 50만 원입니다.",
    )


async def test_같은_케이스를_다시_열어도_다시_임베딩하지_않는다(
    index: CaseIndex, embeddings: FakeEmbeddings
) -> None:
    await index.search_for(_case())
    await index.search_for(_case())
    assert len(embeddings.batches) == 2


async def test_같은_회의록_id_의_다른_본문은_다른_케이스에_안_섞인다(index: CaseIndex) -> None:
    await index.search_for(_case("하나: 결제 수수료는 3퍼센트입니다."))
    assert await _top(index, _case(), "결제") == (_PAYMENT, "하나: 결제 환불 한도는 50만 원입니다.")


@pytest.fixture
async def indexed_run(empty_db: str, tmp_path: Path) -> Outcome:
    """재생 카세트에 임베딩이 없어 케이스가 색인에서 터지는 실험입니다. 그래도 실험은 끝까지 갑니다."""
    experiment = scenario.experiment(
        workflow="chat",
        dataset="synthetic-chat-scope-cases-26",
        conditions=[{"name": "baseline"}],
        max_cases=1,
        needs_index=True,
    )
    workspace = replace(scenario.workspace(tmp_path), index_database=empty_db)
    return await run_experiment(experiment, workspace, on=scenario.ON, settings=scenario.SETTINGS)


def test_실물_색인으로_돈_실험은_검색_방식을_남긴다(indexed_run: Outcome) -> None:
    assert indexed_run.record.search_double == "real-index-v1:vector+trigram"


def test_실물_색인으로_돈_실험은_조건마다_색인_지문을_남긴다(indexed_run: Outcome) -> None:
    assert indexed_run.record.search_index["baseline"]["fingerprint"]


def test_색인에서_터진_케이스도_한_줄로_남는다(indexed_run: Outcome) -> None:
    assert indexed_run.record.failed == 1


async def _fill(
    empty_db: str, cassette: FileCassette, mode: Mode, gateway: EmbeddingGateway
) -> IndexReport:
    return await fill_index(
        [_case()],
        mode=mode,
        cassette=cassette,
        meter=Meter("index", 0, budget=None),
        database_url=empty_db,
        line_interval_ms=1000,
        llm=LlmSettings(_env_file=None, GATEWAY_BASE_URL="http://gateway.benchmark/v1"),
        gateway=lambda: gateway,
    )


async def test_DB_를_지워도_재생으로_과금_없이_다시_채운다(empty_db: str, tmp_path: Path) -> None:
    cassette = FileCassette(tmp_path)
    await _fill(empty_db, cassette, Mode.RECORD, EmbeddingGateway(DIMENSIONS))
    _truncate(empty_db)
    gateway = EmbeddingGateway(DIMENSIONS)
    report = await _fill(empty_db, cassette, Mode.REPLAY, gateway)
    assert (report.failures, gateway.calls) == ([], 0)


async def test_실물_색인은_운영과_같은_명제_검색을_색인_DB_로_붙인다(index: CaseIndex) -> None:
    """대역 모드처럼 비우면 명제 검색이 「쓸 수 없다」로 답해, 운영에 없는 실패를 잽니다. 빈 색인은 0건입니다."""
    proposals = index.proposals
    assert proposals is not None

    assert await proposals.find_similar(NoteScopeVo("0WS", (_PAYMENT,)), "결제", 5) == []
