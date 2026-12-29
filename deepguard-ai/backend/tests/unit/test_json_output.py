"""The two JSON readers share one scanner but keep their own differences."""

import pytest

from app.llm.json_output import extract_json, extract_supervisor_json


@pytest.mark.parametrize("read", [extract_json, extract_supervisor_json])
@pytest.mark.parametrize("text,expected", [
    ('{"a": 1}', {"a": 1}),
    ('thinking {not json} then {"a": {"b": 2}} end', {"a": {"b": 2}}),
    ('```json\n{"a": 1}\n```', {"a": 1}),
    ("no json here", None),
    ("{broken", None),
    ("", None),
    (None, None),
])
def test_finds_the_first_valid_object(read, text, expected):
    assert read(text) == expected


def test_only_the_supervisor_reader_prefers_a_fenced_block():
    text = 'example {"action": "A"}\n```json\n{"action": "B"}\n```'
    assert extract_json(text) == {"action": "A"}
    assert extract_supervisor_json(text) == {"action": "B"}
