# v072 — schema · fact edges

작성: 2026-08-21 · 마감: 2026-08-24 · 상태: **완료 · 현재 출력 계약의 fact-edge 팔 기각**

## 0 회차 요약

같은 QMSum test chunk를 event-only와 event/entity/fact 직접 edge 출력 계약에 주고,
질의별 top-12 graph row가 외부 사람 주석 근거를 얼마나 회수하는지 비교한다.

## 1 들어갈 때의 가설

`docs/protocol/hypotheses.md` H-10. +3%p를 못 벌거나 근거 밖 인용이 늘면 fact edge 팔을
기각한다. 제품의 묶음 승인 흐름은 실험 변수가 아니다.

## 2 수행한 실험

```
회의 35 · chunk 390 · 두 팔 요청 780
chunk 60 utterances · overlap 5 · max output 1,200/request
입력 토큰 보수 상한 6,410,490 · 출력 상한 936,000
Batch 최악 비용 1.202687 USD · 회차 하드 상한 5.00 USD
```

## 3 관측

무료 기준선 locked test:

```
random Recall@12  2.89%  · 285/13,322 relevant evidence
BM25 Recall@12   13.38%  · 547/13,322 relevant evidence
```

OpenAI Batch `batch_6a881e6a96ec8190b0f0713708111a0b`에서 780/780건을 회수했고
failed는 0이었다. 잠금 test 244질의를 팔별 BM25 top-12로 평가했다.

제출기는 입력 SHA와 생성 manifest revision을 확인하고 전역 50 USD·회차 5 USD 한도를
예약했다. 평가기는 780개 응답 ID의 완결성을 확인한 뒤 test 244질의 전체·도메인별
집계만 저장했다. 실제 비용은 0.583265 USD로 제출 승인 상한 1.202687 USD와 회차 hard
cap 5.00 USD 안이었다.

| 팔 | macro recall@12 | 관련 근거 회수 | projection 문서 | contract error | chunk 밖 인용 error |
|---|---:|---:|---:|---:|---:|
| event-only | 16.53% | 1,242/13,322 | 2,506 | 10 | 5 |
| event-entity-fact | 0.28% | 22/13,322 | 76 | 377 | 0 |

fact-edge 팔의 recall 차이는 `-0.162510`(-16.25%p)였다. 사전등록 최소 차이 `+0.03`에
미달했으므로 판정은 `reject`다. chunk 밖 인용률은 증가하지 않았지만, 비교 팔의 contract
error가 377건이라 이 guard 통과를 더 안전한 인용의 증거로 해석하지 않는다.

## 4 반영

`base-v2`의 검색 기본 투영은 승인 event와 evidence를 유지한다. fact는 정본 또는 검색
속성으로 남길 수 있지만, 현재 `max_output_tokens=1200`과 JSON schema를 묶은 직접 fact
투영 팔은 기본값으로 채택하지 않는다.

## 5 기각·정정

H-10의 현재 구현 팔을 사전등록 gate에 따라 기각한다. 다만 event-only 10건과 비교 팔
377건의 contract error 차이 때문에 `-16.25%p`를 fact edge 자체의 깨끗한 인과 효과로
일반화하지 않는다. 이 회차가 보여 준 것은 완전한 provider 수집과 유효한 구조 산출이
서로 다른 조건이라는 점이다.

## 6 다음 회차로

같은 locked test에서 출력 길이·schema 복잡도·contract 생존율을 먼저 균형화하는 새
사전등록 없이는 fact-edge 효능을 재실행하지 않는다. v073과 v077은 이 결과만으로
자동 시작하거나 schema freeze 상태로 올리지 않는다.
