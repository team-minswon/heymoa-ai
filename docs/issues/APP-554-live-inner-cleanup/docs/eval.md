# references 기준선 — public smoke 네 번

2026-09-03. 모델 `openai/gpt-5.6-luna/none`(추론 없음), 게이트웨이 OpenRouter, 공개 smoke 20 케이스.
private adjudicated set 은 이 기계에 승인 artifact 가 없어 못 돌렸고, "기대는 앞 맥락 줄" 주석도
없어 references **정확도**는 이번 회차에 못 잰다. 남는 숫자는 비율·분포·잘린 수뿐이다.

| 회차 | 코드 | 프롬프트 | 실패 케이스 | references 있는 변경 | 잘림 | 캐시 읽기 |
|---|---|---|---|---|---|---|
| base_1 | `f6405b2e` (이슈 전) | 옛 | 5 | 없음(문법 없음) | — | 92% |
| before_1 | `59003aea` (4단계) | 옛 | 8 | 0 / 18 | 0 | 92% |
| after_1 | `c28f0e8f` (5단계) | 새 | 5 | 4 / 14 (29%) | 0 | 92% |
| after_2 | `c28f0e8f` | 새 | 6 | 4 / 20 (20%) | 0 | 100% |
| reason_1 | `c28f0e8f` + `effort: medium`, 출력 상한 4096 (임시) | 새 | 5 | 4 / 18 (22%) | 0 | 92% |

## 읽는 법

- **smoke 는 이슈 전부터 빨갛다.** base_1 이 5건 실패다. 이 이슈의 게이트는 "기준선보다 나빠지지
  않는다" 이고, after 두 회차(5·6건)는 base 와 같은 수준이다.
- **회차 간 편차가 케이스 단위로 크다.** 20 케이스 중 열 곳이 회차마다 뒤집힌다. 늘 실패하는 것은
  `unvalidated_hypothesis_is_not_insight` 하나뿐이다. 한 회차로는 나아졌다·나빠졌다를 못 가른다.
- **before_1 이 가장 나쁘다.** 번호 있는 WINDOW 를 프롬프트가 설명하지 않은 판이다. 프롬프트 5단계가
  없으면 문법 4단계만으로는 모델이 흔들린다는 뜻이고, 둘을 같이 내야 하는 이유다.
- **references 는 한 줄짜리 앞 맥락(`WINDOW` line 1)에만 달렸다.** 단 곳은 `omitted_subject`·
  `added_condition`·`explicit_reaffirmation`·`unverified_completion_stays_unverified` — 주어 복원과
  조건 이어받기라 프롬프트가 든 경우와 맞는다. 억지로 단 흔적(같은 주제만으로)은 없었다.
- **잘림 0.** 근거가 3 을 채우는 케이스가 공개 smoke 에 없어서다. 자르기는 골든
  `references_trimmed_over_cap` 과 단위 테스트가 지킨다.
- **캐시.** 스키마가 813 토큰으로 늘었어도 prefix 가 상수라 입력의 92~100% 가 캐시 읽기다.
- **추론을 켜도 smoke 는 안 낫는다.** `medium` 한 회차가 5건 실패로 `none` 과 같은 수준이고, 실패
  집합만 또 다르다(`unrealized_risk`·`rationale_and_insight` 가 새로 빠짐). 추론 토큰은 호출당
  중앙값 70, 최대 219 로 거의 안 쓰였고, 모델 지연 중앙값은 2.5초 → 3.3초(최대 5.1초)로 늘었다.
  8초 cycle 예산에서 얻는 것 없이 지연만 내는 셈이라 강도는 `none` 으로 둔다. 편차의 원인은
  추론 유무가 아니라 케이스·프롬프트 쪽이다.

## 케이스별

| 케이스 | base_1 | before_1 | after_1 | after_2 |
|---|---|---|---|---|
| added_condition | ok | 실패 | ok | 실패 |
| dissent_and_issue_are_separate_units | 실패 | 실패 | ok | 실패 |
| four_facets_do_not_partially_resolve | 실패 | 실패 | 실패 | ok |
| next_agenda_question_resolution | ok | 실패 | ok | 실패 |
| omitted_subject | 실패 | 실패 | ok | 실패 |
| question_resolution | ok | 실패 | 실패 | ok |
| rationale_and_insight_are_separate_units | ok | ok | 실패 | ok |
| unadopted_proposal_is_not_decision | ok | 실패 | 실패 | 실패 |
| unrealized_risk_is_not_issue | 실패 | ok | ok | ok |
| unvalidated_hypothesis_is_not_insight | 실패 | 실패 | 실패 | 실패 |
| 나머지 10 | ok | ok | ok | ok |

reason_1 의 실패 다섯: dissent_and_issue · question_resolution · rationale_and_insight · unadopted_proposal · unrealized_risk. `unvalidated_hypothesis` 는 이 회차에만 통과했다.

`omitted_subject` 가 after_2 에서 실패한 모양은 content 에 "결제 API" 를 복원하지 않은 것이다.
같은 회차에 references 는 line 1 을 가리켰다 — 기대는 줄은 맞게 짚고 본문 복원만 빠진 것으로,
프롬프트의 "생략된 주어를 WINDOW 에서 복원한 완전한 문장" 문장이 추론 없는 모델에서 흔들린다.

## 돌리는 법

```bash
set -a; . ./.env; set +a
LLM_API_KEY="$OPENROUTER_API_KEY" GATEWAY_BASE_URL=https://openrouter.ai/api/v1 \
  uv run pytest tests/evaluation/live_context/test_public_smoke.py -m eval -s -q
```

`.env` 의 `LLM_API_KEY` 는 OpenAI 프로젝트 키라 OpenRouter 에서 401 이다. 결과 JSON 의
`references` 키가 비율·분포·잘린 수다.
