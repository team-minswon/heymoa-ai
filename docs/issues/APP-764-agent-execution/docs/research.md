# APP-764 채팅 Agent 개선 외부 조사

조사일 2026-09-30. 수치는 모두 출처 원문(초록·본문·공식 문서)에서 확인했습니다. 원문을 못 연 것은 "미확인"으로 적었습니다.
context7 는 API 키 오류로 쓰지 못해 LangGraph 는 공식 문서를 직접 열어 확인했습니다.

---

## 1. 인용·귀속(attribution)

| 출처 | 연도 | 핵심 | 수치 |
|---|---|---|---|
| [ALCE](https://arxiv.org/abs/2305.14627) (Gao et al., EMNLP) | 2023 | 문장 끝 `[1][2]` 표식. **문장 단위** 인용 재현율(인용 묶음이 문장을 함의하는가, NLI 판정)과 인용 정밀도(각 인용이 최소한 부분 지지하는가)를 셈 | ELI5 에서 최고 모델도 **50% 가 인용 지지 불완전**. 자동 판정과 사람의 일치 κ: 재현율 0.698, 정밀도 0.525 |
| [AIS](https://direct.mit.edu/coli/article/49/4/777/116438/Measuring-Attribution-in-Natural-Language) (Rashkin et al.) | 2023 | "According to [출처], [문장]" 이라고 일반 청자가 긍정하는가. 문장이 먼저 해석 가능해야 함. 세부를 살짝 바꾸거나 맥락을 빠뜨리면 "완전 귀속 아님" | 이진 판정 둘(해석 가능률·AIS 율) |
| [AttributionBench](https://arxiv.org/abs/2402.15089) (ACL Findings) | 2024 | 자동 귀속 판정 자체가 어렵다 | 미세조정 GPT-3.5 도 macro-F1 ~80%. 오류 300여 건 분석 결과 대부분이 **미묘한 정보 처리 실패**와 판정기·사람이 보는 정보의 차이 |
| [FActScore](https://arxiv.org/abs/2305.14251) (EMNLP) | 2023 | 답을 원자 사실로 쪼개고 사실마다 지식원 지지 여부 → 지지 비율 | 이진 판정이면 0 으로 같던 두 모델이 66.7% 대 10.0% 로 갈림 |
| [RAGAS faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/) | 2023~ | LLM 이 답을 독립 진술로 분해 → 진술마다 검색 문맥에서 추론 가능한가 → 지지 진술 수 / 전체 | — |
| [G-Cite vs P-Cite](https://arxiv.org/abs/2509.21557) (Saxena et al.) | 2025 | 생성 중 인용(G-Cite) 대 사후 인용(P-Cite) | ALCE: P-Cite(CEG) 적용률 75%·정확 42%·6.1초, G-Cite(CoT) 37%·21%·17.2초. FEVER 에선 G-Cite 정확 94% 대 P-Cite 77%(적용률은 27% 대 74%). 사람 평가: 인용 환각 P-Cite 37% 대 G-Cite 41% |
| [Anthropic Citations API](https://platform.claude.com/docs/en/build-with-claude/citations) · [search_result 블록](https://platform.claude.com/docs/en/build-with-claude/search-results) | 2025 | 문서/검색 결과 블록을 주면 모델이 인용을 구조화해 돌려줌. 스트리밍에선 `citations_delta` 로 따로 옴. `cited_text` 는 원문에서 추출(생성 아님)되고 출력 토큰에 안 셈 | — |
| [Anthropic 다중 agent 연구 시스템](https://www.anthropic.com/engineering/multi-agent-research-system) | 2025 | 답을 다 쓴 뒤 **별도 CitationAgent** 가 문서와 보고서를 보고 인용 위치를 붙임 | — |
| 스트리밍 표식 걷기 사례: [ogx PR #6599](https://github.com/ogx-ai/ogx/pull/6599) 등 | 2025~26 | 버퍼 끝이 표식의 접두사(`[`, `[N`, `[N3`)일 수 있는 동안 내보내지 않고 붙잡음. 표식이 토큰 여러 개로 쪼개져 옴 | — |

**우리에게 적용할 점**
- 표식은 ALCE 식 **문장 끝 `[N3][K7]`** 이 가장 검증된 모양입니다. 채점도 문장 단위로 "인용 있음 + 인용 묶음이 문장을 지지"(재현율)와 "각 인용이 부분이라도 지지"(정밀도) 둘을 따로 셉니다.
- **코드가 할 수 있는 것은 구조 검사까지입니다.** 인용 번호가 이번 턴에 실은 번호표 집합 안에 있는가(없는 번호 = 확정 허위 인용), 사실 문장에 인용이 있는가(인용 없는 문장 수). "인용이 실제로 문장을 뒷받침하는가"는 NLI·LLM 판정이 필요하고, AttributionBench 기준 그 판정도 F1 ~80% 에 그칩니다. 그림자 관문의 "근거 없는 주장 수"는 **"인용 없는 사실 문장 수 + 존재하지 않는 번호 인용 수"로 이름을 좁혀 적는 편이 정직합니다.**
- 스트리밍 걷기는 상태 기계 하나로 됩니다. `[` 를 만나면 `]` 또는 표식 문법이 깨질 때까지 붙잡고, 표식이면 버리고 인용 목록에 적고, 아니면 붙잡은 글자를 흘려보냅니다. 붙잡는 길이 상한을 두어야 `[` 로 시작하는 평문이 막히지 않습니다(ogx·opencodex PR 이 모두 이 경계 버그를 고친 이력).
- 한국어는 문장 경계가 `다.`·`요.` 뒤 표식 위치로 흔들립니다. 표식이 마침표 앞/뒤 어느 쪽에 와도 받아들이게 해야 합니다(미확인: 한국어 인용 표식 위치에 관한 연구는 못 찾음).
- Anthropic 모델로 오케스트레이터를 돌린다면 `search_result` 블록 + 네이티브 인용이 **표식 파싱·걷기를 통째로 없앱니다**(인용이 텍스트가 아니라 별도 델타로 옴). 게이트웨이 경유 다른 계열이면 해당 없음.

**적용하지 말 점**
- ALCE/AttributionBench 의 NLI 자동 판정을 **런타임 관문**으로 올리지 않습니다. κ 0.5~0.7 수준이라 막는 관문으로는 오탐이 많습니다. 그림자(막지 않음)로 두는 계획이 맞습니다.
- G-Cite 가 P-Cite 보다 적용률·지연에서 불리하다는 결과는 **긴 문서·웹 검색** 설정입니다. 우리는 번호표가 이미 문맥에 실려 있어 사후 인용 패스를 따로 돌리면 호출 하나가 늘어납니다. 첫 단계는 생성 중 인용이 싸고, 적용률(인용 달린 문장 비율)이 낮게 나오면 그때 사후 패스를 검토합니다.
- FActScore 식 원자 사실 분해는 **판정자(오프라인 평가)**에만 씁니다. 런타임에서 분해 호출을 추가하면 턴마다 비용이 늡니다.

---

## 2. LLM-as-judge 신뢰도

| 출처 | 연도 | 핵심 | 수치 |
|---|---|---|---|
| [MT-Bench / Chatbot Arena](https://arxiv.org/abs/2306.05685) (Zheng et al.) | 2023 | 위치·장황함·자기 선호 편향 정의 | 위치를 바꿔도 같은 판정: GPT-4 65%. 반복 내용으로 늘린 답에 속은 비율: Claude-v1·GPT-3.5 >90%, GPT-4 8.7% |
| [LLM Evaluators Recognize and Favor Their Own Generations](https://proceedings.neurips.cc/paper_files/paper/2024/file/7f1f0218e45f5414c79c0679633e47bc-Paper-Conference.pdf) (Panickssery et al., NeurIPS) | 2024 | 자기 출력 인식 능력과 자기 선호 강도가 선형 상관 | — |
| [Length-Controlled AlpacaEval](https://arxiv.org/abs/2404.04475) | 2024 | 길이 항을 회귀로 빼면 사람 순위와 더 맞음 | Arena 와 Spearman 0.94 → 0.98 |
| [PoLL, Replacing Judges with Juries](https://arxiv.org/abs/2404.18796) (Cohere) | 2024 | 서로 다른 계열 작은 판정자 셋의 배심이 GPT-4 하나보다 사람과 더 맞음, 계열 내 편향 감소 | 7배 이상 저렴 |
| [FBI: Finding Blind Spots in Evaluator LLMs](https://arxiv.org/abs/2406.13439) | 2024 | 정답을 22 종류로 **일부러 망가뜨려**(2,400 개) 판정자가 품질 하락을 잡는지 봄 | 판정자 5 종이 평균 **50% 넘게 못 잡음**. 참조 답을 주는 방식이 단일·쌍 비교보다 나음 |
| [Prometheus](https://arxiv.org/abs/2310.08491) (ICLR) | 2024 | 등급(1~5)마다 서술을 붙인 루브릭 + 참조 답 | 사람과 Pearson 0.897(GPT-4 0.882) |
| [Hamel Husain, evals FAQ](https://hamel.dev/blog/posts/evals-faq/why-do-you-recommend-binary-passfail-evaluations-instead-of-1-5-ratings-likert-scales.html) | 2025 | 1~5 대신 통과/실패 + 비평 권고. 이웃 등급(3 대 4) 경계가 주관적이고 차이를 가르는 데 표본이 더 듦 | 경험 기반(정량 근거 아님) |
| [Anthropic 다중 agent 연구 시스템](https://www.anthropic.com/engineering/multi-agent-research-system) | 2025 | "단일 호출·단일 프롬프트로 0.0~1.0 점수 + 통과/실패" 가 가장 일관. 실제 사용 모양의 **~20 개 질의로 시작** | — |
| [Adding Error Bars to Evals](https://arxiv.org/abs/2411.00640) (Anthropic, Miller) | 2024 | 두 조건 비교는 **문항별 짝 차이**로 추론(분산이 공짜로 줆), 문항이 묶여 있으면 군집 표준오차(최대 3배 커짐), 검정력 분석 먼저 | — |

**작은 표본 통계(직접 계산, 이항 부호 검정 양측 p<0.05)**

| 케이스 수(동점 제외) | 필요한 승 수 |
|---|---|
| 8 | 8-0 |
| 11 | 10-1 |
| 26 | 19-7 |

11 케이스로는 **거의 전승이어야** 차이를 말할 수 있습니다. 26 케이스면 73% 승률부터입니다.

**우리에게 적용할 점**
- 실패 주입 검증은 FBI 가 정확히 이 방법이고, 결과가 "판정자가 절반 이상 놓친다"였습니다. 우리 계획대로 **주입 유형별 적발률을 따로** 적고, 적발률이 낮은 유형의 gate 는 판정 결과를 믿지 않는 쪽으로 둡니다. 주입은 우리 실패 유형 그대로(낡은 요약을 현재형으로, 범위 밖 회의록 문장을 출처 없이, 존재하지 않는 번호 인용, 번호는 맞는데 내용 바꿔치기) 만듭니다.
- 모델 계열 둘 일치만 믿는 규칙은 PoLL·자기 선호 연구가 지지합니다. 추가로 **답을 쓴 모델과 같은 계열을 판정자에 쓰지 않는** 조합을 우선합니다(구독 Codex 로 답을 쓰면 판정은 다른 계열).
- 1~5 등급은 Prometheus 처럼 **등급마다 사용자 행동 서술 + 참조 답**을 줄 때 사람과 잘 맞습니다. 우리 "사용자가 해야 할 일" 기준 루브릭이 이 모양입니다. 다만 비교(회귀 판정)는 등급 평균이 아니라 **케이스별 짝 차이의 부호**로 합니다.
- 장황함 편향: 인용 표식을 달면 답이 길어지고, 판정자가 인용 많은 답을 더 좋게 볼 수 있습니다. 판정 입력에서는 **표식을 걷은 답**과 인용 목록을 따로 주면 이 편향을 줄일 수 있습니다(미확인: 인용 개수 편향을 직접 잰 연구는 못 찾음).

**적용하지 말 점**
- Hamel 의 "1~5 쓰지 말라"는 경험칙입니다. 우리는 이미 등급 기준선을 행동으로 정했으므로 그대로 두되, 그가 지적한 비용(표본이 더 듦)은 사실이라 **회귀 판정은 gate 둘(이진)과 부호 검정에 싣고, 등급은 설명용**으로 쓰는 편이 표본 11~26 에 맞습니다.
- 위치 편향 대책(순서 바꿔 두 번)은 쌍 비교용입니다. 우리 판정은 단일 답 절대 등급이라 해당이 적습니다.

---

## 3. 에이전트 계획·실행 구조

| 출처 | 연도 | 핵심 | 수치 |
|---|---|---|---|
| [LLMCompiler](https://arxiv.org/abs/2312.04511) (ICML) | 2024 | 플래너가 **도구·인자·의존 목록**을 가진 작업 DAG 를 스트리밍 → 작업 배정기가 의존이 풀린 것부터 병렬 실행 → 결합기 | ReAct 대비 지연 최대 3.7배↓, 비용 6.7배↓, 정확도 ~9%↑. **OpenAI 네이티브 병렬 함수 호출 대비는 지연 1.35배, 정확도 비슷** |
| [ReWOO](https://arxiv.org/abs/2305.18323) | 2023 | 관측 전에 자리표시자(#E1)로 계획 전체를 쓰고, 도구를 돌린 뒤 한 번에 합성. LLM 호출 2회 | HotpotQA 토큰 64%↓(5배 효율), 정확도 +4.4%p |
| [LangChain Plan-and-Execute 블로그](https://www.langchain.com/blog/planning-agents) | 2024 | 계획-실행 셋(Plan-and-Execute, ReWOO, LLMCompiler)을 LangGraph 로 구현 | — |
| [LangGraph Workflows and agents](https://docs.langchain.com/oss/python/langgraph/workflows-agents) | 현행 | 라우팅은 structured output(`Literal` 필드)로, 오케스트레이터-워커는 `langgraph.types.Send` + `add_conditional_edges`, 결과는 `Annotated[list, operator.add]` 리듀서로 모음 | — |
| [Anthropic Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) | 2024 | "단일 LLM 호출 + 검색 + 예시로 대개 충분". 라우팅은 범주가 뚜렷하고 분류가 정확할 때. 복잡도는 필요할 때만 | — |
| [OpenAI Agents SDK orchestration](https://openai.github.io/openai-agents-python/multi_agent/) | 현행 | **agent-as-tool**(관리자가 최종 답 소유, 하위 결과를 합침)과 **handoff**(하위가 그 턴의 나머지를 소유)를 구분. 섞어 쓸 수 있음 | — |
| [Adaptive-RAG](https://arxiv.org/abs/2403.14403) (NAACL) | 2024 | 작은 분류기가 질문 복잡도로 무검색/단일/다단계를 고름 | GPT-3.5: Adaptive F1 50.91·시간 1.46 대 다단계 50.87·3.33 대 무검색 48.56·0.71. **분류기 정확도 54.5%** |
| [CRAG](https://arxiv.org/abs/2401.15884) | 2024 | T5-large(770M) 평가기가 검색 결과 신뢰도로 Correct/Incorrect/Ambiguous → 문턱 둘 | — |
| [Self-RAG](https://arxiv.org/abs/2310.11511) (ICLR) | 2024 | 학습된 반성 토큰(Retrieve·ISREL·ISSUP·ISUSE)으로 검색 필요·지지 여부를 스스로 판정 | ISSUP 가중을 올리면 인용 정밀도↑ |
| [Sufficient Context](https://arxiv.org/abs/2411.06037) (Google, ICLR 2025) | 2024 | "이 문맥만으로 답할 수 있는가"를 정답 없이 판정 | Gemini 1.5 Pro 1-shot 93.0%, 0-shot 87.0%, FLAMe 24B 87.8%, TRUE-NLI 11B 82.6% (사람 라벨 115 건). 문맥이 부족할 때 모델은 **기권보다 환각이 많음**(Claude 가 기권이 더 잦음). 신호를 넣은 선택적 생성으로 정답률 +2~10%p |
| [When2Call 계열: To Call or Not to Call](https://arxiv.org/abs/2605.18882) | 2026 | 모델은 도구를 **과잉 호출**하는 편향. call/no-call 전체 정확도 55~70% | — |
| [LLM Agents Already Know When to Call Tools](https://arxiv.org/abs/2605.09252) | 2026 | 도구 필요 여부가 생성 전 표현에서 선형 판독 가능(AUROC 0.89~0.96), 모델이 말로 한 추론보다 정확 | 원문 미개봉, 검색 요약 기준 |

**우리에게 적용할 점**
- 지금 구조(오케스트레이터가 읽기 도구를 **네이티브 병렬 호출**)는 이미 LLMCompiler 이득의 대부분을 갖습니다. LLMCompiler 자신이 네이티브 병렬 호출 대비 이득을 **지연 1.35배, 정확도 동률**로 적었습니다. FIXED_DAG/DYNAMIC 은 "읽기 뒤 읽기"(회의록 목록 → 특정 회의 전사처럼 앞 결과가 인자가 되는) 질의가 실측으로 많을 때만 값을 합니다. 먼저 **턴당 도구 라운드 수 분포**를 세면 판단이 섭니다.
- 모델이 도구 호출 하나로 읽기 계획을 내고 코드가 DAG 로 검증하는 방식은 LLMCompiler 의 플래너 출력(도구·인자·의존)과 ReWOO 의 `#E` 자리표시자 그대로입니다. 검증 항목: 순환 없음, 의존 번호 존재, 도구 이름이 읽기 목록 안, 노드 수 상한. LangGraph 에선 `Send` 로 워커를 뿌리고 리듀서로 모읍니다.
- **섞인 호출(읽기 + 쓰기 핸드오프)을 통째로 거절하는 지금 규칙**은 OpenAI SDK 의 구분으로 풀 수 있습니다. 읽기는 도구(결과가 오케스트레이터로 돌아옴), 쓰기는 핸드오프(턴 소유권이 넘어감)라 한 응답에 둘이 오면 **읽기를 먼저 실행해 결과를 돌려주고, 쓰기 핸드오프는 다음 스텝에서 다시 내게** 하는 순서화가 자연스럽습니다. 거절보다 사용자 왕복이 적습니다(미확인: 이 순서화를 명시한 공식 문서는 못 찾음, SDK 의 역할 구분에서 끌어낸 추론).
- 근거 충분성은 Sufficient Context 가 가장 가까운 선행 연구입니다. "코드 신호 먼저, 모호할 때만 저비용 모델"은 CRAG 의 문턱 둘(확실히 충분/확실히 부족/모호)과 같은 모양입니다. 코드 신호 후보: 검색 결과 0 건, 번호표 수, 질문의 회의 지정자와 결과 회의 일치 여부.
- 곧장 답할지·도구를 부를지: 모델은 **과잉 호출** 쪽으로 기웁니다. 프롬프트 기준은 "언제 부르라"보다 **"이럴 땐 부르지 말라"(인사, 직전 턴 근거로 답할 수 있는 후속 질문, 서비스 사용법)** 를 명시하는 쪽이 이 편향에 맞습니다.

**적용하지 말 점**
- Adaptive-RAG 식 **별도 복잡도 분류기**는 들이지 않습니다. 분류기 정확도가 54.5% 였고, 이득은 대부분 다단계를 덜 돌린 시간에서 왔습니다. 우리는 오케스트레이터가 이미 도구 호출 여부를 정하므로 앞단 라우터를 따로 두면 호출만 하나 늡니다. "라우터+플래너를 첫 호출 하나로 합치기"는 곧 지금 구조입니다(미확인: 합친 방식과 분리 방식을 직접 비교한 연구는 못 찾음).
- Self-RAG·CRAG 의 **학습된** 판정기는 미세조정이 전제라 우리 규모에 안 맞습니다. 모양(문턱 둘)만 가져옵니다.
- CRAG 의 "부족하면 웹 검색"은 해당 없음. 우리는 부족하면 "근거가 없다"고 말하는 것이 맞는 행동입니다(권한 밖 노출 gate 와도 맞음).

---

## 4. 오케스트레이터 프롬프트 설계(공식 가이드)

| 출처 | 핵심 문구·권고 |
|---|---|
| [Anthropic Prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) · [Parallel tool use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/parallel-tool-use) | Claude 4 이후는 기본으로 병렬 호출, `<use_parallel_tool_calls>` 블록으로 ~100% 에 가깝게 올릴 수 있음. "의존이 없으면 병렬로, 앞 결과가 인자면 순차로. 자리표시자나 추측 인자 금지" |
| [Anthropic Reduce hallucinations](https://docs.anthropic.com/en/docs/test-and-evaluate/strengthen-guardrails/reduce-hallucinations) | "모른다고 말해도 된다"고 **명시적으로 허락**, 주어진 문서만 쓰라고 제한, 답 전에 인용할 구절을 먼저 뽑게 하기, 주장마다 인용을 달고 인용을 못 찾으면 주장을 철회하게 하기 |
| [OpenAI GPT-5 prompting guide](https://developers.openai.com/cookbook/examples/gpt-5/gpt-5_prompting_guide) | `<context_gathering>`: "충분한 맥락을 빨리, 병렬로 찾고 행동할 수 있으면 멈춰라", 조기 종료 기준(정확한 대상을 지목할 수 있을 때, 상위 결과가 ~70% 수렴할 때), "신호가 엇갈리면 한 번만 더 병렬 배치". 가장 빡빡한 변형은 "도구 호출 최대 2회". 도구 예산·추론 강도로 탐색 열의를 조절 |
| [Anthropic 다중 agent 연구 시스템](https://www.anthropic.com/engineering/multi-agent-research-system) | 노력 규모 규칙을 프롬프트에 박음: 단순 사실 확인 = agent 1·도구 3~10회, 비교 = 하위 2~4 개. 도구마다 목적이 겹치지 않는 설명 |
| 한국어 존댓말 비서 | 공식 가이드 없음. 한국어 LLM 평가에서 존댓말은 3개 화계로 줄여 평가하는 관행이 있고([HRET](https://arxiv.org/html/2503.22968v2)), 한국어 대화에서 LLM 이 과공감·과공손 경향([Too Polite to be Human](https://aclanthology.org/2025.sicon-1.6/)). 비서 프롬프트 설계 사례는 **미확인** |

**우리에게 적용할 점**
- 프롬프트 뼈대: ① 도구를 **부르지 않는** 경우 목록 ② 부를 땐 의존 없는 읽기를 한 번에 병렬로 ③ 조기 종료 기준("질문의 회의·항목을 번호표로 지목할 수 있으면 답한다") ④ 근거가 없으면 "회의록에서 찾지 못했습니다"라고 말해도 된다는 **명시적 허락** ⑤ 사실 문장마다 `[N3]` 식 번호표, 번호표를 못 달면 그 문장을 쓰지 않기. ⑤는 Anthropic 권고("인용 못 찾으면 철회")를 우리 번호표에 옮긴 것입니다.
- 판 혼합 gate 대응: 번호표에 **시점(승인 버전·회의 날짜)**을 같이 실어 "이 요약은 몇 월 며칠 기준"이라고 말하게 하는 지시가 필요합니다(출처 없음, 우리 실패 유형에서 끌어낸 것).
- 존댓말은 과공손이 알려진 경향이라 "해요체, 사과·공감 문구 최소"처럼 **화계와 금지 문구를 짧게** 적는 편이 낫습니다(근거 약함, 위 과공감 연구 하나).

**적용하지 말 점**
- GPT-5 가이드의 "정답이 아닐 수 있어도 빨리 답하라"(도구 2회 상한 변형)는 코딩 agent 용입니다. 회의 근거 질의에서 부정확한 답은 곧 허위 인용이라 그대로 옮기지 않습니다.
- "답 전에 인용 구절을 먼저 뽑게 하기"는 출력 토큰이 크게 늘어 스트리밍 첫 글자가 늦어집니다. 긴 문서 요약 같은 자리에만 씁니다.

---

## 5. 비용·지연

| 항목 | 근거 | 수치 |
|---|---|---|
| 인용을 생성 중에 다는 비용 | 출력 토큰은 표식 글자 수만큼 늘어남(`[N3]` ≈ 토큰 2~3개, 계산 추정). G-Cite 연구의 지연 차이는 CoT 인용 방식 기준이라 단순 표식과 다름 | 표식만의 토큰·지연 증가를 잰 연구는 **미확인** |
| 사후 인용 패스 | P-Cite(CEG) 지연 2.4~9.7초(데이터셋별) | 호출 하나 추가 |
| Anthropic 네이티브 인용 | `cited_text` 는 출력 토큰에 안 셈 | — |
| 에이전트·다중 agent 비용 | Anthropic: agent 는 채팅의 ~4배, 다중 agent 는 ~15배 토큰. BrowseComp 성능 분산의 80% 를 토큰 사용량이 설명 | — |
| 병렬화 | 복잡 질의 연구 시간 최대 90%↓(하위 agent 병렬 + 도구 병렬) | — |
| 저비용 충분성 판정 | Sufficient Context: 큰 모델 1-shot 93%, 24B FLAMe 87.8%, 11B NLI 82.6%. CRAG 는 770M T5 로 판정 | 우리 도메인(한국어 회의록) 수치는 **미확인** |
| 판정자 배심 | PoLL 이 GPT-4 단독보다 7배 이상 저렴 | — |

**우리에게 적용할 점**
- 충분성 판정을 저비용 모델로 돌리면 큰 모델 대비 5~10%p 정확도를 잃는다는 것이 공개 수치의 범위입니다. **모호할 때만** 부르는 계획이면 이 손실은 모호 구간에만 걸립니다. 먼저 코드 신호만으로 몇 %가 모호로 떨어지는지 세야 비용이 나옵니다.
- 인용 표식 자체의 비용은 작을 것으로 보지만 수치 근거가 없으니 **도입 전후 턴당 출력 토큰·첫 글자 지연을 같은 케이스로 잽니다.**

---

## 우리 계획에 대한 판정

| 계획 항목 | 판정 | 출처 | 한 줄 이유 |
|---|---|---|---|
| (1a) 문장별 인용 표식 `[N3]` | 지지함 | ALCE, AIS | 문장 단위 인용·채점이 가장 검증된 모양 |
| (1b) 스트림 전 표식 걷기 | 지지함(구현 사례) | ogx·opencodex PR, Anthropic `citations_delta` | 접두사 붙잡기 버퍼가 표준 해법, 상한 길이 경계 버그가 흔함 |
| (1c) 코드가 인용↔근거 대조해 "근거 없는 주장 수" | 부분 지지 | ALCE, AttributionBench | 코드로는 번호 존재·인용 누락까지만 확정. 뒷받침 여부는 모델 판정이 필요하고 F1 ~80% |
| (1d) 막지 않는 그림자 관문 | 지지함 | ALCE κ 0.5~0.7, AttributionBench | 자동 귀속 판정이 막는 관문을 맡을 만큼 정확하지 않음 |
| (2) 곧장 답할지·도구 부를지 기준을 프롬프트에 | 지지함 | OpenAI GPT-5 가이드, When2Call 계열, Anthropic | 조기 종료 기준 명시가 공식 권고, 모델은 과잉 호출 편향이라 "부르지 말 경우"가 효과적 |
| (3a) 실행 모드 셋 DIRECT·FIXED_DAG·DYNAMIC | 근거 약함 | LLMCompiler(네이티브 병렬 대비 1.35배), Anthropic Building effective agents | 네이티브 병렬 호출이 이미 이득 대부분. 의존 있는 다단 읽기 비율을 세기 전엔 이르다 |
| (3b) 도구 호출 하나로 읽기 계획 → 코드가 DAG 검증·병렬 실행 | 지지함(조건부) | LLMCompiler, ReWOO, LangGraph `Send` | 방법 자체는 검증됨. 다단 의존 읽기가 흔할 때만 값을 함 |
| (3c) 충분성 = 코드 신호 + 모호할 때만 저비용 모델 | 지지함 | Sufficient Context, CRAG | 문턱 둘 구조와 저비용 판정기 수치(82~88%)가 있음. 한국어 회의 도메인 수치는 미확인 |
| (3d) 자리별 모델·추론 강도 | 지지함(약) | OpenAI GPT-5 가이드(reasoning_effort), Anthropic(토큰이 성능 분산 80%) | 강도가 탐색 열의를 조절한다는 공식 권고, 우리 자리별 이득은 잰 적 없음 |
| (3e) 앞단 복잡도 라우터 따로 두기(계획에 암시될 경우) | 반대함 | Adaptive-RAG 분류기 54.5% | 오케스트레이터가 이미 그 결정을 함, 호출만 늘어남 |
| (현행) 읽기+쓰기 섞이면 통째 거절 | 반대함(약) | OpenAI Agents SDK 도구/핸드오프 구분 | 읽기 먼저 실행 후 쓰기를 다음 스텝으로 미루는 순서화가 가능. 공식 문서가 순서화를 직접 말하진 않음 |
| (평가) 1~5 행동 기준 등급 | 지지함 | Prometheus(0.897), Anthropic(단일 호출 점수+통과/실패) | 등급별 서술+참조 답이면 사람과 잘 맞음. Hamel 은 반대(경험칙) |
| (평가) 참/거짓 gate 둘 | 지지함 | AIS(이진), Hamel, Anthropic | 이진 판정이 작은 표본에 더 맞음 |
| (평가) 주장 단위 허위 인용 판정 | 지지함 | FActScore, RAGAS | 원자 분해 후 지지 비율이 표준 |
| (평가) 실패 주입으로 판정자 검증 | 지지함 | FBI(판정자 5종이 50%+ 놓침) | 바로 이 방법이 판정자의 맹점을 드러냄 |
| (평가) 두 계열 일치만 신뢰 | 지지함 | PoLL, Panickssery 2024 | 계열 섞기가 사람 일치를 올리고 자기 선호를 줄임. 답 쓴 계열은 판정에서 빼는 것까지 |
| (평가) 11~26 케이스로 비교 | 한계 있음 | Adding Error Bars, 부호 검정 계산 | 11 케이스는 10-1 이상이어야 p<0.05. 짝 차이 부호 검정으로만 판정하고 등급 평균 비교는 하지 않음 |
