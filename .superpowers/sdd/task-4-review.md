# APP-79 리뷰 — 쓰기 도구 승인 흐름 + 외부 도구

판정: **반려**

승인 게이트 자체는 **뚫리지 않습니다.** 여러 번 재현했고 뚫는 경로를 못 찾았습니다.
반려 사유는 다른 둘입니다 — **계약 이벤트 2종이 발행되지 않고**, **승인이 실제로
도착하는 경로가 테스트로 하나도 안 지켜집니다**(레지스트리를 통째로 죽여도 전부 초록).

전부 명령으로 재현했습니다. 추측은 "추측"이라고 적었습니다.

```mermaid
sequenceDiagram
    autonumber
    participant S as heymoa-server
    participant M as SSE 스트림<br/>`stream()`
    participant R as 레지스트리
    participant G as LangGraph

    M-->>S: tool_approval_request
    Note over M,R: ① 여기서 `wait()`가 **아직 등록 전**입니다<br/>실측: pending=set(), resolve()=False
    S->>R: POST approvals/{id}
    R-->>S: **404**
    M->>R: wait() — 이제야 등록
    Note over M,R: 승인이 영영 안 옵니다.<br/>300초 뒤 타임아웃 → REJECTED
    R-->>M: REJECTED
    M-->>S: tool_approval_resolved
    M->>G: Command(resume)
    G-->>M: 도구 실행됨
    Note over M,S: ② `tool_call_start`·`tool_call_result`가<br/>**한 번도 안 나갑니다**
    M-->>S: message_end
```

---

## 지적

### ① 계약 8종 중 2종이 발행되지 않습니다 (차단)

**무엇이 잘못됐나** — `tool_call_start`·`tool_call_result`를 아무도 yield하지 않습니다.
`ToolStarted`/`ToolFinished` 도메인 이벤트도, mapper의 두 줄도 다 만들어 뒀는데
`graph.py`가 부르지 않습니다.

**어떻게 터지나** — 승인을 실제로 보내서 `linear.create_issue`가 진짜 실행된 스트림의
이벤트 전량입니다 (probe 실측):

```
['message_start', 'tool_approval_request', 'tool_approval_resolved',
 'token', 'token', 'message_end']
```

도구가 돌았는데 `tool_call_start`도 `tool_call_result`도 없습니다. 401을 돌려주는
대역으로 바꿔도 같습니다 — 계약이 "도구 토큰 만료(401)도 이 이벤트(status=error)로
전달된다"고 못박은 경로가 **아예 존재하지 않습니다.** web은 도구가 돌았다는 사실도,
성공/실패도, 생성된 이슈의 `url`도 못 받습니다.

spec의 "이벤트 넷이 추가됩니다 … 여기서 계약의 8종이 다 찹니다"와 테스트 표의
"도구 401이 스트림을 안 끊습니다 | `tool_call_result{status: error}` 뒤 `message_end`"가
둘 다 사실이 아닙니다. 그 테스트는 파일에 없습니다.

**왜 그렇게 되나** — 발행 지점이 0입니다.

```
$ grep -rn "ToolStarted\|ToolFinished" src/heymoa_ai/infrastructure/
(출력 없음)
```

`_tools` 노드는 그래프 안이라 스트림으로 직접 yield할 수 없고, `stream_mode="messages"`
하나만 켜서 노드 update가 안 흘러옵니다. `interrupt`를 `aget_state`로 잡은 것과 같은
방식(astream 종료 후 상태를 읽어 새 `ToolMessage`를 이벤트로 변환)이나, `_tools`가
결과를 큐로 넘기는 방식 중 하나가 필요합니다. **구조 결정이 남아 있어서 반려입니다.**

---

### ② 승인이 도착하는 경로가 테스트로 하나도 안 지켜집니다 (차단)

**무엇이 잘못됐나** — `test_tool_approval.py`의 7개 테스트가 전부 **타임아웃 경로**만
탑니다. APPROVED 경로는 커버리지 0입니다.

**어떻게 터지나** — `InProcessApprovalRegistry.resolve`를 통째로 `return False`로
바꿔도 전부 초록입니다. 승인 API가 아무 일도 안 하게 만들었는데 아무도 안 잡습니다.

```
$ # resolve() 본문을 `return False`로 치환
$ VIRTUAL_ENV= uv run pytest tests/integration/test_tool_approval.py -q
7 passed in 5.46s
```

**왜 그렇게 되나** — `_run`이 SSE를 읽다가 `tool_approval_request`를 보면 그 자리에서
승인을 POST하는데, `ASGITransport`가 응답을 통째로 버퍼링해서 **그 시점엔 이미 턴이
끝나 있습니다.** probe로 재현했습니다:

```
first_line_at=0.68s   POST_STATUSES=[404]   external=[]
```

(`approval_timeout_seconds=0.3`이라 0.3초에 타임아웃 → REJECTED로 턴 종료 → 0.68초에
버퍼가 한꺼번에 도착 → POST는 404.)

그래서 `test_거절하면_실행_없이_대화가_이어진다`는 이름과 달리
`test_타임아웃은_거절이고_message_end로_끝난다`의 사본입니다. 둘 다 같은 것을 봅니다.

`decisions.md`가 바로 이 문제 때문에 `InProcessApprovalRegistry.pending`을 공개했다고
적었는데, **테스트가 `pending`을 쓰지 않습니다.** 쓰면 됩니다 — 제가 `pending`을
폴링하는 승인자 태스크를 붙여 probe를 돌리니 정상 동작했습니다:

```
sent=['c1:204']  external=['https://api.linear.app/graphql']
kinds=[message_start, tool_approval_request, tool_approval_resolved, token, token, message_end]
```

최소한 이 둘이 필요합니다.
- **승인하면 외부 도구가 정확히 1회 호출된다** (`external.calls`가 비지 않음을 assert)
- **거절 응답이 실제로 레지스트리를 깨운다** (`resolve()` 반환값 204, 타임아웃 아님)

---

### ③ `wait()` 등록이 이벤트 발행보다 늦습니다 — 레이스 (중대)

**무엇이 잘못됐나** — `graph.py`가 `yield ApprovalRequested(...)`를 먼저 하고
그 다음에 `await self._approvals.wait(...)`를 부릅니다. 그 사이에 승인이 도착하면
`resolve()`가 `False`를 돌려줍니다.

**어떻게 터지나** — 소비자가 `ApprovalRequested`를 받은 바로 그 시점의 상태를 찍었습니다:

```
resolve_returned=False   pending_at_that_moment=set()
```

운영에서는 `StreamingResponse`의 `await send(...)`가 백프레셔로 늦어지면 그 창이
벌어집니다. server가 승인을 보내면 **404를 받고**, 우리 쪽 스트림은 그걸 모른 채
`approval_timeout_seconds`(운영 기본 300초)를 다 기다린 뒤 REJECTED로 끝냅니다.
유저는 승인 버튼을 눌렀는데 5분 뒤 "거절됨"을 봅니다.

창이 얼마나 자주 벌어지는지는 **추측입니다** — 보통은 제너레이터가 즉시 재개돼서 안
벌어집니다. 다만 확률이 0이 아니고, 고치는 비용이 거의 없습니다.

**왜 그렇게 되나** — `graph.py` `stream()`의 순서입니다. `wait`을 등록과 대기 두 단계로
쪼개서 yield **전에** 등록하거나, `resolve`가 아직 대기자가 없는 id의 결정을 짧게
보관하면 사라집니다.

---

### ④ `chatId` 락이 승인 대기 내내 잡혀 있습니다 (중대)

**무엇이 잘못됐나** — `SendChatMessage.__call__`이 `async with self._locks[chat_id]`로
스트림 전체를 감쌉니다. 승인 대기가 그 안에 들어 있습니다.

**어떻게 터지나** — 공유 회의 챗봇에서 A가 승인 카드를 방치하면, B가 보낸 메시지는
**최대 300초 동안 이벤트를 하나도 못 받습니다.** `message_start`조차 안 나갑니다 —
락이 `stream()` 진입 전에 걸리기 때문입니다. B의 화면에서는 그냥 멈춘 것으로 보입니다.
`meeting` profile이 붙는 이 이슈에서 처음 실현되는 조합입니다.

**왜 그렇게 되나** — `application/use_cases/send_chat_message.py:26`. 락 자체는 맞는
결정이지만(checkpoint 동시 쓰기 방지), 승인 대기까지 감쌀 필요는 없습니다.

덧붙여 `test_동시에_두_턴이_안_겹친다`의 docstring이 "`chatId` 잠금이 **승인 대기 중에도**
유지되는지 봅니다"라고 적었는데, 그 테스트는 승인이 전혀 없는 가짜 `_Slow` agent를
씁니다. 승인 대기 중의 동작은 검사되지 않습니다.

---

### ⑤ Linear 요청에 `Bearer`가 빠졌습니다 (중간)

**무엇이 잘못됐나** — `external.py:_token`이 돌려준 값을 그대로 `Authorization`에 넣습니다.
같은 파일의 GitHub 쪽은 `f"Bearer {...}"`를 붙입니다.

**어떻게 터지나** — 실제로 나가는 헤더를 찍었습니다:

```
auth=['linear-token-do-not-persist']
```

`toolCredentials`가 APP-104의 워크스페이스 OAuth access token이면 Linear는
`Authorization: Bearer <token>`을 요구합니다. 그러면 **모든 Linear 호출이 401**이 되고,
승인까지 받은 이슈 생성이 "연동이 만료됐습니다"로 끝납니다. `_External` 대역이 헤더를
안 보고 200을 돌려줘서 테스트가 못 잡습니다.

Linear personal API key라면 raw도 통합니다 — 어느 쪽 토큰이 오는지는 확인 못 했습니다.
**추측입니다.** heymoa-server의 `ToolCredentialsHandler.buildForWorkspace`가 무엇을
넣는지 확인하고 맞추면 됩니다.

---

### ⑥ 승인 재개가 `chatId`를 무시합니다 (중간)

**무엇이 잘못됐나** — `agent_chats.py:resolve_approval`이 `chatId`를 로그에만 쓰고,
`approvals.resolve(approvalId, ...)`에는 안 넘깁니다. 레지스트리 키도 `approvalId`
하나뿐입니다.

**어떻게 터지나** — `approvalId`가 tool_call id와 같은 값입니다(`_approve`의
`f"{call['id']}"`). 두 chat이 같은 tool_call id를 동시에 갖고 있으면, chat A 경로로 온
승인이 chat B의 대기를 깨웁니다. **실제 OpenAI id는 24자 랜덤이라 확률이 사실상
0입니다** — 다만 provider가 바뀌거나 server가 경로를 잘못 조합했을 때 우리가 못 걸러줍니다.

**왜 그렇게 되나** — 키를 `(chat_id, approval_id)`로 바꾸면 한 줄입니다. 지금은 우리가
`chatId`를 받아놓고 안 쓰는 상태라 계약이 준 정보를 버리고 있습니다.

---

### ⑦ checkpointer가 없으면 쓰기 요청이 조용히 빈 답으로 끝납니다 (낮음)

`checkpointer=None`으로 agent를 만들고 write 도구를 부르게 하면:

```
EVENTS: ['TurnStarted', 'TurnFinished']   EXTERNAL CALLS: []
```

**실행은 안 되니 게이트는 안 뚫립니다.** 다만 `error`도 `tool_approval_request`도 없이
빈 `message_end`가 나갑니다. `_can_interrupt`가 False라 `interrupt`가 삼켜집니다.
운영 경로는 항상 checkpointer가 있어서 지금은 안 납니다 — 그래도 `error`로 끝내는 편이
낫습니다.

---

### ⑧ 문서가 이 PR로 거짓이 됐습니다 (낮음)

| 어디 | 무엇이 틀렸나 |
|---|---|
| `graph.py` 파일 docstring | "**노드가 하나입니다.** 도구가 없어서 루프도 없습니다" — 노드 둘에 루프가 있습니다 (APP-108부터 틀렸습니다) |
| `registry.py` 파일 docstring | "`kind`와 `credential`은 이 이슈에서 쓰이지 않습니다" — 이 PR이 둘 다 씁니다 |
| `registry.py:tools_for` docstring | "지금은 `credential`이 있는 도구가 없어서 이 필터가 항상 통과" — 셋이 생겼습니다 |
| `schemas/agent_chats.py:chatKind` | "**지금은 받기만 합니다** — `meeting` profile은 APP-79입니다" |
| `external.py:22` | `TIMEOUT = 15.0`이 아무 데서도 안 쓰입니다. 실제 값은 `types.py`에 하드코딩돼 있습니다 |
| `tests/unit/test_chat_events.py` | `test_계약의_여섯_이벤트가_전부_있다` — 이제 8종인데 승인 2종이 목록에 없습니다 |

---

## 확인했고 문제 없는 것

**승인 게이트는 제가 찾은 어느 경로로도 안 뚫립니다.** 다음을 전부 실행해서 봤습니다.

| 무엇을 봤나 | 결과 |
|---|---|
| **재개 시 승인을 두 번 묻나** | 안 묻습니다. write 두 개 실측: `c1` 요청→승인→`c2` 요청→승인, 외부 호출 정확히 2회. resume 값이 checkpoint의 RESUME write로 누적돼서 재실행 때 앞선 `interrupt()`가 저장된 값을 그대로 돌려줍니다 |
| **`interrupt()`를 여러 번 부르면** | 라운드가 하나씩 늘어납니다. `_tools`가 모든 write에 대해 리스트 컴프리헨션으로 `_approve`를 먼저 다 부르고, 그 뒤에야 `ToolNode`를 돌립니다 — **미결 승인이 하나라도 있으면 아무것도 실행되지 않습니다** |
| **read+write 혼합** | read도 승인 전엔 안 돕니다(위와 같은 이유). 거절 후 재실행에서 read만 실행됩니다. 중복 실행 없습니다 |
| **승인 전 외부 호출 0회** | `external.calls == []` — 모든 미승인 경로에서 확인 |
| **`model_copy(update=…)`가 checkpoint와 어긋나나** | 어긋나지 않습니다. trimmed 메시지를 state로 **반환하지 않고** `ToolNode` 입력으로만 씁니다. checkpoint의 AIMessage는 tool_calls를 전부 갖고 있고, 거절된 call마다 별도 `ToolMessage`를 넣어서 tool_call ↔ ToolMessage 짝이 전부 맞습니다 (짝이 깨지면 다음 턴 OpenAI 호출이 400) |
| **게이트가 바인딩이 아니라 실행 노드에 있나** | `_tools`에 있습니다. 모델이 이름을 지어내도 `WRITE_TOOLS` 이름이면 걸리고, 아니면 `ToolNode`가 에러를 냅니다 |
| **타임아웃 후 늦게 온 승인** | 404입니다. `wait`의 `finally`가 `pop`해서 만료된 id가 안 남습니다 |
| **클라이언트가 끊기면 Future 정리** | 정리됩니다. `finally`는 `CancelledError`에도 돕니다 |
| **중복 resolve** | 두 번째는 `future.done()`으로 걸려 404 |
| **checkpoint에 외부 토큰** | 없습니다. 그리고 그 테스트는 **이빨이 있습니다** — `configurable`에 토큰을 넣는 변형을 실제로 넣으니 빨갛게 실패했습니다 |
| **로그로 새는 크리덴셜** | 없습니다. `send_message`는 `sorted(payload.toolCredentials)`로 키만 찍고, `_post`의 예외 처리는 `type(exc).__name__`만 돌려줍니다 (URL·토큰·본문 없음) |
| **`excludes_current_note`가 모델 손에 안 닿나** | `runtime.context`에 있습니다. 도구 인자가 아닙니다 |
| **승인 엔드포인트 계약** | 204/404, `ResolveToolApprovalRequest.decision` enum 일치 |
| **`ToolApprovalRequest`/`Resolved` 필드** | asyncapi와 일치합니다 (required·optional·enum 전부) |
| **`(chatKind, scope)` → profile** | 계약이 적은 세 조합 그대로입니다. `(shared, workspace)`도 테스트에 추가됐습니다 |

검사 명령은 전부 초록입니다.

```
uv run ruff check .                → []
uv run mypy                        → No issues found
uv run lint-imports                → 2 kept, 0 broken
uv run pytest                      → 162 passed, 3 skipped
```

---

## 고치는 순서 제안

```mermaid
flowchart LR
    A["① 이벤트 2종 발행<br/>구조 결정 필요"] --> B["② 승인 도착 테스트<br/>`pending` 폴링"]
    B --> C["③ wait 등록을<br/>yield 앞으로"]
    C --> D["④ 락에서<br/>승인 대기 빼기"]
    D --> E["⑤ Bearer<br/>⑥ chatId 키<br/>⑧ 문서"]
```

①과 ②만 막습니다. ③④는 같이 하는 게 싸고, ⑤⑥⑧은 한 줄씩입니다.
