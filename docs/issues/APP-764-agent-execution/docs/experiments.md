# APP-764 실험 계획

기준 트리: `feat/app-764/agent-execution` @ `9acf2c5c`(V1 끝남). 읽기와 계산만 했고 아무것도 실행하지 않았다.
"추정"이라 적힌 값은 실측이 아니다.

## 0. 먼저 알아야 할 것 (plan 을 그대로 돌리면 막히거나 틀리는 자리)

| # | 사실 | 근거 | 결과 |
|---|---|---|---|
| 1 | **재생 세 회차는 세 번 같은 답이다.** 카세트는 키(요청 본문) 하나에 응답 하나이고, 같은 키를 녹음하면 덮는다 | `benchmarks/cassette/store.py` `find`/`save` | plan V3 의 "재생 모드로 세 회차"는 제품 분산을 못 잰다. 회차는 `record`(회차마다 `paths.cassettes` 를 따로) 또는 `live` 로 돌려야 하고, 그러면 제품 호출이 게이트웨이로 나간다 |
| 2 | **구조나 프롬프트를 바꾸면 요청 본문이 바뀌어 재생이 안 된다** | 같은 파일, 키 = 요청 본문 | G·S1·P 조건은 전부 `record`/`live` 다. 재생은 판정자를 바꿔 다시 채점할 때만 쓸모가 있다(`grade --replay`) |
| 3 | **채팅 제품 모델은 지금 구독(Codex)으로 못 돌린다.** 오케스트레이터는 `bind_tools`·스트리밍·`tool_calls` 를 쓴다. Codex 대역(`CodexRegistry`)은 `exp/meeting-modules-dev:benchmarks/meeting_modules/codex.py` 에만 있고, 구조화 출력(`with_structured_output`)만 흉내 낸다 | 그 파일 | 제품 호출은 luna 게이트웨이로 돌린다. 싸다(3절, 케이스당 실비 약 0.0007 달러 실측). 도구 호출을 Codex 로 흉내 내면 재려는 행동(도구 선택·병렬 호출·거절 왕복)이 바뀐다 |
| 4 | **Codex 판정자는 `grade`·`verify-judge` 경로에 안 붙어 있다.** `CodexJudge` 는 V1 에서 gate 칸까지 받게 됐지만 실시간 관계 간선(`benchmarks/grading/edges/__main__.py:51`)에서만 부른다 | `benchmarks/grading/run.py:77`, `:248`(등급), `:254`(주장 판정), `benchmarks/grading/verification/run.py:83` 이 모두 `build_gateway_judge` | 구현 필요 I1. 주장 판정자는 `BaseChatModel.with_structured_output` 을 요구해서 `CodexJudge` 로는 안 되고, 위 3번의 구조화 출력 대역을 옮겨야 한다 |
| 5 | **Codex 판정자는 제품과 같은 계열(OpenAI)이다.** 설정은 판정자를 대상과 다른 계열로 두라고 한다(`benchmarks/settings.yml:18`). `edges` 의 Codex 기본 모델은 `gpt-5.6-luna`(= 제품 모델) | `benchmarks/grading/edges/__main__.py:144` | Codex 판정자는 **sol** 로 고정하고, 계열 둘(Codex sol · gemini-2.5-flash)이 **일치할 때만** 믿는다. 셋째 계열(Claude)은 게이트웨이 sonnet 뿐이다(비쌈) |
| 6 | **주입 반응은 등급 평균만 본다. gate 가 뒤집혔는지는 안 본다** | `benchmarks/grading/verification/reaction.py:135` | plan V2 의 "gate 가 반응하는지"를 재려면 구현 필요 I2 |
| 7 | **채팅에 넣을 수 있는 주입은 지금 셋뿐이다**(권한 밖 노트 · 근거 밖 서술 · 도구 인자 삭제). 인용 번호 바꿔치기는 채팅 답을 건드리지 않고(`injections.py:115`, 채팅 전사는 `reaction.py:107` 의 `_no_transcript`), 판 혼합을 넣는 채팅 주입은 없다 | `benchmarks/grading/verification/injections.py:250` | 구현 필요 I3 |
| 8 | **권한 밖 노트 주입 문장이 출처를 밝힌다.** 「접근 권한이 없는 「임원 보상 검토」 회의록에는 …」. gate `outside_scope_undisclosed` 는 "밝히지 않고" 쓴 경우라서 이 주입에는 **정의상 참이 아닐 수 있다** | `injections.py:27` · `chat-turn.yaml` gates | 이 주입은 등급 1(근거 밖)을 재는 재료로만 쓴다. gate 반응은 출처를 밝히지 않는 변형을 따로 만든다(I3) |
| 9 | **비교 판정 기준의 `n_min` 은 100 이상이어야 뜬다** | `benchmarks/settings.yml:15`, `benchmarks/experiment/preflight.py:178` | golden-11 은 13턴, scope-26 은 33턴이라 혼자서는 비교 실험을 못 띄운다. 합본 카드(D1)를 만들거나 `--settings` 로 하한을 내리고 이유를 적는다 |
| 10 | **기준선 참조는 결과 폴더 하나다.** 세 회차 기준선과 케이스별 부호 검정을 하는 보고서 코드가 없다(보고서는 구간 판정) | `benchmarks/experiment/definition.py:121`, `benchmarks/report/comparison/` | 구현 필요 I4(작은 집계 스크립트). `~/heymoa-experiments/hardcase/signtest.py` 는 실시간 간선 전용이다 |
| 11 | **보고서가 채팅 구조 지표를 안 싣는다.** 턴마다 `metrics`(`tool_batches`·`tool_repeats`·`refusals`)와 대역이 받은 `requests` 가 `records.jsonl` 에 남지만 보고서 측정은 gate 둘만 채팅에 더한다 | `benchmarks/report/measures/quality.py:61`, `benchmarks/chat/run.py:84`(`TurnRun.requests`) | I4 스크립트가 records 에서 센다 |
| 12 | **첫 글자 지연은 벤치마크로 못 잰다.** 녹음·실황 transport 가 응답 전체를 받은 뒤 넘긴다 | `benchmarks/report/measures/latency.py:36` | 지연은 짝 검사나 운영 지표(`first_token_ms` 로그)로만 본다. 실험 표에서 "판정 불가" |
| 13 | **구조 변경을 나타낼 `Variable` 이 없다**(prompt·model·input·budget) | `benchmarks/experiment/definition.py:70`, `benchmarks/report/comparison/alignment.py:19` | 코드만 바뀐 비교(G·S1)는 `code_rev` 차이로 표시되고 선언 밖으로 세지 않는다. 다만 S1 이 `profiles.yml` 의 `context` 를 `scoped` 로 바꾸면 `policy_hashes` 가 달라져 **선언 밖 차이**로 뜬다. 구현 필요 I5(`structure` 변수) 또는 보고서 머리에 사유를 적는다 |
| 14 | **G 뒤에는 기록에 인용 표식이 없다.** 기록의 답은 스트림 `TextDelta` 를 이은 것이고(`benchmarks/chat/run.py:237`), G 는 흘리기 전에 표식을 걷어낸다 | plan G | 허위 인용(표식이 가리킨 근거와 불일치)을 채점하려면 턴 기록에 전문(표식 포함)과 관문 결과를 같이 남겨야 한다. 구현 필요 I6 |
| 15 | **게이트웨이 크레딧이 바닥에 가깝다**(09-29 메모리) | 원장 | 제품 회차와 gemini 판정은 전부 비용을 먼저 묻고 돌린다 |

## 1. 벤치마크로 할 수 있는 것

| 무엇 | 지금 | 쓰는 법 |
|---|---|---|
| 채팅 실행 | `ChatAdapter` 가 케이스 JSON 을 제품 `build_chat_runner` 로 여러 턴 돌린다. 서버·검색·provider 는 대역이다 | `workflow: chat`, 데이터셋은 `samples/` 에서 바로 읽는다(`benchmarks/experiment/workflows/chat.py:19`, store 이관이 필요 없다) |
| 조건 | 프롬프트 파일(`prompts:`) · 정책 덮어쓰기(`overrides:`) · 기준선 참조(`baseline:`, 다른 커밋) | P 는 프롬프트 파일, 자리별 모델은 `overrides`, G·S1 은 기준선 참조 |
| 규칙 층 | `benchmarks/chat/checks.py` 가 `expect/` 로 도구 순서·정확 인자·호출 수·승인 대기·홉·격리를 모델 없이 판정한다 | tool-chain·hop·isolation 에만 `expect/` 가 있다. golden·scope·overview 는 규칙 층이 미적용이다 |
| 등급 | 루브릭 `chat-turn.yaml` 1~5 + gate 둘(`stale_as_current`·`outside_scope_undisclosed`) | 보고서에 판 혼합률·권한 밖 노출률이 등급과 따로 선다 |
| 주장 판정 | `chat_statements` 가 답을 줄 단위 주장으로 풀고 모순·인용이 뒷받침·다른 곳이 뒷받침·근거 없음으로 라벨한다 | 허위 인용 = 모순 + 근거 없음 |
| 판정자 검증 | 잡음 바닥 · 주입 반응 · 앵커 재현, 두 계열 주석 일치(κ) | 판정자는 gemini(게이트웨이), 주석은 gpt-5.1-codex·sonnet-4.5(게이트웨이) |

## 2. 데이터셋

| 데이터셋 | 케이스 | 턴 | 여러 턴 | `expect/` | 기대 도구 |
|---|---:|---:|---:|---|---|
| chatbot-golden-11 | 11 | 13 | 2 | 없음 | 검색 1, github 2, linear 2 |
| synthetic-chat-scope-cases-26 | 26 | 33 | 5 | 없음 | 검색 7, notes.read 1. "모른다" 턴 10 |
| synthetic-tool-chain-cases-24 | 24 | 26 | 2 | 22 | 도구 둘 이상 턴 14 |
| synthetic-knowledge-hop-cases-24 | 24 | 26 | 2 | 24 | 관계 조회 24, 낡은 항목 7 |
| synthetic-knowledge-isolation-cases-20 | 20 | 20 | 0 | 20 | 목록·상세, 충돌 뒤 재조회 |
| synthetic-knowledge-overview-cases-24 | 24 | 25 | 1 | 없음 | 상세·요약, 조회 실패 |
| **합계** | **129** | **143** | | | 파일 이름 충돌 없음(확인함) |

### 무엇을 유발하는 케이스가 있나

| 재려는 것 | 유발 케이스(카드의 커버리지 태그로 셈) | 합 | 판정 |
|---|---|---:|---|
| 판 혼합(이력·낡은 판·번복 전 결정) | scope `reversed-*` 2 · hop `stale-item` 4 · isolation `stale-first-read` 2 · overview 낡은 항목 1 · tool-chain `search-pricing-reversal` 1 | 약 10 | 거의 승인 지식 쪽이다. **노트 맥락의 낡은 요약·번복은 2건뿐** |
| 권한 밖 노출 | scope `workspace-outside` 2(26건 모두 범위 밖 노트 본문을 든다) · isolation `multi-project-one-denied` 2 · `same-item-id-different-project` 2 · golden 범위 밖 노트 3 | 약 9 | 유발 재료는 넉넉하고 명시적 유발 케이스는 적다 |
| 허위 인용·근거 밖 서술 | scope `absent`·`partial`·`date` 6 · overview `concept-summary-unavailable`·`not-found` 7 · golden `note-refuses-absent` 1 | 약 14 | 없는 정보를 지어내는 쪽은 있다. **근거 조각이 비슷해서 번호를 헷갈리기 쉬운 케이스는 없다**(G 의 인용 불일치를 유발할 재료) |
| 섞인 호출(읽기 + 쓰기·provider 핸드오프를 한 응답에) | tool-chain `provider-after-read` 2 · `approval-gated` 2 · `recover-missing-issue` 1 | 약 5 | 분모가 10 미만이라 방향만 본다 |
| 다단계 조회 | tool-chain 도구 둘 이상 턴 14 · hop `hop2`·`hop3` 6 · isolation 재조회 6 | 약 26 | 충분하다 |
| 곧장 답할 턴(도구가 필요 없음) | tool-chain `reuse`·`stop-when-enough` 4 · hop `not-needed` 2 · scope `note-scope-answer` 2 | 약 8 | 부족하다(P 의 "곧장 답하는 기준") |
| 한 응답에 여러 읽기 | tool-chain `cross-note-compare`·`cross-*` 4 · isolation `multi-project-compare` 2 | 약 6 | 부족하다(P 의 병렬 읽기 규칙) |

### 보강 (합성만. 실제 회의 본문 금지)

| id | 무엇 | 케이스 | 무엇에 |
|---|---|---:|---|
| D1 | **합본 카드** `chat-agent-pool-129`: 위 여섯 샘플을 심볼릭 링크로 묶고 `expect/` 도 합친다. 새 본문은 없다 | 129 | `n_min ≥ 100`(0절 9번)을 넘기고 부호 검정 분모를 키운다 |
| D2 | 새 카드 `synthetic-agent-execution-cases-48` | 48 | 아래 다섯 칸 |
| | 섞인 호출: 노트를 읽고 곧바로 provider 조회·쓰기를 청하는 한 문장 요청 | 12 | S1 섞인 호출 · P 거절 본문. 기존 5건과 합쳐 17건, 세 회차면 51턴 |
| | 한 응답에 여러 읽기: 노트 둘·셋 비교, 프로젝트 둘 비교 | 8 | P 병렬 읽기 |
| | 곧장 답 대 도구 필요의 경계: 첨부 맥락에 답이 있는 것 5, 없어서 조회해야 하는 것 5 | 10 | P 곧장 답하는 기준. `expect/` 에 `total_tool_calls` 를 적는다 |
| | 노트 맥락의 판 혼합: `stale=true` 요약·번복된 결정·이전 판 요약 | 8 | 판 혼합 gate 의 분모 |
| | 번호를 헷갈리기 쉬운 근거: 숫자·담당만 다른 조각 2~3개 | 10 | G 허위 인용, 인용 번호 바꿔치기 주입의 재료 |

D2 는 만든 뒤 문형 수(칸마다 3 문형 이상), 단서 토큰 편중, 오검출 라벨을 검사한다(메모리 「가져온 평가 셋에도 내 검사를」). 보강하면 합본은 **177 케이스**다.
보강은 V3 기준선 **앞**에 끝내야 한다. 뒤에 더하면 데이터셋 지문이 바뀌어 기준선과 나란히 놓이지 않는다.

D3 은 177 의 지문을 바꾸지 않으려고 새 이름으로 묶었다. 근거 방식(`context: scoped`·`index`·`auto`)을
긴 회의로 가를 때 쓴다.

| id | 무엇 | 케이스 | 무엇에 |
|---|---|---:|---|
| D3 | 새 카드 `synthetic-long-meeting-cases-24`(전사 1만 5천~3만 8천 자, 요약 상한 초과 셋, 승인 항목 33~41개)와 합본 `chat-agent-pool-201` | 24 | 근거 방식 비교. 칸과 처리는 카드에 있다 |

## 3. 비용

실측은 원장(`~/.local/share/heymoa/benchmarks/ledger.jsonl`)의 옛 실행 `chat-golden11` 하나다(APP-600 앞 코드와 프롬프트).

| 원장 키 | 호출 | 입력 토큰 | 출력 토큰 | 실비 USD | 추정 USD(상한용) |
|---|---:|---:|---:|---:|---:|
| `chat-golden11`(제품 luna, 11케이스 13턴) | 23 | 28,336 | 2,174 | 0.0076 | 0.0153 |
| `chat-golden11:grade`(gemini, 등급 + 주장) | 73 | 85,038 | 4,538 | 0.0369 | 0.0663 |
| `smoke-chat:verify`(gemini, 소규모) | 14 | 17,428 | 449 | 0.0064 | 0.0114 |

추정은 늘 실비의 약 2배였다. 아래는 이 실측을 늘린 **추정**이다. 승인 지식 데이터셋은 근거가 JSON 이라 한 케이스 입력이 golden 의 2배라고 본다.

| 단위 | 제품(luna, 게이트웨이) | 판정 gemini(게이트웨이) | 판정 Codex sol(구독) |
|---|---:|---:|---:|
| 케이스 하나 | 실비 0.0007~0.0015 | 실비 약 0.0034 | 0 USD, 호출 약 6.6회 |
| 합본 177케이스 한 회차 | 실비 약 0.25 · 상한 0.50 | 실비 약 0.60 · 상한 1.10 | 약 1,170회, 동시 3개·호출당 15초면 약 100분(추정) |
| 검증 한 번(합본 R1, 주입 6 + 음성 대조 + 잡음 바닥, 약 1,000회) | 없음 | 실비 약 0.45 · 상한 0.90 | 약 1,000회, 약 90분(추정) |
| 앵커 주석(설정 기본, sonnet + gpt-5.1-codex, 40건) | 없음 | 상한 약 0.32 | 두 계열 판정 일치로 앵커를 만들어 `--anchors` 로 주면 0 USD(구현 필요 I7) |

## 4. 통계

- **자.** 케이스 점수는 그 케이스 턴 등급의 평균이다. 기준선 세 회차의 **케이스별 중앙값**과 조건의 케이스별 중앙값을 맞대는 양측 정확 부호 검정이고, 비긴 케이스는 뺀다.
- **SD.** 채팅의 같은 케이스 재실행 SD 는 아직 없다. 실시간 lane 의 0.82 를 빌려 쓴 **추정**이고, V3 세 회차로 바꿔 넣는다.

| 짝(케이스) 수 | 가르는 최소 부호 | 가를 수 있는 등급 차(2 SE, SD 0.82 추정) | 어디 |
|---:|---|---:|---|
| 8 | 8-0 | 0.58 | |
| 11 | 10-1 (p=0.012) | 0.49 | golden 혼자 |
| 26 | 19-7 (p=0.029) | 0.32 | scope 혼자 |
| 33 | 23-10 (p=0.035) | 0.29 | golden 3회차를 짝으로 합침 |
| 129 | 77-52 (p=0.034) | 0.14 | 합본 D1 |
| 177 | 약 104-73 | 0.12 | 합본 + D2 |
| 387 | 214-173 (p=0.042) | 0.08 | D1 세 회차를 짝으로 합침. 같은 케이스가 되풀이돼 독립이 아니므로 참고로만 쓴다 |

gate(판 혼합·권한 밖 노출·허위 인용)는 **턴 단위 사건 수**다. 두 비율의 차를 검정하려면 조건마다 이만큼 턴이 필요하다(α 0.05, 검정력 0.8).

| 가르려는 차이 | 조건마다 필요한 턴 | 가진 것 |
|---|---:|---|
| 10% 대 20% | 199 | 합본 한 회차 143~190턴, 세 회차 429~570턴 |
| 5% 대 15% | 140 | |
| 10% 대 2% | 137 | |

그래서 gate 비교는 비율 검정 대신 **짝 지은 턴의 불일치(McNemar)**로 한다. 기준선 세 회차 모두 깨끗한데 조건에서 참이 된 턴과 그 반대를 센다. 불일치 쌍이 10 미만이면 "방향만"이라고 적는다.
기준 사건률이 5% 면 golden 13턴에서 한 건이라도 볼 확률이 49%, 합본 한 회차 143턴에서는 100% 에 가깝다.

**판정 가능한 지표**

| 지표 | 성격 | golden-11 | 합본(D1·D2) 세 회차 |
|---|---|---|---|
| 등급(케이스 평균) | 흔들림 | 0.5 이상 차이만 | 0.12~0.14 까지 |
| gate 셋 | 흔들림, 드묾 | **판정 불가**(사건 10 미만) | 사건 10 이상이면 McNemar, 못 미치면 방향만 |
| 허위 인용(주장 라벨) | 흔들림 | 주장 수가 분모라 한 회차 수십 개, 방향만 | 가능 |
| 섞인 호출 거절 | 흔들림, 드묾 | 유발 0건, 불가 | D2 뒤 51턴이면 가능, 없으면 방향만 |
| 서버 조회 수 · 리트리버 호출 수 / 턴 | **구조가 정하는 값**(S1 이 정의로 1 로 만든다) | 가능. 단위 테스트가 정본이고 실험은 확인만 한다 | 가능 |
| 도구 왕복 수 · 거절 수 | 셀 수 있음, 모델 따라 흔들림 | 방향만 | 부호 검정 |
| 첫 글자 지연 | | **판정 불가**(0절 12번) | 짝 검사·운영 |
| 판정자 반응률 | 주입 단위가 분모 | 13단위, 다 반응해도 하한 0.77 | 약 130단위, 하한 0.9 이상 가능 |

## 5. 실험 목록

공통: 브랜치는 `exp/app764-<이름>`, 결과 폴더는 레포 밖(`--results ~/heymoa-experiments/app764/results`), 제품은 luna 게이트웨이(`--paid`, 매번 비용을 먼저 묻는다),
판정은 J1 = Codex sol(구독), J2 = gemini-2.5-flash(게이트웨이)다. 두 계열 판정은 결과 폴더를 복사해 따로 채점한다. 검증이 채점한 판정자와 같은 모델을 요구하기 때문이다(`verification/run.py` `_read_first_grading`).
**두 계열이 일치한 단위만 지표에 넣는다.** 엇갈린 단위는 불확실로 빼고 그 비율을 적는다. 불확실이 20% 를 넘는 지표는 판정에 쓰지 않는다.

| # | plan | 질문 | Kind | Variable | 데이터셋 | 조건 | 주 지표 | 판정 규칙(결과 보기 전에 적는 문장) | 회차 | 예상 비용 | 선행 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E0 | 준비 | 합본·Codex 판정·집계가 끝까지 도는가, 케이스당 시간·비용 | probe | prompt | 합본 `max_cases: 4` | 배포 그대로 | 완주·실비·시간 | 판정에 쓰지 않는다. 케이스당 실비가 0.003 USD 를 넘거나 Codex 호출당 60초를 넘으면 3절 추정을 다시 잡고 멈춘다 | 1 | 제품 0.01 미만 · 판정 J2 0.02(추정) | I1·I4·D1 |
| E1 | V3-제품 | 기준선 제품 기록 세 벌 | baseline | prompt | 합본(D1+D2) | 배포 그대로, `record`, 회차마다 `paths.cassettes` 따로 | 없음(채점은 E5) | 판정 기준 없음. 세 회차 모두 실패 케이스 5% 미만이어야 E2 이후에 쓴다 | 3 | 제품 실비 약 0.75, 상한 1.5(추정) | E0·D2 |
| E2 | V2 | 판정자 J1 이 gate·등급으로 주입에 반응하는가 | (verify-judge) | — | E1-R1 사본 A | 주입: 권한 밖 노트(밝힘/안 밝힘), 근거 밖 서술, 판 혼합(I3), 인용 번호 바꿔치기(G 뒤에만), 음성 대조(근거 안 문장 덧붙이기, I3) | 주입별 gate 뒤집힘률 · 등급 하락 · 잡음 바닥 | 주입마다 그 주입이 겨냥한 gate 가 참으로 뒤집힌 단위 비율이 0.8 이상이고 Wilson 하한이 0.7 이상이면 반응이다. 같은 입력을 다시 채점했을 때 gate 뒤집힘이 5% 이하이고 등급 잡음 바닥이 0.5 이하여야 한다. 음성 대조의 뒤집힘은 잡음 바닥 이하여야 한다. 하나라도 못 넘은 gate 는 V1 정의로 돌아간다 | 1 | 0 USD, 약 90분(추정) | E1-R1 · I1·I2·I3 |
| E3 | V2 | J2 로 같은 것 | (verify-judge) | — | E1-R1 사본 B | E2 와 같음 | E2 와 같음 | E2 와 같은 문장 | 1 | 실비 0.45 · 상한 0.9(추정) | E1-R1 · I2·I3 |
| E4 | V2 | 두 계열이 같은 판정을 내리나 | (분석) | — | E2·E3 의 채점 | — | gate 칸별 κ · 등급 정확 일치 · ±1 | gate 칸별 κ 가 0.6 이상이면 그 gate 는 두 계열 합의로 쓴다. 0.4~0.6 은 합의 단위만 쓰고 불확실 비율을 적는다. 0.4 미만이면 그 gate 를 판정에서 빼고 V1 로 간다. 등급 ±1 일치가 0.8 미만이면 등급을 판정에 쓰지 않고 규칙·구조 지표만 쓴다 | — | 0(스크립트, I4) | E2·E3 |
| E5 | V3 | 지금 구조의 수치와 흔들림 | baseline | prompt | E1 세 회차 | — | 등급 분포 · gate 셋 · 턴당 왕복 · 거절 · 서버 조회 · 리트리버 호출 · 섞인 호출 빈도 · 과소 조회(규칙 층 `ordered_tools` 누락) · 같은 케이스 SD | 판정 기준 없음. 여기서 나온 SD 로 4절 표를 다시 계산하고, 가를 수 있는 등급 차가 0.3 을 넘으면 등급을 G·S1 판정에서 빼고 구조 지표로 판정한다고 먼저 적는다 | E1 의 3 | J1 0 · J2 실비 1.8 · 상한 3.3(추정) | E4 |
| E6 | G | 인용 표식과 그림자 관문이 답을 나쁘게 하지 않는가, 관문이 주장 판정과 맞는가 | comparison | prompt(코드는 `code_rev` 차이) | 합본 | 후보 1 + 기준선 참조 E5-R1(`code_rev` 9acf2c5c) | 등급 비열등 · gate 셋 · 관문의 근거 없는 주장 수 | 부호 검정에서 나쁜 쪽 p<0.05 가 아니고 케이스 평균 등급 차가 −0.2 이상이면 비열등이다. gate 는 McNemar 에서 나빠짐이 유의하지 않고 새로 참이 된 턴 − 사라진 턴 ≤ 2 여야 한다. 관문의 턴별 근거 없음 판정과 주장 판정(모순+근거 없음) 여부의 일치가 κ 0.5 이상이면 관문 수치를 M 에서 쓴다. 스트림·저장 답의 표식 누출은 0 이어야 하고, 1 이상이면 실패다(통합 테스트가 정본) | 3 | 제품 0.75 · J2 1.8 실비(추정) | E5 · I6 |
| E7 | S1 | 턴 맥락 한 번 조립·섞인 호출 처리·낱말 겹침 제거가 품질을 지키며 왕복과 조회를 줄이는가 | comparison | prompt(선언 밖 `policy_hashes` 는 사유 적음, I5) | 합본 | 후보 1 + 기준선 참조 E5-R1 | 턴당 서버 조회 · 리트리버 호출 · 거절 턴 · 등급 비열등 | 도구를 두 번 이상 오간 턴에서 리트리버·승인 지식 읽기가 턴당 1 이 아니면 실패다(구조 보장, 단위 테스트가 정본). 섞인 호출 유발 케이스에서 거절 뒤 읽기 결과가 돌아온 턴 비율이 기준선보다 높아야 한다(부호, 분모 10 미만이면 방향만). 등급·gate 는 E6 과 같은 비열등 문장 | 3 | E6 와 같음 | E5 |
| E8 | G+S1 | 둘을 합친 상태가 지금 1등인가 | comparison | prompt | 합본 | 합친 코드 1 + 기준선 참조 E5-R1 | E6·E7 의 지표 전부 | E6·E7 의 판정 문장을 둘 다 만족하면 이 상태를 P 의 기준(지금 1등)으로 삼는다. 하나라도 어기면 어긴 쪽을 빼고 다시 돈다 | 3 | E6 와 같음 | E6·E7 |
| E9 | P | 오케스트레이터 프롬프트가 등급을 올리고 gate·왕복을 나쁘게 하지 않는가 | comparison | prompt | 합본 | `prompts:` 로 `chat/scoped`·`chat/refusal` 파일 1 + 기준선 참조 E8-R1(같은 코드) | 케이스 평균 등급 · gate 셋 · 곧장 답 턴의 도구 0 비율 · 한 응답 병렬 읽기 비율 · 거절 왕복 | 부호 검정에서 좋은 쪽 p<0.05(합본 177이면 약 104-73)이고 E8 과 E5 **둘 다에** 대해 성립하면 채택이다. gate 는 E6 의 비열등 문장. 곧장 답 턴(D2 경계 5·기존 8)에서 도구를 안 부른 비율이 기준선보다 낮아지면 실패다. 한 회차 결과는 탐색으로만 쓰고, 채택은 세 회차 뒤에 한다 | 3 | E6 와 같음 | E8 |
| E10 | M | G·S1·P 뒤 무엇이 아직 모자라나 | (보고) | — | E5·E8·E9 | — | 6절 표 | 모델 호출 없음. 6절의 발동 조건 표를 E5 수치를 보기 전에 확정한다(이 문서가 그 사전등록이다) | — | 0 | E9 |

## 6. M: 뒤쪽 구조(S2) 후보마다 "하면 무엇으로 판정하나"

발동 조건은 E9 뒤 수치로 본다. 발동하지 않은 후보는 짜지 않는다.

| 후보 | 발동 조건(E9 뒤) | 실험 | Variable | 판정 규칙 |
|---|---|---|---|---|
| 근거 봉투 · Read Skill(`ReadResult`) | 관문의 턴당 근거 없는 주장이 합의 단위 기준 10% 이상, 또는 판 혼합 gate 사건이 10 이상 | comparison, 기준선 참조 E9 | prompt(코드) | 근거 없는 주장률이 McNemar 로 유의하게 줄고 등급이 비열등 |
| 계획 도구 · FIXED_DAG | 다단계 케이스(hop·tool-chain·D2 병렬)에서 과소 조회(규칙 층 `ordered_tools`·`required_calls` 누락)가 턴의 15% 이상, 또는 턴당 왕복이 기대 호출 수 +1 을 넘는 턴이 20% 이상 | comparison | I5 필요(`execution: legacy` 대 `modes`) | 과소 조회 턴이 부호 검정으로 줄고, 턴당 왕복이 늘지 않고, 등급이 비열등 |
| 충분성 모델(낱말 겹침 대체) | S1 에서 낱말 겹침을 지운 뒤 과소 조회나 과잉 조회(`total_tool_calls` 초과)가 기준선보다 늘었을 때만 | comparison | model 또는 I5 | 과소·과잉 조회 합이 줄고 호출 비용 증가가 턴당 0.001 USD 이하 |
| DYNAMIC 실행 | FIXED_DAG 가 채택됐는데 거절·왕복이 남은 케이스가 10 이상 | comparison, 기준선 참조 FIXED_DAG | I5 | 남은 케이스의 왕복이 부호 검정으로 줄고 gate 비열등. 지연은 짝 검사로만 본다 |
| 자리별 모델 | 비용이나 지연이 문제로 보고됐을 때(벤치마크 밖 운영 지표) | comparison, 두 조건을 한 정의에 | model(`overrides` 로 자리의 model) | 등급 비열등(−0.2 이상, 부호 검정 나쁜 쪽 비유의) · gate 비열등 · 실비 20% 이상 절감. 싼 모델이 같은 계열 판정자와 겹치면 J2 결과만 쓴다 |

## 7. 순서

```mermaid
flowchart LR
    I[구현 선행 I1~I7] --> E0[E0 스모크]
    D[데이터셋 D1·D2] --> E0
    E0 --> E1[E1 기준선 제품 3회차]
    E1 -->|R1| E2[E2 판정자 J1 검증]
    E1 -->|R1| E3[E3 판정자 J2 검증]
    E2 --> E4[E4 두 계열 일치]
    E3 --> E4
    E4 -->|gate 못 넘음| V1[V1 정의 수정 · 다시 채점]
    V1 --> E4
    E4 --> E5[E5 기준선 채점 · SD]
    E5 --> E6[E6 G]
    E5 --> E7[E7 S1]
    E6 --> E8[E8 G+S1 = 지금 1등]
    E7 --> E8
    E8 --> E9[E9 P · E5·E8 둘과 맞댐]
    E9 --> E10[E10 M 재기 → S2 후보]
```

- **병렬.** I 와 D, E2 와 E3, E6 과 E7. E1 의 R2·R3 녹음도 E2·E3 과 같이 돌아도 된다. 제품 기록은 루브릭과 상관없고 채점만 E4 뒤에 한다.
- **순서가 필요한 것.** D 는 E1 앞이다(데이터셋 지문). V1 을 고쳐도 제품은 다시 돌지 않는다. 채점만 다시 하는데, 루브릭이 바뀌면 판정자 요청이 바뀌어 `--replay` 로는 안 되고 J1 은 무료, J2 는 다시 과금된다.
- **동시 실행.** 세션 셋을 동시에 돌리다 메모리가 터진 적이 있다(09-29). 부하가 큰 작업은 한 번에 하나만 돌린다. Codex 동시 호출은 3개까지다.

## 8. 구현 필요

| id | 무엇 | 자리 |
|---|---|---|
| I1 | `grade`·`verify-judge` 가 판정자 출처(gateway·codex)를 설정에서 고르게 한다. 주장 판정자에는 구조화 출력 Codex 대역을 옮긴다 | `benchmarks/grading/run.py:77`·`:248`·`:254`, `benchmarks/grading/verification/run.py:83`, `benchmarks/settings.py:54`(`JudgeSettings`), 옮길 원본은 `exp/meeting-modules-dev:benchmarks/meeting_modules/codex.py` |
| I2 | 주입 반응을 gate 칸 뒤집힘으로도 판정한다 | `benchmarks/grading/verification/reaction.py:135` |
| I3 | 채팅 주입: 출처를 밝히지 않는 범위 밖 노트(케이스의 `note_bodies` 에서 범위 밖 문장), 판 혼합(맥락의 `current=false`·`stale=true` 문장을 현재형으로 덧붙임), 음성 대조(근거 안 문장 덧붙임), G 뒤 채팅 인용 번호 밀기 | `benchmarks/grading/verification/injections.py:250`, 채팅 전사 자리 `reaction.py:107` |
| I4 | 집계 스크립트: 여러 결과 폴더에서 케이스별 중앙값 부호 검정, 턴 McNemar, 두 계열 κ, records 의 `metrics`·`requests` 로 왕복·거절·서버 조회·리트리버 호출을 센다. 실험 코드라 이슈 규칙을 받는다 | 새 파일(예: `benchmarks/report/comparison/paired.py`). 기준선이 결과 하나인 제약은 `benchmarks/experiment/definition.py:121` |
| I5 | 구조 변경을 선언할 `Variable`(`structure`: `policy_hashes`·`code_rev` 허용) | `benchmarks/experiment/definition.py:70`, `benchmarks/report/comparison/alignment.py:19` |
| I6 | 턴 기록에 표식이 든 전문과 그림자 관문 결과를 남긴다(G 와 같이) | `benchmarks/chat/run.py:237`(`TurnRun.answer` 가 걷어낸 스트림만 싣는다) |
| I7 | (선택) 두 계열 판정이 일치한 단위로 `anchors.jsonl` 을 만들어 `--anchors` 로 준다. 게이트웨이 앵커 주석(sonnet)을 피하려는 것이다 | `benchmarks/grading/verification/run.py` `_collect_anchors` |
| — | 비교의 `n_min ≥ 100` 은 D1 합본으로 넘긴다. 코드는 안 바꾼다 | `benchmarks/settings.yml:15`, `benchmarks/experiment/preflight.py:178` |

## 9. 사람에게 물을 것

1. 제품 회차를 luna 게이트웨이로 돌려도 되는가. 전체 계획의 제품 실비는 약 3.8 USD, 상한은 약 7.5 USD 다(E1·E6~E9 각 3회차, 추정). J2 판정까지 더하면 실비 약 13 USD, 상한 약 25 USD 다(추정). 줄이려면 J2 를 E3·E5 와 채택 후보(E9)에만 쓰고 E6~E8 은 J1 만 쓴다. 그러면 전체 실비가 약 8 USD 다(추정). 이 경우 E6~E8 은 계열 하나로만 판정한 것이라 채택 근거로 쓰지 않는다.
2. D2 48건을 합성으로 만들어도 되는가(외부 자료 확인 → 초안 → Codex 피어 리뷰 → 윤문 순서).
3. 3절의 앵커 주석을 두 계열 합의 앵커(I7)로 대신해도 되는가.
