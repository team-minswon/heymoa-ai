# APP-261 판정 규칙의 domain 이관

## 착수 전에 이슈를 고쳐 썼다

이슈를 쓴 뒤 APP-267~270이 지나가서 대상 넷 중 둘의 사정이 달라졌다.

| 원래 대상 | 지금 | 판정 |
|---|---|---|
| `unusable_reason` · 정렬 | 그대로 wire 스키마 안 | **옮긴다** |
| `same_origin` | 그대로 `infrastructure/heymoa_server/` | **옮긴다** |
| `WRITE_TOOLS` | `ToolSpec.kind == "write"`에서 파생 | **취소** |
| `select_profile` | 그래프 노드가 부름 (APP-270) | **범위 축소** |

### `WRITE_TOOLS`를 취소한 이유

상수 목록이 아니라 SPECS에서 파생된다. "쓰기 도구는 승인을 받는다"가 이미 **데이터로**
표현돼 있고 provider가 쓰기 도구를 더하면 자동으로 들어온다.

`domain`으로 올리면 둘 중 하나가 된다 — 목록을 손으로 다시 적어 SPECS와 갈라지거나,
`domain`이 `ToolSpec`을 알게 되거나. 이슈가 걱정한 "바인딩과 실행이 갈라지는 것"을
파생이 이미 막고 있어서 옮기면 오히려 나빠진다.

### `select_profile`의 범위를 줄인 이유

판정은 domain 규칙이 맞지만 반환값 `AgentProfile`은 프롬프트와 도구 집합을 든
infrastructure 객체다. 그래서 domain은 **키까지만** 정하고 `PROFILES` 조회는 남긴다.

```mermaid
flowchart LR
    G["그래프 노드"] --> S["`select_profile`<br/>infrastructure"]
    S -->|"(chatKind, scope)"| D["`profile_key`<br/>domain"]
    D -->|"'meeting'"| S
    S -->|"PROFILES 조회"| P["AgentProfile<br/>프롬프트 · 도구"]
```

## 경계를 원시값으로 넘긴다

`unusable_reason`에 wire 모델을 통째로 넘기려면 domain이 그 모양을 알아야 하고,
Protocol을 세우면 wire 모델에 property를 덧대야 한다. 둘 다 과하다.

**시각 둘과 텍스트 하나만 넘긴다.** writing-code.md가 "경계를 넘는 것은 단순한 데이터
구조"라고 정한 그대로다.

## 옮긴 자리

```
domain/rules/
  transcript.py   unusable_reason · ordering_key · 사유 상수 셋
  chat.py         profile_key
  origin.py       same_origin (infrastructure에서 이동)
```

`origin.py`는 `urllib`만 쓴다. heymoa-server도 HTTP도 모르는 순수 규칙이라 이름만 남기고
그대로 옮겼다.

## 조심한 것

사유 문구 셋(`빈 세그먼트`·`음수 offset`·`시각 역전`)은 **로그 집계 키**다. 값을
`test_사유_문구는_로그_집계_키다`에 못박아서 바꾸면 테스트가 깨지게 했다.

## 성공 기준

- `domain`만 읽고 두 질문에 답할 수 있다 — `test_domain_rules.py`가 wire도 그래프도
  import하지 않고 검증한다
- 판정 규칙이 두 벌이 되지 않는다 (`grep`으로 확인: 판정 코드가 `domain/rules`에만 있다)
- 네 검사 통과, pytest 2회
