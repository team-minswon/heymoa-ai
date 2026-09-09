# agent 그래프

`infrastructure/agent/`가 조립하는 그래프 둘의 **위상과 상태 전이**다.
분석 요청이 접수부터 callback까지 도는 순서는 [analysis-sequence.md](analysis-sequence.md)가,
왜 이 구조를 골랐는지는 [APP-298 agent-design.md](../issues/APP-298-layer-restructure/agent-design.md)가 갖는다.
여기는 "지금 노드가 어떻게 이어져 있나"만 적는다.

## 둘이 왜 다른가

|  | 분석 | 채팅 |
|---|---|---|
| 위상 | 비순환 fan-out DAG | 순환 — 오케스트레이터 ↔ 갈래 |
| 계층 | 1단 (노드 = 모델 호출 1회) | 3단 (오케스트레이터 → handoff → provider 루프) |
| 상태 | `transcript` + `sections` | `messages` + provider 채널 여섯 |
| 지속성 | 없다 (`ainvoke` 한 번) | checkpointer, `thread_id = chat_id` |
| 반복 상한 | 섹션별 `retry` | `recursion_limit` · provider `max_steps` |
| 시간 상한 | 섹션별 `asyncio.timeout` | 없다 (승인 대기만 timeout) |
| 사람 개입 | 없다 | `interrupt` + `Command(resume)` |
| 실패 | **부분 성공 없음** — 전량 실패 | 도구 하나 실패해도 턴은 계속 |
| 병렬 | 섹션 간 (그래프 레벨) | 도구 호출 간 (오케스트레이터만) |

분석은 입력이 통째로 주어지고 답이 정해진 모양이라 DAG로 충분하다. 채팅은 무엇을 몇 번
부를지를 모델이 정하므로 순환이고, 순환이면 상한과 checkpoint가 따라온다.

---

# 채팅 그래프

## 최상위 — 오케스트레이터와 갈래

```mermaid
flowchart TD
    START(["START"]) --> ORCH

    ORCH["<b>orchestrate</b><br/>라우터이자 최종 답을 쓰는 자리<br/>parallel_tool_calls=True"]

    ORCH -->|"tool_calls 없음 = 그게 답"| END(["END"])
    ORCH -->|"임자가 direct 하나"| DT["<b>direct_tools</b><br/>ToolNode · 서브그래프 없음"]
    ORCH -->|"임자가 linear 하나<br/>+ 인자 valid"| HL[["<b>handoff_linear</b>"]]
    ORCH -->|"임자가 github 하나<br/>+ 인자 valid"| HG[["<b>handoff_github</b>"]]
    ORCH -->|"임자 없음 · 인자 오류<br/>· 갈래가 섞임"| REF["<b>refusal</b>"]

    DT --> ORCH
    HL --> ORCH
    HG --> ORCH
    REF --> ORCH
```

**갈래는 전부 오케스트레이터로 돌아온다.** 갈래가 END를 정하지 않는 이유는 최종 답을 쓰는
자리가 하나여야 해서다. 그리고 `routing.py`에는 **갈래 이름이 하나도 없다** — 판정은 각
`Branch`의 `claims(call)`가 갖고 라우터는 "임자가 하나인가"만 묻는다. 갈래를 늘릴 때
고치는 곳이 `builder._branches`의 한 줄인 것이 이 구조의 값이다.

라우팅 규칙은 셋이다.

| 마지막 AIMessage | 다음 |
|---|---|
| `tool_calls`가 없다 | `END` |
| 호출 전부의 임자가 **한 갈래** | 그 갈래 |
| 임자가 없거나 둘 이상 | `refusal` |

**섞인 호출을 쪼개서 보내지 않는다.** 한 갈래가 답하지 않은 `tool_call`이 이력에 남으면
다음 모델 호출이 `400`으로 죽는다. 이 제약 하나가 라우팅과 `collect`의 leftover 처리,
`history.fold`의 `ABORTED` 채우기까지 세 곳을 지배한다.

`refusal`은 아무것도 claim하지 않는 마지막 그물이고, 거절할 때 **부를 수 있는 이름 목록을
같이 준다** — 이름이 틀렸다고만 알리면 모델이 다음 턴에 또 지어낸다.

## handoff 서브그래프

```mermaid
flowchart LR
    S(["START"]) --> P["<b>prep</b><br/>provider_messages 전량 삭제 후<br/>HumanMessage(task) 하나만<br/>approvals · summary · steps 초기화"]
    P --> PR[["<b>provider 루프</b>"]]
    PR --> C["<b>collect</b><br/>summary → ToolMessage(tool_call_id)<br/>나머지 호출엔 ONE_AT_A_TIME 거절"]
    C --> E(["END"])
```

`prep`이 **이력 격리의 발생 지점**이다. provider는 부모 대화를 못 보고 `task` 문자열
하나만 본다. 근거는 [agent-design.md의 "provider에는 이력을 물려주지 않는다"](../issues/APP-298-layer-restructure/agent-design.md)에 있다.

## provider 루프 — 탈출 지점이 넷

```mermaid
stateDiagram-v2
    [*] --> model

    state "model — intent가 도구 범위를 좁힌다<br/>parallel_tool_calls=False · steps++" as model
    state "approval — interrupt 말고 아무것도 없다" as approval
    state "tools — 허용 판정과 실행이 한 자리" as tools

    model --> finish: tool_calls 없음
    model --> stop: 같은 도구를 같은 인자로 재호출
    model --> approval: 쓰기 도구 포함
    model --> tools: 읽기만

    approval --> tools

    tools --> stop: 연속 실패 ≥ max_failures
    tools --> stop: steps ≥ max_steps
    tools --> model: 계속

    finish --> [*]: summary = 마지막 말
    stop --> [*]: summary = 사유 + 이미 실행된 것
```

**탈출 사유를 상태에 안 얹는다.** 라우팅과 `stop`이 `provider_messages` 하나만 보고 같은
함수(`exits`)를 다시 부른다. 상태에 넣으면 라우팅과 사유가 갈릴 수 있고, 갈리면 "왜
멈췄나"가 거짓이 된다.

`stop`이 사유와 함께 **이미 실행된 것**을 반드시 같이 올린다. 이슈를 만든 뒤 중단한 턴이
오케스트레이터에게 "아무 일도 없었다"로 보이면 사용자가 같은 요청을 다시 한다.

`approval`에 `interrupt` 말고 아무것도 두지 않는 것은 재개 안전성이다 — 재개하면 이 노드가
처음부터 다시 돈다. 노드를 셋으로 가른 이유가 그것이다.

## 실행 직전 판정

`tools` 노드가 허용 판정과 실행을 한 자리에 둔다. 갈라 두면 바인딩에 없던 이름이 실행에
닿는 길이 생기고, 그게 승인 게이트 우회다.

```mermaid
flowchart LR
    A["tool_call"] --> B{"이 intent에<br/>있나"}
    B -->|X| R1["error"]
    B -->|O| C{"연동됐나"}
    C -->|X| R1
    C -->|O| D{"쓰기면<br/>승인됐나"}
    D -->|X| R2["rejection 프롬프트<br/><b>status=success</b>"]
    D -->|O| E{"provider guard"}
    E -->|차단| R3["error"]
    E -->|통과| F["실행"]
```

거절이 `status="success"`인 것이 의도다. 거절을 실패로 세면 사용자가 막은 작업을 provider가
설명할 기회 없이 `max_failures`에 걸려 끊긴다.

거절 문구는 코드가 아니라 프롬프트(`chat/rejection`)다. 모델이 거절을 무시하고 같은 호출을
다시 시도할 때 고칠 자리가 배포가 아니라 Langfuse여야 한다.

## 턴 세션 — 그래프 바깥

`ChatMessageService`가 승인마다 스트림을 다시 연다. 계측 수명은 `stream()` 조각이 아니라
세션 전체다 — 사용자가 기다린 시간은 조각들의 합이 아니다.

```mermaid
stateDiagram-v2
    [*] --> 락획득: POST /agent-chats/{chatId}/messages
    락획득 --> TurnStarted

    state 스트리밍 {
        [*] --> astream: stream_mode=[messages, updates] · subgraphs=True
        astream --> TextDelta: orchestrate 노드의 청크
        astream --> ToolStarted: handoff_*는 건너뛴다
        astream --> ToolFinished: 시작을 낸 호출만
    }

    TurnStarted --> 스트리밍
    스트리밍 --> conclude: 그래프 정지

    conclude --> ApprovalRequested: snapshot.interrupts 있음
    conclude --> TurnFinished: turn_content 있음
    conclude --> TurnFailed: turn_content 공백

    ApprovalRequested --> 승인대기
    승인대기 --> ApprovalResolved: POST .../approvals/{id}
    승인대기 --> ApprovalResolved: timeout → REJECTED (오류 아니다)
    ApprovalResolved --> 스트리밍: Command(resume=decision)

    TurnFinished --> [*]
    TurnFailed --> [*]
```

`interrupt`가 provider 서브그래프 안에서 났는데도 최상위 snapshot에 보인다. 그래서
`session.py`가 서브그래프 구조를 몰라도 승인을 집어낸다.

`GraphEvents`도 **노드 이름을 모른다.** `NodeRoles`로 역할만 받는다.

| 역할 | 노드 | 처리 |
|---|---|---|
| `answers` | `orchestrate` | 청크를 즉시 `TextDelta`로 흘린다 |
| `narrates` | provider `model` | **버퍼링**했다가 도구 호출이 확정될 때만 흘린다 |

provider의 마지막 답은 오케스트레이터가 다시 쓰므로, 그냥 흘리면 같은 말이 두 번 나간다.

## profile이 그래프를 고른다

profile당 그래프 하나이고 첫 턴에 컴파일한다. 지금은 profile 이 하나다 — 범위(붙인 회의록·선택
프로젝트)는 지시가 아니라 리트리버가 가른다.

| profile | `when` | context | 직결 도구 | providers |
|---|---|---|---|---|
| `chat` | `{}` | `corrective` (범위 회의록 → 선택 프로젝트 → 노트 목록 → 승인 항목 색인, 근거가 질문에 모자라면 검색을 미리 돌림) | `notes.read` · `transcripts.search` · `project.knowledge` | linear · github |

리트리버는 근거를 **섹션**으로 내고(`scope`·`projects`·`notes`·`knowledge`·`searched`), 프롬프트가
`{{scope}}` 같은 슬롯으로 자리를 정한다(`llm/template.py`). 회의록·프로젝트·승인 항목은 id 가
아니라 대화 번호표(`N3`·`P1`·`K7`, `ChatReferences`, checkpoint state 에 남는다)로 보이고 도구가 번호를 id 로 되돌린다.

`Binding.visible()`이 **연동 안 된 provider의 handoff를 아예 안 보여준다.** 없는 것을 부르고
실패하는 것보다 낫고, 연동은 대화 중에 안 바뀌므로 프롬프트 캐시는 대화 단위로 유지된다.

값은 [`profiles.yml`](../../src/heymoa/infrastructure/config/profiles.yml)이 갖는다. 여기 옮겨 적지 않는다.

---

# 분석 그래프

## 위상

`sections.yml`의 블록 하나가 노드 하나다. `depends_on`이 비면 START에 달고, 비어 있는 것이
기본이다. **누구의 의존도 아닌 노드(잎)만 END로 잇는다.**

```mermaid
flowchart TD
    START(["START"]) --> OV["generate-overview"]
    START --> AI["generate-action-items"]
    START --> DC["generate-decisions"]
    OV --> END(["END"])
    AI --> END
    DC --> END
```

`depends_on`을 한 줄 적는 순간 위상이 체인이 되고 전체 시간이 "가장 느린 것 하나"에서
"사슬의 합"이 된다. 사용자는 분석이 끝날 때까지 아무것도 못 보니 그 차이가 크다.

노드 이름이 상태 키(`overview`)와 다른 것은 관측 도구에서 무엇을 하는 단계인지 읽히게
동사를 앞에 두기 때문이다.

## 섹션 노드 하나

노드 하나가 곧 모델 호출 하나다. 재시도와 타임아웃이 섹션마다 독립이다.

```mermaid
stateDiagram-v2
    [*] --> 시도: RetryPolicy 진입 · max_attempts = retry + 1

    시도 --> 프롬프트: attempt++ (2회차부터 WARN)
    프롬프트 --> 모델: asyncio.timeout(timeout_seconds)

    모델 --> 사용량기록: 응답
    모델 --> 분류: 예외

    사용량기록 --> 파싱: 던지기 전에 먼저 센다<br/>응답이 어떻든 부른 값은 치렀다
    파싱 --> 분류: parsed 없음 → OutputParserException
    파싱 --> 근거복원: parsed OK

    근거복원 --> 완료: 줄 번호 → segment_id<br/>unknown · duplicated · overflowed 따로 센다
    완료 --> [*]: sections[key] = items · mark_output()

    분류 --> 시도: worth_retrying · backoff 2.0 + jitter
    분류 --> 전체실패: 아니면 위로
    전체실패 --> [*]
```

타임아웃을 `add_node(timeout=)`이 아니라 노드 **안에** 거는 이유는, 그쪽은 예외를 노드 밖에서
올려서 원인을 분류할 자리에 우리가 없기 때문이다. 안에서 걸면 `retry_policy`가 보고
재시도하고, 끝까지 실패하면 분류된 채로 올라간다.

재시도 판정은 `analysis/timeouts.py`가 갖고 **원인 사슬을 따라간다.** 단
`raise ... from None`으로 끊은 사슬은 안 따라간다 — 끊은 쪽이 "이건 저것과 무관하다"고 말한
것이라, 그걸 세면 400이 429의 사슬을 타고 재시도된다.

무엇이 재시도 대상인지는 [analysis-sequence.md의 "실패"](analysis-sequence.md)에 있다.

## 예산은 어디 있나

값은 [`sections.yml`](../../src/heymoa/infrastructure/config/sections.yml)이 갖는다. 섹션이
자기 값으로 기본을 덮을 수 있고, **어느 섹션이 흔들리는지는 Langfuse가 알려준다.** 그때 그
섹션 블록만 올리지 전체를 올리지 않는다.

---

# 빈 곳

지금 없는 것과, 없어도 되는 이유 또는 채울 신호다.

| 빈 곳 | 지금 | 채울 신호 |
|---|---|---|
| **오케스트레이터 레벨의 반복 탈출** | provider 루프에는 `exits.is_repeating`이 있고 직결 도구에는 지문 중복 판정이 있다. **handoff 반복은 아무것도 안 막는다** — 같은 `(provider, intent, task)`를 반복 호출하면 `recursion_limit`까지 provider 루프가 매번 새로 돈다 (`prep`이 이력을 비우므로 모델은 반복을 모른다) | 턴당 handoff 호출 수가 계측에서 튀면 |
| **전사 블록의 예산** | `history.fold_history`는 `messages`만 접는다. retriever가 붙이는 컨텍스트 블록에는 상한이 없다 | 긴 회의에서 컨텍스트 초과가 나기 시작하면 |
| **`output_schema`** | 두 그래프 다 안 건다. 분석은 전사가, 채팅은 이력 전체가 매번 그래프 출력과 trace에 실린다 | 관측 비용이나 trace 크기가 문제되면 |
| **도달 불가 갈래** | `note` profile은 직결 도구가 없어 `direct_tools` 갈래가 claim할 이름이 0개다. 노드는 그래프에 남는다 | 무해하다. 그래프 그림에 죽은 노드가 보이는 것이 걸리면 |
| **다중 승인** | `session._conclude_turn`이 `snapshot.interrupts[0]` 하나만 낸다. provider가 `parallel_tool_calls=False`라 쓰기 호출이 한 번에 하나여서 지금은 맞는다 | provider에서 병렬 호출을 켜면 **먼저 깨진다** |

`recursion_limit`은 **super-step 수**이고 갈래 왕복 수가 아니다. 왕복 하나가
`orchestrate → 갈래 → orchestrate`라 super-step 둘을 쓴다. `orchestrator_steps: 50`은
왕복 50회가 아니라 약 25회다.

## 효율과 아직 어긋난 자리 (채팅)

흐름을 한 번 더 따라가며(2026-09-03) 본 것이다. 동작을 바꾸지 않았다.

- **승인 한 번에 스트림 둘.** 한 turn 이 HTTP 스트림 둘, `measure` span 둘, `GraphEvents` 둘로
  갈린다. 재개가 checkpoint 의 interrupt 에서 기대값을 심어야 맞아떨어진다(`_expect_pending_result`).
- **`transcript_embeddings` 는 아무도 안 읽는다.** 검색은 전부 `transcript_units` 다. 삭제는
  APP-514 후속이고 마이그레이션 `0007` docstring 은 아직 살아 있다고 적혀 있다.
- **도구 이름이 셋.** 계약 `transcripts.search`, 모델 `transcripts_search`, 번들 이름.
  `ToolCatalog.contract_name/model_name` 으로만 이어진다.
- `LangGraphAgentRunner._turn_refs`·`_awaiting_since` 는 프로세스 메모리라 승인 대기 중 배포가
  참조와 대기 지표를 잃는다(코드에 `ponytail:` 표시).

## 이름 규칙 적용 결과 (채팅, APP-545)

세 lane 이 같은 규칙(동사+목적어, 읽기는 `load_`·`read_`·`find_`, 판정은 `is_`·`has_`,
변환은 `to_`·`from_`·`parse_`, 조립은 `build_`)을 쓴다. 채팅 lane 에서 바꾼 것은 아래다.

| 어디 | 옛 이름 | 새 이름 |
|---|---|---|
| `orchestrator/__init__.py` | `build` | `build_orchestrator_graph` |
| `providers/__init__.py` · `loop.py` | `build` · `build_loop` | `build_provider_graph` · `build_provider_loop` |
| `branches/{refusal,direct_tools,handoff}` | `branch` · `_node` · `_build` · `wrap` | `build_branch` · `_build_refusal_node` · `_build_tool_node` · `_build_handoff_graph` · `execute_once` |
| `orchestrator/branch.py` | `Branch.claims` | `Branch.claims_call` |
| `branches/handoff/{tool,collect}.py` | `valid` · `task_of` · `collect` · `_leftovers` | `is_valid_call` · `to_intent_task` · `collect_summary` · `_refuse_leftovers` |
| `providers/{guard,github,linear}.py` | `succeeded` · `guard` | `has_succeeded` · `guard_call` |
| `providers/exits.py` | `repeats` · `reason` · `executed` · `_of` | `is_repeating` · `stop_reason` · `executed_note` · `_fingerprint_of` |
| `providers/nodes/summary.py` | `finish` · `build_stop` | `summarize_finish` · `build_stop_node` |
| `session.py` | `_counted` · `_conclude` · `_refs` · `_payload` · `_config` · `approval_of` | `_record_event` · `_conclude_turn` · `_note_refs` · `_build_payload` · `_build_config` · `to_approval_request` |
| `stream/events.py` | `expect` · `translate` · `messages` · `updates` · `_flush` | `expect_result` · `translate_event` · `from_messages` · `from_updates` · `_flush_narration` |
| `context/history.py` | `fold` · `_answered` · `_missing` · `_demote` · `_summarize` · `_boundaries` · `_size` · `_one_line` | `fold_history` · `_with_missing_answers` · `_missing_answers` · `_demote_old_results` · `_fold_to_budget` · `_cut_points` · `_text_size` · `_demoted_line` |
| `context/retrievers/` | `for_kind` · `Retriever.block` | `build_retriever` · `Retriever.build_sections` |
| `chatbot/text.py` | 파일 `text.py` · `text_of` | 파일 `visible_text.py` · `to_visible_text` |
| `chatbot/tool_output.py` | `normalize` · `refuse` | `normalize_output` · `refuse_call` |
| `tools/result.py` | `ToolResult.of` · `success` · `failure` | `ToolResult.from_artifact` · `succeeded_with` · `failed_with` |
| `tools/catalog.py` | `build` · `build_all` · `summarize` · `clamp` | `build_tools` · `build_all_tools` · `summarize_call` · `clamp_result` |
| `tools/{notes,transcripts,github,linear}` | `specs` | `tool_specs` |
| `tools/spec.py` | `one_line` | `to_one_line` |
| `application/policies/chat.py` | `select` · `connected` | `select_profile` · `connected_providers` |
| `application/services/chat_message.py` | `resolve` | `resolve_approval` |
| `presentation/sse.py` · `handlers.py` | `frames` · `_Source.next` · `_describe` · `_body` | `to_frames` · `next_event` · `_describe_errors` · `_error_response` |

`stream/events.py` 는 둘로 갈랐다. 스트림을 가리는 일(`events.py`)과 사람이 읽을 도구
카드 문구(`tool_cards.py`)는 바뀌는 이유가 다르다.

## 안 바꾼 것

| 무엇 | 왜 |
|---|---|
| LangGraph 노드 키(`"model"`·`"collect"`·`"orchestrate"`), SSE 이벤트 이름·필드, 지표 이름, 설정 키, 도구 이름 문자열 | 바깥과 묶인 이름이다. 코드 어휘가 바뀌어도 안 따라간다 |
| `state.py` · `providers/loop.py` 파일 이름 | 실시간 lane 도 `live/state.py` 로 두고 있고, `loop.py` 는 "탈출 지점이 있는 루프"라는 역할 명사다 |
| `session.py`(코드 146줄) · `tools/linear/issues.py`(코드 147줄) | 둘 다 쪼개는 선(250줄) 아래다. `issues.py` 의 251 행은 대부분 모델에게 보이는 docstring 이다 |
| `stream/tool_cards.py` 의 `SUMMARY_CHARS`, `linear/options.py` 의 `SECTION_CHARS` | 배포마다 바꿀 값이 아니라 우리가 정한 관례다. 출처는 상수 옆 docstring 이 갖는다 |
| `exits`·`history` 의 판정 | `AnyMessage` 를 받아 판정해서 프레임워크 없이는 참이 아니다. domain 으로 못 올린다 |
