# APP-165 구현 계획

```mermaid
flowchart LR
    T1[`claim` 추가\n`linear.py`] --> T2[work 루프에\n선점 배선\n`__main__.py`] --> T3[검사 4종\n2회 실행]
```

## Task 1 — `LinearClient.claim` (`scripts/harness_loop/linear.py`)

```
def claim(self, identifier: str) -> bool
```

- `_resolve(identifier)`로 fresh 노드를 얻는다 (상태와 team states를 한 번에)
- `node["state"]["name"] != "Todo"` → `False` (다른 run이 잡은 것)
- Todo면 `_UPDATE_MUTATION`으로 In Progress 전이, 실패 시 `LinearError`, 성공 시 `True`
- 참고: `_ISSUES_QUERY`가 `state { name }`을 이미 내려주므로 쿼리 변경 없음

테스트(`tests/harness_loop/test_linear.py`): 기존 mock transport 패턴 재사용.
Todo → 전이 호출되고 True / In Progress → 전이 없이 False.

## Task 2 — work 루프 배선 (`scripts/harness_loop/__main__.py`)

- `LinearPort`에 `def claim(self, identifier: str) -> bool: ...` 추가
- `work()`에서 `runner` 호출 **전에**:
  - `claim` 예외 → `log.exception`, `skipped.add`, `continue`
  - `False` → `log.info`(다른 run이 잡음), `skipped.add`, `continue`
  - 둘 다 `results`에 세지 않는다 (limit을 소모하지 않는다)
- 실패 시 Todo 복귀(기존 코드)는 그대로 — 그게 선점 해제다

테스트(`tests/harness_loop/test_main.py`): `FakeLinear`에 `claim` 추가(기본 True, 기록).

- claim이 False인 이슈는 runner가 뜨지 않고 다음 이슈로 넘어간다
- claim이 예외를 던져도 루프가 계속된다
- runner 실행 전에 claim이 먼저 불린다 (순서)
- 기존 테스트의 FakeLinear 갱신

## Task 3 — 검사

`ruff check` · `mypy` · `lint-imports` · `pytest` (pytest는 2회). 프롬프트 무변경이라
`-m eval`은 안 돌린다.
