# 07 즉 task-brief, 구현자 report, 리뷰어 판정, review diff — SDD 작업의 실질 전부가 git에 안 남는다. 계획서와 최종 커밋만 남고, "리뷰어가 뭘 지적해서 이렇게 바뀌었나"는 증발한다.

## 요청

즉 task-brief, 구현자 report, 리뷰어 판정, review diff — SDD 작업의 실질 전부가 git에 안 남는다. 계획서와 최종 커밋만 남고, "리뷰어가 뭘 지적해서 이렇게 바뀌었나"는 증발한다.

.harness/ 훅이 메꾸는 건 사람↔Claude 대화 한 겹뿐이고, 서브에이전트 구간은 여전히 빈다.

메꾸는 값이 있나? 지금은 없다 — SDD를 아직 한 번도 안 돌렸다. A1을 SDD로 돌리는 시점에 SubagentStop 훅 3줄로 task-N-report.md를 .harness/에 복사하면 된다. 그때 판단하자. 지금 만들면 검증 못 하는 훅이 하나 더 늘 뿐이다. 여기에 대한 보완책을 찾아봐

## 응답

완료. 검증 4개 전부 통과 — `contracts`의 `.yml` 6개는 원본과 바이트 동일, README만 우리 용도로 다시 씀.

## 만든 것

| 파일 | 내용 |
|---|---|
| [CLAUDE.md](CLAUDE.md) (52줄) | 불변 규칙 4개, 레이어, 작업 방식, 문서 지도 |
| [docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md](docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md) | 레이어 근거, 툴체인 12항목 + 각 선택 이유, 작업 규약, 이력 보완, 연기 결정 6개, 만들지 않기로 한 것 |
| [contracts/](contracts/README.md) | `../docs/contracts` 미러 7개 + 이 서비스 관점 README |
| [.claude/hooks/harness_log.py](.claude/hooks/harness_log.py) | `on_stop`에 `collect_sdd()` 추가 |

## 훅 검증 결과 (실측)

`.superpowers/sdd/`에 가짜 파일 5개(md 4 + diff 1) 두고 Stop 주입 → `.harness/leeswallow/2026-07-21/NN-slug.sdd/`에 **md 4개만 복사, diff 0개**. SDD 없는 턴은 exit 0에 디렉토리도 안 만듦.

그리고 확인된 사실: **훅이 이미 살아 있다.** `.harness/leeswallow/2026-07-21/`에 이 세션 01~07이 실제로 쌓여 있었다 — 지난번 "재시작 필요할 수도" 경고는 기우였다.

## 남은 것

- **커밋 안 했다.** 이 리포는 커밋이 0개고 remote도 없어서 첫 커밋의 브랜치 정책을 네가 정해야 한다. `git add . && git commit` 돌릴까?
- 구현 착수 전 블로커 3개는 그대로: GitHub remote, `gh auth login`, Linear 인증
- 문서 §3.10의 import-linter 설정 키와 §3.2의 schemathesis v4 API는 **A1에서 1회 실측 확인**하라고 문서에 표시해 뒀다
