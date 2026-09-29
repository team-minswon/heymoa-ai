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

## 판정을 119 건으로 늘렸다 (2026-09-19 늦게)

`nostat-g8-2` 의 간선 **37 개를 전수 판정**해 더했다(본문을 못 채운 것 0%).
분모가 82 → **119** 가 됐고 전체 오답률은 35% 로 같다.

| 관계 ← 출발 | 간선 | 틀림 | 오답률 | 82 건일 때 |
|---|---:|---:|---:|---:|
| **`SUPPORTS` ← `ISSUE`** | 7 | **7** | **100%** | 4/4 |
| **`ADDRESSES` ← `INSIGHT`** | 6 | **6** | **100%** | 5/5 |
| **`DETAILS` ← `INSIGHT`** | 9 | **7** | **78%** | 5/6 |
| `SUPPORTS` ← `INSIGHT` | 14 | 6 | 43% | 5/11 |
| `ADDRESSES` ← `DECISION` | 16 | 4 | 25% | 2/9 |
| `CHALLENGES` ← `INSIGHT` | 9 | 2 | 22% | 1/6 |
| `EXPLAINS` ← `INSIGHT` | 27 | 5 | 19% | 3/19 |
| `ADDRESSES` ← `ACTION_ITEM` | 10 | 1 | 10% | 1/5 |
| **`IMPLEMENTS` ← `ACTION_ITEM`** | 11 | **0** | **0%** | 0/8 |
| **`SUPPORTS` ← `STATUS_REPORT`** | 4 | **0** | **0%** | 0/4 |

**분모를 두 배 가까이 늘렸는데 순위가 그대로다.** 세 칸이 **22 간선에 20 오답**이고,
빼면 오답률이 **35% → 23%** 로 내려간다(앞서 82 건으로 낸 추정 22% 와 같다).

**네 조건에서 따로 재현됐다** — 기준선 · 배치 2 · 배치 3 · `STATUS_REPORT` 제거.

## 오답의 반복 모양 넷 (119 건일 때)

119 건의 오답 42 개를 모양으로 갈랐다. 네 모양이 조건을 가리지 않고 반복된다.

| 모양 | 예 | 어디를 고치나 |
|---|---|---|
| **미루는 결정을 대응으로** | 「지금 하지 않기로」·「다음 회의에서 정하기로」가 `ADDRESSES` 출발 | `ADDRESSES` 의 `not_holds` |
| **방향 뒤집힘** | `SUPPORTS` 가 결론을 출발로 (같은 종류끼리에서 특히) | 질문 문장의 방향 |
| **원인 설명을 대응으로** | `ADDRESSES` 출발이 `INSIGHT` — 원인만 말하고 대응이 없다 | `sources` 표 |
| **`DETAILS` 오용** | 원인인데 상하위로 | `DETAILS` 의 반례 |

**「미루는 결정」은 명제 쪽에서도 같은 자리다** — [findings 의 ㉧](findings.md)가
「미루는 DECISION 은 기대 안에 한 번도 없고 선생님도 회차당 1.5 건 만든다」로 적어 두었다.
**같은 빈칸이 명제와 관계 양쪽에 나타난다.**

앞의 둘은 **프롬프트 문장**이라 charter 가 회차를 안 태운다고 적은 자리다
(케이스 20~50 짜리 `e5/` 로 잰다). 뒤의 둘은 **어휘 표**라 회차로 가른다 —
`policies-prunesrc` 가 그것이다.

## 판정을 200 건으로 늘렸다 (2026-09-20 새벽)

나쁜 칸 제거(41)와 판정 열기(40)를 더해 **200 건**이 됐다. 전체 오답률 33%.

| 관계 ← 출발 | 200 건 | 119 건 | 82 건 |
|---|---:|---:|---:|
| **`SUPPORTS` ← `ISSUE`** | **8/10 (80%)** | 7/7 | 4/4 |
| **`ADDRESSES` ← `INSIGHT`** | **6/9 (67%)** | 6/6 | 5/5 |
| **`DETAILS` ← `INSIGHT`** | **7/11 (64%)** | 7/9 | 5/6 |
| **`CHALLENGES` ← `ISSUE`** | **3/5 (60%)** | (분모 1) | — |
| **`SUPPORTS` ← `INSIGHT`** | **13/26 (50%)** | 6/14 | 5/11 |
| `ADDRESSES` ← `DECISION` | 10/29 (34%) | 4/16 | 2/9 |
| `CHALLENGES` ← `INSIGHT` | 3/12 (25%) | 2/9 | 1/6 |
| `EXPLAINS` ← `INSIGHT` | 9/48 (19%) | 5/27 | 3/19 |
| `IMPLEMENTS` ← `ACTION_ITEM` | **2/21 (10%)** | 0/11 | 0/8 |
| `ADDRESSES` ← `ACTION_ITEM` | 1/16 (6%) | 1/10 | 1/5 |
| `SUPPORTS` ← `STATUS_REPORT` | 0/5 (0%) | 0/4 | 0/4 |

**「100%」 였던 셋이 64~80% 로 내려왔다.** 분모 4~6 짜리가 10 안팎이 되니 그렇다
([[small-denominator-metrics-are-unstable]] 그대로다). **순위는 그대로**이고
`IMPLEMENTS`←`ACTION_ITEM` 의 「0%」도 10% 가 됐다 — **0 과 100 은 분모가 작을 때
먼저 무너지는 값**이다.

**새로 둘이 올라왔다.**

- `CHALLENGES` ← `ISSUE` **3/5(60%)** — 119 건까지는 분모가 1 이라 안 보였다
- `SUPPORTS` ← `INSIGHT` **13/26(50%)** — 분모가 가장 크게 늘었고 값이 올랐다

`policies-prunesrc` 는 위의 셋만 뺐다. **이 둘을 더 뺄지는 확인 대기에 둔다** —
`SUPPORTS`←`INSIGHT` 까지 빼면 `SUPPORTS` 의 출발이 `STATUS_REPORT` 하나만 남아
관계를 죽이는 것에 가깝고, 그 칸은 0/5 로 분모가 작다.


## 오답 66 건의 모양 (200 건 기준)

| 모양 | 수 | 몫 | 어디를 고치나 |
|---|---:|---:|---|
| **근거가 아닌 것을 근거로** | 12 | **18%** | `SUPPORTS` 의 `holds`·`sources` |
| **방향 뒤집힘** | 11 | **17%** | 질문 문장의 방향 |
| 미루는 결정을 대응으로 | 7 | 11% | `ADDRESSES` 의 `not_holds` |
| 원인인데 다른 관계로 | 7 | 11% | `sources` 표 |
| `DETAILS` 오용 | 6 | 9% | `DETAILS` 의 반례 |
| 그 밖 | 23 | 35% | 노트가 거칠어 못 묶었다 |

**「근거가 아닌 것을 근거로」가 가장 큰 단일 모양**이고, `SUPPORTS`←`ISSUE`(80%)와
`SUPPORTS`←`INSIGHT`(50%)가 나쁜 이유가 그것이다. 해결책이나 제약을 근거로 삼는다.

**「방향 뒤집힘」이 17%** 로 그 다음이다. 같은 종류끼리(`INSIGHT`→`INSIGHT`)에서 특히
많고, 이것은 **어휘 표가 아니라 질문 문장**으로 고칠 자리다.

**「그 밖」이 35% 인 것은 내 판정 노트가 거칠어서다.** 다음 판정부터 노트를 위 다섯
중 하나로 적거나, 새 모양이면 이름을 붙인다.
