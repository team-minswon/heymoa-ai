# 에러 계약과 API 문서화 정리

내부 API의 에러가 설계돼 있지 않다. 커스텀 예외 0개, exception handler 0개,
검증 실패는 계약이 요구하는 400 + `ErrorResponse` 대신 FastAPI 기본 422 + `{"detail":[...]}`로 나간다.
같은 공백을 agent-chat(APP-76)이 그대로 반복하기 전에 닫는다.

계약 원본: `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml`

## 지금 어긋나 있는 것

| 무엇 | 계약 | 실제 | 위치 |
|---|---|---|---|
| 검증 실패 응답 | 400 + `ErrorResponse{code,message}` | 422 + `{"detail":[...]}` | handler 없음 |
| 멱등성 | 진행 중이든 완료됐든 새 작업을 만들지 않는다 | 진행 중 중복이 큐에 또 들어가 분석이 두 번 돈다 | `api/analyses.py:20`, `infrastructure/queue.py:27` |
| 에러 코드 | `LLM_PROVIDER_ERROR` / `TIMEOUT` 등 | `except Exception` → 전부 `LLM_PROVIDER_ERROR` | `use_cases/run_analysis.py:33` |
| operationId | `createAnalysis` | 자동 생성 `create_analysis_internal_v1_analyses_post` | `api/analyses.py:17` |
| 필드 description | 전부 있음 | 요청 스키마 0개 | `schemas/analyses.py:16-29` |

## 설계

### 1. 공통 내부 라우터 팩토리

```python
# presentation/api/__init__.py
def internal_router(*, tags: list[str]) -> APIRouter:
    return APIRouter(prefix="/internal/v1", tags=tags,
                     responses={400: {"model": ErrorResponse}})
```

`/internal/v1` 문자열이 라우터마다 복제되던 것과, 400을 데코레이터에 손으로 붙이던 것을 한 곳으로 모은다.
agent-chat은 이 팩토리만 쓰면 400이 문서에 자동으로 뜬다.

`/health`는 계약 밖 경로라 이 팩토리를 쓰지 않는다.

### 2. `ErrorResponse`와 validation handler

`schemas/errors.py`에 `ErrorResponse{code, message}`.
`app.py`에 `RequestValidationError` handler 하나 — 422를 **400**으로 바꾸고 `ErrorResponse`로 감싼다.

에러 코드 상수는 한 파일에 모은다: `INVALID_REQUEST`, `LLM_PROVIDER_ERROR`, `TIMEOUT`.
지금 `run_analysis.py:10`에 흩어져 있는 문자열을 여기로 옮긴다.

### 3. 에러 코드 매핑 — 예외 클래스는 만들지 않는다

`run_analysis.py`의 `except Exception` 하나를 둘로 나눈다.

```python
except TimeoutError as exc:  # asyncio 타임아웃
    code = TIMEOUT
except Exception as exc:
    code = LLM_PROVIDER_ERROR
```

분기가 둘뿐이라 예외 계층은 YAGNI다. 셋째 분기가 생기면 그때 세운다.

`INVALID_TRANSCRIPT`는 만들지 않는다 — 빈 전사·잘못된 시간은 pydantic이 요청 시점에 잡아 400으로 끝나므로
콜백으로 나갈 경로가 없다.

### 4. 멱등성 — 진행 중 dedup

`InProcessQueue`에 `_inflight: set[str]`. `enqueue`에서 이미 있으면 버리고, `_consume`의 `finally`에서 제거한다.

완료된 건의 재요청은 기존 멱등성 캐시(`run_analysis.py:25`)가 콜백을 재발송하므로 그대로 둔다.
진행 중 dedup + 완료 캐시 = 계약 문구와 정확히 일치한다.

단일 프로세스 가정이다. `ponytail:` 주석으로 천장을 남긴다 — 인스턴스가 늘면 DB advisory lock.

### 5. swagger를 스키마가 만들게 한다

- 계약 yml의 필드 description을 pydantic `Field(description=...)`로 옮긴다
- 요청·응답 모델에 example 하나씩 (`json_schema_extra`)
- `operation_id="createAnalysis"` 명시
- `AnalysisAcceptedResponse`가 `_Wire`를 상속하게 고친다 (지금은 `BaseModel`이라 `extra="forbid"`가 빠져 있다)
- `schemas/analyses.py`의 `_Wire`와 `schemas/chat_events.py`의 `_Event`를 `schemas/base.py` 하나로 합친다

### 6. 계약 대조 테스트

생성된 OpenAPI와 `../docs`의 계약 yml을 대조하는 테스트 하나 — path·operationId·응답 status code 집합만 비교한다.
이게 없으면 다음에 또 어긋난다.

schemathesis는 쓰지 않는다. SSE 스트림을 검증하지 못해서 agent-chat에는 어차피 못 쓰고,
지금 필요한 건 "계약에 있는 경로가 다 있고 코드가 맞나" 하나뿐이다.

## 만들지 않는 것

| 무엇 | 왜 |
|---|---|
| 콜백 실패 재시도 | heymoa-server 워치독이 타임아웃 → 재요청 → 캐시 히트 → 콜백 재발송으로 이미 복구한다. 재시도 큐는 같은 일을 두 번 한다 |
| FastAPI `callbacks=` 선언 | 콜백 계약은 `../docs`의 yml에 이미 있다. 복사하면 두 곳이 어긋난다 |
| 커스텀 예외 계층 | 분기가 둘뿐이다 |
| `TranscriptSegmentIn`/`JobSegment`/`TranscriptSegment` 통합 | 레이어 경계 때문에 생긴 의도된 중복이고 에러 계약과 무관하다 |

## 검증

- 계약에 없는 필드 → **400** + `{"code":"INVALID_REQUEST","message":...}` (지금은 422)
- 같은 `analysisId`를 분석이 끝나기 전에 두 번 → analyzer 호출 1회, 202는 두 번
- 생성 OpenAPI의 path·operationId 집합이 계약과 일치
- 기존 e2e·멱등성 테스트가 그대로 통과 (422를 기대하는 단언은 400으로 갱신)
