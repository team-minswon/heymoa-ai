# 실시간 관계 입력·출력 압축 계획

- 이슈: [APP-1273](https://linear.app/minswon/issue/APP-1273)
- spec: docs `docs/app-1273/compact-relation-verdicts:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-1273/spec.md` @ `79eb0eb`
- 프로젝트 브랜치: 없음. 운영 장애의 독립 핫픽스다.
- APP 브랜치: `fix/app-1273/compact-relation-verdicts` ← `origin/dev` @ `ef22c8d`
- 병합: APP → dev squash
- 검증: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 외부 약속과 어긋나나 | 관계 port의 RelateAnswerDto와 server 변경·checkpoint는 그대로다. 모델 출력만 바꾼다. |
| 실측 | 근거가 실제 측정인가 | Grafana 성공 호출 출력 6,132/6,007토큰과 49.6/42.3초, 60초 실패를 확인했다. 취소 호출 비용은 미확인이다. |
| 경계 | 영향을 모두 확인했나 | relate_checks·relate_call·정책 프롬프트와 두 단위 테스트가 직접 의존한다. 누락·충돌·부분 판정 규칙은 유지한다. |
| 되돌리기 | 복구 비용은 | 이전 이미지 복구로 모델 어댑터와 프롬프트 키를 함께 되돌린다. 데이터 마이그레이션은 없다. |
| 사람에게 물은 것 | 결정이 확정됐나 | 사용자가 변경·품질 평가·입출력 및 속도 최소화를 지시했다. 모델 none·7종·기존 검색 유지, 추가 유료 실험 금지는 세션 제약이다. |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/agent/live/link/relate_checks.py` | 설명 4개를 포함한 후보별 검사표 | 번호·한 문장 근거·판정 검사표와 기존 종류·방향 역변환 |
| `src/heymoa/infrastructure/agent/live/link/relate_call.py` | 종류·번호별 동적 schema | 번호만 동적 제한하는 schema |
| `src/heymoa/infrastructure/policies/prompts.yml` | 반복 예시와 검사표 지시 | 같은 판단 경계를 압축한 한국어 프롬프트 |
| `src/heymoa/infrastructure/policies/agendas.yml` | 기존 프롬프트 키 | `live/relate_compact` |
| `tests/unit/infrastructure/agent/live/test_relate_call.py` | 검사표 형식 검사 | 축약 검사표·충돌·누락·빈 근거·재시도·취소 검사 |
| `tests/unit/infrastructure/agent/test_output_schemas.py` | 기존 schema 검사 | 새 schema 검사 |

## 순서

### 1. 관계 검사 입출력 압축

- 바꾸는 것: 동일 발화를 Q 번호로 공유하되 내용은 보존한다. 사용자의 추가 지시에 따라 번호-only안 대신 후보마다 짧은 검증 근거 한 줄을 남긴다. 위 어댑터·정책·테스트를 하나의 되돌릴 수 있는 단위로 변경한다. 새 상수나 정책 수치는 추가하지 않는다.
- 검증: 두 대상 단위 테스트, 기존 관계 service 회귀 검사. 외부 실험 폴더에서 동일 고정 회의 후보의 이전/신규 Luna 예측을 Sol 참조로 채점한다. 정확도·정밀도·재현율·전부 불성립 기준선·출력/입력 토큰·지연을 함께 남긴다.
- 되돌리기: 이 커밋 revert로 기존 모델 프로토콜을 복구한다.

## 마지막 관문

독립 tester 후 검증 전문을 한 번 실행하고 전체 diff를 새 Sol 세션으로 리뷰한다. 동일 검토 HEAD만 병합한다. 배포 후 활성 프롬프트·이미지·Grafana 실제 호출을 확인한다.

## 안 하는 것

관계 삭제, 검색·생성 범위 변경, application/DB/server 계약 변경, 명제·안건 재실행, OpenRouter 추가 유료 실험, 시간 제한 증대.
