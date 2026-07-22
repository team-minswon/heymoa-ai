# 시스템 구조

heymoa-ai가 어디에 있고 무엇을 소유하는지, 안에서 레이어가 어떻게 나뉘는지.
개별 흐름은 [분석 시퀀스](analysis-sequence.md), 테이블은 [ERD](erd.md)에 있다.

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

| 엔드포인트 | 응답 | 상태 |
|---|---|---|
| `POST /internal/v1/analyses` | 202 + callback | 구현됨 (APP-96) |
| `POST /internal/v1/agent-chats/{chatId}/messages` | SSE 스트림 | 미구현 |
| `GET /health` | 200 | 구현됨 |

## 레이어

```mermaid
flowchart TB
    P["presentation<br/>FastAPI 라우터 · wire 스키마 · DI"]
    I["infrastructure<br/>LangGraph · OpenAI · Postgres · httpx"]
    AP["application<br/>use case · DTO · 큐 port"]
    D["domain<br/>엔티티 · port"]

    P --> I
    P --> AP
    I --> AP
    AP --> D
    I --> D
```

의존은 안쪽으로만 흐른다. `pyproject.toml`의 import-linter 계약이 강제하고
`uv run lint-imports`가 검사한다.

| 레이어 | 넣는 것 | 금지 |
|---|---|---|
| `domain` | 순수 dataclass, Protocol | 외부 라이브러리 전부 |
| `application` | use case, queue payload | fastapi · langgraph · sqlalchemy · httpx |
| `infrastructure` | 어댑터 구현 | presentation import |
| `presentation` | 라우터, wire 스키마, 조립 | — |

**`domain`과 `application`은 프레임워크를 모른다.** 그래서 LangGraph를 걷어내거나
FastAPI를 바꿔도 안쪽이 안 바뀐다. 이게 이 구조에서 가장 값이 나가는 부분이다.

## 모듈 배치

```
src/heymoa_ai/
├── domain/
│   ├── entities/analysis.py        Transcript · TranscriptSegment · AnalysisResult
│   └── ports/analysis.py           TranscriptAnalyzer · AnalysisResultStore · AnalysisNotifier
├── application/
│   ├── dto/analysis.py             AnalysisJob · JobSegment
│   ├── ports/queue.py              AnalysisQueue
│   └── use_cases/run_analysis.py   RunAnalysis
├── infrastructure/
│   ├── analysis/graph.py           LangGraphAnalyzer
│   ├── analysis/sections.py        Section · SECTIONS
│   ├── llm.py                      CachedPrompt · build_chat_model
│   ├── queue.py                    InProcessQueue
│   ├── heymoa_server/notifier.py   HttpNotifier
│   ├── heymoa_server/schemas.py    SucceededCallback · FailedCallback
│   ├── store/analysis_result.py    PgResultStore · AnalysisResultRow
│   ├── config.py                   Settings
│   └── db.py                       Base · create_engine
└── presentation/
    ├── api/analyses.py             POST /internal/v1/analyses
    ├── api/health.py               GET /health
    ├── schemas/analyses.py         CreateAnalysisRequest (inbound)
    ├── schemas/chat_events.py      SSE 이벤트 6종
    ├── di.py                       조립
    └── app.py                      FastAPI 앱 + lifespan
```

**`AnalysisQueue`만 `application/ports/`에 있다.** `AnalysisJob`(application DTO)을 받으므로
domain에 두면 domain이 application을 import하게 되어 방향이 뒤집힌다.

## wire 스키마가 두 곳에 있는 이유

```mermaid
flowchart LR
    S1[heymoa-server] -->|요청| P["presentation/schemas/<br/>CreateAnalysisRequest"]
    I["infrastructure/heymoa_server/schemas.py<br/>SucceededCallback"] -->|callback| S2[heymoa-server]
```

들어오는 것과 나가는 것이 갈린다. callback을 보내는 건 infrastructure인데
infrastructure는 presentation을 import할 수 없다. 둘 다 원본은
[`../docs/contracts/`](https://github.com/team-minswon/docs/tree/main/contracts)다.

## 설정

| 키 | 기본값 | 쓰는 곳 |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://heymoa:heymoa@localhost:5432/heymoa_ai` | 엔진 |
| `LLM_PROVIDER` | `openai` | `build_chat_model` |
| `LLM_MODEL` | `gpt-5` | 같음 |
| `LLM_BASE_URL` | 없음 | vLLM일 때만 |
| `OPENAI_API_KEY` | 빈 문자열 | **없으면 분석이 실패한다** |
| `ANALYSIS_WORKERS` | 2 | 큐 소비자 수 = 동시 실행 상한 |
| `CALLBACK_TIMEOUT_SECONDS` | 10 | httpx 클라이언트 |
