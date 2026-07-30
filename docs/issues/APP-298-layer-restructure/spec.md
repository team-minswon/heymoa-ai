# 재설계

이관이 아니라 재설계다. 지금 코드는 폴더를 옮겨도 안 고쳐지는 결함이 열둘이라
(`defects.md`) 구조를 새로 정한다. 동작은 `behaviors.md`가 지킨다.

정하는 것은 넷이다. 폴더는 이 넷의 결과로 나온다.

## A. 이 시스템이 하는 일

밖에서 받는 요청은 셋이고 서비스는 넷이다.

| 서비스 | 입력 | 하는 일 |
|---|---|---|
| `TranscriptAnalysisService` | 전사 + callbackUrl | 중복 거르기 → 보관분 확인 → 요약·색인 → 보관 → 알림. 실패해도 반드시 알린다 |
| `TranscriptIndexingService` | 전사 | 조각으로 자르고 색인을 갈아끼운다 |
| `ChatMessageService` | 한 턴 | 잠금 → 실행 → 승인 등록·대기 → 재개 |
| `ApprovalService` | 결정 | 대기 중인 턴을 깨운다 |

색인은 밖에서 받는 요청이 아니라 분석이 쓰는 안쪽 단계다. 파일을 가른 이유는 요약과
결과를 주고받지 않아서다. 같은 전사를 읽을 뿐이라 한 그래프에 있을 이유가 없다.

**지금 `application`이 24줄인 이유는 세 번째가 없어서다.** 흐름이 LangGraph 안에 있다.
새 구조에서 이 넷이 흐름 전체를 소유하고, 그래서 시스템이 뭘 하는지 파일 넷으로 읽힌다.

```mermaid
sequenceDiagram
    participant P as presentation
    participant U as SendChatMessage
    participant S as TurnSession (port)
    participant G as ApprovalGate (port)

    P->>U: turn
    U->>U: 잠금, TurnStarted
    loop 승인이 남아 있는 동안
        U->>S: run(resume)
        S-->>U: 델타 · 도구 사건
        U->>S: pending_approval()
        S-->>U: 요청 또는 없음
        U->>G: register → wait
        G-->>U: 결정
    end
    U->>U: TurnFinished
```

## B. 무엇을 갈아끼울 수 있어야 하나

지금 port는 `ChatAgent.stream(turn)` 하나다. 그래프를 통째로 바꾸는 것 말고는 아무것도
못 바꾼다. 능력 단위로 자른다.

**폴더 이름은 `interfaces/`, 흐름은 `services/`다.**

| interface | 무엇을 갈아끼우나 | 지금 |
|---|---|---|
| `TranscriptAnalyzer` | 분석 그래프 | 있음 |
| `TranscriptSearch` | 무엇으로 색인하고 무엇으로 찾나. 벡터든 아니든 | **없음. 구체 클래스를 직접 씀** |
| `TextMeasure` | 조각 크기를 재는 자. 임베딩 모델이 바뀌면 같이 바뀐다 | 없음 |
| `AnalysisArchive` | 끝낸 분석의 보관 | 있음 |
| `AnalysisNotifier` | 알리는 방식 | 있음 |
| `AgentRunner` | 그래프 모양, 서브그래프 | 없음 (그래프가 곧 구현) |
| `ApprovalGate` | 인메모리 · Redis | 있음 |
| `SingleFlight` · `TurnLock` | 겹침 방지. 분석은 버리고 채팅은 기다린다 | 프로세스 메모리 |
| `ContextSource` | 컨텍스트 출처 | `HttpContextClient` 구체 타입 |

`TranscriptSearch`가 색인과 조회를 같이 갖는 이유는 둘이 한 능력의 앞뒤이기 때문이다.
무엇을 벡터로 넣었는지 모르는 검색은 없고, 색인 방식을 바꾸면 조회도 같이 바뀐다.
**대신 조각을 어떤 크기로 자를지는 밖에 남긴다** — 그건 검색 기술이 아니라 "무엇을 한
덩어리로 볼 것인가"라는 판단이라 `Transcript.chunks()`가 갖고, 크기를 재는 자만
`TextMeasure`로 받는다.

### 인터페이스를 안 씌우는 것

감싸는 값은 갈아끼울 후보가 실제로 있거나, 그것 없이 테스트할 수 있을 때 난다.
아래는 둘 다 아니라서 감싸면 사본만 생긴다.

| 무엇 | 대신 |
|---|---|
| tool loop, 노드 구성, 상태 스키마 | LangGraph의 본업이다. `AgentRunner` 뒤에 통째로 둔다 |
| 모델 생성 | LangChain의 `BaseChatModel`이 이미 추상화다. `llm/registry.py`가 조회만 한다 |
| 도구 목록 | 인터페이스가 아니라 데이터다. `profiles.yml`이 이름으로 고른다 |
| 작업 큐 | FastAPI `BackgroundTasks`가 한다. Redis를 붙일 때 그때 판다 |

**인터페이스는 `abc.ABC`로 쓴다.** 구현체가 상속을 명시해서 파일 하나만 열어도 어느 계약을
지키는 코드인지 보인다. `Protocol`은 그게 안 보인다. 되돌리는 조건은 한 구현체가
계약 둘 이상을 지켜야 해서 다중 상속이 생길 때다.

## C. 어디를 고치면 늘어나나

**확장점을 데이터로 만든다.** 코드를 고치지 않고 늘릴 수 있어야 한다.

| 늘리고 싶은 것 | 고치는 곳 | 지금 |
|---|---|---|
| 역할(profile) | `profiles.yml`에 블록 하나 | 398줄 클래스를 열어야 함 |
| 역할 판정 조건 | 같은 블록의 `when:` | 코드 분기 |
| 노드별 모델·추론 강도 | 그 노드의 `model:` · `effort:` 한 줄 | **불가능.** 모델이 하나뿐 |
| 역할이 쓸 하위 agent | 같은 블록의 `providers:` 한 줄 | 없음 |
| 하위 agent의 도구 | intent의 `tools:` 목록 | dict 안 `frozenset` |
| 분석 섹션 | `sections.yml`에 블록 하나 | 코드 한 줄 (지금도 됨) |
| 도구 하나 | `tools/<provider>/`에 파일 + yml에 이름 | 파일 + registry 수정 |
| **하위 agent 하나** | `providers/`에 파일 + `registry.py` 한 줄 | 불가능 |

마지막 둘이 서브그래프 자리다. 스키마와 계층, 왜 그렇게 잘랐는지는
[`agent-design.md`](agent-design.md)에 있다.

**하위 agent를 부르는 말은 `provider`다.** 이 문서가 처음에 `lane`이라 썼는데
`agent-design.md`와 yml이 `provider`로 갔다. `lane`은 코드에 없다 — 오케스트레이터가
고르는 갈래는 `branch`다.

**턴 예산도 데이터다.** 이력을 언제 접나(`demote_after`·`max_chars`)와 오케스트레이터가
갈래를 몇 번 오가나(`orchestrator_steps`)가 `profiles.yml`의 `limits:`에 있다.
코드에 두면 회의 길이나 모델이 바뀔 때마다 배포해야 한다.

`.env`와 나누는 기준은 이렇다. **접속 주소·시크릿·환경마다 다른 값은 `.env`**,
**역할 정의처럼 구조가 있고 환경과 무관한 것은 `yml`**이다. yml은 이미지에 같이 넣는다.
스키마는 pydantic으로 로드해서 기동 시점에 검증하고, 그 로드를 테스트가 CI에서 한 번 돌린다.

## D. 상태가 어디에 사는가

지금 셋인데 둘이 프로세스 메모리이고 "단일 인스턴스" 전제가 주석에만 있다.

| 상태 | 지금 | 뒤 | 인스턴스 2개 |
|---|---|---|---|
| 대화 이력 | Postgres checkpoint | 그대로 | 됨 |
| 분석 중복 방지 | 프로세스 메모리 `_inflight` | **Postgres advisory lock** | 됨 |
| 턴 실행 잠금 | 프로세스 메모리 `defaultdict[Lock]` | **Postgres advisory lock** | 됨 |
| 승인 대기 | 프로세스 메모리 | 그대로 | **안 됨** |

승인만 남는다. SSE 연결이 한 프로세스에 묶여 있어서 본질적이다. 그것 하나를 문서에
못 박고 나머지 셋을 고치면, 흩어져 있던 "단일 인스턴스 가정" 주석 셋이 문서 한 줄이 된다.
임베딩 재적재가 이미 advisory lock을 쓰고 있어서 방식은 검증돼 있다.

## 결과 트리

```
src/heymoa/
├── domain/                    표준 라이브러리 말고 아무것도 안 쓴다
│   ├── entities/              transcript · analysis · chat
│   ├── value_objects/         approval · search · transcript_chunk · discard_reason
│   └── exceptions.py          DomainError 계열
├── application/
│   ├── services/              넷 (A)
│   ├── interfaces/            아홉 (B)
│   ├── policies/              sections · callback · chat. yml 스키마와 검증 (C)
│   └── dto/                   analysis_job · turn_events · credentials
├── infrastructure/
│   ├── config/                settings · secrets · 로더 · yml
│   ├── llm/                   registry · prompts · embeddings · measure
│   ├── runtime.py             AgentContext. 그래프도 도구도 읽는다
│   ├── context.py             턴 하나짜리 조회 창구
│   ├── approvals.py           승인 대기. 프로세스 메모리 (D)
│   ├── rendering/             우리 데이터 → 모델이 읽는 텍스트
│   ├── agent/                 LangGraph (agent-design.md)
│   ├── external/              외부 provider 호출만. langchain을 모른다
│   ├── tools/                 모델에게 보이는 표면. 선언 · 렌더 · 상한
│   ├── persistence/           engine · checkpointer · repository 둘 · locks
│   ├── http/                  heymoa-server 클라이언트 · notifier
│   ├── observability/
│   └── container.py           조립 루트. 여기만 모든 구현을 안다
└── presentation/
    ├── api/v1/                라우트만. 분석은 BackgroundTasks에 넘긴다
    ├── schemas/               wire 모델
    ├── sse.py                 프레이밍 · keepalive · 취소
    ├── errors.py              DomainError → ErrorResponse 한 곳
    ├── dependencies.py
    └── app.py                 진입점
```

`adapters`는 없다. `platform`도 없다. 둘 다 "다른 데 안 들어가는 것"의 통이었다.

`external/`과 `tools/`를 가른 것은 이 문서를 쓴 뒤에 정했다. 외부 호출과 도구 선언이
한 파일에 있어서 provider 호출을 테스트하려면 langchain 런타임까지 세워야 했다.
지금 `external/`은 토큰을 문자열로 받고 응답을 `dict`로 돌려준다.

`runtime.py`가 `agent/` 밖에 있는 이유는 순환이다. `AgentContext`가 `agent/`에 있는
동안 `tools → agent`와 `agent → tools`가 서로를 import했다. import-linter 계약이
새 패키지에도 걸려서 이제 CI가 막는다.

domain에 `events/`·`repositories/`·`rules/`도 없다. 셋 다 축이 "성질"이라 무엇에 관한
것인지를 말해주지 않고, 넣을 것을 세어 보면 각각 이유가 따로 있다.

| 안 만든 것 | 어디로 | 왜 |
|---|---|---|
| `events/` | `application/dto/turn_events.py` | 계약이 정한 여덟이다. 계약이 사라지면 같이 사라진다 |
| `repositories/` | `application/interfaces/` | 도메인 규칙 중 저장소를 부르는 것이 없다. 서비스만 부른다 |
| `rules/` | 엔티티의 메서드 | 규칙은 그 규칙이 다루는 것에 붙는다. `Transcript.chunks()`가 그 예다 |

`infrastructure/agent/` 안은 [`agent-design.md`](agent-design.md)가 정한다. 이 서비스의
본체이고 앞으로 복잡해지는 곳이라 따로 뒀다.

## 순서

use case를 세로로 자른다. 레이어를 가로로 자르면 중간에 앱이 안 돌아서 검증이 안 된다.

```mermaid
flowchart LR
    A["0. 공용<br/>settings · llm · observability · engine"] --> B["1. 분석 경로<br/>domain → presentation"]
    B --> C["2. 채팅 경로<br/>domain → presentation"]
    C --> D["3. heymoa_ai 삭제<br/>빌드 설정 · 진입점"]
```

3단계 전환 체크리스트다. 새 코드가 옛 스키마와 갈라진 곳이라, 빠뜨리면 기동 후
첫 호출에서 죽는다.

- [ ] `analysis_results`를 JSONB `sections` 한 컬럼으로 바꾸는 마이그레이션.
  기존 세 컬럼(overview·action_items·insights)의 데이터를 옮기고 지운다.
  **전환 전에 돌리면 안 된다** — 옛 코드가 아직 옛 컬럼에 쓴다
- [ ] 진입점을 `heymoa.presentation.app`으로 교체
- [ ] wheel `packages`에서 `src/heymoa_ai` 제거

분석을 먼저 하는 이유는 더 작고(약 1000줄) `RunAnalysis`가 이미 제대로 된 use case라
거기서 패턴을 만들어 채팅에 적용할 수 있어서다. 채팅부터 하면 제일 어려운 것을
패턴 없이 시작하게 된다.

**중간에 테스트가 깨지는 것을 게이트로 걸지 않는다.** 기존 테스트는 옛 설계의 모양을
굳혀놓은 것이라, 그것을 초록으로 유지하려 하면 설계가 옛 구조에 끌려간다.
테스트와 CI도 재설계 대상이고, 각 경로를 새로 쓴 뒤 그 설계에 맞춰 다시 쓴다.

지키는 것은 테스트가 아니라 **동작**이다. `behaviors.md`가 그 목록이고, 재작성이
끝난 시점에 그 목록이 새 테스트로 덮이면 된다.

## 되돌리는 조건

`application/services/`가 다시 비고 `infrastructure/agent/`의 한 파일이 다시 400줄을
넘으면 배치가 아니라 다른 것이 문제였던 것이다. 폴더를 되돌리기 전에 왜 흐름이 그래프로
다시 흘러들어갔는지를 먼저 적는다.

agent 안의 되돌리는 조건은 [`agent-design.md`](agent-design.md)가 따로 갖는다.
