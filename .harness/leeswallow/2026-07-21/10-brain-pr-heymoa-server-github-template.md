# 10 이슈 커밋, brain, pr 양식 및 템플릿은 heymoa server를 참고해 github template 기반으로 갈거야

> 하네스 v0.1.0 · 커밋 없음

## 요청

이슈 커밋, brain, pr 양식 및 템플릿은 heymoa server를 참고해 github template 기반으로 갈거야

## 응답

`.github/` 이식 완료. 하네스 v0.2.0으로 올라갔고 스탬프도 따라온다.

| 파일 | 상태 |
|---|---|
| `.github/ISSUE_TEMPLATE/{feature_request,bug_report,config}.yml` | **바이트 그대로 복사** — 손대지 않았다 |
| `.github/pull_request_template.md` | 이식 후 3곳 수정 |

YAML은 문법 검증을 못 했다(yq 없음). 다만 세 파일 모두 **서버에서 GitHub이 이미 파싱하고 있는 파일의 무수정 복사본**이라 문법은 보장된다. 내가 편집한 건 마크다운인 PR 템플릿뿐이다.

## PR 템플릿 수정 3곳

```diff
 ## Verification
-- [ ] `./gradlew spotlessCheck`
-- [ ] `./gradlew build`
+- [ ] `uv run ruff check` · `uv run ruff format --check`
+- [ ] `uv run mypy`
+- [ ] `uv run lint-imports` (레이어 의존 방향)
+- [ ] `uv run pytest`
+- [ ] 계약 검증 (`schemathesis`, LLM 스텁 모드 앱)

 ## Impact
+- 계약 (`contracts/`, SSE 이벤트):
-- DB / 마이그레이션:
+- DB / 마이그레이션 (Alembic / checkpointer):

 ## Checklist
-- [ ] secret, token, 개인정보가 포함되지 않았습니다.
+- [ ] secret, token, 개인정보가 포함되지 않았습니다. (`toolCredentials`가 state·로그·checkpoint에 남지 않습니다.)
+- [ ] `domain/`·`application/`에 프레임워크 import를 추가하지 않았습니다.
```

불변 규칙 4개 중 **셋(계약·토큰·레이어)이 PR 체크리스트로 내려왔다.** 이제 리뷰어가 매번 기억할 필요가 없다.

## 서버 대비 통일한 것 (CHANGELOG v0.2.0에 기록)

- 커밋: **Conventional Commits만.** 서버의 `[APP-51]` 스타일은 안 쓴다 — SDD가 태스크당 커밋을 만드는데 매번 키를 붙이는 건 잡음이고, Linear 연결은 브랜치·PR 제목으로 충분하다
- 브랜치: `<type>/<이슈번호>/<slug>`, 기본 `dev` — 설계 문서의 "Linear 자동 이름 그대로"는 **철회**했고 철회 사실도 CHANGELOG에 남겼다

## 남은 것

- **CI 워크플로 파일은 안 만들었다.** 돌릴 코드가 0줄이라 `uv run pytest`가 즉시 실패한다 — `pyproject.toml`과 같은 이유로 A1이 만든다. PR 템플릿의 체크박스가 그때까지 명세 역할을 한다
- 커밋 여전히 0개. 이제 브랜치 전략이 정해졌으니 첫 커밋을 `dev`에 만들까? (`main` 생성 → `dev` 분기 → 초기 커밋)
