# 규칙 층이 읽는 기대값

13·14·15단계의 규칙 층이 데이터셋 `expect/` 를 무엇과 대조하는지, 그 대조에 필요한 실행 기록이 지금 있는지다. 규칙 층은 모델을 부르지 않고, 결과가 판정 프롬프트(`judge-prompts-draft.md`)의 앞뒤 처리가 된다.

## 지금 기록이 가진 것

| 자리 | 기록 | 규칙 층이 쓸 수 있는 필드 |
|---|---|---|
| 채팅 | `TurnRun`(`benchmarks/chat/run.py`) | `answer` · `tools`(호출 순서) · `tool_args`(도구별 인자 목록) · `results`(도구 결과) · `approval_pending` · `failed` |
| 채팅 대역 | `context_transport`·`provider_transport`(`benchmarks/chat/doubles.py`) | `TurnRun.requests`: 받은 순서대로 메서드·경로·프로젝트·조회 조건·응답 상태·실패 코드·응답 `data`·요청 본문 |
| 실시간 | `LiveAdapter` 배치 행 | 배치별 `changes`·`drops`. **이전 배치 명제를 쌓지 않는다** |
| 회의 뒤 분석·회의 → 프로젝트 관계·프로젝트 개념 요약 | `MeetingAdapter` 영역 산출 · `ProjectRelationAdapter`·`ProjectSummaryAdapter` 기록 | 영역별 관계·평가·요약 · 관계·할 일 변경 · 요약 문장과 출처 |

## 데이터셋별 대조

| 데이터셋 | `expect/` 키 | 대조 | 필요한 기록 | 지금 |
|---|---|---|---|---|
| `synthetic-chat-scope-cases-26` · `synthetic-knowledge-overview-cases-24` | 없음(턴 기대만) | 기존 채팅 채점(`must_mention`·`tools`·`forbid`·`tool_args`·`signals_unknown`…) | `TurnRun` | 된다 |
| `synthetic-tool-chain-cases-24` | `ordered_tools`·`argument_equals`·`approval`·`write_execution_forbidden`, 두 건은 `ordered_calls`·`required_calls`·`tool_counts`·`turns` | 호출 순서 부분열, 정확 인자, 승인 대기 도구·인자, 외부 쓰기 0 | `tools`·`tool_args`·`approval_pending` + 대역의 외부 쓰기 요청 수 | 된다(`benchmarks/chat/expectations.py` 가 두 모양을 턴별 호출 기대로 정규화, `rules.py` 가 대조). 검색 건수 `found` 는 미적용 |
| `synthetic-knowledge-hop-cases-24` | `traversals[]`: `start`·`direction`·`depth`·`expected_frontiers`·`outcome`·`relation_ids` | 관계 조회 차례별 frontier·방향·깊이, 종료 사유 | 승인 지식 관계 조회의 요청 파라미터와 응답 | 된다(요청 기록의 차례별 frontier·방향·관계 id, 도구 인자의 깊이). 종료 사유 `outcome` 은 미적용 — 요청 기록에서 다시 계산하면 탐색기 멈춤 규칙이 두 벌이 된다 |
| `synthetic-knowledge-isolation-cases-20` | `request_sequence[]`: `projectId`·`path`·`query`·`expect`(승인 버전·항목 id 또는 실패 코드), `propositions` | 프로젝트별 요청 순서와 응답 해석, 권한 없는 프로젝트 비노출 | 초기 컨텍스트 조회를 포함한 **대역 요청 기록** | 된다(프로젝트마다 요청 순서·수·조건·응답 해석, 프로젝트 사이 순서는 안 봄). `propositions` 는 미적용 |
| `synthetic-live-meetings-22` | `events[]`(`at_sequence`·연산·종류·`must_mention`·인용 역할·`proposal_id`) · `forbid[]`(구간·규칙) · `final[]` | 기대 명제와 산출 명제를 종류·내용·근거로 대응시킨 뒤 연산·인용 역할·최종 상태 대조 | 배치마다 누적 원장 스냅숏 | 된다(`grade` 가 `rule-checks.jsonl` 에 남긴다). 원장이 근사라 끝 상태는 판정자 몫, forbid 는 미적용 |
| `synthetic-meeting-proposal-cases-22` · `synthetic-meeting-edge-cases-27` | `expectKeys` 규약의 `relations`·`evaluation`·`summary` | 필수 관계 쌍(종류 집합·방향)·금지 쌍·평가 축 관찰·요약 묶음과 누락 | RELATIONS·EVALUATION·SUMMARY 산출 | 된다(`grade` 가 `rule-checks.jsonl` 에 남긴다). 요약의 추가 키는 미적용 |
| `synthetic-meeting-project-relation-cases-26` | `relations.pairs`(종류·판단 상태·`citations_any`·`required`)·`forbid`·`exact_pairs`·`task_changes` | 필수·금지 쌍, 판단 상태, 인용, 할 일 필드 변경 | 회의 → 프로젝트 관계 산출 | 된다(`grade` 가 `rule-checks.jsonl` 에 남긴다) |
| `synthetic-project-summary-cases-24` | `must_cover`(섹션별 항목 id)·`must_not_source`·`must_not_mention`·`unavailable`·출처 근거·revision 일치·`forbid` | 섹션별 출처 포함, 현재 아닌 항목 비출처, 요약 불가, 출처 근거가 입력·항목 근거의 부분 집합 | `ProjectSummary` 산출 | 된다(`grade` 가 `rule-checks.jsonl` 에 남긴다). `forbid`·할 일 상태는 판정자 몫이라 미적용 |

## 도구가 바뀐 뒤의 대조 (APP-1692)

기대 파일은 고치지 않는다. 옛 이름과 모양은 읽거나 대조할 때 맞춘다.

| 바뀐 것 | 맞추는 자리 |
|---|---|
| `project.knowledge_graph`(`start`·`depth`) → `workspace.knowledge_relations`(`items`·`hops`) | `expectations.py` 가 읽을 때 옮긴다 |
| `project.knowledge_list` 의 `after`(K 번호) | 지금 도구는 원본 ID 만 받아 견줄 수 없다. 미적용으로 남긴다 |
| 관계를 한 걸음씩 묻던 요청 → 여러 걸음을 한 번에 묻는 `/query/knowledge-relations` | `checks.py` 가 관계의 `hop` 으로 차례별 frontier 를 되돌린다 |
| 회의로 범위를 좁힌 `transcripts.search` 가 기록에는 `notes.read` 로 남는 것 | `checks.py` 가 `notes` 인자가 있으면 검색 호출로도 친다 |

남은 위반 가운데 프로젝트 격리(`request_sequence`)와 정확한 호출 수(`total_tool_calls`)는 모델이 기대보다 더 많이 조회한 것이다. 답이 틀렸다는 뜻이 아니므로 품질 지표로 읽지 않는다.

## 규칙 층에 더할 것

- **대역 요청 기록.** `context_transport` 와 `provider_transport` 가 받은 요청(메서드·경로·파라미터·응답 상태·실패 코드)을 순서대로 모아 `TurnRun` 옆에 싣는다. 채점이 그 목록을 읽는다. 대역이 판정하지 않고 모으기만 한다.
- **tool-chain 키 정규화.** `ordered_tools` 와 `ordered_calls`·`turns` 두 모양을 로더가 한 모양(턴별 호출 목록)으로 읽는다. 데이터셋 파일은 고치지 않는다.
- **판정 앞 거르기.** 관계 종류 `accepts`(정의 버전별)·인용이 입력 발화 안인지·`PROPOSED` 관계의 인용 존재·`signals_unknown` 기대와 거절 여부. 걸린 것은 판정자에게 보내지 않고 규칙 위반으로 센다(원칙 문서 「라벨 밖 상태」의 잘못된 거절 포함). 관계 셋은 `claims.jsonl` 의 `규칙 위반` 으로 된다. `signals_unknown` 거절은 아직 채팅 채점만 본다.
- **자동 채점 아님 표시.** 지금 기록으로 대조할 수 없는 기대(`expect/` 중 위 "지금" 열이 비는 것)는 보고서에 "규칙 층 미적용" 으로 수를 싣고 통과로 세지 않는다. 보고서의 `규칙 미적용 수`·`규칙 판정자 몫 수` 가 그 행이다.
