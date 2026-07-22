# 쓰기 도구 승인 흐름 + 외부 도구

이슈: APP-79 (상위 [챗봇 agent 설계](../APP-102-chat-agent/spec.md) ⑤⑥)

APP-108이 도구 루프를 놨습니다. **이 이슈는 그 루프에 게이트를 겁니다.**

## 확인한 것 셋

| 단정 | 실제 | 어떻게 |
|---|---|---|
| `interrupt()`가 스트림에 나온다 | **`messages` 모드에는 안 나옵니다.** `updates`의 `__interrupt__`에만 있습니다 | 두 모드를 같이 켜고 찍었습니다 |
| 그래서 `updates`를 켜야 한다 | **아닙니다.** astream이 끝난 뒤 `aget_state(config).interrupts`로 잡힙니다 | 같은 실험에서 확인했습니다 |
| 재개는 `Command(resume=…)` | 맞습니다. 재개하면 노드가 처음부터 다시 돌고 `interrupt()`가 그 값을 돌려줍니다 | 재개 후 `결정=APPROVED`가 나왔습니다 |

두 번째 덕분에 **APP-76의 "스트림 모드는 `messages` 하나" 결정을 안 뒤집습니다.**
같은 텍스트가 두 경로로 들어오는 문제가 생기지 않습니다.

세 번째에 함정이 있습니다. **`interrupt()` 뒤의 코드는 재개 때 다시 실행됩니다** —
노드가 통째로 재실행되기 때문입니다. 그래서 승인 전에 부수효과를 두면 두 번 일어납니다.

## 흐름

```mermaid
sequenceDiagram
    autonumber
    participant S as heymoa-server
    participant M as POST …/messages<br/>(SSE 열림)
    participant G as LangGraph
    participant R as 승인 레지스트리
    participant V as POST …/approvals/{id}

    M->>G: astream
    G-->>M: 스트림 종료 + interrupts
    M-->>S: tool_approval_request
    M->>R: await Future[approvalId]
    Note over M,R: 스트림은 열린 채<br/>타임아웃 있습니다

    S->>V: 승인/거절
    V->>R: Future 해소
    V-->>S: 204

    R-->>M: decision
    M-->>S: tool_approval_resolved
    M->>G: astream(Command(resume=decision))
    G-->>M: 도구 실행 → tool_call_result → 토큰 → message_end
```

## 갈리는 지점 여섯

### ① 게이트는 실행 노드에 겁니다

APP-108 리뷰가 남긴 결론입니다. `bind_tools` 단계에 걸면 **모델이 이름을 지어내 부르는 경로로
그대로 우회됩니다** — `ToolNode`는 이름이 틀리면 등록된 도구 목록 전체를 알려줍니다.

`_tools` 노드가 tool_call을 하나씩 보고 `ToolSpec.kind == "write"`면 `interrupt()`를 부릅니다.

### ② 승인 전에 외부 호출이 0회여야 합니다

```mermaid
flowchart TB
    T["`_tools` 노드"] --> L{"이 tool_call의<br/>kind가 write인가"}
    L -->|"read"| X["바로 실행"]
    L -->|"write"| I["**interrupt()**<br/>노드가 여기서 멈춥니다"]
    I --> D{"재개된 결정"}
    D -->|"APPROVED"| X
    D -->|"REJECTED"| N["실행 안 함<br/>ToolMessage로 거절을 알림"]
```

**`interrupt()`를 도구 실행보다 앞에 둡니다.** 뒤에 두면 이미 이슈가 생긴 뒤에 승인을 묻습니다.

### ③ 승인 레지스트리는 in-process입니다

두 요청이 다른 인스턴스로 가면 승인이 영영 안 옵니다. `InProcessQueue`와 같은 제약이고
같은 방식으로 port 뒤에 둡니다.

```python
# ponytail: 단일 인스턴스 전제입니다. 인스턴스가 둘 이상이면 Redis pub/sub으로 교체합니다
```

**타임아웃 만료는 거절입니다.** `error`가 아니라 `message_end`로 정상 종료합니다 — 계약이 그렇게 정했습니다.

### ④ `approvalId`를 누가 만드나 — 우리입니다

server가 모르는 값이라 우리가 만들어 `tool_approval_request`로 알립니다.
`interrupt()`의 payload에 담아 checkpoint에 남깁니다 — **재개 요청이 다른 요청이라
메모리에만 두면 못 찾습니다.**

### ⑤ `meeting` profile을 켭니다

`chatKind`가 드디어 값을 갖습니다. APP-76이 받아만 두던 필드입니다.

| `chatKind` | `scope` | profile |
|---|---|---|
| `shared` | `note` | **`meeting`** (신규) |
| `personal` | `note` | `note` |
| `personal` | `workspace` | `workspace` |

`meeting`은 현재 노트 전사를 매 턴 주입하고 **도구도 씁니다** — 회의 중 이슈 생성이 그 profile의 핵심입니다.
검색에서 현재 노트를 빼는 것은 `runtime.context`로 거릅니다. 모델이 뒤집을 수 없어야 합니다.

### ⑥ 외부 도구는 HTTP 한 번씩입니다

| 도구 | kind | credential |
|---|---|---|
| `linear.search_issues` | read | `linear` |
| `linear.create_issue` | **write** | `linear` |
| `github.create_issue` | **write** | `github` |

**401은 스트림을 안 끊습니다.** `tool_call_result{status: error}`로 내보내고 agent가 답을 이어갑니다.
다음 요청에 server가 새 토큰을 주면 자연 복구됩니다.

## 이벤트 넷이 추가됩니다

APP-76이 4종을 놨고 여기서 계약의 8종이 다 찹니다.

| 출처 | 도메인 이벤트 | wire |
|---|---|---|
| `_tools` 진입 | `ToolStarted` | `tool_call_start` |
| `interrupts` | `ApprovalRequested` | `tool_approval_request` |
| 레지스트리 해소 | `ApprovalResolved` | `tool_approval_resolved` |
| 도구 반환 | `ToolFinished` | `tool_call_result` |

## 테스트

| 무엇을 지키나 | 어떻게 |
|---|---|
| **승인 전 외부 호출 0회** | 쓰기 도구를 부르게 하고 승인 없이 끝낸 뒤 mock 호출 수 assert |
| **거절하면 실행 안 되고 대화가 이어집니다** | `message_end`로 끝나는지 |
| **타임아웃도 `message_end`입니다** | `error`가 아님을 assert. 계약이 그렇게 정했습니다 |
| 조회 도구는 승인 없이 실행됩니다 | 승인 이벤트가 안 나오는지 |
| checkpoint에 토큰이 없습니다 | 실제 행에서 UTF-8 바이트로 |
| 도구 401이 스트림을 안 끊습니다 | `tool_call_result{status: error}` 뒤 `message_end` |

**E2E는 못 만듭니다.** APP-105·APP-107이 아직입니다 — 승인을 보낼 상대가 없습니다.

## 되돌리는 조건

| 결정 | 뒤집을 때 |
|---|---|
| 레지스트리가 in-process | 인스턴스가 둘 이상이면 Redis pub/sub |
| `aget_state`로 interrupt를 잡음 | `updates` 모드가 다른 이유로 필요해지면 거기서 같이 봅니다 |
| 승인 타임아웃 | 유저가 못 따라가면 늘립니다 |
