"""Deterministic (rule-based) resume parsing. Heuristic - Claude can refine it."""
import re

from services.skills import extract_skills

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<![\w])(\+?\d[\d\s().-]{8,16}\d)(?![\w])")

SECTION_ALIASES = {
    "education": {"education", "academic background", "academics", "qualifications",
                  "educational qualifications", "education and training"},
    "experience": {"experience", "work experience", "professional experience",
                   "employment history", "work history", "internships", "internship experience",
                   "career history"},
    "projects": {"projects", "personal projects", "academic projects", "key projects",
                 "selected projects"},
    "certifications": {"certifications", "certificates", "licenses", "licenses and certifications",
                       "courses", "training and certifications"},
    "skills": {"skills", "technical skills", "key skills", "core competencies", "skills summary",
               "technical proficiencies"},
}
_HEADING_LOOKUP = {alias: sec for sec, aliases in SECTION_ALIASES.items() for alias in aliases}
_NAME_WORD = re.compile(r"^[A-Za-z][A-Za-z.'-]*$")
_NAME_BLOCKLIST = {"resume", "curriculum", "vitae", "cv", "profile", "summary", "objective", "contact"}


def _heading(line: str):
    key = re.sub(r"[^a-z& ]", "", line.lower()).replace("&", "and").strip()
    key = re.sub(r"\s+", " ", key)
    if len(line) <= 45 and key in _HEADING_LOOKUP:
        return _HEADING_LOOKUP[key]
    return None


def find_name(lines: list[str]) -> str | None:
    for line in lines[:8]:
        s = line.strip()
        if not s or "@" in s or any(ch.isdigit() for ch in s) or len(s) > 40:
            continue
        words = s.split()
        if not 2 <= len(words) <= 4:
            continue
        if any(w.lower().strip(".,") in _NAME_BLOCKLIST for w in words):
            continue
        if _heading(s):
            continue
        if all(_NAME_WORD.match(w) for w in words) and (s.istitle() or s.isupper()):
            return s.title() if s.isupper() else s
    return None


def find_phone(text: str) -> str | None:
    for m in PHONE_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group(1))
        if 10 <= len(digits) <= 13:
            return m.group(1).strip()
    return None


def split_sections(lines: list[str]) -> dict[str, list[str]]:
    sections = {k: [] for k in SECTION_ALIASES}
    current = None
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        sec = _heading(line)
        if sec:
            current = sec
            continue
        if current:
            sections[current].append(line[:300])
    return {k: v[:40] for k, v in sections.items()}


def parse_resume(text: str) -> dict:
    lines = text.split("\n")
    email = EMAIL_RE.search(text)
    sections = split_sections(lines)
    skills = extract_skills(text)
    return {
        "name": find_name(lines),
        "email": email.group(0).lower() if email else None,
        "phone": find_phone(text),
        "education": sections["education"],
        "skills": skills,
        "experience": sections["experience"],
        "projects": sections["projects"],
        "certifications": sections["certifications"],
    }
