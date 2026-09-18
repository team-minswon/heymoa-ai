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

## 공개·개발 데이터 retrieval pilot

- 사용자가 별도로 승인한 검색 연구는 제품 smoke와 분리해 실행했다. 개발 합성 14질의,
  큐레이션 한국어 10질의, 공개 TC39 distractor 476건을 섞어 100/300/500 candidate에서
  Recall@1/3/6/12, MRR, nDCG를 측정했다. 실제 회의 본문과 holdout A/B는 읽거나 전송하지 않았다
- lexical은 reference bigram/trigram/BM25, 실제 PostgreSQL `pg_trgm`, `pg_bigm`, core FTS를
  비교했다. Kiwi 0.23.2의 품사 policy·사용자 사전·사전 SHA를 analyzer version으로 결속하고
  색인과 query에 같은 분석기를 적용했다
- dense는 OpenAI small/large, multilingual-E5-large, BGE-M3, Qwen3-Embedding-8B, Gemini
  Embedding 001, Voyage 4 Large를 같은 corpus에서 비교했다. query/document prefix와 input type을
  모델 계약에 따라 분리하고 입력 hash·차원·token·provider 시간·비용을 남겼다
- 현재 무과금 기준선은 `pg_trgm + Kiwi`의 Recall@6 `1.000`, MRR `0.833`이다. E5는
  `1.000/0.858`, Qwen은 `1.000/0.861`이었지만 Qwen 원본 4,096차원은 pgvector HNSW 상한을
  넘고 provider 시간이 E5의 3.4배였다. `pg_bigm + Kiwi`는 `1.000/0.813`이며 top-K가
  `Seq Scan + Sort`라 `pg_trgm`보다 7.1배 느렸다
- 476/500 distractor가 영어라 pool 증가에 따른 한국어 난이도가 부족하다. 이 결과는 wiring과
  후보 축 축소 근거일 뿐 외적 타당성·holdout 검정력·production 채택 근거가 아니다. 상세 계약,
  재현 명령, artifact SHA, 비용식은 `retrieval-pilot-report.md`가 갖는다
- 다음 round 후보는 `pg_trgm + Kiwi`, E5, Qwen, OpenAI small+lexical이다. 한국어 hard negative,
  analyzer ablation, 동일 모델 output dimension, 수천 행 pgvector exact/HNSW를 사전등록한 뒤
  비교하며 새 candidate bundle과 review 전에는 제품 smoke/holdout으로 승격하지 않는다

## 범위 확장 — live 이력·관계 pilot

사용자가 명제 이력과 의미 관계를 live에서 함께 처리하도록 APP-600 범위를 넓혔다. 이 절은
retrieval pilot과 같은 **개발 pilot**이다. 제품 candidate bundle·smoke·holdout이 아니고 채택
근거가 아니다. docs spec(`d086464`)은 이 확장을 아직 모르므로 착륙 전에 spec을 맞춘다.

**지금 확정하는 구조는 둘뿐이다.** 나머지 장치는 ①~③의 숫자가 필요하다고 말할 때 만든다.
S1 명제 정의 재설계(`experiment-report.md`의 `REDESIGN_REQUIRED`)는 이 절과 별개로 계속한다.

| 확정 | 내용 |
|---|---|
| 이력 동기, 관계 비동기 꼬리 | cycle의 이력 호출(H)이 적용된 뒤, 확정된 명제 id만 입력으로 관계 호출(R)이 따라온다. 두 호출은 apply run이 다르다 |
| 간선은 명제에 붙는다 | 간선은 명제 id를 가리키고 판정 당시 두 끝점의 판을 기록한다. `AMEND`로 그래프가 끊기지 않는다 |

### 판정 축

| 축 | 호출 | 내는 것 | 검증 공리 |
|---|---|---|---|
| A 이력 | H | `CREATE`·`AMEND`·`CORRECT`·`RETRACT`·`REAFFIRM`과 같은 명제 | 직전 판 하나, 이력 순환 없음 |
| C 상태 효과 | H | `RESOLVE` 대상 | B와 서로소. `ADDRESSES`·`UPDATES`가 C를 만들지 않는다 |
| B 의미 관계 | R | APP-601 여덟 또는 없음 | 비반사, `CHALLENGES` 외 반대칭, 여덟 서로소, `DEPENDS_ON` 순환 없음, 끝점 종류, 두 끝이 같은 명제면 거절, 철회된 명제는 source 불가 |

공리는 OWL 추론이 아니라 application 검증이다. OWL domain/range는 제약이 아니라 추론이고,
추이 속성에는 반대칭·비반사를 함께 선언할 수 없다. 체인은 저장하지 않고 축 B 검색 확장에만
쓴다(허용 `IMPLEMENTS→ADDRESSES`·`UPDATES→IMPLEMENTS`·`DEPENDS_ON→DEPENDS_ON`·
`CHALLENGES→SUPPORTS`·`EXPLAINS→EXPLAINS`, 깊이 2 이하, 확장 뒤 범위 필터). 주제 소속은
live로 옮기지 않는다.

### 출력

출력 token을 줄이려고 번호·evidence role·중간 단계·`qualifier`는 모델이 쓰지 않고 코드가
파생한다. 스키마는 cycle마다 같고 `anyOf`와 enum description을 쓰지 않는다.

| 호출 | 모양 | 케이스 01 근사 token(`o200k`) |
|---|---|---:|
| H | `items[]{lines, op, same_as, kind, content, resolves}` | 약 90, 빈 cycle 4 |
| R | `links[]{from, to[]{id, kind}}`, 입력의 명제 id마다 빈 배열이라도 필수 | 약 45 |
| 비교: S1 + 관계 한 호출 | `clusters`·`drafts`·`transitions`·`scans`·`relations` | 376 |

`analysis` 칸 유무는 ②의 팔로 잰다.

### 순서

```mermaid
flowchart LR
    R1["① 축 B 검색 재현율<br/>LLM 없음"] --> R2["② 관계 호출 R<br/>정답 초안 입력"]
    R2 --> R3["③ 사람 라벨 소량<br/>관계·중복·CORRECT 빈도"]
    R3 --> R4["④ 숫자가 요구한 장치만"]
```

#### ① 축 B 검색 재현율

- 데이터: APP-601 `synthetic-meeting-relation-ontology-cases-11`에 허용 체인 다섯을 덮는
  2단 합성 케이스를 더한다. 방해 후보는 **같은 주제인데 무관한 명제**를 섞는다. 다른 주제
  명제만 섞으면 쉬워서 차이가 안 보인다. 배선·흐름 확인용이며 채택 판정에 쓰지 않는다
- 질의: 발화 원문과 ACCEPT 초안 본문(+ Kiwi 대상어)을 비교한다
- 후보: 끝점 종류 표로 먼저 거르고, 축 A 1위와 같은 명제를 강등한다
- lane: 의미(E5·OpenAI small)·대상어 겹침(`pg_trgm+Kiwi`)·그래프 이웃·같은 구간. 교차 회의
  lane은 범위 결정 전이라 넣지 않는다
- 격자: RRF k ∈ {10, 30, 60}, lane 가중치, lane 깊이, 종류별 예약 칸, 모델에 보여 줄 K ∈
  {8, 12, 24, 32, 64}. 노트의 명제가 K건 이하면 검색 없이 전부 넣는다
- 지표: 관계 종류별 Recall@K·MRR, 금지 쌍 상위 진입률, 축 A 같은 명제 혼입률, lane 하나씩
  뺀 ablation. **Recall@100 대비 2%p 안의 가장 작은 K**를 고른다
- 되돌리기: benchmark 코드만 더하므로 커밋 revert. 제품 검색 정책은 바꾸지 않는다

#### ② 관계 호출 R

- ①에서 고른 K와 lane 구성으로 R만 돌린다. 입력 초안은 **정답 초안**과 **모델 초안** 두 벌이다.
  정답 초안 팔이 관계 판정 품질을, 차이가 S1 초안 품질의 영향을 보여 준다
- 팔: `analysis` 칸 있음·없음. H+R 비동기 구조와 한 호출 구조의 비교는 하지 않는다 — 구조는
  확정했고 v072가 넓은 한 호출 출력의 위험을 이미 보였다
- 지표: 관계 종류별 정밀도·재현율(검색 손실은 분리), 공리 위반율, 형식 생존율, `links` 누락
  (입력 id에 답이 없음), R 지연·token. 같은 조건 두 번으로 잡음 바닥을 잰다
- 되돌리기: 커밋 revert. 제품 live graph는 바꾸지 않는다

#### ②-b 관계 규칙 설정기와 조립기

②의 R은 관계 여섯을 한 프롬프트에 몰아 끝점 위반 21건과 빈 호출 편향을 냈다. PRO-48 결정("종류 정의를
데이터로 두고 스키마·프롬프트를 만든다")대로 관계 정의·끝점·우선순위·질문 문장·후처리 규칙을
`benchmarks/retrieval/resources/relation-rules.yml` 하나에 두고, 출발 종류마다 해당 관계만 묻는 프롬프트와
관계별 칸을 가진 상수 스키마를 조립한다. 후처리는 설정에서 켠 규칙만 순서대로 적용한다. ①의 끝점 표와
②의 정의 문장도 이 파일에서 읽어 규칙이 두 벌이 되지 않게 한다. 비교 실행은 ②와 같은 데이터·검색칸·모델로 한다

#### ②-c 결정 D1~D17의 지금 잴 수 있는 지표와 생애주기 시뮬레이터

2026-09-17 결정 세션(PRO-48 갱신·PRO-50)의 결정을 PRD 전에 잴 수 있는 만큼 잰다. 분할기·이벤트 계산기·전달은
PRD·spec 뒤로 미룬다.

| 순서 | 무엇 | 결정 | 방법 |
|---|---|---|---|
| 1 | 쌍 정책 후처리 | D9 | `pair_policies`를 yml에 두고, ②-b의 원시 출력을 LLM 없이 `one_relation_per_pair`와 재생 비교한다 |
| 2 | 판정자 합의 | D15 | 같은 검색칸·조립기로 OpenAI(`gpt-5.6-luna`)와 Gemini(`gemini-2.5-flash`)를 돌려 간선 단위 일치율과 불일치 유형을 낸다 |
| 3 | 후보 전건 상한선 | D6 | 노트 안 끝점 종류가 맞는 명제 전부를 후보로 준 팔과 검색 상위 8 팔을 비교한다. 합성 노트는 안건 하나라 D6의 구간 구성은 재지 못한다 |
| 4 | 생애주기 시뮬레이터 | D1~D5·D10 | 간선 사건 원장과 반응 표(yml)를 결정론으로 구현하고, 합성 정답 간선에 끝점 변경·사람 판단·발화 철회를 주입해 반응 정확도, D4 위반, 재확인 간선의 이벤트 사용을 센다 |

반응 표와 쌍 정책은 실험 yml이 정본 후보다. 산출물은 `benchmarks/relation/`(생애주기)과 `relation-pilot-report.md`에 남긴다

#### ②-d 관계 생애주기의 제품 안쪽 계층 (server 계약 전)

PRO-48 PRD @ docs `d0a55c0`의 "관계의 생성과 생애주기"를 heymoa-ai 제품 코드로 구현한다.
server 관계 사건 이력은 heymoa-server `test/pro-48-relation-events` 브랜치의 임시 계약을 쓴다 —
`POST`·`GET /internal/v1/notes/{noteId}/relation-events`, 낙관적 동시성은 `expectedRelationEventCount`,
끝점 존재와 사람 판단 규칙은 server가 보지 않는다. 계약이 확정되면 이름과 오류 코드를 다시 맞춘다.
이 단계는 PRO-48 이슈 초안이 발행되면 해당 APP 이슈로 옮긴다.

| 계층 | 자리 | 무엇 |
|---|---|---|
| domain | `domain/value_objects/relation_lifecycle.py` | 관계 끝점·사건·상태·끝점 변화·반응 어휘와 이력 접기. 사람 판단을 AI 사건이 바꾸면 거절(D1·D4) |
| domain | `domain/value_objects/relation_pairs.py` | 겹침 정책 어휘와 적용 판정(D9) |
| application | `application/policies/relations.py` | 관계 종류·끝점·질문 문장·반응 표·겹침 정책·후보 상한(D10). 참조 무결성은 만들 때 검사 |
| application | `application/services/relations/` | 끝점 변화 반응·재판정·철회·사람 판단(D2~D5), 후보 구성(D6), 모델 답의 간선 해석과 후처리(D9) |
| application | `application/dto/relations.py` | 판정 port를 넘는 질문(`RelationQuestion`·`RelationQuery`) |
| application | `application/interfaces/relations.py` | `RelationLedger`·`RelationJudge` port. 이력 구현은 server 계약 뒤 |
| application | `application/services/relations/stage.py` | 한 cycle: 끝점 반응 → 후보·질문 → 판정 → 후처리 → 제안, 이력에는 cycle 끝에 한 번 덧붙임 |
| infrastructure | `infrastructure/policies/relations.yml` + manifest | 정책 파일. 실험 yml과 같은 키 |
| infrastructure | `infrastructure/agent/live/relations/` | 출발 종류별 프롬프트·상수 스키마 렌더, `LiveRelationJudge`(구조화 출력 한 번) |
| infrastructure | `infrastructure/server/relation_ledger.py` | 관계 사건 저장·조회. 이력이 늘어 거절되면 충돌로 옮긴다 |
| application | `application/services/relations/live.py` | 실시간 스냅샷 → cycle 입력. **직전 배치가 세운 명제가 이번 도착이다** |

- 계약 대조(D10): 설정의 관계 종류를 server 계약 enum과 대조하는 테스트를 둔다. 관계 사건 계약이 아직 없어
  `xfail(strict=True)`로 두고, 계약이 생기면 통과로 바뀌어 테스트 갱신을 강제한다
- 생애주기 시뮬레이터(`benchmarks/relation/`)는 제품 코드를 부른다. 실험 yml의 `lifecycle`은 지웠다.
  질문 조립 실험(`benchmarks/retrieval/relation_*`)은 아직 실험 yml을 읽는다 — 판정 재실행이 필요할 때 옮긴다
- **server 관계 이력은 가능성 확인까지다.** heymoa-server `test/pro-48-relation-events`(커밋 전 작업 트리)로
  한 번 붙여 봤고 짝 검사 4개가 통과했다 — 관계가 이력에 쌓이고, 끝점이 명제 정체성이고, 무효가 철회된 끝점에만
  생기는 것까지 봤다. **그 브랜치는 정본이 아니므로 짝 검사에서 걷어냈다** — 남겨 두면 dev 로 구운 server 이미지에서
  없는 경로를 부르며 깨진다. 우리 쪽은 `LIVE_RELATIONS_ENABLED` 가 꺼진 채로 있고, 계약이 서면 그때 다시 붙인다
- 계약이 서면 정할 서버 몫 셋(heymoa-server 세션과 합의, 2026-09-18). ① 끝점 존재·판 대조 — 묶음 단위로 보고
  하나라도 없으면 거절. 판 행이 불변이라 무효·철회 관계도 대조된다 ② 사건을 세고 쓰는 구간에만 노트 단위 잠금.
  읽기까지 감싸면 cycle 이 서로 기다린다 ③ apply 응답에 `appliedKeys` — `deltas[i]` 와 1:1, `target` 과
  `results` 를 가르고 REAFFIRM 도 칸을 채운다(그 연산만 판이 안 오른다). 재시도 멱등 응답에서는 비워 보내되
  **"키 없음"과 "적용된 것 없음"을 구분**한다
- ③ 이 서면 둘이 풀린다. 끝점 revision 을 적용 후 값으로 기록하고, 새 명제의 관계를 **그 cycle 안에서** 붙인다 —
  지금의 "직전 배치를 다음 cycle 의 도착으로" 는 키가 없는 cycle 의 물러설 자리로만 남는다
- 실시간 연결: 적용이 끝난 뒤 `AttemptExecutor._run_relations`가 돈다. 정책 `enabled`가 기본 꺼짐이고,
  관계가 실패해도 cycle은 계속 돈다. 남은 구멍은 **검색 축과 안건 구간**(최근 근거 순으로 대신하고 있다),
  **적용 전 판으로 기록되는 끝점 revision**, 회의 끝 재판정을 부르는 계기다
- 재확인 대기 소화와 회의 끝 전사 전체 재판정(D8)은 `services/relations/rejudge.py`다. 관계 하나를 후보 하나짜리
  질문으로 판정 port에 다시 묻는다. 부르는 계기(live dispatch·회의 분석 callback)는 server 계약 뒤 연결한다
- 제품 정책을 `load_policies`에 더해 APP-600 후보 bundle의 `source-manifest.yaml` import closure가 넓어졌다.
  봉인된 bundle이라 다시 봉인할지는 후보 검토에서 정한다
- 되돌리기: 제품 경로에 연결하지 않으므로 커밋 revert

#### ③ 사람 라벨 소량

실제 회의 몇 건에서 관계, 중복 CREATE, 끝점 `CORRECT` 뒤 관계가 바뀐 사례를 사람이 센다.
실제 회의 본문은 외부로 보내지 않고 사람이 로컬에서 본다. 합성 정답의 순환을 끊는 첫 자리다.

#### ④ 숫자가 요구할 때 만드는 장치

| 장치 | 만드는 조건 | 근거 없이 지금 안 만드는 이유 |
|---|---|---|
| 별칭 병합(`SAME_AS` 사건) | ③에서 중복 CREATE가 무시할 수 없는 비율 | v083·v090 missed-link 0.0 |
| 간선 재확인 큐·예산·`CORRECT` scope | ③에서 끝점 정정 뒤 관계가 바뀐 사례가 있음 | v090 `CORRECT` 549 cycle 중 3~31 |
| 회의 끝 보정 sweep | ①의 재현율이 K 곡선 상한에서도 부족함 | 아직 live 손실을 모른다 |
| server `events[]` wire | ②가 live 관계의 쓸모를 보인 뒤 | heymoa-server 작업이 따른다 |
| 교차 회의 lane | 범위 결정 뒤 | APP-604·605와 겹친다 |

### 앞선 실험에서 가져온 관문

| 출처 | 교훈 | 이번 관문 |
|---|---|---|
| v072 | 출력 계약을 넓힌 팔이 contract error 377 대 10으로 무너졌다 | 팔 사이 형식 생존율이 다르면 품질 차이를 해석하지 않는다 |
| v082·v083 | 같은 코드 두 번에 후보 3.5~8.8%, INSIGHT 8~10pt가 흔들렸다 | 복제 쌍 없이 차이를 말하지 않는다 |
| v085 | 구조가 0으로 고정한 값을 지표로 삼았다. 실패 cycle을 침묵으로 셌다 | 검색 밖 정답은 판정 재현율에서 분리한다. 호출 실패는 분모에서 뺀다 |
| v085·v086 | 금지문이 앞서 긍정 경로가 없었다 | `links`를 입력 id마다 필수로 두고 누락을 센다 |
| v090 | 묶음 처치는 귀속을 못 했다. 명제 형태가 근본 문제였다 | 검색·판정을 나눠 재고, 관계는 정답 초안으로 따로 잰다 |
| v075 | 그래프 2-hop 확장이 범위 밖 행을 끌어왔다 | 그래프 이웃 lane은 확장 뒤 범위 필터 |
| retrieval pilot | 강한 dense에 lexical RRF를 더하면 MRR이 떨어졌다. k=60만 쟀다 | lane 단독 결과를 함께 보고한다 |
| APP-517 | live cycle 평균 2,435ms, 호출 출력 114 token, 캐시 81.9% | H 출력은 이 수준을 넘지 않게 두고, R 지연은 따로 기록한다 |

### 열린 질문

- **회의 중 관계를 어디에 쓰는가.** 사용자에게 보이는 기능이 정해지면 ②의 성공 기준이 된다.
  정해지지 않으면 회의 뒤 판정보다 live가 나은 근거는 일관성과 검색 이득뿐이다
- 연관 명제 범위를 이번 노트로 둘지, 지난 회의·프로젝트 기억까지 넓힐지

## 안 하는 것

- 독립 설계검토 `APPROVE` 전 제품 smoke·holdout·실제 회의 본문 provider 호출
- 실제 회의 본문이나 승인되지 않은 export의 외부 전송
- heymoa-server wire 확장·기존 `AGENDA`·`QUESTION` 일괄 변환·과거 원장 자동 재작성
- ④의 장치를 조건 충족 전에 만드는 것
- 관계 pilot 결과로 APP-601 담당·기한·assignment를 바꾸는 것, APP-604의 프로젝트 기억 관계, APP-605의 공통 Agent 검색·평가 구현
- 자동 merge, `dev` 배포, 기존 vector column 삭제

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
-->
