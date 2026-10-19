# APP-1253 독립 Codex 리뷰

## PR 전 검토 — dd271a42c9697b1a2577a90586fcf7add4746314

검토 범위는 `d44b14a758b9d6e4aa11f34cdc42e2990bba7c8f..dd271a42c9697b1a2577a90586fcf7add4746314`의 cleanup·재연결 전체입니다. 앞선 f7eb303 전체 제품 검토와 f9278f9e의 fallback 검사 수정을 유지하고, 최종 `f9278f9e..dd271a42` 5파일 diff 및 writer·호출부 주변을 확인했습니다. 최종 HEAD와 깨끗한 working tree도 직접 확인했습니다.

기준은 AGENTS.md/CLAUDE.md, code-review 스킬, writing-code/contracts/concurrency/persistence/di/testing 규칙입니다. 계약은 docs `c2dd8ab638209de3b9aae89e0a60d65cb3620b31`과 실제 Server input/result fixture를 사용했습니다. 이전 보고서는 `/tmp/app1253-reconnection-codex-review.md`입니다.

## 판정

새 P1/P2/P3 지적은 없습니다. 기존 P2 1건과 P3 3건은 모두 종결합니다.

| 기존 지적 | 종결 근거 |
|---|---|
| P2: 사용 중 재연결 fallback을 미사용으로 판정 | f9278f9e가 `_used_prompts()`에 정책의 `deletion_reconnection.prompt`를 추가했고, 독립 config 검사 8개가 통과했습니다. |
| P3: `_Storage.url` 미사용 | `tests/integration/test_deleted_note_index_writes.py`에서 필드와 생성자 인자를 함께 제거했습니다. |
| P3: 삭제 차단의 False를 CHUNK 경합으로만 설명 | port·DAO 문서는 삭제와 CHUNK를 모두 설명하고, cycle의 주석·로그도 두 정상 건너뜀을 포괄합니다. `False`를 실패로 세지 않는 기존 동작은 유지됩니다. 현재 HEAD에서 관련 단위 파일 7개 검사가 통과했습니다. |
| P3: 쓰기 트랜잭션의 lock 대기 검사 누락 | 전사·안건·명제·배치 4종에 쓰기 우선/삭제 우선 2방향을 곱한 8case를 추가했습니다. 실제 INSERT 직전 장벽에서 트랜잭션을 유지하고 같은 회의의 미승인 advisory lock 대기를 `pg_locks`로 확인하며, 해제 뒤 관련 표가 모두 비었는지 단언합니다. 장벽 해제와 SQLAlchemy listener 제거는 finally에서 보장합니다. 정상 14pass 및 writer lock 제거 변이의 신규8case 전부 실패 로그를 확인했습니다. |

마지막 증분은 설명·로그·테스트만 바꿉니다. 신규 lock 검사의 장벽이 실제 쓰기 트랜잭션 안에 있고 tombstone 확인 뒤 INSERT 전에 도달하는 점을 각 writer와 대조했습니다. 이전 임베딩 대기 검사보다 직접적으로 삭제와 INSERT 직렬화를 확인하며, 설명된 mutation 결과도 그 목적과 일치합니다.

## 전체 제품 범위 재확인

- wire schema는 typed 내부 DTO로 변환하고 동일 계약으로 결과를 직렬화합니다. 실제 Server fixture 두 쌍의 동일성과 왕복 검사를 앞선 라운드에서 확인했습니다.
- 그룹 전수/중복·범위·엄격한 이전 시각·현재 revision·source evidence 검증과 fan-in/out 배열 보존을 유지합니다. 후보가 없으면 모델을 호출하지 않습니다. 모델·출력 실패는 전체 FAILED이며 취소는 callback 없이 전파합니다.
- GET404는 알려진 요청 소멸 코드만, POST는204/알려진404/MEETING_ANALYSIS_CONFLICT409만 종결합니다. 나머지400/404/409/5xx·전송 오류는 메시지를 남깁니다. 같은 queue의 일반 분석 handler는 독립 유지되고 한 요청 실패가 다음 요청을 막지 않습니다.
- 새 경로는 일반 분석·단일 previous selector·새 원장을 사용하지 않습니다. 프로젝트 승계 항목 변경, 개인/타 프로젝트로의 정리 범위 확장이 없습니다.
- 회의별 삭제와 새 색인 INSERT는 같은 advisory lock 뒤 tombstone을 확인합니다. 완료 임베딩 쓰기는 UPDATE여서 지운 행을 되살리지 않습니다. prior_notes 참조 snapshot도 삭제하고 생성 시 소유·참조 회의 잠금을 정렬 취득합니다.
- 프로젝트 삭제 판보다 옛 apply/advance를 차단하고, 같거나 새 판으로 이미 진행하는 페이지를 보존합니다. 마지막 증분은 이 제품 동작을 바꾸지 않았습니다.

## 검증 증거의 구분

이 리뷰에서 직접 실행한 것은 앞선 라운드의 전용 validation/model/HTTP/queue 단위 **132 passed**, fallback 수정 후 config 단위 **8 passed**, 현재 dd271a42의 `test_unit_record.py` **7 passed**입니다. 각 실행 종료 코드는0이며 DB·유료 모델을 부르지 않았습니다. 최종 범위의 `git diff --check`도 통과했습니다.

파일을 직접 읽어 확인한 기존 실행 기록은 다음과 같습니다. 아래 실행을 이 리뷰에서 다시 수행했다고 주장하지 않습니다.

- `/tmp/app1253-reconnection-pytest-final.log`: f9278f9e 전체 검사 **4871 passed, 1645 deselected, 1 xfailed**, 351.19초로 완료했습니다. 이후 제품 계산 로직은 바뀌지 않았고 로그·문서·테스트 증분을 별도로 검토했습니다.
- `/tmp/app1253-index-lock-races.log`: 신규8case를 포함한 **14 passed**, 2.92초입니다.
- `/tmp/app1253-index-lock-mutation.log`: writer lock을 제거한 변이에서 신규 **8case 전부 실패**, 31.49초입니다. 제품 파일은 수정하지 않았다는 부모 세션 설명과 실제 최종 diff가 일치합니다.
- dd271a42의 live dispatch174pass, ruff/mypy1349/import12pass는 부모 세션이 제공한 결과이며 이 리뷰의 독립 재실행 결과로 적지 않습니다.

`/tmp/app1253-pair-run`에서는 consume.py의 실제 container queue 소비자 조립과 모델의 RunnableLambda 대체를 읽고, GET200/POST204 기록, callback 내용 검사, 저장 callback, 공개 meetingLinks2/agendaLinks2를 대조했습니다. 동일callback204·다른callback409·완료GET404와 추가삭제 후 늦은callback409 기록도 확인했습니다. 공개 연결의 양끝과 관계는 저장 callback의 두 그룹 결과에 대응합니다. 승계행 before/after/추가삭제 after 세 파일은 `cmp`로 동일했고, 재연결 event 개수 before/after도1로 동일했습니다.

이는 실제 SQS/Server/저장·공개 응답을 잇는 제품 흐름 실행의 기록입니다. 모델만 대역이므로 실제 모델의 의미 판정 품질 실험 성공으로 세지 않습니다. 리뷰에서 이 흐름을 직접 재실행하지 않았고, 이 검토나 부모 실행을 독립 tester 역할 수행으로 기록하지 않습니다. 모든 AI 소비자 준비 전 Server 발행 보류는 여전히 배포 조건이며 실제 배포 준비 여부는 이 리뷰의 확인 범위가 아닙니다.

**합의:** dd271a42c9697b1a2577a90586fcf7add4746314 기준 전체 제품 범위와 최종 증분에 합의합니다. 잔여 P1/P2 및 기존 미종결 P3는 없습니다. 코드 수정·커밋·외부 쓰기·유료 호출은 하지 않았습니다.

- P1·P2 없음

## 정식 PR 전체 리뷰 1회차 — 0108fb3725ead5322b577baea236c87b6a91f612

[PR #276](https://github.com/team-minswon/heymoa-ai/pull/276)의 실제 dev base `d44b14a758b9d6e4aa11f34cdc42e2990bba7c8f` 대비 전체45파일을 새 context의 Codex reviewer가 읽기 전용으로 검토했다. 구현 대화를 상속하지 않고 고정 SHA·spec·plan·규칙과 실제 source를 대조했다. PR 전 합의는 상속하지 않았다. Claude 비용 상한에 따라 사용자 지시대로 Codex pair를 사용했다.

새 P1/P2/P3는 없으며 수용0/반려0/잔여 P1·P2=0이다. 삭제·색인·snapshot 공통 잠금, prior_notes 참조 정리, 프로젝트 판 경합, 전용 큐 라우팅/GET/POST, 무후보 무모델, 그룹/시간/revision/근거 검증, 다중 간선과 전체 원자 실패·취소/전송 실패 전파를 확인했다. 일반 분석·요약·승계 변경이 새 경로에서 실행되지 않음을 대조했다.

이번 회차에서 테스트·유료 eval·실서비스 왕복을 재실행하지 않았다. rules-lint 종료0/발견 없음은 주 세션이 실행한 사전검사이며 reviewer의 독립 실행으로 세지 않는다. 리뷰 전문은 PR 댓글에 보존한다. 이 기록 추가 뒤 최종 HEAD의 전체 범위를 재확인한다.

**합의:** 고정 HEAD `0108fb3725ead5322b577baea236c87b6a91f612`의 정식 PR 전체 범위에 합의한다.

- P1·P2 없음
