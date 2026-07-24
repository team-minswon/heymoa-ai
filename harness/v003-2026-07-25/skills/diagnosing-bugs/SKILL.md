---
name: diagnosing-bugs
description: Use when a bug, test failure, or unexpected behavior needs a fixed reproduce-minimize-hypothesize-instrument-fix procedure before proposing a fix
---

# 버그 진단

버그·테스트 실패·예상 밖 동작을 만나면, 수정을 제안하기 전에 재현→최소화→가설→계측→수정을
거칩니다. 이 skill은 그 절차의 원본을 갖지 않습니다. 이 레포 고유의 재현 팁만 그 위에
얹습니다.

## 절차는 systematic-debugging에 있다

재현→최소화→가설→계측→수정의 순서와 각 단계에서 확인할 것은
`superpowers:systematic-debugging`에 있습니다. 여기서 다시 적지 않고 링크합니다. 같은
이름으로 덮어쓰지 않는 이유는 절차가 그대로 겹치고, 이 레포 고유는 재현 팁뿐이기
때문입니다. superpowers 절차가 이 레포와 크게 어긋나는 날이 오면 그때 덮어씁니다.

## 이 레포 고유 재현 팁

| 무엇 | 어떻게 재현하나 |
|---|---|
| DB | `TEST_DATABASE_URL`로 같은 DB를 재사용하면 지난 행 때문에 두 번째 실행부터 깨집니다. 두 번 돌려 재현합니다. 외부 자원은 testcontainers로 세웁니다 |
| LangGraph·SSE | 그래프 상태·checkpointer·SSE 스트림 버그는 이벤트 순서를 캡처해 최소 재현으로 줄입니다 |
| eval | `pytest -m eval`은 과금됩니다. **재현에 한 번, 수정 뒤 검증에 한 번**까지입니다. 그 이상은 임계값을 실험으로 맞추는 것이라 멈춥니다. 매 실행의 결과를 기록합니다 |

## 하지 않는 것

- 증상만 패치하기 (근본 원인까지 내려갑니다)
- 재현 없이 수정하기
- systematic-debugging의 절차를 여기 다시 서술하기
