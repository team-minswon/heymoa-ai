# APP-274 SSE 이벤트 정의의 단일화

## 무엇이 문제였나

이벤트 하나를 더하려면 파일 셋을 고쳤고, 셋을 잇는 유일한 끈이 손으로 쓴 `match` 여덟 절이었다.
하나를 빠뜨리면 **그 이벤트를 처음 흘리는 런타임까지 안 드러난다.**

```mermaid
flowchart LR
    A["`domain/entities/chat.py`<br/>dataclass"] --> C["`mappers/chat_events.py`<br/>match 절 8개"]
    B["`schemas/chat_events.py`<br/>wire 모델"] --> C
    C --> D["SSE 프레임"]
    style C fill:#fdd
```

## 어떻게 잇나

**wire 모델이 자기 도메인 이벤트를 선언한다.** presentation은 domain을 import할 수 있으니
레이어 계약을 안 깬다. 매퍼는 그 선언을 읽어 기계적으로 옮긴다.

```mermaid
flowchart LR
    A["`domain` dataclass<br/>snake_case"] --> M["매퍼<br/>고칠 일 없음"]
    B["wire 모델<br/>`source = TurnStarted`"] --> M
    M --> D["SSE 프레임"]
```

필드 이름은 snake → camel 변환 하나로 전부 맞는다. 여덟 이벤트를 다 확인했다
(`chat_id`→`chatId`, `tool_call_id`→`toolCallId`, `approval_id`→`approvalId`, 나머지는 단어 하나).

**이벤트 이름은 기계 변환이 안 된다.** `TurnStarted`→`message_start`,
`TurnFinished`→`message_end`, `TurnFailed`→`error`. 그래서 이름은 wire 모델이
`Literal`로 이미 들고 있는 것을 그대로 쓴다.

## 파일 셋이 둘이 된다

| 무엇 | 전 | 후 |
|---|---|---|
| domain dataclass | 고침 | 고침 |
| wire 모델 | 고침 | 고침 (`source` 한 줄 추가) |
| 매퍼 | **고침 (match 절)** | **안 고침** |

**하나까지는 못 줄인다.** domain 이벤트와 wire 모델을 합치려면 domain이 camelCase 계약
필드명을 알아야 하고, 그건 `lint-imports`가 막는 방향은 아니지만 domain을 계약에 묶는다.
줄일 수 있는 것은 "빠뜨리면 런타임까지 안 드러나는 세 번째 자리"였고 그건 없앴다.

## 빠뜨리면 잡히나

`test_도메인_이벤트마다_wire_짝이_있다`가 두 union을 대조한다. 확인했다 —
도메인 이벤트를 하나 더하고 wire 짝을 안 만들면 이 테스트가 실패한다.

## 계약 대조가 선행 조건이었다

기존 테스트는 여덟 이름을 **테스트 파일에 하드코딩**해서 비교했다. 계약이 바뀌어도 안 깨진다.
`test_chat_event_contract.py`를 새로 세워 `../docs`의 `origin/main`에서 asyncapi를 읽어
대조한다 — 이름, 필드 집합, optional 여부까지.

## 성공 기준

- 새 이벤트를 더할 때 매퍼를 안 고친다
- 계약의 여덟 이벤트가 계약 원본과 대조된다
- 이벤트를 하나 빠뜨리면 테스트가 실패한다 (실제로 확인)
- 네 검사 통과, pytest 2회
