# 출력이 전부 버려진 구간을 읽힌 구간으로 — 구현 순서

- 이슈: [APP-637](https://linear.app/minswon/issue/APP-637)
- spec: docs `main:projects/_미분류/APP-637/spec.md`
- APP 브랜치: `fix/app-637/rejected-output-readiness` ← `dev` (b3d7b3ec, APP-631 병합 후). 프로젝트 브랜치 없음
- 병합: `dev` 로 squash. 배포는 `deploy.yml --ref dev -f sha=<40자>`
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 발행한 약속과 어긋나나 | 요청·callback 스키마 변경 없음. 준비 실패 코드·문구 그대로. 실패하던 경우 하나가 성공으로 바뀐다 |
| 실측 | 근거가 실제인가 | 운영 `0RMCME3Z1D0ZZ` run `0RMCMXT118HEA`(deltas=0 drops=1, server REJECTED_OUTPUT, ai ABANDONED). 최근 14일 종료 회의 11건 중 1건 |
| 경계 | 이 판정을 읽는 곳 | `_apply_failure` 하나. `_matching_failure`(시도·반영 짝 맞춤)와 `_progress_failure`(미해결 시도)는 그대로 |
| 되돌리기 | 복구 비용 | 코드 revert. 저장된 것 없음 |

## 건드리는 것

| 파일 | 지금 | 뒤 |
|---|---|---|
| `application/services/meeting_readiness.py` | 읽힌 구간 = `APPLIED`·`PARTIAL_RECORDED` + `PROCESSED` | `_READ_PAIRS` 에 `REJECTED_OUTPUT` + `ABANDONED` 추가 |
| `tests/unit/application/meeting_analysis/test_readiness.py` | — | REJECTED_OUTPUT+ABANDONED 준비 성공, REJECTED_INVALID·STALE+ABANDONED 실패 |

## 순서

1. 테스트 둘을 먼저 써서 빨간 것을 본다(REJECTED_OUTPUT 케이스만 빨갛다).
2. `_READ_PAIRS` 로 조건을 바꿔 초록.
3. 전체 검증 → PR → squash → dev 배포. 운영 확인은 APP-635 lane 복구 뒤 `0RMCME3Z1D0ZZ` 「다시 분석」.
