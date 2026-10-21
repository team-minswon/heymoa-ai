# 후보별 본문과 짧은 관계 판정 반영 계획

- 이슈: [APP-1273](https://linear.app/minswon/issue/APP-1273)
- spec: docs docs/app-1273/inline-relation-verdicts:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-1273/spec.md @ d5b153a0c2be4618e9dac83324c5d0936a0ee6be
- 프로젝트 브랜치: 없음
- APP 브랜치: fix/app-1273/inline-relation-verdicts ← origin/dev @ 0288b8db4
- 반영: 사용자 후속 지시에 따라 pair test 성공·필수 검사·독립 검토 후 PR 없이 커밋 반영·운영 배포한다.
- 검증: uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 외부 약속과 어긋나나 | RelateAnswerDto·server 원장·checkpoint는 바꾸지 않고 모델 입출력만 교체한다. |
| 실측 | 근거가 실제 측정인가 | api/paired-output-comparison.json의 inline 정상 완료 짝 표본과 127회 기존안 전체 재생 영수증을 대조했다. 전체 회의에서 변경안이 빠르다는 증거는 아직 없다. |
| 경계 | 영향을 확인했나 | relate_checks·relate_call·정책 프롬프트·agendas와 출력 schema·관계 호출 테스트가 직접 의존한다. |
| 되돌리기 | 복구 비용은 | 어댑터·프롬프트·정책을 한 커밋으로 되돌린다. 저장 형식 변환은 없다. |
| 사람에게 물은 것 | 위험을 수용했나 | 사용자가 정밀도 하락을 수용하고 축약안 반영·변경안 pair test를 명시했다. 모델·관계·검색·시도 횟수는 유지하며 호출 제한과 이에 의존하는 점유 기한을 조정한다. |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| src/heymoa/infrastructure/agent/live/link/relate_checks.py | 긴 검사표와 번호 참조 입력 | 번호·근거·판정, 본문을 직접 담은 후보 행과 인용 공유 |
| src/heymoa/infrastructure/agent/live/link/relate_call.py | 종류·번호 schema | 전역 번호 schema |
| src/heymoa/infrastructure/policies/prompts.yml | 기존 typed 프롬프트 | 실험 inline 프롬프트를 별도 키로 추가 |
| src/heymoa/infrastructure/policies/agendas.yml | typed 선택 | inline 선택 |
| tests/unit/infrastructure/agent/live/test_relate_call.py | 기존 모델 형식 검사 | 짧은 출력과 실패 경계 검사 |
| tests/unit/infrastructure/agent/test_output_schemas.py | 기존 schema 검사 | 새 schema 검사 |
| tests/unit/infrastructure/agent/live/test_relate_projection.py | 없음 | 7종·양방향·누락·인용 복원 검사 |

## 순서

### 1. 채택한 후보별 입력과 짧은 출력 연결

- 바꾸는 것: 위 모델 어댑터·정책·프롬프트와 직접 의존 테스트를 한 단위로 변경한다. 실험과 같은 검사 문구를 어댑터에 두고 관계 종류나 후보를 추가·삭제하지 않는다.
- 검증: 관계 호출·출력 schema·투영·기존 live_link 회귀 검사, 기존 실험의 고정 입력과 제품 입력·프롬프트·출력 대응을 무료로 대조한다.
- 되돌리기: 이 커밋을 revert하면 이전 모델 형식으로 돌아간다.

## 마지막 관문

독립 tester와 검사 넷, 고정 SHA의 독립 Sol 리뷰를 진행한다. 사용자 지시에 따라 변경안을 실제 운영 원문 회의로 유료 pair test한다. 기존 파이프라인을 유지하고 관계 호출 제한·점유 기한만 조정해 결과·실패·전체 출력·취소 비용을 기존 S3 실험에 연결한다. 오래된 상대 서버의 abstract 거절은 기존안 실패와 구분하고 현재 계약을 받는 서버를 사용한다. pair test 성공·필수 검사·독립 검토가 확인되면 PR 없이 커밋을 반영하고 배포한 뒤 실제 이미지·설정을 확인한다.

## 안 하는 것

관계 삭제, retriever 교체, application·DB·server 계약 변경, 호출 분할, 의존 순서 변경, 추론 강도 증대, 추가 변형 실험.
