# APP-466 구현 이해와 검증

이 문서는 [구현 계획](plan.md)이 아니라 현재 코드가 실제로 보장하는 것과 아직 보장하지
못하는 것을 정리한 인수인계 문서다. 제품 의도와 설계 정본은 docs `origin/main @ f0c6925`의
PRO-33 PRD와 APP-466 spec이고, 여기에는 heymoa-ai 구현과 검증 결과만 둔다.

## 한 줄 결론

확정 전사를 server에서 당겨 150 token 또는 15초 단위로 마감하고, 분류 결과를 server에
적용할 때까지의 진행·재시도·복구 상태 기계는 구현됐다. 다만 server 생성 계약 pin과 실제
배포 revision 대조, 새 18-case 공개 평가의 유료 모델 실행, 88-session 비공개 품질 gate는
끝나지 않았으므로 `LIVE_CONTEXT_ENABLED=false`를 유지한다.

## 이슈 경계

| 이슈 | 소유하는 것 | APP-466과의 관계 |
|---|---|---|
| APP-451 | final 전사 discovery·증분 조회·종료 경계 | APP-466의 입력 계약 |
| APP-452 | snapshot을 받아 후보를 만들고 수정 operation을 판정 | APP-466이 호출하는 classifier |
| APP-453 | snapshot·apply·recovery와 candidate/revision 정본 | APP-466의 출력·복구 계약 |
| APP-458 | 회의 종료 후 전체 전사 재분류와 차이 | 실시간 포기 구간을 나중에 회수 |
| APP-466 | batch 경계, 진행 ledger, 단일 실행, 재시도·복구, worker 수명 | 이 문서의 범위 |

APP-466은 전사나 후보 정본을 복제하지 않는다. heymoa-ai DB에는 어디까지 처리했는지와
server 적용 시도의 복구 정보만 남긴다.

## 실행 흐름

```mermaid
flowchart TD
    W["1초 worker tick"] --> D["APP-451 discovery"]
    D --> U["discovery ∪ local pending"]
    U --> L{"note advisory lock"}
    L -->|획득 실패| N["다음 note"]
    L -->|획득| R{"미해결 attempt?"}
    R -->|PREPARED / UNKNOWN| G["APP-453 recovery GET 우선"]
    R -->|RETRYABLE_FAILURE| S["같은 runKey·range로 재실행"]
    R -->|없음| P["APP-451 segment page"]
    P --> B{"150 token · 15초 · 종료 경계"}
    B -->|미달| N
    B -->|마감| X["APP-453 immutable snapshot"]
    X --> C["APP-452 classifier"]
    C --> E["RFC 8785 canonical payload"]
    E --> Q["PREPARED + bytes + SHA-256 영속"]
    Q --> A["APP-453 apply PUT"]
    G --> A
    A --> T{"terminal 결과"}
    T -->|APPLIED / PARTIAL| O["PROCESSED + watermark 전진"]
    T -->|output reject / retry 소진| Z["ABANDONED + watermark 전진"]
    T -->|snapshot stale| Y["STALE, watermark 유지"]
    T -->|응답 불명| H["UNKNOWN, 다음 tick에서 GET 우선"]
```

worker가 꺼져 있으면 discovery, DB, server, 모델 호출을 모두 만들지 않는다. 켜져 있더라도
note 하나의 일반 예외는 그 note의 report로 격리하고 다음 note를 계속 처리한다. 취소는 삼키지
않고 task 수명 경계까지 전달한다.

## batch 계약과 tokenizer parity

- 기본값은 `150 token`, `15초`, `1초 polling`이다. 실시간 분포를 재기 전의 시작값이지
  품질 목표나 SLO가 아니다.
- `TiktokenCodec("o200k_base")` 한 instance를 batch 정책과 APP-452 classifier에 함께
  주입한다. batch 경계와 classifier가 기록하는 `tokenizerVersion`이 같은 tokenizer를 본다.
- token 임계는 상한이 아니라 최초 도달 prefix다. 단일 발화가 150 token을 넘으면 발화
  하나를 그대로 보낸다. evidence anchor가 segment 단위라 발화 내부는 자르지 않는다.
- token 임계에 못 미쳐도 첫 segment의 `finalizedAt`이 15초를 넘으면 page 전체를 보낸다.
- 종료된 회의는 남은 page를 임계와 무관하게 보낸다. backlog page와 최종 boundary page를
  구분해 관측한다.
- page sequence는 연속이어야 하며 저장한 boundary는 불변이다. boundary를 넘거나 종료
  상태와 boundary가 어긋나면 모델을 호출하지 않고 contract block으로 전환한다.

## durable 상태와 불변식

### `live_context_progress`

| 필드 | 의미 |
|---|---|
| `watermark_sequence` | terminal 처리해 다음 batch에서 제외할 마지막 sequence |
| `boundary_sequence` | 처음 관측한 회의 종료 경계. 이후 변경 불가 |
| `lane_status` | `ACTIVE`, `BLOCKED_AUTH`, `BLOCKED_CONTRACT`, `STOPPED_NOT_FOUND` |
| `lane_failure` | blocked lane의 오류 유형. 원문·payload는 기록하지 않음 |

`watermark_sequence <= boundary_sequence`이고, ACTIVE에는 failure가 없어야 하며 blocked
상태에는 failure가 있어야 한다. `ABANDONED`도 워터마크를 전진시키므로 워터마크만으로
“여기까지 성공적으로 분류했다”고 표현하면 안 된다. 포기 구간은 attempt ledger와 함께
해석해야 한다.

### `live_context_attempts`

```mermaid
stateDiagram-v2
    [*] --> RETRYABLE_FAILURE: snapshot/model/payload 전 일시 실패
    RETRYABLE_FAILURE --> RETRYABLE_FAILURE: 같은 runKey·range 재시도
    RETRYABLE_FAILURE --> PREPARED: payload 생성·영속
    RETRYABLE_FAILURE --> ABANDONED: 총 3회 실패
    [*] --> PREPARED: 첫 실행에서 payload 영속
    PREPARED --> UNKNOWN_APPLY_RESULT: PUT 결과 불명
    PREPARED --> PROCESSED: 적용 성공
    PREPARED --> ABANDONED: 출력 거부
    PREPARED --> STALE: snapshot stale
    UNKNOWN_APPLY_RESULT --> PROCESSED: recovery 확인
    UNKNOWN_APPLY_RESULT --> ABANDONED: recovery terminal
    UNKNOWN_APPLY_RESULT --> STALE: recovery stale
```

- note마다 unresolved attempt는 최대 하나다.
- `RETRYABLE_FAILURE`에는 snapshot key, payload bytes, hash가 모두 없다.
- `PREPARED`, `UNKNOWN_APPLY_RESULT`, `PROCESSED`에는 셋이 모두 있다.
- payload가 영속된 뒤에는 classifier를 다시 호출하지 않는다. recovery GET으로 server 상태를
  먼저 확인하고, run이 없을 때만 동일 bytes를 같은 runKey로 다시 PUT한다.
- `PROCESSED`와 `ABANDONED`는 attempt terminal 전이와 watermark 전진을 한 transaction으로
  저장한다. `STALE`과 `UNKNOWN_APPLY_RESULT`는 watermark를 전진시키지 않는다.
- timeout은 성공으로 숨기지 않는다. 외부 await 전에 정한 exact durable intent만 최대 1초의
  shielded DB reconciliation으로 재생한다.

## server wire 계약

adapter는 다음 네 표면을 strict schema로 읽는다.

| 동작 | 경로 |
|---|---|
| discovery | `GET /internal/v1/transcript-updates` |
| segment page | `GET /internal/v1/notes/{noteId}/transcript-segments` |
| immutable snapshot | `GET /internal/v1/notes/{noteId}/context-classification/snapshot` |
| apply / recovery | `PUT·GET /internal/v1/notes/{noteId}/context-classification/runs/{runKey}` |

HTTP status와 `error.code`, note/run identity, sequence·boundary, payload hash가 하나라도
어긋나면 contract failure다. 인증 실패는 retry budget을 쓰지 않고 lane을 막는다. apply의
연결 실패는 재시도 가능하지만, write 여부를 알 수 없는 transport/5xx 계열은 UNKNOWN으로
남겨 중복 classifier 호출을 막는다.

apply body는 APP-452의 resolved DTO에서 operation을 다시 도출한다. 모델의 raw operation
자기 보고는 신뢰하지 않는다. `CREATE`, `AMEND`, `CORRECT`, `RETRACT`, `RESOLVE`,
`REAFFIRM`과 drop·provenance를 NFC 정규화하고 RFC 8785 canonical JSON bytes로 만든 뒤
SHA-256을 넣는다. DB에 저장한 bytes와 PUT bytes가 같다.

현재 이 PR에는 APP-451/453의 생성 OpenAPI artifact pin과 배포 revision preflight가 없다.
MockTransport 회귀는 adapter가 기대하는 계약을 증명하지만 실제 server 배포와 동일하다는
증명은 아니다.

## 관측성

- tick report는 note별 gate, attempt/lane outcome, error type과 transcript fetch, batch wait,
  snapshot, model, payload, persist, apply/recovery, total 지연을 구분한다.
- log와 metric 어디에도 transcript, 모델 payload, exception message, candidate 내용을 싣지 않는다.
- note/run/hash/range는 metric label에 싣지 않는다. 상관 추적이 필요해 log에만 남긴다.
- classifier callback은 모델 호출 시간, token usage, provider request ID를 별도로 수집한다.
  judge 호출의 비용·지연은 제품 classifier 지표와 합치지 않는다.
- 유료 평가는 `LIVE_CONTEXT_PUBLIC_EVAL` JSON 한 줄에 dataset version, classifier 계약 version,
  case별 실제 의미 단위·saturation·matcher 실패, classifier 18회와 judge 1회의 지연·token을
  분리해 남긴다. 실행 log의 이 줄만 보존해도 모델·prompt 변경 전후를 case 단위로 대조할 수 있다.
- 빈 성공과 실패를 구분하며 note 하나의 실패가 worker 반복을 끝내지 않는다.

## 모델 품질 평가

공개 합성 진단 dataset은
[`tests/fixtures/live_context/public_smoke.yml`](../../../tests/fixtures/live_context/public_smoke.yml)에
독립적으로 버전 관리한다. 18개 case가 CREATE 7 kind, AMEND, CORRECT, RETRACT, REAFFIRM,
RESOLVE와 무출력·과잉 분류 반례를 소유한다.

| 영역 | case |
|---|---|
| 새 durable 단위 | ISSUE, DECISION, QUESTION, INSIGHT, STATUS_REPORT, AGENDA, ACTION_ITEM |
| 기존 후보 변경 | 숫자 CORRECT, 조건 AMEND, 명시적 RETRACT·REAFFIRM |
| 질문 해소 | STATUS_REPORT/AGENDA 답변 RESOLVE, 후속 질문은 미해소 |
| 과잉 분류 방지 | 채택 안 된 제안, 미발생 위험, 미검증 가설, backchannel, 단순 안건 전환 |
| 복합 발화 | 네 facet을 따로 만들고 불완전한 질문은 닫지 않음 |

합격은 deterministic semantic-unit matcher와 `requireEmpty` 반례가 결정한다. structured-output
judge는 faithfulness, completeness, no-overreach, evidence alignment를 보조 진단한다. judge는
정답·환각·누락 세 calibration을 구분해야 하며, 실패하거나 calibration을 못 통과해도 matcher
결과는 보존된다. case 하나의 예외도 나머지 case 실행을 막지 않는다.

이전 6-case 유료 smoke에서는 durable 출력이 필요한 5건이 모두 빈 결과였고 무출력 1건만
맞아 deterministic matcher 기준 1/6이었다. 빈 출력에도 judge completeness가 높게 나온
사례가 있어 누락 calibration을 추가했다. 이 결과는 과거 6-case harness의 진단이며 현재
18-case dataset의 결과로 재사용하지 않는다.

현재 18-case 실제 모델 평가는 API key가 없는 환경이라 실행하지 못했다. 합성 oracle을 실제
classifier resolver와 matcher에 통과시킨 offline 계약 검사는 18/18이다. 이것은 dataset과
matcher 배선의 검증이지 모델 품질 검증이 아니다. 공개 18-case를 통과해도 승인된 88-session
비공개 TRAIN/DEV/TEST production gate를 대체하지 않는다.

유료 평가는 명시적으로 다음처럼 실행한다.

```bash
LLM_API_KEY=<secret> \
uv run pytest tests/evaluation/live_context/test_public_smoke.py \
  -m eval -s --log-cli-level=INFO
```

`LLM_BASE_URL`이 설정돼 있으면 로컬 gateway 오평가를 막기 위해 실패한다. 기본 `uv run
pytest`는 eval marker를 제외하므로 과금되지 않는다.

## 검증 증거

현재 worktree의 최종 로컬 검증 결과다.

| 검사 | 결과 |
|---|---|
| Ruff lint | 통과 |
| Ruff format check | 490 files already formatted |
| mypy | 482 source files, 오류 없음 |
| import-linter | 7 contracts kept, 0 broken |
| 전체 pytest | 1957 passed, 10 skipped, 183 deselected |
| 공개 dataset offline oracle | 18/18 matcher 통과 |
| 공개 18-case 유료 모델 평가 | 미실행 — API key 없음 |
| 88-session private production gate | 미실행 |

전체 pytest의 `183 deselected`에는 과금되는 eval이 포함된다. 이 수치를 실제 모델 품질
통과로 읽으면 안 된다.

## 활성화·리뷰 관문

다음이 끝나기 전에는 compose와 `.env.example`의 `LIVE_CONTEXT_ENABLED=false`를 유지한다.

1. APP-451/453 생성 계약 commit에서 OpenAPI artifact를 재생성하고 AI adapter fixture/hash와
   대조한다.
2. 배포된 server가 노출하는 contract revision을 pin한 값과 preflight한다.
3. 18-case 유료 smoke를 pinned 모델·prompt로 실행해 case별 matcher 결과와 classifier/judge
   비용·지연을 남긴다.
4. production 품질 판단에는 별도로 승인된 88-session private gate 결과를 사용한다.
5. APP-452가 대상 상위 branch에 먼저 반영됐는지 확인하고 APP-466을 최신 상위 branch와
   맞춘다.

PR은 이 관문이 남아 있는 동안 draft로 유지한다. 이 문서와 Linear에는 “로컬 상태 기계 구현
완료”와 “운영 활성화/실제 모델 품질 미검증”을 동시에 기록해야 한다.

## 코드 지도

| 찾는 것 | 위치 |
|---|---|
| batch 선택 | `application/policies/live_batching.py` |
| tick·recovery-first 조율 | `application/services/live_dispatch/` |
| durable DTO·transition | `application/dto/live_dispatch.py`, `live_transitions.py` |
| PostgreSQL ledger | `infrastructure/persistence/live_context/`, migration `0007` |
| server strict adapter | `infrastructure/server/live_context.py` |
| canonical apply bytes | `infrastructure/server/live_context_payload.py` |
| worker·수명 조립 | `infrastructure/workers/live_dispatch.py`, `infrastructure/container.py` |
| 관측성 | `infrastructure/observability/live_dispatch.py`, `live_classifier.py` |
| 공개 평가 | `tests/evaluation/live_context/`, `tests/fixtures/live_context/public_smoke.yml` |
