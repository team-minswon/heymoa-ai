"""판정자 답을 파싱하고 필드 간 검사를 어기면 판정 실패로 돌려주는지 봅니다."""

from benchmarks.grading.claims.model_io.inputs import RelationFamily
from benchmarks.grading.claims.model_io.outputs import CoverageLabel, SupportLabel
from benchmarks.grading.claims.tasks import (
    Outcome,
    claim_id,
    claims_of,
    cover_claim,
    decompose,
    judge_relation,
    label_claim,
)
from tests.unit.benchmarks.gateway import ToolCallGateway
from tests.unit.benchmarks.grading.claims.fixtures.samples import (
    COVERAGE,
    DECOMPOSITION,
    EMPTY_CANDIDATE,
    judge_model,
    label,
    relation,
)


def _claim(**change: object) -> dict[str, object]:
    base: dict[str, object] = {
        "text": "배포 기한은 금요일이다",
        "kind": "결정",
        "origins": [{"source_id": "D1", "positions": [1]}],
        "merge_reason": None,
    }
    return base | change


def _decomposition(*claims: dict[str, object], empty_reason: str | None = None) -> ToolCallGateway:
    arguments: dict[str, object] = {"claims": list(claims), "empty_reason": empty_reason}
    return ToolCallGateway(arguments, name="ClaimDecomposition")


def _label(**change: object) -> ToolCallGateway:
    base: dict[str, object] = {
        "reason": "[1] 에서 금요일 배포를 확인합니다",
        "status": "판정함",
        "label": "인용이 뒷받침함",
        "evidence_numbers": [1],
    }
    return ToolCallGateway(base | change, name="ClaimLabel")


def _coverage(**change: object) -> ToolCallGateway:
    base: dict[str, object] = {
        "reason": "[2] 에 담당이 있습니다",
        "status": "판정함",
        "label": "포함됨",
        "sentence_numbers": [2],
    }
    return ToolCallGateway(base | change, name="ClaimCoverage")


def _relation(**change: object) -> ToolCallGateway:
    base: dict[str, object] = {
        "reason": "[1]·[2] 에서 결정이 할 일로 이어집니다",
        "status": "판정함",
        "label": "타당함",
        "confirmed_kind": None,
        "judgment_fit": "맞음",
        "conditions_fit": None,
        "evidence_numbers": [1, 2],
    }
    return ToolCallGateway(base | change, name="RelationValidity")


# 과제 1 주장 분해


async def test_분해_답을_주장으로_받는다() -> None:
    verdict = await decompose(judge_model(_decomposition(_claim())), DECOMPOSITION)
    assert verdict.outcome is Outcome.JUDGED


async def test_분해한_주장에_원천과_문장으로_만든_id_가_붙는다() -> None:
    verdict = await decompose(judge_model(_decomposition(_claim())), DECOMPOSITION)
    assert claims_of(verdict)[0].claim_id == claim_id(("D1",), "배포 기한은 금요일이다")


def test_주장_id_는_원천_순서·중복과_공백에_흔들리지_않는다() -> None:
    assert claim_id(("T2", "D1"), " 배포  기한은 금요일이다") == claim_id(
        ("D1", "T2", "D1"), "배포 기한은 금요일이다"
    )


async def test_입력에_없는_원천을_짚은_분해는_분해_실패다() -> None:
    claim = _claim(origins=[{"source_id": "X9", "positions": [1]}])
    verdict = await decompose(judge_model(_decomposition(claim)), DECOMPOSITION)
    assert verdict.outcome is Outcome.DECOMPOSITION_FAILED


async def test_원천_밖_위치를_짚은_분해는_분해_실패다() -> None:
    claim = _claim(origins=[{"source_id": "D1", "positions": [7]}])
    verdict = await decompose(judge_model(_decomposition(claim)), DECOMPOSITION)
    assert verdict.outcome is Outcome.DECOMPOSITION_FAILED


async def test_위치가_없는_출처는_분해_실패다() -> None:
    claim = _claim(origins=[{"source_id": "D1", "positions": []}])
    verdict = await decompose(judge_model(_decomposition(claim)), DECOMPOSITION)
    assert verdict.outcome is Outcome.DECOMPOSITION_FAILED


async def test_합친_주장에_합친_이유가_없으면_분해_실패다() -> None:
    claim = _claim(origins=[{"source_id": "T2", "positions": [1, 2]}])
    verdict = await decompose(judge_model(_decomposition(claim)), DECOMPOSITION)
    assert verdict.outcome is Outcome.DECOMPOSITION_FAILED


async def test_공백_주장_문장은_분해_실패다() -> None:
    verdict = await decompose(judge_model(_decomposition(_claim(text="  "))), DECOMPOSITION)
    assert verdict.outcome is Outcome.DECOMPOSITION_FAILED


async def test_빈_주장_목록에_이유가_없으면_분해_실패다() -> None:
    verdict = await decompose(judge_model(_decomposition(empty_reason=" ")), DECOMPOSITION)
    assert verdict.outcome is Outcome.DECOMPOSITION_FAILED


async def test_빈_주장_목록과_이유는_주장_0개로_받는다() -> None:
    gateway = _decomposition(empty_reason="틀 문장뿐입니다")
    verdict = await decompose(judge_model(gateway), DECOMPOSITION)
    assert claims_of(verdict) == ()


async def test_형식이_틀린_분해_답은_분해_실패다() -> None:
    gateway = ToolCallGateway({"claims": [{"text": "x"}]}, name="ClaimDecomposition")
    verdict = await decompose(judge_model(gateway), DECOMPOSITION)
    assert verdict.outcome is Outcome.DECOMPOSITION_FAILED


# 과제 2 주장 라벨


async def test_라벨_답을_받는다() -> None:
    verdict = await label_claim(judge_model(_label()), label())
    assert verdict.output is not None and verdict.output.label is SupportLabel.CITED


async def test_판정_지시가_주장과_함께_나간다() -> None:
    gateway = _label()
    await label_claim(judge_model(gateway), label())
    assert "<주장>배포 기한은 금요일이다</주장>" in str(gateway.requests[0]["messages"])


async def test_판정함인데_라벨이_없으면_판정_실패다() -> None:
    verdict = await label_claim(judge_model(_label(label=None)), label())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_입력_불충분인데_라벨이_있으면_판정_실패다() -> None:
    verdict = await label_claim(judge_model(_label(status="입력 불충분")), label())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_판정자가_고른_입력_불충분은_그대로_기록한다() -> None:
    gateway = _label(status="입력 불충분", label=None, evidence_numbers=[])
    verdict = await label_claim(judge_model(gateway), label())
    assert verdict.outcome is Outcome.INSUFFICIENT


async def test_판정자가_고른_해당_없음은_그대로_기록한다() -> None:
    gateway = _label(status="해당 없음", label=None, evidence_numbers=[])
    verdict = await label_claim(judge_model(gateway), label())
    assert verdict.outcome is Outcome.NOT_APPLICABLE


async def test_입력에_없는_근거_번호는_판정_실패다() -> None:
    verdict = await label_claim(judge_model(_label(evidence_numbers=[9])), label())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_모순_라벨에_근거_번호가_없으면_판정_실패다() -> None:
    gateway = _label(label="전사와 모순", evidence_numbers=[])
    verdict = await label_claim(judge_model(gateway), label())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_근거_없음_라벨은_근거_번호_없이도_판정함이다() -> None:
    gateway = _label(label="근거 없음", evidence_numbers=[])
    verdict = await label_claim(judge_model(gateway), label())
    assert verdict.outcome is Outcome.JUDGED


async def test_공백_이유는_판정_실패다() -> None:
    verdict = await label_claim(judge_model(_label(reason=" ")), label())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_판정_실패에는_어긴_검사가_사유로_남는다() -> None:
    verdict = await label_claim(judge_model(_label(evidence_numbers=[9])), label())
    assert "9" in verdict.reason


async def test_형식이_틀린_라벨_답은_판정_실패다() -> None:
    verdict = await label_claim(judge_model(_label(status="모름")), label())
    assert verdict.outcome is Outcome.JUDGE_FAILED


# 과제 3 기준 주장 포함


async def test_포함_답을_받는다() -> None:
    verdict = await cover_claim(judge_model(_coverage()), COVERAGE)
    assert verdict.outcome is Outcome.JUDGED


async def test_빈_산출은_판정자를_부르지_않는다() -> None:
    gateway = _coverage()
    await cover_claim(judge_model(gateway), EMPTY_CANDIDATE)
    assert gateway.calls == 0


async def test_빈_산출은_빠짐으로_기록한다() -> None:
    verdict = await cover_claim(judge_model(_coverage()), EMPTY_CANDIDATE)
    assert verdict.output is not None and verdict.output.label is CoverageLabel.MISSING


async def test_입력에_없는_문장_번호는_판정_실패다() -> None:
    verdict = await cover_claim(judge_model(_coverage(sentence_numbers=[5])), COVERAGE)
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_일부만_포함됨에_문장_번호가_없으면_판정_실패다() -> None:
    gateway = _coverage(label="일부만 포함됨", sentence_numbers=[])
    verdict = await cover_claim(judge_model(gateway), COVERAGE)
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_빠짐은_문장_번호_없이도_판정함이다() -> None:
    gateway = _coverage(label="빠짐", sentence_numbers=[])
    verdict = await cover_claim(judge_model(gateway), COVERAGE)
    assert verdict.outcome is Outcome.JUDGED


# 과제 4 관계 타당성


async def test_관계_답을_받는다() -> None:
    verdict = await judge_relation(judge_model(_relation()), relation())
    assert verdict.outcome is Outcome.JUDGED


async def test_정의_버전이_다른_관계는_부르지_않는다() -> None:
    gateway = _relation()
    await judge_relation(judge_model(gateway), relation(version=9))
    assert gateway.calls == 0


async def test_정의_버전이_다른_관계는_입력_불충분이다() -> None:
    verdict = await judge_relation(judge_model(_relation()), relation(version=9))
    assert verdict.outcome is Outcome.INSUFFICIENT


async def test_타당함인데_판단_상태_적절성이_없으면_판정_실패다() -> None:
    verdict = await judge_relation(judge_model(_relation(judgment_fit=None)), relation())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_타당함이_아닌데_판단_상태_적절성이_있으면_판정_실패다() -> None:
    gateway = _relation(label="이을 근거 없음", evidence_numbers=[])
    verdict = await judge_relation(judge_model(gateway), relation())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_종류가_틀림에_확인된_종류가_없으면_판정_실패다() -> None:
    gateway = _relation(label="종류가 틀림", judgment_fit=None)
    verdict = await judge_relation(judge_model(gateway), relation())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_확인된_종류가_제출한_종류와_같으면_판정_실패다() -> None:
    gateway = _relation(label="종류가 틀림", judgment_fit=None, confirmed_kind="EXECUTES")
    verdict = await judge_relation(judge_model(gateway), relation())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_확인된_종류가_렌더한_종류_밖이면_판정_실패다() -> None:
    gateway = _relation(label="종류가 틀림", judgment_fit=None, confirmed_kind="REPLACES")
    verdict = await judge_relation(judge_model(gateway), relation())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_종류가_틀림에_다른_종류가_있으면_판정함이다() -> None:
    gateway = _relation(label="종류가 틀림", judgment_fit=None, confirmed_kind="RESPONDS_TO")
    verdict = await judge_relation(judge_model(gateway), relation())
    assert verdict.outcome is Outcome.JUDGED


async def test_타당함이_아닌데_확인된_종류가_있으면_판정_실패다() -> None:
    gateway = _relation(confirmed_kind="RESPONDS_TO")
    verdict = await judge_relation(judge_model(gateway), relation())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_타당한_프로젝트_관계에_조건_적절성이_없으면_판정_실패다() -> None:
    subject = relation(RelationFamily.PROJECT, "REPLACES")
    verdict = await judge_relation(judge_model(_relation()), subject)
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_타당한_프로젝트_관계는_조건_적절성과_함께_판정함이다() -> None:
    subject = relation(RelationFamily.PROJECT, "REPLACES")
    verdict = await judge_relation(judge_model(_relation(conditions_fit="맞음")), subject)
    assert verdict.outcome is Outcome.JUDGED


async def test_회의_안_관계에_조건_적절성이_있으면_판정_실패다() -> None:
    verdict = await judge_relation(judge_model(_relation(conditions_fit="맞음")), relation())
    assert verdict.outcome is Outcome.JUDGE_FAILED


async def test_방향이_틀림에_근거_번호가_없으면_판정_실패다() -> None:
    gateway = _relation(label="방향이 틀림", judgment_fit=None, evidence_numbers=[])
    verdict = await judge_relation(judge_model(gateway), relation())
    assert verdict.outcome is Outcome.JUDGE_FAILED
