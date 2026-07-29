# 시스템 구조

heymoa-ai가 어디에 있고 무엇을 소유하는지, 안에서 레이어가 어떻게 나뉘는지.
개별 흐름은 [분석 시퀀스](analysis-sequence.md), 테이블은 [ERD](erd.md)에 있다.

> **언제 이 문서를 고치나**
>
> 레이어가 늘거나 줄 때, 폴더가 생기거나 없어질 때, 엔드포인트가 늘 때, 새 환경변수가
> 생길 때. **파일 하나가 추가되는 것으로는 안 고친다** — 아래 배치는 폴더까지만 적고,
> 그 폴더 목록이 실제와 같은지를 `tests/unit/test_architecture_doc.py`가 지킨다.
> 파일 목록은 아무도 안 지킨다. 그건 `find src -name '*.py'`가 할 일이다.

## 3-서비스 구도

```mermaid
flowchart LR
    U([유저]) --> W[heymoa-web<br/>Next.js]
    W -->|"REST · SSE"| S[heymoa-server<br/>Kotlin Spring]
    S -->|"POST /internal/v1/*"| A[heymoa-ai<br/>FastAPI + LangGraph]
    A -->|"callback"| S
    A -->|"tool 호출"| EXT[(Linear · GitHub)]
    S --- SDB[(heymoa DB)]
    A --- ADB[(heymoa_ai DB)]
```

**heymoa-server가 유일한 public edge다.** 브라우저는 heymoa-ai에 직접 닿지 않아서
우리는 인증도 CORS도 갖지 않는다.

| 소유자 | 무엇 |
|---|---|
| heymoa-server | 유저·워크스페이스·노트, 잡 상태와 재시도·워치독, OAuth refresh token |
| heymoa-ai | 파생 데이터만 — 분석 결과 캐시, LangGraph checkpoint, 임베딩 |

**우리 DB가 통째로 사라져도 server 데이터로 전부 다시 만들 수 있어야 한다.**
그래서 cross-database 쿼리를 금지하고 데이터는 API payload로만 오간다.

## 우리가 구현하는 엔드포인트

| 엔드포인트 | 응답 | 무엇 |
|---|---|---|
| `POST /internal/v1/analyses` | `202` | 접수만 하고 결과는 callback으로 (APP-96) |
| `POST /internal/v1/agent-chats/{chatId}/messages` | `200` | SSE 스트림 (APP-76·102·108) |
| `POST /internal/v1/agent-chats/{chatId}/approvals/{approvalId}` | `204` | 쓰기 도구 승인·거절 (APP-79) |
| `GET /health` | `200` | — |

**이 표는 `tests/unit/test_architecture_doc.py`가 지킵니다** — 메서드·경로·성공 상태코드
셋을 앱이 실제로 여는 것과 맞춥니다. 에러 응답까지는 안 봅니다. 그건 계약 대조가 할 일이고
`tests/unit/test_contract_parity.py`(REST)·`test_chat_event_contract.py`(SSE)에 있습니다.

## 레이어

```mermaid
flowchart TB
    API["api<br/>FastAPI 라우터 · wire 스키마 · 의존"]
    AD["adapters<br/>LangGraph · OpenAI · Postgres · httpx"]
    AP["application<br/>use case · DTO"]
    D["domain<br/>엔티티 · port · 규칙"]

    API --> AD --> AP --> D
    API --> AP
    AD --> D
```

**레이어는 슬라이스 안에 있다.** `analysis`와 `chat`이 각자 네 겹을 갖고,
계약이 슬라이스마다 따로 걸린다.

의존은 안쪽으로만 흐른다. `pyproject.toml`의 import-linter 계약이 강제하고
`uv run lint-imports`가 검사한다.

**각 레이어에 무엇을 넣는지는 [`writing-code.md`](../../harness/v003-2026-07-25/rules/writing-code.md)가
정한다.** 여기 옮겨 적으면 두 곳이 갈라진다. 그 문서의 판정 흐름도가 원본이다.

계약 둘이 걸려 있다.

| 계약 | 무엇을 막나 |
|---|---|
| `독립` | `analysis`와 `chat`이 서로를 import하는 것 |
| `layers` × 2 | 슬라이스 안에서 바깥 레이어가 안쪽에서 import되는 것 |
| `platform은 슬라이스를 모른다` | 공용이 특정 슬라이스에 묶이는 것 |
| `forbidden` | `domain`·`application`이 fastapi·langgraph·langchain_core·sqlalchemy·httpx·psycopg를 아는 것 |

**마지막이 가장 값이 나간다.** LangGraph를 걷어내거나 FastAPI를 바꿔도 안쪽이 안 바뀐다.

## 모듈 배치

**폴더까지만 적는다.** 파일 목록을 손으로 옮겨 적으면 반드시 갈라진다 — 이 문서가 넉 달간
멈춰 있었던 것이 그래서다. 폴더가 생기거나 없어질 때만 여기를 고치고, 그 일치는
`tests/unit/test_architecture_doc.py`가 지킨다.

```
src/heymoa_ai/
├── analysis/            전사를 받아 요약하고 callback으로 돌려준다
│   ├── domain/          전사·결과 엔티티 · port · 행 폐기 판정 · origin 비교
│   ├── application/     RunAnalysis · 큐 payload와 port
│   ├── adapters/        LangGraph 그래프 · 섹션 · 청킹 · 임베딩 · 저장소 · notifier · 큐
│   └── api/             라우터 · 요청 스키마 · 의존
├── chat/                한 턴을 받아 SSE로 흘린다
│   ├── domain/          턴·이벤트 엔티티 · 승인 port · profile 판정
│   ├── application/     SendChatMessage
│   ├── adapters/        LangGraph 그래프 · profile · 승인 · 컨텍스트 · TSID
│   │   ├── server/      heymoa-server 내부 조회 클라이언트와 응답 모델
│   │   └── tools/       도구 spec · 레지스트리 · HTTP 공용
│   │       └── providers/   Linear · GitHub · 노트 · 전사
│   └── api/             라우터 · 스키마 · SSE 이벤트 · 매퍼 · 의존
└── platform/            두 슬라이스가 다 쓰는 것만
    ├── config/          설정 · AWS 시크릿
    ├── db/              엔진 · 임베딩 저장소
    ├── llm/             모델 클라이언트 · 프롬프트 · 그래프 실행 자원
    ├── observability/   로그 · 메트릭 · 트레이싱
    ├── web/             슬라이스가 같이 쓰는 웹 조각 — 라우터 · 내부 인증 헤더 · 헬스
    │   └── errors/      에러 응답 스키마 · 핸들러
    └── bootstrap/       FastAPI 앱 · 조립 · app.state 컨테이너
```

계약 에러 코드는 `platform/contract.py`에 있다. **web 밖에 두는 이유**는 use case가 실패를
그 코드로 분류하지 않게 하려는 것이다 — 도메인 실패를 그대로 넘기고 계약 코드로 옮기는 것은
어댑터(`notifier`)가 한다.

**슬라이스는 서로를 모른다.** 채팅을 고칠 때 `chat/` 하나만 열면 되는 근거가 그것이고,
`lint-imports`의 `독립` 계약이 강제한다. 슬라이스는 `platform`을 알지만 그 반대는 없다.

**단 하나의 예외가 `platform/bootstrap/`이다.** 조립 루트는 둘을 다 알아야 조립할 수 있다.
그것만 떼어 둔 이유는, `web` 전체를 계약에서 빼면 공용 web 모듈이 슬라이스를 import해도
안 잡히기 때문이다 (PR #72 리뷰 1회차 P2).

**`platform/`에 한쪽만 쓰는 것이 셋 넘게 쌓이면 축이 틀린 것이다.** 그때는 파일을 옮기지
말고 멈춰서 관심 영역을 다시 그어라.

**`AnalysisQueue`가 `domain`이 아니라 `application`에 있다.** `AnalysisJob`(application DTO)을
받으므로 domain에 두면 방향이 뒤집힌다.

`chat/application/`에 파일이 하나뿐인데도 폴더로 둔다. **레이어는 개념 묶음이 아니라 계약의
단위**라서, 슬라이스 둘이 같은 네 겹을 갖지 않으면 `lint-imports` 계약을 슬라이스마다
다르게 읽어야 한다.

## wire 스키마가 두 곳에 있는 이유

```mermaid
flowchart LR
    S1[heymoa-server] -->|요청| P["analysis/api/schemas.py<br/>CreateAnalysisRequest"]
    I["analysis/adapters/callbacks.py<br/>chat/adapters/server/schemas.py"] -->|"callback · 조회"| S2[heymoa-server]
```

우리가 **받는 요청**은 `api/`에, 우리가 **거는 호출**은 `adapters/`에 있다. 방향이 다르고
레이어가 다르다. 나가는 것은 슬라이스별로 갈라져 있다 — 분석은 callback, 채팅은 컨텍스트 조회.

둘 다 원본은 [`../docs/contracts/`](https://github.com/team-minswon/docs/tree/main/develop/MVP1/contracts)다.

## 설정

영역별로 나뉘어 있고(APP-272) 각 영역이 자기 이름으로 환경변수를 직접 읽는다.

**기본값의 원본은 코드다** (`platform/config/settings.py`). [`.env.example`](../../.env.example)은
운영자가 복사해 시작하는 파일이고 **키를 하나도 빠뜨리지 않는 것까지만** 보장한다 —
그 보장은 `tests/unit/test_config.py`가 지킨다. 값이 갈릴 수 있으니 기본값을 확인할 때는
코드를 봐라.

| 영역 | 무엇 |
|---|---|
| `DatabaseSettings` | 접속 URL · SQL 에코 |
| `LlmSettings` | provider · 모델 · 키 · 추론 강도 |
| `ObservabilitySettings` | 로그 레벨·경로 · Langfuse |
| `ServerSettings` | heymoa-server 주소 · 내부 토큰 · callback 타임아웃 |
| `RuntimeSettings` | 분석 워커 수 · 승인 대기 상한 |

시크릿은 `APP_ENV=prod`일 때만 AWS Secrets Manager에서 읽고, **환경변수가 그것을 덮는다** —
잘못된 시크릿을 재배포 없이 고칠 자리다.
