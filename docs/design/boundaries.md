# 예외 경계

## 안쪽은 올리고 경계에서만 잡는다

domain·application 서비스는 `try` 를 쓰지 않고 예외를 올린다. 흐름이 갈리는 곳(할 일 없음,
충돌, 이미 끝남)은 예외가 아니라 결과 값으로 돌려준다. 예외를 잡는 자리는 아래 셋뿐이고,
셋 다 한 자리에서 규칙을 갖는다.

```mermaid
flowchart LR
    바깥[바깥 호출<br/>DB·server·모델] -->|바깥 예외| T["어댑터 `@translates`<br/>우리 예외로 이름만 바꿈"]
    T -->|우리 예외| 안[domain·application<br/>잡지 않고 올림]
    안 -->|요청 경로| H["`handlers.py` 매핑표<br/>상태·코드"]
    안 -->|백그라운드| E["`@on_error`<br/>그 항목만 실패, 루프는 계속"]
```

| 경계 | 무엇을 | 어디 |
|---|---|---|
| 외부 호출 어댑터 | 바깥 예외 → 우리 예외. 메시지는 싣지 않고 `__cause__` 로만 잇는다. 이미 우리 예외는 그대로 | `translates` (`application/services/boundaries.py`) |
| HTTP | 예외 → 상태·코드 표 하나. 라우트는 잡지 않는다. 표에 없는 예외는 `INTERNAL` 500(계약의 `ErrorResponse` 모양) | `_REPLIES` · `_reply_unexpected` (`presentation/handlers.py`) |
| 백그라운드 작업 | 한 항목의 실패 → `Outcome` 결과 값. 루프는 다음 항목으로 | `on_error` (`application/services/boundaries.py`) |

두 데코레이터를 application 에 두는 것은 웹 표면(presentation)이 infrastructure 를 못 보기
때문이다. 둘 다 프레임워크를 쓰지 않는다.

## `@on_error(skip=…, retry=…, key=…)`

넘긴 분류대로 로그 수준과 결과가 정해진다. `key` 는 인자에서 `note_id=…` 같은 조각을 뽑아
모든 줄에 붙이고, retry 접기의 단위가 된다.

| 분류 | 로그 | 결과 |
|---|---|---|
| `skip` | INFO 한 줄 | `SKIPPED` — 할 일이 아니었다 |
| `retry` | 항목마다 이어지는 동안 첫 줄만 WARNING, 60초를 넘기면 ERROR 한 번, 성공하면 INFO `회복했습니다 failures=N`. 접는 규칙은 실시간 lane 격리 로그와 같은 `FailureStreaks` | `RETRY` — 다음 주기·재배달이 다시 한다 |
| 그 밖 | ERROR + `where=`(우리 코드 안쪽 두 프레임) + 스키마 거절이면 `fields=` + 위치마다 첫 번째만 스택 | `FAILED` |
| 바깥 취소 | 그대로 올린다 | — |
| 바깥이 아닌 취소 (`current_task().cancelling() == 0`) | 그 밖과 같다 | `FAILED` |

## 쌓는 순서

바깥 호출에 가까운 것이 안쪽이다. `@translates` 는 어댑터 메서드에, `@on_error` 는 루프가
부르는 작업 하나에 붙는다. 둘을 한 함수에 겹치지 않는다 — 번역은 이름만 바꾸고, 판정은
`on_error` 에 넘긴 분류가 한다.

## 새 백그라운드 작업을 더할 때

노트 삭제 스윕(`workers/deleted_note_sweep.py`)이 본보기다.

```python
_DB_UNREACHABLE = (OSError, OperationalError, InterfaceError, PoolTimeoutError)

class DeletedNoteSweepWorker:
    def __init__(self, service, *, interval_seconds, sleep=asyncio.sleep):
        self._tick = on_error(retry=_DB_UNREACHABLE)(service.tick)
        ...

    async def run(self) -> None:
        while True:
            await self._tick()
            await self._sleep(self._interval)
```

고치는 곳은 서비스 메서드(application), 저장소 메서드(port + 어댑터), 워커(루프와 분류),
`container/lanes.py` 조립 함수, `container()` 의 `_spawn` 한 줄이다. 루프 자체를 틀로 올리는
`@periodic` 은 보류했다(주기 작업이 이것 하나라 틀이 코드보다 길다).

## 새 HTTP 실패 응답을 더할 때

우리 예외를 정의하고 `_REPLIES` 에 `예외: _Reply(상태, 코드)` 한 줄을 더한다. 바깥 예외를
통째로 한 응답으로 읽는 계약(프로젝트 접수의 503)은 라우트에서 `translates({Exception: 우리 예외})`
로 감싼다. 응답 뒤 백그라운드 실행(`BackgroundTasks`)은 `on_error(key=…)` 를 붙인다.

표에 없는 예외도 Starlette 는 처리기 뒤에 다시 올리므로 uvicorn 이 스택을 한 번 더 찍는다.
