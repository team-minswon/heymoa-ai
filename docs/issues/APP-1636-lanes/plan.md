# APP-1636 lane 모듈화와 공용 층

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). PR은 `refactor/app-1632/heymoa-ai-refactor`로 간다.

이 PR은 **lane 모듈과 `assemble` 해체**까지다. 원래 이슈의 나머지는 형제 이슈로 나눴다.

| 나눈 것 | 이슈 |
|---|---|
| `RegistryBuilder`·`Injected[T]`·싱글턴만 주는 `Registry` | APP-1655 |
| 설정 부분별 클래스, lane 플래그 분리 | APP-1656 |
| 레이어마다 lane 폴더 + lane 독립 계약 + 켜진 lane만 import | APP-1657 |

## 모양

```mermaid
flowchart LR
    R[Runtime 단계] --> S[shared<br/>모델·프롬프트·검색·색인]
    S --> C[ChatLane]
    S --> M[MeetingAnalysisLane]
    S --> L[LiveLane]
    S --> D[DeletionLane]
    C & M & L & D -->|워커 등록| W[WorkerSupervisor]
    C -->|chat·turns·titles| A[AppState]
    S -->|prompts·internal_search| A
```

```
infrastructure/container/
  runtime.py   단계: 정책 → 연결 → 확인 → 공용 → lane 들 → 워커
  shared.py    Shared · build_shared · build_models · policy_languages, lane 들이 함께 쓰는 색인·동기화 빌더
  adapters.py  외부 클라이언트 빌더(판정 클라이언트 포함). APP-1637 이 connections/ 로 옮긴다
  lanes/
    __init__.py         Lane(ABC) · LaneParts
    chat.py             ChatLane         — 채팅 서비스 · TurnRunService · 제목
    meeting_analysis.py MeetingAnalysisLane — 분석 실행 · 분석 큐 소비자
    live.py             LiveLane         — 분류기 · 디스패치/색인/연결 워커
    deletion.py         DeletionLane     — 일반 큐 소비자 · 삭제 노트 sweep
```

- `Lane.is_enabled(settings)` 가 거짓이면 그 lane 은 **아무것도 만들지 않는다.** 실시간 분류기도 실시간 lane 이 켜졌을 때만 만든다
- `Lane.build(parts, workers)` 는 자기 서비스를 만들고 워커를 등록만 한다
- `Runtime(settings, lanes=...)` 는 받은 lane 목록을 돌기만 한다. lane 을 더해도 실행기를 안 고친다
- 웹이 쓰는 것은 `main.py` 가 `ChatLane` 과 `Shared` 에서 꺼내 `AppState` 로 합친다
- `assemble(languages=None, models=None, …)` 의 테스트 분기는 지운다. 테스트는 `Shared`·`LaneParts` 를 직접 채운다

## 순서

| 단계 | 커밋 | 확인 |
|---|---|---|
| 1 | `shared.py`: `Shared` 에 검색·색인·`internal_search`·프롬프트 서비스를 더하고, 여러 lane 이 쓰는 빌더(지식 색인·동기화, 회의록 색인·동기화)를 옮긴다. 판정 클라이언트 빌더는 `adapters.py` 로 | 단위 |
| 2 | `lanes/` 넷과 `Lane`. `lanes.py`·`analysis_lanes.py`·`live_lanes.py` 를 lane 파일로 푼다 | 단위 |
| 3 | `Runtime` 이 lane 목록을 돌고, `assembly.py`·`Assembly`·`assemble` 삭제. `main.py`·스크립트·`test_chat_languages` 를 새 모양으로 | 단위·통합·pair |

## 실패 경로 (tester)

- lane 하나를 목록에서 빼도 나머지 lane 과 실행기가 기동
- 꺼진 lane 은 서비스도 워커도 만들지 않음 (실시간 분류기 포함)
- lane 이 만들다 실패하면 먼저 연 단계와 띄운 워커가 정리됨
