# APP-1690 벤치마크 실비 기준 상한과 결정 모델 판정자 — 구현 계획

이슈: [APP-1690](https://linear.app/minswon/issue/APP-1690). 실험 도구(`benchmarks/`)만 바꾸고 제품 코드(`src/`)는 상수 재사용 외에 건드리지 않는다.

```mermaid
flowchart LR
    S1[1 잔액을 실비 기준으로] --> S3[3 단가표에 결정 모델]
    S2[2 decisions 판정자] --> S3
    S3 --> S4[4 테스트 · 검사 넷]
```

## 1. 잔액을 실비 기준으로

- 호출 하나의 값 = 응답 실비(`actual_usd`)가 있으면 실비, 없으면 지금의 추정.
- `benchmarks/budget/ledger.py` `spent_by`: 원장 줄마다 `actual_usd ?? estimated_usd` 를 더한다. 옛 원장 줄(실비 없음)은 추정 그대로.
- `benchmarks/budget/meter.py` `_spent_now`: `Tally` 의 `actual_usd + estimated_without_actual_usd` 합.
- 상한의 뜻을 「추정 USD」에서 「실비, 모르면 추정」으로 바꾸고 `Budget.cap_usd` docstring, `record` 의 `actual_usd` 설명, CLI 도움말(`benchmarks/commands/judging.py`)을 같이 고친다.
- 사용량을 못 읽은 호출의 처리(가장 비싼 호출 값으로 셈, 근거 없으면 거절)는 그대로 둔다.

## 2. `--judge-source decisions`

- `benchmarks/settings.py` `JudgeSource` 에 `DECISIONS` 를 더한다.
- `benchmarks/grading/models/` 에 `Grader` 를 구현하는 결정 모델 판정자 하나를 둔다. 분기는 `benchmarks/grading/run.py` `_grader` 한 곳.
  - 질문: 등급은 `score`(기준선 다섯 줄을 criteria 로, 지시문은 루브릭 system 의 등급 기준선 앞부분). 등급 = 기대 점수(score+1)를 반올림. 최빈값(argmax)을 쓰지 않는다 — 5로 몰려 판정을 틀린 실측이 있다.
  - 고칠 곳(fix_tag)과 게이트는 루브릭이 요구할 때 `choice`·`noul` 로 묻는다. 답은 `JudgeText.to_judgment` 로 `Judgment` 를 만든다. 이유(reason) 칸은 결정 API 가 주지 않으므로 빈 문자열이 아니라 「결정 모델 판정, 이유 없음」을 뜻하는 고정 문구로 둔다.
  - HTTP 는 `open_judge_http` 의 클라이언트를 써서 계측·카세트·`--replay` 를 그대로 탄다. 절대 URL(게이트웨이 origin + `DECISIONS_PATH`)과 Authorization 은 어댑터가 넣는다. `DECISIONS_PATH`·`NO_TRAINING` 은 제품 `src/heymoa/infrastructure/llm/decisions.py` 상수를 재사용한다.
  - 응답 `usage.cost` 를 실비로 읽는다. 읽지 못하면 meter 의 기존 거절 경로를 탄다.
- 단가 사전 확인(`benchmarks/commands/judging.py`)이 DECISIONS 에도 걸리게 한다.
- 주장 판정자(claims)와 실시간 단위 대조·회의 간 연결 판정은 바꾸지 않는다(이슈의 범위 밖).

## 3. 단가표

- 쓰는 단가표(`benchmarks/settings.yml` 이 가리키는 yml)에 결정 모델 11개를 더한다: typesafe/jev-1.13, typesafe/jev-1.14, liquid/d1.2-ultra, morph/reflex, perplexity/pplx-decider-v1.2, cloudflare/clef, google/gemini-decision-1, microsoft/microsoft-decision-1, baseten/mammoth-1, nace-ai/drex-max, openai/gpt-6-luna-decisions. 단가는 OpenRouter 모델 목록의 값을 쓰고, 못 구하면 실측 건당 비용의 상한으로 적고 출처를 주석 한 줄로 남긴다.

## 4. 판정 기준

- 단위 테스트(`-m "benchmark and not eval"`): 실비가 있는 줄과 없는 줄이 섞인 원장의 잔액, 실비로 상한에 닿아 거절, decisions 판정자의 score→등급 변환(기대 점수 반올림), usage 없는 응답의 거절, 카세트 재생에서 과금 0.
- 검사 넷 통과.
- 실측 한 번: model-sweep 요약 결과 한 폴더를 `--judge-source decisions` 로 채점해 앞선 바깥 스크립트(`offline/big_seat.py`) 값과 같은 수준인지 본다.
