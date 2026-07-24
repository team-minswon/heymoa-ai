# APP-163 구현 계획

이슈 본문에 설계가 있어 spec은 생략합니다. 커밋 4개.

```mermaid
flowchart LR
    T1["run-one 서브커맨드<br/>(Linear 무접촉)"] --> T2["워커 프롬프트<br/>Linear 접근 전환"]
    T2 --> T3["harness-work skill<br/>+ README 등재"]
    T3 --> T4["work·land 강등 표기<br/>+ 검사 4종×2"]
```

| # | 커밋 | 내용 |
|---|---|---|
| 1 | feat | `__main__.py`에 `run_one(identifier, title, repo_root, timeout_s, runner)` + `run-one` 서브커맨드. `Issue`를 인자로 합성하고 `LinearClient`를 만들지 않습니다. 결과는 `PR: <url>` 또는 `FAILED: <detail>` 한 줄 stdout. 테스트: fake runner로 Issue 합성·성공/실패 종료 코드 |
| 2 | fix | `worker.py` 프롬프트 — Linear 접근을 "세션의 Linear 도구 우선, 없으면 헬퍼 CLI(키 필요), 둘 다 없으면 PR 본문에 담아 orchestrator가 대신" 순서로 |
| 3 | feat | `harness/v002-2026-07-23/skills/harness-work/SKILL.md` — 전(Todo 선택)·중(run-one)·후(실패 복구 / 리뷰 검증→merge→Done+⑤·정리) 절차. README skill 표 등재 |
| 4 | docs | `work`·`land` help·docstring에 "LINEAR_API_KEY 필요(완전 무인 배치용)" 표기, CLAUDE.md 명령어 줄 갱신. 검사 4종 + pytest 2회 |

검증: 검사 4종×2회 + codex 리뷰. E2E(키 없이 Todo 1개 완주)는 merge 후 이 skill로 첫 이슈를 돌리는 것 자체가 검증입니다.
