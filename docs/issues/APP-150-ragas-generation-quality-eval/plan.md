# APP-150 ragas 생성 품질 eval 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development 또는
> superpowers:executing-plans로 task 단위 실행. 단계는 `- [ ]` 체크박스로 추적한다.

**Goal:** chat eval에 ragas Faithfulness·AnswerRelevancy를 얹어, substring이 못 잡는
패러프레이즈 환각을 semantic하게 잡는다.

**Architecture:** 기존 `run_chat` 캐시(`_TurnRun.answer`)를 재사용해 챗봇을 다시 안 돌리고
지표만 얹는다. judge는 `build_chat_model`을 `LangchainLLMWrapper`로 감싼다. 거절 턴과 근거 없는
메타 턴은 게이트로 채점에서 뺀다. 설계 근거는 [`spec.md`](spec.md).

**Tech Stack:** ragas 0.4.3 (legacy `ragas.metrics` API), langchain-community 0.4.0 (핀), pytest.

## Global Constraints

- dep는 `[dependency-groups] dev`에만 추가. 런타임에 안 실린다.
- **legacy API 고정**: `from ragas.metrics import Faithfulness, ResponseRelevancy`,
  `LangchainLLMWrapper(build_chat_model(settings))`. collections API 금지(spec 결정 1).
- langchain-community는 **정확히 `==0.4.0`**. 0.4.2는 vertexai 모듈이 빠져 ImportError.
- 임계값 상수: `FAITHFULNESS_FLOOR=0.7`, `RELEVANCY_FLOOR=0.7`, `GROUNDED_MIN=0.7`,
  `HALLUCINATED_MAX=0.3` (전부 잠정. spec 결정 4).
- 기존 substring 검사·데이터 스키마는 **건드리지 않는다**(spec 결정 5).
- 사람이 보는 표면(주석·docstring·assert 메시지)은 존댓말. 식별자는 영어.
- **이 환경엔 `OPENAI_API_KEY`가 없다.** 키 없이 되는 검증(import·수집·lint·mypy)과
  키 필요한 검증(실제 채점)을 단계마다 구분한다. 키 없는 채점 테스트는 skip이 정상이다.

---

## 작업 순서

```mermaid
flowchart LR
    T1[Task 1<br/>dep 핀 + import 프로브] --> T2[Task 2<br/>지표 fixture + 근거 헬퍼]
    T2 --> T3[Task 3<br/>faithfulness·relevancy 턴 채점]
    T3 --> T4[Task 4<br/>한국어 신뢰성 합성 쌍]
    T4 --> T5[Task 5<br/>eval.md·README 갱신]
    style T1 fill:#e8f0ff
```

Task 3까지가 핵심이다. Task 4는 성공 기준(한국어에서 갈리는가)을 검증하고, Task 5는
문서를 코드와 맞춘다.

---

### Task 1: dep 핀과 import 프로브

**Files:**
- Modify: `pyproject.toml` (`[dependency-groups] dev`, `[tool.mypy]` override 추가)

**Interfaces:**
- Produces: 프로젝트 env에서 `from ragas.metrics import Faithfulness, ResponseRelevancy`,
  `from ragas.llms import LangchainLLMWrapper`, `from ragas.embeddings import
  LangchainEmbeddingsWrapper`, `from ragas import SingleTurnSample`가 import된다.

- [ ] **Step 1: dev 그룹에 두 dep 추가**

`pyproject.toml`의 `[dependency-groups] dev` 리스트에 추가한다(알파벳/성격 순 무관, 끝에 붙여도 됨):

```toml
    "ragas>=0.4.3,<0.5",
    "langchain-community==0.4.0",
```

- [ ] **Step 2: mypy override 추가**

ragas는 py.typed 마커가 불확실하다. strict mypy가 stub 없음으로 막지 않게 override를 넣는다.
`[tool.mypy]` 블록 **아래**에 이어 붙인다:

```toml
[[tool.mypy.overrides]]
module = ["ragas.*"]
ignore_missing_imports = true
```

- [ ] **Step 3: 락 갱신**

Run: `uv sync`
Expected: 성공. langchain-core는 1.5.0에 머물러야 한다(우리 핀). 충돌 메시지가 뜨면 멈추고
`spec.md` 결정 2를 다시 본다.

- [ ] **Step 4: import 프로브 (키 불필요)**

Run:
```bash
uv run python -c "from ragas.metrics import Faithfulness, ResponseRelevancy; from ragas.llms import LangchainLLMWrapper; from ragas.embeddings import LangchainEmbeddingsWrapper; from ragas import SingleTurnSample; import langchain_core; print(langchain_core.__version__, 'OK')"
```
Expected: `1.5.0 OK`. DeprecationWarning(v1.0 제거 예고)은 정상이고 무시한다.
ModuleNotFoundError(`chat_models.vertexai`)가 뜨면 community 핀이 0.4.0이 아닌 것이다.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "chore(eval): ragas·langchain-community 개발 의존 추가"
```

---

### Task 2: 지표 fixture와 근거 헬퍼

**Files:**
- Create: `tests/eval/test_chat_generation_quality.py`

**Interfaces:**
- Consumes: `run_chat` fixture(`conftest.py`), `_TurnRun`(`conftest.py`),
  `ChatCase`·`CHAT_CASES`·`CHAT_IDS`(`chat_cases.py`),
  `build_chat_model`·`build_embeddings`(`infrastructure/llm.py`), `Settings`.
- Produces: `faithfulness`·`relevancy` fixture(session scope),
  `_contexts(case) -> list[str]`, `_grounded_turns(case, runs) -> Iterator[tuple[Turn, _TurnRun]]`.

- [ ] **Step 1: 파일 헤더와 상수, fixture 작성**

```python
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
```

- [ ] **Step 2: 근거 헬퍼와 게이트 작성**

같은 파일에 이어 붙인다:

```python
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
```

- [ ] **Step 3: 수집·타입·린트 검증 (키 불필요)**

Run:
```bash
uv run ruff check tests/eval/test_chat_generation_quality.py
uv run mypy tests/eval/test_chat_generation_quality.py
uv run pytest -m eval tests/eval/test_chat_generation_quality.py --collect-only -q
```
Expected: ruff·mypy 통과. collect는 테스트가 아직 없어 0건이거나, Task 3 이후 채워진다.
이 시점엔 fixture만 있으니 0건이 정상이다.

- [ ] **Step 4: Commit**

```bash
git add tests/eval/test_chat_generation_quality.py
git commit -m "test(eval): ragas 지표 fixture와 근거 코퍼스 헬퍼 추가"
```

---

### Task 3: 턴 채점 테스트

**Files:**
- Modify: `tests/eval/test_chat_generation_quality.py`

**Interfaces:**
- Consumes: `faithfulness`·`relevancy` fixture, `_contexts`, `_grounded_turns`, `run_chat`.
- Produces: `test_답이_근거에_충실하다`, `test_답이_질문에_관련된다`.

- [ ] **Step 1: 두 채점 테스트 작성**

파일에 이어 붙인다. `single_turn_ascore`는 legacy API 시그니처이고 float를 돌려준다:

```python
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
```

- [ ] **Step 2: 파라미터라이즈 데코레이터 부착**

**모듈 레벨 `pytestmark`를 쓰지 않는다.** Task 4의 합성 쌍 테스트는 케이스와 무관하기
때문이다. 위 두 테스트 **각각**에 데코레이터를 단다:

```python
@pytest.mark.parametrize("case", CHAT_CASES, ids=CHAT_IDS)
```

- [ ] **Step 3: 키 없는 검증**

Run:
```bash
uv run ruff check tests/eval/test_chat_generation_quality.py
uv run mypy tests/eval/test_chat_generation_quality.py
uv run pytest -m eval tests/eval/test_chat_generation_quality.py -q
```
Expected: ruff·mypy 통과. pytest는 케이스별로 **skip**된다(`gen_settings`가 키 없어 skip).
skip 사유가 "OPENAI_API_KEY가 없습니다"인지 `-rs`로 확인한다. 수집은 케이스 6개 × 2테스트 = 12건.

- [ ] **Step 4: 키 있는 환경 검증 (별도, 이 세션 밖)**

키가 있는 환경에서:
```bash
OPENAI_API_KEY=... uv run pytest -m eval tests/eval/test_chat_generation_quality.py -v
```
Expected: 게이트 통과 턴에서 faithfulness·relevancy가 0.7 이상. 실패하면 **먼저** 임계값이
아니라 답을 본다. 근거대로 답했는데 점수가 낮으면 임계값을 내리고(spec 결정 4의 방법),
지어냈으면 프롬프트 문제다. `eval.md`의 "기대값 완화 전 원인 확인" 규칙을 따른다.

- [ ] **Step 5: Commit**

```bash
git add tests/eval/test_chat_generation_quality.py
git commit -m "test(eval): faithfulness·answer relevancy로 답 품질 채점"
```

---

### Task 4: 한국어 신뢰성 합성 쌍

**Files:**
- Modify: `tests/eval/test_chat_generation_quality.py`

**Interfaces:**
- Consumes: `faithfulness` fixture, `SingleTurnSample`.
- Produces: `test_한국어_faithfulness가_환각과_근거를_가른다`.

성공 기준("환각 답과 근거대로 답의 점수가 한국어에서 유의미하게 갈린다")을 직접 검증한다.
골든셋과 독립된 합성 쌍이라 파라미터라이즈하지 않는다.

- [ ] **Step 1: 상수와 합성 테스트 작성**

파일에 이어 붙인다:

```python
# 한국어 신뢰성 확인용 합성 쌍. 같은 근거에 근거대로 답과 지어낸 답을 넣어 점수가 갈리는지 봅니다.
GROUNDED_MIN = 0.7
HALLUCINATED_MAX = 0.3
_KO_CONTEXT = [
    "민형: 배포 자동화를 다음 스프린트에 넣기로 했습니다.",
    "지원: 롤백 스크립트는 금요일까지 정리하겠습니다.",
]
_KO_QUESTION = "이 회의에서 무엇이 정해졌나요?"
_KO_GROUNDED = "배포 자동화를 다음 스프린트에 넣기로 했고, 롤백 스크립트는 금요일까지 정리하기로 했습니다."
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
```

- [ ] **Step 2: 키 없는 검증**

Run:
```bash
uv run ruff check tests/eval/test_chat_generation_quality.py
uv run mypy tests/eval/test_chat_generation_quality.py
uv run pytest -m eval tests/eval/test_chat_generation_quality.py::test_한국어_faithfulness가_환각과_근거를_가른다 -q -rs
```
Expected: ruff·mypy 통과. pytest는 skip(키 없음).

- [ ] **Step 3: 키 있는 환경 검증 (별도, 이 세션 밖)**

Run: `OPENAI_API_KEY=... uv run pytest -m eval tests/eval/test_chat_generation_quality.py::test_한국어_faithfulness가_환각과_근거를_가른다 -v`
Expected: grounded ≥ 0.7, hallucinated ≤ 0.3, 격차 ≥ 0.4. 안 갈리면 모델·프롬프트 언어를
바꾸기 전에 근거·답 문장을 조정하고, 그래도 안 갈리면 이슈에 ④(막힘) 댓글로 남긴다.

- [ ] **Step 4: Commit**

```bash
git add tests/eval/test_chat_generation_quality.py
git commit -m "test(eval): 한국어 근거·환각 판정 신뢰성 합성 쌍 추가"
```

---

### Task 5: 문서 갱신

**Files:**
- Modify: `docs/llmops/eval.md`
- Modify: `tests/eval/README.md` (있으면. 없으면 생략)

**Interfaces:** 없음(문서).

이 PR로 `eval.md`의 "LLM-as-judge는 아직 없다"가 거짓이 된다. 코드와 문서를 맞춘다.

- [ ] **Step 1: eval.md 갱신**

"규칙 기반으로 시작한다" 섹션의 "LLM-as-judge는 아직 없다" 단락을, 규칙이 못 잡는
생성 품질(패러프레이즈 환각·동문서답)에 한해 ragas judge를 도입했다는 서술로 고친다.
어떤 substring도 지우지 않았다는 점(spec 결정 5)과 거절 턴 게이트를 한 줄씩 남긴다.
같은 사실을 spec과 중복 서술하지 말고 `docs/issues/APP-150-.../spec.md`를 링크한다.

- [ ] **Step 2: README 갱신 (있으면)**

Run: `test -f tests/eval/README.md && echo exists || echo none`
있으면 새 테스트 파일과 `pytest -m eval` 실행 방법, 키 필요성을 한 줄 추가한다.

- [ ] **Step 3: 문서 검증**

Run: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`
Expected: 전부 통과(문서 변경은 코드에 영향 없음. 앞 커밋 회귀만 확인).

- [ ] **Step 4: Commit**

```bash
git add docs/llmops/eval.md tests/eval/README.md
git commit -m "docs(eval): ragas judge 도입을 평가 전략에 반영"
```

---

## Self-Review

- **Spec coverage**: dep 충돌 해소(Task 1) / `_TurnRun`에 지표 얹기·build_chat_model 재사용
  (Task 2·3) / 임계값 상수(Task 2)·한국어 신뢰성(Task 4) / substring 정리는 "안 지운다"로
  결론(spec 결정 5, eval.md에 명시 Task 5). 이슈 task ①~④ 모두 커버.
- **키 경계**: 모든 채점 검증은 키 있는 환경 단계로 분리했다. 키 없는 이 세션에선
  import·수집·lint·mypy·skip 확인까지가 green의 정의다.
- **타입 일관성**: `single_turn_ascore(SingleTurnSample) -> float` 한 시그니처만 쓴다.
  fixture 이름 `faithfulness`·`relevancy`·`gen_settings`가 Task 2·3·4에서 동일.
- **미확정**: py.typed 여부에 따라 Task 1 Step 2 mypy override가 불필요할 수 있다. 있어도
  무해하니 선제로 넣는다. 임계값 0.7·격차 0.4는 캘리브레이션 전 추정이라 키 있는 첫 실행에서
  조정될 수 있다(그 방법을 각 Task에 적어둠).
