# APP-1650 lane 선택 서빙 — ENABLED_LANES

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). 일부 적재는 APP-1657 에서 넘어왔다.

같은 이미지를 설정만 바꿔 서비스 둘로 띄운다.

```mermaid
flowchart LR
    I[같은 이미지] -->|ENABLED_LANES=chat| W[웹 서비스<br/>HTTP 전부 · 채팅 턴]
    I -->|ENABLED_LANES=meeting_analysis,live,deletion| B[백그라운드 서비스<br/>/health 만 · 워커]
```

| 무엇 | 어떻게 |
|---|---|
| 고르는 규칙 | `Settings.enables(lane)` 한 벌. `ENABLED_LANES` 가 있으면 그 목록, 비면 lane 스위치(지금 배포 그대로) |
| 모르는 이름 | `RuntimeSettings` 검증에서 기동 실패 |
| 일부 적재 | `main.py` 가 켜진 lane 의 모듈만 import |
| 경로 | `chat` 이 꺼지면 `create_app(stages, None)` → `/health` 만 |

## 하지 않는 것

- **배포 설정 이관.** 비면 지금 스위치를 따르므로 배포는 그대로 돈다. 서비스를 실제로 나눌 때 task definition 에 `ENABLED_LANES` 를 적는다
- **실시간 lane 여러 프로세스.** 분류 cycle 이 회의를 임대로 잡지 않는다. 실시간 lane 을 켠 프로세스는 하나로 둔다(APP-1661)

## 실패 경로

- 모르는 lane 이름 → 기동 실패
- `ENABLED_LANES=chat` 이면 백그라운드 lane 모듈이 `sys.modules` 에 없다
- 백그라운드만이면 채팅 경로가 없고 `/health` 만 있다
