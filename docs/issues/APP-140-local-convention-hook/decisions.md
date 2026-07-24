# APP-140 무인 구간에서 대신 통과시킨 게이트

| 게이트 | 내가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 설계 승인 (brainstorming 생략) | 이슈에 "어떻게"가 이미 있어 writing-plans로 직행 | 같은 스크립트를 CI·hook이 공용, 스택 비종속, CI 잡 유지가 전부 이슈 본문에 명시됨 | plan.md 폐기 후 재설계 |
| 스크립트 형태 | POSIX sh 단일 스크립트 `scripts/check-conventions.sh`, 서브커맨드 `branch`/`commits`/`message` | 스택 비종속 요구를 sh가 가장 싸게 충족. pre-commit(파이썬 도구) 도입은 스택에 묶임 | 스크립트 삭제, ci.yml 인라인 grep 복원 |
| hook 배선 방식 | `.githooks/` 디렉터리 + `git config core.hooksPath .githooks` 수동 1회 | 심볼릭 링크·설치 스크립트는 과잉. 활성화 한 줄을 CLAUDE.md에 기록 | `git config --unset core.hooksPath` |
| 브랜치 검사 skip 조건 | detached HEAD·`main`·`dev`에서는 통과 | 하네스 worktree는 detached로 시작하고, land가 dev에 직접 원장 커밋을 쌓음. CI도 PR 브랜치만 검사함 | 스크립트의 skip 분기 제거 |
| 계획 검토 승인 | planner 산출 plan.md를 orchestrator가 검토 후 진행 | 되돌릴 수 있는 변경(스크립트+hook+CI 3파일)이라 보수적으로 멈출 이유 없음 | PR 리뷰에서 재론 |
| Task 4 우회 (CLAUDE.md 편집 차단) | 활성화 안내를 `.githooks/README.md`로 대체, CLAUDE.md 한 줄은 사람 몫으로 PR 본문에 남김 | `block-harness-edits` 훅이 워커의 CLAUDE.md 편집을 설계상 막음. Bash로 우회하지 않음 | 사람이 CLAUDE.md 명령어 블록에 `git config core.hooksPath .githooks` 한 줄 추가 후 README 유지 여부 판단 |
