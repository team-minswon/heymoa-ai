# APP-1634 워커 표준과 graceful shutdown

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). PR은 `refactor/app-1632/heymoa-ai-refactor`로 간다.

## 모양

| 모양 | 약속 | 해당 |
|---|---|---|
| `Worker` | `run()`은 취소될 때까지 돈다 | 루프 지연 감시, 삭제 노트 sweep, live 워커 셋, 일반 큐 소비자 |
| `DrainingWorker` | `stop_intake()` 뒤 `run()`이 맡은 일을 자기 상한 안에 마치고 돌아온다 | 채팅 턴 실행기, 분석 큐 소비자 |

`WorkerSupervisor`(`container/workers.py`)가 등록된 워커를 띄우고 멈춘다. lane 단계는 등록만 하고, `workers` 단계가 `WorkerSupervisor()`에 들어간다.

```mermaid
sequenceDiagram
    participant W as WorkerSupervisor
    participant D as DrainingWorker들
    participant P as Worker들
    Note over W: 닫기 시작
    W->>D: stop_intake() 전부
    par
        W->>D: run() 끝나길 기다림 (각자 상한)
    and
        W->>P: cancel
    end
```

## 순서

| 단계 | 커밋 | 확인 |
|---|---|---|
| 1 | `WorkerSupervisor`·`Worker`·`DrainingWorker`. 띄우기는 `try` 안(실패해도 띄운 것까지 정리). 기존 `spawn`·`stop_workers`·`serving_turns`·`start_live_lane`을 대체 | 단위 테스트 |
| 2 | `TurnRunService.run()`·`stop_intake()`(감시를 돌리다 받기가 멈추면 드레인하고 돌아옴). 큐 소비자 둘 `stop` → `stop_intake` | 기존 턴·큐 테스트 |
| 3 | `Runtime`: lane 단계가 `WorkerSupervisor`에 등록, `workers` 단계는 `running()`만. 테스트 대역도 `WorkerSupervisor` 사용 | 단위·통합·pair |

## 동작이 바뀌는 곳

- 채팅 턴 드레인과 분석 큐 마감이 차례가 아니라 동시. 각자 상한은 그대로
- 나머지 워커(live·sweep·루프 지연·일반 큐)는 마감을 기다리지 않고 곧바로 취소한다. 리뷰 1회차 P1 이 "턴 드레인 뒤에 취소"를 요구했지만, 그렇게 바꾸자 pair `test_auth_recovery` 가 재현 가능하게 실패했다 — 종료 상한을 넘겨 강제 종료될 때 실시간 lane 이 lease 를 못 놓는다. 채팅 턴은 이 워커들에 기대지 않는다
- 일반 큐 소비자는 마감 상한이 없어 지금처럼 취소한다. 마감으로 바꾸려면 상한 정책이 먼저다 (리뷰 1회차 P1)

## 실패 경로 (tester)

- 받기 중단이 마감보다 먼저 닿고, 마감 중 새 턴은 `DrainingError`
- 마감 하나가 예외를 내도 나머지 마감과 취소가 진행
- 띄우다 실패해도 띄운 것까지만 정리
- 종료 대기가 취소돼도 마감하던 워커를 회수 (리뷰 1회차 P2)
