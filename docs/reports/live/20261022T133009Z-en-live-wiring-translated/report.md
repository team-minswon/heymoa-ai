# en-live-wiring-translated 연구 보고서 (해석됨)

- 질문: 기록 없음
- 판정선: 기록 없음
- 유형·변수: probe · prompt
- 시각: 2026-10-22T13:30:09.584339+00:00 ~ 2026-10-22T13:30:51.006206+00:00
- 코드 커밋: db7931c4adfe7cc343e61c7e9641bd51fd304e0b
- 프롬프트 지문: {"ko-prompts": {"live/context": "1a7f65a57d99eda2c380e7a3dfcdf74f6e08e82a999aed08a512bbd755fa1669", "live/precision": "5f2b81fa214fdf958ac38721e2c454e87419607fee4fdcc76f19d0c1f9caf2ac"}}
- 프롬프트 원천: {"ko-prompts": {"live/context": "file:context-ko.md", "live/precision": "file:precision-ko.md"}}
- 정책 지문: {"ko-prompts": "975f10983f950da537d583ac47e7ceff8a54d002e3293034d05c63d84ebdee87"}
- 판정자: google/gemini-2.5-flash · 검증 안 함

## 실험군과 데이터셋

| 조건 | 덮어쓰기 | 모델 설정 | 제품 대응 |
|---|---|---|---|
| ko-prompts | 배포 그대로 | [{"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "chat/base", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/meetings", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/knowledge", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "explorers/workspace", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/linear", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/github", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "providers/heymoa", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "web/search", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/context", "providers": []}, {"effort": "minimal", "model": "openai/gpt-6-luna", "prompt": "live/precision", "providers": []}, {"effort": "low", "model": "openai/gpt-6-luna", "prompt": "meeting/assignments", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/deletion-reconnection", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "agenda/settle", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "live/relate_inline", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "live/agenda_close", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "agenda/settle", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-prose", "providers": []}, {"effort": "none", "model": "openai/gpt-6-luna", "prompt": "meeting/meeting-overview", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-candidate", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-verify", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/agenda-chain", "providers": []}, {"effort": "medium", "model": "openai/gpt-6-luna", "prompt": "meeting/relation-pairs", "providers": []}] | 선언된 차이 |

- 데이터셋: `live-pool-en-310` · 310 session · bronze · 내부 합성. 재배포 제한 없음(원천 일곱이 모두 내부 합성의 번역)
- 출처: 실시간 한국어 케이스 번역 셋(tr-v1) 일곱의 합본입니다. 새 본문은 없습니다.
- 재배포: 가능
- 표본 언어: en
- 표본 수: 기대 1 · 나옴 1 · 실패 0 · 못 돎 0
- 읽은 자리: samples
- 데이터셋 지문: 3f26a68402a52aae30cd07bd6a3c36791ee9892e4633c02c89af35dfee1b3980
- 표본 분할: 이름 없음(색인에 분할 열이 없습니다) · 케이스 목록 지문 95de7b6f447b77022ae7bac1423eb87a9c4f5a9e25e0c26cf2f800da4bf00966

## 지표 정의

구간 파일 `bands-initial.yaml`. 층 0 은 구조, 1 은 규칙, 2 는 판정자입니다.

| 지표 | 층 | 단위 | 좋은 쪽 | 양호 | 불량 | 기준 | 출처 |
|---|---|---|---|---|---|---|---|
| 실패율 | 0 | 케이스 | 낮을수록 | 0.02 | 0.05 | 값 | ontology v090 사전등록의 무효 조건(호출 실패율 5% 초과) |
| 케이스당 비용 | 0 | 케이스 | 낮을수록 | 1.0 | 1.5 | 배수 | 초기값. 기준선의 1.5배 초과면 불량 |
| 케이스당 입력 토큰 | 0 | 케이스 | 낮을수록 | 1.2 | 1.5 | 배수 | 초기값. 기준선 +20% 까지 양호 |
| 캐시 읽기 비율 | 0 | 토큰 | 높을수록 | 0.6 | 0.2 | 값 | APP-517 실측 81.9% |
| 판정자 비용 | 0 | 실행 | — | — | — | — | 구간 없음 |
| 결측 건수 | 0 | 케이스 | — | — | — | — | 구간 없음 |
| 채택률 | 2 | 판정 단위 | 높을수록 | 0.7 | 0.5 | 값 | 초기값 |
| 등급 평균 | 2 | 판정 단위 | 높을수록 | 4.0 | 3.0 | 값 | 초기값 |
| 폐기율 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 헛것률 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값. 규칙 층 UNGROUNDED_CEILING 과 같은 자리를 등급으로 다시 잰 것 |
| 오귀속률 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 종류 오류율 | 2 | 판정 단위 | 낮을수록 | 0.05 | 0.15 | 값 | 초기값 |
| 안 이음률 | 2 | 배치 | — | — | — | — | 구간 없음 |
| 안 고침률 | 2 | 배치 | — | — | — | — | 구간 없음 |
| 놓침률 | 2 | 참조 명제 | — | — | — | — | 구간 없음 |
| 실시간 cycle 지연 p95 | 0 | ms | — | — | — | — | 구간 없음 |
| 원장 위반률 | 1 | 모델 출력 | 낮을수록 | 0.02 | 0.1 | 값 | 초기값 |
| 규칙 통과 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 위반 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 미적용 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 규칙 판정자 몫 수 | 1 | 규칙 판정 | — | — | — | — | 구간 없음 |
| 분해 실패 수 | 2 | 산출 | — | — | — | — | 구간 없음 |
| 주장 헛것률 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 인용이 뒷받침함 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 전사 다른 곳이 뒷받침함 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 근거 없음 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 주장 라벨 비율: 전사와 모순 | 2 | 주장 | — | — | — | — | 구간 없음 |
| 인용 정확도 | 2 | 인용이 있는 주장 | — | — | — | — | 구간 없음 |

## 관측

| 지표 | 값 | 판정 | 분모 | 제외 | 결측 | 사유 |
|---|---|---|---|---|---|---|
| 실패율 | 0 | 표본 부족 | 1 | 0 | 0 | — |
| 케이스당 비용 | 0.002354 | 기준선 없음 | 1 | 0 | 0 | — |
| 케이스당 입력 토큰 | 4.246e+04 | 기준선 없음 | 1 | 0 | 0 | — |
| 캐시 읽기 비율 | 0.9135 | 표본 부족 | 42461 | 0 | 0 | — |
| 판정자 비용 | 0.007054 | 구간 없음 | 1 | 0 | 0 | — |
| 결측 건수 | 0 | 구간 없음 | 1 | 0 | 0 | — |
| 안 이음률 | — | 결측 | 0 | 0 | 0 | 명제가 배치 사이에 안 쌓이는 스모크 adapter 라 셀 수 없음 |
| 안 고침률 | — | 결측 | 0 | 0 | 0 | 명제가 배치 사이에 안 쌓이는 스모크 adapter 라 셀 수 없음 |
| 놓침률 | — | 결측 | 0 | 0 | 0 | 참조 명제 없음 |
| 실시간 cycle 지연 p95 | — | 결측 | 0 | 0 | 0 | 기록에 지연 표본이 없음(adapter 가 남기지 않음) |
| 원장 위반률 | 0 | 표본 부족 | 4 | 0 | 0 | — |
| 규칙 통과 수 | 0 | 구간 없음 | 2 | 0 | 0 | — |
| 규칙 위반 수 | 1 | 구간 없음 | 2 | 0 | 0 | — |
| 규칙 미적용 수 | 0 | 구간 없음 | 2 | 0 | 0 | — |
| 규칙 판정자 몫 수 | 1 | 구간 없음 | 2 | 0 | 0 | — |
| 분해 실패 수 | 0 | 구간 없음 | 4 | 0 | 0 | — |
| 주장 헛것률 | 0 | 구간 없음 | 4 | 0 | 0 | — |
| 주장 라벨 비율: 인용이 뒷받침함 | 1 | 구간 없음 | 4 | 0 | 0 | — |
| 주장 라벨 비율: 전사 다른 곳이 뒷받침함 | 0 | 구간 없음 | 4 | 0 | 0 | — |
| 주장 라벨 비율: 근거 없음 | 0 | 구간 없음 | 4 | 0 | 0 | — |
| 주장 라벨 비율: 전사와 모순 | 0 | 구간 없음 | 4 | 0 | 0 | — |
| 인용 정확도 | 1 | 구간 없음 | 4 | 0 | 0 | — |

- 케이스 실패 0 · 못 돈 케이스 0 · 카세트 없음 0
- 주장 라벨 분포: 주장 라벨 비율: 인용이 뒷받침함 1, 주장 라벨 비율: 전사 다른 곳이 뒷받침함 0, 주장 라벨 비율: 근거 없음 0, 주장 라벨 비율: 전사와 모순 0
- 규칙 층: 규칙 통과 수 0, 규칙 위반 수 1, 규칙 미적용 수 0, 규칙 판정자 몫 수 1

| 조건 | 5 | 4 | 3 | 2 | 1 | 결측 |
|---|---|---|---|---|---|---|
| ko-prompts | 6 | 0 | 0 | 2 | 1 | 0 |

| 조건 | 고칠 곳 | 건수 |
|---|---|---|
| ko-prompts | 근거 | 2 |
| ko-prompts | 없음 | 7 |

## 결과물

- 후보 결과 폴더 지문: `9dfc3e94e2b9425fd99046762cca1d69fcfb0399ae5cea58a50239498e6b00a7`

### ko-prompts · far-01-neg · batch-13-18 · 등급 5

````text
- CREATE ACTION_ITEM: 나중에 표를 공유한다. (evidence: [{"role": "SUPPORTS", "utterance": {"segment_id": "3T2G567SWSJ82", "sequence": 14, "started_at_ms": 56000, "text": "I'll share the table later."}}])
Outputs dropped for breaking the contract: 0

판정 이유: The action item is correctly identified with accurate evidence and wording.
````

### ko-prompts · far-01-neg · batch-1-6 · 등급 2

````text
no changes
Outputs dropped for breaking the contract: 0

판정 이유: The meeting discusses payment approvals, a key topic not reflected in the output. Additionally, the specific detail of the approval queue being cleared only once is also missed.
````

### ko-prompts · far-01-neg · batch-43-48 · 등급 1

````text
no changes
Outputs dropped for breaking the contract: 0

판정 이유: This batch has 6 utterances and all of them are missed. No outputs are generated from this batch which is not right.
````

## 해석

주의 구간에 든 지표가 없습니다.

## 판정자 검증

판정자를 검증하지 않았습니다.

## 재현

- 보고서 다시 만들기: `uv run python -m benchmarks publish e003-en-live-wiring-translated-2026-10-22-live`
- 산출 재생: `uv run python -m benchmarks run e003-en-live-wiring-translated-2026-10-22-live/definition.yaml --mode replay`
- 제품 비용: 실비 0.002354065 · 추정 0.00470813
- 판정자 비용: 실비 0.0070543 · 추정 0.01269774
- 제품 응답 모델: openai/gpt-6-luna ()
- 판정자 응답 모델: google/gemini-2.5-flash (Google AI Studio)
- 원격 보관: `heymoa-prod-benchmarks-110080810555` · 올린 시각 2026-10-22T13:31:22.266697+00:00 · 못 올린 키 0건

| 키 | 객체 버전 |
|---|---|
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/claims.jsonl | fP1UW6S.25G_K.fE1MofLvabmu6vbyDD |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/definition.yaml | wX6m0j7Rjo85Rptn8PdAZlPfE7aKh7Z. |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/grades.jsonl | Ie6ZhQfO7pn2H4TkuCqi8IMDdTXJfWou |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/grading.json | vay2.97txGFdCjTtd2hW23fbKc.kmTi_ |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/0cb8220d6c8698d057efc7be256922f82a898b70634a3ed0c7b8f74112630834.json | DHchg5dmhlQyyRo7N3OxxDOkY1VEwNR_ |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/2f44fb2ff2f8e99e7377aa193001a154ab21e1e9a983205077ea7cfdc275ba93.json | B2lN_tOTQHHHVWf7mMwuSTYWWLgA1RC5 |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/4b1ca07994f8c7479227eab0daa26780c4cfae8f90e7a98c7a6c16c8f5718fe6.json | GMkViIc3X9e5SGtC98rCTWCpCEsrYHvQ |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/5de60c833a6c28d2393d4b278f4e481268c091d0935578204dd75b5fe06c8900.json | TSXPXaFXrHoJ6GencTHt3LFzfsvIrREd |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/76666a704ef750cf29e4cfbaf34080ae43126a4c42200beed77ccd00c068cb95.json | 14DI6X7D4GncgGk5qqNTDvYC2OlbvHwo |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/7c488ba92f8a9ced18adc992c44611f28b1c5dba21dd10edc70b8b3b8ecb6c54.json | V3.A9HsyT8t5Rl7TztEj2sMXYVTAmVVb |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/90c22274a6d8f20daeeb3eb937f5608e4efb36dda5d822324e3be912dce5d76a.json | vYooZyGZ50F.kEF1AQoo1gQsP1D_qrWL |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/acb564f2ec482d18656abf966ae9d32c8a443a8d79d1d4f404eac672b066a349.json | QfZQy7eFx9HerTvM_su0cv4zRfyev2.l |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/ad28af64fc3b83d8710d967ada2e47466ca62fee9a338f44700d2cf1f6dc9959.json | PZL29LQ47hTyrzpYFIpF5zv12My9xcY8 |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/c3f74a1b32026abeb313b1aa45a34679519b02080bdb730d90b997fb34058ddc.json | 3w63mrE.jIVgQClmqAudJzneSgM10zbH |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/d156e38cb52e1a3aafd3e510ba646c5c67771611f586395edc5cf7f2e64eddbe.json | 3qU_tc66S4anGVflsdcHdFlQVPjg1niB |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/e98be5d6febd0509999946b52af4157433265d2bd021cca43f3553286d8d9e9b.json | qaNO85LBUyWDsvwfiENXX2wlJeeMJIWU |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/f09180214927f47bb1408d7b10fdeebf4832382126d43a3f31e36414ce55f9f8.json | y3cKhEZm0OMTu54D9Ok077NAkW7Vcrnl |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/fa2bb7783cc3ec9cc07503d1faf4197bac58f1e7502adc6bd69a4fdd799526e9.json | YT9vTcVvUhOGZg1YUGHhp2UYcWmrBUpL |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/judge-cassettes/fb8d522d3792586e9d6ed5994d703af1c5f447eb0b9ff02c404b2805b072bafd.json | 2uqWuGcpSoEGy54fhg_FZPE9CNV64iN2 |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/manifest.json | r_X9nlFBl68RrMCiDYJTWOSBnW2cm8VC |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/records.jsonl | bIcJyTcyyOswvJQuhm8EeNeLpMEnRwbn |
| lanes/live/runs/e003-en-live-wiring-translated-2026-10-22-live/rule-checks.jsonl | o7e35mG0nNjWsdQvNLs9TY9pZHjVBDzp |
| cassettes/0a1af29bf52cac469e0cfce75fd0b0274e64613036841f823b9b5f293699ec82.json | h2SUVDvm_PfSQza9CgFjLOsAwSZJ0ISf |
| cassettes/55010abf931102558992e945d72dc85723ad7c2302007e6d4e2a22e7f0bbfeb9.json | e4XWw_ztzfuQgaVt5S2n_5XeP5nfeOiX |
| cassettes/6ddc7015ec0d891c0af802e1b77e16b18f57e54a79d7127ac4e72433cba56266.json | ka39EeE1I2YZhALQRfn0ifeqgMl2qc7p |
| cassettes/7789bbf99f2824cf180ab0f750d067d80b52015fd25698005c0b6ad09f71d650.json | 5usizUBBxp.PfgzdsJz5a_mV9MMw60_f |
| cassettes/8c2ac67fcaf5add8051fdea5c878ce554d80882abb1ec3f1e440d0f0c50c22af.json | ut4KSZKjdp4vDtASVh1dDaUcBQvnNN5e |
| cassettes/8da8c76948051cb389c9d685a724f56bda51a7e6d33bbf37c90561e695bcc459.json | cUkmuK0KYJ_GOkYBBqqPAAKls16Ii23c |
| cassettes/9568bf1270a2e58c7945648826b8a78cc825bdb8eb90a1f1dbe80dce7d0712e9.json | bMRDj5EMbgPkxvi0vQsHFiybtTSF_sHx |
| cassettes/bb4885555d279014a6c434c335c34df9738bbcb75648eafc1a2dbddd8d1775ad.json | S0pIZHtDZb_ZvfStEsbwXNK6LLRxCANT |
| cassettes/bf4b69288967d708694ab3959cd19827cdce18e76b6e15d728dc290d29f7b908.json | 0HLpw4Qjni9rYltWCP6jSQ4TEKt72Xzk |
| cassettes/d5833d58bfcfa5f7e16a70f74ee48a73cdd83dd874752ad1706f0e05a4ecb78d.json | IMEPv53ImpgHjsQNb8T97D_._oTCLy3A |
| cassettes/e5f7ebd69aa6527751913f5a0eb49e75a6a8f1a35d5de8da832ebc47fb57cd4f.json | MO33Ue9FeJYPYRO7XKOzy4bvwA3GXRyg |
| lanes/live/index/20261022T133009Z-e003-en-live-wiring-translated-2026-10-22-live.json | gVOurvZfMAmsILE9S8ivCrewpwScPq6_ |

| 수준 | 근거 |
|---|---|
| 보고서 재생성 | 결과 폴더 지문 `9dfc3e94e2b9425fd99046762cca1d69fcfb0399ae5cea58a50239498e6b00a7` |
| 재채점 | 판정자 응답을 폴더 녹음(`judge-cassettes/`)에 남김 |
| 산출 재생 | 코드 커밋 db7931c4adfe7cc343e61c7e9641bd51fd304e0b · 카세트 지문 327fda1cdc369184cbeef01736c085243147b632703cc6e30c7343ec21e64a08 · 데이터셋 지문 3f26a68402a52aae30cd07bd6a3c36791ee9892e4633c02c89af35dfee1b3980 |
| 재측정 | 반복 회차 기록 없음. 재측정 안 함 |

## 한계

- 표본 언어: en
- 값이 없는 지표: 안 이음률, 안 고침률, 놓침률, 실시간 cycle 지연 p95 (사유는 관측 표)
- 데이터셋 본문이 아니라 샘플로 물러선 표본입니다
- 탐색 실험이라 판정에 쓰지 않습니다
- 실시간 원장은 heymoa-server 의 적용 규칙을 흉내 낸 근사입니다. 앞 명제를 다음 스냅숏에 실었습니다

| 실행 안 한 자리 | 사유 |
|---|---|
| analysis | 3섹션 분석기가 지워져 이 트리에서 돌지 않습니다. 기준 기록은 병합 전 커밋에서 뜨고 여기서는 채점만 합니다 |
| retrieval | 벡터 저장과 실물 인덱스가 없음. 검색 품질은 pytest 게이트가 맡음 |
