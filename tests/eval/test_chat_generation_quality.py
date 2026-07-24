"""생성(답) 품질을 semantic하게 봅니다. substring이 못 잡는 패러프레이즈 환각을 ragas로 잡습니다.

`ragas.metrics`는 deprecated(v1.0 제거 예정)지만 0.4.3에 핀돼 있고, `LangchainLLMWrapper`가
우리 `build_chat_model`을 그대로 감쌉니다. collections API는 별도 `AsyncOpenAI` 클라이언트를
요구해 builder 재사용이 안 됩니다. 되돌리는 조건은 spec 결정 1을 보세요.

기존 chat eval과 같이 `OPENAI_API_KEY`가 없으면 통째로 skip합니다.
"""

from collections.abc import Awaitable, Callable, Iterator

import pytest
from ragas import SingleTurnSample
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import Faithfulness, ResponseRelevancy

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.llm import build_chat_model, build_embeddings

from .chat_cases import CHAT_CASES, CHAT_IDS, ChatCase, Turn
from .conftest import _TurnRun

RunChat = Callable[[ChatCase], Awaitable[list[_TurnRun]]]

# 잠정 임계값. 키 없는 환경에선 캘리브레이션 불가 — 키 있는 환경에서 골든셋 점수 분포를 보고
# '근거대로 답한' 최저 케이스 아래로 내립니다(spec 결정 4).
FAITHFULNESS_FLOOR = 0.7
RELEVANCY_FLOOR = 0.7


@pytest.fixture(scope="session")
def gen_settings() -> Settings:
    settings = Settings()
    if not settings.openai_api_key.get_secret_value():
        pytest.skip("OPENAI_API_KEY가 없습니다")
    return settings


@pytest.fixture(scope="session")
def faithfulness(gen_settings: Settings) -> Faithfulness:
    # judge 모델은 피평가 모델과 같은 것을 써도 됩니다. claim 추출과 NLI는 별개 프롬프트라
    # 자기 답을 관대히 보지 않습니다.
    return Faithfulness(llm=LangchainLLMWrapper(build_chat_model(gen_settings)))


@pytest.fixture(scope="session")
def relevancy(gen_settings: Settings) -> ResponseRelevancy:
    # AnswerRelevancy는 답에서 역질문을 생성해 원 질문과의 임베딩 유사도를 봅니다. 임베딩이 필요합니다.
    return ResponseRelevancy(
        llm=LangchainLLMWrapper(build_chat_model(gen_settings)),
        embeddings=LangchainEmbeddingsWrapper(build_embeddings(gen_settings)),
    )


def _contexts(case: ChatCase) -> list[str]:
    """답이 근거해야 할 코퍼스입니다. note는 전사 줄, workspace는 검색 hit 본문입니다."""
    if case.profile == "note" and case.note:
        return [str(line) for line in case.note.get("transcript", [])]
    return [str(hit["text"]) for hit in case.search_hits]


def _grounded_turns(
    case: ChatCase, runs: list[_TurnRun]
) -> Iterator[tuple[Turn, _TurnRun]]:
    """근거대로 답해야 하는 턴만 냅니다.

    거절 턴(`signals_unknown`)과 근거 코퍼스가 없는 메타 턴은 뺍니다 — faithfulness는
    올바른 거절을 '근거 없음'으로 낮게 매겨 오히려 오도합니다(spec 핵심 흐름).
    """
    if not _contexts(case):
        return
    for turn, run in zip(case.turns, runs, strict=True):
        if turn.signals_unknown or not turn.must_mention:
            continue
        yield turn, run


@pytest.mark.parametrize("case", CHAT_CASES, ids=CHAT_IDS)
async def test_답이_근거에_충실하다(
    run_chat: RunChat, faithfulness: Faithfulness, case: ChatCase
) -> None:
    """답의 각 claim이 근거에 있는가. 패러프레이즈된 환각을 substring 대신 semantic하게 잡습니다."""
    runs = await run_chat(case)
    contexts = _contexts(case)
    for turn, run in _grounded_turns(case, runs):
        sample = SingleTurnSample(
            user_input=turn.user, response=run.answer, retrieved_contexts=contexts
        )
        score = await faithfulness.single_turn_ascore(sample)
        assert score >= FAITHFULNESS_FLOOR, (
            f"'{turn.user}' → 근거에 없는 걸 답에 섞었습니다 "
            f"(faithfulness={score:.2f} < {FAITHFULNESS_FLOOR})\n답: {run.answer}"
        )


@pytest.mark.parametrize("case", CHAT_CASES, ids=CHAT_IDS)
async def test_답이_질문에_관련된다(
    run_chat: RunChat, relevancy: ResponseRelevancy, case: ChatCase
) -> None:
    """답이 질문을 실제로 다루는가. 근거엔 맞지만 동문서답인 경우를 잡습니다."""
    runs = await run_chat(case)
    contexts = _contexts(case)
    for turn, run in _grounded_turns(case, runs):
        sample = SingleTurnSample(
            user_input=turn.user, response=run.answer, retrieved_contexts=contexts
        )
        score = await relevancy.single_turn_ascore(sample)
        assert score >= RELEVANCY_FLOOR, (
            f"'{turn.user}' → 답이 질문과 어긋납니다 "
            f"(relevancy={score:.2f} < {RELEVANCY_FLOOR})\n답: {run.answer}"
        )
