# APP-1694 회수가 소비된 끝점 변화를 다시 저장하는 틈

앞선 작업: APP-1651 4번(회수가 끝점 변화를 다시 저장하게 한 것).

## 재현

1. 분류 cycle 이 적용된 끝점 변화를 관계 진행에 저장한다
2. 시도를 닫기 전에 프로세스가 죽는다. 시도는 `STARTED` 로 남는다
3. 관계 thread 가 그 변화를 읽고 반응한 뒤 지운다
4. 회수가 시도에 적어 둔 같은 변화를 다시 저장한다

`save_endpoint_changes` 의 중복 검사는 지금 남아 있는 변화만 본다. 3번에서 지워진 변화는 새것으로 보여 관계 thread 가 같은 변화에 두 번 반응한다. 실제 Postgres 로 재현했다.

## 고치는 법

run 별 저장 이력을 **새 표로 만들지 않는다.** 시도 행이 이미 run 마다 하나이고, 저장이 겹칠 수 있는 때는 그 시도가 열려 있는 동안뿐이다.

- `save_endpoint_changes` 가 시도를 받아, 변화를 쌓는 트랜잭션에서 시도의 `record` 를 「저장함」(`endpointsSaved`)으로 바꾼다
- 시도가 이미 닫혔거나 「저장함」이면 쌓지 않는다
- 시도를 닫을 때 `record` 는 지금처럼 주기 기록으로 덮인다. 마이그레이션은 없다

```mermaid
sequenceDiagram
    participant C as 분류 cycle
    participant A as 시도 행
    participant R as 관계 진행
    participant V as 회수
    C->>A: 적용 전 변화를 적어 둠
    Note over C,R: 한 트랜잭션
    C->>A: 저장함으로 표시
    C->>R: 변화 저장
    Note over C: 닫기 전에 종료
    R->>R: 관계 thread 가 소비
    V->>A: 저장함인지 확인
    V-->>R: 저장하지 않음
```

## 확인

- 재현 순서 그대로의 통합 테스트가 고치기 전에 실패하고 뒤에 통과
- 저장 전에 죽은 시도는 회수가 계속 저장한다
