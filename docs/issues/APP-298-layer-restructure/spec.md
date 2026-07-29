# 레이어 기준 최상위 재배치

## 문제

APP-263이 최상위를 슬라이스(`analysis`·`chat`·`platform`)로 뒤집었다. 원래 문제 제기는
"코드가 레이어별로 안 나뉘어 있다"였는데 그 축을 건드리지 않았다.

| 레이어 | analysis | chat |
|---|---|---|
| `domain` | 110줄 | 134줄 |
| `application` | 111줄 | **24줄** |
| `api` | 247줄 | 376줄 |
| `adapters` | 532줄 | **2042줄** |

chat의 `application`은 락 하나를 잡고 위임할 뿐이고, 턴 흐름 전체가 `adapters/graph.py`
398줄 안에 있다. `LangGraphChatAgent` 한 클래스가 스트리밍·승인 대기·그래프 조립·도구
필터링·노드 본체·라우팅 여섯을 한다. 역할별 Agent나 서브그래프를 붙일 자리가 없다.

공통 영역도 못 모았다. 에러 코드 상수만 `platform/contract.py`에 모았고 예외→코드 매핑은
두 곳에 각자 있다. heymoa-server를 부르는 httpx 클라이언트가 조회용·콜백용 두 벌이다.
`PgEmbeddingStore`는 구체 클래스인 채로 두 슬라이스가 직접 쓴다.

## 목표 구조

`src/heymoa_ai/`를 없애고 `src/` 바로 밑에 레이어 넷을 둔다. 슬라이스 폴더는 두지 않는다.

```
src/
├── domain/            프레임워크 zero
│   ├── entities/
│   ├── value_objects/
│   ├── exceptions.py
│   └── repositories/          인터페이스만
├── application/
│   ├── use_cases/
│   ├── dto/
│   ├── ports/
│   └── policies/              profile·section·context·도구 상한
├── infrastructure/
│   ├── persistence/  llm/  graph/  tools/  http/  observability/  config/
└── presentation/
    ├── api/v1/routers/  schemas/
    ├── dependencies.py
    └── app.py                 진입점
```

**`adapters`라는 이름은 남기지 않는다.** 2574줄이 성격별로 흩어진다. "port 구현체"라는
뜻이었는데 실제로는 "다른 칸에 안 들어가는 것"의 통이 됐고, 이름을 `infrastructure`로
바꿔 그대로 옮기면 통이 이름만 바뀐다.

| 지금 `adapters`에 있는 것 | 줄 | 가는 곳 |
|---|---|---|
| 도구 provider (`linear` 663 등) | 약 1000 | `infrastructure/tools/` |
| 그래프 둘 | 682 | `infrastructure/graph/` |
| 승인 정책 + 인메모리 저장소 | 218 | 정책은 `application/`, 저장소는 `infrastructure/` |
| profile · section · context · 도구 상한 | 331 | `application/policies/` |
| heymoa-server 클라이언트 · notifier | 124 | `infrastructure/http/` |
| 임베딩 · 청킹 · 큐 · 결과 저장 | 나머지 | `infrastructure/persistence/` 등 |

`policies/`는 원 트리에 없는 칸이다. "어떤 역할이 어떤 프롬프트와 도구를 쓰나", "분석
섹션이 무엇이고 무엇에 의존하나"는 도메인 규칙도 기술 상세도 아니다. 지금은 갈 곳이
없어서 `adapters`에 있고, 그게 `adapters`가 잡동사니가 된 원인이다. 칸을 안 주면
`infrastructure/graph/` 옆에 다시 쌓인다.

```mermaid
flowchart TD
    P[presentation<br/>FastAPI·SSE·스키마] --> A
    I[infrastructure<br/>LangGraph·httpx·SQLAlchemy] --> A
    A[application<br/>use_cases·ports·policies] --> D[domain<br/>entities·exceptions·repositories]
    I --> D
```

## 단계별 안

여섯 단계다. 앞의 둘은 기계적이고 뒤로 갈수록 판단이 들어간다. 각 단계가 커밋 하나 이상이고,
**이동 커밋과 로직 커밋을 절대 섞지 않는다.**

### 1. 폴더 이동과 빌드 설정

순수한 전치다. `git mv` 뒤 import 경로만 치환한다. 로직 0줄.

| 현재 | 목표 |
|---|---|
| `*/domain/` | `domain/` |
| `*/application/` | `application/` (`ports`는 `application/ports/`로 합침) |
| `*/api/` | `presentation/` |
| `analysis/adapters/graph.py`, `chat/adapters/graph.py` | `infrastructure/graph/` |
| `chat/adapters/tools/` | `infrastructure/tools/` |
| `chat/adapters/server/`, `analysis/adapters/notifier.py` | `infrastructure/http/` |
| `platform/db/` | `infrastructure/persistence/` |
| `platform/llm/`, `platform/observability/`, `platform/config/` | 같은 이름으로 `infrastructure/` 밑 |
| `platform/bootstrap/di.py` | `infrastructure/config/di.py` |
| `platform/bootstrap/app.py`, `platform/web/` | `presentation/` |
| `platform/contract.py` | `domain/exceptions.py`로 흡수 (3단계) |

같이 바뀌는 곳은 넷이다.

```
pyproject.toml:64   packages = 네 폴더
pyproject.toml:120  pythonpath = [".", "src"]
pyproject.toml:132  root_package → root_packages 네 개
Dockerfile:33       진입점 → presentation.app:app
```

import-linter는 `root_packages` 복수를 지원한다. 다만 **네 폴더에 `__init__.py`가
있어야 한다**. namespace 패키지면 거부한다(`use_cases.py:233`).

계약은 이렇게 다시 쓴다. 슬라이스 독립 계약은 지운다. 슬라이스 폴더가 없어져서 표현할
대상이 사라지고, 지금 규모에서 그 벽이 막을 사고가 없다.

```toml
type = "layers"
layers = ["presentation", "infrastructure", "application", "domain"]

type = "forbidden"
source_modules = ["domain", "application"]
forbidden_modules = ["fastapi", "langgraph", "langchain_core", "sqlalchemy", "httpx", "psycopg"]
```

### 2. 정책을 `application/policies/`로

`profiles.py`(101) · `sections.py`(56) · `context.py`(70) · `tools/spec.py`(54)를 올린다.

**걸리는 것 하나.** `profiles.py`가 `tools/registry.py`의 `PROVIDERS`를 참조한다.
registry는 infrastructure라 그대로 올리면 의존이 거꾸로 선다.

뒤집는다. provider 키 집합만 `application/policies/tools.py`에 두고, infrastructure의
registry가 그 키로 구현을 등록한다. profile은 키만 알고 도구 객체는 모른다.

`ContextStrategy`는 이미 `ContextReader` Protocol만 보고 있어서 그대로 올라간다.
다만 반환 타입에 쓰이는 `NoteContext`·`WorkspaceNote`가 `chat/adapters/server/schemas.py`의
wire 모델이다. 이건 `application/dto/`로 옮긴다.

### 3. `DomainError` 계열과 에러 코드 부착

지금은 상수만 모여 있고 매핑이 두 곳에 있다.

```python
# analysis/adapters/notifier.py:48
code = TIMEOUT if isinstance(failure, AnalysisTimeoutError) else LLM_PROVIDER_ERROR
# chat/adapters/events.py:47-54   isinstance 사슬 넷
```

예외가 자기 코드를 갖게 한다.

```python
# domain/exceptions.py
class DomainError(Exception):
    code: ClassVar[str] = "INTERNAL"

class ContextUnavailableError(DomainError):
    code = "CONTEXT_UNAVAILABLE"
```

그러면 매핑이 한 줄이 된다. `exc.code if isinstance(exc, DomainError) else INTERNAL`.

**진짜 일은 감싸는 쪽이다.** 지금 `events.py`는 `GraphRecursionError`나 httpx 예외를
보고 분류한다. 그 판정은 infrastructure의 경계(클라이언트·그래프 실행부)로 옮겨서,
바깥 예외가 `DomainError`로 바뀐 뒤에만 안쪽으로 올라오게 한다.

### 4. `PgEmbeddingStore`를 repository 뒤로

지금 `chat/adapters/tools/types.py`가 `PgEmbeddingStore`를 타입으로 받는다. 두 슬라이스가
공용 **구현체**를 통해 붙어 있다. 저장소 파일 하나에 이만큼 섞여 있다.

| 무엇 | 성격 | 옮길 곳 |
|---|---|---|
| `SearchHit`, `TranscriptChunk` | 값 객체 | `domain/value_objects/transcript.py` |
| `DIMENSIONS = 1536` | 임베딩 모델에 딸린 값 | 임베딩 설정 옆 |
| "워크스페이스 경계" | 접근 제어 규칙인데 docstring에만 있음 | `domain/`의 함수로 |
| `count()` | 테스트·점검용 | 삭제 |
| advisory lock 경위 6줄 | 장애 기록 | `docs/decisions/` ADR |

```python
# domain/repositories/transcript_embeddings.py
class TranscriptEmbeddings(Protocol):
    async def replace(self, note_id: str, chunks: Sequence[TranscriptChunk]) -> None: ...
    async def search(self, ...) -> list[SearchHit]: ...
```

`DIMENSIONS`은 `EMBEDDING_MODEL` 설정과 갈라질 수 있다. 지금은 모델을 바꿔도 차원이
안 맞는 것을 코드가 못 막는다. 기동 시점 검사를 하나 단다.

`__all__`에 `TranscriptChunk`가 빠져 있는데 `chunking.py`가 그것을 import한다. 공개면
표시가 이미 실제와 어긋나 있다.

### 5. heymoa-server 클라이언트 합치기

조회(`HttpContextClient` 67줄)와 콜백(`notifier` 57줄)이 같은 서버·같은 `X-Internal-Token`·
같은 `/internal` 경로인데 공유하는 건 헤더 상수 한 줄뿐이다.

**port는 합치지 않는다.** 부르는 쪽이 다르다. 채팅은 읽고 분석은 쓴다. 하나로 묶으면
각자 안 쓰는 메서드를 보게 된다(ISP).

합치는 건 구현이다. `infrastructure/http/heymoa_server.py`에 인증 헤더·타임아웃·예외를
`DomainError`로 바꾸는 것을 갖는 얇은 base를 두고, 조회와 콜백이 그것을 쓴다.
콜백의 origin 검사(`same_origin`)는 도메인 규칙이라 그대로 `domain/`에 남는다.

### 6. `graph.py`에서 use case 추출

이 단계가 원래 목적이다. 앞의 다섯은 여기 오려고 하는 것이다.

지금 `LangGraphChatAgent.stream`/`_events`가 하는 일 가운데 LangGraph 특유가 아닌 것이 있다.
턴 이벤트 순서(시작 → 델타 → 종료), 승인 루프, 델타를 이어붙인 전문, 락. 이건 use case다.

포트를 이렇게 자른다. 승인 재개가 여러 번의 실행에 걸쳐 같은 설정을 써야 해서 세션 하나가 필요하다.

```python
# application/ports/agent.py
class TurnSession(Protocol):
    """한 턴의 실행. 승인으로 여러 번 재개될 수 있다."""
    def run(self, resume: ApprovalDecision | None) -> AsyncIterator[ChatTurnEvent]: ...
    async def pending_approval(self) -> ApprovalRequest | None: ...

class AgentRunner(Protocol):
    def session(self, turn: ChatTurn) -> TurnSession: ...
```

use case가 순서를 소유한다.

```mermaid
sequenceDiagram
    participant U as SendChatMessage<br/>(application)
    participant S as TurnSession<br/>(infrastructure)
    participant A as ApprovalRegistry

    U->>U: 락 획득, TurnStarted 발행
    loop 승인이 있는 동안
        U->>S: run(resume)
        S-->>U: TextDelta · ToolStarted · ToolFinished
        U->>S: pending_approval()
        S-->>U: ApprovalRequest 또는 None
        U->>A: register → wait
        A-->>U: decision
    end
    U->>U: TurnFinished(content=델타 이어붙임)
```

infrastructure에 남는 것은 그래프 조립(`_build`), 노드 둘(`_agent`·`_tools`), 라우팅,
그리고 LangGraph 스트림을 도메인 이벤트로 바꾸는 변환이다. `aget_state`·`Command(resume=)`
같은 API가 `TurnSession` 뒤로 숨는다.

**checkpoint 스키마는 안 건드린다.** `ChatState`의 키를 바꾸면 진행 중인 대화가 전부 깨진다.
이번 단계는 코드 배치만 바꾸고 state 모양은 그대로 둔다.

### 7. presentation 정리

폴더를 옮겨도 그대로 따라오는 문제가 일곱이다.

| 무엇 | 어디 | 어떻게 |
|---|---|---|
| 라우터 178줄 중 절반이 전송 계층 | `chat/api/routes.py:104-176` | `_Source`·`_frames`·keepalive를 `presentation/sse.py`로 |
| 에러 응답 만드는 방법이 셋 | 핸들러 / 직접 `JSONResponse` / SSE 이벤트 | `DomainError`만 던지고 핸들러가 전부 변환 |
| 프레임워크 예외 위조 | `analysis/api/routes.py:29-38` | `RequestValidationError` 수동 생성 삭제 |
| 같은 규칙이 두 곳 | `same_origin`이 라우트와 notifier | use case로 올려 한 벌 |
| DI가 문자열 키 + `getattr` | `*/api/deps.py` | 컨테이너 하나를 `Depends`로 |
| OpenAPI monkey-patch | `errors/handlers.py:57` | 라우터 기본 `responses`로 대체 시도 |
| 로깅이 라우트 안 | 접수 로그, 버린 행 경고 | use case로 |

원인은 하나다. presentation이 "HTTP를 도메인으로 옮기는 번역"과 "계약을 맞추려고
프레임워크와 싸우는 보정"을 겸하고 있고, 두 번째가 흩어져 있어 엔드포인트마다 다시 쓴다.

### 8. 테스트를 소스 트리 미러링으로

`tests/unit/`이 40여 파일 평평하고 conftest가 없다. `_deps` 같은 헬퍼가 파일마다 복제돼
있고 `test_linear_tools.py`가 861줄이다.

```
tests/unit/{domain,application,infrastructure,presentation}/
tests/unit/conftest.py      공용 fixture
```

**base test 클래스는 만들지 않는다.** pytest는 상속이 아니라 `conftest.py`의 fixture로
공통을 준다. 디렉터리 계층이 곧 상속 계층이고, 하위 conftest가 같은 이름으로 override한다.

### 9. 코드에 박힌 상수를 설정으로

환경마다 달라지는 값은 이미 `settings.py`에 나가 있다. 남은 것은 타임아웃류다.

```
REQUEST_TIMEOUT=120  NODE_TIMEOUT=180  EMBED_TIMEOUT=60  RECURSION_LIMIT  keepalive 15
```

같은 값의 기본값이 두 곳에 있는 것도 여기서 지운다.

```
settings.py:160   approval_timeout_seconds  default=300.0
approval.py:16    DEFAULT_TIMEOUT = 300.0
```

**프롬프트는 yml로 빼지 않는다.** 이미 Langfuse에 있어서 코드와 이중 관리 중이고, yml을
더하면 삼중이 된다. 원본을 하나로 정하는 것은 APP-292가 갖는다. profile 정의도 빼지
않는다. `ProfileKey`가 `Literal`이라 지금은 mypy가 오타를 잡는데 yml이면 런타임으로 내려간다.

### 10. 장애 경위를 ADR로

`graph.py`가 설명 53%(코드 234줄, 설명 123줄)로 레포 규칙의 "찾아볼 선"을 넘는다.
`embeddings.py`의 advisory lock 6줄, `search`의 APP-78 결정 9줄도 같은 부류다.
코드에는 링크 한 줄만 남기고 경위와 되돌리는 조건은 `docs/decisions/`로 옮긴다.

## 일부러 안 하는 것

| 무엇 | 왜 |
|---|---|
| 서브그래프 | 지금 세 profile이 같은 루프라 나누면 사본 셋이 된다. 노드 구성이 실제로 갈릴 때 한다 |
| 역할별 모델 | `AgentProfile`에 필드 하나면 되는데, 어떤 역할을 둘지 먼저 정해야 한다 |
| 인메모리 상태를 Redis로 | 단일 인스턴스 전제가 깨지는 시점에 한다. 지금은 전제를 코드에 드러내는 것까지만 |
| 도구 결과 요약·절삭 | 별개 관심사. 토큰이 문제로 관측되면 한다 |

## 되돌리는 조건

레이어 최상위가 실패했다고 판단할 신호는 하나다. **`application/`이 다시 비고
`infrastructure/graph/`가 다시 400줄을 넘으면** 배치가 아니라 다른 것이 문제였던 것이다.
그때는 폴더를 되돌리지 말고 왜 흐름이 그래프로 다시 흘러들어갔는지를 먼저 적는다.
