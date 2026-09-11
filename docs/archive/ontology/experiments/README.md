# 회차

작성: 2026-08-19 · 상태: **하네스 준비됨. 첫 회차는 아직 안 돌렸다.**

★ 회차의 순서는 `docs/protocol/WORKFLOW.md`를 따른다.

한 회차 = **한 질문 = 한 판정선 = 한 축**이다. `v43` 하나에 절이 14 개 쌓였고
사용자가 지적했다 — 독립된 질문에 자체 판정선이 있으면 그건 별개 회차다.

```
experiments/vNNN-YYYY-MM-DD-<축>-<변형>/
├── code/           ★ 이 회차가 든 축 코드.  선택적이다
│   ├── state.py        ARMS 사전을 낸다.  base_v1 을 상속해 다른 점만 쓴다
│   └── schema.py
├── config.yaml     ★ 합성된 설정 전체.  실행이 자동으로 남긴다
├── manifest.json   code_rev · migration_head · prompt_hash · dataset_rev
│                   arms(팔별 소스 해시) · expected/actual · started_at/finished_at
├── report.md       0~6 절 규약
└── artifacts/      산출물.  원문이 있으면 raw/ 로 (미커밋)
```

## 회차가 코드를 들 때

스키마나 제품이 바뀌어 **그 변경 자체가 실험**이면, 팔을 yaml 로 못 적는다.
그때 `code/<축>.py` 를 둔다 — 있으면 conf 의 `arms:` 이름보다 **이것이 이긴다**.

```python
# code/state.py
from heymoa_ontology.state import get
from heymoa_ontology.state.base_v1 import SCREEN_GRAPH_V1, AgentStateV1

class Win35(AgentStateV1):
    window = 35                                      # ① 값
    def state_schema(self): ...                      # ② LangGraph 상태
    def graph_spec(self):                            # ③ 위상
        return SCREEN_GRAPH_V1.with_node(..., after="parse-deltas")

ARMS = {"base-v1": get("base-v1")(), "win35": Win35()}   # ★ 팔은 둘 이상이다
```

```
src/…/state/base_v1.py   ☠ 동결.  고치면 마감한 회차의 뜻이 바뀐다.  전진은 base_v2.py
src/…/state/variants/    여러 회차가 이름으로 부르는 공유 변형.  굳히지 않는다
code/state.py            이 회차 것.  마감(exp/vNNN 태그) 뒤에는 동결
```

설계는 `docs/specs/2026-08-20-per-experiment-axis-code-design.md` 에 있다.

## 띄우기

```bash
uv run kg run v071-axis3-hybrid --expected 57
```

**띄우기 전에 아홉을 검사하고, 하나라도 어기면 안 띄운다.**

```
① 사전등록이 갖춰졌나        question · metric · unit · decision
                          n_min · measurable · baseline_measured
② 미커밋 변경이 없나          ★ 해시 대조는 사후 발견이고 커밋은 예방이다.  code/ 도 걸린다
③ 고른 팔이 실제로 있나       code/ 가 있으면 ARMS 키로, 없으면 레지스트리로 본다
④ 고른 변형이 기각된 자리를 밟나  밟으면 근거를 대고 경고한다 (막지는 않는다)
⑤ 굳힌 기준선이 그대로인가     base_v*.py 를 고치면 마감한 회차의 뜻이 조용히 바뀐다
⑥ 위상이 성립하는가           회차가 노드를 잘못 끼우면 langgraph 에 닿기 전에 막는다
⑦ 상태 스키마를 낼 수 있나     state_schema() 가 타입을 내는가
⑧ 데이터셋이 실물로 있나      ★ 설정에 이름이 있는 것과 데이터가 있는 것은 다르다
                          카드가 정본이다 — conf 의 tier·unit·n 이 갈리면 막는다
⑨ 단위가 사전등록과 맞나      §2 지표를 그 데이터의 자연 단위로 잰다
```

## 사람 판정 — docker 로 띄운다

```bash
# 종이를 만들고
uv run python scripts/rubric_review.py --out review/<이름> --n 200

# 띄운다.  판정이 POST 로 호스트 파일에 계속 쌓인다
UID=$(id -u) GID=$(id -g) REVIEW_DIR=../review/<이름> \
  docker compose -f infra/compose.yaml --profile review up -d --build review

# 회수 (판·항목·중복·척도를 대조하고 받는다)
uv run kg review collect review/<이름>
```

| 환경 변수 | 기본 | 무엇 |
|---|---|---|
| `REVIEW_DIR` | `../review/rubric-2026-08-19` | 종이 디렉터리 |
| `REVIEW_BIND` | `0.0.0.0` | ☠ 밖에 열립니다. 이 기계만 쓰려면 `127.0.0.1` |
| `REVIEW_PORT` | `8088` | |
| `UID`·`GID` | `1000` | ★ 호스트 사용자로 돕니다. 안 주면 파일이 root 소유가 됩니다 |

`--profile review` 가 있어야 뜹니다 — DB 만 필요할 때 같이 뜨지 않게.
☠ 전사 원문을 인증 없이 냅니다. 끝나면 `docker compose ... --profile review down`.

## 회차 문서 0~6 절

| 절 | 내용 |
|---|---|
| 0 회차 요약 | 한 문단. 무엇이 바뀌었나 |
| 1 들어갈 때의 가설 | 시작 시점의 믿음과 근거 등급 |
| 2 수행한 실험 | 무엇을 어떻게 쟀나. 재현 명령까지 |
| 3 관측 | 숫자. **해석과 분리해서** 적는다 |
| 4 반영 | 관측이 설계·가설·스키마를 어떻게 바꿨나 |
| 5 기각·정정 | 틀린 것으로 밝혀진 것. **지우지 않는다** |
| 6 다음 회차로 | 열린 질문과 담당 |

## 옛 회차

`v1`~`v70` 은 `legacy/work/experiments/` 에 있다. **번호를 새로 매기지 않는다** — 이력이다.
☠ 그 문서들의 수치를 인용하지 않는다. `docs/protocol/NUMBERS.md` §0 철회표를 먼저 본다.
