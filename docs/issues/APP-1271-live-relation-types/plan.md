# 실시간 명제 관계 7종 복원 구현 순서

- 이슈: [APP-1271](https://linear.app/minswon/issue/APP-1271)
- spec: docs `origin/docs/app-1271/live-relation-types:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-1271/spec.md` @ `2e73968`
- 프로젝트 브랜치: `pro-48/명제-관계-온톨로지-재정립`
- APP 브랜치: `feat/app-1271/live-relation-types` ← `origin/pro-48/명제-관계-온톨로지-재정립`
- 기준선 정렬: 기존 PRO 브랜치에서 현재 요약 계약 검사 두 건이 실패함을 재현해 `origin/dev`를 병합했다. 리뷰는 `origin/dev` 대비 이 이슈의 변경을 확인한다.
- 병합 대상: 독립 이슈의 최종 PR은 최신 `dev`를 기준으로 검토한다. 기존 PRO 브랜치는 수정하지 않고 병합도 실행하지 않는다.
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 원장 클라이언트는 기존 String kind와 정책의 label·version을 보낸다. 기존 7종을 사용하므로 server 계약을 추가하지 않는다. |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 기존 실험의 동결 검증 지표를 읽었다. 정확도와 무관계 기준선, 정밀도·재현율을 구분하며 품질 달성을 완료 기준에 넣지 않는다. |
| 경계 | 호출자·저장·테스트 범위를 확인했나 | Relate DTO의 참조, relate_call, relation_link, relation_graph checkpoint, 후보 정책, 원장 제안, 테스트 더블을 검색했다. DB 마이그레이션은 없다. |
| 되돌리기 | 복구 비용은 얼마인가 | 구형 checkpoint는 새 코드에서 읽는다. 새 형식이 남은 구간은 처리 완료 후 되돌린다. 원장에 이미 쓴 사건은 별도 검토가 필요하다. |
| 사람에게 물은 것 | 설계 결정이 확인됐나 | 사용자가 7종 유지 도입과 Linear 단일 이슈의 구현·테스트를 지시했다. 추가 종류·모델·배포 변경은 하지 않는다. |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `application/dto/relations.py` | 결정·사실·찬반만 전달 | 종류·방향별 후보와 판정, 미판정 명제를 전달 |
| `application/services/live_link/relation_candidates.py` | 결정 이유·시간순으로 제한 | 검색 상한 적용 전에 실제 관계의 끝점 규칙을 어느 방향으로든 검사 |
| `application/services/live_link/relation_request.py` | 신규 | 제한 후보 구성과 검증된 typed 간선 변환 |
| `application/services/live_link/relation_link.py` | FOR를 SUPPORTS로만 저장 | 실제 관계 종류로 제안하고 부분 미판정은 처리 완료에서 제외 |
| `infrastructure/agent/live/link/relate_checks.py` | 신규 | 검사표 스키마·입력 렌더·칸별 결과 검증 |
| `infrastructure/agent/live/link/relate_call.py` | 이유 선택 호출 | 기존 재시도·취소·사용량 관측을 유지한 검사표 호출 |
| `infrastructure/agent/live/link/relation_graph.py` | 끝점 둘만 checkpoint에 저장 | 새 종류 포함 형식과 구형 읽기 호환 |
| `infrastructure/policies/agendas.yml` | 이유 전용 입력 종류·prompt | 정책의 7종 후보와 실시간 전용 새 prompt |
| `infrastructure/policies/prompts.yml` | 기존 이유 prompt | 실험 v4의 의미를 반영한 전용 관계 검사 prompt 추가 |
| 관련 단위 테스트 | 이유만 남는 동작 단언 | 7종 보존·후보·실패·checkpoint·원장 회귀 검증 |

새 임계나 가중치는 만들지 않는다. 관계별 상한은 기존 `RelationPolicy`, 검색 상한과 호출 사양은 기존 `AgendaSettlePolicy`에서 읽는다. SUPPORTS의 기각 근거 식별 문자열은 유지한다.

## 순서

### 1. 실시간 관계 판정과 저장의 7종 전환

- 바꾸는 것: 위 DTO·후보 조립·호출·checkpoint·저장 경로를 하나의 원자적인 변경으로 전환한다. 서로의 출력 형식이 맞아야 하므로 중간에 이유 전용 어댑터를 따로 배포하지 않는다. 기존 관련 테스트를 새 계약으로 옮기고 실패·경계 사례를 검증한다.
- 검증: `uv run pytest tests/unit/application/live_link tests/unit/infrastructure/agent/live/test_relate_call.py tests/unit/infrastructure/agent/test_output_schemas.py tests/unit/infrastructure/policies tests/unit/infrastructure/server/test_relation_ledger.py`와 마지막 관문의 전체 검사.
- 되돌리기: 이 변경 커밋을 revert한다. 적용 중인 새 checkpoint는 먼저 비워야 하며 이미 저장한 관계는 원장에 남는다.

구현 단계는 하나다. 사용자가 구현·테스트·피어 리뷰를 마치고 병합 직전까지 진행하도록 요청했다. 검증한 브랜치를 PR에 올려 실제 diff와 결과를 제시하며 병합은 실행하지 않는다.

## 마지막 관문

구현 후 독립 tester를 부르고 레지스트리 검증 전문과 `uv run ruff format --check .`를 실행한다. 실패가 있으면 이번 변경으로 발생했는지 원래 코드와 대조한다. 유료 eval·운영 배포를 실행하지 않으며 전체 검사 결과를 실제 종료 코드로 남긴다.

## 안 하는 것

server·web·DB 변경, 전사·명제 전체 입력, 명제·안건 생성, 과거 회의 일괄 재생, 새 유료 성능 실험, 관계 겹침 정책 변경, 운영 배포.
