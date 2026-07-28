---
scope: service
status: active
---

# checkpoint 커넥션은 풀 + keepalive + tcp_user_timeout 셋을 겹친다

LangGraph checkpointer가 붙는 Postgres 커넥션 이야기다. 코드는
`presentation/di.py`의 `build_checkpoint_pool` 하나뿐이고, 이 문서가 그 kwargs의 근거다.

## 왜 커넥션 하나로 안 쓰나

`AsyncPostgresSaver.from_conn_string`은 커넥션을 하나 열고 재연결이 없다. Postgres
재시작이나 idle timeout으로 한 번 끊기면 **프로세스가 살아 있는 내내 채팅이 죽는다.**
헬스체크는 정상이라 재기동도 안 걸린다.

풀은 끊긴 커넥션을 버리고 새로 뽑는다. 덤으로 채팅끼리의 직렬화도 사라진다.

## 풀만으로는 부족했다

프로덕션에서 채팅이 통째로 멈춰 있었다. 앱은 커넥션을 `ESTAB`으로 보는데 Postgres 쪽
`pg_stat_activity`에는 그 커넥션이 없었다. 중간 장비가 유휴 흐름을 조용히 버려서 소켓이
한쪽만 살아 있는 상태였다.

이 소켓에 checkpoint를 쓰면 ACK이 안 오고, TCP 재전송이 끝날 때까지(십수 분) 그냥 멈춘다.
**예외도 타임아웃도 없다.** 로그에 아무것도 안 남고 SSE는 keepalive만 흘린다.

```mermaid
sequenceDiagram
    participant A as 앱
    participant M as 중간 장비
    participant P as Postgres
    A->>M: 유휴 커넥션
    M--xP: 흐름을 조용히 버림
    Note over A,M: 앱은 여전히 ESTAB으로 봄
    A->>M: checkpoint 쓰기
    Note over A: ACK 없음 · 예외 없음<br/>TCP 재전송이 끝날 때까지 정지
```

## 그래서 셋을 겹친다

하나만으로는 못 막는다.

| 무엇 | 무엇을 막나 |
|---|---|
| `keepalives*` | 유휴 중에 죽은 흐름을 60초 안에 알아낸다 |
| `tcp_user_timeout` | 이미 보낸 데이터가 ACK을 못 받을 때의 상한. **`Send-Q`에 쌓인 채 매달리던 그 경우를 끊는 것은 이 값뿐이다** |
| `check` | 꺼내주기 전에 확인하고 죽었으면 버리고 새로 뽑는다. 사용자는 못 느낀다 |

`autocommit`·`prepare_threshold`·`row_factory` 셋은 LangGraph가 요구하는 값이고
`from_conn_string`이 쓰는 것과 같다.

## 되돌리는 조건

중간 장비가 사라지거나(같은 VPC 안으로 들어오거나) Postgres가 서버 쪽 keepalive를 확실히
보내는 구성이 되면 `tcp_user_timeout`을 뺄 수 있다. **그 전에는 빼지 마라** — 이 값이
없으면 `check`의 `SELECT 1`도 같이 매달린다.

풀 자체를 되돌리는 조건은 없다. 커넥션 하나 구성으로 돌아갈 이유가 없다.
