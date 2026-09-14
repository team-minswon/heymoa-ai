# 데이터셋 선정 — lane 별 단일 → 작은 표본 → 벤치마크

실험은 lane 마다 세 단계로 넓힌다. **단일**은 흐름·기록·채점·보관이 끝까지 도는지, **작은 표본**은 실비·분산·결측이 어떤지, **벤치마크**는 표본 하한(`benchmarks/settings.yml` `experiment.minimum_samples`)을 넘겨 판정에 쓰는 단계다. 앞 단계가 끝나야 다음 단계로 간다. Codex 리뷰 1·2회차의 데이터셋 지적을 반영한 개정본이다.

값은 이 기계 `datasets/store/`·`datasets/index/` 에서 읽었다. 실험용 합성 케이스는 실패 유형별 벤치마크 데이터셋(`synthetic-*`)으로 따로 만든다.

## 분할이 먼저다

**원천 회의 하나는 한 분할에만 속한다.** lane 이 달라도 같다. 표본을 넓힐 때는 아직 안 쓴 회의에서만 넓힌다.

| 분할 | 쓰는 곳 | 규칙 |
|---|---|---|
| `tune` | 프롬프트·해석 구간·`max_usd` 추정·앵커 | 여러 번 써도 된다 |
| `bench` | 고정 벤치마크. 브랜치 사이 반복 비교(A/B, A/C …)와 기준선 재사용 | 표본 목록을 고정하고 여러 비교에 쓴다. **결과를 보고 프롬프트·구간을 바꿨다면** 그 뒤 이 표본의 비교는 회귀 비교로만 읽고, 독립 일반화 주장은 하지 않는다 |
| `holdout` | 채택을 선언하는 최종 확인 | 채택 후보가 정해진 뒤 한 번만 쓴다. 쓴 뒤 설정을 바꾸면 그 확인은 버리고 새 `holdout` 을 `bench` 밖 미사용 회의에서 떼어낸다 |

- **선별은 노트 단위다.** `server-meeting-replay-sessions-61` 의 사람 선별(`curated/selection.parquet`)은 노트 54건(포함 31: train 19 · dev 6 · test 6, 제외 23)이고 노트 하나가 전사 세션 여럿에 걸친다. 데이터셋 61 세션은 모두 포함 노트에 속한다(세션 기준 train 38 · dev 13 · test 10).
- 이 선별을 `meetings-sessions-161` 의 분할 뿌리로 쓴다: train·dev → `tune`, test → `holdout`. 161 의 나머지 100 세션은 **노트 단위로**(같은 노트의 세션은 같은 분할) 시드를 고정해 `tune`·`bench` 로 나누고 목록을 데이터셋 색인에 남긴다.
- AMI 는 요약 있는 회의 142 를 같은 방식으로 나눈다. 작은 표본 단계에 쓴 회의는 `tune` 이다.
- 분할·케이스 목록 지문의 저장 자리: 데이터셋 색인에 분할 열을 두고, 실행 manifest 에 `sample_split`(분할 이름·케이스 목록 지문) 필드를 더한다. 실험 정의 스키마(`extra="forbid"`)는 건드리지 않는다. manifest 확장은 구현 계획 10단계(재현 근거)가 한다.

## 판정 단위를 세는 법

- 지표마다 **고유 판정 단위 수와 원천 회의 수를 함께** 적는다. 조건 둘·반복 회차는 표본을 늘리지 않는다(번복 위치 64 를 두 조건으로 재도 64).
- 한 회의에서 나온 주장 100 은 회의 100 의 다양성을 주지 않는다. 구간은 회의 단위 군집을 고려해 추정한다.
- UNCERTAIN 관계·종류별 손실처럼 하위 집단 지표는 그 집단의 단위 수로 하한을 따로 본다.
- 단계별 실제 유효 단위 수는 작은 표본 단계에서 잰다. 지금 값은 미확인이다.

## 후보가 가진 것

| 데이터셋 | 언어·장르 | 로컬 본문 | 원본의 참조 | 로컬 참조 | 쓸 자리 |
|---|---|---|---|---|---|
| `synthetic-meetings-2` | 한국어 합성 회의 2 | 레포 샘플 | — | 없음 | 모든 회의 lane 의 단일 단계 |
| 회의 분석 명제 픽스처 6 (`tests/fixtures/meeting_analysis/smoke/`) | 한국어 합성, 명제 고정 | 레포 | — | 담당·기한·충돌 기대값 | 회의 관계·평가·요약의 작은 표본 |
| 실패 유형별 합성 벤치마크 데이터셋 (`synthetic-*`, Codex 작성) | 한국어 합성 | 레포 샘플 | — | 케이스별 기대값 | lane 마다 실패 유형 커버리지 |
| `meetings-retraction-cases-60` | 한국어, **운영 자료를 바탕으로 재구성한 대본 8세션**(`transcription: reconstructed`) | store | — | Codex 라벨 140: 번복 유형(RETRACT·CORRECTION) **위치 후보** 64 | **개발·회귀 표본만.** APP-539 에서 이 표본의 취소 표현을 프롬프트에 반영했으므로 독립 판정·실제 회의 일반화에 쓰지 않는다 |
| `meetings-sessions-161` | 한국어 실제 회의 161 세션·20,066줄 | store | — | 없음 | 실시간·회의 분석·요약 손실의 벤치마크(분할 규칙대로) |
| `server-meeting-replay-sessions-61` | 위 161 의 부분집합 61 세션 | store | — | 사람 선별(노트 단위 분할·장르) | 분할 뿌리와 장르 층화. 161 과 한 실험에서 합치지 않는다 |
| `ami-meetings-171` | 영어 설계 회의 171 | store | 사람 요약 | 요약 있는 회의 142 | 요약 손실의 영어 참조 대조 |
| `hf-meetingbank-sessions-100` | 영어 의회 100 | store | **요약 있음**(MeetingBank 원본) | 없음(적재 안 됨) | 둘째 묶음. 원본 요약을 적재하면 참조 대조 후보 |
| QMSum (`qmsum-specific-queries-1576`) | 영어 회의 질의 기반 요약 | store | 질의별 사람 요약 | 질의·답 길이만 | 채팅의 회의 질의 답변 참조 후보 |
| ELITR (`elitr-*`) | 영어·체코어 회의 | store | 회의록 | 질의 | 둘째 묶음 참조 후보 |
| ExplainMeetSum (미적재) | 영어 | 없음 | 요약 문장 ↔ 사람 표시 근거 발화 | — | **인용 판정 검증에 직접 맞는 참조.** 적재 가능성은 미확인 |
| `temporal-contract-cases-240` | 언어 무관 시나리오 240 | store(curated) | — | revision·valid_at·recorded_at 이벤트와 기대 revision | **시간·revision 규칙 층만.** 프로젝트 변경 lane 의 LLM 품질을 대표하지 못한다(자연어 회의·승인 항목 선택·담당·기한 추출 입력이 없다) |
| `aihub-sessions-8872` | 한국어 방송 대화 | **없음**(구조만) | 사람 전사 | — | 둘째 묶음. 사용자가 받은 뒤 |
| `chatbot-golden-11` | 한국어 합성 대화 11 | 레포 샘플 | — | 턴별 기대 | 채팅(합성 벤치마크 데이터셋으로 확장) |

## 합성 벤치마크 데이터셋

실패 유형 커버리지용이다. Codex 가 lane·실패 유형별로 병렬 작성했고 기대값은 작성자 명제다(사람 독립 검수 없음 — 앵커·사람 큐 절차를 받는다). 데이터셋 하나가 표본 하한(100)보다 작아 **단독으로는 채택 판정에 쓰지 않고** 태그별 회귀와 실패 유형 반응을 본다. 커밋 전에 카드·색인 대조(`require_matches`), 실제 로더(LIVE·CHAT·`load_input`), 기대값 id 대조로 검증했다.

| 데이터셋 | lane | 건수 | 태그(건수) | 기대값 자리 | 지금 채점이 읽나 |
|---|---|---|---|---|---|
| `synthetic-live-meetings-22` | 실시간 | 22세션 | create-basic 2 · amend 2 · correct 6 · retract 2 · resolve-question 2 · reaffirm 2 · agenda-window 2 · speakerless 3 · long-context 1 · chitchat-interleave 1 · cross-batch-sentence 2 · multi-speaker-dispute 1 · numbers-dates 7 | `expect/` events·forbid·final | 아니다. 누적 원장(15단계)과 규칙 층 뒤 |
| `synthetic-meeting-proposal-cases-22` | 회의 관계·평가·요약 | 22 | 관계 종류 여덟 · relation-direction 9 · over-linking-trap 8 · summary-coverage 18 · 평가 세 축 · orphan-component 2 · no-decision-meeting 2 · resolved-question 2 · 나머지 1 | `expect/` relations·evaluation·summary | 아니다. 14단계 자리와 규칙 층 뒤 |
| `synthetic-meeting-edge-cases-27` | 회의 관계·평가·요약 | 27 | 위에서 1건뿐이던 uncertain · retracted · multi-agenda · speakerless · nonparticipant-mention · chitchat · oversized-cluster · REPORTS_PROGRESS · SUPPORTS_DECISION 각 3 | 같음 | 아니다 |
| `synthetic-knowledge-hop-cases-24` | 채팅 · 승인 지식 관계 | 24 | hop1-outgoing 3 · hop1-incoming 3 · hop2-chain 4 · hop3-chain 2 · fan-out 4 · cycle 2 · depth-budget 2 · kind-filter 5 · path-explanation 5 · stale-item 4 · truncated 2 · no-relations 2 · not-needed 2 · multi-turn-followup 2 | 턴 기대 + `expect/` traversals | 턴 기대만. `expect/` 는 규칙 층(13단계) |
| `synthetic-knowledge-overview-cases-24` | 채팅 · 승인 지식 전역 | 24 | item-detail 7 · paging 5 · concept-summary-unavailable 5 · evidence-citation 4 · task-status-assignee-due 4 · version-conflict 2 · not-found 2 · overview-single-project 2 · 나머지 1 | 턴 기대 | 읽는다 |
| `synthetic-knowledge-isolation-cases-20` | 채팅 · 여러 프로젝트·재조회 | 20 | multi-project-distinct · compare · one-denied · one-missing · same-item-id-different-project · conflict-then-success · conflict-twice-then-give-up · stale-first-read · paging-across-attempts · detail-retry 각 2 | 턴 기대 + `expect/` request_sequence | 턴 기대만 |
| `synthetic-tool-chain-cases-24` | 채팅 · 도구 중간 읽기 | 24 | argument-carry 4 · list-then-read · search-then-read · search-refine · cross-note-compare · transcript-plus-knowledge · knowledge-list-detail-relations · provider-after-read · approval-gated · recover-after-failure · multi-turn-reuse · stop-when-enough 각 2 | 턴 기대 + `expect/`(22건, 키 모양 두 갈래) | 턴 기대만 |
| `synthetic-chat-scope-cases-26` | 채팅 · 범위 | 26 | note-scope-answer · note-scope-widen · workspace-outside · project-and-note-scope · absent-info-refusal · partial-info · coref-multi-turn · topic-switch · owner-pairs · date-hallucination · speakerless-transcript · chitchat-noise · reversed-decision 각 2 | 턴 기대 | 읽는다 |
| `synthetic-project-summary-cases-24` | 프로젝트 개념 요약 | 24 | description-only · empty-unavailable · all-kinds · non-current-items · replaced-decision · conflicting-decisions · open-questions · task-status · incomplete-snapshot · large-project · description-vs-approved · evidence-sparse 각 2 | `expect/`(불완전 스냅숏은 `NEW_SOURCE_REQUIRED` 실패 기대) | 아니다. 자리 없음 |
| `synthetic-meeting-project-relation-cases-26` | 회의 ↔ 프로젝트 관계 | 26 | 종류 일곱 · replaces-vs-conflicts 4 · refines-vs-coexists 4 · completes-task 4 · cancels-task 4 · over-linking-trap 4 · uncertain-evidence 4 · 나머지 2 | `expect/`(후보는 케이스에 고정) | 아니다. 자리 없음 |

채팅 다섯은 합쳐 118 케이스라 채팅 lane 의 `bench` 는 표본 하한을 넘길 수 있다. 태그별 하위 지표는 태그 건수로 하한을 따로 본다(「판정 단위를 세는 법」).

## 뺀 것과 이유

| 데이터셋 | 이유 |
|---|---|
| `server-items-1032`·`server-items-370`·`server-candidates-211` | 운영 AI 산출인데 어느 코드·프롬프트가 냈는지 기록이 없어 기준선도 앵커도 될 수 없다(APP-561) |
| `meetings-segments-2222` 라벨을 정답으로 | 모델 간 라벨(`evidence: cross_model`)이라 정답으로 쓰면 순환이다. 위치 후보로만 쓸 수 있다 |
| `server-speaker-sessions-*` | 화자 귀속은 이번 평가 대상이 아니다 |
| `tc39-*`·`w3ctag`·`wasm-cg`·`nodejs-tsc`·`openjs-cpc`·`ethereum-acd` | 참조가 없는 영어 기술 표준 회의록이라 이번 지표의 판정 근거를 더하지 않는다 |

## lane 별 단계

| lane | 단일 | 작은 표본 (`tune`) | 벤치마크 (`bench`, 최종 확인은 `holdout`) | 판정 단위 |
|---|---|---|---|---|
| 실시간 명제 누적 | `synthetic-meetings-2` 1세션 | 합성 실시간 세션 데이터셋 + `meetings-retraction-cases-60`(개발 표본) + 161 의 `tune` 일부 | 161 의 `bench` | 배치 |
| 회의 관계·평가 | 픽스처 1회의 | 픽스처 6 + 합성 명제 케이스 데이터셋 | 161 `bench` 에서 실시간 누적으로 만든 명제 | 관계·관찰 |
| 요약 손실 | `synthetic-meetings-2` 1세션 | AMI `tune` 일부 + 픽스처 6 | 161 `bench`(주장 기반 손실) + AMI `bench`(참조 회수율) | 주장 |
| 번복 처리 | `synthetic-meetings-2` 번복 세션 | 합성 실시간 세션의 번복 케이스 + `meetings-retraction-cases-60` | 161 `bench` 에서 번복이 있는 회의(위치 표시는 아래 규칙) | 번복 위치 |
| 프로젝트 변경의 시간 규칙 층 | `temporal-contract-cases-240` 1 | 24 | 240 | 시나리오 |
| 채팅 | `chatbot-golden-11` 1케이스 | 합성 채팅 벤치마크 데이터셋의 `tune` 몫 | 합성 채팅 데이터셋의 `bench` 몫 | 턴 |

**번복 위치 표시.** 두 계열 주석 모델이 모두 번복이라 한 위치를 합의 표본으로 쓰고, 한 모델만 표시한 위치는 버리지 않고 수를 남기며 사람 큐(경계 사례)로 보낸다. 보고서는 결과가 합의 표본에 한정된 것임과 불일치 위치 수를 함께 싣는다.

## 지키는 규칙

- **겹침을 원천 회의 id 로 센다.** `server-meeting-replay-sessions-61` ⊂ `meetings-sessions-161` 이다. AMI·QMSum·ExplainMeetSum 은 원천 회의가 겹칠 수 있어(ExplainMeetSum 의 원천 구성은 미확인) 적재할 때 원천 회의 id 로 대조하고, 한 실험에서 겹치는 회의를 두 번 세지 않는다.
- **단계를 넘을 때 남기는 것**: 단일 → 작은 표본은 끝까지 돈 기록과 보관 색인, 작은 표본 → 벤치마크는 회의당 실비·결측률·잡음 바닥·유효 단위 수. 그 값으로 다음 단계 정의의 `max_cases`·`max_usd`·구간을 결과 보기 전에 적는다.
- **표본 부족을 숨기지 않는다.** 하한 아래 단계의 지표는 보고서에 "표본 부족" 으로 나오고 채택 판단에 쓰지 않는다.
