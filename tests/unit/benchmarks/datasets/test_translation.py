"""번역 셋 도구를 가짜 번역기·의미 대조로 돌려 봅니다. 구독 호출은 하지 않습니다."""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from benchmarks.datasets.fingerprint import content_sha_of
from benchmarks.datasets.translation.case import (
    TranslationPrompts,
    TranslationStatus,
    translate_case,
)
from benchmarks.datasets.translation.dataset import (
    TranslationRelease,
    admit_reviewed,
    translate_dataset,
)
from benchmarks.datasets.translation.leaves import korean_leaves
from benchmarks.grading.models.families import Family

PROMPTS = TranslationPrompts("translate", "meaning")
DOCUMENT = {
    "case": {
        "session_id": "s1",
        "utterances": [
            {"sequence": 1, "speaker": "진행자", "text": "금요일에 배포합니다."},
            {"sequence": 2, "speaker": "지호", "text": "완료율은 64%입니다."},
        ],
    },
    "expect": {
        "coverage": ["결제 승인"],
        "events": [{"kind": "DECISION", "must_mention": ["금요일"]}],
    },
}
ENGLISH = {
    "진행자": "Moderator",
    "금요일에 배포합니다.": "We ship on Friday.",
    "지호": "Jiho",
    "완료율은 64%입니다.": "The completion rate is 64%.",
    "금요일": "Friday",
}


class FakeFamilies:
    """번역은 표대로, 의미 대조는 정해 둔 횟수만큼 지적합니다."""

    def __init__(self, table: dict[str, str], meaning_failures: int = 0) -> None:
        self.table = table
        self.meaning_failures = meaning_failures
        self.translations = 0

    async def ask(self, family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        if system == "translate":
            self.translations += 1
            items = [line.split(" ", 2) for line in human.split("\n\n")[0].splitlines()[1:]]
            return {"translations": [{"id": i, "text": self.table.get(t, t)} for i, _, t in items]}
        if self.meaning_failures:
            self.meaning_failures -= 1
            return {"problems": [{"id": "T1", "kind": "name", "note": "the label changed"}]}
        return {"problems": []}


def test_번역할_칸은_한글이_든_문자열이고_분류_꼬리표는_뺀다() -> None:
    assert [leaf.field for leaf in korean_leaves(DOCUMENT)] == [
        "case.utterances.speaker",
        "case.utterances.text",
        "case.utterances.speaker",
        "case.utterances.text",
        "expect.events.must_mention",
    ]


async def test_번역은_한글_칸만_바꾸고_나머지는_원본_그대로다() -> None:
    result = await translate_case(FakeFamilies(ENGLISH).ask, PROMPTS, DOCUMENT)

    assert result.document == {
        "case": {
            "session_id": "s1",
            "utterances": [
                {"sequence": 1, "speaker": "Moderator", "text": "We ship on Friday."},
                {"sequence": 2, "speaker": "Jiho", "text": "The completion rate is 64%."},
            ],
        },
        "expect": {
            "coverage": ["결제 승인"],
            "events": [{"kind": "DECISION", "must_mention": ["Friday"]}],
        },
    }


async def test_한글이_남은_번역은_다시_번역하고_끝내_남으면_실패다() -> None:
    fake = FakeFamilies({})

    result = await translate_case(fake.ask, PROMPTS, DOCUMENT)

    assert (result.status, fake.translations) == (TranslationStatus.FAILED, 2)


async def test_기대_문구가_영어_전사에_두_번_없으면_사람_검토로_넘긴다() -> None:
    table = ENGLISH | {"금요일": "Fri."}
    fake = FakeFamilies(table)

    result = await translate_case(fake.ask, PROMPTS, DOCUMENT)

    assert result.status is TranslationStatus.REVIEW


async def test_의미_대조에_한_번_걸리면_다시_번역해_통과할_수_있다() -> None:
    result = await translate_case(FakeFamilies(ENGLISH, meaning_failures=1).ask, PROMPTS, DOCUMENT)

    assert result.status is TranslationStatus.DONE


async def test_의미_대조에_두_번_걸리면_사람_검토로_넘긴다() -> None:
    result = await translate_case(FakeFamilies(ENGLISH, meaning_failures=2).ask, PROMPTS, DOCUMENT)

    assert result.status is TranslationStatus.REVIEW


async def test_한국어_전사에_없던_기대_문구는_영어_전사에_없어도_지적하지_않는다() -> None:
    """전사를 바꿔 말한 기대 문구는 번역 뒤에도 바꿔 말한 채로 둡니다."""
    paraphrased = {**DOCUMENT, "expect": {"events": [{"must_mention": ["출시"]}]}}

    result = await translate_case(
        FakeFamilies(ENGLISH | {"출시": "launch"}).ask, PROMPTS, paraphrased
    )

    assert result.status is TranslationStatus.DONE


def _dataset(root: Path) -> Path:
    samples = root / "samples" / "tiny-ko-1"
    (samples / "expect").mkdir(parents=True)
    (samples / "s1.json").write_text(json.dumps(DOCUMENT["case"], ensure_ascii=False), "utf-8")
    (samples / "expect" / "s1.json").write_text(
        json.dumps(DOCUMENT["expect"], ensure_ascii=False), "utf-8"
    )
    (root / "index" / "tiny-ko-1").mkdir(parents=True)
    (root / "index" / "tiny-ko-1" / "session.jsonl").write_text(
        json.dumps({"session_id": "s1", "content_sha": "old"}) + "\n", "utf-8"
    )
    (root / "cards").mkdir()
    (root / "cards" / "tiny-ko-1.yaml").write_text(
        "name: tiny-ko-1\nunit: session\nsize: 1\nvisibility: full\naccess: public\n"
        "redistributable: true\nfetch: x\nformat: json\ntier: bronze\nlicense: x\nsource: x\n"
        "collected_by: x\n",
        "utf-8",
    )
    return root


async def test_번역_셋을_새_이름으로_쓰고_원본은_고치지_않는다(tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    before = (root / "samples" / "tiny-ko-1" / "s1.json").read_bytes()

    await translate_dataset(
        FakeFamilies(ENGLISH).ask,
        PROMPTS,
        root,
        "tiny-ko-1",
        "tiny-en-1",
        TranslationRelease("tr-v1", ""),
        lambda _name, _result: None,
    )

    assert (root / "samples" / "tiny-ko-1" / "s1.json").read_bytes() == before


async def test_사람_검토로_넘긴_케이스는_셋에_넣지_않는다(tmp_path: Path) -> None:
    root = _dataset(tmp_path)

    await translate_dataset(
        FakeFamilies(ENGLISH, meaning_failures=2).ask,
        PROMPTS,
        root,
        "tiny-ko-1",
        "tiny-en-1",
        TranslationRelease("tr-v1", ""),
        lambda _name, _result: None,
    )

    assert (root / "translation-review" / "tiny-en-1" / "s1.json").is_file() and not (
        root / "cards" / "tiny-en-1.yaml"
    ).exists()


async def test_검토해_고친_케이스를_들이면_색인과_카드_크기가_따라온다(tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    await translate_dataset(
        FakeFamilies(ENGLISH, meaning_failures=2).ask,
        PROMPTS,
        root,
        "tiny-ko-1",
        "tiny-en-1",
        TranslationRelease("tr-v1", ""),
        lambda _name, _result: None,
    )
    (root / "samples" / "tiny-en-1").mkdir(parents=True)
    (root / "samples" / "tiny-en-1" / "s0.json").write_text("{}", "utf-8")
    (root / "index" / "tiny-en-1").mkdir(parents=True)
    (root / "cards" / "tiny-en-1.yaml").write_text(
        (root / "cards" / "tiny-ko-1.yaml").read_text("utf-8").replace("tiny-ko-1", "tiny-en-1")
        + "description: '- cases: 0 / 1'\n",
        "utf-8",
    )
    (root / "index" / "tiny-ko-1" / "session.jsonl").write_text(
        "".join(json.dumps({"session_id": s, "content_sha": "old"}) + "\n" for s in ("s0", "s1")),
        "utf-8",
    )

    size = admit_reviewed(root, "tiny-ko-1", "tiny-en-1", root / "translation-review" / "tiny-en-1")

    rows = [
        json.loads(line)
        for line in (root / "index" / "tiny-en-1" / "session.jsonl").read_text("utf-8").splitlines()
    ]
    card = yaml.safe_load((root / "cards" / "tiny-en-1.yaml").read_text("utf-8"))
    assert (size, card["size"], card["description"], rows[1]["content_sha"]) == (
        2,
        2,
        "- cases: 2 / 1",
        content_sha_of(root / "samples" / "tiny-en-1" / "s1.json"),
    )


async def test_한글_칸이_없는_케이스는_번역기를_부르지_않고_그대로_둔다() -> None:
    fake = FakeFamilies(ENGLISH)
    document = {"case": {"session_id": "s1", "utterances": []}, "expect": None}

    result = await translate_case(fake.ask, PROMPTS, document)

    assert (result.status, fake.translations) == (TranslationStatus.DONE, 0)


async def test_같은_이름의_번역_셋이_있으면_덮어쓰지_않는다(tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    (root / "samples" / "tiny-en-1").mkdir()

    with pytest.raises(FileExistsError):
        await translate_dataset(
            FakeFamilies(ENGLISH).ask,
            PROMPTS,
            root,
            "tiny-ko-1",
            "tiny-en-1",
            TranslationRelease("tr-v1", ""),
            lambda _name, _result: None,
        )


async def test_샘플이_없는_원천은_거절한다(tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    for path in (root / "samples" / "tiny-ko-1").glob("*.json"):
        path.unlink()

    with pytest.raises(FileNotFoundError):
        await translate_dataset(
            FakeFamilies(ENGLISH).ask,
            PROMPTS,
            root,
            "tiny-ko-1",
            "tiny-en-1",
            TranslationRelease("tr-v1", ""),
            lambda _name, _result: None,
        )


async def test_본문이_깨진_케이스는_그_케이스만_실패한다(tmp_path: Path) -> None:
    root = _dataset(tmp_path)
    (root / "samples" / "tiny-ko-1" / "s2.json").write_text("{", "utf-8")

    counts = await translate_dataset(
        FakeFamilies(ENGLISH).ask,
        PROMPTS,
        root,
        "tiny-ko-1",
        "tiny-en-1",
        TranslationRelease("tr-v1", ""),
        lambda _name, _result: None,
    )

    assert (counts[TranslationStatus.DONE], counts[TranslationStatus.FAILED]) == (1, 1)


CHAT = {
    "case": {
        "name": "러너 예산",
        "note_bodies": {
            "N1": {"transcript": ["지원: 러너 예산은 미정입니다.", "민형: 두 대로 시작합니다."]}
        },
        "search_hits": [
            {"noteId": "N1", "text": "지원: 러너 예산은 미정입니다.\n민형: 두 대로 시작합니다."}
        ],
        "turns": [
            {
                "user": "러너 예산을 알려 주세요.",
                "expect": {"must_mention": [["미정", "정해지지"]], "must_not_match": [r"\d+\s*원"]},
            }
        ],
    },
    "expect": None,
}
CHAT_ENGLISH = {
    "러너 예산": "Runner budget",
    "지원: 러너 예산은 미정입니다.": "Jiwon: The runner budget is undecided.",
    "민형: 두 대로 시작합니다.": "Minhyung: We start with two.",
    "러너 예산을 알려 주세요.": "What is the runner budget?",
    "미정": "undecided",
    "정해지지": "not set",
    r"\d+\s*원": r"\d+\s*(?:won|KRW)",
}


class CountingFamilies(FakeFamilies):
    """번역기에 실린 줄을 모두 남깁니다."""

    def __init__(self, table: dict[str, str]) -> None:
        super().__init__(table)
        self.items: list[str] = []

    async def ask(self, family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        if system == "translate":
            self.items += [line.split(" ", 2)[2] for line in human.splitlines()[1:] if line]
        return await super().ask(family, system, human, schema)


async def test_검색_결과와_전사의_같은_줄은_한_번만_옮겨_같은_번역을_받는다() -> None:
    fake = CountingFamilies(CHAT_ENGLISH)

    result = await translate_case(fake.ask, PROMPTS, CHAT)

    assert result.document is not None and result.document["case"]["search_hits"][0]["text"] == (
        "Jiwon: The runner budget is undecided.\nMinhyung: We start with two."
    )
    assert fake.items.count("지원: 러너 예산은 미정입니다.") == 1


async def test_기대_문구_묶음은_하나만_영어_근거에_있으면_된다() -> None:
    result = await translate_case(FakeFamilies(CHAT_ENGLISH).ask, PROMPTS, CHAT)

    assert result.status is TranslationStatus.DONE


async def test_읽히지_않는_금지_정규식은_다시_번역하고_끝내_깨지면_실패다() -> None:
    fake = FakeFamilies(CHAT_ENGLISH | {r"\d+\s*원": r"\d+\s*(won"})

    result = await translate_case(fake.ask, PROMPTS, CHAT)

    assert (result.status, fake.translations) == (TranslationStatus.FAILED, 2)


async def test_긴_케이스는_묶음으로_나눠_부르고_다시_부를_때는_걸린_묶음만_부른다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("benchmarks.datasets.translation.case._CHUNK_CHARS", 20)
    fake = FakeFamilies(CHAT_ENGLISH | {"러너 예산을 알려 주세요.": "What is 러너 budget?"})

    result = await translate_case(fake.ask, PROMPTS, CHAT)

    # 묶음 다섯을 한 번씩, 한글이 남은 질문 묶음만 한 번 더 부릅니다.
    assert (result.status, fake.translations) == (TranslationStatus.FAILED, 6)


class FlakyFamilies(FakeFamilies):
    """질문 줄을 처음 한 번만 한글이 남게 옮기고, 의미 대조에 실린 줄을 남깁니다."""

    def __init__(self, table: dict[str, str]) -> None:
        super().__init__(table)
        self.flaked = False
        self.checked: list[str] = []

    async def ask(self, family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        if system == "meaning":
            self.checked += [
                line.split(" KO: ")[1].split(" || ")[0] for line in human.splitlines()[1:]
            ]
        got = await super().ask(family, system, human, schema)
        if system == "translate" and "러너 예산을 알려 주세요." in human and not self.flaked:
            self.flaked = True
            return {"translations": [{**item, "text": "러너?"} for item in got["translations"]]}
        return got


async def test_한_묶음만_다시_옮겨도_다른_묶음의_의미_대조를_빠뜨리지_않는다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("benchmarks.datasets.translation.case._CHUNK_CHARS", 20)
    fake = FlakyFamilies(CHAT_ENGLISH)

    result = await translate_case(fake.ask, PROMPTS, CHAT)

    assert result.status is TranslationStatus.DONE
    assert "지원: 러너 예산은 미정입니다." in fake.checked
