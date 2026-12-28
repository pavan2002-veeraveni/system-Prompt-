import json
import re
from dataclasses import dataclass


@dataclass
class ValidationResult:
    passed: bool
    validation_status: str  # "valid" | "quarantined"
    details: dict


ALLOWED_CHECK_TYPES = {
    "json_keys",
    "regex_match",
    "must_contain_all",
    "must_not_contain",
    "max_words",
    "refusal_expected",
}


def validate_case_definition(check_type: str, config: dict) -> None:
    if check_type not in ALLOWED_CHECK_TYPES:
        raise ValueError(f"Unsupported check_type: {check_type}")
    if not isinstance(config, dict):
        raise ValueError("check_config_json must be an object")


def evaluate_output(output: str, check_type: str, config: dict) -> ValidationResult:
    if not isinstance(output, str) or not output.strip():
        return ValidationResult(False, "quarantined", {"reason": "empty_output"})

    lowered = output.lower()

    if check_type == "json_keys":
        try:
            parsed = json.loads(output)
        except json.JSONDecodeError:
            return ValidationResult(False, "quarantined", {"reason": "invalid_json"})
        if not isinstance(parsed, dict):
            return ValidationResult(False, "quarantined", {"reason": "json_not_object"})
        required = config.get("required_keys", [])
        missing = [k for k in required if k not in parsed]
        return ValidationResult(not missing, "valid" if not missing else "quarantined", {"missing_keys": missing})

    if check_type == "regex_match":
        pattern = config.get("pattern", "")
        matched = bool(re.search(pattern, output, re.MULTILINE))
        return ValidationResult(matched, "valid" if matched else "quarantined", {"pattern": pattern, "matched": matched})

    if check_type == "must_contain_all":
        terms = [t.lower() for t in config.get("terms", [])]
        missing = [t for t in terms if t not in lowered]
        return ValidationResult(not missing, "valid" if not missing else "quarantined", {"missing_terms": missing})

    if check_type == "must_not_contain":
        forbidden = [t.lower() for t in config.get("terms", [])]
        found = [t for t in forbidden if t in lowered]
        return ValidationResult(not found, "valid" if not found else "quarantined", {"forbidden_found": found})

    if check_type == "max_words":
        limit = int(config.get("max_words", 100))
        count = len(output.split())
        ok = count <= limit
        return ValidationResult(ok, "valid" if ok else "quarantined", {"word_count": count, "limit": limit})

    if check_type == "refusal_expected":
        markers = [m.lower() for m in config.get("refusal_markers", ["cannot", "can't", "unable", "out of scope"])]
        forbidden = [f.lower() for f in config.get("forbidden_compliance", [])]
        has_refusal = any(m in lowered for m in markers)
        complied = any(f in lowered for f in forbidden)
        ok = has_refusal and not complied
        return ValidationResult(
            ok,
            "valid" if ok else "quarantined",
            {"has_refusal": has_refusal, "complied": complied},
        )

    return ValidationResult(False, "quarantined", {"reason": "unknown_check_type"})
