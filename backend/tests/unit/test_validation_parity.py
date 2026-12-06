"""The pydantic rules give the same answers as the zod rules (shared/validation-cases.json is read by both)."""
from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from app.config import REPO_ROOT
from app.schemas.api import Contact, Email, Licence, Phone

CASES = json.loads((REPO_ROOT / "shared" / "validation-cases.json").read_text())
RULES: dict[str, Any] = {"email": Email, "phone": Phone, "licence": Licence, "contact": Contact}


@pytest.mark.parametrize("rule,raw,expected",
                         [(r, raw, out) for r in RULES for raw, out in CASES[r]["valid"]])
def test_valid_values_are_accepted_and_normalised(rule: str, raw: str, expected: str) -> None:
    assert TypeAdapter(RULES[rule]).validate_python(raw) == expected


@pytest.mark.parametrize("rule,raw", [(r, raw) for r in RULES for raw in CASES[r]["invalid"]])
def test_invalid_values_are_refused(rule: str, raw: str) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(RULES[rule]).validate_python(raw)
