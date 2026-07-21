# 하네스 변경 이력

이 파일의 **첫 `## v...` 줄이 현재 버전의 단일 출처**다. 훅이 여기서 읽어 각 세션 기록 헤더에 찍는다.
하네스 구성요소(`.claude/**`, `CLAUDE.md`, `contracts/`)를 바꾸면 여기에 한 줄 남기고 버전을 올린다.

## v0.11.0 — 2026-07-22

`.harness/`가 로그 창고가 아니라 하네스 운영 문서가 되도록 구조를 바꿨다.

- `sessions/` 하위로 대화 기록을 옮겼다. 이전엔 최상위가 사실상 로그뿐이라
  디렉토리 이름이 내용과 안 맞았다
- **`discipline.md` 신규** — 어떻게 깎고 유지하는가. 증상별 처방(비준수=길이, 되묻기=모호),
  세 가지 테스트(반사실·죽은 규칙·중복), 무엇을 남기는가, 왜 숫자 목표를 안 세우는가.
  그동안 이 지식이 CHANGELOG 항목과 채팅 응답에만 흩어져 있었다
- `.gitignore`에 `.*_cache/` 추가. 각 캐시가 자체 `.gitignore`(`*`)를 만들어서 지금까진
  안 들어갔지만 도구 구현 세부에 기대는 상태였다 (`.mypy_cache`가 29MB)

`.claude/`가 설정 원본인 것은 그대로다 — 옮기면 Claude Code가 못 읽고 조용히 안 돈다.

## v0.10.0 — 2026-07-22

CLAUDE.md에 반사실 테스트를 처음 돌렸다. 지시 19 → 17개, 5.6 → 4.7 KB.

공식 처방("For each line, ask: 'Would removing this cause Claude to make mistakes?' If not, cut it")과
죽은 규칙 규칙("If Claude already does something correctly without the instruction, delete it or
convert it to a hook")을 적용했다.

잘라낸 것 — 전부 **다른 곳에 이미 있는 중복**이었다:
- 레이어 금지 모듈 목록 → `pyproject.toml`의 import-linter 계약이 진짜 목록이고 CI가 강제한다.
  문서 사본은 낡을 일만 남았다
- "반대 방향 import는 없다" → 불변 규칙 1과 같은 말
- SDD 구현 서브에이전트 병렬 금지 → superpowers `SKILL.md:373`에 원문이 있다
- "훅이 `.harness/`로 수거한다" → 지시가 아니라 사실. `.harness/README.md`에 있다
- Conventional Commits 앞부분 → 안 적어도 하는 기본값. **"Linear 키를 커밋에 안 넣는다"만 남겼다**
  (heymoa-server는 반대로 하므로 이쪽이 non-obvious한 절반)

남긴 것의 기준: 네가 직접 정한 것이거나, 강제 장치가 없으면서 non-obvious한 것.
`app-` 브랜치 접두(없으면 Linear가 PR을 못 잡는다), `task-N-review.md` 경로(SDD 규약에 없어 증발한다),
`toolCredentials`(오늘 틀린 걸 발견했고 강제 장치가 아직 없다).

**결론: 개수가 아니라 중복이 문제였다.** 근거는 deep-research 조사(1차 출처 25개, 주장 18개 확정).
정량 상한("80~100줄" 같은 것)은 1차 출처에 없어서 적용하지 않았다 —
검증된 하드 숫자는 Codex의 32 KiB뿐이고 그건 우리 도구가 아니다.

## v0.9.0 — 2026-07-21

LangGraph 구현 표준 · LLMOps 스펙 추가. **불변 규칙 3번이 틀린 것을 발견하고 고쳤다.**

- 🔴 **`configurable`에 문자열로 넣은 시크릿이 checkpoint metadata에 영속화된다.**
  `get_checkpoint_metadata`가 `configurable`·`metadata`의 스칼라를 전부 복사한다.
  직접 재현 확인 — `linear_token`이 `aget_state().metadata`에 그대로 남았다.
  올바른 통로는 `context_schema=` + `context=`(재현으로 checkpoint 전체 덤프에 부재 확인).
  CLAUDE.md 규칙 3을 정정하고 금지형 대신 positive로 다시 썼다
- 🔴 `ToolNode`의 기본 `handle_tool_errors`가 1.x에서 바뀌었다 — 인자 오류만 잡고 나머지는 re-raise.
  도구 401이 그래프를 죽여 **계약("스트림은 계속된다")을 위반한다.** 명시적 callable 필수
- `docs/.../2026-07-21-langgraph-llmops-standard.md` 신규 — 멱등성 3분기, durability,
  SSE 도구 이벤트 합성, state 안티패턴, Langfuse, 테스트 4층
- **eval "넣지 않는다" 결정을 뒤집었다.** 결정론적인 것(groundedness 집합 연산, `agentevals`
  trajectory match)은 LLM 콜이 0이라 unit 층에 그냥 들어간다. LLM judge만 `eval` 마커로 분리
- Langfuse는 **Cloud 무료 티어로 시작**. 셀프호스팅 v3는 컨테이너 6개 / 권장 25GiB — 로컬 개발에 과하다

**상위 계약 수정 필요**: `../docs/contracts/agent-chat-flow.md`가 "config로 주입"을 안전한 것처럼 적고 있다.
미러라 이 리포에서 못 고친다 — 계약 리포에 이슈로 올려야 한다.

## v0.8.0 — 2026-07-21

**서브에이전트 3개 추가. "자작 0개" 결정을 뒤집었다.**

- `.claude/agents/{planner,implementer,verifier}.md`
- 뒤집은 이유: superpowers의 프롬프트는 범용이라 **이 프로젝트가 뭘 틀리는지 모른다** —
  계약 6개 이벤트, 레이어 경계, `toolCredentials` 취급, SSE 함정 4개.
  매번 계획서 `Global Constraints`로 실어 나르는 것보다 역할에 박아두는 편이 싸다
- superpowers 흐름(brainstorming → writing-plans → SDD)은 골자 그대로 두고 그 위에 얹는다.
  오케스트레이터는 여전히 만들지 않는다 — SDD가 그 역할이다
- 도구는 역할별 최소 권한: planner는 편집 불가, verifier는 코드 수정 불가(읽기 + Bash + 판정 Write)
- verifier가 판정을 `.superpowers/sdd/task-N-review.md`에 쓴다 — v0.1.0에서 규약으로만 정했던 것이
  이제 역할 정의에 들어갔다

## v0.7.0 — 2026-07-21

플러그인 표면을 셋으로 좁혔다. 나머지 기능은 이 리포 전용 서브에이전트로 만든다.

- `.claude/settings.json`의 `enabledPlugins`: **superpowers · ponytail만 true**, 나머지는 false.
  프로젝트 설정이 유저 설정을 덮으므로 이 리포에서만 적용된다
- `.mcp.json`: **context7**(`https://mcp.context7.com/mcp`). API 키는 `CONTEXT7_API_KEY`
  환경변수로 참조한다 — 커밋에 시크릿을 넣지 않는다. 무료 키는 context7.com/dashboard
- Linear MCP는 claude.ai 커넥터라 플러그인과 무관하다. 위 변경의 영향을 받지 않는다

`disableBundledSkills`는 켜지 않았다 — Claude Code 내장 스킬까지 끄면
`/init`·`/review`·`/security-review`가 같이 사라진다. 필요해지면 그때 판단한다.

## v0.6.0 — 2026-07-21

하네스 자체를 평가하고 검증된 버그를 고쳤다.

- **응답 유실 버그 수정.** transcript는 도구 결과도 `type:"user"`로 넣는다(이 세션에 184개).
  `last_response()`가 "마지막 user 이후"를 잡아서 **마지막 도구 호출 뒤의 텍스트만** 남았다.
  하필 도구 사이의 서술 — 판단 근거가 적히는 자리 — 가 통째로 날아갔다.
  실측: 34턴 중 16턴이 잘렸고 응답의 14%가 유실. 수정 후 **100%, 잘린 턴 0**
- 시퀀스를 파일 개수 → **최대값 +1**. 기록을 지우면 번호가 겹쳤다
- 기록에 **그 턴이 만든 커밋**을 남긴다. 전에는 커밋 → 기록 방향만 있고 역방향이 없었다
- `.gitattributes`로 `.harness/**`·`contracts/**`·`uv.lock`을 `linguist-generated`.
  PR diff에서 접히고 언어 통계에서 빠진다. **파일은 그대로 커밋된다** — 하네스는 공유돼야 하고,
  자동 선별은 작동하지 않는다(가장 값진 턴이 대개 파일을 안 바꾼다)

**미해결**: `collect_sdd()`는 아직 가짜 파일로만 검증됐다. 실제 SDD를 한 번도 안 돌렸으므로
`.superpowers/sdd/`의 실제 파일명·타이밍 가정이 맞는지 모른다. 다음 이슈 착수 때 검증한다.

## v0.5.0 — 2026-07-21

src 4레이어 골격 + 툴체인 실체화. APP-69의 첫 슬라이스.

- 패키지명 `heymoa_agent` → **`heymoa_ai`**. 리포·계약 파일·데이터베이스가 전부 heymoa-ai인데
  로컬 폴더명만 heymoa-agent였다. 문서 표기도 일괄 정정
- `pyproject.toml`에 설계 문서의 설정 블록을 실체화 — ruff / mypy strict / pytest 마커 3층 / import-linter.
  설계 문서가 미확인으로 남긴 import-linter 키 이름 확인됨: forbidden 계약이 외부 패키지를 가리키면
  `include_external_packages = true`가 **필수**다(없으면 에러로 죽는다)
- `presentation/schemas/chat_events.py` — 계약의 SSE 이벤트 6종. `extra="forbid"`로 계약에 없는 필드를 막는다.
  빈 패키지만 만들지 않은 이유: 검증할 게 없으면 툴 설정이 죽은 설정이 된다
- 브랜치명에 `app-` 접두 추가 (`feat/app-69/...`) — Linear가 `69`만으로는 PR을 못 잡는다
- PR 템플릿의 이슈 연결을 `Closes #123` → `Closes APP-69`로 교체

## v0.4.0 — 2026-07-21

Linear 실사용 확인 후 규약 정정. 식별자 영어 통일.

- **식별자는 영어만** — `slug()`가 ASCII만 남긴다. 한글 경로는 git 출력에서 8진수 escape로 깨지고 URL도 지저분하다.
  기존 기록 16개 개명. 제목 전체는 파일 첫 줄에 그대로 있어 잃는 게 없다. 문서 본문·커밋 메시지는 한글 유지
- 브랜치명은 Linear가 주는 이름(`feature/app-69-...한글...`)을 쓰지 않고 `<type>/<이슈번호>/<영문 slug>`
- **이슈 선택 규칙 정정**: blocked-by 관계 → **status `Todo`**.
  실제 운용이 상태 전이로 블록 해제를 표현한다 (APP-66 완료 10초 뒤 APP-69가 Backlog→Todo)

## v0.3.0 — 2026-07-21

테스트 전략 확정. heymoa-server 테스트 아키텍처 조사 + FastAPI 계약-테스트 결합 도구 조사 반영.

- 설계 문서 §3.5 테스트 3층(unit/integration/e2e + contract) — 서버의 `*Test`/`*IT`/`*E2eTest` 규약 이식.
  서버의 구멍 3개(단일 test 태스크, 계약 검증이 CI에 없음, 병렬 불가)는 베끼지 않는다
- §3.6 **스펙 문서를 테스트에 붙이지 않는다** — 서버의 restdocs 방향을 따라가지 않는다.
  Python에 대응 도구가 없고(pytest-api 2022년 사망), 계약이 이미 손으로 쓰인 원본이라 필요도 없다.
  계약 준수는 CI의 schemathesis 잡 하나로 본다. Spectral · oasdiff · example 정합 테스트 ·
  계약에 `additionalProperties: false` 추가는 **전부 불채택**(restdocs 흉내)
- §3.7 SSE는 계약화 포기 확정. Pydantic 모델 + `model_validate`. 함정 4개 기록
- SSE 검증 수단을 `jsonschema` → Pydantic 모델로 변경 (같은 모델을 구현과 테스트가 공유)

## v0.2.0 — 2026-07-21

GitHub 협업 규약. heymoa-server에서 이식하되 서버가 흔들리는 두 항목은 통일했다.

- `.github/ISSUE_TEMPLATE/{feature_request,bug_report,config}.yml` — 서버에서 그대로 이식
- `.github/pull_request_template.md` — 이식 후 Verification을 CI 6잡으로 교체,
  Checklist에 레이어 규칙·`toolCredentials` 항목 추가, Impact에 계약 축 추가
- 커밋은 **Conventional Commits로 통일** (서버는 `feat(x):`와 `[APP-51]`을 혼용). Linear 키는 브랜치·PR 제목에서만
- 브랜치명 `<type>/<이슈번호>/<slug>`, 기본 브랜치 `dev` — 서버와 동일.
  이전에 "Linear 자동 이름 그대로"로 적었던 결정을 철회

## v0.1.0 — 2026-07-21

초기 구성.

- `.claude/hooks/harness_log.py` — UserPromptSubmit/Stop 훅. 요청·응답을 `<user>/<date>/NN-slug.md`에 기록하고
  턴 종료 시 `.superpowers/sdd/*.md`를 `NN-slug.sdd/`로 수거 (`review-*.diff`는 SHA로 재생성되므로 제외)
- `CLAUDE.md` — 불변 규칙 4개, 레이어, 작업 방식, 문서 규약
- `contracts/` — `../docs/contracts` 미러 7개
- `docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md` — 레이어·툴체인·작업 규약
- 서브에이전트 자작 0개 — superpowers 6.1.1의 `implementer-prompt.md` / `task-reviewer-prompt.md`를 그대로 쓴다.
  프로젝트 규약은 계획서의 `## Global Constraints`로 주입
