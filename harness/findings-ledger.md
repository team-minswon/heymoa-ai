# findings 원장

codex 리뷰 지적을 누적합니다. **append만 하고 규칙화하지 않습니다** — 같은 클래스가
3회 재발하면 그때 정원사 이슈를 팝니다. 커밋은 `harness_loop land`가 dev에 chore로 남깁니다.

| 날짜 | 이슈 | PR | 파일 | 등급 | 클래스 | 증상 |
|---|---|---|---|---|---|---|
| 2026-07-24 | APP-151 | - | scripts/harness_loop/linear.py | P2 | 페이지네이션 누락 | 50건 초과 시 뒤 페이지 Urgent가 늦게 선택됨 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/linear.py | P2 | API 응답 미검증 | mutation success:false를 성공으로 처리 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/linear.py | P2 | 표시 의미 불일치 | 우선순위 없음(0)을 P0으로 출력 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P1 | 예외 격리 누락 | worktree 생성 실패가 무인 루프를 종료시킴 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P2 | 파싱 규약 불일치 | PR URL을 마지막 줄이 아니라 첫 매치로 추출 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P2 | 예외 격리 누락 | worktree 제거 실패가 무인 루프를 종료시킴 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P1 | 예외 격리 누락 | OSError가 격리 목록에 빠져 루프 종료 가능 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P2 | 예외 격리 누락 | worktree 제거의 OSError 미격리 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P2 | 파싱 규약 불일치 | PR URL 정규식이 pull 경로 외 URL도 허용 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P2 | 예외 격리 누락 | gh 부재 시 FileNotFoundError가 fallback에서 전파 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P2 | 자기 보고 신뢰 | 세션이 보고한 PR URL을 브랜치 사실과 대조 없이 신뢰 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/worker.py | P2 | 자기 보고 신뢰 | 브랜치 조회 실패 시 세션 주장 URL이 성공 경로로 우회 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/__main__.py | P2 | 예외 격리 누락 | Todo 큐 조회 실패가 run 전체를 죽임 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/__main__.py | P1 | 예외 격리 누락 | runner 예외가 루프와 리포트를 종료시킴 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/__main__.py | P1 | 요구사항 누락 | 계획에 명시된 ANTHROPIC_API_KEY 제거가 구현에서 빠짐 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/__main__.py | P2 | 예외 격리 누락 | Todo 복귀 실패가 ④댓글까지 막음 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/__main__.py | P2 | 실패 은폐 | 큐 조회 실패 run이 종료 코드 0으로 성공 처리 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/land.py | P1 | 순서 결함 | 이슈 식별 실패 PR이 merge만 되고 후속이 조용히 생략 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/land.py | P2 | 규약 미이행 | 완료 댓글이 ⑤ 최소 형식(된 것·안 된 것·달라진 것)을 안 갖춤 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/land.py | P2 | 예외 격리 누락 | set_state 실패가 완료 댓글까지 막음 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/land.py | P2 | 예외 격리 누락 | worktree 정리 하나의 실패가 나머지 정리를 중단 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/land.py | P2 | 파싱 규약 불일치 | 섹션 판정이 부분 문자열이라 안 된 것만 있어도 통과 |
| 2026-07-24 | APP-151 | - | scripts/harness_loop/land.py | P2 | 실패 은폐 | merge 후 Linear 후처리 실패가 종료 코드 0 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/__main__.py | P1 | 재선택 방지 누락 | 성공 이슈가 Linear 전이 실패 시 같은 run에서 중복 처리 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P1 | 게이트 우회 | --yes 옵션이 하네스 재확인을 무효화 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P2 | 파싱 규약 불일치 | 섹션 판정이 제목 줄이 아닌 부분 문자열 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P2 | 검증 누락 | merge 전 PR base 브랜치(dev) 미확인 |
| 2026-07-24 | APP-151 | 23 | docs/issues/APP-151-self-improving-harness-loop/plan.md | P2 | 문서 정합 | 제거된 --yes 우회 지시가 계획 문서에 잔존 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P2 | 실패 은폐 | worktree 정리 실패가 종료 코드에 미반영 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P1 | 검증 누락 | 리뷰 회차가 어느 SHA를 봤는지 현재 HEAD와 미대조 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P2 | 검증 누락 | 번호 명시 PR은 리뷰 통과 검증 없이 merge |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P2 | 페이지네이션 누락 | gh pr list 기본 한도로 뒤쪽 PR 영구 누락 |
| 2026-07-24 | APP-151 | 23 | harness/v002-2026-07-23/skills/working-an-issue/codex-review-protocol.md | P2 | 문서 정합 | 원장 append가 프로토콜의 새 파일 금지와 상충 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P2 | 순서 결함 | merge로 앞서간 원격 dev를 안 따라잡고 원장 커밋 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/worker.py | P2 | 검증 누락 | PR 조회에 --base dev가 없어 main 대상 PR을 성공 오인 |
| 2026-07-24 | APP-151 | 23 | docs/issues/APP-151-self-improving-harness-loop/plan.md | P2 | 문서 정합 | 계획 머리말의 SDD 지시가 spec의 단독 세션과 충돌 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P2 | 요구사항 누락 | 무인 land가 원장 커밋을 push하지 않아 환경 간 미공유 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/land.py | P1 | 파싱 규약 불일치 | 통과 문구를 부분 문자열로 판정해 위조 가능 |
| 2026-07-24 | APP-151 | 23 | scripts/harness_loop/worker.py | P2 | 문서 정합 | 워커 프롬프트가 skill의 SDD 지시와 P1 단독 세션 결정 사이 모순 |
| 2026-07-24 | APP-163 | 24 | scripts/harness_loop/worker.py | P1 | 계약 위반 | run-one 워커 프롬프트가 Linear 접근을 지시해 무접촉 보장 파기 |
| 2026-07-24 | APP-163 | 24 | harness/v002-2026-07-23/skills/harness-work/SKILL.md | P2 | 문서 정합 | 하네스 PR 처리가 land의 명시 승인 경로와 모순 |
| 2026-07-24 | APP-163 | 24 | harness/v002-2026-07-23/skills/harness-work/SKILL.md | P2 | 검증 누락 | PR 브랜치와 선택 이슈 일치 확인 없이 Done 처리 |
| 2026-07-24 | APP-163 | 24 | scripts/harness_loop/land.py | P1 | 게이트 우회 | 드라이버 자기 코드 변경 PR이 무인 merge 대상 |
| 2026-07-24 | APP-163 | 24 | harness/v002-2026-07-23/skills/working-an-issue/codex-review-protocol.md | P1 | 게이트 우회 | 증분 회차 0건에서 전체 확인 없이 병합 허용 |
| 2026-07-24 | APP-163 | 24 | harness/v002-2026-07-23/skills/code-review/SKILL.md | P2 | 문서 정합 | 원장 상대 경로가 한 단계 부족해 링크 깨짐 |
| 2026-07-24 | APP-163 | 24 | scripts/harness_loop/land.py | P1 | 게이트 우회 | 병합 게이트가 새 리뷰 형식의 지적 줄을 인식 못 함 |
| 2026-07-24 | APP-163 | 24 | scripts/harness_loop/land.py | P1 | 게이트 우회 | .codex/(리뷰어 skill 선택)가 사람 게이트에서 누락 |
| 2026-07-24 | APP-163 | 24 | harness/v002-2026-07-23/skills/harness-work/SKILL.md | P2 | 문서 정합 | 판정에 필요한 headRefName이 조회 필드에서 누락 |
| 2026-07-24 | APP-163 | 24 | scripts/harness_loop/land.py | P1 | 게이트 우회 | 병합 게이트가 회차 범위(전체/증분)를 확인하지 않음 |
| 2026-07-24 | APP-163 | 24 | scripts/harness_loop/worker.py | P1 | 검증 누락 | PR 브랜치가 처리 중인 이슈의 것인지 미확인 |
| 2026-07-24 | APP-163 | 24 | scripts/harness_loop/land.py | P1 | 자기 보고 신뢰 | 회차 댓글 작성자를 확인하지 않아 위조 댓글로 병합 가능 |
| 2026-07-25 | APP-167 | 26 | harness/v002-2026-07-23/agents/planner.md | P2 | 게이트 우회 | Bash를 열어둔 채 편집 불가를 주장 |
| 2026-07-25 | APP-167 | 26 | harness/v002-2026-07-23/README.md | P2 | 문서 정합 | agent 연결 행이 중복·모순 상태로 남음 |
| 2026-07-25 | APP-167 | 26 | docs/issues/APP-151-self-improving-harness-loop/plan.md | P2 | 문서 정합 | 계획 머리말이 옛 단독 실행 결정을 유지 |
| 2026-07-25 | APP-167 | 26 | harness/v002-2026-07-23/agents/issue-writer.md | P2 | 도구 부재 | 이슈 생성 수단 없이 이슈 생성 직군을 정의 |
| 2026-07-25 | APP-167 | 26 | harness/v002-2026-07-23/hooks/ | P2 | 강제 부재 | 편집 금지가 프롬프트 지시뿐이고 hook이 없음 |
| 2026-07-25 | APP-167 | 26 | harness/v002-2026-07-23/skills/code-review/SKILL.md | P2 | 문서 정합 | P3 원장 기록 규칙이 프로토콜·워커 행 형식(P1/P2)과 불일치 |
| 2026-07-25 | APP-167 | 27 | harness/v002-2026-07-23/skills/working-an-issue/codex-review-prompt.md | P2 | 문서 정합 | 리뷰 진입 프롬프트만 심각도 P1/P2로 남아 P3 라벨을 요구 못 함 |
| 2026-07-25 | APP-167 | 27 | harness/v002-2026-07-23/skills/working-an-issue/codex-review-protocol.md | P2 | 문서 정합 | 결과 줄 조건을 두 문서가 각자 정의해 P3 전용 회차가 게이트에 막힘 (같은 종류 3회째, 설계로 해결) |
| 2026-07-25 | APP-167 | 27 | harness/v002-2026-07-23/skills/harness-work/SKILL.md | P3 | 문서 정합 | merge 판정 절차가 결과 줄 조건을 재서술해 단일 소유가 덜 됨 (후속) |
| 2026-07-25 | APP-139 | 31 | harness/v002-2026-07-23/skills/committing/SKILL.md | P2 | 문서 정합 | 같은 skill 안에서 허용 규칙과 중단 조건이 반대 |
| 2026-07-25 | APP-165 | 28 | scripts/harness_loop/__main__.py | P1 | 실패 은폐 | claim 예외가 skip으로만 처리돼 Linear 장애 시 exit 0으로 은폐 |
| 2026-07-25 | APP-165 | 28 | scripts/harness_loop/__main__.py | P1 | 선점 경합 | 실패 run의 무조건 Todo 복귀가 뒤늦게 새 선점을 해제해 중복 PR 재허용 |
| 2026-07-25 | APP-170 | 30 | src/heymoa_ai/presentation/api/agent_chats.py | P1 | 자원 누수 | 이벤트 전달 직후 절단 시 소스 iterator를 aclose 안 해 Lock·승인 등록이 GC까지 남음 |
| 2026-07-25 | APP-165 | 28 | docs/issues/APP-165-work-claim/plan.md | P2 | 문서 정합 | 1회차 수정 스윕이 plan.md·artifact.html을 빠뜨려 claim 예외 집계 설명이 구현과 반대 |
| 2026-07-25 | APP-161 | 29 | tests/e2e/test_analyses.py | P2 | 검증 무력화 | 새 경로 검사가 먼저 걸려 origin 검증 테스트가 회귀를 못 잡음 |
| 2026-07-25 | APP-165 | 28 | scripts/harness_loop/linear.py | P1 | 설계 범위(반려) | claim의 check-then-set 경합으로 동시 run 중복 선점 가능 — spec이 CAS 미도입으로 명시 수용, 반려 |
| 2026-07-25 | APP-170 | 30 | src/heymoa_ai/presentation/api/agent_chats.py | P1 | 자원 누수 | AnyIO 취소 스코프 안 aclose가 재취소돼 절단 시 소스 정리 미완 (spec_version<2.4 경로, 같은 자리 2회차) |
| 2026-07-25 | APP-170 | 30 | docs/issues/APP-170-sse-keepalive/artifact.html | P2 | 문서 정합 | 정리 설명이 pending 취소만 기술해 aclose 추가·shield 수정 누락 |
| 2026-07-25 | APP-171 | 32 | harness/v002-2026-07-23/skills/working-an-issue/SKILL.md | P2 | 문서 정합 | hook에 막혀 뺀 편집이 실행 진입점에 옛 계약 경로를 남김 |
| 2026-07-25 | APP-140 | 33 | scripts/check-conventions.sh | P2 | 문체 규약 | 로컬 hook 오류 메시지가 평어라 사용자 표면 존댓말 규칙 위반 (plan.md:17에 반대 결정 기록됨) |
| 2026-07-25 | APP-150 | 34 | tests/eval/test_chat_generation_quality.py | P1 | 검증 무력화 | 워크스페이스 채점 근거를 search hit 본문으로만 제한해 정상 답변도 faithfulness 오탐 실패 |
| 2026-07-25 | APP-140 | 33 | docs/issues/APP-140-local-convention-hook/plan.md | P2 | 문서 정합 | 회차 1 존댓말 정정이 plan.md embedded 코드 예시를 빠뜨려 결정 줄(17행)과 갈라짐 (같은 클래스 2회차) |
| 2026-07-25 | APP-140 | 33 | scripts/check-conventions.sh | P1 | 게이트 우회 | git log 실패가 exit 0이 되어 규약 검사가 통째로 건너뛰어짐 |
| 2026-07-25 | APP-140 | 33 | docs/issues/APP-140-local-convention-hook/plan.md | P2 | 문서 정합 | 계획의 코드 전문과 실물이 갈라져 한쪽만 정정됨 |
| 2026-07-25 | APP-140 | 33 | scripts/check-conventions.sh | P2 | 판정 분기 | fixup·squash 예외가 message에만 있어 CI와 로컬 hook이 다르게 판정 |
| 2026-07-25 | APP-150 | 34 | tests/eval/test_chat_generation_quality.py | P3 | 검증 무력화 | 워크스페이스 코퍼스가 미전달 note_bodies를 무조건 합쳐 환각을 근거로 인정할 여지 (같은 파일·클래스 2회차, 비차단) |
| 2026-07-25 | APP-150 | 34 | tests/eval/test_chat_generation_quality.py | P1 | 실패 은폐 | 근거 캡처가 비면 건너뛰어 채점 0건으로 초록불 |
| 2026-07-25 | APP-150 | 34 | tests/eval/conftest.py | P2 | 캡처 불일치 | 목록 캡처가 제목만 담아 날짜·상태를 짚은 정상 답이 오탐 실패 |
| 2026-07-25 | APP-150 | 34 | tests/eval/conftest.py | P2 | 캡처 불일치 | 전사를 자르기 전 전문으로 캡처해 모델이 못 본 뒤쪽이 근거로 인정됨 |
| 2026-07-25 | APP-150 | 34 | tests/eval/conftest.py | P2 | 캡처 불일치 | WholeNote 전문 경로까지 잘라 캡처 (반려 — 재현 불가, APP-179로 이관) |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/skills/working-an-issue/codex-review-prompt.md | P2 | 문서 정합 | v003 활성 리뷰 프롬프트가 v002 code-review SKILL 경로를 참조 (버전 이관 잔재, APP-171과 같은 클래스) |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/skills/completion-gate/SKILL.md | P2 | 문서 정합 | completion-gate가 working-an-issue 5단계(내리기)에 미연결, 주 흐름 자동 호출 없음 (blocking→local 재조정) |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/agents/harness-workflow-engineer.md | P2 | 문서 정합 | 담당 범위 서술이 edit hook 실제 차단 집합보다 넓고 _HARNESS_PREFIXES를 hook 소유로 오기 |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/skills/completion-gate/SKILL.md | P2 | 문서 정합 | '불가' 기준이 있을 때 게이트 종료 상태 미정의 (completion-gate 2회째 지적, 클래스 상이) |
| 2026-07-25 | APP-150 | 34 | docs/issues/APP-150-ragas-generation-quality-eval/spec.md | P2 | 문서 정합 | 빈 캡처 처리를 구현은 실패로 바꿨는데 spec·아티팩트는 건너뛴다고 남음 |
| 2026-07-25 | APP-150 | 34 | tests/eval/test_chat_generation_quality.py | P1 | 과잉 가드 | 케이스 수준 최소 1턴 강제가 거절 전용 케이스를 항상 실패시킴 |
| 2026-07-25 | APP-150 | 34 | tests/eval/conftest.py | P2 | 캡처 불일치 | notes.read는 insights를 안 넣는데 캡처는 넣음 (4회째 — APP-179로 이관) |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/skills/completion-gate/SKILL.md | P2 | 게이트 우회 | all-'불가' 기준이 기계 검증 0으로 done 도달 (completion-gate 3회째, 재귀 신호) — 반려: land가 completion-gate done을 병합에 안 씀(land.py:198)·하네스 PR 사람 게이트(land.py:229)라 무인 자동병합 경로 재현 불가, 잔여 설계 엣지는 후속 |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/skills/completion-gate/SKILL.md | P2 | 실패 은폐 | 기준이 전부 불가여도 아무것도 판정 않고 done 처리 |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/skills/diagnosing-bugs/SKILL.md | P2 | 절차 결함 | eval 1회 제한이 수정 뒤 검증을 막음 |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/hooks/block-harness-edits.sh | P2 | 게이트 우회 | hook이 Bash를 못 막음 (반려 — 병합 게이트가 경로로 잡음, 한계는 문서화) |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/skills/working-an-issue/codex-review-protocol.md | P2 | 문서 정합 | 리뷰 명령이 --base와 프롬프트 전달 두 형태로 갈림 (4곳) |
| 2026-07-25 | APP-178 | 37 | .githooks/pre-commit | P2 | 게이트 우회 | 통합 브랜치 글롭 */dev·*/main이 여러 슬래시 작업 브랜치(feature/app-1/dev)까지 검사 우회 |
| 2026-07-25 | APP-178 | 37 | docs/issues/APP-178-hook-integration-branch-skip/plan.md | P2 | 문서 정합 | 회차 1 수정(*/*/* 방어 arm) 뒤 spec·artifact는 갱신했으나 plan Step 3 case 블록은 옛 넓은 글롭 그대로 |
| 2026-07-25 | APP-165 | 28 | harness/v002-2026-07-23/skills/working-an-issue/SKILL.md | P2 | 문서 정합 | 선점이 In Progress로 옮기는데 skill은 Todo만 착수라 워커 조건과 충돌 |
| 2026-07-25 | APP-168 | 35 | harness/v003-2026-07-25/README.md | P3 | 문서 정합 | rule이 v002 그대로라는 요약이 실제 스냅샷과 다름 |
| 2026-07-26 | APP-195 | 40 | src/heymoa_ai/presentation/schemas/analyses.py | P2 | 계약 정합 | 검증 완화(ge=0 제거)가 생성 OpenAPI의 minimum:0까지 지워 계약과 어긋남 (수용 — 제약은 json_schema_extra로 문서에만, 판정은 런타임으로 분리) |
| 2026-07-28 | APP-250 | 54 | src/heymoa_ai/presentation/errors.py | P1 | 시크릿 유출 | 검증 실패를 로그로 내면서 msg에 입력값이 없다고 단정했으나 analyses.py validator 둘이 callbackUrl 전문을 {value!r}로 끼움 (수용 — validator 문구에서 값 제거, 회귀 테스트 추가) |
| 2026-07-28 | APP-266 | 57 | docs/issues/APP-266-depends-wiring/plan.md | P2 | 문서 정합 | 계획서가 주입 인자를 compose=로 안내했으나 실제 이름은 build= (수용 — 같은 오기 2곳 전부 수정) |
| 2026-07-28 | APP-258 | 56 | harness/v003-2026-07-25/rules/writing-code.md | P2 | 문서 정합 | 상시 rule의 레이어 매핑이 같은 PR의 목표 구조(슬라이스별 api/adapters)와 충돌 (수용 — 표에 APP-263 뒤 열 추가) |
| 2026-07-28 | APP-258 | 56 | harness/v003-2026-07-25/README.md | P2 | 문서 정합 | rule을 여섯 번째로 추가하고 README의 "rule 5개"와 표를 안 고침 (수용) |
| 2026-07-28 | APP-258 | 56 | docs/issues/APP-258-architecture-restructure/spec.md | P2 | 문서 정합 | 이행 표·그래프에 APP-274가 빠지고 APP-273의 선행 269 간선이 없음 (수용) |
| 2026-07-28 | APP-258 | 56 | docs/issues/APP-258-architecture-restructure/spec.md | P2 | 문서 정합 | 자식 이슈 수와 커밋 상태 기록이 실제와 어긋남 (수용 — 3회차) |
| 2026-07-28 | APP-258 | 56 | docs/issues/APP-258-architecture-restructure/spec.md | P2 | 문서 정합 | 목표 구조가 APP-267이 없앨 실패 마커를 base.py 책임으로 되살림 (수용 — 4회차) |
| 2026-07-28 | APP-258 | 56 | docs/issues/APP-258-architecture-restructure/spec.md | P2 | 문서 정합 | platform 규칙이 "두 슬라이스가 다 쓰는 것만"이라 composition root를 담을 자리가 없음 (수용 — 책임 둘로 명시) |
| 2026-07-28 | APP-258 | 56 | harness/v003-2026-07-25/rules/writing-code.md | P2 | 사실 오류 | OCP 사례를 "노드를 늘리지 않습니다"로 적었으나 SECTIONS 추가는 실제로 노드를 늘림 (수용) |
| 2026-07-28 | APP-258 | 56 | docs/issues/APP-258-architecture-restructure/spec.md | P2 | 문서 정합 | "동작을 안 바꾼다" 선언이 APP-270의 insights 의존 추가와 충돌 (수용 — 이슈별로 갈라 적음) |
| 2026-07-28 | APP-258 | 56 | harness/v003-2026-07-25/rules/writing-code.md | P2 | 문서 정합 | 폴더 승격 조건이 흐름도(셋이면)와 목록(셋을 다 만족)으로 갈림 (수용 — 조건 하나 + 신호 둘로) |
| 2026-07-28 | APP-258 | 56 | docs/issues/APP-258-architecture-restructure/spec.md | P2 | 반려 | api→adapters 계층이 의존 방향을 깬다는 지적. 지금 계약이 presentation→infrastructure로 같은 모양이라 유지가 맞음 |
| 2026-07-28 | APP-267 | 59 | src/heymoa_ai/infrastructure/chat/tools/result.py | P2 | 자가발견 | checkpoint 직렬화가 ToolResult를 dict로 바꿔 isinstance가 조용히 실패 (리뷰가 아니라 직접 확인 — ToolResult.of로 Mapping도 받게) |
| 2026-07-28 | APP-268 | 60 | src/heymoa_ai/infrastructure/chat/tools/providers/github.py | P2 | 논리 오류 | 404 권한 안내가 message가 빌 때만 붙는데 GitHub 표준 본문은 항상 "Not Found" (수용 — 항상 덧붙이고 테스트의 or 단언도 강화) |
| 2026-07-28 | APP-268 | 60 | src/heymoa_ai/infrastructure/chat/tools/http.py | P2 | 오류 은폐 | 성공 응답의 JSON 파싱 실패를 None으로 삼켜 외부 장애가 빈 결과로 둔갑 (수용 — 성공 경로는 안 삼키고 회귀 테스트 추가) |
| 2026-07-28 | APP-268 | 60 | src/heymoa_ai/infrastructure/chat/tools/providers/github.py | P2 | 불완전 구현 | 저장소 목록이 30개로 잘리는데 도구 설명은 전체라고 안내 (부분 수용 — 상한 100으로 올리고 잘림을 명시. 전체 페이지네이션은 반려) |
| 2026-07-28 | APP-268 | 60 | src/heymoa_ai/infrastructure/chat/tools/providers/github.py | P2 | 오류 은폐 | 모양이 틀린 200 응답을 빈 목록으로 치환해 장애가 정상 결과로 둔갑 (수용 — as_list·as_dict를 도입해 provider 세 곳 전부) |
| 2026-07-28 | APP-268 | 60 | src/heymoa_ai/infrastructure/chat/tools/providers/github.py | P2 | 재귀 끊기 | 3~5회차 연속 "모양 틀린 응답을 성공으로 은폐" 종류. 패치 대신 설계로 — rows()가 경계에서 항목까지 검사하고 렌더 자리의 isinstance 필터를 없앰 |
| 2026-07-28 | APP-269 | 61 | src/heymoa_ai/infrastructure/chat/graph.py | P2 | 무효 방어 | content만 자르고 artifact.text에 원문이 남아 checkpoint 상한이 실제로 동작 안 함 (수용) |
| 2026-07-28 | APP-269 | 61 | src/heymoa_ai/infrastructure/chat/tools/registry.py | P2 | 논리 오류 | 한 행이 상한을 넘으면 결과가 통째로 사라짐. 줄바꿈 없는 전사가 해당 (수용 — 그때만 글자로 자름) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P1 | 데이터 손실 | labels(first: 20) 잘림을 안 알려서, 라벨 21개 이슈에 하나 추가하면 안 보인 라벨이 교체로 삭제됨 (수용 — 두 쿼리 다 pageInfo, 잘리면 라벨 변경 자체를 금지) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P2 | 무효 방어 | 네 섹션을 한 문자열로 렌더하는데 clamp가 뒤에서 잘라 상태·라벨이 통째로 사라짐 (수용 — 섹션별 예산) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P2 | 오류 은폐 | 식별자 조회가 모든 GraphQL 오류를 "이슈 없음"으로 둔갑 (수용 — not-found 마커만 매핑, 나머지는 원문) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P2 | 무효 방어 | assignee_id·due_date·project_id가 빈 문자열 기본값이라 "생략"과 "지움"이 한 값. 마감일 제거 요청이 "바꿀 내용 없음"으로 실패 (수용 — None/"" 로 분리, 여섯 필드 규약 통일) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P2 | 오류 은폐 | _nodes가 항목 타입을 안 봐서 모양 틀린 200이 TypeError로 턴 전체를 죽임 (수용 — APP-268이 만든 http.rows()에 위임. 같은 클래스 2번째 재발) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/approval_gate.py | P2 | 파생 결함 | 위 수정이 _changes를 낡게 만들어 "지움"이 승인 카드에 안 뜸 — 사람이 안 보이는 쓰기를 승인 (수용, 지적 밖이지만 같은 회차에서) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P2 | 재귀 끊기 | 팀 옵션 섹션 잘림이 2회차 연속 같은 자리. 반려 — 실측상 재현 없음(멤버 3·프로젝트 2·라벨 6), 근본은 네 목록을 한 문자열에 담는 설계 |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P2 | 재귀 끊기 | 모양 틀린 200이 예외로 도구를 빠져나가 턴을 죽이는 클래스가 3회차 연속. 회차2의 rows() 위임이 안 덮은 두 자리를 회차3이 찾음. 패치 대신 설계 — _linear_tool()이 파일의 유일한 도구 선언 경로가 되어 요청+렌더를 통째로 감쌈. 새 도구·새 렌더 줄이 재발시킬 수 없음 |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/github.py | P3 | 후속 | github.py는 rows()/as_dict()로 현재 안전하지만 linear.py 같은 구조적 가드가 없어 같은 클래스가 재발 가능 (범위 밖, 후속) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P2 | 무효 방어 | url이 문자열이 아니면 도구는 성공인데 SSE 변환에서 스트림이 끊김 (수용 — _write_success()로 모으고 링크만 버림, 쓰기는 이미 끝난 뒤라 실패로 안 뒤집음) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/approval_gate.py | P2 | 승인 카드 은폐 | 생성 카드가 제목만 보여 담당자·우선순위가 숨겨짐 (수용). 같은 성질 3회째 — 회차1 수정 카드, 회차2 지움 판정, 회차4 생성 카드 |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P3 | 문체 규약 | 음차 용어(스택 트레이스·유저·센티넬) (수용 — 브랜치가 건드린 파일 전체) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/tools/providers/linear.py | P2 | 무효 방어 | url·identifier 키 누락이 KeyError→LookupError로 잡혀 이미 끝난 쓰기를 실패로 보고, 재시도가 이슈를 중복 (수용 — 없는 것과 모양 틀린 것을 같게) |
| 2026-07-29 | APP-253 | 64 | src/heymoa_ai/infrastructure/chat/approval_gate.py | P2 | 재귀 끊기 | summarize가 4회차. 검증 전 JSON에 도구 필드 시맨틱을 복제해 카드와 실제 요청이 어긋나고 타입이 다르면 가드 밖에서 턴이 죽음. 패치 대신 설계 — 카드가 linear.py의 create_variables/update_variables를 읽어 단일 출처가 됨 |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/domain/entities/transcript.py | P2 | 경계 계산 | 조각 상한이 발화 크기 합만 봐서 이어 붙이는 빈칸이 빠짐. max_size=3에 "a","b","c"가 한 조각 "a b c"(5)가 됨 (수용 — 이어 붙인 결과를 재도록 고침) |
| 2026-07-30 | APP-298 | (미커밋) | pyproject.toml | P2 | 게이트 부재 | import-linter의 root가 heymoa_ai뿐이라 새 패키지 heymoa는 레이어 검사 밖. domain이 FastAPI를 import해도 통과 (수용 — 2단계 lint 재작성에서 처리) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/application/interfaces/transcript_search.py | P2 | 능력 분리 | 색인과 검색을 한 인터페이스에 묶어 임베딩·저장 정책이 구현으로 밀림 (부분 수용 — 색인·검색은 한 능력이라 유지, 조각 크기를 재는 TextMeasure만 분리해 청킹을 도메인에 남김) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/domain/entities/analysis.py | P3 | 계층 어휘 | 도메인 주석이 키 부재를 "섹션이 안 돌았다"는 실행 상태로 설명 (수용 — 결과의 뜻으로 고쳐 씀). 같은 클래스 반복 지적 |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/infrastructure/persistence/analysis_archive.py | P1 | 스키마 불일치 | JSONB 모델인데 마이그레이션은 옛 세 컬럼. 첫 호출에서 UndefinedColumn (수용 — 마이그레이션은 전환 단계 몫. spec 전환 체크리스트에 기록, 지금 돌리면 옛 코드가 깨짐) |
| 2026-07-30 | APP-298 | (미커밋) | pyproject.toml | P2 | 빌드 누락 | wheel packages에 heymoa가 없어 배포 이미지에서 import 불가 (수용 — 즉시 추가) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/infrastructure/http/turn_scoped.py | P2 | 자원 잔존 | 턴이 취소돼도 shield된 조회 Task가 남아 미회수 예외 (수용 — aclose 추가, 턴 소유자가 닫음) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/infrastructure/persistence/analysis_archive.py | P3 | 무결성 | JSONB 값 형식을 DB가 보장 안 함 (반려 — 쓰기 경로가 우리뿐, speculative) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/application/services/transcript_analysis.py | P1 | callback 보장 | 성공 callback이 `archive.save()` 뒤에 있어서 보관이 멈추면 요약이 끝났는데도 맡긴 쪽 Job이 계속 대기. `_keep`이 예외는 삼키지만 멈추는 것은 안 막음 (수용 — 알린 뒤에 보관) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/application/services/transcript_analysis.py | P2 | 예산 위반 | `_produce`의 `finally`가 성공 경로에서도 색인을 `gather`해서 callback이 INDEXING_TIMEOUT(60초)만큼 늦어짐. 설계의 15~30초 예산과 "색인은 곁가지"에 어긋남 (수용 — 알린 뒤에 회수, 실패 시엔 취소) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/application/services/transcript_analysis.py | P2 | 파생 결함 | 회차1의 순서 뒤집기가 낳음. `succeeded()` 예외가 뒤의 `_keep`·회수를 막아서 callback 500이면 보관분이 없고 워치독 재요청이 분석을 처음부터 다시 돎 (수용) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/application/services/transcript_analysis.py | P2 | 파생 결함 | 같은 수정이 `finally` 회수를 없애서 취소 경로의 색인 태스크가 최대 1분 남음. `except Exception`은 CancelledError를 안 잡음 (수용) |
| 2026-07-30 | APP-298 | (미커밋) | src/heymoa/application/services/transcript_analysis.py | - | 재귀 끊기 | `_fulfil`이 2회차 연속. 순서 제약 넷을 손으로 엮으니 하나를 고칠 때 다른 하나가 빠짐. 패치 대신 설계 — 색인 수명을 `_alongside` 컨텍스트 매니저로 옮겨 어떤 경로로 나가도 회수가 보장되고, callback 격리를 `_tell_succeeded` 한 자리로 모음 |
| 2026-07-31 | APP-298 | #80 | skills-lock.json | P2 | 범위 오염 | `git add -A`가 무관한 외부 skill 묶음(`.agents/` 1.5MB, 211파일)을 딸려 커밋. diff가 641파일로 부풀어 리뷰 범위가 흐려짐 (수용 — 추적 해제 + .gitignore) |
| 2026-07-31 | APP-298 | #81 | tests/evaluation/chatbot/test_generation_quality.py | P3 | 구현 불일치 | 판정자만 폐기 예정 `langchain_community.chat_models.ChatLiteLLM`을 import. 실제 모델 경로는 `langchain_litellm` (수용 — 통일) |
| 2026-07-31 | APP-298 | #82 | migrations/versions/0004_analysis_sections.py | P1 | 스키마 복구 누락 | 옛 `0004`가 drop한 칼럼을 파일 수정으로 되살릴 수 없음. alembic이 같은 revision을 재실행 안 해서 그 DB는 `UndefinedColumn`으로 죽음 (수용 — `0005` 복구 리비전 추가) |
| 2026-07-31 | APP-317 | #84 | src/heymoa/infrastructure/agent/context/history.py | P1 | 짝짓기 오류 | 답 없는 `tool_call` 복구가 이력 전체에서 id를 모아, 같은 id가 뒤에 다시 오면 앞선 답을 이번 호출의 것으로 오인해 그냥 지나감 (수용 — 호출 바로 뒤 블록으로 자리 짝짓기) |
| 2026-08-03 | APP-323 | #85 | harness/v004-2026-08-01/workflows/review/gates/clean.sh | P1 | 게이트 우회 | P1·P2가 남아도 종료를 성공으로 처리해 병합 게이트가 무력화됨 |
| 2026-08-03 | APP-323 | #85 | harness/v004-2026-08-01/skills/code-review/codex-review-protocol.md | P2 | 문서와 구현 불일치 | 프로토콜이 review.md를 금지하는데 reviewer의 판정은 그 파일을 요구함 |
| 2026-08-03 | APP-323 | #85 | harness/v004-2026-08-01/bin/wf-par | P1 | 실패 은폐 | 하위 워크플로가 실패해도 마지막 echo가 exit 0을 만들어 전체 성공으로 보고 |
| 2026-08-03 | APP-323 | #85 | harness/v004-2026-08-01/workflows/design/gates/design.sh | P1 | 없는 단계로 분기 | design을 접으면서 사라진 30-design으로 wf_goto |
| 2026-08-03 | APP-323 | #85 | harness/v004-2026-08-01/workflows/pick/stages/20-branch.sh | P1 | 안 하고 성공 | 브랜치를 안 파고 통과해 docs/issues/APP-N-dev 폴더가 생김 |
| 2026-08-03 | APP-323 | #85 | harness/v004-2026-08-01/agents/reviewer/AGENT.md | P1 | 선언과 산출물 불일치 | writes: work인데 레포의 review.md와 원장을 고치라고 지시 |
| 2026-08-03 | APP-323 | #85 | harness/v004-2026-08-01/workflows/pick/stages/20-branch.sh | P1 | 작업 유실 | checkout -B가 재개 시 기존 브랜치 커밋을 origin/dev로 되돌림 |
| 2026-08-03 | APP-323 | #85 | harness/v004-2026-08-01/workflows/pick/stages/20-branch.sh | P1 | 표준 진입점 차단 | FLOW_SLUG를 필수로 요구했는데 아무도 안 넘겨줘 wf work가 항상 멈춤 |
| 2026-08-03 | APP-320 | #87 | harness/v004-2026-08-01/lib/agent.sh | P1 | 본문 없이 판단 | 러너가 직군에게 이슈 키만 넘겨, 파이프라인이 이슈와 무관한 것을 설계하고도 완주 (수용 — 본문을 프롬프트에 적재) |
| 2026-08-03 | APP-320 | #87 | harness/v004-2026-08-01/agents/designer/checks.sh | P1 | 게이트 우회 | 성공 기준이 `test -f <자기 spec>`이어도 "판정 명령 있음"으로 초록 (수용 — 산출물 밖 판정을 요구) |
| 2026-08-03 | APP-320 | #87 | harness/v004-2026-08-01/lib/screen.sh | P2 | 화면 퇴화 | 워크플로가 자기 자리를 보드에 넘겨 자식 진행이 안 보임. 이슈를 돌릴 때 화면이 오히려 멍청해짐 (수용 — 세션 자리로) |
| 2026-08-03 | APP-320 | #87 | harness/v004-2026-08-01/workflows/design/gates/design.sh | P2 | 게이트 우회 | wf design 직접 실행 시 본문 없이도 승인 통과 (수용 — 대조할 본문이 없으면 거부) |
| 2026-08-03 | APP-320 | #87 | harness/v004-2026-08-01/workflows/pick/stages/30-folder.sh | P2 | 소유자 없는 산출물 | 이슈 본문 사본을 git 추적 폴더에 남겨 완료 검사를 막음 (수용 — 복사를 없애고 워크플로별 작업 자리로) |
| 2026-08-03 | APP-320 | #87 | harness/v004-2026-08-01/workflows/pick/stages/12-issue.sh | P1 | 안 막고 통과 | Done·Backlog 이슈도 착수됨 (수용 — 허용 목록으로 뒤집음) |
| 2026-08-03 | APP-320 | #87 | harness/v004-2026-08-01/agents/designer/checks.sh | P2 | 게이트 우회 | `test -f <자기 spec> && true`로 순환 판정 검사 우회 가능 (반려 — 형식 검사로 의도적 우회는 못 막음. 게이트의 제목 대조가 맡음) |
| 2026-08-03 | APP-320 | #87 | src/heymoa/infrastructure/external/linear/issues.py | P1 | 필드 규약 오판 | `labelIds`만 null을 못 받는데 다섯 필드와 같은 규약으로 null을 보내, 라벨 없는 생성이 전부 거절 (수용 — 안 줄 때 키째로 뺌. 실측으로 발견) |
| 2026-08-03 | APP-328 | - | docs/issues/APP-328-insights-section-timeout/spec.md | P2 | 문서와 구현 불일치 | spec이 "코드는 안 고친다"고 단정하는데 브랜치는 analyzer.py의 빈 실패 사유를 같이 고침 (수용 — spec에 그 한 줄을 반영) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/40-review.sh | P1 | 실패 은폐 | codex 실패도 P1·P2 지적도 종료 코드에 안 실려 리뷰 단계가 언제나 성공 (수용 — 셋 다 exit 1) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/40-review.sh | P2 | 파싱 규약 불일치 | 집계식이 `**P1**` 을 찾는데 실제 출력은 `- [P1][blast]` 라 늘 0건으로 기록 (수용 — 대괄호 라벨로 정정. 실제 출력 4건을 0건으로 세던 것을 확인) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/40-review.sh | P1 | 실패 은폐 | 집계식이 줄 앞 마크다운 목록만 봐서, 리뷰가 JSON 으로 오면 P1 이 있어도 0건 (수용 — 라벨을 줄 어디서든 잡고, 「없음」 결과 줄까지 확인해 못 읽은 것과 없는 것을 가름) |
| 2026-08-06 | APP-326 | #108 | .eval-run.out | P3 | 소유자 없는 산출물 | 2,510줄 pytest 실패 로그가 소스와 함께 커밋됨 (수용 — 지우고 gitignore) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/bin/flow | P1 | 되돌릴 수 없는 유실 | 무인 재실행이 `worktree add -B` 로 기존 작업 브랜치를 기준으로 되감아 앞선 커밋이 사라짐 (수용 — 있으면 붙이고 없을 때만 만듦. 격리 레포로 유실을 재현하고 수정을 확인) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/lib/run.sh | P2 | 이름 치환 누락 | 세션 링크만 `meta wf` 로 쓰고 보드는 `meta flow` 를 읽어 워크플로 진행이 화면에 안 뜸 (수용 — `printf` 안의 탭 이스케이프라 일괄 치환에서 빠짐) |
| 2026-08-06 | APP-326 | #108 | CLAUDE.md | P1 | 이름 치환 누락 | 문서가 없어진 `WF_BASE` 를 안내해 부모 브랜치 지정이 조용히 무시됨 (수용 — `FLOW_BASE`) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/20-implement.sh | P2 | 같은 조건을 두 곳이 다르게 봄 | 게이트는 `plan.md` 부재를 실패로, 단계는 「설계로 끝나는 이슈」로 봐서 뒤쪽이 도달 불가 (수용 — planner 계약이 `plan.md` 를 항상 내는 것이므로 게이트가 맞고 단계의 분기를 걷음) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/bin/worktrees | P1 | 되돌릴 수 없는 유실 | `--clean` 이 `worktree remove --force` 라 커밋 안 한 산출물을 통째로 지움 (수용 — `--force` 를 빼고 git 이 거절하게 둠) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/30-test.sh | P1 | 산출물이 안 남음 | tester 가 쓴 테스트를 아무도 커밋 안 해서 브랜치에 안 들어감 (수용 — tester 에게 커밋 책임을 줌) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/ideate-linear-issue/stages/10-scan.sh | P2 | 도달 불가 | `on_ok end` 가 남아 있어 뒤에 붙인 이슈 확정 게이트와 `20-spec` 이 한 번도 안 돎 (수용 — 분기를 걷어 다음 번호로) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/lib/assert.sh | P1 | 검사가 안 도는 자리 | 캐시 키가 `git write-tree` 라 손대고 안 담은 변경을 못 봐서, 앞 직군이 통과시킨 결과를 뒤 직군의 새 코드에도 그대로 씀 (수용 — 안 담은 diff 와 untracked 를 키에 넣음) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/lib/agent.sh | P1 | 자기 보고 신뢰 | 레포를 고치는 직군이 커밋 안 해도 성공으로 끝남 (일부 수용 — 지운 형식 판정을 되살리는 대신 시작·종료 시점 트리를 대조해 「커밋했나」만 봄) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/lib/judge.sh | P1 | 실패 은폐 | approver 가 답을 못 내도 지난 실행의 `answer.txt` 를 읽어 게이트가 통과됨 (수용 — 먼저 걷고, 못 냈으면 「막힘」) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/agents/tester/AGENT.md | P2 | 계약 불일치 | tester 는 `spec.md` 를 읽는데 planner 는 `plan.md` 에 테스트 케이스를 적음 (수용 — `plan.md` 로 맞춤) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/30-test.sh | P1 | - | tester 산출물을 강제로 검증하라 (반려 — 형식 판정을 되살리는 것이고 이번 변경이 걷어낸 자리. 덮을 것이 없을 때 의미 없는 테스트를 만들게 됩니다) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/40-review.sh | P1 | 무한 대기 | 리뷰를 시간 상한 없이 전경 실행해 응답 없는 회차가 무인 실행을 통째로 세움 (수용 — 10분 상한) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/40-review.sh | P1 | 되돌아갈 길 없음 | P1·P2 가 나오면 실패로 끝나고 고치러 돌아가지 않아 무인이 수렴 못 함 (수용 — 예산 2회로 `20-implement` 로 되돌리고 지적을 프롬프트에 실음) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/lib/agent.sh | P2 | 대조가 얕음 | 커밋 누락 검사가 파일 목록만 해시해 이미 고쳐진 파일의 추가 변경을 놓침 (수용 — diff 를 같이 넣음) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/40-review.sh | P1 | 실패가 남음 | 되돌아가면서 `exit 1` 을 내 러너가 `FAILED=1` 을 기억, 고친 뒤 통과해도 전체가 실패 (수용 — 되돌아가는 것은 정상 흐름이라 `exit 0`) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/skills/code-review/codex-review-protocol.md | P2 | 문서와 코드 불일치 | 프로토콜은 상한 없음인데 코드는 예산 2회 (수용 — 무인 자리의 예외를 프로토콜에 적어 둘을 맞춤) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/README.md | P2 | 문서와 구현 불일치 | 직군 계약에 `AGENT.md` 120줄 제한이 남아 있는데 그 검사는 이 브랜치가 지움 (수용) |
| 2026-08-06 | APP-326 | #108 | docs/design/gates.md | P2 | 문서와 구현 불일치 | 게이트 표가 지운 검사 셋을 활성으로 안내하고 실재하는 둘은 빠짐 (수용 — 표를 실제와 맞추고 크기 판정을 왜 걷었는지 적음) |
| 2026-08-06 | APP-326 | #108 | harness/v004-2026-08-01/workflows/work-an-issue/stages/40-review.sh | P2 | 문서와 코드 불일치 | 프로토콜은 무인만 예산이라 적었는데 코드는 모드를 안 보고 유인에도 2회로 막음 (수용 — `FLOW_MODE` 로 가름) |
| 2026-08-06 | APP-326 | #108 | docs/design/gates.md | P2 | 문서와 구현 불일치 | 표 중간에 문단을 넣어 표가 깨지고 지운 검사 두 행이 밖에 남음 (수용 — 걷고 실제와 대조해 일치 확인) |
| 2026-08-06 | - | - | harness/v004-2026-08-01/bin/flow | P1 | 되돌릴 수 없는 유실 없음/실행 불가 | 부모 이슈의 브랜치가 지금 하네스보다 오래되면 그 기준으로 워크트리를 파서 `bin/flow` 가 없는 트리에서 rc=127 (수용 — 기준으로 삼기 전에 진입점 존재를 확인, `b5cbe66`) |
| 2026-08-06 | - | - | harness/v004-2026-08-01/lib/agent.sh | P1 | 무인이 완주 못 함 | 직군을 편집만 통과시키는 모드로 띄워 Bash 가 승인 대기에 걸리고, 사람이 없어 `git commit` 앞에서 멈춤 (수용 — 사람이 없는 판에서만 엶, `1d0a64e`) |
| 2026-08-06 | - | - | harness/v004-2026-08-01/lib/agent.sh | P1 | 판정이 참을 거짓으로 | 커밋 누락 검사가 트리 해시를 대조해, 커밋을 하면 dirty→clean 으로 해시가 바뀌어 **제대로 한 회차가 걸림**. 러너 소유 `.busy`·게이트 원장까지 직군 몫으로 셈 (수용 — 경로 집합 비교로 바꾸고 러너 소유는 제외, `5330cba`) |
| 2026-08-06 | - | - | harness/v004-2026-08-01/lib/agent.sh | P1 | 수렴 경로 차단 | 프롬프트를 명령행 인자로 넘겨 지난 회차 `review.md`(232 KB)가 단일 인자 한계(128 KB)를 넘김. 리뷰가 지적을 돌려보낸 회차에서만 터지는데 그 회차가 무인이 수렴하는 유일한 경로 (수용 — stdin 으로, `10ff7c3`) |
| 2026-08-06 | - | - | .claude/settings.json | P2 | 설정이 안 먹음 | `permissions.allow` 가 하위 직군 세션에서 통째로 무시됨 — 워크스페이스가 신뢰되지 않음. 무인이 도는 것은 순전히 권한 모드 덕이고 허용 목록은 죽어 있음 (미해결 — 신뢰는 사람이 정함) |
| 2026-08-06 | - | - | harness/v004-2026-08-01/workflows/work-an-issue/stages/40-review.sh | P2 | 프롬프트 낭비 | `review.md` 가 판정만이 아니라 codex 세션 전문(232 KB)이라 되돌아가는 회차마다 그만큼이 프롬프트에 실림 (미해결) |
