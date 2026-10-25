# 관계 최종 응답 파싱과 종류별 관측 구현 계획

- 이슈: [APP-1454](https://linear.app/minswon/issue/APP-1454)
- spec: docs `docs/app-1454/relation-response-phase:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-1454/spec.md` @ `24772242`
- 프로젝트 브랜치: 이번 운영 버그 수정은 사용하지 않음. 기존 PRO-48 브랜치는 현재 관계 구현 이전의 별도 이력을 포함해 변경하지 않는다.
- APP 브랜치: `fix/app-1454/relation-response-phase` ← `origin/dev`
- 병합: 단계별 사용자 확인, 독립 tester와 저장소 검사 후 APP → dev squash PR. 기존 프로젝트 브랜치는 수정하지 않는다.
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 발행한 약속과 어긋나는가 | 관계 입력·출력 DTO와 server callback은 변경하지 않는다. 외부 응답 phase 해석만 관계 어댑터에서 수정한다. |
| 실측 | 근거가 실제 측정인가 | 실험의 저장 응답, 실제 SDK MockTransport 재생, 배포 코드 uv.lock과 설치 패키지 버전 일치를 확인했다. S3 보관 묶음의 phase 감사와 SDK 재생 결과를 근거로 쓴다. |
| 경계 | 호출자·마이그레이션·더블을 확인했는가 | `LangChainRelationLinker._call_model`만 새 파서를 부른다. 번호 검사·`project_checks`·슬롯은 그대로이며 DB 변경은 없다. 기존 `test_relate_call.py`의 모델 더블은 무표식 레거시 응답이다. |
| 되돌리기 | 복구 비용은 얼마인가 | 파싱과 observer 변경을 각 커밋으로 되돌릴 수 있다. 이미 정상 최종 답에서 반영된 관계를 자동 삭제하지 않는다. |
| 사람에게 물은 것 | 열린 질문이 남았는가 | 사용자가 모델 입력을 바꾸지 않는 파싱·계측 우선 도입안을 승인했다. 절대 품질 목표와 상대 도입 가치는 별도로 평가한다. |

## 건드리는 것

| 파일 | 지금 무엇인가 | 바뀌는 것 |
|---|---|---|
| `src/heymoa/infrastructure/agent/live/link/relate_response.py` | 없음 | 최종 phase 선택과 기존 검사표 검증을 맡는 파서 |
| `src/heymoa/infrastructure/agent/live/link/relate_call.py` | parsed 값만 읽고 재시도한다 | 응답 파싱을 위 함수에 위임하고 다음 단계에서 관측 보고를 연결한다 |
| `src/heymoa/infrastructure/observability/relation_checks.py` | 없음 | 종류별 후보·반환 판정과 파싱 결과 observer |
| `tests/unit/infrastructure/agent/live/test_relate_response.py` | 없음 | phase·거절·불완전·레거시 계약 회귀 |
| 기존 관계 호출·관측 테스트 | 요청·투영·재시도 회귀 | 최종 답 복구가 번호·부분 판정·재시도 경계를 유지하는지 검사 |

## 순서

### 1. 최종 답 phase 파싱과 호출 연결

- 바꾸는 것: 관계 응답 파서를 만들고 `_call_model`의 기존 parsed 검증을 이동한다. 모델 요청 구성은 수정하지 않는다.
- 고정 값: API의 phase·content type 표시는 외부 프로토콜의 값으로 파서에만 둔다. 사용자 조정 정책이나 새 임계는 만들지 않는다.
- 검증: `uv run pytest tests/unit/infrastructure/agent/live/test_relate_response.py tests/unit/infrastructure/agent/live/test_relate_call.py tests/unit/infrastructure/agent/live/test_relate_projection.py`; 변경 파일 ruff와 mypy; 저장 응답의 새 파서 재생. 핵심 회귀 단언은 수정 전 구현에서 실패함도 확인한다.
- 되돌리기: 이 커밋만 되돌리면 기존 parsed 처리로 복구된다.
- 단계가 끝나면 로컬 커밋의 diff를 사용자에게 보여 주고 확인을 받는다. 구현 커밋을 먼저 push하지 않는다.

### 2. 모델 요청을 유지하는 종류별 관측

- 바꾸는 것: 기존 observer 모양으로 후보 수·읽을 수 있는 판정 레코드·파싱 결과를 보고한다. 후보 수는 요청마다 한 번, 모델 판정은 시도마다 기록한다. 알 수 없는 번호에 종류를 임의 배정하지 않는다.
- 범위: 지표는 후보·원본 판정 레코드이며 최종 간선 수나 정밀도·재현율이 아니다. 단일 호출의 토큰·실비를 종류별로 배분하지 않는다. 새 라벨에는 본문·인용·회의 식별자를 넣지 않는다.
- 검증: 관계·observer 회귀, 재시도 시 후보 수 중복 집계 여부, 알 수 없는 번호·빈 답·취소 경계, 계측 전후 연결·전송 입력 일치.
- 되돌리기: observer와 연결을 되돌리면 파싱 수정은 유지된다.
- 단계가 끝나면 로컬 커밋의 diff를 사용자에게 보여 주고 확인을 받는다.

## 마지막 관문

모든 단계 확인 뒤 독립 tester를 호출한다. 테스트 정리와 실패·경계 검증 표를 확인하고, 검증 명령 전문 및 `uv run ruff format --check .`를 실행한다. 과금 eval은 실행하지 않는다. PR과 필요에 따른 독립 리뷰는 저장소 하네스를 따른다.

## 안 하는 것

프롬프트·모델·추론 강도·후보 선택·출력 schema·입출력 압축·관계군 병렬화를 이번 커밋에 섞지 않는다. 운영 DB나 API 계약을 변경하지 않고, 운영 회의 원문 또는 새 유료 모델 호출로 검증하지 않는다.
