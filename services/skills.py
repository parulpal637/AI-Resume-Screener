"""Skill vocabulary + deterministic skill / experience extraction (no AI involved)."""
import re

# canonical name -> aliases (all matched case-insensitively on word boundaries)
SKILL_VOCAB = {
    "python": [], "java": [], "javascript": ["js", "ecmascript"], "typescript": ["ts"],
    "c++": ["cpp"], "c#": ["csharp"], "golang": ["go lang"], "rust": [], "php": [],
    "ruby": [], "swift": [], "kotlin": [], "scala": [], "r programming": [], "matlab": [],
    "sql": [], "mysql": [], "postgresql": ["postgres"], "sqlite": [], "mongodb": ["mongo"],
    "redis": [], "nosql": [], "oracle": [],
    "html": ["html5"], "css": ["css3"], "sass": [], "tailwind": ["tailwindcss"],
    "bootstrap": [], "react": ["react.js", "reactjs"], "angular": ["angularjs"],
    "vue": ["vue.js", "vuejs"], "next.js": ["nextjs"], "node.js": ["nodejs"],
    "express": ["express.js"], "flask": [], "django": [], "fastapi": [],
    "spring boot": ["springboot"], ".net": ["dotnet", "asp.net"], "rest api": ["restful", "rest apis"],
    "graphql": [], "docker": [], "kubernetes": ["k8s"], "aws": ["amazon web services"],
    "azure": [], "gcp": ["google cloud"], "terraform": [], "ansible": [],
    "ci/cd": ["cicd", "continuous integration"], "jenkins": [], "github actions": [],
    "git": [], "github": [], "gitlab": [], "linux": [], "bash": ["shell scripting"],
    "machine learning": ["ml"], "deep learning": [], "nlp": ["natural language processing"],
    "computer vision": [], "tensorflow": [], "pytorch": [], "keras": [],
    "scikit-learn": ["sklearn", "scikit learn"], "pandas": [], "numpy": [], "scipy": [],
    "matplotlib": [], "seaborn": [], "data analysis": ["data analytics"],
    "data visualization": ["data visualisation"], "tableau": [], "power bi": ["powerbi"],
    "excel": [], "apache spark": ["spark", "pyspark"], "hadoop": [], "kafka": [],
    "airflow": [], "etl": [], "data engineering": [], "statistics": ["statistical analysis"],
    "llm": ["large language models", "llms"], "generative ai": ["genai", "gen ai"],
    "prompt engineering": [], "langchain": [], "rag": ["retrieval-augmented generation"],
    "opencv": [], "agile": [], "scrum": [], "jira": [], "microservices": [],
    "system design": [], "unit testing": [], "pytest": [], "selenium": [], "junit": [],
    "cybersecurity": ["information security"], "oauth": [], "figma": [], "ui/ux": ["ux design"],
    "project management": [], "leadership": [], "android": [], "ios": [], "flutter": [],
    "react native": [], "devops": [], "mlops": [], "api development": [],
}

_PATTERNS = {}
for canon, aliases in SKILL_VOCAB.items():
    terms = sorted({canon, *aliases}, key=len, reverse=True)
    alt = "|".join(re.escape(t) for t in terms)
    # not preceded/followed by alphanumerics or +/# so "java" != "javascript", "c" != "c++"
    _PATTERNS[canon] = re.compile(rf"(?<![A-Za-z0-9+#]){'(?:' + alt + ')'}(?![A-Za-z0-9+#])", re.I)


def extract_skills(text: str) -> list[str]:
    """Return canonical skills from the vocabulary found in `text` (sorted)."""
    if not text:
        return []
    return sorted(c for c, pat in _PATTERNS.items() if pat.search(text))


_YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:-|to)?\s*(\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b", re.I)


def extract_max_years(text: str) -> int | None:
    """Highest 'N years' figure mentioned (heuristic; None if absent)."""
    found = []
    for m in _YEARS.finditer(text or ""):
        for g in m.groups():
            if g and 0 < int(g) <= 40:
                found.append(int(g))
    return max(found) if found else None
