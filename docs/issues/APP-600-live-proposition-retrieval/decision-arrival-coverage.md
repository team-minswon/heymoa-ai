# 정할 것 — **명제의 28% 만 관계를 물어본다**

**실측**(기준선 8 케이스 · 관계 켬): 만든 명제 110 개 중 **31 개(28%)만** 관계 질문의
출발점이 됐습니다.

| 케이스 | 만든 (발화·종류) | 출발로 물음 | 비율 |
|---|---:|---:|---:|
| gen-migration | 15 | 6 | 40% |
| gen-notify | 9 | 3 | 33% |
| gen-security | 15 | 5 | 33% |
| gen-latency | 16 | 5 | 31% |
| gen-deploy | 14 | 4 | 29% |
| gen-support | 14 | 3 | 21% |
| gen-payment | 14 | 3 | 21% |
| gen-onboarding | 13 | 2 | **15%** |
| **합계** | **110** | **31** | **28%** |

## 왜 그런가 — 코드가 그렇게 정했다

`services/relations/live.py` 의 `_arrivals` 입니다.

```python
created = [item.created_sequence for item in open_proposals
           if item.created_sequence < from_sequence]
latest = max(created)
arrived = [item for item in open_proposals if item.created_sequence == latest]
```

**`created_sequence` 가 가장 큰 값 하나를 잡고, 그 값을 가진 명제만 도착이 됩니다.**
`latest` 는 배치가 아니라 **발화 번호**입니다 — 배치 6 줄 안에서 명제가 3 번과 5 번
발화에 하나씩 생기면 **5 번 것만** 물어집니다.

그리고 `stage.py:98` 이 한 번 출발로 쓰인 명제를 다시 안 묻습니다.

```python
asked = {event.edge.source for event in history}
...
if arrival.proposition in asked: continue
```

**명제 하나는 생긴 직후 한 번만 기회를 얻고, 그때 못 물으면 끝입니다.**

## 이것이 앞의 수치를 다시 읽게 한다

**빈 호출 49% 는 「물어본 28%」 안에서의 얘기**입니다. 나머지 72% 는 아예 기회가
없었습니다. 「관계가 안 나온다」의 크기가 지금까지 본 것보다 큽니다.

실측 세 기대 중 둘은 **출발 명제를 제대로 만들었는데도 안 물어졌습니다.**

| 케이스 | 기대 출발 | 실제로 만든 것 | 출발로 물음 |
|---|---|---|---|
| `gen-deploy@4` | INSIGHT | **INSIGHT 만듦** | **0 번** |
| `gen-notify@4` | INSIGHT | ISSUE (종류 다름) | 0 번 |
| `gen-support@8` | INSIGHT | **INSIGHT 만듦** | **0 번** |

## 갈래

| | 무엇 | 대가 |
|---|---|---|
| A | 그대로 — **28% 가 의도다** | 「호출 2 회」를 지키는 값이 이것일 수 있습니다 |
| B | 그 배치에서 생긴 **명제 전부**를 도착으로 | 호출이 명제 수만큼 늡니다. [호출 예산](decision-call-budget-cap.md)과 정면으로 부딪힙니다 |
| C | 한 호출에 **도착 여럿**을 묶어 묻는다 | 호출 수는 그대로. 프롬프트와 스키마가 커집니다 |
| D | 못 물은 명제를 **다음 cycle 로 미룬다** | 호출 수는 그대로. 관계가 늦게 붙습니다 |

**B 는 「호출 2 회」와 못 삽니다.** C 와 D 가 호출을 안 늘리는 길입니다.

## 물음

1. **28% 가 의도입니까** — 「최근 것만 관계를 묻는다」가 설계입니까, 아니면 흘러나온
   값입니까
2. 의도가 아니면 C(묶어 묻기)와 D(미루기) 중 어느 쪽입니까 — **D 는 명제가 늦게
   이어지는 대신 호출이 안 늘고**, C 는 즉시 이어지는 대신 프롬프트가 커집니다
