"""The offline reading test measures what it says it measures."""
from __future__ import annotations

import asyncio
import json

import pytest

from app.genie import shadow
from app.genie.intent_frame import CartOperation, IntentFrame
from app.genie.model_config import ModelConfig
from evals import shadow_run

CASES = {c["id"]: c for c in json.loads(shadow_run.CASES.read_text(encoding="utf-8"))["cases"]}


def test_the_labels_are_usable():
    assert len(CASES) == 48 and all(c["intent"] for c in CASES.values())
    assert not [c for c in CASES.values() if c["changes"] and c["clarify"]]


def test_a_reader_that_claims_everything_is_caught_and_still_not_allowed(server, monkeypatch):
    """The worst model there could be: it reads every message as an instruction."""
    async def eager(config, message, **_):
        intent = "cancel_order" if "cancel" in message.lower() or "कैंसल" in message else "confirm_order"
        return shadow.ShadowExtraction(IntentFrame(intent=intent, confidence=1.0), True)

    monkeypatch.setattr(shadow, "extract_intent", eager)
    report = shadow_run.summary(asyncio.run(shadow_run.run(list(CASES.values()), ModelConfig("openai", "m", "k"), 8)))
    wrong = report["changes_nobody_asked_for"]
    assert len(wrong["claimed"]) == wrong["of"] and wrong["allowed"] == []


def test_the_grades_tell_a_wrong_number_from_a_wrong_dish(server):
    def marks(**op):
        return shadow_run.grade(CASES["e01"], shadow_run.read(IntentFrame(intent="cart_edit", cart_operations=[CartOperation(action="add", **op)])))

    assert all(v in (True, None) for v in marks(item_name="Masala Dosa", quantity=2).values())
    assert (marks(item_name="Masala Dosa", quantity=3)["quantity"], marks(item_name="Masala Dosa", quantity=3)["entity"]) == (False, True)
    assert (marks(item_name="Idli", quantity=2)["quantity"], marks(item_name="Idli", quantity=2)["entity"]) == (True, False)


@pytest.mark.parametrize("provider,has,lacks", [("claude_cli", "`target`", "quantity_missing"), ("anthropic", "`target`", "references`"),
                                                ("openai", "quantity_missing", "`target`"), ("gemini", "`references`", "`replacement`")])
def test_the_prompt_names_only_fields_its_schema_has(provider, has, lacks):
    prompt = shadow.system_prompt(ModelConfig(provider, "m", "k"))
    assert has in prompt and lacks not in prompt and "%FIELDS%" not in prompt


def test_a_hindi_dish_name_is_the_same_dish():
    assert shadow_run._name("मसाला डोसा") == "masala dosa" and shadow_run._name("Masala-Dosa!") == "masala dosa"
