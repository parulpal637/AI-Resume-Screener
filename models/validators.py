"""Input validation and normalisation of model output.

Nothing returned by an LLM is trusted: it is type-checked, clipped and
range-checked here before it is stored or shown.
"""
import re

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
RECOMMENDATIONS = {"strong_match", "possible_match", "weak_match"}
DECISIONS = {"pending", "shortlisted", "rejected"}


class ValidationError(ValueError):
    pass


def clean_str(value, max_len: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:max_len]


def clean_list(value, max_items: int = 30, max_len: int = 300) -> list[str]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        s = clean_str(item, max_len)
        if s:
            out.append(s)
        if len(out) >= max_items:
            break
    return out


def validate_job_input(data, max_desc: int) -> tuple[str, str]:
    if not isinstance(data, dict):
        raise ValidationError("Invalid request body.")
    title = clean_str(data.get("title"), 120)
    description = str(data.get("description") or "").replace("\x00", "").strip()
    if len(title) < 2:
        raise ValidationError("Job title is required (at least 2 characters).")
    if len(description) < 30:
        raise ValidationError("Job description is too short (at least 30 characters).")
    if len(description) > max_desc:
        raise ValidationError(f"Job description is too long (max {max_desc} characters).")
    return title, description


def validate_int(value, name: str) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"'{name}' must be an integer.")
    if n < 1:
        raise ValidationError(f"'{name}' must be positive.")
    return n


def normalize_profile(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    email = clean_str(raw.get("email"), 120).lower()
    return {
        "name": clean_str(raw.get("name"), 80),
        "email": email if EMAIL_RE.match(email) else "",
        "phone": clean_str(raw.get("phone"), 30),
        "education": clean_list(raw.get("education"), 15),
        "skills": clean_list(raw.get("skills"), 60, 60),
        "experience": clean_list(raw.get("experience"), 20),
        "projects": clean_list(raw.get("projects"), 20),
        "certifications": clean_list(raw.get("certifications"), 20),
    }


def normalize_screening(raw) -> dict:
    """Validate Claude's screening tool output. Raises ValueError if unusable."""
    if not isinstance(raw, dict):
        raise ValueError("response is not an object")
    try:
        score = int(round(float(raw.get("score"))))
    except (TypeError, ValueError):
        raise ValueError("missing or non-numeric score")
    score = max(0, min(100, score))
    rec = raw.get("recommendation")
    if rec not in RECOMMENDATIONS:
        raise ValueError("invalid recommendation value")
    return {
        "score": score,
        "recommendation": rec,
        "summary": clean_str(raw.get("summary"), 1200),
        "matched_skills": clean_list(raw.get("matched_skills"), 40, 60),
        "missing_skills": clean_list(raw.get("missing_skills"), 40, 60),
        "strengths": clean_list(raw.get("strengths"), 12, 400),
        "concerns": clean_list(raw.get("concerns"), 12, 400),
        "experience_assessment": clean_str(raw.get("experience_assessment"), 800),
        "education_assessment": clean_str(raw.get("education_assessment"), 800),
        "score_rationale": clean_str(raw.get("score_rationale"), 1200),
        "extracted_profile": normalize_profile(raw.get("extracted_profile")),
    }


def normalize_job_analysis(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("response is not an object")
    years = raw.get("min_years_experience")
    try:
        years = None if years is None else max(0, min(50, int(years)))
    except (TypeError, ValueError):
        years = None
    return {
        "summary": clean_str(raw.get("summary"), 800),
        "required_skills": clean_list(raw.get("required_skills"), 40, 80),
        "preferred_skills": clean_list(raw.get("preferred_skills"), 40, 80),
        "qualifications": clean_list(raw.get("qualifications"), 20, 300),
        "responsibilities": clean_list(raw.get("responsibilities"), 20, 300),
        "min_years_experience": years,
    }
