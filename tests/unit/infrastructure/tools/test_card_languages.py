"""실제 카탈로그의 모든 카드에서 언어가 분리되는지 확인합니다."""

import asyncio
import json
import re
from typing import Any

import pytest

from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.card_texts import card_language, card_text
from heymoa.infrastructure.tools.heymoa.cards import BEFORE, NAMED, summary_of
from tests.factories.policies import RENDERING
from tests.unit.infrastructure.tools.test_approval_card_examples import EXTERNAL
from tests.unit.infrastructure.tools.test_heymoa_cards import CASES, NAMED_IDS

ENGLISH = load_policies(language=Language.EN).phrases


def _english_input(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _english_input(each) for key, each in value.items()}
    if isinstance(value, list):
        return [_english_input(each) for each in value]
    return "User input" if isinstance(value, str) and re.search("[가-힣]", value) else value


@pytest.mark.parametrize("name", [*CASES, *EXTERNAL])
def test_영어_쓰기_카드의_고정_문구가_영어입니다(name: str) -> None:
    catalog = default_catalog(RENDERING, phrases=ENGLISH)
    args, before, names = (*CASES[name], NAMED_IDS) if name in CASES else EXTERNAL[name]
    given = _english_input(
        {**args, BEFORE: before, **({NAMED: names} if names is not None else {})}
    )
    card = catalog.card_call(name, given)
    assert card is not None and not re.search("[가-힣]", json.dumps(card, ensure_ascii=False))


def test_모든_단계_카드의_영어_머리가_빠짐없이_있습니다() -> None:
    catalog = default_catalog(RENDERING, phrases=ENGLISH)
    names = catalog.model_names(catalog.bundle_names, ("linear", "github"))
    shown = {
        name: catalog.summarize_call(name, {}, ChatReferences())
        for name in names
        if catalog.shows_step(name)
    }
    assert shown and all(text and not re.search("[가-힣]", text) for text in shown.values())


def test_영어_카드를_만든_뒤에도_한국어_카드는_그대로입니다() -> None:
    ko, en = default_catalog(RENDERING), default_catalog(RENDERING, phrases=ENGLISH)
    assert [
        c.summarize_call("transcripts_search", {"queries": ["release"]}) for c in (ko, en, ko)
    ] == [
        '스크립트 검색 · "release"',
        'Search transcripts · "release"',
        '스크립트 검색 · "release"',
    ]


async def test_카드_언어는_동시_작업과_예외_뒤에_섞이지_않습니다() -> None:
    key = "code/chat/card/body"

    async def read(phrases: dict[str, str], fail: bool) -> tuple[str, str]:
        try:
            with card_language(phrases):
                await asyncio.sleep(0)
                inside = card_text(key, "본문")
                if fail:
                    raise ValueError(inside)
        except ValueError as error:
            inside = str(error)
        return inside, card_text(key, "본문")

    assert list(await asyncio.gather(read({key: "Body"}, True), read({}, False))) == [
        ("Body", "본문"),
        ("본문", "본문"),
    ]


def test_영어_카드도_사용자가_쓴_한국어_본문은_번역하지_않습니다() -> None:
    catalog = default_catalog(RENDERING, phrases=ENGLISH)
    card = catalog.card_call("github_create_issue", {"title": "사용자 제목", "body": "사용자 본문"})
    assert card == {
        "title": "Create GitHub issue",
        "fields": [],
        "target": "사용자 제목",
        "body": {"label": "Body", "text": "사용자 본문"},
    }


def test_카드_생성_문맥_밖의_일괄_승인_요약도_영어입니다() -> None:
    card = {"title": "Create tasks", "items": [{"title": "One"}, {"title": "Two"}]}
    assert summary_of(card, phrases=ENGLISH) == "Create tasks · 2 items"
