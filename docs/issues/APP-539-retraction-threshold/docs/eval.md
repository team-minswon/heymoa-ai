# 철회 기준선 — 재구성 평가 셋 위의 세 판

모델 `openai/gpt-5.6-luna`(추론 없음), 게이트웨이 OpenRouter, 데이터셋 heymoa-ontology
`meetings-retraction-cases-60`(대본 8 · 발화 240 · 라벨 60 = 양성 20 · 음성 40), 판마다 5회 재생
다수결. 판정 정의는 `plan.md` "측정의 정의".

| 판 | 코드 | 프롬프트 | 미발생률 | 남발률 | 적중/미발생/오표적/대상 없음 | 남발/정상 | 낸 CLOSE | 버려진 CLOSE | 뒤집힘 |
|---|---|---|---|---|---|---|---|---|---|
| base | `2b44503b` | `91ed71282c25` | 1.00 | 0.00 | 0 / 19 / 0 / 1 | 0 / 40 | 71 | 68 | 5 |
| rule | `0da093cd` | `c3d7ef06f5fe` | 0.40 | 0.05 | 9 / 8 / 3 / 0 | 0 / 40 | 78 | 0 | 17 |
| prompt | | | | | | | | | |

## 읽는 법

(채움)

## 돌리는 법

```bash
set -a; . ./.env; set +a
APP539_RETRACTION_EVAL_ROOT=../heymoa-ontology/datasets/meetings-retraction-cases-60 \
LLM_API_KEY="$OPENROUTER_API_KEY" GATEWAY_BASE_URL=https://openrouter.ai/api/v1 \
  uv run pytest tests/evaluation/live_context/test_retraction.py -m eval -s -q
```

`APP539_RETRACTION_ROUNDS`(기본 5)와 `APP539_RETRACTION_CONCURRENCY`(기본 8)로 조절한다.
결과는 `APP539_RETRACTION_EVAL=` 뒤 JSON 한 줄이다.
