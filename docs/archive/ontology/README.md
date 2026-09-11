# heymoa-ontology 실험 아카이브

**읽기만 한다.** heymoa-ontology `4e2f86a` 의 실험 보고서와 확정 수치·규정을 그대로 옮긴 것이다.
형식을 바꾸지 않았고 고치지 않는다. 다시 돌리는 자리가 아니라 인용의 출처로 읽는 자리다.

과거 수치는 ontology 자기 그래프로 잰 것이라 지금 제품 코드로 잰 값과 직접 비교하지 않는다.
어느 수를 인용해도 되는지는 [`NUMBERS.md`](NUMBERS.md) 의 철회표가 먼저다.

## 무엇이 어디

| 자리 | 무엇 |
|---|---|
| [`NUMBERS.md`](NUMBERS.md) | 확정 수치 인용표. 철회된 수 17개 표가 맨 앞에 있다 |
| [`REGULATIONS.md`](REGULATIONS.md) | 분모·표본·판정 규정 |
| [`MAPPING.md`](MAPPING.md) | ontology 옛 경로 대응표 |
| `experiments/` | v072~v090 회차의 보고서·설정·manifest·판정 요약 (44개 파일) |
| `legacy-experiments/` | 철회표가 가리키는 v43~v60 회차 보고서 12장 |
| `schemas/` | ontology 데이터셋 `curated/` 행의 필드 정의. `datasets/store/` 의 열 뜻을 읽을 때 쓴다 |

## 철회표의 회차가 있는 곳

| 회차 | 아카이브 |
|---|---|
| `v43` | [`legacy-experiments/v43-2026-08-18-revision-taxonomy.md`](legacy-experiments/v43-2026-08-18-revision-taxonomy.md) |
| `v49` | [`legacy-experiments/v49-2026-08-18-record-vs-state.md`](legacy-experiments/v49-2026-08-18-record-vs-state.md) |
| `v50` | [`legacy-experiments/v50-2026-08-18-hedge-overfit.md`](legacy-experiments/v50-2026-08-18-hedge-overfit.md) |
| `v51` | [`legacy-experiments/v51-2026-08-18-containment-guard.md`](legacy-experiments/v51-2026-08-18-containment-guard.md) |
| `v52` | [`legacy-experiments/v52-2026-08-18-gate4-unmeasurable.md`](legacy-experiments/v52-2026-08-18-gate4-unmeasurable.md) |
| `v53` | [`legacy-experiments/v53-2026-08-18-screen-reproducibility.md`](legacy-experiments/v53-2026-08-18-screen-reproducibility.md) |
| `v54` | [`legacy-experiments/v54-2026-08-18-fact-flip-crossread.md`](legacy-experiments/v54-2026-08-18-fact-flip-crossread.md) |
| `v55` | [`legacy-experiments/v55-2026-08-18-reversal-holdout.md`](legacy-experiments/v55-2026-08-18-reversal-holdout.md) |
| `v56` | [`legacy-experiments/v56-2026-08-18-meeting-type.md`](legacy-experiments/v56-2026-08-18-meeting-type.md) |
| `v57` | [`legacy-experiments/v57-2026-08-18-prompt-vs-model.md`](legacy-experiments/v57-2026-08-18-prompt-vs-model.md) |
| `v59` | [`legacy-experiments/v59-2026-08-18-server-items.md`](legacy-experiments/v59-2026-08-18-server-items.md) |
| `v60` | [`legacy-experiments/v60-2026-08-18-outside-benchmark.md`](legacy-experiments/v60-2026-08-18-outside-benchmark.md) |
| `v082` | [`experiments/v082-2026-08-25-schema-live-single-floor/`](experiments/v082-2026-08-25-schema-live-single-floor/report.md) |
| `v083` | [`experiments/v083-2026-08-25-schema-live-delta-pairing/`](experiments/v083-2026-08-25-schema-live-delta-pairing/report.md) |
| `v084` | [`experiments/v084-2026-08-25-index-aihub-clean-control/`](experiments/v084-2026-08-25-index-aihub-clean-control/report.md) |
| `v085` | [`experiments/v085-2026-08-25-state-silent-cycles/`](experiments/v085-2026-08-25-state-silent-cycles/report.md) |
| `v086` | [`experiments/v086-2026-08-25-schema-creates-branch/`](experiments/v086-2026-08-25-schema-creates-branch/report.md) |

## 옮기지 않은 것

**발화 본문이 든 파일 55개.** 실험 산출(`artifacts/*.jsonl`)·표본(`samples/`)·재생 기록·전사 대조 페이지에
운영 회의 발화나 재배포가 막힌 외부 데이터의 본문이 들어 있다. 이 레포에 커밋하면 이력에서 지워도
남는다. 원본은 heymoa-ontology `4e2f86a` 에 있다.

- `experiments/replay-pilot-bedrock-qwen.jsonl`
- `experiments/replay-probe-live-A2.jsonl`
- `experiments/replay-probe-live-B1.jsonl`
- `experiments/replay-probe-live-C1.jsonl`
- `experiments/replay-probe-live-C2.jsonl`
- `experiments/replay-probe-live-D1.jsonl`
- `experiments/replay-probe-live-E1.jsonl`
- `experiments/replay-probe-live-E1a.jsonl`
- `experiments/replay-probe-live-E2.jsonl`
- `experiments/replay-probe-live-E2a.jsonl`
- `experiments/replay-probe-live-E3.jsonl`
- `experiments/replay-probe-live-E4.jsonl`
- `experiments/replay-probe-live-E5.jsonl`
- `experiments/replay-probe-live-E6.jsonl`
- `experiments/replay-probe-live-F12-rest.jsonl`
- `experiments/replay-probe-live-F24-a.jsonl`
- `experiments/replay-probe-live-F24-b.jsonl`
- `experiments/replay-probe-live-F24.jsonl`
- `experiments/samples/aihub-meetinglike-8.jsonl`
- `experiments/samples/meetings-sessions-88-8.jsonl`
- `experiments/v073-2026-08-24-semantic-taxonomy-readiness/session-types.tsv`
- `experiments/v082-2026-08-25-schema-live-single-floor/artifacts/replay-probe-live-v082.jsonl`
- `experiments/v082-2026-08-25-schema-live-single-floor/artifacts/replay-probe-live-v082a.jsonl`
- `experiments/v083-2026-08-25-schema-live-delta-pairing/artifacts/replay-probe-live-v083.jsonl`
- `experiments/v083-2026-08-25-schema-live-delta-pairing/artifacts/replay-probe-live-v083a.jsonl`
- `experiments/v084-2026-08-25-index-aihub-clean-control/artifacts/replay-probe-live-v084.jsonl`
- `experiments/v084-2026-08-25-index-aihub-clean-control/artifacts/replay-probe-live-v084a.jsonl`
- `experiments/v085-2026-08-25-state-silent-cycles/artifacts/replay-probe-live-v085a.jsonl`
- `experiments/v085-2026-08-25-state-silent-cycles/artifacts/replay-probe-live-v085aa.jsonl`
- `experiments/v085-2026-08-25-state-silent-cycles/artifacts/replay-probe-live-v085m.jsonl`
- `experiments/v085-2026-08-25-state-silent-cycles/artifacts/replay-probe-live-v085ma.jsonl`
- `experiments/v086-2026-08-25-schema-creates-branch/artifacts/replay-probe-live-v086.jsonl`
- `experiments/v088-dup.jsonl`
- `experiments/v088-retriever.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/baseline.0RD725789VRZH.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/baseline.0RFTWDYR1SRSQ.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/baseline.0RFV4G4DHSRXR.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/baseline.0RFVDEFTXSRXZ.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/baseline.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/integrated-v1.0RD725789VRZH.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/integrated-v1.0RFTWDYR1SRSQ.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/integrated-v1.0RFV4G4DHSRXR.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/integrated-v1.0RFVDEFTXSRXZ.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/integrated-v1.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/superseded/20260902T084631Z/baseline.0RD725789VRZH.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/superseded/20260902T084631Z/baseline.0RFTWDYR1SRSQ.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/superseded/20260902T084631Z/baseline.0RFV4G4DHSRXR.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/superseded/20260902T084631Z/baseline.0RFVDEFTXSRXZ.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/superseded/duplicate-runs/baseline.0RD725789VRZH.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/artifacts/superseded/duplicate-runs/baseline.0RFTWDYR1SRSQ.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/pages/pairs-1.html`
- `experiments/v090-2026-09-02-schema-integrated-v1/pages/report-1.html`
- `experiments/v090-2026-09-02-schema-integrated-v1/pages/transcript-1.html`
- `experiments/v090-2026-09-02-schema-integrated-v1/pilot/baseline.jsonl`
- `experiments/v090-2026-09-02-schema-integrated-v1/pilot/integrated-v1.jsonl`

**실험 코드 8개.** 원본에 그대로 있고, 옮기면 이 레포의 린트가 옛 코드를 검사한다.

- `experiments/v072-2026-08-21-schema-fact-edges/code/schema.py`
- `experiments/v075-2026-08-21-schema-record-hub-leakage/code/schema.py`
- `experiments/v076-2026-08-21-schema-bitemporal/code/schema.py`
- `experiments/v082-2026-08-25-schema-live-single-floor/code/schema.py`
- `experiments/v083-2026-08-25-schema-live-delta-pairing/code/schema.py`
- `experiments/v084-2026-08-25-index-aihub-clean-control/code/index.py`
- `experiments/v085-2026-08-25-state-silent-cycles/code/state.py`
- `experiments/v086-2026-08-25-schema-creates-branch/code/schema.py`

`legacy/` 의 나머지(2.0G)는 옮기지 않았다. 철회표가 가리키는 보고서만 옮겼다.

**데이터셋 정제 기록 넷과 AI Hub 표본.** 인용의 출처로 읽는 자료가 아니고, 영어 외부 원본 조각이 섞였는지
대조할 기준이 없다(아래 대조는 한국어 회의 전사만 기준으로 한다). 원본에 그대로 있다.

- `datasets/elitr-en-queries-2482/dropped.jsonl` — 정제에서 뺀 416 줄(`where`·`why`)
- `datasets/server-speaker-sessions-24/dropped.jsonl`·`-29/dropped.jsonl` — 정제에서 뺀 132 줄씩(`doc_id`·`unit_id`·`why`)
- `datasets/meetings-segments-2222/errors.jsonl` — 라벨링 오류 3,319 줄
- `datasets/aihub-sessions-8872/sample.tsv` — AI Hub 표본. 비상업 라이선스라 재배포하지 않는다

나머지 열넷의 `dropped.jsonl` 은 비어 있다.

## 본문을 뺐는지 어떻게 확인했나

파일마다 본문을 담는 필드(`text`·`content` 등)에 긴 문자열이 있거나, 데이터 파일에 긴 한국어 문장이 20개를
넘으면 본문이 든 것으로 봤다. 남은 보고서와 확정 수치·규정 문서는 한국어 조각을 실제 회의 전사 283,312줄과
대조해 일치가 0건이었다.

**대조의 한계.** 대조 기준에 `meetings-sessions-88` 전체(8 세션 표본만 있었다), 운영 DB 의 명제·항목 내용,
AI Hub 본문이 없었다. 그 원본에서 온 인용이 있었다면 이 대조가 못 잡는다.
