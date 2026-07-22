# 관측성 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 분석이 언제 들어와 얼마나 걸려 끝났는지 로그로 보이고, 그래프 내부는 LangSmith에서 `run_key`로 찾을 수 있게 한다.

**Architecture:** 로그는 서비스 흐름만(접수·완료·캐시 적중), 그래프 내부는 LangSmith가 본다. 새 모듈을 만들지 않는다 — `basicConfig` 한 줄과 `ainvoke`에 넘기는 metadata dict 하나가 전부다.

**Tech Stack:** Python 표준 `logging`, LangSmith(환경변수만, SDK는 `langchain-core` 의존으로 이미 설치됨), pytest `caplog`

설계: [`../specs/2026-07-22-observability-design.md`](../specs/2026-07-22-observability-design.md) · 이슈 APP-123

## Global Constraints

- 코드 안(docstring·주석)은 **존댓말**, 문서·커밋 메시지는 **평어**
- 커밋 메시지에 Linear 키(`APP-123`)를 넣지 않는다
- 식별자(파일명·변수명)는 영어만
- 새 파일을 만들지 않는다 — 설계에서 전용 로깅 모듈과 tracing 헬퍼를 뺐다
- 매 커밋 전 넷 다 통과: `uv run ruff format . && uv run ruff check .` · `uv run mypy` · `uv run lint-imports --cache-dir .cache/import-linter` · `uv run pytest`
- 로그 메시지는 한국어 존댓말, 영어를 한글로 음차하지 않는다 (`job` → `Job`)

## 병렬 실행

```mermaid
flowchart LR
    T1[Task 1<br/>로그 설정] --> DONE
    T2[Task 2<br/>LangSmith metadata] --> T3[Task 3<br/>성공 경로 로그] --> DONE([검증])
    T4[Task 4<br/>환경변수·문서] --> DONE
```

| 동시에 | 왜 |
|---|---|
| Task 1 · 2 · 4 | 파일이 안 겹친다 |
| Task 3은 2 다음 | 둘 다 `run_analysis.py`의 같은 함수를 고친다 |

## 파일 구조

| 파일 | 책임 | Task |
|---|---|---|
| `src/heymoa_ai/infrastructure/config.py` | `log_level` 설정 추가 | 1 |
| `src/heymoa_ai/presentation/app.py` | 기동 시 로깅 설정 | 1 |
| `src/heymoa_ai/domain/ports/analysis.py` | `analyze` 시그니처에 `run_key` | 2 |
| `src/heymoa_ai/infrastructure/analysis/graph.py` | metadata를 실어 그래프 실행 | 2 |
| `src/heymoa_ai/application/use_cases/run_analysis.py` | 호출부(2) · 완료·캐시 로그와 타이머(3) | 2, 3 |
| `src/heymoa_ai/presentation/api/analyses.py` | 접수 로그 | 3 |
| `.env.example` · `README.md` | 환경변수와 켜는 법 | 4 |

---

### Task 1: 로그 설정

**Files:**
- Modify: `src/heymoa_ai/infrastructure/config.py`
- Modify: `src/heymoa_ai/presentation/app.py`
- Test: `tests/unit/test_logging.py` (create)

**Interfaces:**
- Consumes: `Settings`
- Produces: `Settings.log_level: str`, `heymoa_ai.presentation.app.LOG_FORMAT: str`

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_logging.py`를 만든다.

```python
"""로그 설정이 실제로 먹는가."""

import logging
from collections.abc import Iterator

import pytest

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import LOG_FORMAT, create_app


@pytest.fixture(autouse=True)
def restore_root_level() -> Iterator[None]:
    """루트 로거는 전역입니다. 여기서 바꾼 채로 두면 뒤에 도는 테스트가 흔들립니다."""
    before = logging.getLogger().level
    yield
    logging.getLogger().setLevel(before)


def test_설정한_레벨이_루트_로거에_먹는다() -> None:
    create_app(Settings(log_level="WARNING"))

    assert logging.getLogger().level == logging.WARNING


def test_기본은_INFO다() -> None:
    create_app(Settings())

    assert logging.getLogger().level == logging.INFO


def test_포맷에_시각과_로거_이름이_들어간다() -> None:
    """어느 모듈이 언제 찍었는지 없으면 로그를 추적할 수 없습니다."""
    assert "%(asctime)s" in LOG_FORMAT
    assert "%(name)s" in LOG_FORMAT
    assert "%(levelname)" in LOG_FORMAT
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_logging.py -q`
Expected: FAIL — `ImportError: cannot import name 'LOG_FORMAT'`

- [ ] **Step 3: 설정에 `log_level`을 넣는다**

`src/heymoa_ai/infrastructure/config.py`의 `db_echo` 아래에 추가한다.

```python
    log_level: str = "INFO"
    """루트 로거 레벨입니다. uvicorn 로거는 `propagate: false`라 자기 레벨을 따로 씁니다."""
```

- [ ] **Step 4: 앱 기동 시 로깅을 설정한다**

`src/heymoa_ai/presentation/app.py`에 `import logging`을 추가하고(표준 라이브러리 블록 맨 위),
`lifespan` 위에 상수를 둔다.

```python
LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s  %(message)s"
"""사람이 읽는 형식입니다. 로그 수집기가 없어서 JSON으로 가면 읽기만 나빠집니다."""
```

`create_app`을 이렇게 고친다. `settings`를 먼저 확정해야 로깅에 쓸 수 있다.

```python
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    # 레벨을 따로 세우는 이유 — `basicConfig`는 루트에 핸들러가 이미 있으면 아무것도 안 합니다.
    # pytest가 핸들러를 붙여둔 상태에서도 레벨은 적용돼야 합니다.
    logging.basicConfig(format=LOG_FORMAT)
    logging.getLogger().setLevel(settings.log_level)

    app = FastAPI(
        title="Heymoa AI Internal API",
        version="1.0.0",
        description="heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다.",
        lifespan=lifespan,
    )
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.state.settings = settings
    app.state.analyzer_override = None
    app.state.transport_override = None
    hide_default_422(app)
    app.include_router(health.router)
    app.include_router(analyses.router)
    return app
```

- [ ] **Step 5: 통과를 확인한다**

Run: `uv run pytest tests/unit/test_logging.py -q`
Expected: PASS — 3 passed

- [ ] **Step 6: 검사 넷을 돌린다**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest -q
```

Expected: 전부 통과. 기존 테스트가 깨지면 `create_app` 호출부가 `settings`를 두 번 계산하고 있지 않은지 본다.

- [ ] **Step 7: 커밋**

```bash
git add src/heymoa_ai/infrastructure/config.py src/heymoa_ai/presentation/app.py tests/unit/test_logging.py
git commit -m "feat(observability): 로그 레벨과 형식을 설정으로 세운다"
```

---

### Task 2: LangSmith metadata

**Files:**
- Modify: `src/heymoa_ai/domain/ports/analysis.py`
- Modify: `src/heymoa_ai/infrastructure/analysis/graph.py`
- Modify: `src/heymoa_ai/application/use_cases/run_analysis.py` (호출 한 줄)
- Test: `tests/unit/test_analysis_metadata.py` (create)

**Interfaces:**
- Consumes: `Transcript`, `AnalysisResult`
- Produces: `TranscriptAnalyzer.analyze(transcript: Transcript, *, run_key: str) -> AnalysisResult`,
  `heymoa_ai.infrastructure.analysis.graph.FEATURE: str = "analysis"`

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_analysis_metadata.py`를 만든다. 진짜 그래프를 돌리지 않고 `_graph`를 가짜로
바꿔서 넘어가는 config만 본다 — LLM도 네트워크도 필요 없다.

```python
"""LangSmith에서 trace를 찾으려면 실행에 도메인 키가 실려야 합니다."""

from typing import Any

from heymoa_ai.domain.entities.analysis import Transcript, TranscriptSegment
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer

TRANSCRIPT = Transcript(
    segments=(TranscriptSegment(text="배포 스크립트 고치자", start_ms=0, end_ms=1200, speaker="민수"),),
    language="ko",
    participants=("민수",),
)


class SpyGraph:
    def __init__(self) -> None:
        self.config: dict[str, Any] | None = None

    async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, str]:
        self.config = config
        return {"overview": "개요", "action_items": "- 할 일", "insights": "- 인사이트"}


class StubModel:
    async def ainvoke(self, input: Any, /, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("가짜 그래프를 쓰므로 모델은 불리지 않습니다")


async def test_실행에_feature와_run_key가_실린다() -> None:
    analyzer = LangGraphAnalyzer(StubModel())
    spy = SpyGraph()
    analyzer._graph = spy  # noqa: SLF001 — 넘어가는 config를 보는 게 이 테스트의 전부입니다

    await analyzer.analyze(TRANSCRIPT, run_key="01JABCDEFGHIJ")

    assert spy.config is not None
    assert spy.config["metadata"] == {"feature": "analysis", "run_key": "01JABCDEFGHIJ"}
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_analysis_metadata.py -q`
Expected: FAIL — `TypeError: analyze() got an unexpected keyword argument 'run_key'`

- [ ] **Step 3: port 시그니처를 바꾼다**

`src/heymoa_ai/domain/ports/analysis.py`:

```python
class TranscriptAnalyzer(Protocol):
    async def analyze(self, transcript: Transcript, *, run_key: str) -> AnalysisResult: ...
```

- [ ] **Step 4: 그래프 실행에 metadata를 싣는다**

`src/heymoa_ai/infrastructure/analysis/graph.py`의 `NODE_TIMEOUT` 아래에 상수를 둔다.

```python
FEATURE = "analysis"
"""LangSmith 프로젝트 하나에 분석과 채팅이 같이 쌓입니다. 이 값으로 갈라 봅니다."""
```

`analyze`를 고친다.

```python
    async def analyze(self, transcript: Transcript, *, run_key: str) -> AnalysisResult:
        """`run_key`는 로그와 trace를 잇는 열쇠입니다. 없으면 trace가 익명 실행 더미가 됩니다."""
        config = {"metadata": {"feature": FEATURE, "run_key": run_key}}
        try:
            final = await self._graph.ainvoke(
                {"transcript": transcript.to_markdown()}, config=config
            )
        except Exception as exc:
            failure = AnalysisTimeoutError if _is_timeout(exc) else AnalysisFailedError
            raise failure(str(exc)) from exc
        return AnalysisResult(
            overview=final.get("overview", ""),
            action_items=final.get("action_items", ""),
            insights=final.get("insights", ""),
        )
```

- [ ] **Step 5: 호출부를 고친다**

`src/heymoa_ai/application/use_cases/run_analysis.py`의 `__call__` 안:

```python
            result = await self._analyzer.analyze(job.to_transcript(), run_key=job.analysis_id)
```

- [ ] **Step 6: 통과를 확인한다**

Run: `uv run pytest tests/unit/test_analysis_metadata.py -q`
Expected: PASS — 1 passed

- [ ] **Step 7: 기존 스텁들을 맞춘다**

`analyze` 시그니처가 바뀌어서 테스트 스텁이 전부 깨진다. 아래 셋을 고친다.

`tests/unit/test_run_analysis.py`의 `StubAnalyzer`:

```python
    async def analyze(self, transcript: Transcript, *, run_key: str) -> AnalysisResult:
        self.calls.append(transcript)
        if self.error:
            raise self.error
        return self.result
```

`tests/integration/test_analyses_idempotency.py`의 `CountingAnalyzer`:

```python
    async def analyze(self, transcript: object, *, run_key: str) -> AnalysisResult:
        self.count += 1
        return RESULT
```

`tests/e2e/test_analyses.py`의 `StubAnalyzer`도 같은 방식으로 `*, run_key: str`를 더한다.
`tests/eval/conftest.py`는 `analyzer.analyze(transcript)`를 부르므로
`analyzer.analyze(transcript, run_key=f"eval-{id(transcript)}")`로 고친다.

`tests/integration/test_analysis_graph.py`의 `analyze(...)` 호출에도 전부
`run_key="test"`를 더한다.

- [ ] **Step 8: 검사 넷을 돌린다**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -q
```

Expected: 전부 통과. `mypy`가 Protocol 불일치를 잡으면 스텁 중 하나에 `*` 표시를 빠뜨린 것이다.

- [ ] **Step 9: 커밋**

```bash
git add -A
git commit -m "feat(observability): 그래프 실행에 도메인 키를 실어 trace를 찾을 수 있게 한다"
```

---

### Task 3: 성공 경로 로그

**Files:**
- Modify: `src/heymoa_ai/presentation/api/analyses.py`
- Modify: `src/heymoa_ai/application/use_cases/run_analysis.py`
- Test: `tests/unit/test_run_analysis.py` (추가)

**Interfaces:**
- Consumes: Task 2의 `analyze(..., run_key=...)`
- Produces: 없음 (로그만 는다)

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_run_analysis.py` 맨 아래에 붙인다. 파일 맨 위에 `import logging`을 더한다.

```python
async def test_완료_로그에_소요_시간과_결과_길이가_남는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """소요가 없으면 큐가 밀리는지 분석이 느린지 구분할 수 없습니다."""
    analyzer, store, notifier = StubAnalyzer(), StubStore(), StubNotifier()

    with caplog.at_level(logging.INFO):
        await RunAnalysis(analyzer, store, notifier)(make_job())

    done = [r for r in caplog.records if "마쳤습니다" in r.getMessage()]
    assert len(done) == 1
    message = done[0].getMessage()
    assert "01JABCDEFGHIJ" in message
    assert "elapsed=" in message


async def test_보관된_결과를_다시_보낼_때도_로그가_남는다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """LLM을 왜 안 돌렸는지가 로그에 없으면 분석이 멈춘 것처럼 보입니다."""
    analyzer, notifier = StubAnalyzer(), StubNotifier()
    store = StubStore(cached=RESULT)

    with caplog.at_level(logging.INFO):
        await RunAnalysis(analyzer, store, notifier)(make_job())

    assert any("보관된 결과" in r.getMessage() for r in caplog.records)
```

- [ ] **Step 2: 실패를 확인한다**

Run: `uv run pytest tests/unit/test_run_analysis.py -q -k "로그"`
Expected: FAIL — `assert 0 == 1`

- [ ] **Step 3: use case에 로그와 타이머를 넣는다**

`src/heymoa_ai/application/use_cases/run_analysis.py` 맨 위에 `import time`을 더하고
`__call__`을 고친다.

```python
    async def __call__(self, job: AnalysisJob) -> None:
        cached = await self._load_cached(job.analysis_id)
        if cached is not None:
            logger.info("보관된 결과를 다시 보냅니다: analysis_id=%s", job.analysis_id)
            await self._notifier.succeeded(job.callback_url, job.analysis_id, cached)
            return

        started = time.perf_counter()
        try:
            result = await self._analyzer.analyze(job.to_transcript(), run_key=job.analysis_id)
        except asyncio.CancelledError:
            # shutdown입니다. callback을 보내면 안 됩니다. server가 재요청하면 그때 처리합니다.
            raise
        # 어떤 이유로 실패했든 server는 결과를 기다립니다. 조용히 끝내면 안 됩니다.
        except Exception as exc:  # noqa: BLE001
            await self._notifier.failed(
                job.callback_url, job.analysis_id, _error_code(exc), str(exc)
            )
            return

        await self._store(job.analysis_id, result)
        logger.info(
            "분석을 마쳤습니다: analysis_id=%s elapsed=%.1fs "
            "overview=%d action_items=%d insights=%d",
            job.analysis_id,
            time.perf_counter() - started,
            len(result.overview),
            len(result.action_items),
            len(result.insights),
        )
        await self._notifier.succeeded(job.callback_url, job.analysis_id, result)
```

- [ ] **Step 4: 통과를 확인한다**

Run: `uv run pytest tests/unit/test_run_analysis.py -q`
Expected: PASS — 전부 통과

- [ ] **Step 5: 접수 로그를 넣는다**

`src/heymoa_ai/presentation/api/analyses.py`에 `import logging`을 더하고 라우터 위에 로거를 둔다.

```python
logger = logging.getLogger(__name__)
```

핸들러 안에서 큐에 넣기 전에 남긴다.

```python
async def create_analysis(
    payload: CreateAnalysisRequest, request: Request
) -> AnalysisAcceptedResponse:
    # 접수 시각과 완료 로그의 소요를 빼면 큐에서 얼마나 기다렸는지 나옵니다.
    logger.info(
        "분석을 접수했습니다: analysis_id=%s note_id=%s segments=%d",
        payload.analysisId,
        payload.noteId,
        len(payload.segments),
    )
    await request.app.state.queue.enqueue(payload.to_job())
    return AnalysisAcceptedResponse(analysisId=payload.analysisId)
```

- [ ] **Step 6: 검사 넷을 돌린다**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -q
```

Expected: 전부 통과

- [ ] **Step 7: 커밋**

```bash
git add -A
git commit -m "feat(observability): 성공했을 때도 무슨 일이 있었는지 남긴다"
```

---

### Task 4: 환경변수와 문서

**Files:**
- Modify: `.env.example`
- Modify: `README.md`

**Interfaces:**
- Consumes: Task 1의 `LOG_LEVEL`, Task 2의 `feature`·`run_key` 규약
- Produces: 없음

- [ ] **Step 1: `.env.example`에 항목을 더한다**

`CALLBACK_TIMEOUT_SECONDS` 아래에 붙인다.

```
LOG_LEVEL=INFO

# LangSmith — 노드별 소요·토큰과 상태 전이를 봅니다. 켜면 전사 원문이 외부로 나갑니다.
# 키는 https://smith.langchain.com 에서 발급합니다.
# LANGSMITH_TRACING=true
# LANGSMITH_API_KEY=
# LANGSMITH_PROJECT=heymoa-ai-local
```

- [ ] **Step 2: README에 관측성 절을 더한다**

`## 테스트` 바로 위에 넣는다.

```markdown
### 무슨 일이 있었는지 보기

로그는 서비스 흐름을 본다 — 접수·완료·실패. `analysis_id`로 이어진다.

```
2026-07-22 21:40:11 INFO    heymoa_ai.presentation.api.analyses  분석을 접수했습니다: analysis_id=01JABC ...
2026-07-22 21:40:38 INFO    heymoa_ai.application.use_cases.run_analysis  분석을 마쳤습니다: analysis_id=01JABC elapsed=12.3s ...
```

접수와 완료의 시각 차이에서 `elapsed`를 빼면 큐에서 기다린 시간이다.
레벨은 `LOG_LEVEL`로 바꾼다.

그래프 안에서 무슨 일이 있었는지(노드별 소요·토큰, 상태 전이)는 LangSmith가 본다.
기본은 꺼져 있고, `.env`에서 켠다.

```bash
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=lsv2_...
LANGSMITH_PROJECT=heymoa-ai-local
```

LangSmith에서 `run_key`로 찾는다 — 로그의 `analysis_id`와 같은 값이다.
`feature`는 `analysis`(분석)와 `chat`(나중에 붙을 채팅 agent)을 가른다.
**켜면 전사 원문과 요약이 LangSmith로 나간다.** 운영 도입은 그 판단이 끝난 뒤에 한다.
```

- [ ] **Step 3: 링크가 깨지지 않았는지 본다**

Run: `uv run pytest -q`
Expected: PASS (문서만 고쳤으므로 그대로 통과)

- [ ] **Step 4: 커밋**

```bash
git add .env.example README.md
git commit -m "docs: 로그와 LangSmith를 켜는 법을 적는다"
```

---

## 마무리 검증

네 Task가 다 끝난 뒤에 한 번 돈다.

- [ ] **검사 넷**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -q
```

- [ ] **테스트를 두 번 돌린다**

```bash
TEST_DATABASE_URL=postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai uv run pytest -q
TEST_DATABASE_URL=postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai uv run pytest -q
```

같은 DB를 재사용할 때 두 번째부터 깨지는 게 있어서 두 번 돈다.

- [ ] **로그를 눈으로 본다**

```bash
docker compose up -d postgres
uv run uvicorn heymoa_ai.presentation.app:app
```

README의 curl로 요청을 한 번 보내고 접수·완료 로그가 `analysis_id`로 이어지는지 본다.

- [ ] **LangSmith trace를 본다** — `LANGSMITH_API_KEY`가 있어야 한다

키가 아직 없으면 여기서 멈추고 PR 본문에 미검증으로 적는다. 키가 있으면 `.env`에 넣고
위 curl을 다시 보낸 뒤 [smith.langchain.com](https://smith.langchain.com)에서 확인한다.

- 노드 셋(`overview`·`action_items`·`insights`)이 각각 보이는가
- 노드별 토큰과 소요가 보이는가
- `run_key`로 검색해서 찾아지는가

- [ ] **껐을 때 안 나가는지 본다**

`.env`에서 `LANGSMITH_TRACING=false`로 두고 요청을 한 번 더 보낸 뒤,
LangSmith에 새 trace가 안 생기는지 본다.
