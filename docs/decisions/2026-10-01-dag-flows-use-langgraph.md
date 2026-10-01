---
date: 2026-10-01
scope: service
status: active
---

# 호출이 여럿인 흐름은 LangGraph 그래프로 짠다

모델·외부 호출이 여럿이거나 병렬·분기·사람 대기가 있는 흐름(DAG)은 LangGraph 그래프로 짠다.
호출 하나로 끝나는 것만 그래프 없이 둔다. 사용자 결정이다(2026-10-01, APP-603).

- 그래프는 `infrastructure/agent/` 에 두고 application 의 port 뒤에 숨긴다. use case 는 port 하나를
  부르고 결과 값을 받는다(`AgendaSummarizer` → `LangGraphAgendaSummarizer`).
- 노드는 application 의 순수 함수(안건 나누기·해석 정리·도입 후보·조립)와 모델 호출을 부르기만 한다.
  규칙이 노드 안으로 새면 그래프를 바꿀 때 규칙이 같이 흔들린다.
- 병렬은 `Send`, 동시 실행 상한은 run config 의 `max_concurrency` 가 갖는다. 손으로 짠 실행기를 두지 않는다.
  checkpointer 는 두지 않는다 — 한 번 돌고 끝나는 흐름이라 이어 갈 자리가 없다.
- 단위 하나의 실패·시간 초과는 노드 안에서 그 단위의 대체 결과로 바꾼다. LangGraph 1.2.9 의
  `add_node(error_handler=)` 는 한 단계에 태스크가 여럿이면 처리기를 거치지 않고 원래 예외로 run 전체를
  끝내고, `add_node(timeout=)` 이 내는 `NodeTimeoutError` 도 같은 길로 올라간다. 노드 단위 시간 초과는
  그래서 노드 안의 `asyncio.timeout` 이다. 동시 실행 상한의 자리를 얻은 뒤에 노드가 시작하므로 기다린
  시간은 단위 시간에 들지 않는다.

공통 맥락을 앞에, 지시문을 뒤에 두는 프롬프트 배치(캐시 접두)는 회의 분석 lane 을 그래프로 옮기는
이슈가 같이 정한다. 이 결정의 범위가 아니다.

## 지금 어디에 적용됐나

| 흐름 | 그래프 | 왜 |
|---|---|---|
| 회의 Summary 안건 경로 | 예 | 경계 → 해석(안건 단위 병렬)·종합 → 조립 |
| 회의 RELATIONS·EVALUATION·기존 SUMMARY | 아직 아님 | 호출이 여럿이라 기준 안이다. 전환 이슈로 옮긴다 |
| 프로젝트 개념 요약 | 아니오 | 호출 하나 |
| 실시간 분류 | 예 | 임베딩·색인·모델 세 호출. 노드는 순수 함수를 부른다(APP-452) |
| 채팅 | 예 | 모델이 무엇을 몇 번 부를지 정하는 순환 |

[2026-07-22 ADR](2026-07-22-analysis-execution-engine.md)의 결정 2(분석 fan-out 그래프)는 APP-298 에서
코드에서 사라졌고, 이 결정이 기준을 다시 세운다.

## 되돌리는 조건

- 그래프가 노드마다 application 함수 한 줄을 부르는 껍데기만 남고 LangGraph 기능(`Send`·병렬 단계·
  `max_concurrency`·checkpoint·interrupt)을 하나도 안 쓰게 되면 그 흐름은 `await` 몇 줄로 되돌린다.
- LangGraph 가 `error_handler` 를 병렬 단계에서도 처리기로 보내게 되면, 노드 안의 실패 처리와 시간 초과를
  `add_node(error_handler=, timeout=)` 로 옮긴다.
- 그래프 관측(Langfuse) 이 노드 단위로 쓸모가 없고 실행 비용만 보이면 기준을 「병렬이 있을 때만」으로 좁힌다.
