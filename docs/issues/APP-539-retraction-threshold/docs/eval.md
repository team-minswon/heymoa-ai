# 철회 기준선 — 재구성 평가 셋 위의 세 판

모델 `openai/gpt-5.6-luna`(추론 없음), 게이트웨이 OpenRouter, 데이터셋 heymoa-ontology
`meetings-retraction-cases-60`(대본 8 · 발화 240 · 라벨 60 = 양성 20 · 음성 40), 판마다 5회 재생
다수결. 판정 정의는 `plan.md` "측정의 정의".

| 판 | 코드 | 프롬프트 | 미발생률 | 남발률 | 적중/미발생/오표적/대상 없음 | 남발/정상 | 낸 CLOSE | 버려진 CLOSE | 뒤집힘 |
|---|---|---|---|---|---|---|---|---|---|
| base | `2b44503b` | `91ed71282c25` | 1.00 | 0.00 | 0 / 19 / 0 / 1 | 0 / 40 | 71 | 68 | 5 |
| rule | `0da093cd` | `c3d7ef06f5fe` | 0.40 | 0.05 | 9 / 8 / 3 / 0 | 0 / 40 | 78 | 0 | 17 |
| prompt | `6dc69bec` | `4b0ac3a4aa70` | 0.05 | 0.07 | 15 / 1 / 4 / 0 | 0 / 40 | 89 | 0 | 16 |

## 읽는 법

- **원인은 규칙이 지배적이었다.** 기준선에서 모델은 5회차 100번의 기회에 CLOSE 를 71번 냈고 그중 68번이
  `INVALID_EVIDENCE_ROLE` 로 버려졌다. 앞 맥락을 참조한 CLOSE 를 `RETRACT` 만 못 받던 비대칭이다. 규칙을
  열자 버려짐이 0 이 되고 적중 9 가 생겼다. 이슈가 짚은 "프롬프트 문턱" 만 만졌다면 원장 숫자는 0 에서
  안 움직였을 것이다.
- **프롬프트 판은 게이트를 통과한다.** 음성 40 건 남발 0(다수결), 미발생률 0.40 → 0.05. 프롬프트가 더한 것은
  실제 표본의 취소 표현 예시, "보류·연기는 철회가 아님", "CLOSE 에는 RETRACTS" 셋뿐이다.
- **남은 문제는 오표적이다.** 규칙 판 3, 프롬프트 판 4. 취소는 냈는데 다른 슬롯을 닫는다. 대본 하나에
  결정이 여럿이라 "그건" 이 어느 것인지 헷갈리는 자리다. 남발률에 이것을 합쳐 세므로 0.05 → 0.07 이
  나빠진 것처럼 보이지만, 음성 케이스의 남발은 두 판 다 0 이다. 대상 선택은 선별·렌더의 문제라 후속이다.
- **회차 편차가 크다.** 양성 20 중 16~17 이 회차마다 뒤집힌다. 한 회차 숫자는 의미가 없고 다수결로만 본다.
  뒤집힘이 이렇게 크면 5회차도 넉넉하지 않다 — 프롬프트를 다음에 만질 때는 회차를 늘리거나 케이스를 늘린다.
- **대본이 규칙적이라 실제보다 쉬울 수 있다.** 결정 발화가 전부 "~하는 걸로 하죠" 꼴이다. 실제 회의의 미발생률은
  이보다 높을 수 있고, 실제 취소 표본이 2~3건이라 이 숫자로는 못 잰다(데이터셋 카드 "한계").
- `code_rev` 는 회차가 끝날 때 읽은 HEAD 다. 프롬프트 판은 도중에 pair 테스트 커밋이 얹혀 `d7155a4d` 로 찍혔고,
  분류 코드는 `6dc69bec` 과 같다(`rounds.jsonl` 의 `code_rev_note`).

## 돌리는 법

```bash
set -a; . ./.env; set +a
APP539_RETRACTION_EVAL_ROOT=../heymoa-ontology/datasets/meetings-retraction-cases-60 \
LLM_API_KEY="$OPENROUTER_API_KEY" GATEWAY_BASE_URL=https://openrouter.ai/api/v1 \
  uv run pytest tests/evaluation/live_context/test_retraction.py -m eval -s -q
```

`APP539_RETRACTION_ROUNDS`(기본 5)와 `APP539_RETRACTION_CONCURRENCY`(기본 8)로 조절한다.
결과는 `APP539_RETRACTION_EVAL=` 뒤 JSON 한 줄이다.
