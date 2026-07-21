# 18 ㄱㄱ

> 하네스 v0.4.0 · 1f0f54d

## 요청

ㄱㄱ

## 응답

푸시 완료. https://github.com/team-minswon/heymoa-ai

- `main`, `dev` 둘 다 `21720ce`
- **기본 브랜치 `dev`** (heymoa-server와 동일)
- PRIVATE 확인됨 — `.harness/`의 대화 17턴이 안전하게 들어갔다

## 착수 전 블로커 3개 → 전부 해소

| | |
|---|---|
| ~~GitHub remote~~ | `git@github.com:team-minswon/heymoa-ai.git` |
| ~~gh 인증~~ | LeeSwallow, ssh |
| ~~Linear 인증~~ | MCP 살아 있음, APP-69가 Todo |

## 다음: APP-69

```
heymoa-ai 프로젝트 스캐폴드 (FastAPI + heymoa_ai DB)   Todo · High · 이민형
성공 기준:  컨테이너 기동 / 마이그레이션 적용 / /health 200
```

스펙에 "어떻게"가 있으니 §4.3 판정상 **brainstorming 없이 `writing-plans` 직행**이다. 순서는:

1. `feat/69/fastapi-scaffold` worktree 생성 (`.worktrees/69/`)
2. `writing-plans`로 `docs/superpowers/plans/2026-07-21-fastapi-scaffold.md` 작성 — Global Constraints에 레이어 규칙·계약·toolCredentials 주입
3. SDD로 태스크별 구현 + 리뷰 게이트 (리뷰 판정은 `task-N-review.md`에 쓰게 지시)
4. draft PR → CI → ready

1번부터 갈까? worktree 만들려면 동의가 필요해서 묻는다 — 아니면 현재 체크아웃에서 그냥 `feat/69/fastapi-scaffold` 브랜치로 작업할 수도 있다.
