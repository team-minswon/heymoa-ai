# APP-764 구현 계획 — 현재 코드 대조 (`9acf2c5c` 기준)

설치된 langgraph 1.2.9 · langgraph-prebuilt 1.1.0 · langgraph-checkpoint 4.1.1 · checkpoint-postgres 3.1.0 · langchain-core 1.5.0.
LangGraph 동작은 `.venv/lib/python3.12/site-packages/` 소스로 확인했다.

## 설계가 기대는 사실

| 사실 | 근거 |
|---|---|
| `messages` 스트림은 토큰 조각마다 `AIMessageChunk` 를 내고, 호출이 끝나면 완성 `AIMessage` 가 한 번 더 온다(중복 제거). `[N3]` 가 `[N` / `3]` 로 갈릴 수 있다 | `langgraph/pregel/_messages.py:151-179` |
| `events.py` 는 `AIMessageChunk` 만 흘리고 완성 `AIMessage` 는 버린다. 노드의 `updates` 는 그 노드 조각이 다 나온 뒤 온다 | `stream/events.py:60-74`, `84-95` |
| `ToolNode` 의 `awrap_tool_call` 은 등록되지 않은 이름의 호출도 `request.tool is None` 으로 받는다. 래퍼가 그 자리에서 답할 수 있다 | `langgraph/prebuilt/tool_node.py:1177-1207`, `942-947` |
| checkpoint 재개 때 그래프에 없는 노드를 가리키는 PULL 태스크는 조용히 버려진다 | `langgraph/pregel/_algo.py:597-601`, `977-979` |
| 엄격 serde 는 허용 목록 밖 타입을 원래 값(dict·문자열)으로 되돌린다 | `langgraph/checkpoint/serde/jsonplus.py:559-609`, `persistence/checkpoints.py:15-19` |
| postgres saver 는 값이 바뀐 채널마다 값 전체를 blob 하나로 쓴다. `messages` 는 슈퍼스텝마다 목록 전체다 | `langgraph/checkpoint/postgres/base.py:479-502`, `aio.py:282` |
| 승인 지식은 왕복마다 프로젝트당 HTTP 2번. 보정 리트리버는 근거 부족으로 판정될 때마다 검색과 `read_notes` 갱신도 되풀이한다 | `orchestrator/model.py:50-53`, `retrievers/scoped.py:124-157`, `retrievers/corrective.py:39-44` |
| `TurnFinished.content` 는 흘린 델타를 이은 전문이라는 불변식이 있고 server 가 히스토리로 저장한다 | `application/dto/turn_events.py:124-130` |
| 벤치마크 `answer` 는 `TextDelta` 를 이어 만든다. G 뒤에는 표식이 빠진다 | `benchmarks/chat/run.py:229-241` |

## G. 인용 표식과 그림자 관문

- 표식: 문장 끝 `[N3]`, `[N3, K7]`. `OrdinalTable._parse` 가 이미 `[N3]` 를 받는다(`application/identifiers/ordinals.py:82`). 접두사 N·P·K·R·E 가 `ChatReferences` 와 맞는다. 정규식 `\s*\[[NPKRE]\d+(?:\s*,\s*[NPKRE]\d+)*\]`, 앞 공백까지 걷는다
- 새 `infrastructure/agent/chatbot/citation_marks.py`(약 60줄): `strip_marks`, `MarkStripper.feed/flush`(표식이 될 수 있는 꼬리만 붙듦, 상한 32자, `[` 뒤 접두사가 아니면 바로 흘림), `claims_of`(줄마다 표식 목록, `chat_statements` 와 같은 줄 규칙)
- `stream/events.py`: `GraphEvents` 에 `MarkStripper`, `from_messages` 가 `feed`, answers 노드 `AIMessage` 에서 `flush`. `GraphEvents` 는 세션마다 새로 만든다(`runner.py:134`)
- `orchestrator/model.py:77`: `TURN_CONTENT` 는 걷어낸 본문, `MESSAGES` 는 표식 있는 전문
- 새 `application/services/chat_citations.py`(약 35줄): `check_citations(claims, references) -> CitationCheck(claims, uncited, unknown)`. `ChatReferences.resolves(label)`. plan 의 `reading/` 폴더는 파일 하나짜리가 되므로 S2 에서 둘째 파일이 생길 때 옮긴다
- `session.py:_conclude_turn`: 승인으로 멈추지 않았을 때 이번 턴 `AIMessage` 들의 전문으로 관문을 돌리고 `metrics.record_citations` (int 만 받음). `report.py` 로그 줄과 `_scores` 의 `uncited_ratio`(claims>0 일 때만)
- 벤치마크: `benchmarks/chat/run.py` 가 `InMemorySaver.aget_tuple` 로 표식 있는 전문을 `TurnRun.cited_answer` 에 싣는다
- 프롬프트: `chat/scoped:15` 가 "번호가 아니라 제목으로" 라서 표식 규칙 한 줄이 G 와 같이 들어가야 관문이 무엇이든 잰다

| 자리 | 내용 |
|---|---|
| 스트림 `TextDelta` | 걷어낸 본문 |
| `TURN_CONTENT` → `TurnFinished.content` → server 히스토리 | 걷어낸 본문(스트림과 한꺼번에 걷기의 결과가 같아 불변식 유지) |
| `MESSAGES`(checkpoint) | 표식 있는 전문. 다음 턴 모델이 같은 형식을 이어 씀. `REFERENCES` 가 대화 단위라 번호가 같은 근거를 가리킴 |
| 계측 · trace | 관문 수 셋 |

테스트: 모든 두 조각 분할과 한 글자 분할에서 `join(feed)+flush == strip_marks`, 닫히지 않은 `[N3`, 마크다운 `[링크](url)`, `[N` 뒤 한글, 공백 조각, 여러 줄. 관문: `[N99]`, `[X1]`(표식 아님), claims=0. 통합: 스트림·`message_end.content` 에 `[N` 없음, checkpoint 에는 있음. 크기 src 약 150줄, 테스트 약 150줄.

## S1. 작은 구조 개선

- **(a) 턴 맥락 한 번**: `AgentContext.sections: dict[str, str]`(`executed_tools` 와 같은 패턴), `model.py` 가 비었을 때만 `build_sections`. 승인 재개는 조각마다 새 `AgentContext`(`runner.py:98`)라 저절로 한 번 다시 조립. 한계: 첫 조립에서 못 읽은 승인 지식은 그 턴에 다시 읽지 않음(docstring). src +8, 테스트 약 60
- **(b) 섞인 호출**: 거절 갈래에는 도구가 없으므로 `direct_tools` 의 `ToolNode` 래퍼가 맡는다. `Branch.answers_leftovers`(direct_tools 만 True), `routing.py:20-25` 가 한 갈래가 전부를 맡지 않았고 `answers_leftovers` 갈래가 있으면 그리로. `direct_tools.py:67` 에서 `request.tool is None` 이면 지문 예약 전에 error 로 답하고 거절은 메시지당 한 번 센다. 핸드오프 둘·지어낸 이름만은 그대로 거절 갈래. ADR `2026-08-06-parallel-direct-tool-calls.md` 갱신. src 약 15, 테스트 약 80
- **(c) 낱말 겹침 삭제**: `corrective.py`, `context_sufficiency.py`, 그 테스트, `test_retrievers.py` 보정 테스트 셋, `retrievers/__init__.py`, `base.SEARCHED`, `chat.py` 의 `ContextKind.CORRECTIVE`·`ContextCorrection`·`TurnLimits.correction`, `profiles.yml` correction 블록과 `context: scoped`, `tests/factories/policies.py` 와 `CORRECTION` 쓰는 테스트 셋, `docs/design/agent-graphs.md:179`. `{{searched}}` 슬롯은 P 까지 남김. 동결 manifest 때문에 검증 grep 은 `src tests` 로. **제품 동작이 바뀌므로 효과를 따로 잰다.** 약 −250줄
- **(d) 세션 예외 경계**: `on_error` 는 삼키는 데코레이터라 못 쓴다. `session.py:83-105` 의 except 셋을 `_report_failure` 하나로(로그 문구는 유지, `GraphRecursionError` 줄에 `turn_id` 추가). `isinstance(response, AIMessage)` 는 오케스트레이터(`model.py:69-70`)와 provider(`providers/nodes/model.py:52-53`, 테스트 `test_provider_model_node.py:84-87`) 둘에 있다
- **(e) `REFERENCES` 통째 쓰기**: `messages` blob 에 비해 무시할 만하다. 하지 않는다

## P. 거절 본문 배선

`builder.py` 에 `REFUSAL_PROMPT = "chat/refusal"`, `refusal.build_branch(known, _prompt_text(...))`. S1b 뒤에는 `direct_tools` 에도 같은 본문. `refusal.py` 는 async 노드, 도구 목록은 코드가 뒤에 붙인다(`.format` 금지). `handoff/collect.py:18` 의 `ONE_AT_A_TIME` 과 합칠 수 있다. `prompts.yml` 에 `chat/refusal`, `test_policies.py:13` 의 `CODE_PROMPTS`, `test_chat_tools_loop.py:25,288` 의 `REFUSED` import, `test_refusal_branch.py` async.

## S2. 뒤쪽 구조 후보

스위치 `ProfileSpec.execution: legacy|modes`. **옛 checkpoint 호환이 가장 큰 함정이다**: 재개 때 없는 노드 태스크는 조용히 버려져 승인 대기 대화가 `NO_ANSWER` 로 끝난다. 규칙: interrupt 가 날 수 있는 `handoff_<provider>` 노드는 두 모드에서 같은 `Branch` 객체를 쓴다. 켜기 전에 대기 승인을 비우거나 `pending_approval` 이 있는 thread 는 legacy 로 재개한다.

| 후보 | 최소 형태 | 직렬화 허용 목록 |
|---|---|---|
| 실행 모드 | 스위치와 builder 분기 하나 | 필요 없음 |
| 계획 도구 · FIXED_DAG | 병렬 호출이 이미 한 응답 여러 읽기를 한다. `tool_batches` 중앙값이 1을 넘을 때만. 읽기 전용 `plan_reads(steps)` + START→context→reads→answer | 필요 없음(list/dict) |
| DYNAMIC | 지금 루프가 곧 DYNAMIC | 없음 |
| 충분성 모델 | 첫 조립 뒤 작은 모델 판정 노드 하나, 과소 조회 수치가 근거일 때만 | `AgentContext` 에 둠 |
| 자리별 모델 | 이미 됨(`NodeSpec` 의 `model`·`effort`, `profiles.yml:36-83`) | 없음 |
| 근거 봉투(`ReadResult`) | `ToolResult` artifact 패턴(`tools/result.py:40-57`) | 더하지 않는다 |

## 병렬과 순서

`S1c ∥ S1b ∥ (S1a → G → S1d)` → P → M. 파일 충돌: G·S1a·S1d 가 `model.py`·`session.py`, S1b·P 가 `direct_tools.py`·`refusal.py`, G·P 가 `prompts.yml`.

## plan.md 와 코드가 어긋난 곳(반영함)

`reading/` 폴더 → `chat_citations.py` · 표식 규칙 한 줄은 G 에 · 벤치마크 전문 기록 · S1a 에 보정 리트리버 반복 · S1b 자리는 `direct_tools` 래퍼 · S1c 삭제 범위 · `on_error` 재사용 불가와 `isinstance` 두 자리 · P 의 테스트 배선 · `state.py` docstring 두 줄이 코드와 다름 · V3 기준선이 corrective 켜진 상태라 S1c 효과를 따로 재야 함.
