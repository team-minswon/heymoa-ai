# APP-452 codex 리뷰 기록

## 회차 1 — 2026-08-25 — HEAD `a67ed3e` — 범위: 전체(dev 대비)

지적 4건 (P1 2 · P2 2). 수용 4 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P1 | blast | 금지 operation 위반이 품질 게이트에 안 닿음 | `_quality/aggregation.py:66` | 이 브랜치에서 수정 |
| P1 | blast | 실시간 분류 모델의 provider 내부 재시도 | `agent/live/classifier.py:51` | APP-466(#120)에 이미 반영 |
| P2 | blocking | tokenizer가 special token 리터럴을 거부 | `llm/tokenizer.py:18` | APP-466(#120)에 이미 반영 |
| P2 | local | 분류기에 Langfuse callback 미전달 | `container.py:180` | APP-466(#120)에 이미 반영 |

### 이 브랜치에서 고친 것

`matching.py`가 `forbidden_operation_violations`를 계산해 `MatchReport`에 담는데,
`aggregation.py`가 그것을 읽지 않아 `QualityReport`에도 `gates.py`에도 도달하지 않았다.
답변 불가능 Question을 모델이 `RESOLVE`해도 다른 지표만 넘으면 `require_quality()`가
통과했다. spec.md:379의 "false Question closure 0건"이 판정되지 않는 상태였다.

`QualityReport.forbidden_operation_violations`를 더하고 `failures()`가 0건을 요구하게 했다.
회귀는 `test_quality_gate는_금지된_operation_출력을_통과시키지_않는다`가 갖는다 —
게이트 검사 두 줄을 지우면 `AssertionError`로 실패하는 것을 확인했다.

### 자식 PR로 넘긴 셋

셋 다 `feat/app-466/live-dispatch`(`58c6fa1`)에 이미 있다. 파일 단위로 대조했다.

| 지적 | 466의 상태 |
|---|---|
| `max_retries=0` | `models.chat_model(LIVE_CONTEXT_NODE, max_retries=0)` |
| `disallowed_special=()` | `llm/tokenizer.py` |
| Langfuse callback | `build_live_context_classifier(models, prompts, tracing)` + `LiveClassifierObserver` |

브랜치 계층 규칙상 APP-452는 자식 APP-466이 들어온 뒤에만 `dev`로 간다. 셋은 #120이
판정하고, 452가 `dev`로 갈 때 전체 범위 회차에서 다시 확인한다.

**한 번 잘못 넣었다 되돌린 이력이 있다.** 이 셋을 452 브랜치에 직접 커밋했다가
`a67ed3e`로 되돌렸다. 466 worktree에 있던 작업물이 452 worktree에 남아 있던 것을
452의 것으로 오인한 것이다. 리뷰가 같은 셋을 다시 짚은 것은 결함이 실재한다는
확인이지, 452가 고쳐야 한다는 뜻이 아니다.

## 회차 2 — 2026-08-25 — HEAD `bafde7d` — 범위: 증분(`a67ed3e..HEAD` + `_quality` 주변)

지적 1건 (P2 1). 수용 1 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P2 | local | 성공한 평가가 slice 지표를 산출물로 안 남김 | `test_quality.py:49-51` | 전체 리포트 출력 추가 |

회차 1에서 고친 게이트 연결과 회귀 테스트는 지적이 없었다.

`record_property`와 표준 출력에 `V2EntryReport`만 남아서, 평가가 통과하면 kind·회의 유형별
precision/recall과 phenomenon별 wrong-kind absorption을 사후에 볼 수 없었다.
plan.md:996-997이 "aggregate만 내지 않고 여섯 회의 유형과 phenomenon별 표본 수, precision,
recall, wrong-kind absorption, false closure를 함께 출력한다"고 적은 것과 어긋난다.

`app452_quality`(JUnit property)와 `APP452_QUALITY`(표준 출력)로 `QualityReport` 전체를
남긴다. 점수와 개수, ontology label뿐이라 private text가 들어가지 않는다. 기존
`app452_v2_entry`는 README가 문서화한 계약이라 그대로 둔다.

## 회차 3 — 2026-08-25 — HEAD `8ec0609` — 범위: 증분(`bafde7d..HEAD` + 출력 계약)

지적 1건 (P2 1). 수용 1 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P2 | local | 새 산출물이 README 출력 계약에 없음 | `test_quality.py:53-55` | README 표로 둘 다 명시 |

회차 2의 수정이 코드만 고치고 `tests/evaluation/README.md`의 출력 계약을 안 고쳤다.
그 계약을 따라 수집하는 실행자는 `APP452_V2_ENTRY`만 모아서 이번에 더한 slice 리포트를
놓친다. **회차 2가 "설계를 바꿨으면 문서를 그 자리에서 한 번에 훑는다"를 어긴 것이다.**

README에 산출물 둘을 표로 적고 "둘 다 수집한다"를 남겼다.

## 회차 1~3 뒤에 브랜치가 통째로 바뀌었다

회차 3(`8ec0609`) 이후 이 브랜치는 다른 것이 됐다. 회차 1~3의 판정은 그때의 코드에
대한 것이고, 지금 코드에 대해서는 아무것도 말하지 않는다.

| 무엇 | 규모 |
|---|---|
| 실험 브랜치의 단일 호출안 도입 | +22,270 |
| 도입 뒤 리팩터링 두 번 | 82파일 · 13파일 |
| 소비·재시도 계층을 APP-466으로 절단 | −10,966 |
| 죽어 있던 trigram 레인 수정과 검색 정책 분리 | — |

**"자식 APP-466 병합 뒤 전체 범위 회차 1회"는 폐기한다.** 466 몫을 이 브랜치에서
도려냈으므로 466을 기다릴 이유가 없다. 대신 전체 범위(dev 대비) 회차를 지금 돌린다.

## 남은 것

- 승인된 private semantic TEST eval (`APP452_PRIVATE_EVAL_ROOT` artifact 부재로 미실행)
- 사람의 최종 수동 검토
