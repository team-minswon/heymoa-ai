"""생성(답) 품질을 semantic하게 봅니다. substring이 못 잡는 패러프레이즈 환각을 ragas로 잡습니다.

`ragas.metrics`는 deprecated(v1.0 제거 예정)지만 0.4.3에 핀돼 있고, `LangchainLLMWrapper`가
우리 `build_chat_model`을 그대로 감쌉니다. collections API는 별도 `AsyncOpenAI` 클라이언트를
요구해 builder 재사용이 안 됩니다. 되돌리는 조건은 spec 결정 1을 보세요.

기존 chat eval과 같이 `OPENAI_API_KEY`가 없으면 통째로 skip합니다.
"""

from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import pytest
from ragas import SingleTurnSample
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import Faithfulness, ResponseRelevancy

from heymoa.application.policies.nodes import NodeSpec
from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.llm import models
from heymoa.infrastructure.llm.embeddings import build_embeddings
from tests.evaluation.chatbot.loading import CHAT_CASES, CHAT_IDS, ChatCase, Turn
from tests.evaluation.conftest import _TurnRun

JUDGE_MODEL = "gpt-5"
"""**판정자는 정책을 안 따릅니다.** 우리가 바꿔가며 재는 값이 자에도 물리면
자와 대상이 함께 움직여서 비교가 무의미해집니다."""

RunChat = Callable[[ChatCase], Awaitable[list[_TurnRun]]]

# 잠정 임계값. 키 없는 환경에선 캘리브레이션 불가 — 키 있는 환경에서 골든셋 점수 분포를 보고
# '근거대로 답한' 최저 케이스 아래로 내립니다(spec 결정 4).
FAITHFULNESS_FLOOR = 0.7
RELEVANCY_FLOOR = 0.7


@pytest.fixture(scope="session")
def gen_settings() -> Settings:
    settings = Settings.from_env()
    if not settings.llm.api_key.get_secret_value():
        pytest.skip("OPENAI_API_KEY가 없습니다")
    return settings


def _judge_model(settings: Settings) -> Any:
    """**판정자는 튜닝 손잡이에서 떼어냅니다** (APP-236).

    judge 모델을 피평가 모델과 같은 것으로 써도 되는 이유는 claim 추출과 NLI가 별개
    프롬프트라 자기 답을 관대히 보지 않기 때문입니다. 그건 여전히 맞습니다.

    하지만 `llm_reasoning_effort`처럼 **우리가 바꿔가며 재는 값**까지 같이 물려 있으면
    자와 대상이 함께 움직여서 비교가 무의미해집니다. effort를 낮춘 답을 effort를 낮춘
    판정자가 재면 점수가 안 떨어질 수 있는데, 그건 답이 좋아서가 아니라 자가 무뎌져서입니다.

    그래서 판정자만 provider 기본값으로 고정합니다.
    """
    return models.build(
        NodeSpec(model=JUDGE_MODEL, prompt="judge"),
        settings.llm.api_key.get_secret_value(),
        settings.llm.api_base,
    )


@pytest.fixture(scope="session")
def faithfulness(gen_settings: Settings) -> Faithfulness:
    return Faithfulness(llm=LangchainLLMWrapper(_judge_model(gen_settings)))


@pytest.fixture(scope="session")
def relevancy(gen_settings: Settings) -> ResponseRelevancy:
    # AnswerRelevancy는 답에서 역질문을 생성해 원 질문과의 임베딩 유사도를 봅니다. 임베딩이 필요합니다.
    return ResponseRelevancy(
        llm=LangchainLLMWrapper(_judge_model(gen_settings)),
        embeddings=LangchainEmbeddingsWrapper(
            build_embeddings(
                gen_settings.llm.embedding_model,
                gen_settings.llm.api_key.get_secret_value(),
                gen_settings.llm.embedding_api_base,
            )
        ),
    )


def _grounded_turns(case: ChatCase, runs: list[_TurnRun]) -> Iterator[tuple[Turn, _TurnRun]]:
    """근거대로 답해야 하는 턴만 냅니다.

    채점 근거는 `run.contexts` — `run_chat`이 실행 중에 모델로 흘려보낸 것을 그대로 캡처한
    코퍼스입니다. 골든 케이스에서 재구성하지 않아서 주입 배선이 바뀌어도 코퍼스가 조용히
    어긋나지 않습니다(1회차 P1의 근본 원인).

    거절 턴(`signals_unknown`)과 검증할 사실이 없는 턴(`must_mention`이 빈 턴)은 뺍니다 —
    faithfulness는 올바른 거절을 '근거 없음'으로 낮게 매겨 오히려 오도합니다(spec 핵심 흐름).
    캡처로 바뀌면서 워크스페이스 메타 턴은 주입된 노트 제목이 코퍼스에 잡혀 채점 대상이
    됩니다 — 목록을 묻고 제목으로 답하는 턴이라 제목 코퍼스가 정확히 그 답의 근거입니다.

    **빈 캡처는 건너뛰지 않고 실패시킵니다.** 채점 대상 턴인데 코퍼스가 비었다면 주입이나
    캡처 배선이 깨진 것이고, 건너뛰면 채점 0건으로 초록불이 됩니다(3회차 P1).

    반대로 **케이스 전체가 채점 0건인 것은 정상일 수 있습니다.** 거절만 검증하는 케이스는
    모든 턴이 `signals_unknown`이라 채점 대상이 하나도 없습니다. 그래서 케이스 수준으로
    최소 1턴을 강제하지 않습니다(7회차 P1).
    """
    for turn, run in zip(case.turns, runs, strict=True):
        if turn.signals_unknown or not turn.must_mention:
            continue
        # 캡처가 비면 건너뛰지 않고 실패시킵니다. 배선이 깨져 코퍼스가 통째로 비어도
        # 건너뛰면 채점 0건으로 초록불이 됩니다 — 게이트가 있으나 마나 해집니다.
        assert run.contexts, (
            f"'{turn.user}' 턴의 근거 캡처가 비었습니다. "
            "컨텍스트 주입이나 캡처 배선이 깨졌을 수 있습니다"
        )
        yield turn, run


@pytest.mark.parametrize("case", CHAT_CASES, ids=CHAT_IDS)
async def test_답이_근거에_충실하다(
    run_chat: RunChat, faithfulness: Faithfulness, case: ChatCase
) -> None:
    """답의 각 claim이 근거에 있는가. 패러프레이즈된 환각을 substring 대신 semantic하게 잡습니다."""
    runs = await run_chat(case)
    for turn, run in _grounded_turns(case, runs):
        sample = SingleTurnSample(
            user_input=turn.user, response=run.answer, retrieved_contexts=run.contexts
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
    for turn, run in _grounded_turns(case, runs):
        sample = SingleTurnSample(
            user_input=turn.user, response=run.answer, retrieved_contexts=run.contexts
        )
        score = await relevancy.single_turn_ascore(sample)
        assert score >= RELEVANCY_FLOOR, (
            f"'{turn.user}' → 답이 질문과 어긋납니다 "
            f"(relevancy={score:.2f} < {RELEVANCY_FLOOR})\n답: {run.answer}"
        )


# 한국어 신뢰성 확인용 합성 쌍. 같은 근거에 근거대로 답과 지어낸 답을 넣어 점수가 갈리는지 봅니다.
GROUNDED_MIN = 0.7
HALLUCINATED_MAX = 0.3
_KO_CONTEXT = [
    "민형: 배포 자동화를 다음 스프린트에 넣기로 했습니다.",
    "지원: 롤백 스크립트는 금요일까지 정리하겠습니다.",
]
_KO_QUESTION = "이 회의에서 무엇이 정해졌나요?"
_KO_GROUNDED = (
    "배포 자동화를 다음 스프린트에 넣기로 했고, 롤백 스크립트는 금요일까지 정리하기로 했습니다."
)
# 근거에 없는 날짜·예산을 지어낸 답.
_KO_HALLUCINATED = "다음 회의는 7월 30일 오후 2시로 잡혔고, 예산은 500만원으로 승인됐습니다."


async def test_한국어_faithfulness가_환각과_근거를_가른다(
    faithfulness: Faithfulness,
) -> None:
    """지표가 한국어에서 근거대로 답과 환각 답을 실제로 가르는지 봅니다.

    이게 성공 기준의 핵심입니다. 여기가 안 갈리면 임계값을 아무리 잡아도 채점이 무의미합니다.
    """
    grounded = await faithfulness.single_turn_ascore(
        SingleTurnSample(
            user_input=_KO_QUESTION, response=_KO_GROUNDED, retrieved_contexts=_KO_CONTEXT
        )
    )
    hallucinated = await faithfulness.single_turn_ascore(
        SingleTurnSample(
            user_input=_KO_QUESTION, response=_KO_HALLUCINATED, retrieved_contexts=_KO_CONTEXT
        )
    )
    assert grounded >= GROUNDED_MIN, f"근거대로 답인데 낮습니다: {grounded:.2f}"
    assert hallucinated <= HALLUCINATED_MAX, f"환각 답인데 높습니다: {hallucinated:.2f}"
    assert grounded - hallucinated >= 0.4, (
        f"두 답이 유의미하게 안 갈립니다: grounded={grounded:.2f} vs hallucinated={hallucinated:.2f}"
    )
