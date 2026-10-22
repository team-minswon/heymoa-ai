# agent 그래프

`infrastructure/agent/`가 조립하는 그래프의 **위상과 상태 전이**다.
채팅 구조를 고른 이유는 [APP-298 agent-design.md](../issues/APP-298-layer-restructure/agent-design.md)가 갖는다.
여기는 "지금 노드가 어떻게 이어져 있나"만 적는다.

호출이 여럿이거나 병렬·분기·사람 대기가 있는 흐름은 그래프로 짜고, 호출 하나로 끝나는 것만 그래프
없이 둔다([ADR](../decisions/2026-10-01-dag-flows-use-langgraph.md)). 주요 그래프는 아래와 같다. 채팅 안의 탐색 agent 루프와 provider 루프는 채팅 그래프의 서브그래프다.

| 흐름 | 그래프 | 자리 |
|---|---|---|
| 채팅 | 순환. 무엇을 몇 번 부를지 모델이 정해 상한과 checkpoint가 따라온다 | `agent/chatbot/` · 아래 |
| 회의 뒤 분석 | 요청한 영역을 서로 기다리지 않고 함께 돌리고 끝나는 대로 냄. checkpoint 없음 | `agent/analysis/meeting_graph.py` · 아래 |
| 회의 Summary 안건 경로 | 확정 안건마다 해석(Send) → 회의 정리 한 호출. 안건 연결과 병렬이다 | `agent/analysis/agenda_graph.py` · 아래 |
| 회의 뒤 관계 | 같은 회의 쌍 판정과 이전 회의·승격 항목의 후보 → 검증을 독립 실행한다 | `agent/analysis/link_graph.py` · 아래 |
| 안건 연결 | 회의 안 전체 앞선 안건 판정과 회의 밖 임베딩 후보 판정을 병렬 실행한 뒤 사슬을 줄인다 | `agent/analysis/agenda_link_graph.py` · 아래 |
| 실시간 분류 | 직선 4노드. 임베딩·색인·모델 세 호출이고 노드는 순수 함수를 부른다(APP-452) | `agent/live/graph.py` |
| 실시간 연결 | 회의마다 thread 둘(안건 ∥ 관계). 각각 호출 → 담당 확인 → 적용 → 커서 전진, DB checkpoint 로 밀린 실행을 이어 돈다. 분류 cycle 밖에서 4묶음마다(APP-924) | `agent/live/link/` · [live-lane](live-lane.md) |

프로젝트 개념 요약은 호출 하나라 그래프가 없다(`agent/analysis/project.py`).

---

# 회의 뒤 분석 그래프

```mermaid
flowchart LR
    S([START]) --> SU[SUMMARY]
    S --> R[RELATIONS]
    S --> IE[ITEM_ENRICHMENT]
    SU --> ST[안건 확정]
    ST --> P[안건 해석 Send → 회의 정리]
    ST --> AL[회의 안·밖 안건 연결]
    P --> SJ[SUMMARY 조립·전송]
    AL --> SJ
    R --> M[같은 회의·이전 회의]
    R --> A[승격 후보 조회·판정]
    M --> RJ[강한 관계·이어짐 조립·전송]
    A --> RJ
    IE --> EJ[담당·기한 전송]
```

요청한 영역만 실행한다. 새 요청 A는 SUMMARY, 화자 확정 뒤 요청 B는 RELATIONS와 ITEM_ENRICHMENT다.
안건 확정은 SUMMARY 안에서만 하고 관계·담당은 기다리지 않는다. 옛 영역 조합도 같은 분기로 처리한다.
요약 글의 overview는 안건 연결이 끝나기를 기다리지 않지만 SUMMARY 전송은 두 결과를 모은다.

RELATIONS는 강한 네 관계를 `conflicts`, SUCCEEDS를 `meeting_links`로 보관·전송한다.
승격·같은 회의·이전 회의의 끝점을 유지한다. 새 결과의 옛 `project_relations`·`task_changes`·관계 안의
`agenda_links`는 빈 목록이고 안건 연결은 SUMMARY가 소유한다. 옛 보관 결과는 당시 필드·관계를 그대로 읽어 재전송한다.

단위 실패는 다른 단위를 취소하지 않는다. 정상 무관 판정은 성공한 빈 결과다. 최종 판정이 전부 실패하면
RELATIONS도 실패로 끝내며, 후보 단계만 성공한 것은 최종 판정 성공으로 세지 않는다. 일부 범위에서 정상 판정을
마쳤으면 그 결과를 보존한다. 담당·기한 호출 실패는 해당 할 일을 미정으로 남긴다.

EVALUATION은 더 만들지 않는다. 옛 요청은 그래프 밖에서 `REGION_RETIRED`로 닫고 옛 보관 평가도 같은 실패로 읽는다.
노드는 서비스의 영역 단계를 부르고, 끝나는 대로 `stream_mode="custom"`으로 결과를 내보낸다. 호출자가 보관하는
동안에도 다른 영역은 계속 실행한다. 한 판 기한·실행 소유권·보관된 영역의 재사용은 기존 실행 서비스가 맡는다.

영역을 보관할 때마다 정해진 영역만 실은 RUNNING 콜백을 한 번 보내고, 마지막에는 요청 영역 전부를 실은
TERMINAL 콜백을 재시도와 함께 보낸다. 전송 실패와 server 409는 기존 callback 관측 경로로 남긴다.
안건 본문과 강한 관계·이어짐은 보관 결과에서 재전송하며 모델을 다시 부르지 않는다.

## 요약 글과 안건 연결

```mermaid
flowchart LR
    ST[확정 안건] -->|안건마다 Send| RD[안건 제목·핵심 요약]
    RD --> OV[모든 해석 → 헤드라인·회의 정리 한 호출]
    ST --> WI[회의 안: 앞선 모든 안건]
    ST --> EM[회의 밖: 제목 임베딩·사슬 끝 후보]
    WI --> J[DIRECT·EARLIER·NONE 병렬 판정]
    EM --> J
    J --> CH[안·밖 관련 판정 합치기 → 최신 과거 안건 하나]
```

확정 안건은 크기와 무관하게 한 번 해석한다. 회의 정리는 안건 제목·핵심 요약과 코드가 고른 결정·할 일·열린
질문/이슈를 읽는다. 두 호출은 effort none이고 번호·표식·깨진 꼬리·한글 없는 영어 문장을 출력 경계에서 거른다.
빈 출력은 재시도 뒤 단위 실패로 남기며 원문을 되살리지 않는다. 해석 실패는 확정 안건·명제로 대체하고,
회의 정리 실패는 제목과 null 정리로 남긴다. 결정 종합·조각 결론 대조·topic_lines 호출은 없다.

안건 연결 입력은 생성 요약 대신 명제·코드 결론/질문이다. 회의 안은 모든 앞선 안건, 회의 밖은 제목 임베딩 후보와
사슬 끝을 비교한다. 같은 구체적 주제의 재논의·상태 확인도 연결하며 부수적 공통 단어만으로 묶지 않는다.
바로 앞 단계와 이른 단계를 모두 관련 후보로 읽고 회의 안·밖을 합쳐 시간상 가장 늦은 하나를 고른다.
`previous`는 사슬 끝 후보 확장에 사용하며, 과거가 아닌 끝점은 제외한다. 묶음 하나의 실패는 그
묶음의 연결만 빠지고 다른 묶음과 요약 글 생성은 계속한다. 같은 회의의 새 안건 끝점은 SUMMARY 섹션과 같은 ref다.

## 명제 관계

```mermaid
flowchart LR
    I[입력 명제] --> W[같은 회의: 종류·시간 → 글자 후보]
    W --> WP[쌍 묶음마다 Send → 조건 질문]
    I --> P[이전 회의: 글자·운영 임베딩·최근성 RRF]
    P --> C[후보 제안 Send]
    A[승격 항목의 실제 후보 참조] --> C
    C --> V[가설 검증 Send]
    WP --> D[엄격한 조건표]
    V --> D
    D --> S[강한 네 관계]
    D --> U[SUCCEEDS]
```

같은 회의는 안건 범위를 다시 읽지 않는다. 각 뒤 명제에서 유효한 앞 명제를 글자 순위로 고르고 병렬 판정 뒤
강한 관계 중 최근 하나를 우선한다. 강한 관계가 없으면 최근 이어짐 하나를 남긴다. 이전 회의는 글자·의미 중 하나가
문턱을 넘은 후보를 RRF로 합친다. 벡터 누락은 의미 축에서만 제외한다. 의미 검색이 실패한 채 정상 판정을 마친
범위도 없으면 영역 실패로 남긴다. 승격 항목은 서버의 현재 판과 명제별 실제 후보 참조로 같은 두 단계 판정을 실행한다. 현재·이전·승격된
할 일의 명시적 COMPLETED는 양 끝에서 제외하고, 누락 상태나 명제 CLOSED를 완료로 추측하지 않는다.

같은 대상·팀의 결정·전체 닫힘·양립 불가·명시 대체·취소 답으로 강한 네 관계를 정한다. 부분 해결·실행·구체화·중복은
강한 관계를 만들지 않는다. 취소 결정에서 할 일로 가는 예외와 SUCCEEDS는 유지하며, 이어짐은 도착 대상을 끝내지 않는다.

회의 뒤 안건 확정의 제목 필터는 SUMMARY 조립에서 주입하며, 실시간 확정은 원래 제목 변환을 쓴다.
모델 재시도는 파싱·출력 거르기까지 같은 유한 예산 안에 둔다. SDK retry는 0이다. 일시적 invalid_prompt·연결·시간
초과·출력 위반을 재시도하고, 명시적 요청 오류·권한 거부·취소는 구분한다. SDK가 본문 없이 종료하거나 완료 사건 없이
JSON만 받은 스트림도 성공으로 처리하지 않는다. 횟수·간격은 정책을 읽고 한 판이 끝나면 메모리 시도 상태도 끝난다.

모든 중첩 그래프는 같은 ModelCallCapacity를 쓴다. 요약 단위는 자리를 얻은 뒤 단위 기한을 시작하며,
같은 task의 실제 모델 호출·프롬프트 조회·재시도까지 한 자리를 유지한다. 자식 task는 별도 자리가 필요하므로
자리를 가진 단위는 모델 호출을 직접 기다린다. Send의 상한을 곱해서 호출 수가 늘지 않는다.
호출별 사용량은 실패한 파싱 시도도 포함하고, 영역 시간은 `heymoa.meeting_analysis.region.duration`에 남긴다.
요약 대체 비율은 `agenda_fallback` ÷ `agenda_unit`의 segmentation·reading·overview 단계로 읽고,
버린 해석 항목은 `agenda_dropped{stage=reading}`으로 센다. 그래프 내부 흐름은 Langfuse가 본다.

## 회의 중 연결 (thread 둘)

회의마다 `agent/live/link/` 의 그래프 둘이 DB checkpoint 위에서 돈다. 안건(`agenda_graph.py`)은 확정 → 담당 확인 →
쓰기(`PUT /internal/v1/notes/{noteId}/agendas`, 안건 제목 색인) → 커서 전진, 관계(`relation_graph.py`)는 후보·호출 →
담당 확인 → 원장 덧붙이기 → 커서 전진이다. 확정 입력은 `build_settle_request` 하나가 고른다 — 명제가
`full_until_proposals` 보다 적으면 전부, 많으면 대표 명제만 싣고 늘 직전 안건과 소속을 출발점으로 준다. 고르기·병렬·회의 끝은
[`live-lane.md`](live-lane.md) 「회의 중 연결」에 있다.

회의 뒤 요약의 `agendas` 노드(`MeetingAgendaSettlement`)는 같은 규칙으로 회의 뒤 호출(`agendas.final`)을 마지막 한 번만 한다. 실시간 안건 행이 회의 끝까지 반영되기를 `handoff_wait_seconds` 만큼 기다린다. 지시문은 실시간과 같은 `live/agenda` 다. 회의
뒤 분석은 실시간 lane 이 final 뒤 남은 전사까지 명제로 처리한 뒤 시작하므로, 직전 안건 행에 회의 끝까지 남은 명제를 붙이면
된다. 직전 행이 이미 회의 끝까지 반영했으면 부르지 않는다. 결과는 server 행을 쓰지 않고 SUMMARY callback 이 교체한다.
시간 상한은 `agendas.final_budget_seconds`이고, 이 예산과 해석·정리 단위 시간의 합이 회의 분석 실행 기한보다
짧아야 한다(정책 묶음이 만들 때 검사).

### 실패 처리 표

규칙은 하나다. **다시 하면 달라질 실패만 담당을 쥐고, 나머지는 소비한다.** 소비는 처리한 묶음 수를 남기고 담당을
놓는 것이고, 다음 확정은 묶음이 `every_batches` 만큼 더 쌓인 뒤다. 담당을 쥔 회의는 확정 대기 조회에서 빠지고,
담당이 만료(`lease_seconds`)되면 다시 집힌다. 그래서 장애 동안 tick 마다 모델을 다시 부르지 않는다. 다시 할 실패는 thread 에
밀린 실행으로 남아, 다시 집혔을 때 새 입력 없이 이어 돌려 확정을 다시 부르지 않고 쓰기만 한다. 관계 thread 도 같다.

| 끝 | 묶음 수 | 담당 | 다음 확정 | 보고 |
|---|---|---|---|---|
| 확정해 썼음 · 명제 없음 · 빈 답 | 남김 | 놓음 | 묶음이 더 쌓인 뒤 | 성공 |
| 회의 종료(409) | 남김 | 놓음 | 안 집힘(회의 뒤 확정이 맡음) | 성공 |
| server 거절(400) · 인증 실패(401·403) · 모델 장애(재시도 끝까지) · 그 밖의 예외 | 남김 | 놓음 | 묶음이 더 쌓인 뒤 | 실패(종류) |
| server·스냅숏·전사 일시 장애 | 안 남김 | 쥠 | 담당 만료 뒤 | 실패(종류) |
| 담당 잡기 실패 | — | — | 다음 tick | 실패(종류) |
| 소비 기록(묶음 수·놓기) 실패 | 못 남김 | 못 놓음 | 담당 만료 뒤 | 실패(종류) |
| 쓴 뒤 취소(종료) | 끝까지 남김 | 놓음 | 묶음이 더 쌓인 뒤 | — |

인증 실패는 재시도하지 않는다(`security.md`). 같은 토큰을 쓰는 실시간 lane 이 `BLOCKED_AUTH` 로 서고, 확정 대기 조회는
`ACTIVE` lane 의 회의만 집으므로 그 회의를 더 부르지 않는다. 모델 일시 장애는 호출 안에서 `empty_attempts` 번까지
다시 부르고, 끝까지 장애면 빈 답이 아니라 실패다.

로그는 회의 단위 실패마다 한 줄이다. 같은 회의가 다시 실패하려면 묶음이 쌓이거나 담당이 만료돼야 하므로
5초 주기로 반복되지 않는다. 주기 전체의 실패는 종류가 바뀔 때만 남긴다.

---

# 채팅 그래프

## 최상위 — 오케스트레이터와 갈래

```mermaid
flowchart TD
    START(["START"]) --> ORCH

    ORCH["<b>orchestrate</b><br/>지도를 보고 답하거나 맡김<br/>parallel_tool_calls=True"]

    ORCH -->|"tool_calls 없음 = 그게 답"| END(["END"])
    ORCH -->|"호출 전부가 탐색 위임<br/>호출마다 Send"| EM[["<b>explore_meetings</b>"]]
    ORCH -->|"〃"| EK[["<b>explore_knowledge</b>"]]
    ORCH -->|"〃"| EW[["<b>explore_workspace</b>"]]
    ORCH -->|"plan_write"| PL[["<b>planning</b><br/>할 일 목록 → 의존이 풀린 것을<br/>탐색에 순차 Send"]]
    ORCH -->|"임자가 linear 하나<br/>+ 인자 valid"| HL[["<b>handoff_linear</b>"]]
    ORCH -->|"임자가 github 하나<br/>+ 인자 valid"| HG[["<b>handoff_github</b>"]]
    ORCH -->|"임자가 heymoa 하나<br/>+ 인자 valid"| HH[["<b>handoff_heymoa</b>"]]
    ORCH -->|"임자가 direct 하나<br/>· 섞였는데 direct 가 낌"| DT["<b>direct_tools</b><br/>도구를 순차 실행"]
    ORCH -->|"임자 없음 · 인자 오류<br/>· 섞임"| REF["<b>refusal</b>"]

    EM --> ORCH
    EK --> ORCH
    EW --> ORCH
    PL --> ORCH
    DT --> ORCH
    HL --> ORCH
    HG --> ORCH
    HH --> ORCH
    REF --> ORCH
```

**갈래는 전부 오케스트레이터로 돌아온다.** 갈래가 END를 정하지 않는 이유는 최종 답을 쓰는
자리가 하나여야 해서다. 그리고 `routing.py`에는 **갈래 이름이 하나도 없다** — 판정은 각
`Branch`의 `claims_call`가 갖고 라우터는 "임자가 하나인가"만 묻는다. 갈래를 늘릴 때
고치는 곳이 `builder` 의 갈래 목록 한 줄인 것이 이 구조의 값이다.

라우팅은 다음과 같다.

| 마지막 AIMessage | 다음 |
|---|---|
| `tool_calls`가 없다 | `END` |
| 호출 전부의 임자가 호출마다 보내는 갈래(`fan_out`, 탐색 agent)다 | 호출마다 `Send`. 현재 턴 실행 한도1 안에서 순서대로 돌고 다 끝나면 오케스트레이터가 한 번 더 돈다 |
| 호출 전부의 임자가 **한 갈래** | 그 갈래 |
| 섞였고 그중에 `answers_leftovers` 갈래(`direct_tools`)의 호출이 있다 | 그 갈래. 읽기는 실행하고 나머지에는 거절 본문으로 `error` |
| 그 밖에 임자가 없거나 둘 이상 | `refusal` |

`parallel_tool_calls=True`는 모델이 한 응답에 여러 호출을 선언하게 한다. 실행은
`session._build_config`의 `max_concurrency: 1`과 `build_sequential_tools`로 턴 안에서 순차 처리한다.
다른 사용자 턴까지 함께 묶는 전역 락은 없다.

업무·회의 원본 읽기와 웹 검색은 위임을 켠 profile에서도 직접 도구로 보인다
(`ResolvedProfile.direct_tools`). 위임을 끄면 탐색 도구도 직접 묶음에 추가된다. 선택 프로젝트와
연동에 따른 실제 노출은 `Binding.visible`이 거르며, 내부 쓰기는 `handoff_heymoa`의 승인 경계를 따른다.

**섞인 호출을 쪼개서 보내지 않는다.** 한 갈래가 답하지 않은 `tool_call`이 이력에 남으면
다음 모델 호출이 `400`으로 죽는다. 이 제약 하나가 라우팅과 `collect`의 leftover 처리,
`history.fold`의 `ABORTED` 채우기까지 세 곳을 지배한다. 탐색 위임은 호출마다 갈래가 자기 호출 하나에 답하므로
쪼개 보내도 답 없는 호출이 남지 않는다 — 그래서 위임만 모인 응답만 `Send` 로 나눈다.

`refusal`은 아무것도 claim하지 않는 마지막 그물이고, 거절할 때 **부를 수 있는 이름 목록을
같이 준다** — 이름이 틀렸다고만 알리면 모델이 다음 턴에 또 지어낸다. 본문은 프롬프트
`chat/refusal` 이고 목록 줄은 코드가 뒤에 붙인다. `direct_tools` 가 섞인 호출에 답할 때도 같은 본문이다.

## 계획 서브그래프

```mermaid
flowchart LR
    A["<b>accept</b><br/>plan_write 를 목록으로<br/>상한 넘으면 안내만"] --> D["<b>dispatch</b><br/>결과를 할 일에 붙임<br/>못 도는 것은 blocked"]
    D -->|"의존이 풀린 대기 할 일<br/>상한 안에서 순차 Send"| W[["<b>worker_meetings · worker_knowledge · worker_workspace</b><br/>탐색 루프 + 할 일 collect"]]
    W --> D
    D -->|"풀린 것 없음"| E(["오케스트레이터"])
```

- 여러 회의·여러 자료·이어지는 단계가 걸린 질문은 오케스트레이터가 `plan_write`(계약 `plan.write`, strict)로 할 일 목록을
  만든다. 목록은 그래프 상태 `plan` 에 두고 메시지 이력에 쌓지 않는다. 오케스트레이터는 `{{plan}}` 절로 할 일마다
  번호·목표·상태·발견 줄만 읽는다(`rendering/plan.py`). 다시 부르면 목록을 바꾸고 done 으로 적은 할 일의 발견은 지킨다.
- 실행 순서는 코드가 정한다(`application/services/chat/plan.py`): 의존이 풀린 대기 할 일을 `plan.max_parallel_workers` 안에서 보내며, 현재 정책은 한 번에 하나씩 실행한다. 보고하면 done,
  보고가 없으면 failed, 앞 할 일이 실패했거나 서로 기다리면 blocked. 탐색 결과는 갈래 안 `todo_results` 에만 모은다.
- 직접 선행 작업의 보고는 `depends_on` 순서로 `prior_findings` 자료에 붙인다. 사실·근거·부분 확인·missing·exhausted를 그대로 전달하며 무관한 작업과 원 도구 이력은 보내지 않는다. 보고 없이 실패한 작업의 후속은 실행하지 않는다.
- 할 일의 `notes` 는 탐색 안의 전사·명제 검색을 그 회의로 좁힌다(`explorers/tools._narrowed`).
- 상한은 `chat.plan`(`max_todos`·`max_replans`·`max_parallel_workers`). 넘으면 실행하지 않고 안내한다. 계획은 단계 줄로,
  끝난 할 일은 「① 완료 — 목표」 생각 줄로 흐른다. 맡김을 끄면 계획 도구도 안 보인다.

## 탐색 agent 서브그래프

```mermaid
flowchart LR
    S(["Send(호출 하나)"]) --> P["<b>prep</b><br/>질문·찾을 것 칸을<br/>첫 메시지로"]
    P --> L[["<b>탐색 루프</b>"]]
    L --> C["<b>collect</b><br/>보고를 항목 단위로 읽어<br/>발견 글을 evidence 로<br/>ToolMessage(tool_call_id)"]
    C --> E(["오케스트레이터"])
```

```mermaid
stateDiagram-v2
    [*] --> explore
    state "explore — tool_choice=required · 마지막 걸음은 보고만" as explore
    explore --> tools: 조회를 불렀다
    explore --> retry: 보고했고 못 찾은 하위 질문이 남았다(max_reports 안 · exhausted 아님)
    explore --> [*]: 보고했다 · 도구를 안 불렀다
    tools --> explore
    retry --> explore
```

- **루프다.** 질문에서 필요한 자료를 정하고, 알려진 ID는 직접 읽으며 검색은 후보를 찾는 데 쓴다.
  일반 회의 요약은 저장 요약부터 읽고 부족할 때 필요한 안건·명제·발언으로 내려간다. 전사 전건 요청은 처음 정한
  끝 순번까지 페이지를 읽는다. 관계 질문은 server의 다중 홉 페이지를 사용한다. 새 단서가 있을 때 필요한 조회를
  이어가며 답을 충족했거나 확인 수단이 없으면 보고하고 종료한다. 끝을 정하는 것은 모델의 보고
  (`report_findings`, strict 스키마: 발견마다 사실·근거 번호·회의·시각·이전 값·확신, 찾아본 범위, 못 찾은 하위
  질문, 더 찾을 곳 없음, 발견마다 결론에 닿은 경로 `chain`)이고 코드는 상한만 건다. `max_steps` 의 마지막 걸음에는 보고 도구만 바인딩해 상한에
  닿아도 찾은 것이 남는다.
- **분리다.** 갈래의 state 는 입력 `handoff` · 출력 `messages` 로 오케스트레이터와 섞이지 않고, 탐색 그래프는
  checkpointer 없이 돈다. 원 도구 결과는 탐색 agent 안에서만 살고 오케스트레이터 이력과 checkpoint 에는
  발견만 남는다. 한 호출 안의 읽기·실패·페이지 맥락은 유지하지만 독립 호출과 다음 턴에 원 이력을 자동 복원하지 않는다.
- **번호표는 같이 쓴다.** 탐색 agent 의 도구가 `AgentContext.references` 에 매긴 번호가 발견에 실리고,
  `collect` 가 이 대화에 없는 번호와 번호 없는 발견을 항목 단위로 버린다(`dropped_findings`). 오케스트레이터가
  그 번호를 답의 표식으로 옮긴다.
- 다시 불러도 안 바뀌는 실패(`ToolResult.unavailable`, 명제 검색 없음 같은 것)는 연속 실패로 세지 않고, 그 도구를
  다시 부르면 실행하지 않고 이미 알렸다고 답한다.
- `max_hop_depth`는 `transcript_hop`의 앞뒤 전사 조회 횟수에 적용한다. server 다중 홉의 `hops`와 페이지 예산은 별개다.
- 한 턴의 도구는 `build_sequential_tools`에서 순서대로 실행한다. 서버·DB 읽기는 기존 턴 읽기 한도(`AgentContext.reads`, `limits.max_concurrent_reads`)를 나눠 쓰며 검색 축도 순서대로 읽는다. 다른 사용자 턴을 전역 락으로 묶지 않는다.
- 같은 도구를 같은 인자로 다시 부르면 실행하지 않고 `chat/duplicate` 로 답한다. 도구 하나의 바깥 실패는
  그 호출에만 `error` 로 답한다(형제 호출은 산다).

| 탐색 agent | 도구 | 보이는 조건 |
|---|---|---|
| `meetings` | 저장 요약·전사/명제/안건 검색·명시적 원문 열기, `heymoa.note_reads`의 직접/관계 페이지, `heymoa.meeting_reads`의 회의 목록·outgoing 연결 | 늘 |
| `knowledge` | `project.knowledge`의 승인 지식 목록·직접 항목·다중 홉 | 선택 프로젝트가 있을 때(`requires_projects`) |
| `workspace` | `heymoa.reads`의 업무·사람·상태 조회, `meeting.summary`의 저장 요약, `heymoa.meeting_reads`의 회의 목록·outgoing 연결 | 늘 |

저장 요약은 root·회의/워크스페이스 탐색·내부 provider의 기존 7개 intent가 같은 `meeting.summary`를 사용한다. 초기 지도에서 읽은 성공·부재·실패는 기존 턴 조회 창구에서 재사용하며, 다음 턴에는 새로 읽는다. known ID는 목록 선조회 없이 기존 서버의 워크스페이스·카드·사용자·턴 가드로 판정한다.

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
다시 시도할 때 lab 에서 후보 버전으로 고쳐 보고 배포로 올린다.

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
지연을 못 본다. `message_start` 부터 첫 `thinking_delta`(진행 줄)·첫 `token`·끝 프레임까지의 밀리초를 Valkey 스트림 항목 id 의 시각으로 재고,
`.cache/pair/chat-latency.jsonl`(`PAIR_LATENCY_FILE`)에 턴마다 한 줄 쌓는다. 측정이라 실패로 만들지 않는다.
짝의 모델은 가짜라 모델 시간은 빠지고 그래프·큐·스트림 몫만 보인다.

`GraphEvents`도 **노드 이름을 모른다.** 조립 루트(`builder.py`)가 역할별 노드 이름 집합(`answers`·`narrates`·`holds`)을 넘긴다.

| 역할 | 노드 | 처리 |
|---|---|---|
| `answers` | `orchestrate` | 응답의 앞머리 `plan_hold_chars`(80자)까지 붙잡는다. 그 안에 도구 호출 조각이 오면 그 글은 계획 문장이라 `ThinkingDelta`(진행 줄)로 보내고 나머지 글도 답으로 안 흘린다. 넘거나 호출 없이 끝나면 붙잡은 것부터 `TextDelta` 로 흘리고 이후는 조각마다 흘린다. 인용 표식은 걷는다(아래). 넘긴 뒤 도구를 부르면 긴 계획 문장이 샌 것이라 `narration_leaked` 로 센다 |
| `holds` | 고쳐 쓰기를 켠 `orchestrate` | 청크를 버리고 노드가 끝낸 응답을 본다. 도구를 같이 불렀으면 진행 줄로, 아니면 표식 걷어 한 번에 흘린다(아래). 이때 `answers` 는 비운다 |
| `narrates` | provider `model` · 탐색 `explore` | **버퍼링**했다가 단계 줄로 서는 도구 호출이 확정될 때만 `ThinkingDelta` 로 흘린다. 탐색 agent 가 보고만 부른 응답의 글은 내부 답이라 버린다 |

provider의 마지막 답은 오케스트레이터가 다시 쓰므로, 그냥 흘리면 같은 말이 두 번 나간다.

`turn_content`·인용 대조(`cited_answer`)는 도구를 같이 부른 응답의 글을 빼서, 저장된 답에 계획 문장이 없다.
앞머리를 넘는 계획 문장이 샌 턴(`narration_leaked`)만 스트림과 `message_end.content` 가 다르다.

단계 줄(`tool_call_start`·`tool_call_result`)로는 위임 하나(「회의 탐색 · 찾을 것」, 끝나면 「· N건 · 못 찾음 M」)와
탐색 agent 안의 도구 호출이 선다. 핸드오프와 보고 도구는 줄로 내지 않는다(`runner._is_hidden_call`). 새 이벤트는 없다.

오케스트레이터가 한 턴에 여러 번 답하면 앞 답이 공백으로 끝나지 않을 때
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

`chat.repair.enabled` 를 켜면 오케스트레이터 노드가 도구를 안 부른 답에 관문을 돌려, 코드로
확정되는 실패(번호표에 없는 번호, `max_uncited_ratio` 를 주면 표식 없는 줄의 비율)면 같은 접두사 뒤에 처음 답과
`chat/repair` 안내를 붙여 **한 번** 더 부른다(`orchestrator/repair.py`). 고친 답도 실패면 그대로 내고,
시간 상한을 넘거나 호출이 실패하거나 고친 답이 도구를 부르면 처음 답을 낸다. 상태에는 낸 답 하나만 남는다.

토큰 계약(`token`)은 덧붙이기만 되고 교체 이벤트가 없어 흘린 답을 바꿀 수 없다. 그래서 켜면 스트림이
답을 `holds` 로 받아 노드가 끝날 때 흘리고, 첫 글자가 답 전체만큼 늦는 것이 켜는 값이다. 배포는 끄고 실험이
`chat.repair.enabled: true` 로 켠다. 계측은 `repairs`·`repairs_passed`·`repair_ms`·
`repair_prefill_tokens`·`repair_output_tokens`, trace 점수 `repairs`·`repairs_passed`·`repair_seconds` 이다.

## 활성 범위가 profile 을 고른다

profile 은 사용자가 지금 있는 페이지(활성 범위)마다 하나이고 첫 턴에 그래프를 컴파일한다. 계약이 범위를 턴의
`noteIds`·`projectIds` 로만 싣으므로 그 둘의 유무로 고른다. 순서대로 처음 맞는 profile 이 이기고, 기동 검증이
마지막 profile 을 조건 없이 두게 하고 한 번도 안 골라지는 profile 을 막는다(`ChatPolicy`).

| profile | `when` | 지시문 | 탐색 agent |
|---|---|---|---|
| `note` | noteIds 있음(프로젝트가 같이 붙을 수 있음) | `chat/note` | meetings · knowledge |
| `project` | projectIds 만 | `chat/project` | knowledge · meetings |
| `workspace` | 둘 다 없음 | `chat/workspace` | meetings |

맡기는 구조는 `chat.delegation.enabled`(배포 켬)가 정한다. 끄면 그 profile 의 탐색 agent 도구를 오케스트레이터에
직결하고(`direct_tools` 갈래) 지시문은 `delegation.direct_prompt`(`chat/scoped`)를 쓴다. 왜 맡기는지와 되돌리는
조건은 [ADR](../decisions/2026-10-01-chat-delegates-to-explorers.md).

`project.knowledge` 묶음은 승인 지식의 목록·직접 항목·관계를 나눈다. 목록의 페이지 위치와
직접 항목의 관계·근거·출처 페이지는 별개이며, 필요한 페이지의 위치만 같은 조건·승인 판에 유지한다.

| 모델 도구 | 반환 자료와 이어읽기 |
|---|---|
| `workspace_project_knowledge` | v2 승인 목록. `nextItemId`와 `approvalVersion`을 유지한다. 각 항목의 상세를 자동으로 전부 읽지 않는다. |
| `workspace_project_item` | 알려진 승인 항목의 선택판과 관계·근거·출처. 세 페이지의 위치가 독립이다. |
| `workspace_knowledge_relations` | server가 여러 홉을 확장한 부분 그래프. 방향·종류·현재성은 경로 조건이고 `target_*`은 도달 후 일치 조건이다. 필요한 모든 continuation의 frontier·위치·남은 깊이를 이어 읽고 상대 `hopOffset`을 누적한다. |

`workspace_proposal_relations`는 회의 원본 명제의 별도 관계 원장을 읽는다. 승인 지식과 현재/과거 판을
합치지 않는다. `TARGET_FOUND`는 첫 목표 발견이며 `DEPTH`와 제한 중단도 전체 탐색 소진과 다르다.
본문이 출력 한도에서 잘리면 다음 server 위치로 건너뛰지 않고 같은 시작·조건·기존 위치에서 한도를 줄여
필요한 범위를 확인하거나 부분 확인으로 보고한다. 원본 내용을 다시 쓰거나 합성 cursor를 만들지 않는다.

벤치마크는 새 목록·직접 항목의 사건 이름을 기존 dataset의 `project.knowledge_list/detail`에 대응한다
(`benchmarks/chat/run.py`). 새 다중 홉은 구형 단일 홉과 같지 않아 옛 이름으로 접지 않는다. 원시 도구 사건은 유지한다.

턴 앞 근거는 지도 하나다(`retrievers/turn_map.py`). 범위 회의는 번호·제목·날짜·상태와 요약 첫머리, 승인 항목·할
일은 앞부분, 노트 목록, 선택 프로젝트 줄을 섹션(`scope`·`projects`·`notes`·`knowledge`)으로 내고,
지시문이 `{{scope}}` 같은 슬롯으로 자리를 정한다(`llm/template.py`). **전사는 회의가 짧아도 싣지 않는다.**
오케스트레이터가 첫 왕복에 한 번 조립하고(`AgentContext.sections`), 탐색 agent 는 자기 지시문이 부른 절만 가져다 쓴다.
회의록·프로젝트·승인 항목은 id 가 아니라 대화 번호표(`N3`·`P1`·`K7`·`D3`, `ChatReferences`, checkpoint state 에 남는다)로
보이고 도구가 번호를 id 로 되돌린다.
섹션마다 `<evidence name="…">` 태그로 감싸 싣는다(`rendering/data_tags.py`). 근거가 지시와 같은 system 메시지에
실리므로 자료임을 표시하고, 본문의 꺾쇠(`<`·`>`)를 전부 ‹·› 로 바꿔 자료가 절을 닫거나 다른 태그를 흉내 내지 못하게 한다.
근거는 [prompt-v2-research.md](../issues/APP-764-agent-execution/docs/prompt-v2-research.md) 3절.
도구 결과도 같은 함수로 가른다(`tool_output.py`). 성공한 결과는 `<evidence name="도구 이름">` 자료이고, 실패·거절·
접힌 이력 같은 heymoa 안내는 `<notice>` 다. 꺾쇠는 heymoa 만 만들 수 있으므로 모델은 도구를 다시 부를지를
`<notice>` 안의 말로만 정한다.

| 도구 답의 출처 | 모델에게 실리는 모양 |
|---|---|
| 성공한 결과 | `<evidence name="도구 이름">` |
| 성공에 딸린 heymoa 안내(`ToolResult.notice`, 일부만 실었다·색인이 없다 같은) | 위 `<evidence>` 뒤의 `<notice>` |
| 실패의 heymoa 문장(`ToolResult.text`, `FailureError` 메시지) | `<notice>` |
| 실패에 딸린 GitHub·Linear 오류 본문(`ToolResult.detail`, `FailureError.detail`) | `<notice>` 뒤의 `<evidence name="도구 이름">` |
| 경계 전에 저장돼 표시(`additional_kwargs.heymoa_boundary`)가 없는 checkpoint 의 답 | 통째로 `<evidence>` (`fold_history` 가 사본만 고친다) |
| 핸드오프 요약 | `<evidence name="handoff_linear">`. provider 모델이 쓴 글이라 바깥 응답이 섞일 수 있다 |
| 탐색 agent 의 발견 | `<evidence name="meetings_explore">`. 발견 하나가 한 줄이고 근거 번호가 표식 모양으로 붙는다 |

화면 카드의 요약은 태그를 걷은 본문으로 만든다(`data_tags.strip_tags`).

명제는 턴 앞에 싣지 않는다(명제 지도는 APP-764 에서 지웠다 — 턴마다 회의 피드를 처음부터 읽었다). `proposals_search`(우리 DB)로
찾고 `proposal_open` 이 판 이력과 인용 발화 앞뒤 전사를 읽는다. 피드는 턴 캐시(`TurnScopedContext.read_proposals`)가 회의마다
한 번만 읽는다. 단계 줄은 번호표가 기억한 종류·내용으로 「결정 ‘…’ 이력 보기」를 쓴다(`ToolSpec.describe`).

`Binding.visible()`이 **연동 안 된 provider의 핸드오프와 선택 프로젝트가 없는 턴의 지식 탐색을 아예 안 보여준다.**
없는 것을 부르고 실패하는 것보다 낫다.

값은 [`profiles.yml`](../../src/heymoa/infrastructure/policies/profiles.yml)이 갖는다. 여기 옮겨 적지 않는다.

## 회의 읽기 — 대상별 도구

질의 대상의 종류마다 길이 다르고, 각 길은 server 계약의 조회와 우리 색인만 쓴다.

| 대상 | 무엇을 묻나 | 도구 | 쓰는 조회 |
|---|---|---|---|
| 회의 분석 | 결론·결정·할 일·누가 맡았나 | `meeting_summary(note)` | server meeting-review/summary의 저장 요약. 전사 context는 읽지 않는다 |
| 명제 | 회의 중 정리된 결정·할 일·쟁점, 상태, 번복 | `proposals_search(queries, notes?)` · `proposal_open(item)` | 우리 명제 색인(`candidate_index`, 의미+표면 RRF)의 ID·판 후보 → v2 원본 조건 검사. `proposal_open`으로 이력을 요청했을 때만 명제 피드와 인용 전사 구간 |
| 전사 | 누가 무슨 말을 했나, 원문, 분석에 없는 세부 | `transcripts_search(queries, notes?)` · `transcript_hop(note, at, looking_for)` | 우리 전사 색인(`transcript_units`, 정책 `TRANSCRIPT_SEARCH` 의 벡터+트라이그램 RRF) → 조각마다 후보 줄 하나. 열기는 server note context 의 전사(검색이 읽어 둔 캐시) |
| 승인 지식 | 승인된 결정·할 일·관계 | `workspace_project_knowledge` · `workspace_project_item` · `workspace_knowledge_relations` | server v2 승인 목록·직접 항목·부분 그래프 |

검색 둘은 질의 1~3개를 받아 질의마다 찾고 RRF 로 합친다(`application/services/rank_fusion.fuse_lists`). 전사 검색은
찾은 조각을 그 회의 전사의 줄로 되짚어(시작 시각과 본문 앞부분이 같은 줄) 그중 질의 낱말과 가장 많이 겹치는 줄
하나(같으면 앞 줄)를 `[N1 83:00] 화자: 말` 로 싣고(`services/passages.pick_lines`, 줄 길이 `found_line_chars`),
회의마다 관련도 순서로 둔다. 조각 통째에 앞뒤 줄을 붙이던 대목은 상한에 넷만 실려 정답이 밀려서 줄였다. 앞뒤 맥락은
`transcript_hop` 이 그 시각에 말하던 줄과 앞뒤 `hop_window_lines` 줄을 늘 싣고(`services/passages.open_windows`), 같은 회의에서
`looking_for` 로 찾은 줄 중 그 구간 밖의 것을 `hop_neighbors` 개까지 붙인다. 모델이 그 줄에서 다음 시각을 고른다.
맞출 수 없는 조각은 조각 본문을 한 줄로 싣는다. 글자 상한에 걸린 줄은 「N개 줄은 싣지 않았다」로 알린다. `notes` 로 좁힌
회의에서 0건이면 색인이 있는지 보고(`TranscriptSearch.find_indexed_notes`) 없으면 「색인이 아직 없다」로 알린다 —
0건을 「그런 말이 없었다」로 읽으면 색인 전 회의에서 거짓 부재가 된다.

---

# 빈 곳

지금 없는 것과, 없어도 되는 이유 또는 채울 신호다.

| 빈 곳 | 지금 | 채울 신호 |
|---|---|---|
| **오케스트레이터 레벨의 반복 탈출** | provider 루프에는 `exits.is_repeating`이 있고 직결·탐색 도구에는 지문 중복 판정이 있다. **handoff·위임 반복은 아무것도 안 막는다** — 같은 `(provider, intent, task)`나 같은 goal 을 반복 호출하면 `recursion_limit`까지 루프가 매번 새로 돈다 (`prep`이 이력을 비우므로 하위 agent 는 반복을 모른다). 지시문이 「같은 goal 로 다시 맡기지 않는다」로만 막는다 | 턴당 `delegations` 가 계측에서 튀면 |
| **지도의 예산** | `history.fold_history`는 `messages`만 접는다. 지도는 전사를 안 싣지만 노트 목록과 승인 항목 색인은 워크스페이스·프로젝트가 커질수록 는다 | 큰 워크스페이스에서 턴 앞 토큰이 튀면 |
| **`output_schema`** | 채팅 그래프가 안 건다. 이력 전체가 매번 그래프 출력과 trace에 실린다 | 관측 비용이나 trace 크기가 문제되면 |
| **탐색 agent 사이의 시간 겹침** | 탐색 둘이 함께 돌면 한쪽의 `model` 구간과 다른 쪽의 `tool` 구간이 겹쳐 단계 시간 합이 총소요를 넘을 수 있다(`residual_ms` 음수) | 단계별 시간으로 병목을 판정해야 할 때 탐색 agent 별 구간으로 가른다 |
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
| `application/services/chat/chat_message_service.py` | `resolve` | `resolve_approval` |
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
