# APP-1253 회의 삭제 시 프로젝트 지식 색인과 진행 중 작업 파생물 정리

- 이슈: [APP-1253](https://linear.app/minswon/issue/APP-1253)
- spec: docs `origin/docs/app-1255/deletion-reconnection-registration:projects/PRO-48-명제·관계-온톨로지와-AI-workflow-품질-고도화/spec/APP-1253/spec.md` @ `6897324`. 마감 보정은 `docs/app-1253/deletion-finalization`에서 통합한다.
- APP 브랜치: `feature/app-1253/note-deletion-cleanup` — 기존 삭제 구현을 인계받아 같은 브랜치에서 진행한다.
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

삭제 정리와 제한된 그룹 재연결을 분리한다. Server 계약은 docs `origin/docs/app-1251/unrestricted-note-deletion` @ `c2dd8ab638209de3b9aae89e0a60d65cb3620b31`의 `contracts/server-ai.md`와 실제 Server input/result fixture로 고정한다. 그룹 실험 4/4와 Sol 독립 3회 검증은 의미 판정의 근거이며 제품 API·DB 성공을 대신하지 않는다.

사용자가 회의 상태 제한 해제와 고아 데이터 없는 삭제를 요청했다. 서버 APP-1251이 삭제 커밋으로 오른 프로젝트 승인 판과 프로젝트 ID를 NOTE_DELETED에 추가한다. 기존 봉투도 계속 받는다.

## 순서

1. 선택적인 프로젝트 ID·승인 판을 삭제 DTO에 추가하고, 삭제 저장소에서 프로젝트 색인을 무효화한다. 기존 프로젝트 버전 행의 replacing_version을 삭제 판으로 올려 늦은 옛 판의 쓰기를 거절한다. 이미 삭제 이후 판을 읽는 갱신이 진행 중이면 해당 갱신의 페이지를 지우지 않는다. 서버의 삭제 변경 이력이 제거할 항목을 전달한다. 옛 갱신의 advance_version도 새 판을 덮지 못하게 한다.
2. 독립 tester가 실제 PG에서 기존 봉투·중복 삭제·다른 프로젝트 보존·늦은 색인 쓰기·새 판 갱신을 검증한다. 린트·타입·의존·pytest를 실행한다.
3. NOTE_DELETED가 지운 임베딩을 지연 색인 쓰기가 되살리지 못하게 한다. 삭제 표식 ORM을 의존 없는 기록 모듈로 분리하고 기존 DAO의 공개 import는 유지한다. 전사 재적재·실시간 배치·명제 upsert·안건 제목 저장은 삭제와 같은 회의 advisory lock을 잡은 뒤 표식을 확인한다. 삭제 표식이 있으면 쓰지 않는다. 기존 UPDATE 전용 임베딩 저장은 행을 새로 만들지 않는지 확인한다. 새 큐·표·상수·삭제 관리 상태는 추가하지 않는다. 이 단계는 `tests/integration/test_deleted_note_index_writes.py`에서 삭제 이벤트 처리 후 지연 쓰기·저장 중 삭제 경합·다른 회의 보존을 실제 PG로 검증하고 관련 기존 색인 회귀를 실행한다. 원문은 복원하지 않으며 되돌리기는 이 차단 보강만 제거한다.

## 질의와 예산

| 호출 | 질의 | 빈도·예산 |
|---|---|---|
| 삭제 알림 | 프로젝트 버전 PK에 조건부 upsert, 갱신한 프로젝트의 색인 삭제 | 회의 삭제당 1회, 항목 1,000개 기준 1초 이내를 시험 환경에서 확인 |
| 색인 완료 | 버전 PK에 승인 판 조건부 upsert | 기존 호출 횟수 유지, 외부 호출 없는 단일 질의 |
| 회의 색인 삽입·교체 | 기존 회의 advisory lock 후 deleted_notes PK 존재 확인 | 쓰기 트랜잭션마다 확인 1회, 모델 호출은 트랜잭션 밖에서 유지 |

새 테이블·인덱스·상수는 없다. 기존 삭제 표식과 회의 파생물 재정리 경로를 유지한다. 개인 대화와 다른 프로젝트를 삭제하지 않는다.

## 참조 입력 정리 보강

삭제 회의를 prior_notes로 복사한 생존 회의 run도 전체 삭제한다. get_or_create는 소유 회의와 prior_notes의 삭제 표식을 함께 확인하고, 동일 advisory lock을 정렬된 한 질의로 취득하여 삭제와 스냅샷 저장의 경합을 막는다. 기존 재정리 sweep도 참조 run을 찾는다. 새 이벤트·테이블·색인은 추가하지 않는다. 삭제당 스냅샷 1,000개를 기준으로 1초 예산을 확인하며, 독립 tester가 기존/참조/무관 run 보존·삭제 순서·재저장을 검증한다.

## 전용 재연결 단계

4. 기존 분석 큐에 `NOTE_DELETION_RECONNECTION_REQUESTED` 처리기를 함께 등록한다. application DTO·port·서비스는 제한된 생존 그룹과 결과만 다룬다. `infrastructure/server/note_reconnections.py`는 전용 input GET과 result POST를 호출하고, `schemas/note_reconnections.py`가 camelCase와 내부 값을 변환한다. `infrastructure/agent/analysis/note_reconnection.py`는 고정 실험의 그룹 프롬프트로 한 요청을 판정한다. 일반 분석·스냅샷·단일 previous 선택기를 호출하지 않는다. 기존 container와 큐의 가시성 연장·worker 수를 그대로 쓴다. 새 큐·표·원장·분석 flag는 없다.

   입력과 결과의 requestId/inputVersion, 그룹 전수 포함, 그룹 내 successor→predecessor, 엄격한 이전 시각, 확정 항목 ID·revision·source 근거 sequence를 검증한다. 안건이 포함하는 명제도 명제 범위에 포함한다. 유효한 후보 쌍이 없으면 모델을 호출하지 않고 명시적 빈 그룹 결과를 보낸다. 다중 간선을 배열로 보존하며 실패는 전체 FAILED로 보내고 일부만 적용하지 않는다. 취소와 HTTP 오류는 실패한 빈 성공으로 바꾸지 않는다.

   모델은 기존 meeting-analysis 정책 파일에 별도 호출 자리만 추가한다: 실험과 같은 luna/medium, 호출 90초, SDK 재시도 0, 한 요청 실행은 기존 300초 상한. 모델 재시도는 추가하지 않고 실패를 Server에 전송한다. 전송 실패는 기존 SQS 재배달/DLQ 정책에 맡긴다. 독립 원장이 없으므로 중복 전달의 모델 호출 중복은 허용하고 결과 적용 멱등성은 Server가 보장한다.

   GET404는 해당 endpoint의 MEETING_ANALYSIS_REQUEST_NOT_FOUND만 종결한다. POST204와 MEETING_ANALYSIS_CONFLICT 409, 요청 소멸 404는 종결하며, 알 수 없는 404·400·5xx·전송 실패는 메시지를 남긴다. 모든 AI 소비자 배포 준비 전 Server 발행은 보류한다.

   검증은 실제 Server fixture 왕복, HTTP 오류 분류, 그룹 교차·누락·중복·revision·시간·근거 거절, fan-in/out 보존, 후보 없는 모델 무호출, 모델 실패·취소, 같은 큐의 두 이벤트 라우팅과 기존 일반 분석 회귀다. `uv run pytest tests/unit/...`의 새 전용 테스트와 관련 queue/container 테스트, ruff·mypy·lint-imports를 실행한다. 실제 Server와의 pair 검사는 별도 기록하며 대역 검사를 통합 성공으로 보고하지 않는다.

5. 단계 diff 확인 뒤 독립 tester와 전체 검사·Codex pair 리뷰를 진행한다. Claude 비용 상한에 따라 사용자 지시대로 Codex를 쓴다. 임베딩 쓰기 테스트의 삭제 lock 경합을 실제 PG에서 보강하고 사용하지 않는 테스트 필드와 배치 건너뜀 설명만 정리한다. 프로젝트 승계 항목·요약·사용자 관계 조작은 변경하지 않는다. 사용자의 후속 마감 지시에 따라 docs와 구현 PR을 병합하고 이슈를 종료한다. 운영 배포는 제외한다. 기존 dev 기반 plan과 명시적인 PR 요청을 따라 APP→dev PR로 마감하며, 현재 전역 registry의 PRO 경유 설정으로 경로를 바꾸지 않는다.

## 구현 검토 checkpoint

- 전용 API 경계 `5847a7b5`, 그룹 모델 `ed220741`, 큐 조립 `f7eb3035`, 정책 테스트 보강 `f9278f9e`, 삭제 잠금 경합 검증 `dd271a42`를 로컬 커밋했다. [구조·전체 diff 페이지](artifact.html)와 [Codex 리뷰](review.md)에서 확인한다.
- 전체 pytest는 f9278f9e에서 4,871 passed/기존 1 xfailed. 이후 설명·로그·테스트 보강은 실제 PG14개와 호출부174개로 확인했다. 잠금을 메모리에서 제거한 변이는 새8개가 모두 검출했다. 합산을 전체 테스트 수로 주장하지 않는다.
- 실제 Server 이미지 app1251-0a5c77f + AI 이미지 app1253-f7eb303의 SQS→GET200→대역 모델→POST204→공개 조회2/2, 중복·추가삭제·무후속 no-op와 승계 행 불변을 확인했다. 모델 실호출은0이며 pair 전체 스위트 완료와 구분한다.
- 독립 Codex는 dd271a42의 제품 전체와 보강을 대조해 합의했고 기존 P3 세 건을 종결했다. 이는 PR 전 검토이며 정식 PR 리뷰와 구분한다.
- 사용자 diff 확인 뒤 독립 tester가 `b6926b2`에 실패 경계4개를 추가했다. 단위160개×2, 실제 PG43개×동일 DB2회와 메모리 변이3종의 실패 검출을 확인했다. [독립 tester 보고서](tester.md)를 별도로 남긴다.
- 최신 origin/dev `d44b14a7` 위 전체 검사에서 ruff·format·mypy·의존 검사 및 pytest4,883 passed/기존1 xfailed를 확인했다. Server `app1251-0a5c77f`와 AI `app1253-dd271a42` 이미지의 pair 전체100개가 통과했다. Server PR의 후속 수정 이미지는 별도 재검증하며 이 결과에 포함하지 않는다.
- 공동 docs를 먼저 병합한 뒤 각 구현 PR을 dev에 병합한다. 모든 AI 소비자가 새 이벤트를 처리할 수 있기 전 Server 이벤트 발행과 운영 배포는 보류한다.
