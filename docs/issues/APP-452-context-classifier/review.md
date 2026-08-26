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

**회차 번호를 여기서 다시 1부터 센다.** 커밋 메시지의 "리뷰 회차 N"도 이 계열이다.
위 회차 1~3은 옛 브랜치의 것이고 두 계열은 같은 코드를 안 본다.

## 재시작 회차 1 — 2026-08-26 — HEAD `d4a5bf2` — 범위: 전체(dev 대비)

지적 4건 (P1 3 · P2 1). 수용 3 / 반려 1. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P1 | blast | `VectorCache` 가 상한 없이 자람 | `container/__init__.py:169` | 수용 |
| P1 | blocking | RESOLVE 묶기 뒤 `rawDeltaCount` 가 server 재계산과 어긋남 | `contract/project.py:87` | 수용 |
| P1 | blocking | `creates`+`updates` 합계 14 가능 | `contract/output.py:142` | **반려** |
| P2 | local | 짧게 온 임베딩 응답이 해시를 `_inflight` 에 남김 | `inputs/vectors.py:110` | 수용 |

**반려 사유.** 지적의 사실(합계 14 가능)은 맞지만 "그래서 apply 가 거절된다"는 재현 경로를
못 짚었다. `spec.md:445-455` 의 preflight 불변식 목록에 count 상한 거절 규칙이 없고, 8개가
오면 `reading/resolve.py` 의 unit 예산이 초과분을 `SEMANTIC_UNIT_LIMIT` 으로 drop 해
`rawDeltaCount == deltas + drops` 가 유지된다. server 가 같은 값을 재계산하므로 어긋나지 않는다.
남는 것은 `rawDeltaSaturated` 가 `== 7` 이라 8 이상에서 false 로 읽히는 것뿐이고, 그것은
apply 계약을 바꾸는 결정이라 spec 으로 넘긴다.

`rawDeltaCount` 수정은 **기존 테스트가 그 결함을 계약으로 못박고 있어서** 같이 뒤집었다.

## 재시작 회차 2 — 2026-08-26 — HEAD `efc70b9` — 범위: 증분 + 수정이 닿은 주변

지적 1건 (P3 1). 수용 1 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P3 | local | `semantic_unit_count` 설명이 실제 집계 범위와 다름 | `contract/project.py:56` | 수용 |

회차 1에서 내가 새로 쓴 docstring 이 틀렸다. 그 값은 수락된 unit 만 센다.

**프롬프트에 존재하지 않는 SHA(`d6cf3b8`)를 범위로 적었다.** 실제 증분은 `d4a5bf2..HEAD` 다.
회차는 정상 결과를 냈지만 범위 문장을 믿을 수 없으니 기록해 둔다.

## 재시작 회차 3 — 2026-08-26 — HEAD `9e447b8` — 범위: 전체(dev 대비)

지적 6건 (P1 2 · P2 3 · P3 1). 수용 5 / 사람 판단 1. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P1 | blast | 원장의 모르는 enum 값이 분석 요청 전체를 400으로 만듦 | `schemas/analysis_ledger.py:84` | 수용 |
| P1 | blocking | `candidateLedger`·`sourceCandidates` 가 공통 계약에 없음 | `schemas/analysis.py:153` | **사람 판단** |
| P2 | local | canonical TSID 첫 글자를 안 좁힘 | `schemas/analysis.py:52` | 수용 |
| P2 | local | replay 가 후보 임베딩을 안 기다리고 usage 를 출력 | `tests/replay/cli.py:669` | 수용 |
| P2 | local | `--window 0` 이 기본값 300으로 기록됨 | `tests/replay/cli.py:682` | 수용 |
| P3 | local | `retrieve` docstring 이 같은 모듈과 반대로 말함 | `inputs/retrieve.py:94` | 수용 |

**계약 부재는 사실이다.** `git -C ../docs fetch origin` 뒤 `origin/main:contracts/specs/openapi3-ai.yml`
에 두 필드가 없는 것을 확인했다(기준 `e505b22`). 다만 cross-repo 계약은 APP-453 소유이고
필드가 optional 이라 계약이 없으면 안 올 뿐이라 이 브랜치가 고칠 자리가 아니다.
heymoa-server 세션에 전달했고 **`#164` 에 이미 구현돼 있으며 계약 PR 도 그쪽이 올린다**는
답을 받았다. dead code 라던 판단은 철회한다.

TSID 는 **접수 정규식과 파서가 갈려 있었다.** `Z…` 로 시작하는 id 가 202로 접수되고 모델을
다 부른 뒤 callback 에서 400 이 된다. 파서 쪽으로 합쳤다. `CANONICAL_TSID` 가 "계약과 글자까지
같다"고 단언하던 테스트는 거짓이었다 — 계약에는 `pattern` 이 없다.

## 재시작 회차 4 — 2026-08-26 — HEAD `d706115` — 범위: 전체(dev 대비)

지적 3건 (P2 3). 수용 3 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P2 | blocking | spec 이 shortlist v1 을 계약으로 두는데 구현은 v3 | `spec.md` · `adopting-single-call.md:3` | 수용 |
| P2 | blocking | 단위 테스트가 수집 단계에 encoding 파일을 받아 옴 | `tests/unit/application/live/test_live_batching.py:13` | 수용 |
| P2 | local | 벡터 없는 후보가 의미 축 순위와 `SEMANTIC` 표시를 받음 | `inputs/retrieve.py:127` | 수용 |

의미 축 수정은 **고치기 전 코드로 되돌려 테스트가 실제로 빨개지는 것을 확인**했다.

같은 회차에 heymoa-server 가 계약 변경 둘을 알려 와 함께 반영했다 (APP-453 `#164`).

| 무엇 | 전 | 후 |
|---|---|---|
| 경로 | `context-classification/{snapshot,runs}` | `classification-snapshot` · `classification-runs` |
| `runKey` | opaque `^[A-Za-z0-9_-]{1,64}$` | canonical TSID 13자 |

`runKey` 는 이 spec 이 "opaque 로 유지한다"고 정했던 것을 뒤집은 결정이다. 발급자가 APP-466
이므로 배포 순서(발급이 먼저거나 같이)도 APP-466 이 갖는다.

**server 의 `runKey` 정규식이 실제 TSID 보다 넓다는 것을 회신했다** — `^[0-9A-HJKMNP-TV-Z]{13}$`
는 첫 글자 `G`~`Z` 를 통과시키는데 64비트 TSID 는 `0`~`F` 밖에 안 나온다. 우리가 방금 같은
결함을 맞은 자리다.

## 재시작 회차 5 — 2026-08-26 — HEAD `cd94c8a` — 범위: 전체(dev 대비)

지적 3건 (P1 1 · P2 1 · P3 1). 수용 3 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P1 | blocking | batch 가 출력 스키마의 줄 한도(40)를 넘을 수 있음 | `policies/live_batching.py:61` | 수용 |
| P2 | blocking | 한 검색 레인의 실패가 정상 레인 결과까지 버림 | `persistence/search/rrf.py:25` | 수용 |
| P3 | local | 같은 내용의 후보를 중복 임베딩 | `inputs/vectors.py:80` | 수용 |

`max_batch_lines` 는 스키마의 `line` enum 을 만드는 데만 쓰였고 batch 를 자르는 데는 아무도
안 썼다. 천장을 마지막에 적용하고, **자른 batch 는 종료 경계에서 안 끝나므로 `BOUNDARY` 가
`BACKLOG_PAGE` 가 된다.** 종료 page 를 한 cycle 에 전부 소비한다고 못박던 테스트를 뒤집었다.

## 재시작 회차 6 — 2026-08-26 — HEAD `597e6c1` — 범위: 전체(dev 대비)

지적 1건 (P2 1). 수용 1 / 반려 0. **남은 P1·P2: 0건**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P2 | local | 취소된 임베딩 호출이 `outcome=ok` 로 계측됨 | `observability/embeddings.py:104` | 수용 |

`CancelledError` 는 `Exception` 이 아니라 `BaseException` 이라 실패를 잡아 내리는 쪽으로
쓰면 빠져나간다. 성공했을 때만 `ok` 로 올리고 취소는 따로 센다.

**첫 시도가 출력 0바이트로 조용히 끝났다.** 프로토콜대로 통과로 세지 않고 재시도했다.

## 재시작 회차 7 — 2026-08-26 — HEAD `5c2f9e2` — 범위: 전체(dev 대비)

지적 1건 (P3 1). 수용 1 / 반려 0. **남은 P1·P2: 0건 — 병합 게이트 통과.**

| 심각도 | 위험도 | 무엇 | 어디 | 처리 |
|---|---|---|---|---|
| P3 | local | special token 리터럴이 섞이면 임베딩 사용량이 0으로 찍힘 | `observability/embeddings.py:125` | 수용 |

원인은 `TiktokenMeasure.size_of` 가 `disallowed_special=()` 없이 세는 것이었다. **쌍둥이인
`TiktokenCodec` 은 옛 회차에서 이미 고쳤는데 이쪽만 남아 있었다.** 계측만의 문제가 아니다 —
이 측정기는 색인 청킹에도 쓰여서, 전사에 `<|endoftext|>` 가 섞이면 그 회의의 색인이 통째로
죽는다. `dev` 부터 있던 것이지만 한 줄이고 같은 수정이 이미 승인된 적이 있어 함께 고쳤다.

## 예산 3회를 넘긴 이유

회차 4에서 heymoa-server 의 계약 변경 둘(경로 개명·`runKey` TSID)이 들어왔고, 회차 5·6 에서
임베딩·cycle 계측 +457줄이 새로 들어왔다. **회차마다 새 범위가 생겨서 같은 코드를 반복해
본 것이 아니다.** 같은 파일·같은 종류가 3회째 나온 자리는 없다.

## 하네스가 고쳐 준 진단

heymoa-harness 세션이 확인한 것 — `adr/0001-tsid-external-id.md` 가 **2026-07-11에 이미
「채택됨」** 이었고 "외부로 나가는 식별자는 TSID, 계약에서 13자리 문자열"까지 단정형으로
적혀 있었다. **heymoa-server 가 뒤집은 것이 아니라 이 spec 이 한 달 전부터 서 있던 결정을
안 읽고 다른 형식을 적은 것이다.**

그래서 갈린 여섯 자리는 갈래 셋이 아니라 하나로 접힌다 — **spec 이 자기가 소유하지 않은
사실을 옮겨 적었다.** 머리에 `근거 계약·ADR` 줄을 신설해 그 자리를 만들었다.

## 남은 것

- 승인된 private semantic TEST eval (`APP452_PRIVATE_EVAL_ROOT` artifact 부재로 미실행)
- 사람의 최종 수동 검토
- 실측치 넷(가중합 상수·channel 이름·`shortlistVersion`·RRF 조합)은 지금 실제와 맞춰 뒀지만
  **값을 이 문서가 들고 있다.** `ClassificationPolicy` 를 가리키게 바꾸지 않으면 policy 가
  움직일 때 또 갈린다
- 품질 게이트(회의 유형 6종 × 10세션)는 표본에 2종이 0건이라 **판정할 수 없다.** 기준이
  아니라 열린 질문으로 내려야 한다
- APP-459 spec 의 `runKey` opaque 서술 (452는 고쳤고 459는 남았다 — 그쪽 소유)
- 이름 충돌: `agent/live/contract/wire.py` 와 `application/dto/live_context.py` 의 delta 6종이
  같은 이름이라 `reading/transformation.py` 가 별칭을 여섯 번 쓴다. **별칭이 필요하면 이름이
  틀린 것**이지만, 손대면 실험이 방금 만든 파일 셋을 또 건드린다
