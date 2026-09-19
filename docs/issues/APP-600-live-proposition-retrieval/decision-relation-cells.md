# 관계 칸 — 어디가 되고 어디가 안 되나

확인 대기 ⑨(나쁜 칸 제거)의 근거다. **오답**은 손으로 판정한 간선 82 건(기준선 26 ·
배치 2 28 · 배치 3 28), **안 이어짐·이어짐**은 배치 3 두 회차(1·3)에서 왔다.
분모가 다르므로 한 줄 안에서 곱하지 않는다.

| 출발→도착 | 주 관계 | 판정 간선 | 틀림 | 오답률 | 안 이어짐 | 이어짐 |
|---|---|---:|---:|---:|---:|---:|
| `STATUS_REPORT`→`STATUS_REPORT` | `DETAILS` | 2 | 2 | 2/2 | 6 | 1 |
| `ISSUE`→`STATUS_REPORT` | `CHALLENGES` | 1 | 1 | 1/1 | 4 | 1 |
| `ISSUE`→`DECISION` | `SUPPORTS` | 1 | 1 | 1/1 | 1 | 2 |
| `ISSUE`→`INSIGHT` | `SUPPORTS` | 3 | 3 | **100%** | — | 2 |
| `INSIGHT`→`INSIGHT` | `SUPPORTS`·`DETAILS` | 18 | 10 | **56%** | 6 | 11 |
| `INSIGHT`→`ISSUE` | `EXPLAINS`·`ADDRESSES` | 12 | 6 | **50%** | 4 | 10 |
| `DECISION`→`ISSUE` | `ADDRESSES` | 9 | 2 | **22%** | 3 | 9 |
| `INSIGHT`→`STATUS_REPORT` | `EXPLAINS`·`CHALLENGES` | 15 | 3 | **20%** | 4 | 11 |
| `ACTION_ITEM`→`ISSUE` | `ADDRESSES` | 5 | 1 | **20%** | 1 | 9 |
| `STATUS_REPORT`→`ISSUE` | `UPDATES` | 2 | — | 0/2 | 5 | 3 |
| `STATUS_REPORT`→`INSIGHT` | `SUPPORTS` | 4 | — | **0%** | 3 | — |
| `INSIGHT`→`DECISION` | `SUPPORTS` | 2 | — | 0/2 | — | 4 |
| `ACTION_ITEM`→`DECISION` | `IMPLEMENTS` | 8 | — | **0%** | — | 7 |
| `DECISION`→`STATUS_REPORT` | — | — | — | — | 6 | — |
| `ACTION_ITEM`→`STATUS_REPORT` | — | — | — | — | 3 | — |
| `DECISION`→`INSIGHT` | — | — | — | — | 3 | — |

## 세 구역으로 갈린다

**잘 되는 칸** — `ACTION_ITEM`→`DECISION`(`IMPLEMENTS`) · `INSIGHT`→`DECISION` ·
`ACTION_ITEM`→`ISSUE`(`ADDRESSES`). 오답이 0~20% 이고 놓침도 0~1 이다.
**양쪽으로 잘 된다.**

**나쁜 칸** — `ISSUE`→`INSIGHT`(3/3) · `INSIGHT`→`INSIGHT`(56%) ·
`STATUS_REPORT`→`STATUS_REPORT`(2/2) · `INSIGHT`→`ISSUE`(50%).

**빈칸** — `DECISION`→`STATUS_REPORT`(6) · `ACTION_ITEM`→`STATUS_REPORT`(3) ·
`DECISION`→`INSIGHT`(3). 판정할 간선이 **하나도 없다.** 어휘에 그 칸이 없어서다.

## 한 칸 안에서도 관계마다 다르다

이 표는 출발→도착만 보므로 관계를 섞는다. `INSIGHT`→`ISSUE` 가 50% 인데,
가르면 `EXPLAINS` 는 1/7(14%)이고 `ADDRESSES` 는 **5/5(100%)** 다.
**칸이 아니라 관계 × 칸으로 봐야 한다** — 그래서 `policies-prunesrc` 는
`ADDRESSES`←`INSIGHT` 만 빼고 `EXPLAINS`←`INSIGHT` 는 남겼다.

같은 읽기로 `INSIGHT`→`INSIGHT` 도 `CHALLENGES` 는 0/3 이고 `DETAILS` 는 5/6 · `SUPPORTS` 는 5/9 다.

## 분모

칸마다 3~18 건이다. **어느 줄도 혼자서는 판정 근거가 못 된다.** 세 조건에서 따로
재현된 것(나쁜 세 칸: 5/5 · 4/5 · 5/5)만 신호로 읽는다.
