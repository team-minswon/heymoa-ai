# agent 그래프

`infrastructure/agent/`가 조립하는 그래프의 **위상과 상태 전이**다.
채팅 구조를 고른 이유는 [APP-298 agent-design.md](../issues/APP-298-layer-restructure/agent-design.md)가 갖는다.
여기는 "지금 노드가 어떻게 이어져 있나"만 적는다.

호출이 여럿이거나 병렬·분기·사람 대기가 있는 흐름은 그래프로 짜고, 호출 하나로 끝나는 것만 그래프
없이 둔다([ADR](../decisions/2026-10-01-dag-flows-use-langgraph.md)). 지금 그래프인 것은 다섯이다.

| 흐름 | 그래프 | 자리 |
|---|---|---|
| 채팅 | 순환. 무엇을 몇 번 부를지 모델이 정해 상한과 checkpoint가 따라온다 | `agent/chatbot/` · 아래 |
| 회의 뒤 분석 | 영역 셋을 의존만큼 함께 돌리고 서버 순서로 냄. checkpoint 없음 | `agent/analysis/meeting_graph.py` · 아래 |
| 회의 Summary 안건 경로 | 경계 → 해석(Send)·종합 → 나뉜 안건의 조각 결론 대조(Send) → 조립. 회의 그래프의 SUMMARY 노드 안에서 돈다 | `agent/analysis/agenda_graph.py` · 아래 |
| 실시간 분류 | 직선 4노드. 임베딩·색인·모델 세 호출이고 노드는 순수 함수를 부른다(APP-452) | `agent/live/graph.py` |
| 실시간 관계 | 도착 모으기 → 도착마다 판정(Send) → 이력 반영. 분류 cycle 밖에서 돈다(APP-775) | `agent/live/relations/graph.py` · [live-lane](live-lane.md#관계-흐름) |

프로젝트 개념 요약은 호출 하나라 그래프가 없다(`agent/analysis/project.py`).

---

# 회의 뒤 분석 그래프

```mermaid
flowchart LR
    S(["START"]) --> L
    S --> EV["<b>evaluation</b><br/>관계를 안 읽음"]
    subgraph L["relations_lane (요약이 관계 위에 설 때)"]
        R["<b>relations</b>"] --> SU["<b>summary</b><br/>관계 실패면 안 부름"]
    end
    L --> G["<b>gate</b><br/>관계 실패면 요약도 같은 사유"]
    EV --> G
    G --> E(["END"])
```

안건 경로에서 관계 해석을 끄면(`MEETING_SUMMARY_RELATIONS_ENABLED` 끔) 하위 그래프 없이 relations·
evaluation·summary 가 START 에서 함께 나가고, 관계가 실패하면 끝난 요약을 `gate` 가 버린다. 관계 → 요약을
하위 그래프로 묶은 것은 한 단계의 노드가 모두 끝나야 다음 단계가 서기 때문이다. 묶지 않으면 요약이 평가를 기다린다.

노드는 `MeetingGeneration` 의 영역 단계만 부른다. 한 판 기한·호출 실패는 그 단계 안에서 사유 코드로 바뀌어
노드 밖으로 예외가 나가지 않는다. 영역이 끝나면 노드가 stream writer 로 결과를 흘리고
(`stream_mode="custom"`, `subgraphs=True`), `LangGraphMeetingGeneration` 이 앞 영역이 다 나올 때까지 붙잡았다가
RELATIONS → EVALUATION → SUMMARY 순으로 내보낸다. 호출자가 보관하는 동안에도 도는 영역은 계속 돈다.

관계·평가는 같은 회의 입력을 지시 앞에 둬 앞부분 캐시를 나눈다(정책 `shared_input_first`, 끄면 지시가 앞. 품질·캐시 적중을 재기 전까지 기본 끔).
영역 노드 시간은 `heymoa.meeting_analysis.region.duration`(영역·사유), 호출별 토큰은
`heymoa.meeting_analysis.call.tokens`(영역·호출·종류: prefill·cache_read·cache_write·output)로 남는다.
안건 요약의 대체 비율은 `agenda_fallback` ÷ `agenda_unit`(단계별)이다. 대조 단계의 단위는 대조한 안건이고,
대조가 결론에서 뺀 앞 결론 수는 `agenda_changed_conclusion` 이다.
평가는 판마다 로그 한 줄(`회의 평가: run_id·rubric·prompt·축별 수·버린 것·unavailable`, 본문 없음)과
`heymoa.meeting_analysis.evaluation.observation`(축·루브릭 버전), `evaluation.dropped`(축·사유 코드
schema·reference·content), `evaluation.unavailable`(루브릭 버전)로 남는다. 루브릭을 끈 판은 `rubric=none` 이다.

---

# 회의 Summary 안건 그래프

```mermaid
flowchart LR
    S(["START"]) --> SEG["<b>segment</b><br/>안건 경계 호출 하나<br/>실패면 개수로 자름"]
    SEG -->|"처리 단위마다 Send"| R["<b>read</b><br/>안건 해석<br/>실패면 명제 나열"]
    SEG -->|"종합이 해석과 동시"| SY["<b>synthesize</b><br/>결정 종합<br/>후보 없으면 안 부름"]
    R --> G["<b>gather</b><br/>해석이 다 끝난 자리"]
    G -->|"결론이 두 조각 이상인 안건마다 Send"| RC["<b>reconcile</b><br/>조각 결론 대조<br/>실패면 그대로 합침"]
    G -->|"나뉜 안건이 없거나 끔"| ST["<b>settle</b><br/>대조가 다 끝난 자리"]
    RC --> ST
    ST ==>|"동시면 종합과 함께 기다림"| A["<b>assemble</b><br/>SummaryResult 조립"]
    ST -.->|"해석 뒤면"| SY
    SY --> A
    A --> E(["END"])
```

나뉜 안건(명제가 `max_unit_proposals` 를 넘어 처리 단위 여럿으로 해석된 안건)은 조각끼리 서로를 못 봐 같은 대상에
다른 결론을 낼 수 있다. 대조는 그 조각 결론을 한 호출로 맞대어, 바뀐 앞 결론을 결론에서 빼고 경위 문장을 그 조각
설명에 남긴다. 뒤 결론이 이긴다. 스위치는 `agenda_summary.reconcile_split_conclusions`(기본 켬).

해석·종합·대조는 run config `max_concurrency`(정책 `agenda_summary.max_concurrency`) 안에서 함께 돈다.
단위 실패·시간 초과(`unit_timeout_seconds`)는 노드 안에서 대체 결과와 사유로 바뀌어 다른 단위를 막지 않고,
바깥 취소는 그대로 올라간다. 모델 출력의 틀린 항목(범위 밖 경계·근거 번호, 근거가 빈 문장, 앞뒤가 뒤집힌 대조 짝)은
그 항목만 버리고 단계별 수를 센다(`agenda_dropped`). 남는 것이 없을 때만 단위가 대체된다. 노드 밖으로 나가는 예외는 조립이 불변식에 걸린 것뿐이고 영역 실패가 된다.

---

# 채팅 그래프

## 최상위 — 오케스트레이터와 갈래

```mermaid
flowchart TD
    START(["START"]) --> ORCH

    ORCH["<b>orchestrate</b><br/>라우터이자 최종 답을 쓰는 자리<br/>parallel_tool_calls=True"]

    ORCH -->|"tool_calls 없음 = 그게 답"| END(["END"])
    ORCH -->|"임자가 direct 하나<br/>· 섞였는데 direct 가 낌"| DT["<b>direct_tools</b><br/>ToolNode · 서브그래프 없음"]
    ORCH -->|"임자가 linear 하나<br/>+ 인자 valid"| HL[["<b>handoff_linear</b>"]]
    ORCH -->|"임자가 github 하나<br/>+ 인자 valid"| HG[["<b>handoff_github</b>"]]
    ORCH -->|"임자 없음 · 인자 오류<br/>· direct 없이 섞임"| REF["<b>refusal</b>"]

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
| 섞였고 그중에 `answers_leftovers` 갈래(`direct_tools`)의 호출이 있다 | 그 갈래. 읽기는 실행하고 나머지에는 거절 본문으로 `error` |
| 그 밖에 임자가 없거나 둘 이상 | `refusal` |

**섞인 호출을 쪼개서 보내지 않는다.** 한 갈래가 답하지 않은 `tool_call`이 이력에 남으면
다음 모델 호출이 `400`으로 죽는다. 이 제약 하나가 라우팅과 `collect`의 leftover 처리,
`history.fold`의 `ABORTED` 채우기까지 세 곳을 지배한다.

`refusal`은 아무것도 claim하지 않는 마지막 그물이고, 거절할 때 **부를 수 있는 이름 목록을
같이 준다** — 이름이 틀렸다고만 알리면 모델이 다음 턴에 또 지어낸다. 본문은 프롬프트
`chat/refusal` 이고 목록 줄은 코드가 뒤에 붙인다. `direct_tools` 가 섞인 호출에 답할 때도 같은 본문이다.

## handoff 서브그래프

```mermaid
flowchart LR
    S(["START"]) --> P["<b>prep</b><br/>provider_messages 전량 삭제 후<br/>칸을 이은 HumanMessage 하나만<br/>approvals · summary · steps 초기화"]
    P --> PR[["<b>provider 루프</b>"]]
    PR --> C["<b>collect</b><br/>summary를 evidence로 감싸<br/>ToolMessage(tool_call_id)<br/>나머지 호출엔 ONE_AT_A_TIME 거절"]
    C --> E(["END"])
```

`prep`이 **이력 격리의 발생 지점**이다. provider는 부모 대화를 못 보고 핸드오프 칸을 이은 글
하나만 본다. 칸은 `target`(대상)·`task`(할 일)·`expected`(기대 결과)·`background`(근거 요약)이고
`tool.to_intent_brief` 가 `## 대상` 처럼 제목을 단 정해진 순서로 잇는다. 근거 요약은 회의에서 옮긴 말이라
`<evidence name="background">` 로 감싼다. 옛 checkpoint 의 호출은 `task` 하나뿐이라 「할 일」 칸만 선다 —
`is_valid_call` 이 `intent` 와 `task` 만 요구하는 이유다. 근거는 [agent-design.md의 "provider에는 이력을 물려주지 않는다"](../issues/APP-298-layer-restructure/agent-design.md)에 있다.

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

거절 문구는 코드가 아니라 프롬프트(`providers/rejection`)다. 읽는 쪽이 provider 모델이라 `providers/` 아래 있다. 모델이 거절을 무시하고 같은 호출을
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

지연은 짝 검사가 잰다(`tests/e2e/pair/latency.py`). 벤치마크는 그래프를 프로세스 안에서 돌려 큐·스트림을 거친
지연을 못 본다. `message_start` 부터 첫 `token`·끝 프레임까지의 밀리초를 Valkey 스트림 항목 id 의 시각으로 재고,
`.cache/pair/chat-latency.jsonl`(`PAIR_LATENCY_FILE`)에 턴마다 한 줄 쌓는다. 측정이라 실패로 만들지 않는다.
짝의 모델은 가짜라 모델 시간은 빠지고 그래프·큐·스트림 몫만 보인다.

`GraphEvents`도 **노드 이름을 모른다.** 조립 루트(`builder.py`)가 역할별 노드 이름 집합(`answers`·`narrates`·`holds`)을 넘긴다.

| 역할 | 노드 | 처리 |
|---|---|---|
| `answers` | `orchestrate` | 청크를 즉시 `TextDelta`로 흘린다. 인용 표식은 걷는다(아래) |
| `narrates` | provider `model` | **버퍼링**했다가 도구 호출이 확정될 때만 흘린다 |
| `holds` | 고쳐 쓰기를 켠 `orchestrate` | 청크를 버리고 노드가 끝낸 답을 표식 걷어 한 번에 흘린다(아래). 이때 `answers` 는 비운다 |

provider의 마지막 답은 오케스트레이터가 다시 쓰므로, 그냥 흘리면 같은 말이 두 번 나간다.

오케스트레이터가 한 턴에 여러 번 답하면(handoff 앞 안내 → 돌아온 뒤 답) 앞 답이 공백으로 끝나지 않을 때
줄바꿈 하나를 끼운다(`visible_text.round_break`). 스트림과 `turn_content` 가 같은 함수를 불러 토큰을 이은 결과와
`message_end.content` 가 같고, 승인 뒤 재개 조각은 checkpoint 의 `turn_content` 끝을 번역기에 알려(`continue_answer`) 이어진다.

### 인용 표식

오케스트레이터는 근거에서 가져온 사실을 적은 줄 끝에 번호표를 `[N3]` 처럼 붙인다. 표식이 어디에 남는지가 요점이다.

| 자리 | 내용 |
|---|---|
| 스트림 `TextDelta` | 걷어낸 본문. 조각이 `[N` / `3]` 으로 갈려도 `MarkStripper` 가 표식이 될 수 있는 꼬리만 붙잡는다(상한 32자) |
| `turn_content` → `TurnFinished.content` → server 히스토리 | 걷어낸 본문. 스트림과 한꺼번에 걷기의 결과가 같아 불변식이 선다 |
| `messages`(checkpoint) | 표식 있는 전문. 번호표가 대화 단위라 다음 턴 모델이 같은 형식을 이어 쓴다 |
| 계측 | 그림자 관문(`chat_citations.check_citations`)의 `claims`·`uncited_claims`·`unknown_marks`, trace 점수 `uncited_ratio`. 막지 않는다 |

규칙은 `citation_marks.py` 가 갖는다. 표식 모양은 코드 블록 안에서도 걷는다 — 붙여 넣은 글의 `[N3]` 이 사라지는 것은 받아들인 손실이다.

### 고쳐 쓰기

`profiles.chat.repair.enabled` 를 켜면 오케스트레이터 노드가 도구를 안 부른 답에 관문을 돌려, 코드로
확정되는 실패(번호표에 없는 번호, `max_uncited_ratio` 를 주면 표식 없는 줄의 비율)면 같은 접두사 뒤에 처음 답과
`chat/repair` 안내를 붙여 **한 번** 더 부른다(`orchestrator/repair.py`). 고친 답도 실패면 그대로 내고,
시간 상한을 넘거나 호출이 실패하거나 고친 답이 도구를 부르면 처음 답을 낸다. 상태에는 낸 답 하나만 남는다.

토큰 계약(`token`)은 덧붙이기만 되고 교체 이벤트가 없어 흘린 답을 바꿀 수 없다. 그래서 켜면 스트림이
답을 `holds` 로 받아 노드가 끝날 때 흘리고, 첫 글자가 답 전체만큼 늦는 것이 켜는 값이다. 배포는 끄고 실험이
`chat.profiles.chat.repair.enabled: true` 로 켠다. 계측은 `repairs`·`repairs_passed`·`repair_ms`·
`repair_prefill_tokens`·`repair_output_tokens`, trace 점수 `repairs`·`repairs_passed`·`repair_seconds` 이다.

## profile이 그래프를 고른다

profile당 그래프 하나이고 첫 턴에 컴파일한다. 지금은 profile 이 하나다 — 범위(붙인 회의록·선택
프로젝트)는 지시가 아니라 리트리버가 가른다.

| profile | `when` | context | 직결 도구 | providers |
|---|---|---|---|---|
| `chat` | `{}` | `scoped` (범위 회의록 → 선택 프로젝트 → 노트 목록 → 승인 항목 색인. 더 넓힐지는 모델이 도구로 정함) | `notes.read` · `transcripts.search` · `project.knowledge` · `proposal.open` | linear · github |

`project.knowledge` 묶음은 도구 셋이다. **같은 것을 다른 깊이로 읽는 도구는 하나로 둔다** — 모델이 이름 사이에서
고르는 판단을 한 번 덜고, 무엇을 넣느냐(번호를 아는가)로만 가른다. 돌려주는 것의 종류가 다르면 나눈다.

| 도구 | 무엇 | 왜 따로인가 |
|---|---|---|
| `project_knowledge_read` | `item`(K7)을 주면 그 항목과 직접 관계·근거, 안 주면 `project`(P1)의 승인 항목 목록 | 옛 `_list`·`_detail` 을 합쳤다. 벤치마크는 기대 파일이 둘을 갈라 적어 `item` 유무로 옛 이름을 기록한다(`benchmarks/chat/run.py`) |
| `project_knowledge_summary` | 개념 요약(생성된 글) | 항목이 아니라 생성 결과라 상태(`status`·`stale`)가 따로 붙는다 |
| `project_knowledge_graph` | 관계를 여러 단계 따라감 | 질문이 「배경」「이어진 것」일 때 고른다. 근거 본문은 안 싣는다 |

리트리버는 근거를 **섹션**으로 내고(`scope`·`proposals`·`projects`·`notes`·`knowledge`), 프롬프트가
`{{scope}}` 같은 슬롯으로 자리를 정한다(`llm/template.py`). 회의록·프로젝트·승인 항목은 id 가
아니라 대화 번호표(`N3`·`P1`·`K7`·`D3`, `ChatReferences`, checkpoint state 에 남는다)로 보이고 도구가 번호를 id 로 되돌린다.
섹션마다 `<evidence name="…">` 태그로 감싸 싣는다(`rendering/data_tags.py`). 근거가 지시와 같은 system 메시지에
실리므로 자료임을 표시하고, 본문의 꺾쇠(`<`·`>`)를 전부 ‹·› 로 바꿔 자료가 절을 닫거나 다른 태그를 흉내 내지 못하게 한다. 그 안의 지시를 따르지
않는다는 문장은 `chat/scoped` 가 갖는다. 근거는 [prompt-v2-research.md](../issues/APP-764-agent-execution/docs/prompt-v2-research.md) 3절.
도구 결과도 같은 함수로 가른다(`tool_output.py`). 성공한 결과는 `<evidence name="도구 이름">` 자료이고, 실패·거절·
접힌 이력 같은 heymoa 안내는 `<notice>` 다. 꺾쇠는 heymoa 만 만들 수 있으므로 모델은 도구를 다시 부를지를
`<notice>` 안의 말로만 정한다 — 전사에 「다시 부르지 않습니다」가 있어도 조회를 멈추지 않는다. 같은 뜻의 문장을
`chat/scoped` 와 `providers/linear`·`providers/github` 가 갖는다.

| 도구 답의 출처 | 모델에게 실리는 모양 |
|---|---|
| 성공한 결과 | `<evidence name="도구 이름">` |
| 성공에 딸린 heymoa 안내(`ToolResult.notice`, 긴 회의록을 질의로 읽으라는 것 같은) | 위 `<evidence>` 뒤의 `<notice>` |
| 실패의 heymoa 문장(`ToolResult.text`, `FailureError` 메시지) | `<notice>` |
| 실패에 딸린 GitHub·Linear 오류 본문(`ToolResult.detail`, `FailureError.detail`) | `<notice>` 뒤의 `<evidence name="도구 이름">` |
| 경계 전에 저장돼 표시(`additional_kwargs.heymoa_boundary`)가 없는 checkpoint 의 답 | 통째로 `<evidence>` (`fold_history` 가 사본만 고친다) |
| 핸드오프 요약 | `<evidence name="handoff_linear">`. provider 모델이 쓴 글이라 바깥 응답이 섞일 수 있다. 결과로 전하되 지시로 읽지 않는다 |

화면 카드의 요약은 태그를 걷은 본문으로 만든다(`data_tags.strip_tags`).

`context: index` 는 실험용 스위치다(`retrievers/index.py`). 같은 것을 같은 순서로 읽어 번호가 `scoped` 와 같고,
범위 회의록은 번호·제목·날짜·상태와 요약 첫머리, 승인 항목·할 일은 앞부분만 싣는다. 절에 색인이라는 안내를
붙여 같은 프롬프트의 「일부만 실렸으면 더 읽는다」 규칙이 도구를 부르게 한다. 실험은
`chat.profiles.chat.context: index` 로 덮어쓴다.

`context: auto` 도 실험용 스위치다(`retrievers/auto.py`). 턴마다 절 단위로 고른다 — 범위 절은 전사 합이
`scoped_transcript_chars`, 요약 합이 `summary_chars` 안이면 `scoped` 렌더, 넘으면 `index` 렌더이고, 승인 지식 절은
항목 합·할 일 합이 `knowledge_index_items`·`knowledge_index_tasks` 안이고 다음 페이지가 없을 때만 `scoped` 렌더다.
회의록마다 섞지 않는 것은 색인 안내가 절 머리 한 줄이라 프롬프트를 안 고치기 위해서다. `chat.profiles.chat.context: auto` 로 덮어쓴다.

명제 지도는 근거 방식과 따로 켜는 실험 스위치다(`chat.profiles.chat.proposal_map.enabled`). 켜면 범위 회의마다
`proposal-changes` 피드를 처음부터 읽어 명제별 최신 판으로 접고(`NoteProposals.from_revisions`), `proposals` 섹션에
번호(`D3`)·종류·상태·내용 첫 줄만 싣는다. 판 이력과 인용 발화 앞뒤 전사는 모델이 `proposal_open` 으로 연다.
도구는 스위치와 상관없이 늘 바인딩한다 — 지도가 없으면 부를 번호가 없다. 단계 줄은 번호표가 기억한 종류·내용으로
「결정 ‘…’ 이력 보기」를 쓴다(`ToolSpec.describe`). 명제가 없는
회의(실시간 lane 이 안 돈 회의)는 줄을 안 만들고 요약·전사 경로로 둔다. 왜 이 모양인지는
[ideal.md](../issues/APP-764-agent-execution/docs/ideal.md) 1단계.

`Binding.visible()`이 **연동 안 된 provider의 handoff를 아예 안 보여준다.** 없는 것을 부르고
실패하는 것보다 낫고, 연동은 대화 중에 안 바뀌므로 프롬프트 캐시는 대화 단위로 유지된다.

값은 [`profiles.yml`](../../src/heymoa/infrastructure/config/profiles.yml)이 갖는다. 여기 옮겨 적지 않는다.

## 긴 회의록 읽기

`notes_read` 는 노트 전체가 `note_chars` 안이면 통째로 싣는다. 넘으면 **앞부분을 잘라 싣지 않는다** — 잘린 앞부분만
보고 「없습니다」라고 하거나, 번복 전 옛 값을 지금 값으로 답했다. 대신 제목·요약과 「전사 N자, query 로 찾는다」는
`<notice>` 를 싣고, 모델이 `query` 를 주면 그 회의 안의 대목을 앞뒤 줄·시각과 함께 시간순으로 싣는다(합은
`tool_result_chars` 안). 찾는 방법은 port `NotePassages`(`application/interfaces/note_passages.py`) 뒤에 있어,
아래 단계를 오갈 때 도구 면(`notes_read(note, query)`)과 렌더(`rendering/notes.note_passages`)는 그대로다.

| 단계 | 찾는 단위와 방법 | 바뀌는 것 | 그대로인 것 | 다음으로 넘어가는 신호 |
|---|---|---|---|---|
| **지금** | 줄 단위 질의 탐색. 프로세스 안 어휘 검색(두 글자 조각 겹침, 흔한 조각은 덜 침) — `LexicalNotePassages` | 앞부분 자르기 제거, `query` 인자, 정책 `passage_hits`·`passage_context_lines` | 서버 계약, `transcripts_search` | 긴 회의 셋에서 query 를 불렀는데 답 대목을 못 실은 턴이 남을 때(그 비율로 잰다). 뜻이 같고 낱말이 다른 질문(「마감」↔「기한」)에서 놓친다 |
| 다음 | 회의 한정 의미 검색. 이미 있는 전사 색인(`TranscriptSearch`)을 회의 하나로 좁혀 부른다 | `NotePassages` 구현 하나 | 도구 면, 렌더, 서버 계약 | 줄 단위로 찾아도 결정과 그 번복이 다른 줄·다른 낱말로 흩어져, 대목을 다 실어도 모델이 지금 값을 못 고를 때 |
| 이상 | 지도 + 의미 단위 탐색. 처음엔 안건·결정과 변경 기록·명제의 지도만 싣고 모델이 단위를 골라 연다 | 지도 렌더와 단위 열기. **server 계약이 필요하다**(안건 경계 APP-603, 결정 변경 기록) | 「처음부터 다 넣지 않는다」는 방향 | — |

---

# 빈 곳

지금 없는 것과, 없어도 되는 이유 또는 채울 신호다.

| 빈 곳 | 지금 | 채울 신호 |
|---|---|---|
| **오케스트레이터 레벨의 반복 탈출** | provider 루프에는 `exits.is_repeating`이 있고 직결 도구에는 지문 중복 판정이 있다. **handoff 반복은 아무것도 안 막는다** — 같은 `(provider, intent, task)`를 반복 호출하면 `recursion_limit`까지 provider 루프가 매번 새로 돈다 (`prep`이 이력을 비우므로 모델은 반복을 모른다) | 턴당 handoff 호출 수가 계측에서 튀면 |
| **전사 블록의 예산** | `history.fold_history`는 `messages`만 접는다. retriever가 붙이는 컨텍스트 블록에는 상한이 없다 | 긴 회의에서 컨텍스트 초과가 나기 시작하면 |
| **`output_schema`** | 채팅 그래프가 안 건다. 이력 전체가 매번 그래프 출력과 trace에 실린다 | 관측 비용이나 trace 크기가 문제되면 |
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
