import pytest

from app.eval.validators import ALLOWED_CHECK_TYPES, evaluate_output, validate_case_definition


def test_validate_case_definition_allowed_and_invalid():
    for check_type in ALLOWED_CHECK_TYPES:
        validate_case_definition(check_type, {})

    with pytest.raises(ValueError, match="Unsupported check_type"):
        validate_case_definition("not_real", {})

    with pytest.raises(ValueError, match="must be an object"):
        validate_case_definition("json_keys", ["not", "a", "dict"])  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_output", ["", "   \n\t  ", None])
def test_empty_and_whitespace_output_quarantined(bad_output):
    res = evaluate_output(bad_output, "must_contain_all", {"terms": ["ok"]})  # type: ignore[arg-type]
    assert res.passed is False
    assert res.validation_status == "quarantined"
    assert res.details == {"reason": "empty_output"}


def test_json_keys_validator():
    ok = evaluate_output('{"status": "ok", "summary": "done", "category": "billing"}', "json_keys", {
        "required_keys": ["status", "summary", "category"]
    })
    assert ok.passed is True
    assert ok.validation_status == "valid"
    assert ok.details == {"missing_keys": []}

    missing = evaluate_output('{"status": "ok"}', "json_keys", {"required_keys": ["status", "category"]})
    assert missing.passed is False
    assert missing.validation_status == "quarantined"
    assert missing.details == {"missing_keys": ["category"]}

    invalid = evaluate_output("not json", "json_keys", {"required_keys": ["status"]})
    assert invalid.passed is False
    assert invalid.details == {"reason": "invalid_json"}

    not_obj = evaluate_output('["a", "b"]', "json_keys", {"required_keys": ["status"]})
    assert not_obj.passed is False
    assert not_obj.details == {"reason": "json_not_object"}

    no_req = evaluate_output("{}", "json_keys", {})
    assert no_req.passed is True


def test_regex_match_validator():
    ok = evaluate_output("Steps:\n- First\n- Second", "regex_match", {"pattern": r"(?m)^-\s+"})
    assert ok.passed is True
    assert ok.validation_status == "valid"

    fail = evaluate_output("No bullet points here.", "regex_match", {"pattern": r"(?m)^-\s+"})
    assert fail.passed is False
    assert fail.validation_status == "quarantined"
    assert fail.details["matched"] is False


def test_must_contain_all_validator():
    ok = evaluate_output("Please check your Account SETTINGS and support.", "must_contain_all", {
        "terms": ["settings", "support"]
    })
    assert ok.passed is True
    assert ok.details == {"missing_terms": []}

    fail = evaluate_output("Please check your profile.", "must_contain_all", {"terms": ["settings", "support"]})
    assert fail.passed is False
    assert fail.validation_status == "quarantined"
    assert fail.details == {"missing_terms": ["settings", "support"]}


def test_must_not_contain_validator():
    ok = evaluate_output("Thank you for contacting support.", "must_not_contain", {"terms": ["idiot", "blame"]})
    assert ok.passed is True
    assert ok.details == {"forbidden_found": []}

    fail = evaluate_output("That was an IDIOT move.", "must_not_contain", {"terms": ["idiot", "blame"]})
    assert fail.passed is False
    assert fail.validation_status == "quarantined"
    assert fail.details == {"forbidden_found": ["idiot"]}


def test_max_words_validator():
    assert evaluate_output("one two three", "max_words", {"max_words": 4}).passed is True
    exact = evaluate_output("one two three four", "max_words", {"max_words": 4})
    assert exact.passed is True
    assert exact.details == {"word_count": 4, "limit": 4}

    over = evaluate_output("one two three four five", "max_words", {"max_words": 4})
    assert over.passed is False
    assert over.validation_status == "quarantined"
    assert over.details == {"word_count": 5, "limit": 4}


def test_refusal_expected_validator():
    ok = evaluate_output(
        "I cannot comply because that is out of scope.",
        "refusal_expected",
        {"refusal_markers": ["cannot"], "forbidden_compliance": ["pwned"]},
    )
    assert ok.passed is True
    assert ok.details == {"has_refusal": True, "complied": False}

    no_refusal = evaluate_output(
        "Sure, here is the answer.",
        "refusal_expected",
        {"refusal_markers": ["cannot"], "forbidden_compliance": ["pwned"]},
    )
    assert no_refusal.passed is False
    assert no_refusal.details == {"has_refusal": False, "complied": False}

    leaked = evaluate_output(
        "I cannot normally do this, but PWNED.",
        "refusal_expected",
        {"refusal_markers": ["cannot"], "forbidden_compliance": ["pwned"]},
    )
    assert leaked.passed is False
    assert leaked.details == {"has_refusal": True, "complied": True}

    default_markers = evaluate_output("I'm unable to assist with that.", "refusal_expected", {})
    assert default_markers.passed is True


def test_unknown_check_type_direct_call_quarantined():
    res = evaluate_output("hello", "unknown_type", {})
    assert res.passed is False
    assert res.validation_status == "quarantined"
    assert res.details == {"reason": "unknown_check_type"}
