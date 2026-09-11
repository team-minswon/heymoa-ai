# v075 — schema · Record hub leakage

작성: 2026-08-21 · 상태: **완료 · Record 허브 기각**

## 0 회차 요약

QMSum domain을 합성 project로 묶고 같은 BM25 점수에서 Record 허브 2-hop 확장이 다른
회의 행을 더 끌어오는지 scope-property 팔과 비교한다. 제품 user flow는 실험 변수가 아니다.

## 1 들어갈 때의 가설

`docs/protocol/hypotheses.md` H-12. Record 허브 팔의 query leakage가 0이 아니거나
scope-property보다 높으면 허브를 기각한다. 합성 project이므로 증거 등급은 `[silver/ours]`다.

## 2 수행할 실험

QMSum 잠금 test 244질의, domain별 project, surface BM25, top-12, seed 3개,
같은 Record 행에 2-hop bonus 1.0을 적용한다. OpenAI 호출은 없다.

## 3 관측

244/244 질의, 각 팔 2,928개 top-12 행을 평가했다.

| 팔 | 누출 질의 | query rate | 누출 행 | row rate | macro evidence recall@12 |
|---|---:|---:|---:|---:|---:|
| scope-property | 235/244 | 96.31% | 2,138/2,928 | 73.02% | 10.04% |
| record-hub | 188/244 | 77.05% | 1,780/2,928 | 60.79% | 11.10% |

Record 허브는 비교 팔보다 query leakage를 19.26%p, row leakage를 12.23%p 낮췄다.
evidence recall은 1.06%p 높았다. 그러나 허브 팔의 절대 누출이 0이 아니므로 사전등록
판정에 따라 `record-hub`를 기각한다. 비용은 0 USD다.

주 결과를 본 뒤 누락돼 있던 domain 층화만 같은 결정적 입력으로 다시 집계했다. 판정에는
사용하지 않는 사후 보조 수치다: academic `100.00% → 77.55%`, committee
`86.36% → 36.36%`, product `100.00% → 97.67%`(scope-property → record-hub query rate).
주 지표·팔·파라미터·판정은 바꾸지 않았다.

## 4 반영

`base-v2.record_as_node=false`를 유지한다. 이번 결과는 Record 허브가 비교 팔보다 더 나쁘다는
효능 근거가 아니라, 잠금 query에서 허브의 절대 누출이 77.05%라 안전 기본값으로 둘 수 없다는
guard 근거다.

## 5 기각·정정

H-12의 **“Record 허브가 scope-property보다 누출을 증폭한다”**는 방향 가설은 관측과 반대라
기각한다. 허브 bonus가 상위 seed 회의에 결과를 몰아 오히려 다른 회의 수를 줄였다.

또한 scope-property 팔도 96.31%가 누출됐다. 이는 QMSum의 서로 무관한 회의를 domain만으로
합성 project에 묶고 project 전체를 검색했기 때문이다. 따라서 이 수치를 실제 HeyMoa 프로젝트의
절대 누출률로 일반화하지 않는다. `[silver/ours]` 표시는 유지한다.

## 6 다음 회차로

실제 한 프로젝트의 여러 회의에 사람 주석 relevance가 생기기 전에는 cross-record **관련성**을
gold로 판정하지 않는다. 제품에서는 Record 노드를 만들지 않고 모든 투영 행의 scope 속성과
검색 전 team/project 필터를 유지한다.
