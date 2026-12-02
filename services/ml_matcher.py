"""Classical NLP matching: TF-IDF + cosine similarity + skill-vocabulary coverage.

This is a statistical keyword measure. It cannot judge context, seniority or
quality - which is exactly why it is shown separately from Claude's analysis.
"""
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from services.skills import extract_skills

W_COSINE = 0.4
W_SKILLS = 0.6
_TOKEN = r"(?u)[a-z][a-z0-9+#]*(?:\.[a-z0-9]+)*"


def compute_ml_scores(job_text: str, resumes: dict[int, str]) -> dict[int, dict]:
    """Score every resume against the job. IDF is fitted on job + all resumes given."""
    if not resumes:
        return {}
    ids = list(resumes)
    corpus = [job_text] + [resumes[i] for i in ids]
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True,
                          token_pattern=_TOKEN, max_features=20000)
    try:
        matrix = vec.fit_transform(corpus)
    except ValueError:  # empty vocabulary
        matrix = None

    jd_skills = extract_skills(job_text)
    terms = vec.get_feature_names_out() if matrix is not None else []
    out = {}
    for idx, cid in enumerate(ids, start=1):
        cos = 0.0
        shared = []
        if matrix is not None:
            cos = float(cosine_similarity(matrix[0], matrix[idx])[0, 0])
            prod = matrix[0].multiply(matrix[idx]).tocoo()
            if prod.nnz:
                order = np.argsort(prod.data)[::-1][:8]
                shared = [terms[prod.col[i]] for i in order]

        res_skills = set(extract_skills(resumes[cid]))
        matched = sorted(s for s in jd_skills if s in res_skills)
        missing = sorted(s for s in jd_skills if s not in res_skills)
        coverage = (len(matched) / len(jd_skills)) if jd_skills else None

        if coverage is None:
            score = cos * 100
            formula = "No recognised skills in the job description, so the score equals the text similarity only."
        else:
            score = W_COSINE * cos * 100 + W_SKILLS * coverage * 100
            formula = f"Score = {int(W_COSINE*100)}% text similarity + {int(W_SKILLS*100)}% skill coverage."

        parts = [f"TF-IDF cosine similarity between resume and job text: {cos:.1%} "
                 "(raw value, not rescaled - typical real matches fall well below 50%)."]
        if coverage is not None:
            parts.append(f"Skill coverage: {len(matched)} of {len(jd_skills)} skills recognised in the job "
                          f"description were found in the resume ({coverage:.0%}).")
            if matched:
                parts.append("Matched: " + ", ".join(matched) + ".")
            if missing:
                parts.append("Not found: " + ", ".join(missing) + ".")
        if shared:
            parts.append("Strongest overlapping terms: " + ", ".join(shared) + ".")
        parts.append(formula)
        parts.append("Keyword-based only: it cannot judge experience depth, context or synonyms outside "
                     "its vocabulary. Human review required.")

        out[cid] = {
            "tfidf_cosine": round(cos, 4),
            "skill_coverage": None if coverage is None else round(coverage, 4),
            "ml_score": round(score, 1),
            "ml_explanation": " ".join(parts),
            "matched_skills": matched,
            "missing_skills": missing,
        }
    return out
