# 전사 분석 파이프라인 구현 계획 (APP-96)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 전사 전체를 받아 202로 즉시 끊고, LangGraph fan-out으로 개요·할 일·인사이트를 만들어 heymoa-server로 callback한다.

**Architecture:** 라우터가 `AnalysisQueue` port에 잡을 넣고 202를 반환한다. 큐 소비자가 `RunAnalysis` use case를 돌리고, use case는 `TranscriptAnalyzer`·`AnalysisResultStore`·`AnalysisNotifier` port만 안다. LangGraph는 `TranscriptAnalyzer` 구현 안에만 있다.

**Tech Stack:** FastAPI · LangGraph 1.2.9 · langchain-openai · SQLAlchemy(async) · Alembic · httpx · pydantic v2

## Global Constraints

- `domain/`·`application/`은 `fastapi`·`langgraph`·`langchain_core`·`sqlalchemy`·`httpx`·`psycopg`를 import하지 않는다. `uv run lint-imports`가 잡는다
- 계약 원본은 `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml`. 워킹 트리를 읽지 않는다
- `analysisId`·`noteId`는 **13자 TSID 문자열**이다. UUID가 아니다
- callback의 `overview`/`actionItems`/`insights`는 **markdown 문자열**이다. 없으면 빈 문자열. structured output을 쓰지 않는다
- 계약에 없는 필드를 요청·응답에 넣지 않는다. 요청 스키마는 `extra="forbid"`
- 테스트명은 한글, `tests/{unit,integration,e2e}/` 중 하나에 둔다. 마커는 `tests/conftest.py`가 자동으로 붙인다
- 검증: `uv run ruff check .` / `ruff format --check .` / `mypy` / `lint-imports` / `pytest`
- 커밋 메시지는 한글 평어. Linear 키를 넣지 않는다

## 파일 구조

| 파일 | 책임 |
|---|---|
| `domain/entities/analysis.py` | `TranscriptSegment` · `Transcript` · `AnalysisResult` — 순수 dataclass |
| `domain/ports/analysis.py` | `TranscriptAnalyzer` · `AnalysisResultStore` · `AnalysisNotifier` |
| `application/dto/analysis.py` | `AnalysisJob` — queue payload (pydantic) |
| `application/ports/queue.py` | `AnalysisQueue` — `AnalysisJob`을 받으므로 domain에 못 둔다 |
| `application/use_cases/run_analysis.py` | `RunAnalysis` — 캐시 조회 → 분석 → 저장 → callback |
| `infrastructure/queue.py` | `InProcessQueue` — `asyncio.Queue` + 소비자 N |
| `infrastructure/llm.py` | `CachedPrompt` · `build_chat_model` |
| `infrastructure/analysis/prompts.py` | 항목별 지시문 3종 |
| `infrastructure/analysis/graph.py` | `LangGraphAnalyzer` — fan-out 3노드 |
| `infrastructure/heymoa_server/schemas.py` | callback wire 포맷 (outbound) |
| `infrastructure/heymoa_server/notifier.py` | `HttpNotifier` |
| `infrastructure/store/analysis_result.py` | `AnalysisResultRow` · `PgResultStore` |
| `presentation/schemas/analyses.py` | `CreateAnalysisRequest` · `AnalysisAcceptedResponse` (inbound) |
| `presentation/api/analyses.py` | 라우터 |
| `presentation/di.py` | 조립 — 구현을 아는 유일한 곳 |
| `migrations/versions/0002_analysis_results.py` | `analysis_results` 테이블 |

---

### Task 1: domain 엔티티와 port, use case

**Files:**
- Create: `src/heymoa_ai/domain/entities/analysis.py`
- Create: `src/heymoa_ai/domain/ports/analysis.py`
- Create: `src/heymoa_ai/application/dto/analysis.py`
- Create: `src/heymoa_ai/application/ports/queue.py`
- Create: `src/heymoa_ai/application/use_cases/run_analysis.py`
- Create: `src/heymoa_ai/application/dto/__init__.py`, `src/heymoa_ai/application/ports/__init__.py`
- Test: `tests/unit/test_run_analysis.py`

**Interfaces:**
- Consumes: 없음 (첫 태스크)
- Produces:
  - `Transcript(segments: tuple[TranscriptSegment, ...], language: str | None, participants: tuple[str, ...])`, `Transcript.to_markdown() -> str`
  - `TranscriptSegment(text: str, start_ms: int, end_ms: int, speaker: str | None)`
  - `AnalysisResult(overview: str, action_items: str, insights: str)`
  - `TranscriptAnalyzer.analyze(transcript: Transcript) -> AnalysisResult`
  - `AnalysisResultStore.get(analysis_id: str) -> AnalysisResult | None` / `.save(analysis_id: str, result: AnalysisResult) -> None`
  - `AnalysisNotifier.succeeded(callback_url: str, analysis_id: str, result: AnalysisResult) -> None` / `.failed(callback_url: str, analysis_id: str, code: str, message: str) -> None`
  - `AnalysisJob(analysis_id, note_id, callback_url, language, participants, segments)`, `AnalysisJob.to_transcript() -> Transcript`
  - `JobSegment(text, start_ms, end_ms, speaker)`
  - `AnalysisQueue.enqueue(job: AnalysisJob) -> None`
  - `RunAnalysis(analyzer, results, notifier)`, `await run_analysis(job)`

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_run_analysis.py`:

```python
"""분석 use case. port가 전부 스텁이라 DB·HTTP·LLM 없이 돈다."""

import pytest

from heymoa_ai.application.dto.analysis import AnalysisJob, JobSegment
from heymoa_ai.application.use_cases.run_analysis import RunAnalysis
from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript

RESULT = AnalysisResult(overview="# 개요", action_items="- 배포", insights="- 느림")


def make_job(analysis_id: str = "01JABCDEFGHIJ") -> AnalysisJob:
    return AnalysisJob(
        analysis_id=analysis_id,
        note_id="01JNOTE000001",
        callback_url="http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ",
        language="ko",
        participants=("민수",),
        segments=(JobSegment(text="배포 스크립트 고치자", start_ms=0, end_ms=1200, speaker="민수"),),
    )


class StubAnalyzer:
    def __init__(self, result: AnalysisResult | None = None, error: Exception | None = None) -> None:
        self.result = result or RESULT
        self.error = error
        self.calls: list[Transcript] = []

    async def analyze(self, transcript: Transcript) -> AnalysisResult:
        self.calls.append(transcript)
        if self.error:
            raise self.error
        return self.result


class StubStore:
    def __init__(self, cached: AnalysisResult | None = None) -> None:
        self.cached = cached
        self.saved: dict[str, AnalysisResult] = {}

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        return self.cached

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        self.saved[analysis_id] = result


class StubNotifier:
    def __init__(self) -> None:
        self.successes: list[tuple[str, AnalysisResult]] = []
        self.failures: list[tuple[str, str, str]] = []

    async def succeeded(self, callback_url: str, analysis_id: str, result: AnalysisResult) -> None:
        self.successes.append((analysis_id, result))

    async def failed(self, callback_url: str, analysis_id: str, code: str, message: str) -> None:
        self.failures.append((analysis_id, code, message))


@pytest.mark.asyncio
async def test_분석하고_저장하고_성공을_알린다() -> None:
    analyzer, store, notifier = StubAnalyzer(), StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert store.saved["01JABCDEFGHIJ"] == RESULT
    assert notifier.successes == [("01JABCDEFGHIJ", RESULT)]
    assert notifier.failures == []


@pytest.mark.asyncio
async def test_이미_끝난_잡은_다시_분석하지_않고_결과만_재발송한다() -> None:
    analyzer, notifier = StubAnalyzer(), StubNotifier()
    store = StubStore(cached=RESULT)

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert analyzer.calls == []
    assert notifier.successes == [("01JABCDEFGHIJ", RESULT)]


@pytest.mark.asyncio
async def test_분석이_실패하면_실패를_알리고_저장하지_않는다() -> None:
    analyzer = StubAnalyzer(error=RuntimeError("provider down"))
    store, notifier = StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert store.saved == {}
    assert notifier.successes == []
    assert notifier.failures == [("01JABCDEFGHIJ", "LLM_PROVIDER_ERROR", "provider down")]


@pytest.mark.asyncio
async def test_전사는_화자와_함께_markdown으로_넘어간다() -> None:
    analyzer, store, notifier = StubAnalyzer(), StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert "민수: 배포 스크립트 고치자" in analyzer.calls[0].to_markdown()
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_run_analysis.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'heymoa_ai.domain.entities.analysis'`

- [ ] **Step 3: domain 엔티티를 쓴다**

`src/heymoa_ai/domain/entities/analysis.py`:

```python
"""전사와 분석 결과. 외부 의존 0 — 여기가 가장 안쪽이다."""

from dataclasses import dataclass, field

__all__ = ["AnalysisResult", "Transcript", "TranscriptSegment"]


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    """전사 한 조각. 시간은 세션 시작 기준 밀리초 offset이다."""

    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None


@dataclass(frozen=True, slots=True)
class Transcript:
    """회의 전사 전체. 세그먼트는 시간순이다."""

    segments: tuple[TranscriptSegment, ...]
    language: str | None = None
    participants: tuple[str, ...] = field(default_factory=tuple)

    def to_markdown(self) -> str:
        """프롬프트에 실을 형태. 화자가 있으면 앞에 붙인다."""
        lines = [
            f"{s.speaker}: {s.text}" if s.speaker else s.text
            for s in self.segments
        ]
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    """계약이 셋 다 markdown 문자열로 정한다. 없으면 빈 문자열이지 빈 배열이 아니다."""

    overview: str
    action_items: str
    insights: str
```

- [ ] **Step 4: domain port를 쓴다**

`src/heymoa_ai/domain/ports/analysis.py`:

```python
"""분석이 바깥에 요구하는 것. 구현은 infrastructure에 있다."""

from typing import Protocol

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript

__all__ = ["AnalysisNotifier", "AnalysisResultStore", "TranscriptAnalyzer"]


class TranscriptAnalyzer(Protocol):
    """전사 하나를 결과 하나로. 병렬·재시도·프롬프트는 전부 구현의 몫이다."""

    async def analyze(self, transcript: Transcript) -> AnalysisResult: ...


class AnalysisResultStore(Protocol):
    """멱등성 캐시. 잡의 상태 머신이 아니다 — 그건 heymoa-server 소유다."""

    async def get(self, analysis_id: str) -> AnalysisResult | None: ...

    async def save(self, analysis_id: str, result: AnalysisResult) -> None: ...


class AnalysisNotifier(Protocol):
    """결과를 heymoa-server로 돌려보낸다."""

    async def succeeded(
        self, callback_url: str, analysis_id: str, result: AnalysisResult
    ) -> None: ...

    async def failed(
        self, callback_url: str, analysis_id: str, code: str, message: str
    ) -> None: ...
```

- [ ] **Step 5: application DTO와 큐 port를 쓴다**

`src/heymoa_ai/application/dto/__init__.py`, `src/heymoa_ai/application/ports/__init__.py`: 각각 빈 파일로 만든다.

`src/heymoa_ai/application/dto/analysis.py`:

```python
"""큐에 실리는 작업 단위. 직렬화가 요구사항이라 pydantic을 쓴다 —
워커로 나가는 날 payload를 그대로 Redis에 넣어야 한다."""

from pydantic import BaseModel, ConfigDict

from heymoa_ai.domain.entities.analysis import Transcript, TranscriptSegment

__all__ = ["AnalysisJob", "JobSegment"]


class JobSegment(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    start_ms: int
    end_ms: int
    speaker: str | None = None


class AnalysisJob(BaseModel):
    """analysis_id는 heymoa-server가 발급한 13자 TSID다. 멱등성 키이기도 하다."""

    model_config = ConfigDict(frozen=True)

    analysis_id: str
    note_id: str
    callback_url: str
    language: str | None = None
    participants: tuple[str, ...] = ()
    segments: tuple[JobSegment, ...]

    def to_transcript(self) -> Transcript:
        return Transcript(
            segments=tuple(
                TranscriptSegment(
                    text=s.text, start_ms=s.start_ms, end_ms=s.end_ms, speaker=s.speaker
                )
                for s in self.segments
            ),
            language=self.language,
            participants=self.participants,
        )
```

`src/heymoa_ai/application/ports/queue.py`:

```python
"""큐 port가 domain이 아니라 여기 있는 이유 — AnalysisJob(application DTO)을 받는다.
domain이 application을 import하면 의존 방향이 뒤집힌다."""

from typing import Protocol

from heymoa_ai.application.dto.analysis import AnalysisJob

__all__ = ["AnalysisQueue"]


class AnalysisQueue(Protocol):
    """접수만 보장한다. **실행 시점은 구현이 정한다** —
    "반환 시점에 시작됐다"를 약속하면 워커 구현이 그걸 못 지킨다."""

    async def enqueue(self, job: AnalysisJob) -> None: ...
```

- [ ] **Step 6: use case를 쓴다**

`src/heymoa_ai/application/use_cases/run_analysis.py`:

```python
"""분석 한 건의 시나리오. 부수효과는 전부 port 뒤에 있어서
테스트가 DB·HTTP·LLM 없이 돈다."""

from heymoa_ai.application.dto.analysis import AnalysisJob
from heymoa_ai.domain.ports.analysis import (
    AnalysisNotifier,
    AnalysisResultStore,
    TranscriptAnalyzer,
)

__all__ = ["RunAnalysis"]

LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"


class RunAnalysis:
    def __init__(
        self,
        analyzer: TranscriptAnalyzer,
        results: AnalysisResultStore,
        notifier: AnalysisNotifier,
    ) -> None:
        self._analyzer = analyzer
        self._results = results
        self._notifier = notifier

    async def __call__(self, job: AnalysisJob) -> None:
        cached = await self._results.get(job.analysis_id)
        if cached is not None:
            await self._notifier.succeeded(job.callback_url, job.analysis_id, cached)
            return

        try:
            result = await self._analyzer.analyze(job.to_transcript())
        except Exception as exc:  # noqa: BLE001 — 어떤 실패든 callback으로 나가야 한다
            await self._notifier.failed(
                job.callback_url, job.analysis_id, LLM_PROVIDER_ERROR, str(exc)
            )
            return

        await self._results.save(job.analysis_id, result)
        await self._notifier.succeeded(job.callback_url, job.analysis_id, result)
```

- [ ] **Step 7: `pytest-asyncio`를 추가한다**

Run: `uv add --dev pytest-asyncio`

`pyproject.toml`의 `[tool.pytest.ini_options]`에 한 줄 추가:

```toml
asyncio_mode = "auto"
```

- [ ] **Step 8: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_run_analysis.py -q`
Expected: PASS — 4 passed

- [ ] **Step 9: 전체 검증**

Run: `uv run ruff check . && uv run ruff format . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -q`
Expected: 전부 통과, `Contracts: 2 kept, 0 broken`

- [ ] **Step 10: 커밋**

```bash
git add src/heymoa_ai/domain src/heymoa_ai/application tests/unit/test_run_analysis.py pyproject.toml uv.lock
git commit -m "feat(analysis): 전사 분석 도메인과 use case

port 뒤에 부수효과를 전부 숨겨서 use case 테스트가 DB·HTTP·LLM 없이 돈다.
AnalysisQueue만 application/ports에 둔다 — AnalysisJob을 받으므로 domain에 못 넣는다."
```

---

### Task 2: callback 발송

**Files:**
- Create: `src/heymoa_ai/infrastructure/heymoa_server/__init__.py`
- Create: `src/heymoa_ai/infrastructure/heymoa_server/schemas.py`
- Create: `src/heymoa_ai/infrastructure/heymoa_server/notifier.py`
- Test: `tests/unit/test_notifier.py`

**Interfaces:**
- Consumes: `AnalysisResult` (Task 1)
- Produces: `HttpNotifier(client: httpx.AsyncClient)` — `AnalysisNotifier`를 만족한다

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_notifier.py`:

```python
"""callback wire 포맷이 계약과 맞는가. httpx MockTransport라 서버가 필요 없다."""

import json

import httpx
import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier

URL = "http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ"
RESULT = AnalysisResult(overview="# 개요", action_items="- 배포", insights="")


def capture() -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def test_성공_callback은_markdown_문자열_셋을_보낸다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    body = json.loads(seen[0].content)
    assert body == {
        "analysisId": "01JABCDEFGHIJ",
        "status": "SUCCEEDED",
        "overview": "# 개요",
        "actionItems": "- 배포",
        "insights": "",
    }


async def test_실패_callback은_코드와_메시지를_보낸다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client).failed(URL, "01JABCDEFGHIJ", "LLM_PROVIDER_ERROR", "429")

    body = json.loads(seen[0].content)
    assert body == {
        "analysisId": "01JABCDEFGHIJ",
        "status": "FAILED",
        "error": {"code": "LLM_PROVIDER_ERROR", "message": "429"},
    }


async def test_callback_url로_POST한다() -> None:
    client, seen = capture()
    async with client:
        await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)

    assert seen[0].method == "POST"
    assert str(seen[0].url) == URL


async def test_server가_500을_주면_예외가_난다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await HttpNotifier(client).succeeded(URL, "01JABCDEFGHIJ", RESULT)
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_notifier.py -q`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: outbound 스키마를 쓴다**

`src/heymoa_ai/infrastructure/heymoa_server/__init__.py`: 빈 파일.

`src/heymoa_ai/infrastructure/heymoa_server/schemas.py`:

```python
"""우리가 heymoa-server로 보내는 wire 포맷.

presentation/schemas가 아니라 여기 있는 이유 — 이걸 쓰는 건 infrastructure고,
infrastructure는 presentation을 import할 수 없다(레이어 방향).
"""

from typing import Literal

from pydantic import BaseModel

from heymoa_ai.domain.entities.analysis import AnalysisResult

__all__ = ["AnalysisError", "FailedCallback", "SucceededCallback"]


class SucceededCallback(BaseModel):
    """셋 다 markdown 문자열이다. 없으면 빈 문자열."""

    analysisId: str  # noqa: N815 — 계약이 camelCase다
    status: Literal["SUCCEEDED"] = "SUCCEEDED"
    overview: str
    actionItems: str  # noqa: N815
    insights: str

    @classmethod
    def of(cls, analysis_id: str, result: AnalysisResult) -> "SucceededCallback":
        return cls(
            analysisId=analysis_id,
            overview=result.overview,
            actionItems=result.action_items,
            insights=result.insights,
        )


class AnalysisError(BaseModel):
    code: str
    message: str


class FailedCallback(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["FAILED"] = "FAILED"
    error: AnalysisError
```

- [ ] **Step 4: notifier를 쓴다**

`src/heymoa_ai/infrastructure/heymoa_server/notifier.py`:

```python
"""callback 발송. 재시도하지 않는다 — server가 워치독으로 재요청하고
우리 멱등성 캐시가 중복 분석을 막는다(APP-73)."""

import httpx

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.heymoa_server.schemas import (
    AnalysisError,
    FailedCallback,
    SucceededCallback,
)

__all__ = ["HttpNotifier"]


class HttpNotifier:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def succeeded(
        self, callback_url: str, analysis_id: str, result: AnalysisResult
    ) -> None:
        await self._post(callback_url, SucceededCallback.of(analysis_id, result))

    async def failed(
        self, callback_url: str, analysis_id: str, code: str, message: str
    ) -> None:
        payload = FailedCallback(
            analysisId=analysis_id, error=AnalysisError(code=code, message=message)
        )
        await self._post(callback_url, payload)

    async def _post(self, url: str, payload: SucceededCallback | FailedCallback) -> None:
        response = await self._client.post(url, json=payload.model_dump())
        response.raise_for_status()
```

- [ ] **Step 5: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_notifier.py -q`
Expected: PASS — 4 passed

- [ ] **Step 6: 커밋**

```bash
git add src/heymoa_ai/infrastructure/heymoa_server tests/unit/test_notifier.py
git commit -m "feat(analysis): callback 발송

outbound wire 포맷을 infrastructure에 둔다 — presentation에 두면
infrastructure가 presentation을 import하게 되어 레이어 방향이 깨진다."
```

---

### Task 3: in-process 큐

**Files:**
- Create: `src/heymoa_ai/infrastructure/queue.py`
- Test: `tests/unit/test_queue.py`

**Interfaces:**
- Consumes: `AnalysisJob` (Task 1)
- Produces: `InProcessQueue(handler, workers=2)` — `AnalysisQueue`를 만족한다. `await queue.start()` / `await queue.stop()`

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_queue.py`:

```python
"""큐가 접수와 실행을 분리하는가. 여기서 실패해도 접수는 계속돼야 한다."""

import asyncio

from heymoa_ai.application.dto.analysis import AnalysisJob, JobSegment
from heymoa_ai.infrastructure.queue import InProcessQueue


def make_job(analysis_id: str) -> AnalysisJob:
    return AnalysisJob(
        analysis_id=analysis_id,
        note_id="01JNOTE000001",
        callback_url="http://server/cb",
        segments=(JobSegment(text="안녕", start_ms=0, end_ms=100),),
    )


async def test_넣은_잡이_핸들러로_간다() -> None:
    done = asyncio.Event()
    seen: list[str] = []

    async def handler(job: AnalysisJob) -> None:
        seen.append(job.analysis_id)
        done.set()

    queue = InProcessQueue(handler, workers=1)
    await queue.start()
    await queue.enqueue(make_job("01JAAAAAAAAAA"))
    await asyncio.wait_for(done.wait(), timeout=2)
    await queue.stop()

    assert seen == ["01JAAAAAAAAAA"]


async def test_enqueue는_핸들러를_기다리지_않는다() -> None:
    release = asyncio.Event()

    async def handler(job: AnalysisJob) -> None:
        await release.wait()

    queue = InProcessQueue(handler, workers=1)
    await queue.start()
    await asyncio.wait_for(queue.enqueue(make_job("01JAAAAAAAAAA")), timeout=0.5)
    release.set()
    await queue.stop()


async def test_핸들러가_터져도_소비자가_죽지_않는다() -> None:
    seen: list[str] = []
    second = asyncio.Event()

    async def handler(job: AnalysisJob) -> None:
        seen.append(job.analysis_id)
        if job.analysis_id == "01JAAAAAAAAAA":
            raise RuntimeError("boom")
        second.set()

    queue = InProcessQueue(handler, workers=1)
    await queue.start()
    await queue.enqueue(make_job("01JAAAAAAAAAA"))
    await queue.enqueue(make_job("01JBBBBBBBBBB"))
    await asyncio.wait_for(second.wait(), timeout=2)
    await queue.stop()

    assert seen == ["01JAAAAAAAAAA", "01JBBBBBBBBBB"]


async def test_stop은_남은_잡을_처리하고_끝낸다() -> None:
    seen: list[str] = []

    async def handler(job: AnalysisJob) -> None:
        await asyncio.sleep(0.05)
        seen.append(job.analysis_id)

    queue = InProcessQueue(handler, workers=2)
    await queue.start()
    for i in range(4):
        await queue.enqueue(make_job(f"01JAAAAAAAAA{i}"))
    await queue.stop()

    assert len(seen) == 4
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_queue.py -q`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: 큐를 쓴다**

`src/heymoa_ai/infrastructure/queue.py`:

```python
"""프로세스 안에서 도는 잡 큐.

`asyncio.Queue`를 쓰는 이유는 세마포어보다 arq와 모양이 같아서다 —
갈아끼울 때 바뀌는 건 "큐가 프로세스 안에 있나 Redis에 있나"뿐이다.
소비자 개수가 곧 동시 실행 상한이라 세마포어가 따로 필요 없다.

프로세스가 죽으면 잡이 유실된다. 그 구멍은 heymoa-server의 워치독이 메운다(APP-73).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from heymoa_ai.application.dto.analysis import AnalysisJob

__all__ = ["InProcessQueue"]

logger = logging.getLogger(__name__)

Handler = Callable[[AnalysisJob], Awaitable[None]]


class InProcessQueue:
    """핸들러를 주입받는다 — 큐는 use case를 모른다.
    그래야 arq로 갈아낄 때 이쪽이 안 바뀐다."""

    def __init__(self, handler: Handler, workers: int = 2) -> None:
        self._handler = handler
        self._workers = workers
        self._queue: asyncio.Queue[AnalysisJob] = asyncio.Queue()
        self._tasks: list[asyncio.Task[None]] = []

    async def enqueue(self, job: AnalysisJob) -> None:
        """접수만 한다. 실행 시점은 소비자가 정한다."""
        self._queue.put_nowait(job)

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._consume(), name=f"analysis-worker-{i}")
            for i in range(self._workers)
        ]

    async def stop(self) -> None:
        """남은 잡을 마저 처리하고 소비자를 정리한다."""
        await self._queue.join()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []

    async def _consume(self) -> None:
        while True:
            job = await self._queue.get()
            try:
                await self._handler(job)
            except Exception:
                # 한 잡의 실패가 소비자를 죽이면 이후 잡이 전부 멈춘다.
                logger.exception("분석 잡 처리 실패: analysis_id=%s", job.analysis_id)
            finally:
                self._queue.task_done()
```

- [ ] **Step 4: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_queue.py -q`
Expected: PASS — 4 passed

- [ ] **Step 5: 커밋**

```bash
git add src/heymoa_ai/infrastructure/queue.py tests/unit/test_queue.py
git commit -m "feat(analysis): in-process 잡 큐

핸들러를 주입받아 큐가 use case를 모르게 한다.
핸들러 예외가 소비자를 죽이지 않는다 — 죽으면 이후 잡이 전부 멈춘다."
```

---

### Task 4: 엔드포인트와 배선

**Files:**
- Create: `src/heymoa_ai/presentation/schemas/analyses.py`
- Create: `src/heymoa_ai/presentation/api/analyses.py`
- Create: `src/heymoa_ai/presentation/di.py`
- Modify: `src/heymoa_ai/presentation/app.py`
- Modify: `src/heymoa_ai/infrastructure/config.py`
- Test: `tests/e2e/test_analyses.py`, `tests/e2e/__init__.py`

**Interfaces:**
- Consumes: `AnalysisJob`·`JobSegment` (Task 1), `HttpNotifier` (Task 2), `InProcessQueue` (Task 3)
- Produces: `POST /internal/v1/analyses` → 202 `{"analysisId": ..., "status": "ACCEPTED"}`, `app.state.queue`

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/e2e/__init__.py`: 빈 파일.

`tests/e2e/test_analyses.py`:

```python
"""요청 접수부터 callback까지. analyzer만 스텁이고 나머지는 실물이다."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import create_app

RESULT = AnalysisResult(overview="# 개요", action_items="- 배포", insights="- 느림")

PAYLOAD = {
    "analysisId": "01JABCDEFGHIJ",
    "noteId": "01JNOTE000001",
    "callbackUrl": "http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ",
    "language": "ko",
    "participants": ["민수"],
    "segments": [
        {"text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200, "speaker": "민수"}
    ],
}


class StubAnalyzer:
    def __init__(self) -> None:
        self.called = asyncio.Event()

    async def analyze(self, transcript: object) -> AnalysisResult:
        self.called.set()
        return RESULT


@pytest.fixture
def callbacks() -> list[httpx.Request]:
    return []


@pytest.fixture
def client(callbacks: list[httpx.Request]) -> TestClient:
    def handler(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(204)

    app = create_app(Settings())
    app.state.analyzer_override = StubAnalyzer()
    app.state.transport_override = httpx.MockTransport(handler)
    return TestClient(app)


def test_전사를_보내면_202가_즉시_돌아온다(client: TestClient) -> None:
    with client:
        response = client.post("/internal/v1/analyses", json=PAYLOAD)

    assert response.status_code == 202
    assert response.json() == {"analysisId": "01JABCDEFGHIJ", "status": "ACCEPTED"}


def test_잠시_뒤_결과가_callback으로_간다(
    client: TestClient, callbacks: list[httpx.Request]
) -> None:
    with client:
        client.post("/internal/v1/analyses", json=PAYLOAD)

    assert len(callbacks) == 1
    body = callbacks[0].read().decode()
    assert '"status":"SUCCEEDED"' in body.replace(" ", "")
    assert "개요" in body


def test_계약에_없는_필드는_422다(client: TestClient) -> None:
    with client:
        response = client.post("/internal/v1/analyses", json={**PAYLOAD, "extra": 1})

    assert response.status_code == 422


def test_필수_필드가_없으면_422다(client: TestClient) -> None:
    payload = {k: v for k, v in PAYLOAD.items() if k != "segments"}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 422
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/e2e/test_analyses.py -q`
Expected: FAIL — 404 (라우터가 없다)

- [ ] **Step 3: inbound 스키마를 쓴다**

`src/heymoa_ai/presentation/schemas/analyses.py`:

```python
"""server → 우리 요청의 wire 포맷.

계약: contracts/heymoa-ai.openapi.yml의 CreateAnalysisRequest.
analysisId·noteId는 13자 TSID 문자열이다 — UUID가 아니다.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from heymoa_ai.application.dto.analysis import AnalysisJob, JobSegment

__all__ = ["AnalysisAcceptedResponse", "CreateAnalysisRequest", "TranscriptSegmentIn"]


class _Wire(BaseModel):
    """계약에 없는 필드가 들어오면 거부한다."""

    model_config = ConfigDict(extra="forbid")


class TranscriptSegmentIn(_Wire):
    text: str
    startMs: int = Field(ge=0)  # noqa: N815 — 계약이 camelCase다
    endMs: int = Field(ge=0)  # noqa: N815
    speaker: str | None = None


class CreateAnalysisRequest(_Wire):
    analysisId: str  # noqa: N815
    noteId: str  # noqa: N815
    callbackUrl: str  # noqa: N815
    language: str | None = None
    participants: list[str] = Field(default_factory=list)
    segments: list[TranscriptSegmentIn]

    def to_job(self) -> AnalysisJob:
        return AnalysisJob(
            analysis_id=self.analysisId,
            note_id=self.noteId,
            callback_url=self.callbackUrl,
            language=self.language,
            participants=tuple(self.participants),
            segments=tuple(
                JobSegment(
                    text=s.text, start_ms=s.startMs, end_ms=s.endMs, speaker=s.speaker
                )
                for s in self.segments
            ),
        )


class AnalysisAcceptedResponse(BaseModel):
    analysisId: str  # noqa: N815
    status: Literal["ACCEPTED"] = "ACCEPTED"
```

- [ ] **Step 4: 라우터를 쓴다**

`src/heymoa_ai/presentation/api/analyses.py`:

```python
"""분석 접수. 큐에 넣고 바로 202를 준다 — 분석을 기다리지 않는다."""

from fastapi import APIRouter, Request, status

from heymoa_ai.presentation.schemas.analyses import (
    AnalysisAcceptedResponse,
    CreateAnalysisRequest,
)

router = APIRouter(prefix="/internal/v1", tags=["Analyses"])


@router.post(
    "/analyses",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AnalysisAcceptedResponse,
    summary="분석 잡 접수",
)
async def create_analysis(
    payload: CreateAnalysisRequest, request: Request
) -> AnalysisAcceptedResponse:
    await request.app.state.queue.enqueue(payload.to_job())
    return AnalysisAcceptedResponse(analysisId=payload.analysisId)
```

- [ ] **Step 5: 설정에 LLM 항목을 추가한다**

`src/heymoa_ai/infrastructure/config.py`의 `Settings`에 필드를 더한다:

```python
    database_url: str = DEFAULT_DATABASE_URL
    db_echo: bool = False

    llm_provider: Literal["openai", "vllm", "bedrock"] = "openai"
    llm_model: str = "gpt-5"
    llm_base_url: str | None = None
    """vLLM일 때만 쓴다. OpenAI 호환 엔드포인트라 주소만 바꾸면 된다."""
    openai_api_key: str = ""

    analysis_workers: int = 2
    """동시 LLM 요청은 이 값 × 3이다. rate limit을 보고 조정한다."""
    callback_timeout_seconds: float = 10.0
```

파일 맨 위에 `from typing import Literal`을 추가한다.

- [ ] **Step 6: DI 조립을 쓴다**

`src/heymoa_ai/presentation/di.py`:

```python
"""구현을 아는 유일한 곳. 갈아끼울 때 바뀌는 것도 여기뿐이다."""

import httpx

from heymoa_ai.application.use_cases.run_analysis import RunAnalysis
from heymoa_ai.domain.ports.analysis import AnalysisResultStore, TranscriptAnalyzer
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.infrastructure.heymoa_server.notifier import HttpNotifier
from heymoa_ai.infrastructure.queue import InProcessQueue

__all__ = ["build_analysis_queue", "build_http_client"]


class _NullStore:
    """멱등성 캐시가 붙기 전까지 쓰는 자리. Task 6에서 PgResultStore로 바뀐다."""

    async def get(self, analysis_id: str) -> None:
        return None

    async def save(self, analysis_id: str, result: object) -> None:
        return None


def build_http_client(
    settings: Settings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.callback_timeout_seconds, transport=transport)


def build_analysis_queue(
    settings: Settings,
    analyzer: TranscriptAnalyzer,
    client: httpx.AsyncClient,
    results: AnalysisResultStore | None = None,
) -> InProcessQueue:
    use_case = RunAnalysis(
        analyzer=analyzer,
        results=results or _NullStore(),
        notifier=HttpNotifier(client),
    )
    return InProcessQueue(use_case, workers=settings.analysis_workers)
```

- [ ] **Step 7: 앱에 배선한다**

`src/heymoa_ai/presentation/app.py`의 `lifespan`과 `create_app`을 고친다:

```python
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """커넥션 풀과 큐 소비자의 수명을 앱 수명에 묶는다.

    엔진 생성은 커넥션을 열지 않으므로 DB가 죽어 있어도 기동은 된다 — 의도한 것이다.
    """
    settings: Settings = app.state.settings
    engine = create_engine(settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)

    client = build_http_client(settings, getattr(app.state, "transport_override", None))
    app.state.http_client = client
    analyzer = app.state.analyzer_override
    queue = build_analysis_queue(settings, analyzer, client)
    app.state.queue = queue
    await queue.start()
    try:
        yield
    finally:
        await queue.stop()
        await client.aclose()
        await engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(
        title="Heymoa AI Internal API",
        version="1.0.0",
        description="heymoa-server → heymoa-ai 내부 API. 브라우저·외부 트래픽은 도달하지 않는다.",
        lifespan=lifespan,
    )
    app.state.settings = settings or Settings()
    app.state.analyzer_override = None
    app.state.transport_override = None
    app.include_router(health.router)
    app.include_router(analyses.router)
    return app
```

import에 다음을 더한다:

```python
from heymoa_ai.presentation.api import analyses, health
from heymoa_ai.presentation.di import build_analysis_queue, build_http_client
```

`analyzer_override`가 `None`이면 Task 5에서 실제 analyzer로 채운다. 지금은 테스트가 항상 주입한다.

- [ ] **Step 8: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/e2e/test_analyses.py -q`
Expected: PASS — 4 passed

`test_잠시_뒤_결과가_callback으로_간다`가 실패하면 `with client:` 블록을 벗어날 때 `queue.stop()`이 남은 잡을 기다리는지 확인한다. `stop()`은 `queue.join()`을 먼저 부른다.

- [ ] **Step 9: 전체 검증과 커밋**

Run: `uv run ruff check . && uv run ruff format . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -q`

```bash
git add src/heymoa_ai/presentation src/heymoa_ai/infrastructure/config.py tests/e2e
git commit -m "feat(analysis): POST /internal/v1/analyses 접수와 202 응답

라우터는 큐에 넣고 바로 끊는다. 조립은 di.py 한 곳에만 있어서
실행 수단을 갈아낄 때 라우터도 use case도 안 바뀐다."
```

---

### Task 5: LangGraph 분석 그래프

**Files:**
- Create: `src/heymoa_ai/infrastructure/llm.py`
- Create: `src/heymoa_ai/infrastructure/analysis/__init__.py`
- Create: `src/heymoa_ai/infrastructure/analysis/prompts.py`
- Create: `src/heymoa_ai/infrastructure/analysis/graph.py`
- Modify: `src/heymoa_ai/presentation/app.py`
- Test: `tests/unit/test_prompts.py`, `tests/integration/test_analysis_graph.py`

**Interfaces:**
- Consumes: `Transcript`·`AnalysisResult` (Task 1), `Settings` (Task 4)
- Produces: `CachedPrompt(prefix, instruction)`, `LangGraphAnalyzer(model)` — `TranscriptAnalyzer`를 만족한다, `build_chat_model(settings)`

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_prompts.py`:

```python
"""프롬프트 순서가 캐시를 결정한다. transcript가 뒤로 가면 접두 공유가 깨진다."""

from heymoa_ai.infrastructure.analysis.prompts import ACTION_ITEMS, INSIGHTS, OVERVIEW
from heymoa_ai.infrastructure.llm import CachedPrompt


def test_transcript가_앞이고_지시가_뒤다() -> None:
    prompt = CachedPrompt(prefix="전사 본문", instruction="개요를 써라")

    text = prompt.render()

    assert text.index("전사 본문") < text.index("개요를 써라")


def test_지시가_달라도_접두는_같다() -> None:
    """접두가 갈리면 OpenAI 캐시가 안 먹는다."""
    a = CachedPrompt(prefix="전사 본문", instruction="개요").render()
    b = CachedPrompt(prefix="전사 본문", instruction="할 일").render()

    boundary = a.index("개요")
    assert a[:boundary] == b[:boundary]


def test_지시문_셋은_서로_다르다() -> None:
    assert len({OVERVIEW, ACTION_ITEMS, INSIGHTS}) == 3


def test_지시문은_markdown을_요구한다() -> None:
    for instruction in (OVERVIEW, ACTION_ITEMS, INSIGHTS):
        assert "markdown" in instruction.lower()
```

`tests/integration/test_analysis_graph.py`:

```python
"""그래프가 세 항목을 병렬로 만드는가. 모델은 가짜라 과금되지 않는다."""

import asyncio

import pytest

from heymoa_ai.domain.entities.analysis import Transcript, TranscriptSegment
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer

TRANSCRIPT = Transcript(
    segments=(TranscriptSegment(text="배포 스크립트 고치자", start_ms=0, end_ms=1200, speaker="민수"),),
    language="ko",
    participants=("민수",),
)


class FakeModel:
    """지시문 끝부분으로 어느 노드인지 구분해서 다른 답을 준다."""

    def __init__(self, delay: float = 0.0, fail_on: str | None = None) -> None:
        self.delay = delay
        self.fail_on = fail_on
        self.calls: list[str] = []
        self.attempts = 0

    async def ainvoke(self, prompt: str) -> object:
        self.attempts += 1
        await asyncio.sleep(self.delay)
        for tag in ("개요", "할 일", "인사이트"):
            if tag in prompt:
                self.calls.append(tag)
                if self.fail_on == tag:
                    raise RuntimeError("rate limit")
                return type("Msg", (), {"content": f"# {tag}"})()
        raise AssertionError(f"알 수 없는 프롬프트: {prompt[-80:]}")


async def test_세_항목이_전부_채워진다() -> None:
    result = await LangGraphAnalyzer(FakeModel()).analyze(TRANSCRIPT)

    assert result.overview == "# 개요"
    assert result.action_items == "# 할 일"
    assert result.insights == "# 인사이트"


async def test_세_노드가_동시에_돈다() -> None:
    model = FakeModel(delay=0.2)

    loop = asyncio.get_running_loop()
    started = loop.time()
    await LangGraphAnalyzer(model).analyze(TRANSCRIPT)
    elapsed = loop.time() - started

    assert len(model.calls) == 3
    assert elapsed < 0.5, f"순차로 돌면 0.6초를 넘는다 (실제 {elapsed:.2f}s)"


async def test_한_노드가_계속_실패하면_그래프가_예외로_끝난다() -> None:
    model = FakeModel(fail_on="인사이트")

    with pytest.raises(Exception):
        await LangGraphAnalyzer(model).analyze(TRANSCRIPT)

    assert model.attempts > 3, "재시도가 걸려 있어야 한다"
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_prompts.py tests/integration/test_analysis_graph.py -q`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: 의존성을 추가한다**

Run: `uv add langchain-openai`

- [ ] **Step 4: 프롬프트 경계를 쓴다**

`src/heymoa_ai/infrastructure/llm.py`:

```python
"""LLM 호출의 provider 경계.

캐시 경계를 **데이터로** 표현한다 — 문자열 하나로 넘기면 어디까지가 재사용 구간인지
어댑터가 알 수 없다. OpenAI는 접두를 자동으로 캐시하고, Bedrock은 그 자리에
cachePoint를 꽂아야 한다.

vLLM은 어댑터가 0개다 — OpenAI 호환 엔드포인트라 base_url만 다르다.
"""

from dataclasses import dataclass

from langchain_openai import ChatOpenAI

from heymoa_ai.infrastructure.config import Settings

__all__ = ["CachedPrompt", "build_chat_model"]


@dataclass(frozen=True, slots=True)
class CachedPrompt:
    """prefix는 여러 호출이 공유하는 구간(전사), instruction은 항목별 지시다.

    **순서를 바꾸면 캐시가 한 번도 안 먹는다** — OpenAI는 가장 긴 공통 접두만 캐시한다.
    """

    prefix: str
    instruction: str

    def render(self) -> str:
        return f"{self.prefix}\n\n---\n\n{self.instruction}"


def build_chat_model(settings: Settings) -> ChatOpenAI:
    """openai와 vllm이 같은 클라이언트를 쓴다. bedrock은 어댑터가 생길 때 갈라진다."""
    if settings.llm_provider == "bedrock":
        raise NotImplementedError(
            "Bedrock 어댑터는 아직 없다. cachePoint 삽입이 필요하다 — docs/roadmap.md 참고"
        )
    return ChatOpenAI(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=settings.openai_api_key or None,  # type: ignore[arg-type]
        timeout=120,
    )
```

- [ ] **Step 5: 지시문 셋을 쓴다**

`src/heymoa_ai/infrastructure/analysis/__init__.py`: 빈 파일.

`src/heymoa_ai/infrastructure/analysis/prompts.py`:

```python
"""항목별 지시문. 전사는 여기 없다 — CachedPrompt의 prefix로 앞에 붙는다.

계약이 markdown 문자열을 요구하므로 structured output을 쓰지 않는다.
모델이 뱉은 markdown이 그대로 callback payload가 된다.
"""

__all__ = ["ACTION_ITEMS", "INSIGHTS", "OVERVIEW"]

OVERVIEW = """위 회의 전사를 읽고 **개요**를 markdown으로 써라.

- 무엇에 대한 회의였고 무엇이 정해졌는지 3~5문장
- 제목을 붙이지 마라. 본문만 쓴다
- 전사에 없는 내용을 지어내지 마라"""

ACTION_ITEMS = """위 회의 전사에서 **할 일**을 markdown 목록으로 뽑아라.

- `- ` 로 시작하는 항목 목록. 각 항목은 한 줄
- 담당자가 분명하면 항목 안에 이름을 적어라 (예: `- 민수: 배포 스크립트 수정`)
- 실행할 일이 없으면 빈 문자열을 반환하라. 없는 일을 만들지 마라"""

INSIGHTS = """위 회의 전사에서 **인사이트**를 markdown 목록으로 뽑아라.

- 드러난 문제, 리스크, 결정의 근거처럼 나중에 다시 볼 가치가 있는 것
- `- ` 로 시작하는 항목 목록
- 없으면 빈 문자열을 반환하라. 할 일과 겹치는 내용을 반복하지 마라"""
```

- [ ] **Step 6: 그래프를 쓴다**

`src/heymoa_ai/infrastructure/analysis/graph.py`:

```python
"""분석 그래프 — 세 항목을 동시에 만든다.

노드가 서로 다른 state 키를 쓰므로 reducer가 필요 없다.
checkpointer를 달지 않는다 — 일회성 실행이라 저장할 상태가 없다.
"""

from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from heymoa_ai.domain.entities.analysis import AnalysisResult, Transcript
from heymoa_ai.infrastructure.analysis.prompts import ACTION_ITEMS, INSIGHTS, OVERVIEW
from heymoa_ai.infrastructure.llm import CachedPrompt

__all__ = ["LangGraphAnalyzer"]

RETRY = RetryPolicy(max_attempts=3, backoff_factor=2.0, jitter=True)
NODE_TIMEOUT = 180.0


class ChatModel(Protocol):
    async def ainvoke(self, prompt: str) -> Any: ...


class _State(TypedDict, total=False):
    transcript: str
    overview: str
    action_items: str
    insights: str


class LangGraphAnalyzer:
    def __init__(self, model: ChatModel) -> None:
        self._model = model
        self._graph = self._build()

    async def analyze(self, transcript: Transcript) -> AnalysisResult:
        final = await self._graph.ainvoke({"transcript": transcript.to_markdown()})
        return AnalysisResult(
            overview=final.get("overview", ""),
            action_items=final.get("action_items", ""),
            insights=final.get("insights", ""),
        )

    def _build(self) -> Any:
        graph: StateGraph[_State, None, _State, _State] = StateGraph(_State)
        for key, instruction in (
            ("overview", OVERVIEW),
            ("action_items", ACTION_ITEMS),
            ("insights", INSIGHTS),
        ):
            graph.add_node(
                key,
                self._make_node(key, instruction),
                retry_policy=RETRY,
                timeout=NODE_TIMEOUT,
            )
            graph.add_edge(START, key)
            graph.add_edge(key, END)
        return graph.compile()

    def _make_node(self, key: str, instruction: str) -> Any:
        async def node(state: _State) -> _State:
            prompt = CachedPrompt(prefix=state["transcript"], instruction=instruction)
            message = await self._model.ainvoke(prompt.render())
            return {key: str(message.content).strip()}  # type: ignore[misc]

        node.__name__ = key
        return node
```

- [ ] **Step 7: 앱에 실제 analyzer를 배선한다**

`src/heymoa_ai/presentation/app.py`의 `lifespan`에서 한 줄을 고친다:

```python
    analyzer = app.state.analyzer_override or LangGraphAnalyzer(build_chat_model(settings))
```

import를 더한다:

```python
from heymoa_ai.infrastructure.analysis.graph import LangGraphAnalyzer
from heymoa_ai.infrastructure.llm import build_chat_model
```

- [ ] **Step 8: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_prompts.py tests/integration/test_analysis_graph.py -q`
Expected: PASS — 7 passed

`test_세_노드가_동시에_돈다`가 실패하면 `add_edge(START, key)`가 세 노드 전부에 걸려 있는지 확인한다. 노드를 체인으로 이으면 순차 실행이 된다.

- [ ] **Step 9: 전체 검증과 커밋**

Run: `uv run ruff check . && uv run ruff format . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -q`

```bash
git add src/heymoa_ai/infrastructure/llm.py src/heymoa_ai/infrastructure/analysis src/heymoa_ai/presentation/app.py tests/unit/test_prompts.py tests/integration/test_analysis_graph.py pyproject.toml uv.lock
git commit -m "feat(analysis): LangGraph fan-out 분석 그래프

세 항목이 서로 의존하지 않아 같은 super-step에서 동시에 돈다.
전사를 프롬프트 앞에 두어 세 호출이 캐시 접두를 공유한다 — 순서를 바꾸면 캐시가 안 먹는다."
```

---

### Task 6: 멱등성

**Files:**
- Create: `migrations/versions/0002_analysis_results.py`
- Create: `src/heymoa_ai/infrastructure/store/__init__.py`
- Create: `src/heymoa_ai/infrastructure/store/analysis_result.py`
- Modify: `src/heymoa_ai/presentation/di.py`
- Modify: `src/heymoa_ai/presentation/app.py`
- Test: `tests/integration/test_analysis_result_store.py`

**Interfaces:**
- Consumes: `AnalysisResult` (Task 1), `Base` (`infrastructure/db.py`), `build_analysis_queue` (Task 4)
- Produces: `PgResultStore(session_factory)` — `AnalysisResultStore`를 만족한다

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/integration/test_analysis_result_store.py`:

```python
"""멱등성 캐시. 같은 analysisId가 두 번 오면 분석을 다시 돌리지 않는다."""

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import pytest

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.store.analysis_result import PgResultStore

RESULT = AnalysisResult(overview="# 개요", action_items="- 배포", insights="")


@pytest.fixture
async def store(migrated: str):
    engine = create_async_engine(migrated)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield PgResultStore(factory)
    await engine.dispose()


async def test_저장한_결과를_그대로_돌려준다(store: PgResultStore) -> None:
    await store.save("01JAAAAAAAAAA", RESULT)

    assert await store.get("01JAAAAAAAAAA") == RESULT


async def test_없는_id는_None이다(store: PgResultStore) -> None:
    assert await store.get("01JZZZZZZZZZZ") is None


async def test_같은_id로_두_번_저장해도_터지지_않는다(store: PgResultStore) -> None:
    second = AnalysisResult(overview="# 다시", action_items="", insights="")

    await store.save("01JBBBBBBBBBB", RESULT)
    await store.save("01JBBBBBBBBBB", second)

    stored = await store.get("01JBBBBBBBBBB")
    assert stored is not None
    assert stored.overview == "# 다시"


async def test_빈_문자열도_그대로_보관된다(store: PgResultStore) -> None:
    await store.save("01JCCCCCCCCCC", AnalysisResult("", "", ""))

    assert await store.get("01JCCCCCCCCCC") == AnalysisResult("", "", "")
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/integration/test_analysis_result_store.py -q`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: 마이그레이션을 쓴다**

`migrations/versions/0002_analysis_results.py`:

```python
"""분석 결과 보관 (멱등성 캐시)

server가 워치독으로 같은 analysisId를 재요청할 때 다시 분석하지 않기 위한 것이다.
잡의 상태 머신이 아니다 — 그건 heymoa-server 소유다.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_results",
        sa.Column("analysis_id", sa.String(32), primary_key=True),
        sa.Column("overview", sa.Text(), nullable=False),
        sa.Column("action_items", sa.Text(), nullable=False),
        sa.Column("insights", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("analysis_results")
```

- [ ] **Step 4: 저장소를 쓴다**

`src/heymoa_ai/infrastructure/store/__init__.py`: 빈 파일.

`src/heymoa_ai/infrastructure/store/analysis_result.py`:

```python
"""멱등성 캐시 구현.

upsert를 쓰는 이유 — 워치독 재요청과 원래 잡이 겹쳐서 둘 다 끝나는 경합이 가능하다.
그때 두 번째 저장이 터지면 callback이 안 나간다.
"""

from sqlalchemy import Text, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.db import Base

__all__ = ["AnalysisResultRow", "PgResultStore"]


class AnalysisResultRow(Base):
    __tablename__ = "analysis_results"

    analysis_id: Mapped[str] = mapped_column(primary_key=True)
    overview: Mapped[str] = mapped_column(Text)
    action_items: Mapped[str] = mapped_column(Text)
    insights: Mapped[str] = mapped_column(Text)


class PgResultStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get(self, analysis_id: str) -> AnalysisResult | None:
        async with self._session_factory() as session:
            row = await session.scalar(
                select(AnalysisResultRow).where(AnalysisResultRow.analysis_id == analysis_id)
            )
        if row is None:
            return None
        return AnalysisResult(
            overview=row.overview, action_items=row.action_items, insights=row.insights
        )

    async def save(self, analysis_id: str, result: AnalysisResult) -> None:
        values = {
            "analysis_id": analysis_id,
            "overview": result.overview,
            "action_items": result.action_items,
            "insights": result.insights,
        }
        statement = insert(AnalysisResultRow).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=[AnalysisResultRow.analysis_id],
            set_={k: v for k, v in values.items() if k != "analysis_id"},
        )
        async with self._session_factory() as session:
            await session.execute(statement)
            await session.commit()
```

- [ ] **Step 5: DI에서 `_NullStore`를 걷어낸다**

`src/heymoa_ai/presentation/di.py`에서 `_NullStore` 클래스를 지우고 `build_analysis_queue`의 `results` 파라미터를 필수로 바꾼다:

```python
def build_analysis_queue(
    settings: Settings,
    analyzer: TranscriptAnalyzer,
    client: httpx.AsyncClient,
    results: AnalysisResultStore,
) -> InProcessQueue:
    use_case = RunAnalysis(analyzer=analyzer, results=results, notifier=HttpNotifier(client))
    return InProcessQueue(use_case, workers=settings.analysis_workers)
```

`src/heymoa_ai/presentation/app.py`의 `lifespan`에서 저장소를 넘긴다:

```python
    store = PgResultStore(app.state.session_factory)
    queue = build_analysis_queue(settings, analyzer, client, store)
```

import를 더한다:

```python
from heymoa_ai.infrastructure.store.analysis_result import PgResultStore
```

- [ ] **Step 6: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/integration/test_analysis_result_store.py -q`
Expected: PASS — 4 passed

- [ ] **Step 7: 멱등성 e2e를 더한다**

DB가 필요하므로 `tests/e2e/`가 아니라 `tests/integration/test_analyses_idempotency.py`에 새로 만든다.
`migrated` fixture(`tests/integration/conftest.py`)가 마이그레이션까지 끝난 DB URL을 준다.

```python
"""접수부터 callback까지, 같은 요청이 두 번 왔을 때. DB가 실물이라 integration이다."""

import httpx
from fastapi.testclient import TestClient

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import create_app

RESULT = AnalysisResult(overview="# 개요", action_items="- 배포", insights="")

PAYLOAD = {
    "analysisId": "01JIDEM000001",
    "noteId": "01JNOTE000001",
    "callbackUrl": "http://server/internal/v1/callbacks/analyses/01JIDEM000001",
    "segments": [{"text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200}],
}


class CountingAnalyzer:
    def __init__(self) -> None:
        self.count = 0

    async def analyze(self, transcript: object) -> AnalysisResult:
        self.count += 1
        return RESULT


def test_같은_analysisId를_두_번_보내면_분석은_한_번만_돈다(migrated: str) -> None:
    callbacks: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(204)

    analyzer = CountingAnalyzer()
    app = create_app(Settings(database_url=migrated))
    app.state.analyzer_override = analyzer
    app.state.transport_override = httpx.MockTransport(handler)

    with TestClient(app) as client:
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202

    assert analyzer.count == 1, "두 번째는 보관된 결과를 쓴다"
    assert len(callbacks) == 2, "그래도 callback은 두 번 나간다 — 계약이 재발송을 요구한다"
```

두 요청이 같은 소비자에서 순서대로 처리돼야 이 테스트가 성립한다. `analysis_workers`가
기본 2라 경합이 가능하면 `Settings(database_url=migrated, analysis_workers=1)`로 고정한다.

- [ ] **Step 8: 전체 검증과 커밋**

Run: `uv run ruff check . && uv run ruff format . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -q`

```bash
git add migrations src/heymoa_ai/infrastructure/store src/heymoa_ai/presentation tests/integration
git commit -m "feat(analysis): 멱등성 캐시

server 워치독이 같은 analysisId를 재요청해도 LLM을 다시 부르지 않는다.
upsert를 쓰는 이유는 재요청과 원래 잡이 겹쳐 둘 다 끝나는 경합이 가능해서다."
```

---

## 마무리

- [ ] `docs/superpowers/specs/2026-07-22-analysis-epic-design.md`의 3장 port 표에서 `AnalysisQueue`를 `application/ports/`로 고친다 — `AnalysisJob`을 받으므로 domain에 둘 수 없다
- [ ] PR을 열고 본문에 `Closes APP-96`을 적는다
- [ ] `convention` CI 잡과 `check` 잡이 둘 다 통과하는지 확인한다
