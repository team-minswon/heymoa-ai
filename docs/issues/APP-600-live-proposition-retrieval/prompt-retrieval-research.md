# APP-600 prompt·Agent flow·retrieval 연구 기록

## 상태

이 문서는 APP-600의 실험 후보를 정하는 근거다. 현재 prompt와 retrieval 구조는 후보이며 승인되거나 production에 활성화된 상태가 아니다. design review는 `REQUEST_CHANGES`를 유지하고, 실제 제품 smoke·회의 본문 provider 호출·pair·holdout은 승인 전 실행하지 않는다. 사용자가 별도로 승인한 공개·개발 데이터 embedding pilot은 제품 provider smoke와 분리하고 `retrieval-pilot-report.md`에 기록한다.

APP-600의 구조 실험과 retrieval 실험을 분리한다. 구조 후보를 고정하기 전에 embedding이나 ranker까지 함께 바꾸면 개선 원인을 알 수 없다. 먼저 정의·군집·적격성·draft·transition 경계를 비교하고, 그 뒤 같은 구조와 입력에서 retrieval만 한 축씩 바꾼다.

## 확인한 근거

### 저장된 연구 노트

Personal-Note의 다음 연구 노트를 참고했다. 개인 일지나 원문은 실험 artifact로 복사하지 않고, 재사용 가능한 설계 원칙만 반영했다.

- Prompt Engineering: `02-Few-shot의 실제 작동 원리`, `04-프롬프트 민감도`, `06-프롬프트 버전관리와 A-B`, `07-프롬프트 인젝션 방어`, `08-Reasoning 모델에서 뒤집히는 규칙`
- Context Engineering: `01-컨텍스트 예산 회계`, `03-Context Rot`, `05-Prompt Caching 실무 배선`, `06-메시지 순서 설계`
- 선행 설계: `heymoa-ontology/docs/superpowers/specs/2026-08-25-live-agent-flow-redesign.md`

여기서 채택한 원칙은 다음과 같다.

1. 모델·role hierarchy·renderer·prompt bytes·schema·reasoning effort·output budget·runtime dependency를 하나의 실험 단위로 고정한다.
2. 안정적인 정책과 정의는 앞에, 신뢰하지 않는 동적 전사와 shortlist는 맨 뒤에 둔다.
3. 형식·순서·label 변경도 nuisance variable이므로 같은 원본의 paired 비교에서 한 번에 하나씩 바꾼다.
4. reasoning model에는 정답 형식 예시를 먼저 늘리지 않는다. zero-shot 계약의 잔여 오류가 확인될 때만 해당 오류를 겨냥한 최소 예시를 별도 arm으로 둔다.
5. retrieval hit, hit가 주어졌을 때 reader 정확도, end-to-end 정확도를 따로 잰다.

### 외부 1차 문서

- [GPT-5.6 Luna model](https://developers.openai.com/api/docs/models/gpt-5.6-luna): 현재 후보 model의 Responses API·Structured Outputs 지원과 token 단가를 확인했다.
- [Responses create](https://developers.openai.com/api/reference/cli/resources/responses/methods/create): instructions, structured text format, max output token, prompt cache key와 usage 경계를 확인했다.
- [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs): JSON Schema는 API 계약으로 전달하고 prompt 본문에 필드를 중복하지 않는 근거로 사용했다.
- [Prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching): 동일한 고정 prefix와 뒤쪽 동적 suffix, 실제 cached token 관측을 실험 조건으로 삼았다.
- [Prompt engineering](https://developers.openai.com/api/docs/guides/prompt-engineering): 성공 조건, 역할별 지시, 예시 사용 여부를 측정 가능한 eval과 함께 관리하는 근거로 사용했다.

## 책임을 나눈 prompt 구조

| 층 | 정본 | 책임 | 금지 |
|---|---|---|---|
| 명제 정의 | domain registry | 운영 정의, 다섯 관문, 종류별 포함·제외·대조쌍 | Agent flow가 뜻을 재정의 |
| prompt template | `prompts.yml#live/candidate` | 결과 목표, 단계 순서, 중단 규칙, 입력 신뢰 경계 | JSON Schema 필드 복제 |
| prompt compiler | `candidate_prompt.py` | 정의를 한 번 삽입하고 동적 입력을 마지막에 유지 | 누락·중복 slot, 동적 입력 뒤 고정 지시 |
| output schema | `candidate_output_schema.py` | 허용 field·enum·cardinality | prompt의 자유 형식 출력으로 우회 |
| parser·application validator | model I/O와 application | 항목 격리, evidence·revision·group 원자성 | model 자기신고로 불변식 통과 |
| trace | candidate run artifact | 각 단계의 최초 손실과 실제 소비 bytes/hash | aggregate 점수만 기록 |

Agent flow는 다음 책임 순서를 고정한다.

```mermaid
flowchart LR
    T[WINDOW + BATCH_LINES] --> C[발화 군집]
    C --> E[대화 사건 / 명제 후보 분리]
    E --> G[다섯 적격성 관문]
    G -->|ACCEPT| D[DraftUnit]
    G -->|ABSTAIN / REJECT| X[원장 변경 없음]
    D --> R[기존 명제 retrieval]
    R --> M[target mapping / topology]
    M --> V[code validator]
    V -->|완결된 action group| A[prepared payload]
    V -->|불명확 / 불완전| X
```

안건은 입력 구획이고 질문은 speech act다. 새 생성 종류는 `DECISION`, `ACTION_ITEM`, `ISSUE`, `STATUS_REPORT`, `INSIGHT`만 허용한다. 기존 `QUESTION`은 읽기 호환과 완전히 해결된 답의 `RESOLVE` target으로만 남는다.

## 구조 실험

같은 전사, prior ledger, 후보 집합, model snapshot과 예산으로 아래를 paired 비교한다.

| arm | 바꾸는 것 | 확인할 가설 |
|---|---|---|
| S0 | 현재 raw retrieval → 단일 model → `Change[]` | clean baseline |
| S1a | domain 정의만 결속 | 정의가 hard negative를 줄이는가 |
| S1b | 정의 + 군집·적격성·draft·transition schema | 중간 단위가 최초 손실과 묶음 오류를 줄이는가 |
| S1c | S1b + 조건부 최소 대조 예시 | 측정된 잔여 오류만 줄이고 prompt 민감도를 늘리지 않는가 |
| S2 | classifier → 통과 군집 생성 | no-op 비용 이득이 false skip과 productive latency를 상쇄하는가 |
| S3 | classifier와 retrieval 병렬 | S2의 직렬 지연을 줄이는가 |
| S4 | gold cluster/query/shortlist 대체 oracle | 각 단계의 품질 상한과 손실 위치는 어디인가 |

S1c는 지금 구현하지 않는다. S1b의 종류 혼동이나 경계 오류가 반복되고 동일 형식 대조쌍이 그 오류를 고치는지 독립 arm에서 확인된 뒤에만 채택한다. chain-of-thought는 요청·저장하지 않는다.

## 수백 명제 retrieval 실험

### 평가 단위

한 observation은 의미 단위 하나와 다음 필드를 가진다.

- 신뢰 가능한 gold target ID 집합. 새 명제면 빈 집합이다.
- 검색 전에 존재한 candidate pool 크기. 최소 100, 300, 500+ bucket으로 보고한다.
- 실제 index adapter가 낸 정렬 candidate ID와 lane별 rank·score·error·drop 사유.
- token/item budget을 적용한 shortlist ID.
- reader가 최종 선택한 target ID. shortlist와 별도로 기록한다.
- 원본 meeting/project group, scenario family, difficulty slice.

같은 원본 회의나 구조 family를 train·조정·A·B에 나누지 않는다. 합성 데이터는 구조 오류 주입과 개발 검증에만 쓰고 외적 타당성의 근거로 삼지 않는다. 공개·허가된 실제 회의, 승인된 비식별 내부 gold, 구조 합성을 source별로 나눠 각각 보고한다. 현재 내부 gold와 hidden holdout이 provisioning되지 않았다면 해당 실험은 fail-closed다.

### 정량 지표

| 지표 | 계산 대상 | 잡는 실패 |
|---|---|---|
| Recall@1/3/6/12 | target이 있는 case | gold target이 shortlist 예산 안에 들지 않음 |
| all-target recall | target이 여러 개인 case | 수렴·분배 target 일부만 회수 |
| MRR | target이 있는 case | 맞는 target을 너무 뒤에 배치 |
| nDCG@1/3/6/12 | target이 있는 case | 여러 relevant target의 순위 품질 |
| no-target precision | reader가 target 없음으로 판정한 case | 실제 target을 놓친 false new |
| no-target recall | 실제 새 명제 case | 기존 명제로 강제 연결 |
| oracle-union recall | relevance lane 결과 합집합 | 어느 lane에도 정답이 없음 |
| leave-one-lane-out delta | lane 하나씩 제외 | RRF가 가린 lane 기여·방해 |
| budget drop | item/token cutoff 전후 | 검색은 성공했지만 prompt 예산에서 탈락 |
| conditional reader accuracy | gold가 shortlist에 있는 case | retrieval이 아니라 mapping 실패 |
| end-to-end target accuracy | 전체 case | 실제 제품 경로 결과 |

평균 하나로 통과시키지 않는다. `DECISION`·`ACTION_ITEM` target miss, note scope, stale revision, citation, safety/schema 위반은 다른 개선으로 상쇄할 수 없는 hard gate다. timeout·lane 전체 실패·빈 결과·판단 불가는 성공 분모에서 빼지 않고 별도 실패로 센다.

### ablation 순서

1. current raw `BATCH_LINES` query와 S1 `DraftUnit` query를 비교한다.
2. surface, lexical, dense, fuzzy를 단독 실행한다. recency와 unindexed reserve는 relevance 점수로 세지 않는다.
3. 실제 lane 결과의 oracle union과 leave-one-lane-out을 계산한다.
4. 독립 relevance lane만 RRF로 합친다.
5. shortlist item 3/6/12와 동일 token budget을 교차한다.
6. WINDOW 크기, candidate content 압축, evidence hydration을 한 번에 하나씩 바꾼다.
7. gold query와 gold shortlist를 대입해 extraction/query/retrieval/reader 손실을 분리한다.
8. lane 하나 실패 시 저하 동작, relevance lane 전체 실패 시 apply 차단을 확인한다.

후보 pool이 수백 건이어도 model에는 동일 예산의 shortlist만 전달한다. pool 크기별 retrieval latency와 index query 횟수는 재지만, model token 증가는 shortlist 예산으로 통제한다.

## 명제·한국어·운영 평가축

### 의미와 구조

- 군집 boundary pair precision/recall, 제안→채택 연결, 과분리·과병합
- 적격성 precision/recall, `ACCEPT/ABSTAIN/REJECT` confusion, hard-negative별 false positive
- kind confusion, 독립 semantic unit precision/recall
- 주체·대상·극성·양태·조건·시점·범위 qualifier 보존
- 직접 evidence와 WINDOW reference의 역할, citation precision/recall·최소 충분성
- CREATE/UPDATE/RETRACT/REAFFIRM/RESOLVE, topology, target revision과 action-group 완결성
- oracle 단계 대체를 이용한 first-loss stage

### 한국어 원생성

설치된 `humanize-korean` v2.0.1의 실제 taxonomy를 그대로 쓴다. S1 12개와 S2 55개 pattern ID를 축약하거나 임의의 “자연스러움 점수”로 바꾸지 않는다. 각 검출은 pattern ID, severity, 원문 span, offset, 이유, category count와 밀도를 남긴다.

- hard gate: S1은 0건이다.
- S2: 장르와 반복 밀도를 함께 보고하고 개별 출현 하나를 자동 실패로 만들지 않는다.
- 채점 대상은 사용자에게 노출되는 원생성 bytes다. 후처리·윤문 결과로 실패를 가리지 않는다.
- 의미, 수치, 날짜, 고유명사, 인용, 내용 anchor가 gold/evidence와 달라지면 문체 점수와 무관하게 실패다.
- S1/S2 밖의 보류·S3 pattern은 같은 등급으로 끌어올리지 않고 별도 진단으로 남긴다.

skill의 A/B 등급을 원생성 결과에 그대로 붙이지 않는다. A는 S1 0건, S2 2건 이하, 변경률 10~25%, 자체검증 6/6이고 B는 S1 0건, S2 4건 이하, 자체검증 5/6 이상인 **윤문 workflow**의 등급이다. 원생성에는 before→after 변경률이 없으므로 등급 입력이 성립하지 않는다. APP-600은 실제 S1/S2 pattern과 6개 자체검증 항목을 각각 보고하고, S1 0건과 의미 보존만 hard gate로 쓴다. 별도 윤문을 진단 목적으로 수행하더라도 그 결과는 후보 채점과 사용자 노출을 대체하지 않는다.

현재 구현 감사에서는 `Judgment.korean_s1/korean_s2`가 판정자에게 합계만 자기신고하게 하고, 판정 prompt에 전체 taxonomy 정의를 싣지 않는다는 결함을 확인했다. cassette와 호출 영수증은 호출 사실만 입증하며 분류의 정확성을 입증하지 않는다. 따라서 현재 합계는 채택 가능한 한국어 evidence가 아니다. 전체 taxonomy bytes/hash를 binding에 넣고, 각 검출의 ID·severity·raw span·offset·reason을 구조화해 받은 뒤 코드가 동일 raw output에서 span과 합계를 재검산하기 전까지 한국어 gate는 fail-closed로 취급한다.

### 운영

- 전체 cycle과 productive cycle의 p50/p95 latency
- model·embedding·DB 호출 수와 오류·retry·timeout
- input/output/reasoning/cache-read/cache-write/cache-miss token
- 실제 provider usage 기반 비용과 정확한 명제 하나당 비용
- stable prefix hash, dynamic suffix bytes, actual cached token
- schema/validator failure, abandoned, no-op, refinement 진입률과 수정률

## 실행 순서와 판정 경계

1. compiler/schema/validator/retrieval metric의 좁은 단위 테스트
2. candidate bundle의 prompt bytes·schema·policy·source closure·dataset fingerprint 재동결
3. 독립 design review `APPROVE`
4. smoke 1→2→4. smoke는 호출·schema·usage·ledger·비용 계측이 작동하는지 보는 운영 검증이며 semantic 채택 판정이 아니다.
5. 노출되지 않은 dev/calibration data의 paired 구조 실험과 retrieval ablation
6. 결과 확인 전에 effect·비열등 한계·hard gate를 사전등록
7. 같은 case의 정상 runner baseline을 고정한 뒤 holdout A를 한 번 소비
8. A의 정당한 판정이 `PROVISIONAL_ADOPT`일 때만 B를 한 번 소비

현재 이 문서가 세운 것은 측정축과 실험 순서다. baseline 분산, 실제 한국어 meeting gold, 공개 데이터의 domain shift를 확인하지 않은 수치 threshold는 확정하지 않는다. 합성 226건과 McNemar 가정은 검증용 hypothesis이며 실제 조직 회의의 통계적 독립이나 외적 타당성을 입증하지 않는다.

## prompt 후보에서 아직 측정할 항목

- 현재 S1 최대 구조가 `max_output_tokens=1024` 안에서 reasoning token과 함께 완주하는가. truncation이 있으면 output budget arm을 먼저 분리한다.
- zero-shot S1b에서 같은 어휘의 hard-negative와 legacy `QUESTION` target이 안정적으로 갈리는가.
- definition compiler의 positive/hard-negative 대조쌍이 full-output few-shot 없이 충분한가.
- 긴 고정 prefix가 실제 cached token으로 잡히며 dynamic input 변경에 재사용되는가.
- input 순서·heading 표현을 바꿨을 때 per-case 판정 flip이 허용 범위 안인가.

이 항목이 실측되기 전에는 prompt 구조를 최종 확정했다고 기록하지 않는다.

현재 정적 측정값은 compiled prompt 8,107 UTF-8 bytes·1,998 token, 7개 군집·draft·transition을 채운 대표 출력 5,361 bytes·1,456 token이다. 이는 실제 provider 분포나 최악값이 아니지만 1,024 output token이 구조상 안전하다고 볼 수 없다는 반례다. production 설정을 조용히 바꾸지 않고 후보 lane에서 1,536과 2,048을 독립 arm으로 비교하며, reasoning token을 포함한 truncation·latency·cost 결과로 고른다.
