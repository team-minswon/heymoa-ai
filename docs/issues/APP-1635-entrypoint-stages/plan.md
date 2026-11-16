# APP-1635 진입점과 실행기 골격

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). PR은 `refactor/app-1632/heymoa-ai-refactor`로 간다.

이 이슈는 **골격만** 세운다. 단계 함수의 안쪽은 지금 `container()` 코드를 그대로 나눠 옮기고, 뒤 이슈(APP-1636~1634)가 단계마다 제대로 된 구현으로 바꾼다.

## 바꾼 뒤의 모양

```mermaid
sequenceDiagram
    participant M as main.py
    participant A as create_app (presentation)
    participant R as Runtime (infrastructure)
    M->>R: Runtime(settings, meeting_request, turn_entry)
    M->>A: create_app(runtime.stages, web_services)
    Note over A: lifespan
    loop stages 순서대로
        A->>R: stack.enter_async_context(stage())
    end
    A->>A: app.state ← web_services()
    Note over A: yield — 요청 처리
    A->>R: ExitStack이 단계를 역순으로 닫음
```

| 자리 | 아는 것 | 하는 일 |
|---|---|---|
| `main.py` | 설정, 로깅, `Runtime`, `Services`, `entry_of`, `InternalAuth` | 엮기만. `Runtime`이 내준 서비스를 `Services`로 옮겨 담는 함수 하나 |
| `presentation/app.py` | 단계는 "열고 닫는 것"이라는 것만 | lifespan이 `AsyncExitStack`에 단계를 순서대로 넣는다. 받기 중단·드레인을 모른다 |
| `infrastructure/container/stages.py` (새) | 구현 전부 | `Runtime`: 단계 메서드와 `stages` 목록, `web` 속성(`WebServices`) |

presentation은 infrastructure를 import하지 못하므로(import-linter) 단계의 타입은 presentation 쪽에서 `Callable[[], AbstractAsyncContextManager[None]]`로만 본다. 단계끼리 넘기는 상태는 `Runtime` 인스턴스가 갖는다(뒤 APP-1636에서 레지스트리로).

## 단계

| 단계 | 지금 `container()`의 어디 | 닫을 때 |
|---|---|---|
| `secrets` | (지금은 설정 읽기와 정책 언어 묶음) | 없음 |
| `connections` | DB 엔진, httpx 다섯, Valkey, `Registry` 등록 | 연 역순으로 닫기 (`finally`의 목록) |
| `checks` | `_verify_standard` | 없음 |
| `shared` | 모델, 웹 검색, 프롬프트, `assemble()`의 공용 부분 | 없음 |
| `chat` · `meeting_analysis` · `live` · `deletion` | `assemble()`의 lane 부분, `TurnRunService` 조립(지금 `main.py`) | 없음 |
| `workers` | `_spawn`들, 루프 지연, `turns.watching()` | 받기 중단 → 턴 드레인 → 감시 해제 → `_stop_workers` (**지금 순서 그대로**) |

## 순서

| 단계 | 커밋 하나 | 확인 |
|---|---|---|
| 1 | `container()` 본문을 `Runtime`의 단계 메서드로 나눈다. `container()`는 `AsyncExitStack`으로 단계를 차례로 여는 얇은 함수로 남겨 바깥은 그대로. `Runtime`은 일단 `container/__init__.py` 안에 둔다(`assemble()`과 순환 import). `assemble()`이 lane 서비스를 한꺼번에 엮어서 이 단계에서는 `chat` 대신 임시 `services` 단계가 부른다 | 기존 테스트 그대로 통과 |
| 2 | `TurnRunService` 조립을 `chat` 단계로(`turn_entry` 인자), 받기 중단·드레인·감시를 `workers` 단계의 닫기로 옮긴다. `Container` → `WebServices`(웹 서비스만) | 종료 순서가 지금과 같다 |
| 3 | `create_app(stages, web_services)`로 lifespan을 단계 쌓기만 하게. `main.py`를 설정·로깅·`Runtime`·`create_app`만으로. `Services`의 기본값 삭제. `container()`는 웹 없이 서비스를 쓰는 스크립트(`scripts/measure_chat_latency.py`) 자리로 남기고 `WebServices`를 낸다. `Container`는 조립 중간 산물 `Assembly`로 이름을 바꿔 infrastructure 밖으로 안 나가게 한다(lane 단계로 나뉘면 APP-1638에서 없앤다). `stages.py` 파일 분리는 `assemble()`을 lane으로 나눌 때 같이 한다 | 테스트 대역(`tests/doubles/app.py`, `assembly.py`) 갱신 |
| 4 | 손댄 파일의 `#` 주석 삭제, docstring 정리, 진행표 갱신 | `#` 주석 0 (도구 지시문 제외) |

그다음 tester → 검사 넷 → PR.

## tester에게 넘길 실패 경로

- 단계 중간 실패(예: `checks`) → 앞서 연 단계만 역순으로 닫히고 기동이 실패한다
- 종료 순서: 받기 중단 → 턴 드레인 → 감시 해제 → 워커 → 연결 (`tests/unit/presentation/test_app.py`가 지금 보는 순서를 `workers` 단계 테스트로 옮긴다)
- 드레인 중에도 사용자 중지가 닿는다 (`tests/integration/test_chat_turn_runs.py`)
- `main.build()`가 계약 대조에 쓰는 앱을 그대로 만든다 (`test_contract.py`)

## 고칠 테스트

`tests/unit/presentation/test_app.py`, `tests/unit/infrastructure/test_container.py`, `tests/doubles/app.py`, `tests/doubles/assembly.py`, `tests/integration/test_chat_languages.py`(`create_app` 직접 호출), `tests/unit/presentation/test_contract.py`(`build`)
