# 에러 계약 (APP-99) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** payload 검증에 실패하면 계약대로 400 + `ErrorResponse{code, message}`를 돌려주고, 콜백 에러 코드를 `LLM_PROVIDER_ERROR` 하나로 뭉개지 않는다.

**Architecture:** exception handler 하나가 FastAPI의 `RequestValidationError`를 가로채 422를 400으로 바꾼다. 400 응답의 문서화는 공통 라우터 팩토리가 라우터 단위로 한 번만 선언한다 — 엔드포인트 데코레이터에 `responses`를 손으로 붙이지 않는다. 커스텀 예외 계층은 만들지 않는다.

**Tech Stack:** FastAPI, pydantic v2, pytest

설계: `docs/superpowers/specs/2026-07-22-error-contract-design.md`
계약 원본: `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml`

## Global Constraints

- 브랜치는 `fix/app-99/error-contract` — `app-` 접두 필수
- 커밋 메시지에 Linear 키를 넣지 않는다. 한국어 평어로 쓴다
- 레이어 의존은 안쪽으로만. `presentation` → `application` 은 허용, 반대는 금지
- 매 태스크 커밋 전에 전부 통과해야 한다:
  `uv run ruff check .` / `uv run ruff format .` / `uv run mypy` / `uv run lint-imports --cache-dir .cache/import-linter` / `uv run pytest`
- 계약이 요구하는 에러 body는 `{"code": str, "message": str}` 두 필드뿐이다. 필드를 더하지 않는다
- 스키마 camelCase 필드에는 `# noqa: N815` 를 붙인다 (기존 관례)

## File Structure

| 파일 | 책임 |
|---|---|
| `src/heymoa_ai/application/errors.py` (신규) | 계약 에러 코드 상수. presentation·application 양쪽이 같은 문자열을 쓰게 하는 단일 출처 |
| `src/heymoa_ai/presentation/schemas/errors.py` (신규) | `ErrorResponse` wire 모델 |
| `src/heymoa_ai/presentation/errors.py` (신규) | `RequestValidationError` → 400 handler |
| `src/heymoa_ai/presentation/api/__init__.py` (수정) | `internal_router()` 팩토리 |
| `src/heymoa_ai/presentation/api/analyses.py` (수정) | 팩토리 사용 |
| `src/heymoa_ai/presentation/app.py` (수정) | handler 등록 |
| `src/heymoa_ai/application/use_cases/run_analysis.py` (수정) | `TimeoutError` 분기 |

---

### Task 1: 검증 실패를 400 + ErrorResponse로 바꾼다

**Files:**
- Create: `src/heymoa_ai/application/errors.py`
- Create: `src/heymoa_ai/presentation/schemas/errors.py`
- Create: `src/heymoa_ai/presentation/errors.py`
- Modify: `src/heymoa_ai/presentation/app.py:44-56`
- Modify: `src/heymoa_ai/application/use_cases/run_analysis.py:10`
- Test: `tests/unit/test_error_handler.py` (신규)

**Interfaces:**
- Consumes: 없음
- Produces:
  - `heymoa_ai.application.errors.INVALID_REQUEST: str` = `"INVALID_REQUEST"`
  - `heymoa_ai.application.errors.LLM_PROVIDER_ERROR: str` = `"LLM_PROVIDER_ERROR"`
  - `heymoa_ai.application.errors.TIMEOUT: str` = `"TIMEOUT"`
  - `heymoa_ai.presentation.schemas.errors.ErrorResponse` — 필드 `code: str`, `message: str`
  - `heymoa_ai.presentation.errors.validation_error_handler(request: Request, exc: Exception) -> JSONResponse`

- [ ] **Step 1: 실패하는 테스트를 쓴다**

핸들러만 격리해서 본다. `create_app`의 lifespan은 DB·LLM 클라이언트를 만들기 때문에 여기서 쓰지 않는다.

`tests/unit/test_error_handler.py`:

```python
"""검증 실패 응답이 계약(400 + ErrorResponse)과 맞는지 본다."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from heymoa_ai.presentation.errors import validation_error_handler


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str


def _client() -> TestClient:
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    @app.post("/probe")
    async def probe(body: _Body) -> dict[str, str]:
        return {"name": body.name}

    return TestClient(app)


def test_필수_필드가_없으면_400이다() -> None:
    response = _client().post("/probe", json={})

    assert response.status_code == 400


def test_응답_body가_code와_message_두_필드다() -> None:
    response = _client().post("/probe", json={})

    assert set(response.json()) == {"code", "message"}
    assert response.json()["code"] == "INVALID_REQUEST"


def test_message에_어느_필드가_문제인지_담긴다() -> None:
    response = _client().post("/probe", json={})

    assert "name" in response.json()["message"]


def test_계약에_없는_필드도_400이다() -> None:
    response = _client().post("/probe", json={"name": "민수", "extra": 1})

    assert response.status_code == 400
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_error_handler.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'heymoa_ai.presentation.errors'`

- [ ] **Step 3: 에러 코드 상수를 만든다**

`src/heymoa_ai/application/errors.py`:

```python
"""계약이 정하는 에러 코드. presentation과 application이 같은 문자열을 쓰게 한다.

계약: ../docs/contracts/heymoa-ai.openapi.yml
"""

__all__ = ["INVALID_REQUEST", "LLM_PROVIDER_ERROR", "TIMEOUT"]

INVALID_REQUEST = "INVALID_REQUEST"
LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"
TIMEOUT = "TIMEOUT"
```

- [ ] **Step 4: `ErrorResponse`를 만든다**

`src/heymoa_ai/presentation/schemas/errors.py`:

```python
"""에러 응답의 wire 포맷. 계약의 ErrorResponse와 필드가 같아야 한다."""

from pydantic import BaseModel

__all__ = ["ErrorResponse"]


class ErrorResponse(BaseModel):
    code: str
    message: str
```

- [ ] **Step 5: handler를 만든다**

`src/heymoa_ai/presentation/errors.py`:

```python
"""FastAPI 기본 검증 응답(422 + detail 배열)을 계약의 400 + ErrorResponse로 바꾼다."""

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.status import HTTP_400_BAD_REQUEST

from heymoa_ai.application.errors import INVALID_REQUEST
from heymoa_ai.presentation.schemas.errors import ErrorResponse

__all__ = ["validation_error_handler"]


def _describe(exc: RequestValidationError) -> str:
    """어느 필드가 왜 걸렸는지 한 줄로 합친다. pydantic 원본 구조는 밖으로 내보내지 않는다."""
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in exc.errors()
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # starlette의 handler 시그니처가 Exception을 요구해서 여기서 좁힌다.
    assert isinstance(exc, RequestValidationError)
    body = ErrorResponse(code=INVALID_REQUEST, message=_describe(exc))
    return JSONResponse(status_code=HTTP_400_BAD_REQUEST, content=body.model_dump())
```

- [ ] **Step 6: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_error_handler.py -v`
Expected: PASS 4건

- [ ] **Step 7: 앱에 handler를 등록한다**

`src/heymoa_ai/presentation/app.py`의 import 블록에 더한다:

```python
from fastapi.exceptions import RequestValidationError

from heymoa_ai.presentation.errors import validation_error_handler
```

`create_app` 안, `app.state.settings = ...` 바로 앞에 한 줄 더한다:

```python
    app.add_exception_handler(RequestValidationError, validation_error_handler)
```

- [ ] **Step 8: `run_analysis.py`가 상수를 공유하게 한다**

`src/heymoa_ai/application/use_cases/run_analysis.py:10`의 `LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"` 줄을 지우고, import 블록에 더한다:

```python
from heymoa_ai.application.errors import LLM_PROVIDER_ERROR
```

`__all__`은 `["RunAnalysis"]` 그대로 둔다.

- [ ] **Step 9: 기존 e2e 단언을 400으로 고친다**

`tests/e2e/test_analyses.py:79-91` 두 테스트의 이름과 단언을 바꾼다:

```python
def test_계약에_없는_필드는_400이다(client: TestClient) -> None:
    with client:
        response = client.post("/internal/v1/analyses", json={**PAYLOAD, "extra": 1})

    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"


def test_필수_필드가_없으면_400이다(client: TestClient) -> None:
    payload = {k: v for k, v in PAYLOAD.items() if k != "segments"}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"
```

`tests/unit/test_run_analysis.py:94`는 `"LLM_PROVIDER_ERROR"`를 문자열 리터럴로 단언하므로 Step 8의 이동에 영향받지 않는다. 그대로 둔다.

- [ ] **Step 10: 전체 검증**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

Expected: 전부 통과. e2e는 Postgres 컨테이너를 띄우므로 느리다.

- [ ] **Step 11: 커밋**

```bash
git add src/heymoa_ai/application/errors.py \
        src/heymoa_ai/presentation/errors.py \
        src/heymoa_ai/presentation/schemas/errors.py \
        src/heymoa_ai/presentation/app.py \
        src/heymoa_ai/application/use_cases/run_analysis.py \
        tests/unit/test_error_handler.py tests/e2e/test_analyses.py
git commit -m "fix(api): 검증 실패를 계약대로 400과 ErrorResponse로 돌려준다"
```

---

### Task 2: 공통 내부 라우터 팩토리

**Files:**
- Modify: `src/heymoa_ai/presentation/api/__init__.py`
- Modify: `src/heymoa_ai/presentation/api/analyses.py:8`
- Test: `tests/unit/test_openapi.py` (신규)

**Interfaces:**
- Consumes: `heymoa_ai.presentation.schemas.errors.ErrorResponse` (Task 1)
- Produces: `heymoa_ai.presentation.api.internal_router(*, tags: list[str]) -> APIRouter` — `prefix="/internal/v1"`, `responses={400: {"model": ErrorResponse}}`가 이미 박힌 라우터

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`app.openapi()`는 lifespan을 타지 않으므로 DB 없이 돈다.

`tests/unit/test_openapi.py`:

```python
"""생성되는 OpenAPI 문서가 계약과 맞는지 본다."""

from typing import Any

import pytest

from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import create_app


@pytest.fixture
def openapi() -> dict[str, Any]:
    return create_app(Settings()).openapi()


def test_분석_접수에_400_응답이_문서화된다(openapi: dict[str, Any]) -> None:
    responses = openapi["paths"]["/internal/v1/analyses"]["post"]["responses"]

    assert "400" in responses


def test_400_응답이_ErrorResponse를_가리킨다(openapi: dict[str, Any]) -> None:
    schema = openapi["paths"]["/internal/v1/analyses"]["post"]["responses"]["400"][
        "content"
    ]["application/json"]["schema"]

    assert schema["$ref"].endswith("/ErrorResponse")


def test_ErrorResponse는_code와_message를_요구한다(openapi: dict[str, Any]) -> None:
    schema = openapi["components"]["schemas"]["ErrorResponse"]

    assert set(schema["required"]) == {"code", "message"}


def test_health는_내부_경로가_아니다(openapi: dict[str, Any]) -> None:
    assert "/health" in openapi["paths"]
    assert "/internal/v1/health" not in openapi["paths"]
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_openapi.py -v`
Expected: 앞의 세 테스트가 FAIL — `KeyError: '400'`. 마지막 하나는 PASS.

- [ ] **Step 3: 팩토리를 만든다**

`src/heymoa_ai/presentation/api/__init__.py` 전체를 갈아끼운다:

```python
"""FastAPI 라우터. 내부 경로는 전부 /internal/v1/ 아래에 둔다."""

from fastapi import APIRouter

from heymoa_ai.presentation.schemas.errors import ErrorResponse

__all__ = ["internal_router"]


def internal_router(*, tags: list[str]) -> APIRouter:
    """내부 API 라우터.

    prefix와 400 응답 문서화를 여기 한 곳에 둔다 — 엔드포인트 데코레이터에
    responses를 손으로 붙이면 실제 응답과 금방 어긋난다.
    """
    return APIRouter(
        prefix="/internal/v1",
        tags=tags,
        responses={400: {"model": ErrorResponse, "description": "payload 검증 실패"}},
    )
```

`/health`는 계약 밖 경로라 이 팩토리를 쓰지 않는다 — `health.py`는 건드리지 않는다.

- [ ] **Step 4: `analyses.py`가 팩토리를 쓰게 한다**

`src/heymoa_ai/presentation/api/analyses.py:1-8`을 바꾼다:

```python
from fastapi import Request, status

from heymoa_ai.presentation.api import internal_router
from heymoa_ai.presentation.schemas.analyses import (
    AnalysisAcceptedResponse,
    CreateAnalysisRequest,
)

router = internal_router(tags=["Analyses"])
```

`APIRouter` import는 더 이상 필요 없으니 지운다. 아래 `@router.post(...)` 블록은 그대로 둔다.

- [ ] **Step 5: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_openapi.py -v`
Expected: PASS 4건

- [ ] **Step 6: 전체 검증**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

Expected: 전부 통과. 특히 `lint-imports`가 통과해야 한다 — `presentation.api`가 `presentation.schemas`를 보는 것은 같은 레이어라 허용된다.

- [ ] **Step 7: 커밋**

```bash
git add src/heymoa_ai/presentation/api/__init__.py \
        src/heymoa_ai/presentation/api/analyses.py \
        tests/unit/test_openapi.py
git commit -m "refactor(api): 내부 라우터 팩토리로 prefix와 400 문서를 모은다"
```

---

### Task 3: 타임아웃을 LLM 오류와 구분한다

**Files:**
- Modify: `src/heymoa_ai/application/use_cases/run_analysis.py:30-37`
- Test: `tests/unit/test_run_analysis.py`

**Interfaces:**
- Consumes: `heymoa_ai.application.errors.TIMEOUT`, `heymoa_ai.application.errors.LLM_PROVIDER_ERROR` (Task 1)
- Produces: 없음

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_run_analysis.py` 끝에 더한다. 기존 `StubAnalyzer`가 `error=`를 받으므로 새 스텁을 만들 필요가 없다. `notifier.failures`는 `(analysis_id, code, message)` 튜플 리스트다.

```python
async def test_타임아웃은_LLM_오류와_다른_코드로_알린다() -> None:
    analyzer = StubAnalyzer(error=TimeoutError("너무 오래 걸렸다"))
    store, notifier = StubStore(), StubNotifier()

    await RunAnalysis(analyzer, store, notifier)(make_job())

    assert store.saved == {}
    assert notifier.failures == [("01JABCDEFGHIJ", "TIMEOUT", "너무 오래 걸렸다")]
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_run_analysis.py -v`
Expected: FAIL — 코드가 `TIMEOUT`이 아니라 `LLM_PROVIDER_ERROR`로 나온다

- [ ] **Step 3: 분기를 나눈다**

`src/heymoa_ai/application/use_cases/run_analysis.py`의 try 블록을 바꾼다:

```python
        try:
            result = await self._analyzer.analyze(job.to_transcript())
        # 어떤 이유로 실패했든 server는 결과를 기다린다. 조용히 끝내면 안 된다.
        except TimeoutError as exc:
            await self._notifier.failed(job.callback_url, job.analysis_id, TIMEOUT, str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            await self._notifier.failed(
                job.callback_url, job.analysis_id, LLM_PROVIDER_ERROR, str(exc)
            )
            return
```

import 블록에 `TIMEOUT`을 더한다:

```python
from heymoa_ai.application.errors import LLM_PROVIDER_ERROR, TIMEOUT
```

`TimeoutError`는 파이썬 3.11부터 `asyncio.TimeoutError`와 같은 객체라 둘 다 잡힌다.

- [ ] **Step 4: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_run_analysis.py -v`
Expected: PASS. 기존 `LLM_PROVIDER_ERROR` 테스트도 계속 통과해야 한다

- [ ] **Step 5: 전체 검증**

```bash
uv run ruff format . && uv run ruff check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

- [ ] **Step 6: 커밋**

```bash
git add src/heymoa_ai/application/use_cases/run_analysis.py tests/unit/test_run_analysis.py
git commit -m "fix(analysis): 타임아웃을 LLM 오류와 다른 코드로 통보한다"
```

---

## 완료 확인

- [ ] `POST /internal/v1/analyses`에 계약에 없는 필드를 보내면 400 + `{"code":"INVALID_REQUEST","message":...}`
- [ ] swagger(`/docs`)에서 400 응답이 `ErrorResponse`로 뜬다
- [ ] `/internal/v1` 문자열이 `presentation/api/__init__.py` 한 곳에만 있다 — `rg -n '"/internal/v1"' src/` 로 확인
- [ ] 타임아웃 실패가 `TIMEOUT` 코드로 콜백된다
- [ ] PR 본문에 `Closes APP-99`
