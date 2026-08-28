# APP-466 codex 리뷰 기록

## 회차 1 — 2026-08-26 — HEAD `57aa3ea` — 범위: 전체(dev 대비)

지적 2건 (P2 1 · P3 1). 수용 2 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P2 | local | downgrade 안내가 `0006`을 가리킴 | `0008_live_context_dispatch.py:3` | 수용 |
| P3 | local | `runKey` 회귀 검사가 canonical 규약을 못 막음 | `test_live_context_payload.py:212` | 수용 |

**이식이라 옛 코드 자체는 이미 리뷰를 통과했습니다.** 이번 회차는 새 토대에 맞추며 손댄
여섯 자리와 그 주변을 봤고, 옮긴 import와 조립 경로에서는 결함이 안 나왔습니다.

### downgrade 안내

마이그레이션이 `0007`을 선행으로 두는데 설명은 `0006`을 가리켰습니다. 그대로 내리면
`0008` 테이블뿐 아니라 **`0007`의 trigram 색인까지 사라져 전사 검색이 순차 검색이 됩니다.**

### 무는 게 없던 회귀 검사

`runKey` 검증을 opaque 정규식에서 `CANONICAL_TSID`로 바꾸면서 붙인 테스트가 공백 포함
문자열 하나만 썼습니다. **그 값은 옛 정규식으로도 거부되므로, 검증이 통째로 되돌아가도
테스트가 통과합니다.** `legacy_key`·12자·첫 글자가 `F`를 넘는 값·소문자를 더했습니다.

되돌려서 확인했습니다 — 옛 정규식으로 바꾸면 **4건이 빨개집니다.** 전에는 0건이었습니다.

## 회차 2 — 2026-08-26 — HEAD `6e5b784` — 범위: 전체(dev 대비)

지적 0건. **남은 P1·P2: 0건.**

회차 1의 두 수정과 그 주변에서 새 결함이 안 나왔습니다. `runKey` 회귀 사례 다섯을 포함한
대상 단위 테스트 24개와 ruff 검사를 리뷰어가 직접 돌려 확인했습니다.

**다만 결과 줄(`- P1·P2 없음`)을 안 냈습니다.** 프로토콜상 형식을 못 지킨 회차는 통과로
세지 않습니다. 지적이 0건인 것과 형식이 어긋난 것은 다르므로, 병합 전에 한 번 더 돌려
결과 줄을 받아야 합니다.

## 실서버 통합 확인 — 2026-08-26 — heymoa-server `dev` `3db7f897`

**띄워서 붙였습니다.** 서버를 로컬 프로파일로 올리고(`bootRun --spring.profiles.active=local`,
DB는 컨테이너 `:55433`) 우리 `HttpLiveContext` 로 직접 호출했습니다.

**경로 둘이 우리가 모르는 사이에 바뀌어 있었습니다.** 계약 문서에도 없고(그 둘은
`openapi3-server.yml` 소관), 우리 테스트는 전부 우리가 상상한 응답으로 돌고 있었습니다.

| 우리 | 서버 | 결과 |
|---|---|---|
| `/internal/v1/transcript-updates` | `/internal/v1/notes/transcript-cursors` | **404** |
| `/internal/v1/notes/{id}/transcript-segments` | `/internal/v1/notes/{id}/transcript` | **404** |

**worker 가 매 폴링 404 를 받아 lane 이 영영 아무것도 안 했을 것입니다.**

그리고 `segments` 가 `404 NOTE_NOT_FOUND` 를 계약 위반으로 다뤘습니다. discovery 와 이 호출
사이에 노트가 사라질 수 있고, 그러면 그 lane 이 매 cycle 같은 오류로 재시도합니다.
snapshot 과 같은 신호(`LiveSnapshotStoppedError`)를 내서 `STOPPED_NOT_FOUND` 로 멈춥니다.

**맞았던 것도 적어 둡니다** — 응답 봉투(`AppResponse`), 질의 파라미터(`after`·`limit`),
segment 필드(`startedAtMs`·`endedAtMs`·`finalizedAt`·`speakerLabel`), classification 경로 셋,
인증 헤더는 전부 실제 서버와 맞았습니다.

고친 뒤 다시 붙여 `discover()` 가 실서버에서 `()` 를 받는 것을 확인했습니다.

## 회차 3 — 2026-08-26 — HEAD `e2be133` — 범위: 전체 · 넓은 축 점검

지적 3건 (P2 2 · P3 1). 수용 1 / **보류 2**.

축 일곱을 훑었습니다 — DB N+1·질의 패턴, 테스트 커버리지, 관측 커버리지, 코드 관습,
주석·docstring, 확장성, 동시성.

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P2 | blast | `pending_note_ids` 조건에 맞는 색인이 없음 | `persistence/live_context/repository.py:58` | **수용·수정** |
| P2 | blast | 한 tick 이 lane 을 순차 처리 | `services/live_dispatch/service.py:119` | **보류 — 설계 판단** |
| P3 | local | 진행 상태와 미해결 attempt 를 따로 조회 (N+1) | `services/live_dispatch/service.py:150` | **보류** |

깨끗했던 축 — 관측(실패가 지표·로그에 남고 본문·시크릿이 안 샘), 의존 계약(`lint-imports`
8/0), 주석·docstring, 동시성(advisory single-flight 가 worker 여럿을 막음).

### 색인 (수용)

`live_context_progress` 는 영구 보존이라 끝난 회의가 계속 쌓이는데, 1초마다 도는 poll 이
`lane_status`·`boundary_sequence`·`watermark_sequence` 를 보려고 표 전체를 읽었습니다.
`lane_status = 'ACTIVE'` 부분 색인을 `0008` 에 더했습니다.

### 순차 처리 (보류 — 되돌렸다)

지적은 맞습니다. note 3개가 각각 8초 deadline 을 쓰면 세 번째는 16초 뒤에 시작합니다.

**고쳐 봤고 되돌렸습니다.** `asyncio.gather` 로 바꾸니 취소 의미가 바뀌어
`test_reconciliation_이후_checkpoint가_외부_cancellation을_재전파합니다` 가 깨졌습니다 —
바깥이 취소될 때 shield 로 지켜 둔 회수 구간이 중간에 잘립니다. `asyncio.TaskGroup` 으로
바꾸니 `ExceptionGroup` 때문에 crash 복구 테스트 셋이 더 깨졌습니다.

**패치가 패치를 부르는 자리라 멈췄습니다.** 동시 lane 과 취소·회수 의미를 같이 정해야
하고, 그건 줄을 고쳐서 될 일이 아닙니다. 지금 tick 은 회의 하나를 전제로 정확하고,
여러 회의가 동시에 도는 것은 아직 실측이 없습니다.

### N+1 (보류)

`_tick_note` 가 note 마다 `get` 과 `unresolved` 를 따로 부릅니다. 활성 100개면 왕복 201회.
둘을 한 번에 내는 조회로 합칠 수 있지만, 위 동시성 결정과 같은 자리를 건드려서 함께 봅니다.

## 실서버 왕복 확인 — 2026-08-26 — heymoa-server `dev` `3db7f897`

**서버와 AI DB를 띄우고 회의 하나를 심어 dispatch 를 통째로 돌렸습니다.** 모델만 스텁이고
렌더·투영·payload·apply·회수·워터마크는 전부 실제 경로입니다.

```
seed  note 1 · 확정 발화 3줄
tick 1  run_key=… range=1..1 gate=TOKEN attempt=PROCESSED
tick 2  run_key=… range=2..2 gate=TOKEN attempt=PROCESSED
AI 원장     watermark=2 lane=ACTIVE
server 원장 APPLIED 2건
```

**양쪽 원장이 일치합니다.**

### 잡은 것 — snapshot 응답을 통째로 거절하고 있었습니다

server 의 `ContextSnapshotSegmentResponse` 가 `startedAtMs`·`endedAtMs` 를 싣는데, 우리
`TranscriptSegmentBody` 가 셋만 선언하고 `extra="forbid"` 라 **snapshot 파싱이 항상 실패**했습니다.
그 실패는 `LiveContractError` 로 올라가 lane 을 `BLOCKED_CONTRACT` 로 멈춥니다 — **회의마다
한 번 멈추면 다시 안 돕니다.**

**단위 테스트가 못 잡습니다.** 픽스처를 우리가 만들어서, 우리가 모르는 필드는 픽스처에도 없습니다.

받아서 버리는 필드로 선언했습니다. 회의 축 좌표라 우리 판단에 안 쓰지만, 선언을 빼면
응답이 거절됩니다.

### 남은 불일치 — `shortlistVersion`

server 의 `ContextApplyValidator.validateEnvelope` 가 `shortlistVersion != "v1"` 이면 거절합니다.
우리 배포값은 **v3** 입니다(3축 RRF). 지금은 apply 가 통째로 `REJECTED_INVALID` 입니다.

v1 로 바꿔 넣으면 왕복이 끝까지 성공하는 것을 확인했습니다 — **다른 결함은 없고 이 값 하나입니다.**
우리가 v1 로 되돌릴 수는 없습니다. shortlist 알고리즘이 실제로 v3 이고, 값을 거짓으로 적으면
server 가 저장한 provenance 가 거짓이 됩니다. **server 가 v3 를 받아야 합니다.** 전달했습니다.

## 컨테이너 짝 실행 — 2026-08-27

**양쪽을 이미지로 빌드해 한 네트워크에 올렸습니다** (`infra/compose.pair.yml`). 어제는
server 를 호스트 JVM 으로 띄우고 우리 앱은 아예 안 띄웠습니다 — DB 둘만 컨테이너였습니다.

여기서만 지나가는 자리가 있습니다.

```
이미지 빌드   ·  컨테이너 환경변수  ·  서비스 이름 해석
마이그레이션 선행  ·  worker 기동과 fail-closed pin
```

특히 마지막 — 어제는 `LiveDispatchService` 를 직접 만들어서 **`_start_live_dispatch` 와 계약
pin 을 한 번도 안 탔습니다.** 이번에 `LIVE_CONTEXT_ENABLED=true` 로 조립이 통과하고 worker 가
자기 발로 폴링하는 것을 봤습니다.

```
discovery → segments(5ms) → snapshot(3ms) → 모델 호출
```

배관이 끝까지 돕니다. 모델 키가 가짜라 거기서 멈춥니다.

### 잡은 것 — 실패가 지표에서 성공과 구분이 안 됐습니다

`AuthenticationError` 로 매 cycle 죽는 note 가 `error_type=none` 으로 찍혔습니다. 진실은
`실시간 note 처리를 격리했습니다` 로그 한 줄에만 있고 **지표는 조용했습니다.**

`observable_error_type` 이 목록 밖 값을 `None` 으로 내리기 때문입니다. 그 함수가 **두 역할을
겸하고 있었습니다** — server 가 준 실패 문구 세정(전사 본문이 올 수 있어 한 칸으로도 못 모음)과
예외 종류 표시. 뒤엣것만 `other` 로 모으게 갈랐습니다. cardinality 는 그대로 묶입니다.

**그 결함을 계약으로 못박던 테스트가 있어서** 같이 뒤집었습니다. 반대쪽(실패가 없으면 `none`)도
같이 덮었습니다.

### 짝 레포와 물린 것

| 무엇 | 어디 | 상태 |
|---|---|---|
| `shortlistVersion` v3 | heymoa-server APP-503 | **취소됐다.** 계약은 계속 `v1` 만 받는다 — 우리가 wire 로 나갈 때만 바꾼다(`live_context_payload.py:31`) |
| `speaker` 키가 빠지는 판 | heymoa-server APP-502 | **취소됐다.** 계속 `null` 로 나온다 — 우리 쪽은 양쪽 판을 이미 덮었다 |
| 거절 사유가 한 칸뿐 | heymoa-server APP-504 | Backlog |
| TSID 정규식 첫 글자 | APP-501 | Backlog |
| `revisionSource` 에 `POSTPROCESS` | 서버 이슈 미생성 | APP-458 이 PRO-34 로 옮겨져 지금은 필요 없다 |
| shortlist 저장 · `REAFFIRM` 노출 | 서버 이슈 미생성 | 셋으로 가르는 안(명시적 유지 / 봤지만 무언 / 안 봄)과 함께 |

**heymoa-server `dev` 는 `11d2ea01`, 계약 미러는 docs `main` `5336f6a` 다** (APP-459 병합).
그 판으로 우리 계약 테스트 11개가 통과한다. 분석 콜백 FAILED 에 `analysisId` 가 required
로 들어갔고 우리는 예전부터 싣고 있어서 코드 변경이 없다.

**SHA 를 코드에 박지 않는다.** 그 게이트(`SUPPORTED_SERVER_CONTRACT_SHA`)는 값이 `None`
일 때만 막는 구조라 아무것도 안 막고 있었고 회차 4 에서 지웠다.


**`infra/compose.pair.yml` 은 heymoa-server 의 `deploy/app/Dockerfile` 을 검증하는 유일한
자리이기도 하다.** 그쪽 spotless 대상이 `src/**/*.kt` 와 `*.gradle.kts` 뿐이라 `deploy/` 아래는
어떤 도구도 안 본다고 그쪽이 밝혔다. 이 compose 가 깨지면 그쪽에 알려야 한다.

## 회차 4 — 2026-08-28 — HEAD `04bafd6` — 범위: 전체(dev 대비)

P1 둘, P2 둘, P3 하나. 넷 다 코드로 대조해 사실을 확인하고 고쳤다(`b570fab`).

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P1 | 모델 401이 `BLOCKED_AUTH`로 안 가고 lane이 `ACTIVE`로 남아 poll마다 유료 호출이 반복된다 | `is_llm_auth_failure`를 더해 401·403을 `LiveAuthError`로 번역한다. `is_retryable_llm_failure`는 408·409·429·5xx만 본다 |
| P1 | "계약 pin이 막는다"고 설정 docstring·compose 주석·이 문서가 적었는데 그 모듈은 SHA가 `None`일 때만 막는 구조였고 값이 박혀 있어 아무것도 안 막았다. `e51e1fd`에서 지우고 문서를 안 고쳤다 | 없는 보호를 되살리지 않고 실제 보호를 적는다 — 빌드 때 `test_server_contract.py`, 실행 중에는 `LiveContractError` → 회의 단위 `BLOCKED_CONTRACT` |
| P2 | 회의를 직렬로 처리해 뒤쪽 lane이 앞쪽 호출 시간만큼 밀린다 | anyio task group으로 동시 실행 |
| P2 | 부분 색인이 `lane_status`만 걸러 끝난 회의가 영구히 남는다. 완료를 뜻하는 lane 값이 없다 | 조회를 합집합으로 갈라 각 갈래가 자기 색인을 쓰게 하고, 색인 predicate를 조회와 맞춘다 |
| P3 | note 단위 실패 로그에 반복 억제가 없다 | 아래 「남은 것」이 이미 들고 있다. 안 고쳤다 |

### 직렬 → 동시가 왜 두 번 되돌아왔나

같은 자리를 세 번 만졌고 앞의 두 번은 되돌렸다. 원인이 셋이었다.

- `asyncio.gather`는 자식을 raw Task로 띄운다. anyio의 cancel scope 밖이라 **checkpoint의 shield가 안 듣고** 원장 기록이 중간에 끊긴다
- anyio task group은 자식의 `BaseException`을 `BaseExceptionGroup`으로 감싼다. 부르는 쪽이 `_Crash`를 그대로 봐야 해서 하나짜리 묶음은 푼다
- anyio는 **자식이 던진 `CancelledError`를 실제 취소와 구분하지 못해 삼킨다.** 기록해 두었다가 그룹 밖에서 다시 올린다

### 픽스처가 조용히 깨져 있었다

가짜 모델의 실시간 스키마 이름을 클래스명 `RawOutput`으로 짐작해 뒀는데 실제 선언은
`live_context`다(`output.py:147`). `f75a638` 뒤로 실시간 lane이 fake에서 **전부
`schema_invalid`로 떨어져 있었다.** 컨테이너로 다시 돌려서야 보였다.

## 회차 5 — 2026-08-28 — HEAD `b570fab` — 범위: 전체(dev 대비)

P1 하나, P2 하나, P3 셋. 전부 고쳤다(`d77bff8`).

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P1 | **회차 4의 인증 수정이 반쪽이었다.** classifier가 `LiveAuthError`를 내게 했지만 `execution._classify`가 그것을 안 잡아, 예외가 note 단위 일반 격리까지 올라가 lane은 `ACTIVE`로 남았다 | `_classify`에 분기를 더해 `BLOCKED_AUTH`로 넘긴다. 회귀 테스트를 붙였다 |
| P2 | `.env.example`이 지워진 계약 pin을 아직 기동 게이트라고 안내한다 | 설정 docstring·compose와 같은 문구로 맞춘다 |
| P3 | note 단위 실패 로그가 poll마다 쌓인다 | tick 관측자와 같은 방식으로 접는다. 한 번 지나가면 다시 낸다 |
| P3 | 동시 처리가 회귀 테스트로 고정되지 않았다 | barrier 테스트를 붙였다 |
| P3 | 파일이 쪼개는 선을 넘겼는데 근거가 없다 | 모듈 docstring에 근거와 되돌리는 조건을 적는다 |

### 처음 쓴 회귀 테스트는 안 물었다

동시 처리 테스트의 단언이 `both.is_set()`이었는데 **순차판에서도 참이 된다.** 첫 회의가
안쪽 deadline에 걸려 격리되고, 둘째 회의가 barrier를 채우기 때문이다. 순차로 되돌려
실제로 돌려보고서야 보였다.

단언을 "두 회의가 모두 실패 없이 끝난다"로 바꾸고 다시 재서 `TimeoutError`가 나는 것을
확인했다. **안 재봤으면 고쳤다고 적고 실은 안 고친 것이 된다.**

## 회차 6 — 2026-08-28 — HEAD `7ec4d2d` — 범위: 전체(dev 대비)

P1 둘, P2 하나, P3 셋. 전부 고쳤다(`41927b1`). **P1 둘 다 회차 5의 수정이 만든 것이다.**

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P1 | 무제한 fan-out이 연결 풀을 자기 교착으로 만든다. 회의 하나가 advisory lock 연결을 cycle 내내 쥐고 그 안에서 원장 쓰기가 하나 더 쓴다. 기본 풀 15를 회의가 다 먹으면 그 쓰기가 연결을 기다리는데, **그 쓰기가 끝나야 lock이 풀린다.** 같은 engine을 쓰는 채팅·분석도 같이 굶는다 | `LIVE_CONTEXT_MAX_CONCURRENCY`(기본 4)로 막는다. **줄은 lock 바깥에서 선다** — 안쪽이면 연결을 쥔 채 기다린다 |
| P1 | `BLOCKED_AUTH`에서 돌아올 길이 없다. `resume_lane`은 테스트만 부르고, 폴링은 `ACTIVE`만 고르며, discovery로 다시 들어와도 lane이 막혀 있으면 바로 돌아선다 | 기동 때 한 번 되살린다. 자격 증명이 바뀌는 신호가 재기동이고, 폴링에서 부르면 이것이 막으려던 무한 재시도가 그대로 일어난다 |
| P2 | 격리 범위 안내가 discovery 경로에 거짓이다. 회의 목록 응답이 어긋나면 그 tick이 통째로 멈춘다 | 두 범위를 갈라 적는다 |
| P3 | 인증 회귀 테스트가 이미 번역된 예외를 주입해 경계를 우회한다 | 실제 `AuthenticationError(401)`부터 잇는다 |
| P3 | discovery 반복 실패 로그가 접히지 않는다 | 같은 규칙으로 접는다. 접는 상태는 서비스가 갖는다 — 모듈에 두면 인스턴스 사이로 샌다 |
| P3 | 파일 크기 예외 근거가 같은 커밋으로 이미 깨졌다 | 실제 책임 셋(fan-out·lane 판정·로그 접기)에 맞춰 다시 적는다 |

### 검증이 스스로를 속였다

회차 5 기록의 "정상 키로 되돌리니 lane이 `ACTIVE`로 복귀"는 **거짓이었다.** 재기 직전에
SQL로 `lane_status='ACTIVE'`를 직접 UPDATE하고 그 결과를 복구로 읽었다. 그 한 줄이
없었으면 안 돌아왔고, 그것이 P1의 내용이다.

이번에는 DB를 안 건드리고 재기동만으로 되살아나는 것을 확인했다 —
`인증 차단 lane 을 되살렸습니다: count=1`.

**픽스처를 손으로 만들 때 결과를 미리 심지 않았는지 본다.** 이 세션에서 두 번째다
(첫 번째는 동시 처리 회귀 테스트가 순차판에서도 통과한 것).

## 회차 7 — 2026-08-28 — HEAD `41927b1` — 범위: 전체(dev 대비)

P1 둘, P2 하나, P3 넷. 전부 고쳤다(`59ba34a`). **둘 다 회차 6 수정의 빈틈이다.**

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P1 | 상한이 `gt=0`뿐이라 풀 크기(15) 이상을 주면 보호가 그대로 사라진다 | 풀 크기를 `engine`에 명시(`POOL_CAPACITY`)하고 조립에서 그 3분의 1로 자른다. 회의 하나가 최대 둘을 쓰므로 셋으로 나누면 채팅·분석이 굶지 않는다 |
| P1 | 기동 복구가 한 번 실패하면 다시 시도하지 않는다. DB가 곧 정상화돼도 그 회의는 다음 재기동까지 안 돌아온다 | 성공할 때까지 매 tick 다시 본다 |
| P2 | compose 주석만 옛 격리 범위로 남았다 | `.env.example`·settings와 같은 문구로 맞춘다 |
| P3 | retryable discovery 실패는 빈 목록으로 바뀌어 tick이 정상 종료하므로, 그것을 회복으로 읽어 접기가 매 tick 풀린다 | 회복 시점을 discovery 성공이 직접 알려준다 |
| P3 | 상한 규칙이 회귀 테스트로 고정되지 않았다 | `max_concurrency=1`로 두 회의를 넣어 둘째가 lock 밖에서 기다리는지 잰다. 4로 올리면 실패한다 |
| P3 | seed의 segment id가 16개마다 반복된다 | 16진수 세 자리로 넓힌다 |
| P3 | 가짜 모델 파일이 쪼개는 선을 넘겼는데 근거가 없다 | 적는다 |

컨테이너에서 확인한 것: `LIVE_CONTEXT_MAX_CONCURRENCY=99` → `capped=5 pool=15` 경고,
잘못된 키 → `BLOCKED_AUTH`, 정상 키 재기동 → `되살렸습니다: count=1` → `ACTIVE`,
segment id 10건 전부 고유.

## 회차 8 — 2026-08-28 — HEAD `c1e6aa9` — 범위: 전체(dev 대비)

P1 하나, P2 둘, P3 둘. 전부 고쳤다(`7cd00d7`). **앞 회차 수정의 파생이 아닌 새 자리다.**

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P1 | recovery가 `IN_PROGRESS`를 받으면 기다리기만 한다. server가 apply 중에 죽으면 run row만 남고 **그것을 끝낼 워치독이 server에 없다** — 그 회의의 watermark가 영원히 안 움직인다 | 같은 runKey로 다시 PUT한다. `ApplyContextClassificationRunService.kt:20`이 terminal일 때만 replay하고 `IN_PROGRESS`면 다시 apply하므로, **재-PUT이 server가 주는 복구 수단이다** |
| P2 | apply·recovery의 일시 실패가 `error_type=none`인 정상 처리로 집계된다. server 장애가 모든 회의에 번져도 실패율이 안 오른다 | `CycleIntent.failure`에 실어 `execution_report`가 들고 간다 |
| P2 | retryable discovery 실패가 빈 목록 성공으로 바뀌어 tick 지표에서 사라진다 | 삼킨 실패 유형을 tick 보고에 싣는다 |
| P3 | 상한 회귀 테스트가 조립의 클램프를 안 지난다 | `_live_concurrency`를 직접 잰다 |
| P3 | 풀 배분 설명의 산술이 구현과 반대다 | 회의 수와 커넥션 수를 갈라 적는다 |

### 잘못된 동작이 테스트로 굳어 있었다

`test_recovery_IN_PROGRESS는_attempt를_그대로_보존합니다`가 `apply_calls == []`를 단언하고
있었다. 고치려면 그 테스트를 먼저 뒤집어야 했다.

**테스트가 계약을 확인하는 게 아니라 구현을 복사한 자리다.** 계약(server 코드)을 직접
읽어서야 어느 쪽이 맞는지 갈렸다.

### 되풀이된 결함 — 실패 은폐

회차 4~8이 낸 P1·P2 아홉 중 **넷이 실패 은폐다.**

| 회차 | 무엇이 숨었나 |
|---|---|
| 4 | 없는 계약 게이트를 문서 셋이 있다고 주장 |
| 6 | 인증 차단 lane이 복구되지 않는데 아무 신호도 없음 |
| 8 | apply·recovery 일시 실패가 `error_type=none` |
| 8 | retryable discovery 실패가 성공 tick |

`code-review` skill이 되풀이 결함으로 적어 둔 것 그대로다.

## 회차 9 — 2026-08-28 — HEAD `7cd00d7` — 범위: 전체(dev 대비)

P1 하나, **P2 0**, P3 하나. 전부 고쳤다(`2305025`).

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P1 | 회차 8에 붙인 `IN_PROGRESS` 재-PUT이 상한을 안 탄다. PUT이 매번 실패하면 tick마다 GET·PUT 두 번이 영원히 나가 server 장애를 증폭한다 | 세 번 밀고도 안 끝나면 `ABANDONED`로 보낸다 |
| P3 | 클램프 테스트가 helper 산술만 재서, 조립에서 클램프를 빼도 통과한다 | `live_dispatch`를 실제로 불러 limiter 상한을 잰다 |

### 횟수를 원장에 셀 수 없다

처음에는 `save_retryable_failure`로 `retry_count`를 올리려 했다. **그 상태
(`RETRYABLE_FAILURE`)는 payload가 없어야 한다는 불변식을 갖는다** — DB 체크 제약
(`ck_live_attempt_payload_by_status`)과 같은 것이고, 지켜야 할 payload를 버리는 셈이다.

`ValueError`가 났는데 note 격리 로그에 삼켜졌고, 테스트는 느슨한 단언
(`commits == [] or ...`)으로 **통과했다.** 단언을 조이고서야 보였다.

그래서 횟수는 메모리에만 둔다. 프로세스가 다시 뜨면 한 번 더 밀어 보는데, 그 사이
server가 고쳐졌을 수 있으므로 그것이 맞다.

### 느슨한 단언 — 이 세션에서 세 번째

| 어디 | 무엇이 통과했나 |
|---|---|
| 회차 5 동시 처리 테스트 | `both.is_set()`이 순차판에서도 참 |
| 회차 6 인증 복구 확인 | 재기 직전에 SQL로 `ACTIVE`를 심음 |
| 회차 9 재-PUT 상한 | `commits == [] or ...`이 빈 목록으로 통과 |

셋 다 **돌연변이를 넣어 다시 재기 전까지는 초록이었다.** 이후 새 회귀 테스트는
반드시 되돌려서 실패하는 것까지 확인한다.

## 회차 10 — 2026-08-28 — HEAD `2305025` — 범위: 전체(dev 대비)

P1 셋, P2 하나, P3 하나. **다섯 다 회차 9의 메모리 카운터 한 곳에 붙었다** — 그 선택이
틀렸다는 신호다. 전부 고쳤다(`de3afb2`).

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P1 | 상한이 `IN_PROGRESS`에만 걸려 404 재-PUT은 그대로 무한 루프 | 재전송 경로 둘을 `_republish` 하나로 모은다 |
| P1 | 프로세스별 카운터라 컨테이너가 바뀌거나 다른 쪽이 lock을 잡으면 상한이 처음부터 다시 시작한다 — **아무것도 안 막는다** | 원장에 센다 (`count_republish`) |
| P1 | `ABANDONED` 저장 **전에** 카운터를 지워 DB 실패 한 번으로 상한이 초기화된다 | 원장 카운터라 이 문제가 사라진다 |
| P2 | terminal로 끝난 run의 항목이 dict에 영구히 남는다 | 같음 |
| P3 | 테스트가 최종 상태만 봐서 상한을 하나 늘려도 통과한다 | PUT 횟수를 정확히 셋으로 고정한다 |

### "원장에 못 센다"는 판단이 틀렸다

회차 9에서 메모리를 고른 근거는 `save_retryable_failure`가 payload 없는 attempt만
받는다는 것이었다. **그건 그 메서드의 제약이지 원장의 제약이 아니다.** `retry_count`
컬럼은 그대로 있고, `PREPARED`를 유지한 채 올리면 된다.

메서드 하나가 막혔을 때 **저장소 자체가 막혔다고 넘겨짚었다.** 컬럼과 제약을 직접
읽었으면 한 회차를 아꼈다.

### 재전송 경로가 둘이었다

`404`(server가 아직 그 run을 모름)와 `IN_PROGRESS`(server가 apply 중에 죽음). 한쪽만
막으면 다른 쪽으로 같은 루프가 난다. 고칠 때 **그 고침이 닿지 않는 경로를 먼저 센다.**

## 회차 11 — 2026-08-28 — HEAD `de3afb2` — 범위: 전체(dev 대비)

P1 셋, P2 하나. **넷 다 회차 10의 durable 카운터 한 곳.** 지적은 전부 사실이었다.

| 등급 | 무엇 |
|---|---|
| P1 | PUT이 끝난 **뒤**에 세서 호출 중 종료가 상한을 우회한다 |
| P1 | 결과 불명 PUT은 `None`을 돌려줘 세는 경로를 아예 안 지난다 |
| P1 | `_promote`가 `retry_count`를 안 지워서, payload 전에 두 번 실패한 attempt가 **첫 재-PUT 실패에 바로 버려진다** |
| P2 | terminal intent에 증가 전 attempt를 넣어 재생이 `ValueError`를 낸다 |

여기서 **상한이라는 선택 자체를 반려하고 backoff로 되돌렸다.** 근거는 "막아야 할 것은
증폭이지 재전송이 아니다"와 "`ABANDONED`는 요구받지 않은 동작이다"였다. **뒤엣것이
틀렸다** — 회차 12 참조.

## 회차 12 — 2026-08-28 — HEAD `be6a325` — 범위: 전체(dev 대비)

P1 셋, P2 둘, P3 하나. **반려가 반박당했고 철회했다**(`20aa33b`).

| 등급 | 무엇 |
|---|---|
| P1 | recovery GET 실패는 backoff를 안 탄다 — server 장애의 첫 요청이 그것이다 |
| P1 | 메모리 backoff는 다중 컨테이너·재기동에서 상한이 아니다 |
| P1 | **"구간을 안 버린다"가 그 뒤 전부를 막는다** — `_tick_note`는 attempt가 있으면 항상 재개하므로 미해결 하나가 head-of-line blocker가 된다 |
| P2 | 쉬는 tick에 실패가 안 남아 `error_type`이 `none`으로 보인다 |
| P2 | `note_id` 키가 이전 run의 휴식을 다음 run에 전염시킨다 |
| P3 | 다른 worker가 끝낸 note의 항목이 누적된다 |

### 정본을 안 읽고 반려했다

codex가 `APP-452 spec.md:541`을 인용했다.

> 모델·network·5xx 같은 일시 실패는 **상한까지 재시도하고, 상한을 넘으면 `ABANDONED`
> 경로로 전진**시킨다. 포기 구간은 APP-458이 종료 후 재분류한다.

`ABANDONED`는 내가 회차 9에서 발명한 것이 아니라 **정본이 정한 것**이다. "요구받지 않은
동작"이라고 적을 때 spec을 열지 않았다.

**설계를 반려하기 전에 정본부터 읽는다.** 반려는 근거가 있어야 하고, 이 레포에서 근거의
첫 자리는 spec이다.

(다만 spec의 "APP-458이 재분류한다"는 전제는 지금 없다 — 그 이슈는 PRO-34로 옮겨졌다.
live lane의 규칙은 그대로 서지만, 포기 구간을 받을 후속이 이 프로젝트 밖이라는 것은
남겨 둔다.)

### 되살릴 때 회차 10·11·12를 한꺼번에 반영했다

| 지적 | 이번 판 |
|---|---|
| 예산 공유 | 전용 컬럼 `republish_count` |
| 뒤에 세서 우회 | **나가기 전에** 센다 — 중간 종료·결과 불명·GET 실패가 전부 포함된다 |
| GET 실패 미포함 | 같은 상한을 탄다 |
| terminal 재생 | 증가된 attempt로 만든다 |
| 메모리라 무의미 | 메모리 상태가 없다 |

"세는 것이 durable mutation"이라는 계약 변경이 따라온다 — `test_recovery_GET_own_timeout은_durable_mutation이_없습니다`의
기대를 바꿨다. 나가기 전에 세지 않으면 상한이 우회되므로, 그 예외는 의도다.

## 회차 13 — 2026-08-28 — HEAD `20aa33b` — 범위: 전체(dev 대비)

P1 하나, P2 둘, P3 하나. 전부 고쳤다(`4100bcc`). **P1이 셋에서 하나로 줄었다.**

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P1 | 상한 판정이 GET **앞**이라, 마지막 recovery가 `APPLIED`인데 우리 원장 commit만 실패하면 다음 tick이 **이미 적용된 run을 `ABANDONED`로 덮는다** | 순서를 가른다 — **세는 것은 나가기 전에, 포기 판정은 GET 뒤에.** server가 이미 끝냈으면 그것이 정답이다 |
| P2 | `validate_payload`가 trio만 봐서 payload가 남은 terminal 원장도 재전송 대상이 된다 | 미해결 상태까지 본다 |
| P2 | 상한 소진으로 버린 것을 이전 실패 사유로 기록한다 | `REPUBLISH_EXHAUSTED`로 못박는다 |
| P3 | 상한 테스트가 `MAX_FAILURES`로 단언해 상수를 바꿔도 양쪽이 같이 움직인다 | 리터럴 `3`으로 못박는다 |

### 세는 자리와 판정하는 자리는 다르다

회차 11·12가 "나가기 전에 세라"고 했고 그것은 맞다 — 뒤에 세면 중간 종료·결과 불명·GET
실패가 전부 상한을 우회한다. 하지만 **판정까지 앞으로 옮기면** server의 실제 상태를 안
보고 버린다.

```
세기(durable) → GET → server가 terminal? → 그것을 따른다
                                          → 아니면 상한 판정
```

### 느슨한 단언 — 이 세션에서 네 번째

| 어디 | 무엇이 통과했나 |
|---|---|
| 회차 5 동시 처리 | `both.is_set()`이 순차판에서도 참 |
| 회차 6 인증 복구 | 재기 직전 SQL로 `ACTIVE`를 심음 |
| 회차 9 재-PUT 상한 | `commits == [] or ...`가 빈 목록으로 통과 |
| **회차 13 상한 값** | 단언이 `MAX_FAILURES` 자신을 써서 상수를 바꿔도 같이 움직임 |

**운영값을 고정하는 단언은 리터럴로 쓴다.** 상수를 쓰면 그 상수의 회귀를 못 잡는다.

## 회차 14 — 2026-08-28 — HEAD `4100bcc` — 범위: 전체(dev 대비)

**P1 0.** P2 하나, P3 하나. 둘 다 고쳤다(`b2a0554`).

| 등급 | 무엇 | 어떻게 고쳤나 |
|---|---|---|
| P2 | `REPUBLISH_EXHAUSTED`가 observable 목록에 없어 원장에는 남는데 지표는 `none`을 낸다 | 목록에 등재한다. 그 목록은 **server가 준 문구를 거르는 장치**라, 우리가 만든 상수는 등재해야 통과한다 |
| P3 | 이번에 넣은 "미해결 상태만 재전송" 규칙이 고정돼 있지 않다 — 검사를 지워도 386개가 다 통과한다 | 가짜와 실 DB 양쪽에 회귀를 붙인다 |

### 되풀이된 결함 — 실패 은폐 다섯

| 회차 | 무엇이 숨었나 |
|---|---|
| 4 | 없는 계약 게이트를 문서 셋이 있다고 주장 |
| 6 | 인증 차단 lane이 복구되지 않는데 아무 신호도 없음 |
| 8 | apply·recovery 일시 실패가 `error_type=none` |
| 8 | retryable discovery 실패가 성공 tick |
| 14 | 상한 소진 사유가 원장에만 남고 지표는 `none` |

`code-review` skill이 "먼저 보는 되풀이된 결함"으로 적어 둔 항목이 이 브랜치에서 다섯 번
나왔다. **새 실패 사유를 만들 때는 그것이 지표까지 나가는지를 같이 본다.**

## 닫힘 — note 단위 실패 로그가 초당 한 줄

회차 5·6·7에 걸쳐 닫혔습니다. note 단위와 discovery 양쪽 다 **처음과 유형이 바뀔 때만**
냅니다. 개수는 tick 보고가 들고 있어서 접어도 잃는 것이 없고, 회복하면 다시 냅니다.

## 남은 것

- 전체 범위 회차에서 P1·P2 0건 확인 (회차 1이 전체 범위였고 0건 — 수정 뒤 한 번 더)
- `SUPPORTED_SERVER_CONTRACT_SHA` pin — APP-451/453 계약 artifact가 서야 채웁니다.
  그때까지 `LIVE_CONTEXT_ENABLED`를 켜도 worker가 안 뜹니다 (의도)
- 사람의 최종 수동 검토
