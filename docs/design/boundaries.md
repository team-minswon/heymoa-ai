# 예외 경계

## 안쪽은 올리고 경계에서만 잡는다

domain·application 서비스는 `try` 를 쓰지 않고 예외를 올린다. 흐름이 갈리는 곳(할 일 없음,
충돌, 이미 끝남)은 예외가 아니라 결과 값으로 돌려준다. 예외를 잡는 자리는 아래 셋뿐이다.

```mermaid
flowchart LR
    바깥[바깥 호출<br/>DB·server·모델] -->|바깥 예외| A[어댑터<br/>우리 예외로 이름만 바꿈]
    A -->|우리 예외| 안[domain·application<br/>잡지 않고 올림]
    안 -->|요청 경로| H["`handlers.py` 매핑표<br/>상태·코드"]
    안 -->|백그라운드| E["`@on_error`<br/>그 항목만 실패, 루프는 계속"]
```

| 경계 | 무엇을 | 어디 |
|---|---|---|
| 외부 호출 어댑터 | 바깥 예외 → 우리 예외. 판정은 하지 않는다([기준선 4](../../harness/current/rules/writing-code.md)) | 각 어댑터. 같은 표가 두 곳에 생기면 데코레이터로 올린다 |
| HTTP | 예외 → 상태·코드 표 하나. 표에 없는 예외는 `INTERNAL` 500(계약의 `ErrorResponse` 모양) | `_REPLIES` · `_ReplyUnexpected` (`presentation/handlers.py`) |
| 백그라운드 작업 | 한 항목의 실패를 로그 한 줄로 남기고 삼킨다. 루프는 다음 항목으로 | `on_error` (`application/services/boundaries.py`) |

`on_error` 를 application 에 두는 것은 웹 표면(응답 뒤 실행)이 infrastructure 를 못 보기 때문이다.

## `@on_error(skip=…, retry=…, key=…)`

넘긴 분류대로 로그 수준이 정해진다. `key` 는 인자에서 `note_id=…` 같은 조각을 뽑아 모든 줄에
붙이고, retry 접기의 단위가 된다.

| 분류 | 로그 |
|---|---|
| `skip` | INFO 한 줄 |
| `retry` | 항목마다 이어지는 동안 첫 줄만 WARNING, 60초를 넘기면 ERROR 한 번, 성공하면 INFO `회복했습니다 failures=N`. 접는 규칙은 실시간 lane 격리 로그와 같은 `FailureStreaks` |
| 그 밖 | ERROR + `where=`(우리 코드 안쪽 두 프레임) + 스키마 거절이면 `fields=` + 위치마다 첫 번째만 스택 |
| 바깥 취소 | 그대로 올린다 |
| 바깥이 아닌 취소 (`current_task().cancelling() == 0`) | 그 밖과 같다 |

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
`container/` 의 lane 조립 함수(`lanes.py`·`analysis_lanes.py`·`live_lanes.py`), `container()` 의 `_spawn` 한 줄이다. 루프 자체를 틀로 올리는
`@periodic` 은 보류했다(주기 작업이 이것 하나라 틀이 코드보다 길다).

## 새 HTTP 실패 응답을 더할 때

우리 예외를 정의하고 `_REPLIES` 에 `예외: _Reply(상태, 코드)` 한 줄을 더한다. 응답 뒤
백그라운드 실행(`BackgroundTasks`)은 `on_error(key=…)` 를 붙인다.

표에 없는 예외를 `app.exception_handler(Exception)` 으로 받지 않는다. Starlette 가 응답한 뒤 다시
올려 uvicorn 이 메시지와 스택을 한 번 더 찍는다. 그래서 순수 ASGI 미들웨어가 받는다.
