# 링크전용 회의 분석의 구현 순서

- 이슈: [APP-1255](https://linear.app/minswon/issue/APP-1255)
- spec: docs `origin/docs/app-1254/note-deletion-reconnection:projects/PRO-48-명제·관계-온톨로지와-AI-workflow-품질-고도화/spec/APP-1255/spec.md` @ `e8da93bb026a7eae758f902beb88d689fb5b8826`
- 프로젝트 브랜치: `pro-48/명제·관계-온톨로지와-AI-workflow-품질-고도화` ← `dev`
- APP 브랜치: `feat/app-1255/reconnect-links` ← 프로젝트 브랜치
- 병합: APP → PRO는 독립 tester·검사·단계별 diff 확인 후 squash, PRO → dev는 rebase PR
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 기존 요청과 callback을 재사용하나 | `CreateMeetingAnalysisRequest`에 선택 필드를 추가한다. spec의 `APP-1254/docs/reconnect-links.md`를 따른다. 기존 `RelationResultDto`에 이미 명제·안건 연결 필드가 있어 callback 형식은 바꾸지 않는다. |
| 실측 | 성공 근거가 실제 실행인가 | 실험 `1b805b8`의 HTTP 13개·TCP 왕복은 계약 경계만 확인했다. 기존 LangGraph의 안건 부분 실패 보존 검사를 읽었으며 제품 성공·공동 재현으로 세지 않는다. |
| 경계 | 모든 호출자와 보관 형식을 확인했나 | `meeting_graph.py`는 SUMMARY에서 안건을, RELATIONS에서 프로젝트·명제 연결을 계산한다. `settle_agendas`는 SUMMARY 미요청 시 저장 안건을 읽는다. `snapshot_job`은 모드가 없으므로 true일 때만 모드를 보관한다. 테이블 변경은 없다. |
| 되돌리기 | 이전 소비자로 돌릴 수 있나 | AI를 먼저 배포하고 Server 발행을 나중에 켠다. 되돌릴 때는 Server의 true 발행을 먼저 멈추고 남은 요청을 처리한다. false 요청의 입력 해시·스냅샷은 유지한다. |
| 사람에게 물은 것 | 범위가 결정됐나 | 사용자가 복잡한 전파·operation 설계를 줄이도록 요청했다. Server와 선택 필드·현재 안건·링크만 재계산·승계 항목 보존·실패와 빈 결과 구분을 합의했다. spec의 열린 질문은 없다. |

## 구현 방식

안건 연결의 기존 부분 성공 정책은 유지한다. `MeetingLinker.reconnect_agendas`를 추가해 같은 안건 그래프의 실패 수를 검사하는 진입점으로 사용한다. 일반 `link_agendas`는 성공한 연결을 계속 반환한다. 실패 수는 그래프 state에서 합산하며 새 저장소·정책값·모델 호출은 추가하지 않는다.

```python
# 링크전용 분기만 엄격한 실패 경로를 사용합니다.
if job.reconnect_links_only:
    outcome = await generation.reconnect_links(job, deadline)
else:
    # 기존 프로젝트·명제 관계 하위 그래프를 실행합니다.
    ...
```

`reconnect_links`는 저장된 안건을 읽고 `agenda_id`가 있는 구간만 사용한다. 명제 연결과 안건 연결을 재사용하고, 명제 판정에 실패 수가 있거나 안건 읽기·판정이 실패하면 기존 `RegionFailureDto`로 끝낸다. 성공 결과에는 프로젝트 제안·할 일 변경을 넣지 않는다. 임시 안건 ref가 결과에 있으면 실패로 처리한다. 입력 버전은 회의 원본을 기준으로 유지하며 모드 혼합은 실행 스냅샷 비교로 거절한다.

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `application/interfaces/meeting_analysis.py` | 일반 안건 연결 port | 부분 실패를 거절하는 `reconnect_agendas` 추가 |
| `infrastructure/agent/analysis/agenda_link_graph.py` | 호출 실패를 격리하고 연결만 반환 | 실패 수를 합산하고 일반/재연결 진입점에서 같은 실행 결과 사용 |
| `infrastructure/agent/analysis/link_graph.py` | 명제·프로젝트·안건 adapter | 재연결 안건 진입점 연결 |
| `presentation/schemas/meeting_analysis.py` | 기존 요청 parser | StrictBool 기본 false, true는 v2/RELATIONS 단독 검증 |
| `application/dto/meeting_analysis/job.py` | 요청·실행 DTO | 기본 false인 모드 전달 |
| `application/services/meeting_analysis/meeting_execution_service.py` | 요청을 실행 잡으로 변환 | 모드 전달 |
| `infrastructure/persistence/runs/meeting_archive.py` | 실행 요청 스냅샷 | true만 보관, false는 기존 바이트 유지 |
| `application/services/meeting_analysis/meeting_generation_service.py` | 영역 생성·결과 조립 | 저장 안건과 회의 명제만 재연결하는 메서드 추가 |
| `infrastructure/agent/analysis/meeting_graph.py` | 일반 영역 그래프 | RELATIONS 안에 링크전용 분기 추가 |

위 경로는 모두 `src/heymoa/` 아래다. 검사는 해당 계층의 기존 검사 폴더에 둔다. 하네스·캐시 정리 APP-1253·Server 코드는 수정하지 않는다.

## 순서

```mermaid
flowchart LR
    A[안건 연결 실패를 확인하는 진입점] --> B[요청·보관·링크전용 분기 연결]
    B --> C[독립 tester·검사]
    C --> D[Server와 기존 큐·callback 공동 재현]
```

### 1. 안건 재연결의 실패 확인 경로 추가

- 바꾸는 것: port·안건 그래프·linker adapter에 `reconnect_agendas`를 연결한다. 기존 일반 안건 연결의 부분 결과는 유지한다. 실패 합산은 임베딩·판정 호출의 실패를 구분해 남긴다. 취소는 전파한다.
- 검증: `uv run pytest tests/unit/infrastructure/agent/meeting_analysis/test_agenda_link_graph.py tests/unit/infrastructure/agent/meeting_analysis/test_reconnect_agendas.py`에서 일반 부분 성공 보존·재연결의 임베딩/판정 실패·정상 빈 후보·취소를 확인한다. `uv run ruff check . && uv run mypy`를 실행한다.
- 되돌리기: 이 커밋만 되돌리면 기존 진입점만 남는다. 아직 wire 모드는 열지 않는다.

### 2. 링크전용 요청과 그래프 실행 연결

- 바꾸는 것: 선택 필드를 DTO·잡·스냅샷까지 전달하고 RELATIONS 분기에서 저장 안건·명제 연결만 실행한다. 새 안건 생성·요약·프로젝트 후보 수집·항목 보강은 실행하지 않는다. 현재 확정 안건 없음은 명제만 계산한다.
- 검증: 요청 parser 검사에서 true의 영역·판 제한과 false 호환을 확인한다. 보관 검사에서 false 바이트 불변·true 보관·동일 requestId 모드 혼합 거절을 확인한다. 그래프 검사에서 호출 제외·확정 ID만 사용·실패와 빈 성공·명제 부분 실패·안건 없음·취소를 확인한다.
- 명령: `uv run pytest tests/unit/presentation/meeting_analysis tests/unit/infrastructure/persistence/test_meeting_archive.py tests/unit/application/meeting_analysis tests/unit/infrastructure/agent/meeting_analysis` 및 `uv run pytest tests/integration/test_meeting_analysis_runs.py tests/integration/test_meeting_queued_execution.py`.
- 되돌리기: Server의 발행을 먼저 멈춘 뒤 소비자 코드를 되돌린다. 일반 요청의 동작과 바이트는 유지한다.

각 단계는 커밋 하나로 남기고 사용자가 diff를 확인한 뒤 다음 단계로 이동한다. 구현 뒤 독립 tester가 필요한 경계 검사를 보강한다.

## 마지막 관문

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`를 한 번 실행한다. 기존 testcontainer는 동시에 띄우지 않는다. `-m`으로 과금 eval을 열지 않는다.

계약 변경의 공동 재현은 `uv run pytest -m "pair and not eval"`와 Server APP-1254의 현재 입력·정상 callback·실패·무효 요청 거절을 함께 확인한다. 필요한 Server 이미지/경로가 없으면 미실행으로 남기며 통과로 세지 않는다. Server의 삭제·승계 보존 검사는 Server 담당이 유지한다.

## 안 하는 것

새 큐·API·operation·전체 assessments·모델 프롬프트·프로젝트 승계 항목 갱신·삭제 원문 보관·전역 관계 전파를 추가하지 않는다. 후보 한 개 제한이나 부분 대체 품질 개선은 이번 최소 링크전용 실행에 섞지 않는다.
