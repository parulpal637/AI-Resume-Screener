# AI Resume Screener

Flask app that screens resumes (PDF/DOCX) against a job description using **two separate methods**,
shown side by side:

| Method | What it is | Where |
|---|---|---|
| **Claude analysis** | Official `anthropic` SDK, forced tool-use JSON schema, validated locally | `services/claude_service.py` |
| **TF-IDF / ML** | TF-IDF + cosine similarity + skill-vocabulary coverage (scikit-learn) | `services/ml_matcher.py` |

> **Human review is mandatory.** Scores are advisory. Shortlist / reject is a button a person clicks.
> The AI never decides. If Claude is not configured or a call fails, the app says so and shows
> "—" — it never invents a score.

## Run (PowerShell)

```powershell
cd C:\Users\JHANKAR\AI-Resume-Screener
.\venv\Scripts\Activate.ps1
# if activation is blocked:  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

pip install -r requirements.txt

Copy-Item .env.example .env
notepad .env          # paste your key after ANTHROPIC_API_KEY=   (no quotes, no spaces)

python app.py
```

Open http://127.0.0.1:5000 . The sidebar pill shows **Claude ready** or **Claude NOT configured**.

Run the tests: `python -m pytest tests -q`

## Using it
1. **Job Descriptions** → paste a JD → *Save job* (optionally *Analyze with Claude*).
2. **Upload Resumes** → drop PDF/DOCX files (max 5 MB each, 10 per batch).
3. **Candidate Ranking** → *Run screening* → open *Details* → *Shortlist* / *Reject* with a note.
4. **Dashboard** shows totals, averages, score distribution, human decisions and top candidates.

## Layout
```
app.py                  routes + app factory
config.py               settings (.env)
database/db.py          SQLite schema + access
models/validators.py    input validation + sanitising of model output
services/extractor.py   upload validation + PDF/DOCX text extraction
services/parser.py      rule-based name/email/phone/section parsing
services/skills.py      skill vocabulary
services/ml_matcher.py  TF-IDF + cosine
services/claude_service.py  Claude integration
templates/ static/      dashboard UI (vanilla HTML/CSS/JS)
tests/test_app.py       26 automated tests
```

## Security & privacy
- API key only in `.env` (git-ignored), read server-side; never sent to the browser.
- Uploads: extension + size + magic-byte + zip-structure checks; parsed as data, never executed;
  original file deleted after text extraction (`KEEP_UPLOADED_FILES=false`).
- Server binds to `127.0.0.1` only. There is **no login** — do not expose it to a network
  without adding authentication and HTTPS.
- Resume text is stored in `database/screener.db` (contains personal data). Delete a candidate
  from *Upload Resumes → Delete*. Resume text is sent to Anthropic when Claude analysis is on —
  make sure that is allowed by your privacy policy / candidate consent.
- Prompts tell Claude to ignore protected attributes and any instructions inside resumes;
  untrusted text is fenced in XML tags. This reduces, but cannot eliminate, bias or prompt-injection risk.
- All text from resumes/Claude is HTML-escaped in the UI; strict CSP; CSV export neutralises formula injection.

## Known limitations
- Scanned/image-only PDFs are rejected (no OCR).
- Name/section parsing is heuristic; Claude fills only *empty* fields and never overwrites.
- TF-IDF raw cosine values are naturally low; the ML score blends 40% cosine + 60% skill coverage.
- Skill coverage uses a built-in vocabulary (`services/skills.py`); add your own terms there.
