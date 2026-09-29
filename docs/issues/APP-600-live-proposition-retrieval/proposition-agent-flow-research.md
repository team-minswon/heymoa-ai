# APP-600 명제 정의·Agent flow 근거 대조

이 문서는 명제 종류를 외부 분류 체계에서 그대로 가져오는 문서가 아니다. 일반 명제, 회의의
대화 행위, HeyMoa가 장기 원장에 보존할 제품 명제를 구분하고 prompt·schema·validator의 책임을
고정한다. 아래 외부 자료와 Personal Note는 설계 근거이며, 최종 제품 계약의 정본은 APP-600
spec과 코드의 명제 정의 레지스트리다.

## 확인한 자료

| 자료 | 확인한 사실 | APP-600에 적용하는 경계 |
|---|---|---|
| [Stanford Encyclopedia of Philosophy: Propositions](https://plato.stanford.edu/entries/propositions/) | 명제는 발화 행위나 문장 token이 아니라 여러 사람이 공유하고 참·거짓의 대상이 되는 내용이다. | 발화의 표면형과 보존할 의미 내용을 분리한다. 다만 이 일반 정의만으로 제품 원장 admission을 결정하지 않는다. |
| [ISO 24617-2:2020](https://www.iso.org/standard/76443.html) | 대화를 의미 단위로 나누고, 한 단위의 의사소통 기능·qualifier·다른 행위와의 관계를 구분한다. 한 발화가 여러 차원의 기능을 가질 수 있다. | 문장 하나를 명제 하나로 가정하지 않는다. `TranscriptCluster`와 `DraftQualifier`는 비영속 분석 단위이고 원장 명제와 동일하지 않다. |
| [AMI dialogue-act annotation](https://groups.inf.ed.ac.uk/ami/corpus/annotation.shtml) | 정보 교환, 가능한 행동, 앞 논의에 대한 반응, 사회적 행위와 비의도적 발화를 분리한다. 회의 요약도 `DECISIONS`, `PROBLEMS/ISSUES`, `ACTIONS`를 별도 산출물로 둔다. | 질문·제안·맞장구·회의 진행을 문장 모양만으로 명제화하지 않는다. 결정·이슈·Action Item을 상호 대체 종류로 쓰지 않는다. |
| [AMI dialogue-act coding manual](https://groups.inf.ed.ac.uk/ami/corpus/Guidelines/dialogue_acts_manual_1.0.pdf) | 질문처럼 보이는 제안 등 문장 형식과 화자의 실제 기능이 다를 수 있다. 의미 단위 경계 판정이 별도 작업이다. | 물음표나 종결어미로 `QUESTION`, `ISSUE`, `ACTION_ITEM`을 정하지 않는다. 제안→수락처럼 여러 발화를 함께 봐야 하는 사건은 군집화한 뒤 판정한다. |
| [AMI decision-discussion guideline](https://groups.inf.ed.ac.uk/ami/corpus/Guidelines/decision_annotation-boundary-v1.4.pdf) | 하나의 결정은 결정 요약과 이를 지지하거나 반영하는 여러 dialogue act에 연결된다. | 결정은 단일 선언문이 아니라 제안·수락·조건·정정 근거가 완결된 cluster에서 생성될 수 있다. 모든 관련 발화를 같은 역할로 취급하지 않는다. |
| [Twente Argument Schema](https://groups.inf.ed.ac.uk/ami/corpus/Guidelines/TAS-annotation-manual.pdf) | 제기된 issue와 취한 position을 구분하고, 동의·반대뿐 아니라 재진술·특수화·일반화 관계를 표현한다. | 안건·질의와 그에 대한 주장·채택을 분리한다. 표면 중복만으로 같은 명제라 하지 않고 의미 operand와 전이 관계를 검증한다. |
| [AIMU: Actionable Items for Meeting Understanding](https://aclanthology.org/L16-1117/) | Actionable item은 관련 발화뿐 아니라 action argument를 함께 annotation하며 문맥을 고려한다. | `ACTION_ITEM`에는 실제 commitment/accepted assignment와 담당 주체·행동·대상이 필요하다. 단순 필요·요청은 제외한다. |
| [OpenAI model prompting guidance](https://developers.openai.com/api/docs/guides/latest-model?model=gpt-5.5) | outcome·성공 조건·중단 조건을 명확히 하고, 출력 schema 설명은 Structured Outputs에 맡기며, cache를 위해 정적 내용을 앞에 두고 동적 입력을 뒤에 둔다. | prompt는 제품 목적과 판정 경계만 설명한다. 필드·enum·cardinality는 schema가 소유한다. compile된 고정 system prompt 뒤에 cycle별 입력을 별도 Human message로 둔다. |
| [OpenAI Responses structured output reference](https://developers.openai.com/api/reference/cli/resources/beta/subresources/responses) | JSON schema structured output은 모델 출력 형식을 API 수준에서 제한한다. | prompt의 의미 지시와 schema의 문법 제한을 중복하지 않고, application validator가 교차 레코드·원장 불변식을 판정한다. |

## Personal Note 대조

- [9월 1일 회의록](https://app.notion.com/p/3cedba491af080c88ba3d68703381ea0)은 안건·질의를
  `논의중`, 결정·Action Item을 `결론`, Insight·보고를 `참고`로 나눴다. 이 구분은 안건과
  질의 행위 자체를 새 원장 명제로 만들지 않는 근거다.
- [현재 MVP](https://app.notion.com/p/654dba491af082348f7d0125d7fc24be)는 Action Item을 주요
  산출물로 두고 외부 작업은 사용자 확인 전 draft로 제안한다. 모델 후보와 승인된 원장 상태를
  같은 것으로 취급하지 않는다.
- [강성재 멘토링 기록](https://app.notion.com/p/3b7dba491af0808eaf61d131fe38f075)은 회의 간 결정 근거와
  미이행 Action Item을 연결하는 것을 제품 차별점으로 정한다. 프로젝트 연속성에 쓰이지 않는
  대화 사건을 모두 저장하는 것은 이 목적과 맞지 않는다.
- [9월 11일 회의록](https://app.notion.com/p/3d8dba491af080deb891f17461ea101f)은 실시간 명제 처리와
  지연·token 계측을 함께 제시한다. 논리 단계를 나눈다는 이유로 모델 왕복을 늘리지 않고 한 호출
  안의 중간 구조로 관측한다.

Notion 자료는 현재 `unverified` 상태의 팀 기록이다. 단독 정본으로 사용하지 않고 동결 spec 및
코드 계약과 일치하는 제품 의도만 보조 근거로 사용한다.

## 책임 분리

| 책임 | 소유자 | 실패 시 처리 |
|---|---|---|
| 일반 의미와 HeyMoa 제품 admission, 다섯 종류의 필수 의미·제외 경계 | domain/application 정의 레지스트리 | 후보를 `REJECT` 또는 `ABSTAIN`하고 원장을 바꾸지 않는다. |
| 결과 목표, 판정 순서, 의미 단위·군집화·중단 규칙 | compiled system prompt | prompt hash가 승인 bundle과 다르면 실행하지 않는다. |
| 필드, enum, nullable, 배열 상한 | provider Structured Output schema | 항목 단위 schema 오류로 격리한다. |
| citation, target revision, action group 원자성, 의미 수렴 | application compiler/validator | 실패한 action group만 버리고 남은 payload 전체를 apply 전에 검증한다. |
| 실제 server snapshot·apply·retry | 기존 live dispatch | APP-600에서 새 wire 의미를 만들지 않는다. |

## 확정할 flow

1. `WINDOW`와 `BATCH_LINES`를 문장 단위가 아니라 의사소통 기능과 의미 경계로 나눈다.
2. 같은 제안·수락·조건·정정·철회 사건만 cluster로 묶고 주제 유사성만으로 합치지 않는다.
3. 각 독립 의미 단위에 다섯 admission gate를 적용한다.
4. 모든 단위에 `ACCEPT`·`ABSTAIN`·`REJECT`와 사유를 기록하되, 명제 내용과 종류는
   `ACCEPT`에만 둔다.
5. `ACCEPT` draft만 shortlist와 대조해 `SemanticTransition`을 만든다.
6. application compiler가 근거·revision·group 완결성을 검증한 뒤 기존 `Change[]`로 바꾼다.

`ABSTAIN`과 `REJECT`도 진단 가능한 draft record는 남긴다. 이 둘에 transition을 만들지 않는다는
뜻이지 판정 자체를 출력에서 누락한다는 뜻이 아니다.

## Hypothesis와 한계

- **H-P1:** 문장 형식보다 대화 기능을 먼저 판정하면 질문처럼 표현된 제안과 단순 정보 요청의
  거짓 `ISSUE`·`ACTION_ITEM` 생성이 줄어든다.
- **H-P2:** 제안→수락·요청→수락·주장→정정을 cluster로 묶으면 단일 발화 판정보다 결정과
  Action Item의 precision을 유지하면서 recall이 개선된다.
- **H-P3:** 명제 정의, Agent flow, schema를 분리하면 prompt token과 schema 중복은 줄지만,
  모델이 내부 필드 의미를 충분히 추론하지 못할 수 있다. smoke 전에 schema terminology가 실제
  모델 출력과 맞는지 synthetic·deidentified replay로 검증한다.
- 외부 자료 대부분은 영어 다자 회의다. 한국어의 생략 주어, 조사, 간접 동의, 늦은 정정에 대한
  직접 근거가 아니므로 한국어 strata와 사람 판정을 별도로 유지한다.
- AMI의 많은 회의는 scenario 기반이다. HeyMoa 실제 회의의 도메인 분포와 독립성을 대표하지
  않으며 dataset 규모나 검정력을 이 자료에서 가져오지 않는다.
