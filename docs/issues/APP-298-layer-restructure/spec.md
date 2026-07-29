# 재설계

이관이 아니라 재설계다. 지금 코드는 폴더를 옮겨도 안 고쳐지는 결함이 열둘이라
(`defects.md`) 구조를 새로 정한다. 동작은 `behaviors.md`가 지킨다.

정하는 것은 넷이다. 폴더는 이 넷의 결과로 나온다.

## A. 이 시스템이 하는 일

use case는 셋이다. 이게 전부다.

| use case | 입력 | 하는 일 |
|---|---|---|
| `AnalyzeTranscript` | 전사 + callbackUrl | 캐시 확인 → 분석 → 저장 → 알림. 실패해도 반드시 알린다 |
| `SendChatMessage` | 한 턴 | 잠금 → 턴 시작 → 실행·승인 반복 → 턴 종료 |
| `ResolveApproval` | 결정 | 대기 중인 턴을 깨운다 |

**지금 `application`이 24줄인 이유는 두 번째가 없어서다.** 흐름이 LangGraph 안에 있다.
새 구조에서 이 셋이 흐름 전체를 소유하고, 그래서 시스템이 뭘 하는지 파일 셋으로 읽힌다.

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

| port | 무엇을 갈아끼우나 | 지금 |
|---|---|---|
| `LanguageModel` | OpenAI · vLLM · Bedrock | `ChatOpenAI` 직접 |
| `TurnSession` / `AgentRunner` | 그래프 모양, 서브그래프 | 없음 (그래프가 곧 구현) |
| `TranscriptAnalyzer` | 분석 그래프 | 있음 |
| `ContextSource` | 컨텍스트 출처 | `HttpContextClient` 구체 타입 |
| `ToolCatalog` | 역할에 허용된 도구 | `PROVIDERS` 전역 dict |
| `ApprovalGate` | 인메모리 · Redis | 있음 |
| `AnalysisNotifier` | callback 방식 | 있음 |
| `JobQueue` | 인프로세스 · Redis · SQS | 있음 |
| `AnalysisResults` (repository) | 멱등성 캐시 | 있음 |
| `TranscriptEmbeddings` (repository) | pgvector · 다른 벡터 저장소 | **없음. 구체 클래스를 직접 씀** |

`ContextSource`와 `ToolCatalog`, `TurnSession`이 새로 생기는 것이고, 이 셋이 없어서
`graph.py` 한 클래스가 여섯 가지를 하고 있었다.

**인터페이스는 `abc.ABC`로 쓴다.** 구현체가 상속을 명시해서 파일 하나만 열어도 어느 계약을
지키는 코드인지 보인다. `Protocol`은 그게 안 보인다. 되돌리는 조건은 한 구현체가
계약 둘 이상을 지켜야 해서 다중 상속이 생길 때다.

## C. 어디를 고치면 늘어나나

**확장점을 데이터로 만든다.** 코드를 고치지 않고 늘릴 수 있어야 한다.

| 늘리고 싶은 것 | 고치는 곳 | 지금 |
|---|---|---|
| 역할(profile) | `config/profiles.yml`에 블록 하나 | 398줄 클래스를 열어야 함 |
| 역할별 모델 | 같은 블록의 `model:` 한 줄 | **불가능.** 모델이 하나뿐 |
| 역할별 추론 강도 | 같은 블록의 `effort:` 한 줄 | 분석/채팅 둘로만 갈림 |
| 역할별 도구 | 같은 블록의 `tools:` 목록 | dict 안 `frozenset` |
| 분석 섹션 | `config/sections.yml`에 블록 하나 | 코드 한 줄 (지금도 됨) |
| 도구 하나 | `infrastructure/tools/`에 파일 + yml에 이름 | 파일 + registry 수정 |
| **그래프 모양** | `infrastructure/graph/`에 빌더 + 블록의 `graph:` 한 줄 | 불가능 |

마지막 줄이 서브그래프 자리다. profile이 어느 그래프로 도는지를 데이터가 정하면,
역할마다 다른 노드 구성을 붙일 수 있다. 지금은 셋 다 같은 루프를 강제로 쓴다.

```yaml
# config/profiles.yml
meeting:
  graph: tool_loop
  model: gpt-5
  effort: medium
  prompt: chat/meeting
  context: whole_note
  tools: [linear, github, notes]
  excludes_current_note: true
note:
  graph: tool_loop
  model: gpt-5-mini
  effort: low
  prompt: chat/note
  context: whole_note
  tools: [linear, github]
```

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
src/
├── domain/                    프레임워크 zero
│   ├── entities/              transcript · analysis · chat · approval
│   ├── value_objects/         chunk · search_hit · error_code
│   ├── rules/                 transcript · origin · profile
│   ├── exceptions.py          DomainError 계열. 예외가 자기 코드를 안다
│   └── repositories/          analysis_results · transcript_embeddings
├── application/
│   ├── use_cases/             셋 (A)
│   ├── ports/                 열 (B)
│   ├── policies/              yml 로더 + 스키마 (C)
│   └── dto/
├── infrastructure/
│   ├── config/                settings · secrets · container
│   ├── llm/                   모델 생성 · 프롬프트 조회
│   ├── graph/                 LangGraph. 그래프별 빌더 + 스트림→이벤트 변환
│   ├── tools/                 provider 구현
│   ├── persistence/           engine · checkpointer · 두 repository
│   ├── http/                  heymoa-server 클라이언트 하나
│   └── observability/
└── presentation/
    ├── api/v1/                라우트만
    ├── schemas/               wire 모델
    ├── sse.py                 프레이밍 · keepalive · 취소
    ├── errors.py              DomainError → ErrorResponse 한 곳
    ├── dependencies.py
    └── app.py                 진입점
```

`adapters`는 없다. `platform`도 없다. 둘 다 "다른 데 안 들어가는 것"의 통이었다.

## 순서

use case를 세로로 자른다. 레이어를 가로로 자르면 중간에 앱이 안 돌아서 검증이 안 된다.

```mermaid
flowchart LR
    A["0. 공용<br/>settings · llm · observability · engine"] --> B["1. 분석 경로<br/>domain → presentation"]
    B --> C["2. 채팅 경로<br/>domain → presentation"]
    C --> D["3. heymoa_ai 삭제<br/>빌드 설정 · 진입점"]
```

분석을 먼저 하는 이유는 더 작고(약 1000줄) `RunAnalysis`가 이미 제대로 된 use case라
거기서 패턴을 만들어 채팅에 적용할 수 있어서다. 채팅부터 하면 제일 어려운 것을
패턴 없이 시작하게 된다.

**중간에 테스트가 깨지는 것을 게이트로 걸지 않는다.** 기존 테스트는 옛 설계의 모양을
굳혀놓은 것이라, 그것을 초록으로 유지하려 하면 설계가 옛 구조에 끌려간다.
테스트와 CI도 재설계 대상이고, 각 경로를 새로 쓴 뒤 그 설계에 맞춰 다시 쓴다.

지키는 것은 테스트가 아니라 **동작**이다. `behaviors.md`가 그 목록이고, 재작성이
끝난 시점에 그 목록이 새 테스트로 덮이면 된다.

## 되돌리는 조건

`application/use_cases/`가 다시 비고 `infrastructure/graph/`가 다시 400줄을 넘으면
배치가 아니라 다른 것이 문제였던 것이다. 폴더를 되돌리기 전에 왜 흐름이 그래프로
다시 흘러들어갔는지를 먼저 적는다.
