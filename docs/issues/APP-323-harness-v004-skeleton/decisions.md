# 무인 구간에서 대신 정한 것

`autonomous-run` 규칙의 형식입니다. 사용자가 아침에 무엇을 대신 정했는지를
한 곳에서 봅니다.

| 게이트 | 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 러너에 DAG 를 넣을까 | 안 넣는다 | 병렬인 자리가 몇 곳뿐인데 스케줄러가 그보다 크다 | 단계 안의 `agent_par` 를 러너로 올린다 |
| ecc 플러그인을 켤까 | 안 켠다. 필요한 것만 계승한다 | skill 278·agent 67 이 이름 공간을 먹고 우리 직군이 묻힌다 | `enabledPlugins` 에 한 줄 |
| grafana/skills 를 붙일까 | 안 붙인다 | 우리 관측은 Langfuse 다. Grafana 를 안 쓴다 | 쓰게 되면 붙인다 |
| 모델을 sonnet 으로 내릴까 | opus 로 두고 effort 만 내린다 | 사용자 실측이 그쪽이 시간·토큰 모두 낫다고 함 | AGENT.md frontmatter 한 줄 |
| v003 심링크를 언제 걷을까 | 지금 걷는다 | 두 절차가 동시에 정답이면 둘 다 안 지켜진다 | `harness/current` 를 v003 으로 돌린다 |
| Linear 쓰기 도구를 누구에게 | `triager`·`issue-writer` 만 | 아무나 이슈를 고치면 계획이 조용히 바뀐다 | frontmatter 에 도구 추가 |
| `challenger` 에게서 `Bash` 를 뺄까 | 뺀다 | 반박을 증명하려고 전체 테스트를 커버리지까지 켜고 돌렸다 | frontmatter 에 `Bash` 추가 |
| 판정 실패 시 재시도를 어떻게 | 판정 결과를 프롬프트로 돌려준다 | 같은 프롬프트로 다시 부르면 같은 이유로 또 거절된다 | `lib/agent.sh` 의 `last` 를 지운다 |
