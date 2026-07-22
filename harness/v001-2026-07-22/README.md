# harness v001 — 2026-07-22

스캐폴드 단계의 하네스. **agent와 hook은 아직 비어 있다.**

## skill

| skill | 언제 |
|---|---|
| [`working-an-issue`](skills/working-an-issue/SKILL.md) | 이슈 하나를 시작할 때. 선택 → 브랜치 → 설계 → 구현 → 병합 |
| [`committing`](skills/committing/SKILL.md) | 커밋을 자를 때 |

둘 다 **실제로 밟은 지뢰만** 적혀 있다. 상상으로 쓴 규칙은 넣지 않는다 —
틀린 스킬이 나오고, 그건 없는 것보다 나쁘다.

## agent와 hook이 비어 있는 이유

superpowers(프로세스)와 ponytail(과설계 억제)이 지금 필요한 걸 덮는다.
그 위에 얹을 것은 이 도메인의 판단 기준인데, 무엇이 부족한지는 겪어봐야 안다.
넣을 후보와 각각의 트리거는 [`docs/roadmap.md`](../../docs/roadmap.md)에 있다.

## 어떻게 연결되나

| 종류 | 연결 |
|---|---|
| skill | `.claude/skills` → `harness/v001-2026-07-22/skills` 심링크 |
| hook | `settings.json`에서 `${CLAUDE_PROJECT_DIR}/harness/v001-2026-07-22/hooks/...` 직접 지정 |
| agent | 첫 agent를 만들 때 심링크가 동작하는지 `claude --debug`로 먼저 확인한다 |

버전을 바꾸려면 심링크만 다시 건다.

```bash
ln -sfn ../harness/v002-<날짜>/skills .claude/skills
```

## 언제 v002가 되나

마일스톤마다. 다음 후보는 첫 그래프, 평가 도입, 배포.
오타나 문구 수정은 이 폴더 안에서 그대로 고친다 — git이 이미 추적한다.

설계 전문은 [지식 구조 재설계](../../docs/superpowers/specs/2026-07-22-repo-knowledge-structure-design.md).
