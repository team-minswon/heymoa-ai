# 테스트 규칙

테스트를 어떻게 쓰는지(단언 하나, 독립, 읽히게)는 [`writing-code.md`](writing-code.md) 의
테스트 절이 갖습니다. 여기는 **이 레포에서 테스트를 돌리고 고를 때** 걸리는 것입니다.

## `-m` 에는 `not eval` 을 항상 붙입니다

`pytest -m` 을 직접 주면 `addopts` 의 `not eval` 이 풀려서 **과금되는 eval 이 같이
돕니다.** 마커를 줄 때는 `not eval` 을 반드시 같이 적습니다.

```bash
uv run pytest -m "not eval and not integration and not e2e"   # 단위만
uv run pytest -m "pair and not eval"                          # 짝 검사
```

## pair 는 조용히 건너뛰지 않습니다

pair 검사는 `heymoa-app:local` 이미지가 있어야 돕니다. 없으면 **큰 소리로 실패**해야
합니다 — 짝 검사가 사라진 것이 초록으로 보이면 안 됩니다. 계약 vocabulary, 도구 경로,
자격 증명 실패는 이 자리에서만 드러났습니다. skip 조건을 더하는 변경은 리뷰에서
막습니다.

## 목을 되읽는 테스트를 쓰지 않습니다

목에 넣은 값을 그대로 꺼내 단언하는 테스트, 프레임워크(FastAPI·SQLAlchemy·LangGraph)
자체의 동작을 검증하는 테스트는 쓰지 않습니다. 지키는 것이 없으면서 리팩터링만
막습니다. v005 이전에 이런 테스트를 걷어내는 이슈(APP-368~370)를 따로 팔 만큼
쌓였던 전례가 있습니다.

## 무엇을 덮을지는 tester 의 눈으로 고릅니다

정상 경로는 짠 사람이 이미 봤습니다. tester 가 더하는 것은 **실패 경로**입니다 —
도메인 거절, 계약 위반, 취소, 시간 초과, 경계값. 어느 갈래가 있는지는
[`contracts.md`](contracts.md)·[`concurrency.md`](concurrency.md) 의 분류가
목록이 됩니다.

## 검사 넷이 전부 초록이어야 PR 입니다

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```
