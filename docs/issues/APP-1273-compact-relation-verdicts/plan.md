# 실시간 관계 검사표 유지 계획

- 이슈: [APP-1273](https://linear.app/minswon/issue/APP-1273)
- spec: docs `docs/app-1273/compact-relation-verdicts:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-1273/spec.md` @ `d126d61`
- APP 브랜치: `fix/app-1273/compact-relation-verdicts` ← `origin/dev` @ `ef22c8d`
- 판정 근거: [evaluation.md](evaluation.md)

## 채택 범위

사용자는 출력량보다 정확도·정밀도·재현율을 우선하도록 결정했다. 실제 Luna none API의 같은 정상 완료 표본에서 기존 검사표의 정확도·정밀도가 축약안보다 높았다. 7종 관계, 기존 retriever, `live/relate_typed`, 기존 출력·저장·재시도·60초 정책을 유지한다. 이는 비교한 안 중 선택이며 최적 품질 달성이나 시간 초과 해결을 뜻하지 않는다.

## 한 단계: 배포하지 않은 축약 코드 철회

- 바꾸는 것: 실험 브랜치에서만 바뀐 `relate_checks.py`, `relate_call.py`, `policies/prompts.yml`, `policies/agendas.yml`과 관련 테스트를 기준 커밋과 같은 내용으로 복원한다. 축약안 전용 `test_relate_projection.py`는 제거한다. 새 상수나 제품 코드를 추가하지 않는다.
- 검증: 기준 커밋 대비 `src/`, `tests/`의 diff가 비어 있는지 검사하고 기존 관계 호출·출력 schema 단위 검사를 실행한다. 축약안에서 통과한 전체 5,280개 검사는 철회 후 결과로 인용하지 않는다.
- 기록: 실험 원자료·실패·중단·비용 미확정을 S3에 보존한다. 사용자 반복 실행 제한에 따라 새 유료 실험을 시작하지 않는다. 추가 5달러는 Luna 실행에만 허용되었으며 작성·평가는 Sol로 수행했다.
- 배포: 현재 운영 이미지가 기준 커밋임을 확인한다. 동일 코드를 재배포하거나 품질이 떨어진 안을 병합하지 않는다.

## 남은 작업

운영 60초 시간 초과와 낮은 재현율은 해결하지 않았다. APP-1273을 완료로 닫지 않는다. 새 방안을 채택하려면 같은 후보의 품질과 전체 실패를 함께 평가해야 한다. 이번에 철회한 코드를 완료된 핫픽스로 제시하지 않는다.
