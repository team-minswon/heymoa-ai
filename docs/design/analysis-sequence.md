# 전사 분석 흐름

`POST /internal/v1/analyses`가 들어와서 callback이 나갈 때까지.
왜 이렇게 설계했는지는 [설계 문서](../superpowers/specs/2026-07-22-analysis-epic-design.md)에 있다.

## 클래스

```mermaid
classDiagram
    class Transcript {
        +tuple~TranscriptSegment~ segments
        +str language
        +tuple~str~ participants
        +to_markdown() str
    }
    class AnalysisResult {
        +str overview
        +str action_items
        +str insights
    }
    class AnalysisJob {
        +str analysis_id
        +str note_id
        +str callback_url
        +to_transcript() Transcript
    }

    class TranscriptAnalyzer {
        <<Protocol>>
        +analyze(Transcript, run_key) AnalysisResult
    }
    class AnalysisResultStore {
        <<Protocol>>
        +get(str) AnalysisResult
        +save(str, AnalysisResult)
    }
    class AnalysisNotifier {
        <<Protocol>>
        +succeeded(str, str, AnalysisResult)
        +failed(str, str, str, str)
    }
    class AnalysisQueue {
        <<Protocol>>
        +enqueue(AnalysisJob)
    }

    class RunAnalysis {
        +__call__(AnalysisJob)
    }
    class LangGraphAnalyzer
    class PgResultStore
    class HttpNotifier
    class InProcessQueue

    RunAnalysis ..> TranscriptAnalyzer
    RunAnalysis ..> AnalysisResultStore
    RunAnalysis ..> AnalysisNotifier
    RunAnalysis ..> AnalysisJob
    AnalysisJob ..> Transcript
    TranscriptAnalyzer ..> AnalysisResult

    LangGraphAnalyzer ..|> TranscriptAnalyzer
    PgResultStore ..|> AnalysisResultStore
    HttpNotifier ..|> AnalysisNotifier
    InProcessQueue ..|> AnalysisQueue
    InProcessQueue ..> RunAnalysis : handler로 주입받는다
```

점선 삼각형이 구현, 점선 화살표가 사용이다. `RunAnalysis`는 Protocol만 알아서
테스트에 DB도 HTTP도 LLM도 필요 없다.

## 정상 흐름

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant R as AnalysisRouter
    participant Q as InProcessQueue
    participant U as RunAnalysis
    participant St as PgResultStore
    participant G as LangGraphAnalyzer
    participant N as HttpNotifier

    S->>R: POST /internal/v1/analyses
    R->>R: CreateAnalysisRequest 검증
    R->>Q: enqueue(AnalysisJob)
    R-->>S: 202 ACCEPTED
    Note over S,R: 요청은 여기서 끝난다

    Q->>U: 소비자가 꺼내서 호출
    U->>St: get(analysis_id)
    St-->>U: None
    U->>G: analyze(Transcript, run_key)
    G-->>U: AnalysisResult
    U->>St: save(analysis_id, result)
    U->>N: succeeded(...)
    N->>S: POST callback_url
```

## 분석 그래프 안쪽

```mermaid
flowchart LR
    T[transcript] --> O[generate-overview]
    T --> A[generate-action-items]
    T --> I[generate-insights]
    O --> R[AnalysisResult]
    A --> R
    I --> R
```

`START`에서 세 노드로 각각 이어서 같은 super-step에 들어간다. 체인으로 이으면 순차가 된다.
노드마다 `RetryPolicy(max_attempts=3)`와 180초 타임아웃이 붙는다.

노드 이름은 상태 키(`overview`)와 다르다. 관측 도구에서 무엇을 하는 단계인지 읽히도록
동사를 앞에 뒀다. 그래프 출력도 상태 전체가 아니라 결과 3종만 돌려준다(`output_schema`) —
안 그러면 전사가 trace 출력에 한 번 더 실린다.

전사 본문이 프롬프트 앞, 항목별 지시가 뒤에 온다. 그래야 세 호출이 캐시 접두를 공유한다.

## 같은 요청이 다시 왔을 때

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant U as RunAnalysis
    participant St as PgResultStore
    participant N as HttpNotifier

    Note over S: 워치독이 응답 없음을 감지 (APP-73)
    S->>U: 같은 analysisId로 재요청
    U->>St: get(analysis_id)
    St-->>U: AnalysisResult (전에 끝냄)
    U->>N: succeeded(...)
    N->>S: callback 재발송
    Note over U: 분석은 돌지 않는다
```

이게 없으면 server의 재시도가 그대로 중복 분석이 되어 LLM 비용이 배로 나간다.

## 실패

```mermaid
flowchart TD
    A[analyze 호출] --> B{예외인가}
    B -->|아니오| C[결과 저장] --> D[SUCCEEDED callback]
    B -->|예| E{일시적 장애인가}
    E -->|예| F[노드 재시도<br/>최대 3회]
    F --> A
    E -->|아니오| G[FAILED callback<br/>저장하지 않는다]
```

노드 재시도가 rate limit 같은 일시적 장애를 먼저 흡수한다. 그래도 실패하면
그래프 전체가 예외로 끝나고 `RunAnalysis`가 `FAILED` callback을 보낸다.

**계약상 결과 셋이 전부 required라 부분 성공이 없다.** 하나가 끝내 실패하면 전체가 실패다.

**LangGraph 기본 정책은 `RuntimeError`·`ValueError`를 재시도하지 않는다.** 코드 버그로 보기
때문이고, 같은 버그를 세 번 반복해봐야 결과가 같다. rate limit이나 네트워크 장애만 다시 돈다.

## 잡 유실

프로세스가 죽으면 큐에 있던 요청이 사라진다. 감수하는 이유는 재시도와 워치독이
heymoa-server 소유이기 때문이다 — server가 다시 보내고 멱등성 캐시가 중복을 막는다.
여기서 워커를 띄우면 server가 하는 일을 한 번 더 하게 된다.

바꿀 시점은 [`docs/roadmap.md`](../roadmap.md)에 적어뒀다.
