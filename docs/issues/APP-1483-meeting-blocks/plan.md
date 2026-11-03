# 회의 분석 후속 구현 계획

- 이슈: [APP-1483](https://linear.app/minswon/issue/APP-1483)
- spec: docs `docs/app-1483/meeting-blocks:projects/PRO-71-실시간-분석-막힘-장애-대응/spec/APP-1483/spec.md` @ `91f9b33`
- 프로젝트 브랜치: 없음(PRO-71 완료 뒤 독립 후속)
- APP 브랜치: `fix/app-1483/meeting-blocks` ← `origin/dev`
- 병합: 검증·codex 적대적 리뷰 통과 후 dev로 squash PR
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 확인 결과 |
|---|---|
| 계약 | server의 기존 오류 문자열 필드를 사용하며 API 필드·DB 스키마는 유지한다 |
| 실측 | 운영 재현 수치를 새로 주장하지 않는다. 코드·모의 실패 시험으로 판정한다 |
| 경계 | 공유 failures 분류, 회의 모델 재시도·오류 번역, 단위 실패를 접는 요약·관계·담당 경계, 영역 종결, 회귀 시험 |
| 되돌리기 | 해당 구현 커밋 revert. 데이터 삭제·마이그레이션 없음 |
| 사람에게 물은 것 | 사용자의 전체 처리 승인. 열린 설계 질문 없음 |

## 건드리는 것

공유 failures 분류, 회의 모델 재시도·오류 번역, 단위 실패를 접는 요약·관계·담당 경계, 영역 종결, 회귀 시험을 수정한다. 호출자·실패 격리 지점은 구현 전에 함께 조회한다.

## 순서

### 1. 오류 종결·알림과 회귀 검증

- 바꾸는 것: 위 경계를 한 커밋 분량으로 수정하고 독립 실패·회복 시험을 덧붙인다.
- 검증: 변경 범위 시험 뒤 아래 마지막 관문을 실행한다.
- 되돌리기: 구현 커밋 revert.

## 마지막 관문

`uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`와 PR별 codex 적대적 리뷰(P1·P2 0건)를 마친 뒤 병합한다.

## 안 하는 것

취소한 다섯 이슈 구현, SES 운영 설정 변경(APP-1494)은 하지 않는다.

