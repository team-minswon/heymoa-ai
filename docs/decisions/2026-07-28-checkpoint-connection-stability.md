---
scope: service
status: active
---

# checkpoint 커넥션은 풀 · keepalive · tcp_user_timeout · check 넷을 겹친다

LangGraph checkpointer가 붙는 Postgres 커넥션 이야기다. 코드는
`presentation/di.py`의 `build_checkpoint_pool` 하나뿐이고, 이 문서가 그 kwargs의 근거다.

**장애 기록의 원본은 [APP-192](../issues/APP-192-prod-deployment/decisions.md)다.**
실측치(952초 정지, `Send-Q` 1059바이트, `tcp_retries2=15`)와 당시 판단은 그쪽에 있다.
이 문서는 그 결과로 굳은 규칙과 되돌리는 조건만 담는다.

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

## 그래서 넷을 겹친다

**넷이 서로 다른 구간을 덮는다.** 하나가 다른 하나를 대신하지 못한다.

| 무엇 | 어느 구간 | 무엇을 막나 |
|---|---|---|
| 풀 자체 | **커넥션이 끊긴 뒤** | 재연결이 없어 프로세스가 사는 내내 채팅이 죽던 것을 막는다 |
| `keepalives*` | **아무것도 안 보내는 동안** | 유휴 30초 뒤 probe를 보내 죽은 흐름을 알아낸다. 이미 보낸 데이터의 ACK 지연에는 관여하지 않는다 |
| `tcp_user_timeout` | **보낸 뒤 ACK을 기다리는 동안** | `Send-Q`에 쌓인 채 매달리던 경우를 끊는 것은 이 값뿐이다. keepalive는 송신 중에는 안 나간다 |
| `check` | **풀에서 꺼내는 순간** | 죽은 커넥션을 사용자 요청에 물리지 않는다. 사용자는 못 느낀다 |

`check`의 `SELECT 1`도 죽은 소켓에서는 같이 매달린다 — 그래서 `tcp_user_timeout` 없이
`check`만 켜는 구성은 의미가 없다.

**정확한 감지 시각을 이 문서에 적지 않는다.** `tcp_user_timeout`이 0보다 크면 리눅스가
`TCP_KEEPCNT`를 덮어써서(`tcp(7)`), 감지 시각이 `keepalives_idle + tcp_user_timeout`쯤이 되지
`keepalives_count`를 곱한 값이 아니다. 이 상호작용을 우리가 실측한 적이 없다. **값을 조정할
사람은 숫자를 여기서 베끼지 말고 대상 환경에서 직접 재라.** 실측한 것은 APP-192의 표
하나뿐이고(수정 전 952초 정지 → 수정 후 8~17초 정상), 그것이 이 결정을 지지하는 근거의 전부다.

`autocommit`·`prepare_threshold`·`row_factory` 셋은 LangGraph가 요구하는 값이고
`from_conn_string`이 쓰는 것과 같다.

## 되돌리는 조건

넷을 각각 적는다. 하나로 뭉뚱그리면 어느 것을 뺄 수 있는지 판단할 자리가 사라진다.

| 무엇 | 언제 뺄 수 있나 |
|---|---|
| 풀 | **없다.** 커넥션 하나 구성으로 돌아갈 이유가 없다 |
| `tcp_user_timeout` | 중간 장비가 사라졌을 때(같은 VPC 안으로 들어왔을 때). Postgres 쪽 keepalive는 대안이 아니다 — 서버 probe는 우리가 이미 보낸 데이터의 ACK 상한을 만들어주지 않는다 |
| `keepalives*` | `tcp_user_timeout`을 뺀 뒤에만. 둘 중 하나만 남긴다면 유휴 감지가 없는 쪽이 더 위험하다 |
| `check` | 풀이 커넥션 재사용을 그만두거나(매번 새로 연결), 위 셋으로 죽은 커넥션이 풀에 남지 않는 것을 **실측으로** 확인했을 때 |

넷을 한꺼번에 정리하려는 시도는 APP-192를 다시 읽고 시작하라.
