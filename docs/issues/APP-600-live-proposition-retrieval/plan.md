# Live 명제 추출·검색·전이 실험 — 구현 순서

- 이슈: [APP-600](https://linear.app/minswon/issue/APP-600)
- spec: docs `docs/app-600/live-proposition-retrieval:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-600/spec.md` @ `d086464`
- 프로젝트 브랜치: 없음. 사용자가 잠근 `dev @ d4b7cecd`에서 APP-600을 시작하고 APP-601 → APP-603 → APP-604 → APP-605를 앞 APP 브랜치 위에 순서대로 쌓는다
- APP 브랜치: `feat/app-600/live-proposition-retrieval` ← `dev @ d4b7cecd`
- 병합: 이번 세션은 merge·dev 배포를 하지 않고 APP 브랜치만 push한다. 전체 stacked 검증·리뷰가 끝난 뒤 별도 승인으로 정한 순서에 따라 내린다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | docs `origin/main @ 971a12a`의 `openapi3-server.yml`과 server pane 조사 결과를 확인했다. snapshot에는 `snapshotKey`·cutoff token이 없어 server가 stale snapshot 기반 CREATE를 판별하지 못한다. 같은 `runId` 재전송도 payload hash를 대조하지 않고 최초 결과를 반환하며 delta 하나의 실패가 run 전체를 거절한다. 따라서 compiler가 freshness, 동일 prepared payload 복구, apply 전 묶음 원자성을 완결한다. 기존 `Change[]`, note scope, target revision, citation 경계는 유지하고 표현 불가능한 수렴·분배는 APP-606 진단으로 남긴다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 기준선 코드는 clean `d4b7cecd`로 고정했다. holdout은 관측값으로 가장하지 않은 discordant-pair 가설과 exact conditional McNemar 산정으로 A/B 각각 111건을 잠근다. 정확도 효과·지연·token·cache·cost 문턱은 결과를 보지 않은 hypothesis이며 합성 표본의 외적 타당성이나 실제 효과를 보증하지 않는다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 제품 경로는 `LiveContextClassifier` → `agent/live/graph.py` → `application/services/live/{retrieval,derive_changes}.py` → `live_dispatch`다. 모델 형식은 `agent/live/model_io/`, 정책은 `application/policies`와 `infrastructure/policies`, 검색 구현은 `persistence/live/proposal_index.py`, 실험 경로는 `benchmarks/experiment/`·`benchmarks/live/`다. server 원장·wire와 기존 vector column은 그대로 두며, 새 vector 공간은 후보가 확정될 때만 병렬 migration을 계획한다 |
| 되돌리기 | 복구 비용은 얼마인가 | 설계검토 전 candidate bundle은 APP 브랜치 커밋 revert 한 번이다. production 선택은 `infrastructure/policies/live.yml`을 이전 구조·검색·embedding으로 되돌리는 배포가 경계다. 기존 vector column은 관측·복구 기간에 삭제하지 않는다. 외부로 보낸 실제 회의 본문은 회수할 수 없으므로 승인 없는 provider 전송을 preflight에서 막는다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 사용자가 `d4b7cecd` 기준선, 사전등록 항목, 1→2→4 smoke, 잠근 holdout A/B, 독립 설계검토 APPROVE, stacked branch 순서를 승인했다. 수치 임계·후보 lexical/embedding·문맥 전용 군집 저장안은 미확정이며 candidate bundle에서 hypothesis로 잠근 뒤 실측으로 판정한다 |

OpenAI Docs에서 `gpt-5.6-luna`가 Responses API와 Structured Outputs를 지원하고, 구조화 출력은 JSON Schema를 API `text.format`으로 주며, 긴 고정 prefix와 동적 입력을 분리하면 prompt cache를 대조할 수 있음을 확인했다. 따라서 출력 schema를 prompt 본문에 복제하지 않고, 고정 compiler 결과·schema·정책과 동적 WINDOW/BATCH/shortlist를 분리해 hash와 token/cache 관측을 남긴다.

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `benchmarks/experiment/definition.py` | 실험 한 장의 kind·workflow·조건·단일 criteria | `candidate_bundle`, `phase`, `experimental_lanes`, holdout A/B와 한국어·latency·cache·token·cost·필수 위반별 rubric/decision을 선언하는 사전등록 형식 |
| `benchmarks/experiment/candidate_bundle.py` | (신규) | canonical bundle hash, frozen artifact 경로·SHA-256, hypothesis, 허용 lane과 phase 전이 |
| `benchmarks/experiment/design_review.py` | (신규) | reviewer가 본 bundle hash와 `PENDING`·`APPROVE`·`REQUEST_CHANGES`를 읽고, hash가 달라진 승인을 무효화하는 계약 |
| `benchmarks/experiment/execution_ledger.py` | (신규) | blocked·started·finished 실행을 bundle hash·phase·lane·holdout 상태와 함께 한 JSONL에 append하는 단일 실행 원장 |
| `benchmarks/experiment/preflight.py`·`runner.py`·`commands/run.py` | 미커밋·데이터·과금·카세트 검사와 실행 | 설계검토, 1→2→4 순서, holdout 잠금, frozen hash, undeclared lane, 외부 전송 승인까지 실행 전에 막고 차단도 원장에 기록 |
| `benchmarks/experiment/candidates/app-600/` | (신규) | APP-600 candidate bundle·review 요청·phase별 정의, 전체 compiled prompt·domain type·실제 runtime JSON schema·validator·정책 snapshot, source/project/meeting/scenario-family partition·expectation 지문·실행 source manifest·검정력 산정, `humanize-korean` 전체 S1/S2 원생성 rubric과 각 hypothesis |
| `src/heymoa/domain/value_objects/proposal_definition.py` | 종류 이름만 `proposal.py`에 있음 | 제품 역할·포함/제외·정규화·대조쌍과 `ACCEPT`·`ABSTAIN`·`REJECT` 원인 어휘 |
| `src/heymoa/application/policies/live_propositions.py` | 정의·적격성·transition 불변식이 prompt와 parser에 분산 | domain 정의를 읽어 prompt 절을 compile하고 evidence·scope·revision·group atomicity를 검증하는 정책 |
| `src/heymoa/infrastructure/agent/live/model_io/` | create/update 중심의 한 출력과 schema | `TranscriptCluster`·`DraftUnit`·`SemanticTransition` 모델 출력, 고정 JSON Schema, 항목별 validator와 제한된 사유 코드 |
| `src/heymoa/infrastructure/agent/live/{graph.py,resolve.py}` | raw retrieval → 단일 LLM → `Change[]` | S0는 유지하고 S1~S4를 정책으로 선택하며, 조건부 refinement만 두 번째 호출하고 단계별 trace를 `ClassificationResult`에 연결 |
| `src/heymoa/application/services/live/{retrieval.py,derive_changes.py}`·`infrastructure/persistence/live/proposal_index.py` | surface·semantic·recent·revival RRF와 단일 change 투영 | relevance lane과 reserve를 분리하고, 전체 relevance 실패·필수 citation 절단·중복 target·낡은 revision을 묶음 단위로 거절 |
| `src/heymoa/infrastructure/policies/{live.py,live.yml,prompts.yml}` | S0 단일 정책과 monolithic prompt | 구조·검색·hydration·refinement kill switch와 compiler가 만든 고정 prefix. 운영 기본은 입증 전 S0 |
| `benchmarks/live/`·`benchmarks/grading/`·`benchmarks/report/` | 최종 change·근사 원장 중심 지표 | 최초 손실 단계, 한국어 hard-negative, retrieval 실제 실행, productive cycle 지연·cache·token·cost와 필수 위반 비상쇄 판정 |

## 순서

```mermaid
flowchart LR
    P["plan 원격 고정"] --> B["candidate bundle·실행 관문"]
    B --> R{"독립 설계검토<br/>APPROVE인가"}
    R -->|아니오| B
    R -->|예| S1["smoke 1"]
    S1 --> S2["smoke 2"]
    S2 --> S4["smoke 4"]
    S4 --> I["S1 중심 후보 구현·ablation"]
    I --> A["holdout A 조정"]
    A --> H{"bundle hash·gate 고정"}
    H --> HB["잠근 holdout B 1회"]
    HB --> V["누적 apply·검증·교차 리뷰"]
    V --> PUSH["stacked branch push"]
```

### 1. candidate bundle과 실행 관문

- 바꾸는 것: `benchmarks/experiment/`에 candidate bundle·design review·단일 실행 원장 계약을 넣고 APP-600 bundle을 만든다. bundle은 전체 compiled prompt, domain type, JSON Schema, validator, 정책 snapshot, retrieval 실행 계획을 frozen artifact로 hash한다. 수치와 후보 선택은 `hypothesis`로 표시한다
- 검증: bundle canonical hash 재계산 일치, artifact·AST 실행 source closure·lockfile·현재 phase expectation 하나 변경 시 승인 무효, `PENDING`이면 smoke 1도 차단, lane 미선언·label-only dispatch·runtime 설정 변경·phase 역행·1→4 건너뛰기·holdout 조기 접근·실제 회의 외부 전송 미승인이 모두 exit 2이며 각 시도가 단일 원장에 남는 단위 테스트. holdout A/B는 같은 bundle hash에서 각각 한 번만 노출·소진하고 다른 partition transcript·expectation은 열지 않는다
- 되돌리기: 이 커밋만 revert하면 기존 benchmark 실행 형식으로 돌아간다. smoke와 provider 호출은 하지 않는다

### 2. 명제 정의 compiler와 S1 고정 출력

- 바꾸는 것: domain 정의 레지스트리, application compiler·불변식, infrastructure의 고정 schema와 항목별 parser를 만든다. 새 생성 종류는 `DECISION`·`ACTION_ITEM`·`ISSUE`·`STATUS_REPORT`·`INSIGHT`만 허용하고 옛 `AGENDA`·`QUESTION` decode·replay는 유지한다. 고정 prefix 뒤에 WINDOW/BATCH/shortlist를 붙이고 API schema를 prompt에 복제하지 않는다
- 검증: 정의→compiled prompt→허용 종류 전수 대조, hard-negative 대조쌍 snapshot, schema 고정·strict 구조화 출력, `ABSTAIN`·`REJECT`가 retrieval/apply를 만들지 않는 단위 테스트
- 되돌리기: 정책 기본 S0에서 후보 compiler를 선택하지 않으면 운영 동작은 그대로다

### 3. 중간 단위와 transition compiler

- 바꾸는 것: 비영속 `TranscriptCluster`·`DraftUnit`·`SemanticTransition`을 graph state의 단순 데이터로 두고 application이 source·note scope·target revision·citation·group atomicity를 검증한 뒤 기존 `Change[]`로 compile한다. 서로 독립된 묶음의 오류는 격리한다
- 검증: 수렴·분배·재구성, 중복 target, 낡은 revision, 필수 citation 절단, stale snapshot CREATE, 동일 `runId`의 다른 payload, 표현 불가능한 kind 변경을 apply 전에 묶음으로 거절하는 테스트. 모델 parse 실패는 retryable이고 취소는 전파된다
- 되돌리기: S1 선택을 끄면 S0 `derive_changes` 경로만 사용한다

### 4. 검색 레인·reserve와 단계별 trace

- 바꾸는 것: 같은 `note_id`의 lexical·dense·fuzzy relevance를 독립 trace로, recency·미색인·revival을 reserve로 기록한다. 모든 relevance 실패는 빈 성공이 아니라 cycle 실패다. gold/current query와 실제 index 실행을 구분하고 최초 손실 단계를 기록한다
- 검증: lane 하나 실패는 저하 처리, 전체 실패는 apply 없음, undeclared lane 차단, note scope 밖 0건, oracle union·leave-one-out·shortlist 예산 drop 테스트
- 되돌리기: 검색 정책을 current surface+dense 조합으로 되돌린다. 기존 vector column은 유지한다

### 5. S2~S4와 조건부 refinement

- 바꾸는 것: S2 classifier cascade, S3 retrieval 병렬, S4 evaluation oracle를 lane config로 조립한다. S1의 draft·근거를 바꾸지 않는 모호 target 매핑에만 조건부 두 번째 호출을 허용한다
- 검증: no-op/productive cycle 호출 수, refinement 진입 사유·후보 증분·판정 수정률, timeout·abandoned 기록. S4는 server apply를 호출하지 않는 테스트
- 되돌리기: S2~S4 선언을 비활성화하고 S1 또는 S0로 돌아간다

### 6. APP-600 rubric과 누적 원장 replay

- 바꾸는 것: 한국어 hard-negative, 적격성·unit·qualifier·citation·retrieval·transition·ledger 지표와 코드 필수 gate를 연결한다. `humanize-korean` v2.0.1의 전체 S1/S2를 임의 축약 없이 사용자 노출 원생성 결과에 적용하고 후처리 결과는 채점하지 않는다. 의미·수치·날짜·고유명사·인용·내용 앵커 변경은 hard failure다. 전체/productive cycle의 p50·p95, input/output/cache token과 cost를 따로 집계하고 판단 불가·timeout·실행 실패를 통과에서 제외한다
- 검증: 정정·철회·주어 생략·조건·동명 대상·안건 재등장·질문 해결/미결의 누적 replay, 필수 위반이 종합 점수로 상쇄되지 않는 테스트
- 되돌리기: 평가·trace만 제거할 수 있고 product apply 결과를 재작성하지 않는다

### 7. 승인 뒤 1→2→4 smoke와 holdout

- 바꾸는 것: 독립 review의 `APPROVE`가 현재 bundle hash를 가리킬 때만 같은 bundle로 smoke 1→2→4를 순서대로 실행한다. source project/meeting/scenario family와 topic·이름·수치를 지운 normalized template가 서로 겹치지 않는 holdout A/B를 각각 111건으로 사전등록한다. 승인 뒤 같은 A case 111건의 S0 baseline을 먼저 완결하고 case별 성공·canonical bytes SHA·code revision·runtime binding을 검증한 뒤에만 A를 예약한다. A는 같은 성공 FINISHED run의 결과 artifact와 코드로 계산한 11개 threshold로 한 번만 `PROVISIONAL_ADOPT` 또는 `REDESIGN_REQUIRED` 판정한다. 전자만 현재 bundle의 B를 열며 후자는 새 bundle·새 미노출 holdout 설계로 돌아간다. B는 최종 판정에 한 번만 쓰며 실패·취소도 소비로 유지한다
- 검증: 각 실행의 종료 코드·원장·manifest, phase 밖 transcript·expectation 미접근, grading expectation·judge·rubric TOCTOU, baseline 111건과 결과 bytes, case별 raw correctness·품질·latency·usage에서 재계산한 11개 metric과 evidence·threshold 상태 위조 차단, 실제 retrieval trace, 한국어·latency·cache·token·cost 관측. 호출자 aggregate metric은 받지 않고 원천이 빠지면 evidence를 만들지 않는다. 외부 전송은 승인된 합성·비식별 자료만 허용하며 실제 회의 본문은 보내지 않는다
- 되돌리기: 결과는 삭제하지 않고 후보를 기각하며 S0 정책을 유지한다

### 8. 마지막 검증과 stacked handoff

- 바꾸는 것: tester 실패 경로, 검사 넷, benchmark 단위 검사, pair 검사, 교차 provider 리뷰를 거쳐 APP-600 branch를 push한다. merge와 dev 배포는 하지 않고 APP-601의 base SHA만 제시한다
- 검증: `MOA_VERIFY` 전문, `uv run ruff format --check .`, `uv run pytest -m "benchmark and not eval"`, `uv run pytest -m "pair and not eval"`, 남은 P1·P2 0건. 실제 pair 검증은 tmpfs ephemeral compose에서만 실행한다
- 되돌리기: 원격 APP branch를 유지한 채 후속 branch 생성을 중단한다

## 마지막 관문

구현과 smoke·holdout을 모두 끝낸 HEAD에서 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`를 한 번 통째로 실행한다. 이어 `uv run ruff format --check .`, `uv run pytest -m "benchmark and not eval"`, `uv run pytest -m "pair and not eval"`을 실행한다. 과금되는 eval은 자동 실행하지 않는다.

## 최종 설계검토 중단

- 검토 checkpoint는 `4e387da6ca11759597413ce22b7b0247ff68884c`, bundle hash는 `d0850941c9e4d0893671c8520f0491e8db2d56c18dd6db2ce33744e4fc301138`이다
- 최종 독립 reviewer 판정은 `BLOCK`이다. smoke·provider·pair·holdout은 실행하지 않았고 APP-600을 APP-601 이후 작업의 기반으로 사용하지 않는다
- P1: case별 raw `CandidateMeasurements`에 trusted producer가 없어 빈 grading 산출로 `provisional_adopt`를 재현할 수 있다. frozen baseline 요구 revision·runtime binding도 정상 runner 출력과 일치하지 않는다
- P1: AST closure가 runtime-loaded claims prompt를 빠뜨렸고 grading은 claim judge·context lines·scale·transcript content SHA의 TOCTOU를 막지 못한다
- P2: 일부 synthetic context는 실제 오류 구조가 아니라 상황 설명문이라 semantic coverage 근거가 약하다
- 확인된 개선점은 phase별 transcript·expectation 격리, expectation bytes 재검증, FINISHED·evidence·artifact SHA 결속, CORRECT·AMEND 구분이다

## 사용자 정정 뒤 5차 보완

- 위 BLOCK은 `4e387da6` checkpoint의 판정 이력으로 남긴다. 사용자가 terminal stop을 해제했으므로 APP-600만 계속 보완하며, 새 독립 reviewer가 `APPROVE`하기 전에는 APP-601의 기준선으로 쓰지 않는다
- 호출자 소유 `CandidateMeasurements`를 없애고 같은 phase의 runner records, 구조화 grades, claims, rule-checks, grading summary, manifest, provider usage에서 baseline/candidate 측정값을 직접 계산한다. 빈·결측·서로 어긋난 산출은 evidence 생성을 차단한다
- `baseline-definition.yaml`로 S0 실행 정의를 동결하고 `live.s0` adapter·dispatch의 runtime hash를 정상 runner manifest와 대조한다. paired baseline writer는 revision·runtime hash를 인자로 받지 않고 runner 결과에서만 읽는다
- claim judge와 settings, `live_context_lines`, `scale.yaml`, runtime-loaded claim prompt 전체, phase transcript `case_content_shas`를 실행 binding에 넣고 grading 직전에 실제 bytes·설정과 다시 대조한다
- numeric boundary, omitted subject, late correction은 설명문이 아니라 실제 경계 수치·주어 없는 조건문·중간 정정 뒤 보류 발화로 생성하며 semantic structure SHA를 색인에 남긴다. normalized template와 scenario family의 A/B 비중복 관문은 유지한다
- 이 보완의 review 상태는 `REQUEST_CHANGES`다. smoke·전체 benchmark·provider·pair·holdout은 실행하지 않고 reviewer 재현 단위 테스트와 필요한 정적 검사만 수행한다

## 6차 reviewer 재현 보완

- 실제 `grade_folder`만 producer receipt를 만들며 live batch, EVENT/FINAL/FORBID, claim decomposition/label의 expected key와 exact cardinality, cassette·meter invocation을 서로 대조한다. 직접 쓴 grade/rule/claim과 빈 산출물은 판정 근거가 아니다
- transcript·rubric·scale·claim prompt는 hash 검증한 한 번의 bytes snapshot에서 parse/render하고 소비 SHA를 영수증에 남긴다. safety/schema hard gate는 grade 자기신고가 아니라 rule violation과 validator 결과에서 직접 계산한다
- numeric boundary·omitted subject·late correction의 기대 사건과 금지 operand를 실제 발화에 연결하고 기대 밖 추가 산출도 실패시킨다. 226개 semantic signature는 합성 coverage 지표일 뿐 독립성·외적 타당성의 증거로 과장하지 않는다
- APP-601 협업용 공통 경계는 workflow callback, lane registry, phase selector, condition prompt compile/hash API까지만 제공한다. APP-601의 lane adapter·prompt·dataset·rubric은 이 이슈에서 소유하거나 실행하지 않는다
- review 상태는 계속 `REQUEST_CHANGES`이며 smoke·전체 benchmark·provider·pair·holdout과 APP-601 구현은 수행하지 않는다

## 안 하는 것

- 독립 설계검토 `APPROVE` 전 smoke·holdout·provider 호출
- 실제 회의 본문이나 승인되지 않은 export의 외부 전송
- heymoa-server wire 확장·기존 `AGENDA`·`QUESTION` 일괄 변환·과거 원장 자동 재작성
- APP-601의 관계·담당·기한·assignment, APP-604의 프로젝트 기억 관계, APP-605의 공통 Agent 검색·평가 구현
- 자동 merge, `dev` 배포, 기존 vector column 삭제

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
-->
