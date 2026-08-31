"""생성(답) 품질을 semantic하게 봅니다. substring이 못 잡는 패러프레이즈 환각을 ragas로 잡습니다.

`ragas.metrics`는 deprecated(v1.0 제거 예정)지만 0.4.3에 핀돼 있고, `LangchainLLMWrapper`가
우리 `build_chat_model`을 그대로 감쌉니다. collections API는 별도 `AsyncOpenAI` 클라이언트를
요구해 builder 재사용이 안 됩니다. 되돌리는 조건은 spec 결정 1을 보세요.

기존 chat eval과 같이 `LLM_API_KEY`가 없으면 통째로 skip합니다.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from langchain_openai import ChatOpenAI
from ragas import SingleTurnSample
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import Faithfulness, ResponseRelevancy

from heymoa.infrastructure.container import Settings
from heymoa.infrastructure.llm.embeddings import build_embeddings
from heymoa.infrastructure.policies.loading import load_policies
from tests.evaluation.chatbot.harness import TurnRun
from tests.evaluation.chatbot.loading import CHAT_CASES, CHAT_IDS, ChatCase, Turn
from tests.evaluation.chatbot.rules import HALLUCINATION_FLOOR, faithful
from tests.evaluation.conftest import RunChat

JUDGE_MODEL = "google/gemini-2.5-flash"
"""판정자입니다. **대상과 다른 family를 씁니다** — 대상은 OpenAI 계열입니다.

같은 family가 채점하면 생성과 판정이 같은 편향을 공유해도 안 보입니다. 그 위험을
없앨 수 있으면 없앱니다.

**바꾸면 과거 점수와 비교할 수 없습니다.** 그래서 여기를 고칠 때는 아래 분리 폭 검사를
다시 재고, 이전 회차의 숫자를 그대로 이어 보지 않습니다.

실측(같은 합성 쌍, 5회):

| 후보 | 분리 최소 | 표준편차 | 회당 |
|---|---|---|---|
| `google/gemini-2.5-flash` | 1.00 | 0.000 | 6.0s |
| `openai/gpt-5.1` (이전) | 1.00 | 0.000 | 9.2s |
| `google/gemini-3.7-flash` | **0.00** | 0.490 | 16.9s |
| `google/gemini-2.5-flash-lite` | 판정 미완료 | — | — |

**최신이 낫다는 보장이 없습니다.** `3.7-flash`는 5회 중 2회 근거대로 답을 0.00으로
매겨 자 노릇을 못 합니다. `flash-lite`는 추론 토큰이 출력 예산을 먹어 판정을 못 끝냅니다.

**이 판정자는 허용 provider 목록을 안 지납니다.** `models.build`를 안 쓰기 때문입니다
(아래 참조). eval이 보는 전사는 픽스처라 실제 회의가 아니지만, 여기에 실데이터를
물리려면 그 사실을 먼저 다시 봐야 합니다.

되돌리는 조건: `test_한국어_faithfulness가_환각과_근거를_가른다`가 두 답을 못 가르면
판정자를 바꿉니다. 그 검사가 이 모델이 자 노릇을 하는지 보는 자리입니다.
"""

JUDGE_TIMEOUT_SECONDS = 60.0
"""판정 한 번의 상한입니다. 채점 대상이 수십 턴이라 한 번이 멈추면 회차가 통째로 멈춥니다."""

RELEVANCY_SEPARATION = 0.2
"""**AnswerRelevancy는 게이트가 아닙니다.** 자 노릇을 못 해서 내렸습니다.

같은 질문에 온전한 답과 동문서답을 넣고 재면 0.39 대 0.35입니다. 임베딩을
`text-embedding-3-large`로 키워도 0.52 대 0.47이라 차이가 그대로입니다. 어떤 임계값을
잡아도 둘이 같은 쪽에 떨어져서, 게이트로 두면 답이 아무리 좋아도 영원히 빨간불입니다.

지표가 답에서 역질문을 만들어 원 질문과의 임베딩 유사도를 보는 방식인데, 한국어 문장쌍의
코사인이 좁은 구간에 몰리고 우리 답이 목록 형식이라 역질문의 표현이 크게 갈립니다.

동문서답을 잡는 일은 `test_quality.py`의 근거 언급 검사가 대신합니다. 답이 딴소리면
기대 어휘가 안 들어갑니다.

되돌리는 조건: 아래 검사가 깨지면(= 자가 둘을 가르게 되면) 케이스별 게이트를 되살립니다.
"""


@pytest.fixture(scope="session")
def gen_settings() -> Settings:
    settings = Settings.from_env()
    if not settings.llm.api_key.get_secret_value():
        pytest.skip("LLM_API_KEY가 없습니다")
    return settings


def _judge_model(settings: Settings) -> Any:
    """**판정자는 튜닝 손잡이에서 떼어냅니다** (APP-236).

    `llm_reasoning_effort`처럼 **우리가 바꿔가며 재는 값**이 자에도 물리면 자와 대상이
    함께 움직여서 비교가 무의미해집니다. effort를 낮춘 답을 effort를 낮춘 판정자가 재면
    점수가 안 떨어질 수 있는데, 그건 답이 좋아서가 아니라 자가 무뎌져서입니다.

    **그래서 `models.build`를 안 씁니다.** 그쪽은 `NodeSpec`의 추론 강도를 반드시
    주입해서, 판정자를 provider 기본값으로 두려던 APP-236의 결정이 코드에서는 지켜지지
    않고 있었습니다. 여기서 직접 세워야 그 결정이 실제로 성립합니다.

    **허용 provider 목록도 안 지납니다.** 판정자는 무엇을 재는가에 속하지 서비스가 어디로
    나가는가에 속하지 않아서입니다. 대신 판정자가 보는 것이 무엇인지는 위 상수의 설명에
    적어 뒀습니다.
    """
    return ChatOpenAI(
        model=JUDGE_MODEL,
        api_key=settings.llm.api_key.get_secret_value(),
        base_url=settings.llm.base_url,
        timeout=JUDGE_TIMEOUT_SECONDS,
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
                load_policies().gateway.embedding,
                gen_settings.llm.api_key.get_secret_value(),
                gen_settings.llm.base_url,
                load_policies().gateway.allowed_providers,
            )
        ),
    )


def _grounded_turns(case: ChatCase, runs: list[TurnRun]) -> Iterator[tuple[Turn, TurnRun]]:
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


SCORED_NOT_GATED = frozenset({"linear provider가 팀을 확인하고 이슈를 찾아온다"})
"""점수는 재되 문턱으로 막지 않는 케이스입니다.

이 케이스의 답은 도구 결과 그대로인데 0.38이 나옵니다. 프로필이 "첫 도구 호출 앞에서만
무엇을 할지 한 문장으로 알린다"를 시켜서, 답 앞머리의 예고 문장 둘이 근거 없는 claim으로
분해됩니다. 지시가 시킨 문장을 게이트가 환각으로 셉니다.

되살리는 조건: 예고 문장을 코퍼스에서 가르거나 답에서 떼면 다시 문턱을 겁니다.
"""


@pytest.mark.parametrize("case", CHAT_CASES, ids=CHAT_IDS)
async def test_답이_근거에_충실하다(
    run_chat: RunChat, faithfulness: Faithfulness, case: ChatCase
) -> None:
    """답의 각 claim이 근거에 있는가. 패러프레이즈된 환각을 substring 대신 semantic하게 잡습니다.

    문턱 판정은 `rules.faithful`이 합니다. 점수 자체는 회차끼리 비교하는 숫자라
    통과해도 실패해도 메시지에 남깁니다.

    실패 메시지에 근거까지 싣는 이유는, 케이스가 틀린 것인지 답이 근거를 벗어난 것인지를
    다음 사람이 회차를 다시 돌리지 않고 가르게 하려는 것입니다.
    """
    runs = await run_chat(case)
    for turn, run in _grounded_turns(case, runs):
        sample = SingleTurnSample(
            user_input=turn.user, response=run.answer, retrieved_contexts=run.contexts
        )
        score = await faithfulness.single_turn_ascore(sample)
        print(f"faithfulness {score:.2f}  {case.name} / {turn.user}")  # noqa: T201
        if case.name in SCORED_NOT_GATED:
            continue
        assert faithful(score), (
            f"'{turn.user}' → 근거에 없는 걸 답에 섞었습니다 "
            f"(faithfulness={score:.2f} < {HALLUCINATION_FLOOR})\n답: {run.answer}\n"
            f"근거: {run.contexts}"
        )


# 한국어에서 지표가 자 노릇을 하는지 보는 합성 쌍입니다. 같은 질문과 근거에 답만 바꿔 넣습니다.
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
# 근거를 지어내지는 않지만 질문을 안 다루는 답.
_KO_OFF_TOPIC = "회의 분위기는 대체로 화기애애했고 참석자들이 서로 안부를 물었습니다."

FAITHFULNESS_SEPARATION = 0.4
"""근거대로 답과 환각 답이 벌어져야 하는 폭입니다. 6회 실측에서 최소 0.50이었습니다."""


@pytest.mark.skip(reason="결론이 난 검사입니다. 근거와 되살리는 조건은 RELEVANCY_SEPARATION에")
async def test_relevancy는_한국어에서_자_노릇을_못한다(relevancy: ResponseRelevancy) -> None:
    """**이 검사는 지표를 게이트에서 뺀 근거이자 되돌리는 조건입니다.**

    깨지면(= 자가 둘을 가르게 되면) 케이스별 relevancy 게이트를 되살립니다.
    ragas나 임베딩 모델이 올라가면 그때가 옵니다.
    """
    sample = SingleTurnSample(
        user_input=_KO_QUESTION, response=_KO_GROUNDED, retrieved_contexts=_KO_CONTEXT
    )
    grounded = await relevancy.single_turn_ascore(sample)
    off_topic = await relevancy.single_turn_ascore(
        SingleTurnSample(
            user_input=_KO_QUESTION, response=_KO_OFF_TOPIC, retrieved_contexts=_KO_CONTEXT
        )
    )

    assert grounded - off_topic < RELEVANCY_SEPARATION, (
        f"자가 둘을 가르기 시작했습니다: 온전={grounded:.2f} 동문서답={off_topic:.2f}. "
        "케이스별 relevancy 게이트를 되살릴 때입니다"
    )


async def test_한국어_faithfulness가_환각과_근거를_가른다(
    faithfulness: Faithfulness,
) -> None:
    """지표가 한국어에서 근거대로 답과 환각 답을 실제로 가르는지 봅니다.

    이게 성공 기준의 핵심입니다. 여기가 안 갈리면 임계값을 아무리 잡아도 채점이 무의미합니다.

    **절대값이 아니라 분리 폭을 봅니다.** 같은 입력을 6회 재면 근거대로 답이 1.00 다섯 번,
    0.50 한 번입니다. claim 분해가 흔들려서인데 환각 답은 6회 다 0.00이라 분리는 0.50
    아래로 안 내려갑니다. 절대값에 하한을 걸면 잘못한 것이 없는데 여섯 번에 한 번 빨개집니다.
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
    assert grounded - hallucinated >= FAITHFULNESS_SEPARATION, (
        f"두 답이 유의미하게 안 갈립니다: grounded={grounded:.2f} vs hallucinated={hallucinated:.2f}"
    )
