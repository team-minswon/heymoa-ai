import pytest

from benchmarks.assembly import subjects
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.server.responses import note_id_of
from heymoa.application.interfaces.analyzer import TranscriptAnalyzer
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.infrastructure.llm.registry import ModelRegistry
from tests.paths import DATASETS

SESSIONS = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS).sessions


@pytest.fixture
def registry() -> ModelRegistry:
    """조립이 클라이언트를 만들 수 있게만 합니다. 이 키로 나가는 요청은 없습니다 —
    실험에서는 카세트 레지스트리가 이 자리에 들어와 응답을 디스크에서 읽습니다."""
    return ModelRegistry(
        "benchmark", "http://gateway.benchmark", timeout_seconds=1.0, providers=("openai",)
    )


async def test_레지스트리를_받아_자리가_선다(registry: ModelRegistry) -> None:
    async with subjects(SESSIONS, models=registry) as built:
        assert isinstance(built.classifier, ContextClassifier)


async def test_분석기가_제품_port_를_만족한다(registry: ModelRegistry) -> None:
    async with subjects(SESSIONS, models=registry) as built:
        assert isinstance(built.analyzer, TranscriptAnalyzer)


async def test_스냅숏을_목_서버에서_읽는다(registry: ModelRegistry) -> None:
    async with subjects(SESSIONS, models=registry) as built:
        snapshot = await built.live_runs.load_snapshot(
            note_id_of(SESSIONS[0]), from_sequence=1, to_sequence=2
        )
        assert len(snapshot.batch) == 2


async def test_선별_색인이_스냅숏의_명제를_비춘다(registry: ModelRegistry) -> None:
    async with subjects(SESSIONS, models=registry) as built:
        snapshot = await built.live_runs.load_snapshot(
            note_id_of(SESSIONS[0]), from_sequence=1, to_sequence=2
        )
        assert built.shortlist.mirror(snapshot) is snapshot


async def test_나갈_때_클라이언트를_닫는다(registry: ModelRegistry) -> None:
    async with subjects(SESSIONS, models=registry) as built:
        source = built.live_runs
    with pytest.raises(RuntimeError):
        await source.load_snapshot(note_id_of(SESSIONS[0]), from_sequence=1, to_sequence=1)
