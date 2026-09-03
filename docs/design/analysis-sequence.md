# 전사 분석 흐름

`POST /internal/v1/analyses`가 들어와서 callback이 나갈 때까지.
왜 이렇게 설계했는지는 [설계 문서](../issues/APP-96-transcript-analysis/spec.md)에 있다.

## 클래스

```mermaid
classDiagram
    class Transcript {
        +tuple~TranscriptSegment~ segments
        +str language
        +tuple~str~ participants
    }
    class MeetingItem {
        +str content
        +tuple~str~ evidence
    }
    class AnalysisResult {
        +Mapping~str, tuple~MeetingItem~~ sections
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
    class AnalysisArchive {
        <<ABC>>
        +get(str) AnalysisResult
        +save(str, AnalysisResult)
    }
    class AnalysisNotifier {
        <<ABC>>
        +succeeded(CallbackTarget, str, AnalysisResult)
        +failed(CallbackTarget, str, AnalysisFailedError)
    }
    class SingleFlight {
        <<ABC>>
        +claim(str) bool
    }

    class TranscriptAnalysisService {
        +__call__(AnalysisJob)
    }
    class LangGraphAnalyzer
    class PgAnalysisArchive
    class HttpAnalysisNotifier
    class PgSingleFlight

    TranscriptAnalysisService ..> TranscriptAnalyzer
    TranscriptAnalysisService ..> AnalysisArchive
    TranscriptAnalysisService ..> AnalysisNotifier
    TranscriptAnalysisService ..> SingleFlight
    TranscriptAnalysisService ..> AnalysisJob
    AnalysisJob ..> Transcript
    TranscriptAnalyzer ..> AnalysisResult
    AnalysisResult ..> MeetingItem

    LangGraphAnalyzer ..|> TranscriptAnalyzer
    PgAnalysisArchive ..|> AnalysisArchive
    HttpAnalysisNotifier ..|> AnalysisNotifier
    PgSingleFlight ..|> SingleFlight
```

점선 삼각형이 구현, 점선 화살표가 사용이다. `TranscriptAnalysisService`는 인터페이스만
알아서 테스트에 DB도 HTTP도 LLM도 필요 없다.

**색인은 여기 없다.** 요약이 본체이고 색인은 곁가지라, 서비스가 곁에서 돌리고 어떻게
끝나든 회수한다. 요약이 죽으면 접는다.

## 정상 흐름

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant R as AnalysisRouter
    participant B as BackgroundTasks
    participant U as TranscriptAnalysisService
    participant L as PgSingleFlight
    participant St as PgAnalysisArchive
    participant G as LangGraphAnalyzer
    participant N as HttpAnalysisNotifier

    S->>R: POST /internal/v1/analyses
    R->>R: CreateAnalysisRequest 검증
    R->>B: add_task(analyze, job)
    R-->>S: 202 ACCEPTED
    Note over S,R: 요청은 여기서 끝난다

    B->>U: 응답을 보낸 뒤 호출
    U->>L: claim(analysis_id)
    L-->>U: 잡았다
    U->>St: get(analysis_id)
    St-->>U: None
    U->>G: analyze(Transcript, run_key)
    G-->>U: AnalysisResult
    U->>N: succeeded(...)
    N->>S: POST callback_url
    U->>St: save(analysis_id, result)
```

## 분석 그래프 안쪽

```mermaid
flowchart LR
    T[transcript] --> O[generate-overview]
    T --> A[generate-action-items]
    T --> D[generate-decisions]
    O --> R[AnalysisResult]
    A --> R
    D --> R
```

`START`에서 세 노드로 각각 이어서 같은 super-step에 들어간다. 체인으로 이으면 순차가 된다.
재시도와 타임아웃은 `sections.yml`이 정하고 **섹션마다 기본 예산을 덮을 수 있다**.
흔들리는 섹션 하나만 올리면 되지 전체를 올릴 이유가 없다. 지금은 셋 다 기본 예산(55초)을
쓰고, 그 값은 성능 목표가 아니라 실패 경계다
([ADR](../decisions/2026-08-08-section-timeout-is-a-failure-boundary.md)).
그 섹션이 갖고 있던 60초 예외는 되돌리는 조건을 채워서 걷었다. 그 예외를 왜 걸었는지는
[APP-328 spec](../issues/APP-328-insights-section-timeout/spec.md)에 있다 — 그때 이름은
`insights`였고 APP-393이 실체에 맞춰 `decisions`로 고쳤다.

노드 이름은 상태 키(`overview`)와 다르다. 관측 도구에서 무엇을 하는 단계인지 읽히도록
동사를 앞에 뒀다. 그래프 출력도 상태 전체가 아니라 결과 3종만 돌려준다(`output_schema`) —
안 그러면 전사가 trace 출력에 한 번 더 실린다.

역할 프롬프트와 전사가 앞, 항목별 지시가 뒤에 온다. **섹션마다 다른 것이 맨 뒤여야**
세 호출이 캐시 접두를 공유한다. 앞에 두면 셋이 같은 전사를 쓰고도 캐시가 한 번도 안 걸린다.

## 근거가 붙는 자리

전사는 `[n] 화자: 발화` 꼴로 렌더되고, 렌더가 `n → segment_id` 표를 함께 낸다. 표는 상태가
아니라 `AnalysisContext`에 실린다 — 노드가 쓰기만 하는 칸이고 실행마다 다르기 때문이다.

```mermaid
sequenceDiagram
    participant A as LangGraphAnalyzer
    participant C as AnalysisContext
    participant S as 섹션 노드
    participant M as 모델

    A->>A: transcripts.markdown(전사)
    Note over A: 정렬·폐기가 끝난 뒤의 순서로 번호를 매긴다
    A->>C: segment_ids 표
    A->>S: transcript 텍스트
    S->>M: with_structured_output(section_schema(예산), include_raw=True)
    M-->>S: items[{content, evidence:[번호]}]
    S->>C: 표를 읽어 번호 → segment_id
    Note over S: 표에 없는 번호는 버리고 개수를 WARN에 남긴다
```

**근거 0개 항목은 버리지 않는다.** 근거를 못 찾은 것과 항목이 틀린 것은 다르다. 개수 상한은
둘이고(항목 `max_items`, 근거 `max_evidence`) 둘 다 `sections.yml`이 정한다. 스키마는
섹션마다 그 값으로 짓고(`section_schema`), 넘어온 것은 노드와 `MeetingItem`이 자른다 —
검증으로 걸면 하나를 더 댄 응답이 섹션 전체를 재시도로 몰아넣는다. 근거 상한은 계약이
정한 `MAX_EVIDENCE`(3) 아래에서만 움직이고, 넘게 적으면 기동이 죽는다.

`include_raw=True`가 필수다. 끄면 응답이 `AIMessage`가 아니라 `usage_metadata`가 통째로
사라지고 캐시 계기판이 0으로 굳는다. 대신 파싱 실패가 예외 대신 `parsing_error`로 담겨
오므로 노드가 그것을 다시 올린다 — 안 올리면 어긋난 응답이 빈 섹션으로 조용히 성공한다.
그 예외(`OutputParserException`)는 `RETRYABLE`에 들어 있다.

## 같은 요청이 다시 왔을 때

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant U as TranscriptAnalysisService
    participant St as PgAnalysisArchive
    participant N as HttpAnalysisNotifier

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
그래프 전체가 예외로 끝나고 `TranscriptAnalysisService`가 `FAILED` callback을 보낸다.

**계약이 kind 셋을 전부 요구해서 부분 성공이 없다.** 하나가 끝내 실패하면 전체가 실패다.
뽑을 것이 없던 섹션은 항목이 빈 배열로 나가지, kind가 빠지지 않는다.

**무엇이 일시적인지는 우리 목록이 정한다.** `analysis/timeouts.py`의 `TIMEOUTS`와
`RETRYABLE`에 적힌 것만 다시 돈다 — 타임아웃, 연결 실패, 429, 5xx다. 400과 인증 오류,
우리 버그(`ValueError` 등)는 두 번 불러도 결과가 같으니 그대로 실패로 간다.

## 잡 유실

프로세스가 죽으면 돌던 분석이 사라진다. 감수하는 이유는 재시도와 워치독이
heymoa-server 소유이기 때문이다 — server가 다시 보내고 보관분이 중복을 막는다.
여기서 워커를 띄우면 server가 하는 일을 한 번 더 하게 된다.

**동시 실행에 상한을 두지 않는다.** 겹침은 `PgSingleFlight`가 막고, provider rate limit은
아직 잰 적이 없어서 숫자를 정할 근거가 없다. 되돌리는 조건은
[ADR](../decisions/2026-07-31-no-analysis-concurrency-cap.md)에 있다.

바꿀 시점은 [`docs/roadmap.md`](../roadmap.md)에 적어뒀다.

## 효율과 아직 어긋난 자리

흐름을 한 번 더 따라가며(2026-09-03) 본 것이다. 동작을 바꾸지 않았다.

- **`KIND_OF` 가 섹션 셋을 박아 둔다.** `sections.yml` 에 섹션을 더하면 그래프는 돌고
  `_complete` 는 요구하는데 callback 은 조용히 버렸다. 이제 기동 때
  `require_publishable_sections` 가 정책의 섹션 키와 표를 대조해 다르면 기동을 막는다.
- **멱등 두 겹의 동작이 다르다.** advisory lock 을 못 잡은 요청은 callback 없이 끝나서, 중복
  요청은 서버 워치독만 응답한다. 보관 replay 는 색인을 건너뛰어 첫 실행의 색인 timeout 이
  워치독 재시도에서 안 메워진다.
- **실패 callback 전송이 try 밖이었다.** 이제 `_notify_failed` 가 삼키고 로그로 남긴다.
- **전체 마감이 없다.** 섹션당 55초 × 2회 + backoff 가 상한이고 "2분" 은 `sections.yml` 주석에만 있다.
- 죽은 것 중 지운 것: `section.py` 의 `include_ledger` 인자, `ledger.py` 의 `usable_with`.
  남은 것: `analysis_archive.py` 의 legacy 컬럼 쓰기(APP-316), `HttpAnalysisNotifier._post` 의 토큰 생략 분기.
