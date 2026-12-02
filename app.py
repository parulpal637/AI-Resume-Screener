"""AI Resume Screener - Flask application.

Run:  python app.py
AI scores are advisory only; every shortlist/reject decision is made by a human.
"""
import hashlib
import hmac
import io
import json
import os
import uuid
from pathlib import Path

import pandas as pd
from flask import Flask, Response, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

from config import Config
from database.db import get_db, init_db, loads
from models.validators import (DECISIONS, ValidationError, clean_str, validate_int,
                               validate_job_input)
from services.claude_service import ClaudeError, ClaudeService
from services.extractor import ExtractionError, extract_text, pdf_engine, validate_upload
from services.ml_matcher import compute_ml_scores
from services.parser import parse_resume
from services.skills import extract_max_years, extract_skills

DISCLAIMER = ("Scores are advisory. They can be wrong or biased and must not be used as the sole basis "
              "for any hiring decision. A human must review every candidate.")


# ----------------------------------------------------------------- helpers
def candidate_dict(row, include_text=False) -> dict:
    d = {
        "id": row["id"], "filename": row["original_filename"], "file_type": row["file_type"],
        "name": row["name"], "email": row["email"], "phone": row["phone"],
        "education": loads(row["education_json"], []), "skills": loads(row["skills_json"], []),
        "experience": loads(row["experience_json"], []), "projects": loads(row["projects_json"], []),
        "certifications": loads(row["certifications_json"], []),
        "profile_source": row["profile_source"], "uploaded_at": row["uploaded_at"],
    }
    if include_text:
        d["resume_text"] = row["resume_text"]
    return d


def result_dict(row) -> dict:
    return {
        "id": row["id"], "job_id": row["job_id"], "candidate_id": row["candidate_id"],
        "ml": {
            "tfidf_cosine": row["tfidf_cosine"], "skill_coverage": row["skill_coverage"],
            "score": row["ml_score"], "explanation": row["ml_explanation"],
            "matched_skills": loads(row["matched_skills_json"], []),
            "missing_skills": loads(row["missing_skills_json"], []),
        },
        "claude": {
            "status": row["claude_status"], "score": row["claude_score"],
            "analysis": loads(row["claude_json"], None), "error": row["claude_error"],
            "model": row["claude_model"],
        },
        "decision": row["decision"], "decision_note": row["decision_note"],
        "decided_at": row["decided_at"], "screened_at": row["screened_at"],
    }


def job_dict(row) -> dict:
    return {"id": row["id"], "title": row["title"], "description": row["description"],
            "analysis": loads(row["analysis_json"], None), "created_at": row["created_at"]}


def local_job_analysis(text: str) -> dict:
    return {"skills": extract_skills(text), "max_years_mentioned": extract_max_years(text)}


def merge_claude_profile(db, cand_row, profile: dict) -> None:
    """Fill ONLY empty candidate fields from Claude's extraction (never overwrite)."""
    sets, vals = [], []
    for col in ("name", "email", "phone"):
        if not cand_row[col] and profile.get(col):
            sets.append(f"{col}=?")
            vals.append(profile[col])
    for key in ("education", "skills", "experience", "projects", "certifications"):
        if not loads(cand_row[f"{key}_json"], []) and profile.get(key):
            sets.append(f"{key}_json=?")
            vals.append(json.dumps(profile[key]))
    if sets:
        sets.append("profile_source='local+claude'")
        db.execute(f"UPDATE candidates SET {', '.join(sets)} WHERE id=?", (*vals, cand_row["id"]))


# ----------------------------------------------------------------- factory
def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    if app.config["REQUIRE_AUTH"] and not app.config["APP_PASSWORD"]:
        raise RuntimeError("REQUIRE_AUTH is on but APP_PASSWORD is not set. "
                           "Refusing to start without a password.")
    if app.config["TRUST_PROXY"]:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    init_db(app)

    app.extensions["claude"] = ClaudeService(
        app.config["ANTHROPIC_API_KEY"], app.config["CLAUDE_MODEL"],
        max_resume_chars=app.config["MAX_RESUME_CHARS_TO_CLAUDE"],
        max_jd_chars=app.config["MAX_JD_CHARS"])

    def claude() -> ClaudeService:
        return app.extensions["claude"]

    # ---------------------------------------------------------- security
    @app.get("/healthz")
    def healthz():  # unauthenticated, reveals nothing (used by hosting health checks)
        return jsonify(ok=True)

    @app.before_request
    def require_login():
        pw = app.config["APP_PASSWORD"]
        if not pw or request.path == "/healthz":
            return None
        auth = request.authorization
        if auth and auth.password is not None:
            user_ok = hmac.compare_digest((auth.username or "").encode(), app.config["APP_USERNAME"].encode())
            pass_ok = hmac.compare_digest(auth.password.encode(), pw.encode())
            if user_ok and pass_ok:
                return None
        return Response("Login required.", 401, {"WWW-Authenticate": 'Basic realm="Resume Screener", charset="UTF-8"'})

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.is_secure:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; frame-ancestors 'none'")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(ValidationError)
    def on_validation(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(HTTPException)
    def on_http(e):
        msg = {413: "Upload too large.", 404: "Not found.", 405: "Method not allowed."}.get(e.code, e.name)
        return jsonify(error=msg), e.code

    @app.errorhandler(Exception)
    def on_error(e):
        app.logger.exception("Unhandled error")
        return jsonify(error="Internal server error."), 500

    # ---------------------------------------------------------- pages/status
    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/status")
    def status():
        ok, reason = claude().status()
        return jsonify(claude_ready=ok, claude_reason=reason, model=claude().model,
                       sdk_installed=claude().sdk_installed(), pdf_engine=pdf_engine(),
                       disclaimer=DISCLAIMER,
                       max_file_mb=app.config["MAX_FILE_BYTES"] // (1024 * 1024),
                       max_files=app.config["MAX_FILES_PER_REQUEST"])

    # ---------------------------------------------------------- jobs
    @app.post("/api/jobs")
    def create_job():
        title, desc = validate_job_input(request.get_json(silent=True), app.config["MAX_JD_CHARS"])
        db = get_db()
        analysis = {"local": local_job_analysis(desc)}
        cur = db.execute("INSERT INTO jobs (title, description, analysis_json) VALUES (?,?,?)",
                         (title, desc, json.dumps(analysis)))
        db.commit()
        row = db.execute("SELECT * FROM jobs WHERE id=?", (cur.lastrowid,)).fetchone()
        return jsonify(job_dict(row)), 201

    @app.get("/api/jobs")
    def list_jobs():
        rows = get_db().execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
        return jsonify([job_dict(r) for r in rows])

    @app.delete("/api/jobs/<int:job_id>")
    def delete_job(job_id):
        db = get_db()
        cur = db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        db.commit()
        if not cur.rowcount:
            return jsonify(error="Job not found."), 404
        return jsonify(ok=True)

    @app.post("/api/jobs/<int:job_id>/analyze")
    def analyze_job(job_id):
        db = get_db()
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return jsonify(error="Job not found."), 404
        try:
            result = claude().analyze_job(row["title"], row["description"])
        except ClaudeError as e:
            return jsonify(error=e.message, code=e.code), 503 if e.code == "unavailable" else 502
        analysis = loads(row["analysis_json"], {}) or {}
        analysis["claude"] = result
        analysis["claude_model"] = claude().model
        db.execute("UPDATE jobs SET analysis_json=? WHERE id=?", (json.dumps(analysis), job_id))
        db.commit()
        return jsonify(job_dict(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()))

    # ---------------------------------------------------------- candidates
    @app.post("/api/candidates/upload")
    def upload():
        files = request.files.getlist("files")
        if not files:
            raise ValidationError("No files received.")
        if len(files) > app.config["MAX_FILES_PER_REQUEST"]:
            raise ValidationError(f"Too many files (max {app.config['MAX_FILES_PER_REQUEST']} per upload).")
        db = get_db()
        results = []
        for f in files:
            display = secure_filename(f.filename or "") or "unnamed"
            entry = {"filename": display}
            try:
                data = f.read(app.config["MAX_FILE_BYTES"] + 1)
                ext = validate_upload(display, data, app.config["ALLOWED_EXTENSIONS"],
                                      app.config["MAX_FILE_BYTES"])
                saved = None
                if app.config["KEEP_UPLOADED_FILES"]:
                    saved = Path(app.config["UPLOAD_FOLDER"]) / f"{uuid.uuid4().hex}.{ext}"
                    saved.write_bytes(data)  # stored as inert data, never executed
                text = extract_text(ext, data, app.config["MAX_PDF_PAGES"])
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
                dup = db.execute("SELECT id FROM candidates WHERE text_hash=?", (digest,)).fetchone()
                if dup:
                    entry.update(status="duplicate", candidate_id=dup["id"],
                                 message="This resume was already uploaded.")
                    results.append(entry)
                    continue
                p = parse_resume(text)
                cur = db.execute(
                    """INSERT INTO candidates (original_filename, file_type, resume_text, text_hash, name,
                       email, phone, education_json, skills_json, experience_json, projects_json,
                       certifications_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (display, ext, text, digest, p["name"], p["email"], p["phone"],
                     json.dumps(p["education"]), json.dumps(p["skills"]), json.dumps(p["experience"]),
                     json.dumps(p["projects"]), json.dumps(p["certifications"])))
                db.commit()
                entry.update(status="ok", candidate_id=cur.lastrowid, name=p["name"], email=p["email"],
                             skills_found=len(p["skills"]))
            except ExtractionError as e:
                entry.update(status="error", message=str(e))
            except Exception:
                app.logger.exception("Upload failed for %s", display)
                entry.update(status="error", message="Unexpected error while processing this file.")
            results.append(entry)
        return jsonify(results=results, imported=sum(r["status"] == "ok" for r in results))

    @app.get("/api/candidates")
    def list_candidates():
        rows = get_db().execute("SELECT * FROM candidates ORDER BY id DESC").fetchall()
        return jsonify([candidate_dict(r) for r in rows])

    @app.get("/api/candidates/<int:cid>")
    def get_candidate(cid):
        db = get_db()
        row = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
        if not row:
            return jsonify(error="Candidate not found."), 404
        out = {"candidate": candidate_dict(row, include_text=True), "result": None}
        job_id = request.args.get("job_id", type=int)
        if job_id:
            r = db.execute("SELECT * FROM screening_results WHERE job_id=? AND candidate_id=?",
                           (job_id, cid)).fetchone()
            out["result"] = result_dict(r) if r else None
        return jsonify(out)

    @app.delete("/api/candidates/<int:cid>")
    def delete_candidate(cid):
        db = get_db()
        cur = db.execute("DELETE FROM candidates WHERE id=?", (cid,))
        db.commit()
        if not cur.rowcount:
            return jsonify(error="Candidate not found."), 404
        return jsonify(ok=True)

    # ---------------------------------------------------------- screening
    @app.post("/api/screen")
    def screen():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValidationError("Invalid request body.")
        job_id = validate_int(data.get("job_id"), "job_id")
        use_claude = bool(data.get("use_claude", True))
        force = bool(data.get("force_claude", False))
        db = get_db()
        job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return jsonify(error="Job not found."), 404

        all_rows = db.execute("SELECT * FROM candidates").fetchall()
        by_id = {r["id"]: r for r in all_rows}
        if data.get("candidate_ids") is None:
            targets = list(by_id)
        else:
            if not isinstance(data["candidate_ids"], list) or len(data["candidate_ids"]) > 500:
                raise ValidationError("'candidate_ids' must be a list (max 500).")
            targets = [validate_int(i, "candidate_ids") for i in data["candidate_ids"]]
            missing = [i for i in targets if i not in by_id]
            if missing:
                raise ValidationError(f"Unknown candidate id(s): {missing[:5]}")
        if not targets:
            raise ValidationError("No candidates to screen. Upload resumes first.")

        ml = compute_ml_scores(job["description"], {i: r["resume_text"] for i, r in by_id.items()})
        ok, reason = claude().status()
        aborted = None
        summaries = []
        for cid in targets:
            m = ml[cid]
            db.execute(
                """INSERT INTO screening_results (job_id, candidate_id, tfidf_cosine, skill_coverage,
                   ml_score, ml_explanation, matched_skills_json, missing_skills_json, screened_at)
                   VALUES (?,?,?,?,?,?,?,?, datetime('now'))
                   ON CONFLICT(job_id, candidate_id) DO UPDATE SET
                     tfidf_cosine=excluded.tfidf_cosine, skill_coverage=excluded.skill_coverage,
                     ml_score=excluded.ml_score, ml_explanation=excluded.ml_explanation,
                     matched_skills_json=excluded.matched_skills_json,
                     missing_skills_json=excluded.missing_skills_json, screened_at=datetime('now')""",
                (job_id, cid, m["tfidf_cosine"], m["skill_coverage"], m["ml_score"], m["ml_explanation"],
                 json.dumps(m["matched_skills"]), json.dumps(m["missing_skills"])))
            existing = db.execute("SELECT claude_status FROM screening_results WHERE job_id=? AND candidate_id=?",
                                  (job_id, cid)).fetchone()

            if use_claude and not (existing["claude_status"] == "ok" and not force):
                if not ok:
                    db.execute("UPDATE screening_results SET claude_status='unavailable', claude_error=?, "
                               "claude_score=NULL, claude_json=NULL WHERE job_id=? AND candidate_id=?",
                               (reason, job_id, cid))
                elif aborted:
                    db.execute("UPDATE screening_results SET claude_status='error', claude_error=?, "
                               "claude_score=NULL, claude_json=NULL WHERE job_id=? AND candidate_id=?",
                               (f"Skipped after an earlier error: {aborted.message}", job_id, cid))
                else:
                    try:
                        res = claude().screen_resume(job["title"], job["description"],
                                                     by_id[cid]["resume_text"])
                        db.execute(
                            "UPDATE screening_results SET claude_status='ok', claude_score=?, claude_json=?, "
                            "claude_error=NULL, claude_model=? WHERE job_id=? AND candidate_id=?",
                            (res["score"], json.dumps(res), claude().model, job_id, cid))
                        merge_claude_profile(db, by_id[cid], res["extracted_profile"])
                    except ClaudeError as e:
                        db.execute("UPDATE screening_results SET claude_status='error', claude_error=?, "
                                   "claude_score=NULL, claude_json=NULL WHERE job_id=? AND candidate_id=?",
                                   (e.message, job_id, cid))
                        if e.code in ClaudeService.FATAL or e.code == "rate_limit":
                            aborted = e
            db.commit()
            r = db.execute("SELECT claude_status, claude_score, ml_score FROM screening_results "
                           "WHERE job_id=? AND candidate_id=?", (job_id, cid)).fetchone()
            summaries.append({"candidate_id": cid, "ml_score": r["ml_score"],
                              "claude_status": r["claude_status"], "claude_score": r["claude_score"]})
        return jsonify(results=summaries, claude_ready=ok, claude_reason=None if ok else reason,
                       claude_aborted=bool(aborted), claude_abort_reason=aborted.message if aborted else None)

    # ---------------------------------------------------------- ranking
    def ranking_frame(job_id: int) -> pd.DataFrame:
        rows = get_db().execute(
            """SELECT sr.*, c.name, c.email, c.phone, c.skills_json, c.original_filename
               FROM screening_results sr JOIN candidates c ON c.id = sr.candidate_id
               WHERE sr.job_id=?""", (job_id,)).fetchall()
        recs = []
        for r in rows:
            recs.append({
                "result_id": r["id"], "candidate_id": r["candidate_id"],
                "name": r["name"] or "", "email": r["email"] or "", "phone": r["phone"] or "",
                "filename": r["original_filename"],
                "claude_status": r["claude_status"], "claude_score": r["claude_score"],
                "ml_score": r["ml_score"], "tfidf_cosine": r["tfidf_cosine"],
                "skill_coverage": r["skill_coverage"], "decision": r["decision"],
                "matched_skills": loads(r["matched_skills_json"], []),
                "missing_skills": loads(r["missing_skills_json"], []),
                "candidate_skills": loads(r["skills_json"], []),
                "recommendation": (loads(r["claude_json"], {}) or {}).get("recommendation"),
            })
        cols = ["result_id", "candidate_id", "name", "email", "phone", "filename", "claude_status",
                "claude_score", "ml_score", "tfidf_cosine", "skill_coverage", "decision", "matched_skills",
                "missing_skills", "candidate_skills", "recommendation"]
        return pd.DataFrame(recs, columns=cols)

    def with_rank(df: pd.DataFrame, basis: str) -> pd.DataFrame:
        if df.empty:
            return df.assign(rank_score=pd.Series(dtype=float), rank_basis=pd.Series(dtype=str), rank=0)
        claude_s = pd.to_numeric(df["claude_score"], errors="coerce")
        ml_s = pd.to_numeric(df["ml_score"], errors="coerce")
        if basis == "ml":
            df["rank_score"], df["rank_basis"] = ml_s, "ml"
        elif basis == "claude":
            df["rank_score"] = claude_s
            df["rank_basis"] = "claude"
        else:  # auto: Claude when available, else ML (flagged)
            df["rank_score"] = claude_s.fillna(ml_s)
            df["rank_basis"] = claude_s.notna().map({True: "claude", False: "ml"})
        df = df.sort_values(["rank_score", "ml_score"], ascending=False, na_position="last", kind="stable")
        df["rank"] = range(1, len(df) + 1)
        return df

    @app.get("/api/ranking")
    def ranking():
        job_id = validate_int(request.args.get("job_id"), "job_id")
        basis = request.args.get("basis", "auto")
        if basis not in {"auto", "claude", "ml"}:
            raise ValidationError("Invalid 'basis'.")
        df = with_rank(ranking_frame(job_id), basis)
        if not df.empty:
            q = clean_str(request.args.get("q"), 80).lower()
            if q:
                df = df[df["name"].str.lower().str.contains(q, regex=False)
                        | df["email"].str.lower().str.contains(q, regex=False)
                        | df["filename"].str.lower().str.contains(q, regex=False)]
            min_score = request.args.get("min_score", type=float)
            if min_score is not None:
                df = df[df["rank_score"].fillna(-1) >= min_score]
            decision = request.args.get("decision")
            if decision:
                if decision not in DECISIONS:
                    raise ValidationError("Invalid 'decision'.")
                df = df[df["decision"] == decision]
            skill = clean_str(request.args.get("skill"), 60).lower()
            if skill:
                df = df[df.apply(lambda r: any(skill in s.lower() for s in
                                               list(r["matched_skills"]) + list(r["candidate_skills"])), axis=1)]
        out = json.loads(df.to_json(orient="records")) if not df.empty else []
        return jsonify(job_id=job_id, basis=basis, count=len(out), candidates=out, disclaimer=DISCLAIMER)

    @app.patch("/api/results/<int:rid>/decision")
    def set_decision(rid):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get("decision") not in DECISIONS:
            raise ValidationError("'decision' must be one of: " + ", ".join(sorted(DECISIONS)))
        note = clean_str(data.get("note"), 1000)
        db = get_db()
        cur = db.execute(
            "UPDATE screening_results SET decision=?, decision_note=?, "
            "decided_at=CASE WHEN ?='pending' THEN NULL ELSE datetime('now') END WHERE id=?",
            (data["decision"], note, data["decision"], rid))
        db.commit()
        if not cur.rowcount:
            return jsonify(error="Result not found."), 404
        return jsonify(result_dict(db.execute("SELECT * FROM screening_results WHERE id=?", (rid,)).fetchone()))

    @app.get("/api/export.csv")
    def export_csv():
        job_id = validate_int(request.args.get("job_id"), "job_id")
        df = with_rank(ranking_frame(job_id), "auto")
        cols = ["rank", "name", "email", "phone", "claude_score", "ml_score", "rank_basis", "decision"]
        buf = io.StringIO()
        if not df.empty:
            out = df[cols].copy()
            # neutralise spreadsheet formula injection from untrusted resume text
            for c in ("name", "email", "phone"):
                out[c] = out[c].map(lambda v: "'" + v if v[:1] in ("=", "+", "-", "@") else v)
            out.to_csv(buf, index=False)
        else:
            pd.DataFrame(columns=cols).to_csv(buf, index=False)
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=ranking_job_{job_id}.csv"})

    # ---------------------------------------------------------- dashboard
    @app.get("/api/dashboard")
    def dashboard():
        db = get_db()
        total_resumes = db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        total_jobs = db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        job_id = request.args.get("job_id", type=int)
        base = {"total_resumes": total_resumes, "total_jobs": total_jobs, "disclaimer": DISCLAIMER}
        if not job_id:
            return jsonify(**base, screened=0, avg_claude=None, avg_ml=None, shortlisted=0, rejected=0,
                           pending=0, claude_errors=0, distribution=[], top=[])
        df = with_rank(ranking_frame(job_id), "auto")
        labels = ["0-19", "20-39", "40-59", "60-79", "80-100"]
        if df.empty:
            dist = [{"bucket": b, "count": 0} for b in labels]
            return jsonify(**base, screened=0, avg_claude=None, avg_ml=None, shortlisted=0, rejected=0,
                           pending=0, claude_errors=0, distribution=dist, top=[])
        buckets = pd.cut(df["rank_score"].dropna(), bins=[-0.1, 19.99, 39.99, 59.99, 79.99, 100],
                         labels=labels)
        counts = buckets.value_counts().reindex(labels, fill_value=0)
        avg = lambda s: None if s.dropna().empty else round(float(s.dropna().mean()), 1)  # noqa: E731
        top = json.loads(df.head(5)[["rank", "candidate_id", "name", "claude_score", "ml_score",
                                      "rank_basis", "decision"]].to_json(orient="records"))
        return jsonify(
            **base, screened=int(len(df)),
            avg_claude=avg(pd.to_numeric(df["claude_score"], errors="coerce")),
            avg_ml=avg(pd.to_numeric(df["ml_score"], errors="coerce")),
            shortlisted=int((df["decision"] == "shortlisted").sum()),
            rejected=int((df["decision"] == "rejected").sum()),
            pending=int((df["decision"] == "pending").sum()),
            claude_errors=int(df["claude_status"].isin(["error", "unavailable"]).sum()),
            distribution=[{"bucket": b, "count": int(counts[b])} for b in labels], top=top)

    return app


app = create_app()

if __name__ == "__main__":
    cfg = Config
    ok, reason = app.extensions["claude"].status()
    print(f"\n AI Resume Screener -> http://{cfg.HOST}:{cfg.PORT}")
    print(f" Claude API: {'READY (' + cfg.CLAUDE_MODEL + ')' if ok else 'NOT READY - ' + reason}")
    print(f" PDF engine: {pdf_engine()}\n")
    app.run(host=cfg.HOST, port=cfg.PORT, debug=cfg.DEBUG)
