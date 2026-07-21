---
date: 2026-07-22
scope: harness
status: active
---
# 하네스 원본은 `harness/v00N-<날짜>/`, `.claude/`는 포인터

**맥락** — 하네스 구성을 마일스톤 단위로 스냅샷하고 되돌릴 수 있어야 한다. 그런데 `.claude/`는
Claude Code가 읽는 고정 경로라서 여기에 버전을 담을 수 없다.

**결정** — 버전 폴더가 원본이고 `.claude/`는 가리키기만 한다.

```
harness/v001-2026-07-22/{agents,skills,hooks}/
.claude/skills -> ../harness/v001-2026-07-22/skills
.claude/settings.json   # hook은 ${CLAUDE_PROJECT_DIR}/harness/v001-.../hooks/ 직접 지정
```

전환과 롤백이 `ln -sfn` 한 줄이 된다. 심링크는 사본이 아니라 포인터라 드리프트가 없다.

확인한 것 — skill 디렉터리 심링크는 [공식 지원](https://code.claude.com/docs/en/skills.md),
hook의 `${CLAUDE_PROJECT_DIR}`는 `.claude/` 바깥을 제약 없이 가리킨다,
프로젝트 skill이 플러그인 skill을 이긴다(Enterprise > Personal > Project > Plugin).

확인 못 한 것 — `.claude/agents` 심링크는 문서에 없다. v001에 agent가 없어서 지금은 안 막힌다.
첫 agent를 만들 때 `claude --debug`로 확인한다.

**기각한 대안**

- **`.claude/`가 원본, git tag로 버전 관리** — 롤백은 되지만 지금 무슨 버전인지가 디렉터리에 안 보인다
- **버전 폴더를 `.claude/`로 복사하는 스크립트** — 사본이라 드리프트가 생긴다. 심링크가 안 될 때만

**되돌리는 조건** — 버전이 세 개를 넘었는데 한 번도 되돌린 적이 없으면 스냅샷이 값을 못 하는 것이다.
그때는 `.claude/`를 원본으로 되돌리고 git tag만 남긴다.

전문: [지식 구조 재설계](../superpowers/specs/2026-07-22-repo-knowledge-structure-design.md)
