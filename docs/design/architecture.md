# 시스템 구조

heymoa-ai가 어디에 있고 무엇을 소유하는지, 안에서 레이어가 어떻게 나뉘는지.
실시간 lane 흐름은 [live-lane](live-lane.md), 테이블은 [ERD](erd.md)에 있다.

> **언제 이 문서를 고치나**
>
> 레이어가 늘거나 줄 때, 폴더가 생기거나 없어질 때, 엔드포인트가 늘 때, 새 환경변수가
> 생길 때. **파일 하나가 추가되는 것으로는 안 고친다** — 아래 배치는 폴더까지만 적고,
> 그 폴더 목록은 손으로 지킨다. 대조하던 검사는 v005에서 걷었다.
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
| `POST /internal/v1/agent-chats/{chatId}/messages` | `202` | 접수만 하고 프레임은 Valkey Stream `heymoa:turn:{turnId}` 로 (APP-76·102·108·550) |
| `POST /internal/v1/agent-chats/{chatId}/approvals/{approvalId}/resolve` | `202` | 같은 스트림에 이어 쓴다 (APP-79·550) |
| `GET /health` | `200` | — |

**이 표는 손으로 지킵니다** — 메서드·경로·성공 상태코드
셋을 앱이 실제로 여는 것과 맞춥니다. 에러 응답까지는 안 봅니다. 그건 계약 대조가 할 일이고
`tests/unit/presentation/test_contract.py`(REST)·`chatbot/test_sse_events.py`(스트림 이벤트)에 있습니다.

## 레이어

```mermaid
flowchart TB
    M["main<br/>진입점 — 조립과 웹 표면을 둘 다 안다"]
    PR["presentation<br/>FastAPI 라우터 · wire 스키마 · 스트림 엔트리 변환"]
    INF["infrastructure<br/>LangGraph · 게이트웨이 · Postgres · httpx"]
    APP["application<br/>서비스 · 정책 · 인터페이스 · DTO"]
    DOM["domain<br/>엔티티 · 값 객체 · 규칙"]

    M --> PR
    M --> INF
    PR --> APP --> DOM
    INF --> APP
```

**슬라이스가 아니라 레이어가 최상위다.** `analysis`와 `chat`은 각 레이어 안에서 갈린다
(`application/services/meeting_analysis/meeting_execution_service.py` vs `chat_message.py`). 슬라이스를 위로
올리는 배치는 APP-263이 한 번 했고 APP-298이 되돌렸다. 다시 하려면 사용자 결정이 먼저다.

**`main`은 층이 아니다.** 층들을 엮는 자리라 층 안에 안 둔다. 여기 있어서 `presentation`이
조립을 모를 수 있고, 그래서 웹 표면 테스트가 DB도 LLM도 없이 돈다.

의존은 안쪽으로만 흐른다. `pyproject.toml`의 import-linter 계약이 강제하고
`uv run lint-imports`가 검사한다.

**각 레이어에 무엇을 넣는지는 [`writing-code.md`](../../harness/v003-2026-07-25/rules/writing-code.md)가
정한다.** 여기 옮겨 적으면 두 곳이 갈라진다. 그 문서의 판정 흐름도가 원본이다.

| 계약 | 무엇을 막나 |
|---|---|
| `의존은 안쪽으로만` | 바깥 레이어가 안쪽에서 import되는 것 |
| `웹 표면은 조립을 모른다` | `presentation`이 `infrastructure`를 아는 것 |
| `그래프 → 도구 → 외부 호출 한 방향` | 외부 호출이 도구나 그래프를 되부르는 것 |
| `안쪽 레이어에 프레임워크 금지` | `domain`·`application`이 fastapi·langgraph·sqlalchemy·httpx를 아는 것 |
| `domain은 표준 라이브러리만` | 도메인이 우리 것 말고 아무것도 안 물게 |

**마지막 둘이 가장 값이 나간다.** LangGraph를 걷어내거나 FastAPI를 바꿔도 안쪽이 안 바뀐다.

## 모듈 배치

**폴더까지만 적는다.** 파일 목록을 손으로 옮겨 적으면 반드시 갈라진다 — 이 문서가 넉 달간
멈춰 있었던 것이 그래서다. 폴더가 생기거나 없어질 때만 여기를 고친다.
그 일치를 대조하던 검사는 v005에서 걷었으니 손으로 맞춘다.

```
src/heymoa/
├── domain/              기술이 없어도 참인 것
│   ├── entities/        전사 · 채팅 턴
│   └── value_objects/   조각 · 승인 · 검색 결과 · 폐기 사유
├── application/         요청 하나가 오면 무슨 순서로 일이 벌어지나
│   ├── services/        분석 · 색인 · 채팅 · 승인
│   ├── policies/        역할 · 콜백 대상 · 실패 코드
│   ├── interfaces/      안쪽이 정의하고 바깥이 구현하는 것
│   └── dto/             경계를 넘는 단순한 데이터
├── infrastructure/      LangGraph · 게이트웨이 · Postgres · httpx
│   ├── agent/           그래프 — 오케스트레이터 · provider · 갈래 · 컨텍스트 · 스트림
│   │   ├── analysis/    회의·프로젝트 분석 생성기
│   │   ├── branches/    갈래
│   │   │   └── handoff/ provider로 넘기는 도구와 그 앞뒤
│   │   ├── context/     이력 접기
│   │   │   └── retrievers/  무엇을 근거로 삼나. 방식 하나가 모듈 하나
│   │   ├── orchestrator/  라우팅 · 바인딩 · 모델 호출
│   │   ├── providers/   하위 agent 루프
│   │   │   └── nodes/   그 루프의 노드들 — 모델 · 도구 · 승인 · 요약
│   │   └── stream/      그래프 출력을 사건으로
│   ├── tools/           도구 선언과 카탈로그
│   │   └── linear/      선언이 셋을 넘는 provider만 폴더가 된다
│   ├── external/        외부 provider HTTP 호출
│   │   └── linear/      GraphQL 문서와 응답 파싱
│   ├── llm/             모델 · 임베딩 · 프롬프트 · 토큰 계산
│   ├── persistence/     엔진 · 보관소 · 검색 · checkpoint · 잠금
│   ├── server/          heymoa-server 조회와 callback
│   │   └── schemas/     그쪽 계약의 wire 모델
│   ├── rendering/       노트·전사를 모델이 읽는 텍스트로
│   ├── observability/   로그 · 지표 · trace
│   └── config/          설정 · 시크릿 · yml 정책
├── presentation/        계약과 만나는 표면
│   ├── api/             라우터
│   │   └── v1/          `/internal/v1` 아래. 버전이 늘면 폴더가 는다
│   └── schemas/         wire 모델 · 스트림 이벤트
└── main.py              진입점. 조립과 웹 표면을 엮는다
```

**`agent/`가 가장 깊다.** 그래프는 노드가 늘면 파일이 늘고, 그 늘어남이 다른 어댑터로
새면 안 된다. 갈래 하나가 폴더 하나다.

**`external/`과 `tools/`를 나눈다.** 도구는 모델에게 보이는 것이고 외부 호출은 그 도구가
쓰는 것이다. 섞으면 GraphQL 문서와 승인 카드 문구가 한 파일에 산다.

**`rendering/`은 도구와 리트리버가 같이 쓴다.** 어느 한쪽에 두면 같은 노트가 도구로 읽힐
때와 컨텍스트로 실릴 때 다른 모양이 된다.

## wire 스키마가 두 곳에 있는 이유

```mermaid
flowchart LR
    S1[heymoa-server] -->|요청| P["presentation/schemas/<br/>받는 것"]
    I["infrastructure/server/schemas/<br/>거는 것"] -->|"callback · 조회"| S2[heymoa-server]
```

우리가 **받는 요청**은 `presentation`에, 우리가 **거는 호출**은 `infrastructure`에 있다.
방향이 다르고 레이어가 다르다.

**받는 쪽은 모르는 필드를 거절하고 거는 쪽은 안 거절한다.** 우리가 읽는 응답에 server가
필드를 더해도 조회가 깨지면 안 된다. 내보내는 것은 우리가 모양을 정하니 더할 일이 없다.

둘 다 원본은 [`../docs/contracts/`](https://github.com/team-minswon/docs/tree/main/contracts)다.

## 설정

영역별로 나뉘어 있고(APP-272) 각 영역이 자기 이름으로 환경변수를 직접 읽는다.

**기본값의 원본은 코드다** (`infrastructure/config/settings.py`).
[`.env.example`](../../.env.example)은 운영자가 복사해 시작하는 파일이고 **키를 하나도
빠뜨리거나 더하지 않는 것까지만** 보장한다 — 그 보장은
`tests/unit/infrastructure/config/test_settings.py`가 양방향으로 지킨다. 값이 갈릴 수
있으니 기본값을 확인할 때는 코드를 봐라.

| 영역 | 무엇 |
|---|---|
| `DatabaseSettings` | 접속 URL · SQL 에코 |
| `LlmSettings` | 게이트웨이 키·주소 · 임베딩 모델 |
| `ObservabilitySettings` | 로그 레벨·경로 · Langfuse |
| `ServerSettings` | heymoa-server 주소 · 내부 토큰 · 타임아웃 · 신뢰 출처 |
| `RuntimeSettings` | 실시간 lane 토글 · 후보 피드 주기 · 정책 manifest 경로 |
| `StreamSettings` | 턴 스트림 Valkey 주소·비밀번호 · 스트림 TTL · MAXLEN |

**분석 동작의 기준은 정책에 둔다.** 모델·추론 강도와 시간 예산,
재시도 한도, 페이지·배치 크기, 렌더링 예산까지 `heymoa.yml`과 그것이
가리키는 `profiles.yml`·`live.yml`이 갖는다(APP-520). 환경변수에는 접속
정보·시크릿·환경 토글을 둔다.
**DB 는 동기 엔진 하나와 관문(`persistence/database/`) 하나다**(APP-862). 풀 크기는 SQLAlchemy 기본값(5 + 넘침 10)이고, 끊긴 연결 감지(`pool_pre_ping` · TCP keepalive · `tcp_user_timeout`)만 엔진이 상수로 갖는다 — 사고가 증명한 것만 건다. checkpoint 도 같은 풀을 쓴다.
**기능별로 연결 몫을 나누거나 그 몫으로 동시 실행을 자르지 않는다**(APP-845): 풀은 하나이고, 분석 동시 수는 큐 일꾼 수
(`ANALYSIS_WORKERS`, 회의·프로젝트 각 2), 실시간은 lane 의 `max_concurrency`, 채팅은 입장 상한(`chat_admission.max_running_turns` 12)이 정한다.
분석 실행의 겹침은 연결을 쥐지 않는 실행 임대가 막는다([ADR](../decisions/2026-09-29-analysis-run-lease.md)). DB 풀 · checkpoint 풀 환경변수와 정책 `database` 는 APP-862 에서 지웠다. 예산을 잡는 식은 [serving](serving.md#지금-구성)에 있다.

**`POLICY_MANIFEST_PATH`로 그 manifest를 갈아끼운다.** 비면 이미지에 담긴 것으로 돌고,
자리별 정책 파일은 manifest 옆에서 찾는다 — 짝 검사가 이 통로로 시험용 값을 민다.

시크릿은 `APP_ENV=prod`일 때만 AWS Secrets Manager에서 읽고, **환경변수가 그것을 덮는다** —
잘못된 시크릿을 재배포 없이 고칠 자리다.
