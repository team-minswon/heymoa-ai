# 종료 분석이 실시간 후보 원장을 함께 읽는다

- 이슈: [APP-458](https://linear.app/minswon/issue/APP-458)
- 프로젝트: PRO-33 실시간 회의 맥락 분류
- 브랜치: `feat/app-458/ledger-analysis-input` (base `feat/app-452/context-classifier`)
- 영향받는 서비스: heymoa-ai, heymoa-server

## 이슈 본문과 다른 점

Linear의 제목은 「회의 종료 후 **전체 전사 재분류와 차이 산출**」입니다. **두 절이 다 지워졌습니다.**
적대적 리뷰 4회차(계약·아키텍처·실패운영·제품회귀)와 server·web pane 합의로 방향이 이렇게 굳었습니다.

```
전:  종료 후 전체 전사를 별도 run으로 재분류 → 실시간 후보와 견줘 추가·수정·유지 판정
후:  종료 분석이 실시간 후보 원장을 "추가 입력"으로 받는다
     전사를 대체하지 않고, 재분류도 차이 산출도 하지 않는다
```

**대체가 아니라 더하기인 이유**는 원장이 담지 않는 것이 셋이기 때문입니다.

| 무엇 | 근거 |
|---|---|
| 담당자 | 실시간 분류기는 화자를 보지 않습니다 — APP-452 `spec.md:157-159`. 지금 `action_items`는 화자가 `NAMED`면 담당자를 답니다(`sections.yml:66`) |
| 「왜」 | 원장은 "독립 durable proposition이 아닌 근거는 별도 Candidate로 만들지 않는다"(`spec.md:335`) |
| 회귀 판정 | 종료 분석 품질 기준이 `tests/evaluation/analysis/cases/` 6케이스뿐입니다 |

## 결정

| | 결정 |
|---|---|
| R1 | 분석 입력 = 전사(정본) **+ 원장(보조)**. 원장 때문에 분석이 실패하지 않습니다 |
| R2 | 원장은 server가 `POST /internal/v1/analyses` 요청 body에 실어 **밀어줍니다.** AI가 당기지 않습니다 |
| R4 | 채택한 항목에 `items[].sourceCandidates`(`(candidateId, revision)` 배열)를 답니다. **기각 목록·사유는 v1에 없습니다** |
| R5 | 회수 pass(포기 구간 재분류)는 폐기했습니다 |
| R6 | 「추가·수정·유지 차이 산출」을 만들지 않습니다 |
| R7 | 비용 절감은 이 이슈와 분리합니다(3섹션 1회 호출 별도 검토) |
| R8 | 전환 전 A/B가 필요합니다 — `전사만` vs `전사+원장` |

## 배포 순서가 곧 구현 순서다

**heymoa-ai → heymoa-server → heymoa-web.** 뒤집으면 400이고, 그 400은 server의
`AnalysisDispatchHandler`가 **재시도 없이 그 회의의 요약을 마감**시킵니다. `Wire`가 `extra="forbid"`라
그렇습니다(`presentation/schemas/analysis.py`의 `speakerState` 주석이 같은 자리입니다).

거울상도 막아 뒀습니다 — `sourceCandidates`는 **비면 키를 통째로 생략**합니다. 이 키는 원장을 실제로
읽은 실행에서만 생기고 원장은 server가 보내야 오므로, **server가 준비되기 전에는 나갈 수가 없습니다.**

## 무엇을 어디에 뒀나

| 무엇 | 어디 |
|---|---|
| 원장의 도메인 모양과 「쓸 수 있는가」 판정 | `domain/entities/ledger.py` |
| 채택 출처 | `domain/entities/analysis.py`의 `SourceCandidate` |
| 요청 wire 모델 | `presentation/schemas/analysis.py` |
| 프롬프트용 렌더와 번호 표 | `infrastructure/rendering/ledgers.py` |
| 근거 조립과 번호 해소 | `infrastructure/agent/analysis/section.py` |
| callback 필드 | `infrastructure/server/schemas/callback.py` |

**섹션마다 입력을 다르게 두지 않았습니다.** 셋 다 같은 원장을 같은 자리(근거)에서 읽습니다.
섹션별로 다르게 두면 셋이 같은 전사를 쓰고도 캐시 접두사가 갈립니다(`sections.yml`의 경고).

## 원장을 통째로 안 쓰는 조건

받아도 안 쓰는 경우가 둘입니다. **거절하지 않고 전사만으로 갑니다. 버린 사실은 로그로 남깁니다.**

1. 근거의 `segmentId`가 요청 전사에 없을 때 — 다른 회의이거나 전사보다 나중에 읽힌 원장입니다
2. `status`와 `closeReason`의 짝이 안 맞을 때

하나라도 어긋나면 원장 전체를 안 씁니다. 일부만 믿으면 어느 항목이 검토된 것인지가 모호해집니다.

## 이번 범위 밖

- **snapshotKey의 durable 보존** — `analysis_results`에 컬럼을 더하는 migration이 필요하고
  `migrations/`는 APP-466 경계입니다. 지금은 실행 로그로만 남깁니다
- **docs `contracts/specs/openapi3-ai.yml` 갱신** — 첫 commit은 이 pane이 소유하기로 합의했고
  브랜치는 `docs/app-458-ledger-assisted-analysis`입니다. 병합 전까지 contract parity는 새 필드를
  검증하지 못합니다
- **기각 목록·사유·저장·조회** — v1에서 만들지 않습니다

## 곁다리로 고친 것

`tests/unit/presentation/test_contract.py`와 `test_sse_events.py`의 계약 경로가 docs `origin/main`에
없는 옛 위치(`develop/MVP1|MVP2/contracts/`)를 가리키고 있었습니다. **로컬은 skip이라 초록이고
`DOCS_TOKEN`이 있는 CI만 빨개지는** 비대칭이라 오래 안 보였습니다. `contracts/specs/`로 고쳤고,
`REQUIRE_CONTRACT_TESTS=1`로 강제하면 29개가 실제로 돕니다.
