# 전환 전 기준선 — 골든셋 · 검색 · 지연 · 비용

게이트웨이 전환(APP-520) 뒤의 모든 "전환 전과 같은가" 판정이 대조할 값 한 벌이다.

- 실행 일시: 2026-08-31 (KST)
- 환경: 로컬 macOS · 워크트리 `chore/app-517/transition-baseline` (proj-42 @ `1a21093`) · `LLM_API_KEY` OpenAI 직행(전환 전 구성 그대로) · live 지표는 integration 스택(2026-08-28 실회의 로그)
- 재실행: 아래 각 절의 명령을 그대로. 전환 뒤 같은 명령으로 다시 재서 이 문서와 대조한다

## 1. 분석 골든셋 (규칙별)

```
uv run pytest -m eval tests/evaluation/analysis tests/evaluation/retrieval -q
```

**결과: 68 passed · 2 failed · 16 skipped, 44.7s.**

실패 2건은 둘 다 `long-commerce-release` 케이스다 — `decisions_present`, `evidence_supports_item`. **전환 전에도 실패하는 값이므로 전환 뒤 판정 기준은 "이 둘을 제외한 68건이 그대로 통과하고, 이 둘이 더 나빠지지 않는다"이다.** skipped 16건은 환경 가드(사설 dataset 등)로 이 머신에서 원래 안 돈다.

## 2. 검색 대표 질의

질의 목록의 정본은 `tests/evaluation/retrieval/cases/mixed-workspace.json`이고, 기대 노트와 기준 hit/miss가 케이스 파일에 박혀 있다. 이번 실행에서 두 검사(`기준선에서 맞던 질문은 계속 top-1` · `워크스페이스 밖 노트 격리`) 모두 통과 — 기준선 그대로다.

| 질의 | 기대 노트 | 기준 |
|---|---|---|
| 롤백 스크립트는 누가 언제까지 정리하기로 했나요? | 0NOTEDEPLOY01 | hit |
| 새벽에 서비스가 얼마나 멈췄나요? | 0NOTEINFRA001 | hit |
| 커넥션 풀 상한을 얼마로 올리나요? | 0NOTEINFRA001 | hit |
| 프로 요금제 가격이 얼마로 바뀌었나요? | 0NOTEPRICE001 | hit |
| 연간 결제 할인율은 그대로인가요? | 0NOTEPRICE001 | hit |
| 캠페인 집행 예산이 얼마인가요? | 0NOTEMKT00001 | hit |
| 면접은 몇 라운드로 보나요? | 0NOTEHIRE0001 | miss |
| 신규 입사자 계정은 언제까지 발급하나요? | 0NOTEONBRD001 | hit |
| 가입자가 내는 월 부담은 어떻게 달라지나요? | 0NOTEPRICE001 | hit |
| 새 팀원이 첫 출근하면 무엇부터 챙기나요? | 0NOTEONBRD001 | miss |
| (경계) 카나리 배포는 어떻게 하나요? | 워크스페이스 밖 — 안 섞여야 함 | — |

## 3. live 맥락 분류 — 지연·토큰·캐시

출처: integration 스택 `heymoa-integration-ai-1` 로그(2026-08-28 실회의), 관측 한 줄
(`실시간 classifier 호출` · `실시간 분류 cycle`) 집계.

| 지표 | 값 |
|---|---|
| 분류 cycle 지연 | 평균 **2,435ms** · 최대 5,337ms (n=10) |
| 그중 모델 호출 | 평균 **1,809ms** (n=10) |
| 호출당 input token | 평균 2,555 (총 25,552 / 10) |
| 호출당 output token | 평균 114 (총 1,139 / 10) |
| **캐시 읽기 비율** | **81.9%** (cache_read 20,916 / input 25,552) — 전환 뒤 이 값이 조용히 0이 되는 것이 관측 재연결(APP-521)이 잡아야 할 첫 신호다 |
| 임베딩 호출 | 18회 · 평균 478ms · 총 2,172 token (`text-embedding-3-small`) |

재실행: `docker logs heymoa-integration-ai-1 | grep "실시간 classifier 호출"` 집계 (awk 합산).

## 4. 분석 섹션 지연

골든셋 84건이 판정 포함 44.7초에 돌았다 — 케이스당 모델 왕복이 이 안에 있으므로 섹션 단위 상한의 대용 지표다. 실서버 섹션 지연은 이 스택의 보존 로그 창에 분석 실행이 없어 못 쟀다(한계 참조).

## 한계

- live 표본이 작다(cycle 10건) — 컨테이너 로그 보존 창 안의 실회의 한 구간이다. 전환 뒤 비교도 같은 방식으로 재면 같은 편향을 공유한다
- integration 스택의 이미지는 APP-506·514 이전 판이다. 게이트웨이 전환이 건드리는 값(모델 왕복·토큰·캐시)은 코드 판과 무관해 기준으로 유효하지만, 검색 상위 결과의 기준은 2절(514 이후 코드로 실행)이 정본이다
- 사설 eval(pinned semantic quality)은 승인 환경 전용이라 미실행. public smoke는 전환 전부터 실패 상태(품질 드리프트, 별건)라 기준선에서 제외
- 호출당 비용은 토큰으로 기록했다 — 달러 환산은 단가 변동에 따라 이 토큰 값으로 계산한다
