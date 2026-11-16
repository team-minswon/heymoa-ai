# APP-1653 (3) TurnRelay 추출

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). APP-1653 의 셋째 항목이다(하네스 규칙 · 들어오는 인증은 따로).

```mermaid
flowchart LR
    T[TurnRunService<br/>입장 · 중지 감시 · 드레인] -->|턴마다| R[TurnRelay<br/>중계 · 상한 · 종료 프레임]
    R --> S[TurnStream]
```

| 파일 | 갖는 것 |
|---|---|
| `turn_run_service.py` | 태스크 수명: 입장 제어, 사용자 중지 감시(`_listen` · `_sweep` · `_stop`), 드레인, 취소 판정 |
| `turn_relay.py` | 태스크 안의 쓰기: 상한(`relay_within_limit`), 글자 조각 모으기(`_Deltas`), 종료 프레임(`_fail` · `notify_restart`) |

- 공개면(`admit` · `start` · `run` · `stop_intake` · `drain` · `watching`)과 생성자 시그니처는 그대로
- `turn_run_service.py` 는 327줄로 쪼개는 선을 넘는다. 남은 셋이 태스크 수명 상태를 함께 써서 나누지 않고, 이유를 클래스 docstring 에 적었다
- 테스트는 monkeypatch 대상(`TERMINAL_DEADLINE_SECONDS`)의 모듈 경로 한 줄만 바뀐다
