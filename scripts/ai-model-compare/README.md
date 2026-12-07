# AI model comparison

Runs YolLab's own CV-analysis prompt against several OpenRouter models on real
resumes, then writes a side-by-side report: match %, recommendation, how many
answers were valid JSON, speed, tokens, real cost per CV (as billed by
OpenRouter) and how much the score moves between two runs of the same resume.

Requests ask OpenRouter for providers that do not store or train on prompts
(`data_collection: deny`), because resumes are personal data. `samples/` and
`results/` are git-ignored.

## 1. Put the inputs in `samples/`

- `job.txt`: the vacancy text (required)
- resumes: `.pdf`, `.docx` or `.txt`, one per file (10–20 is a good test;
  mix Uzbek, Russian and English, strong and weak candidates)
- optional `<resume name>.answers.txt`: that applicant's form answers

Scanned (image-only) PDFs have no text and are skipped, as in the app.

## 2. Run (PowerShell, from the repository root)

```powershell
$env:OPENROUTER_API_KEY = "sk-or-..."
```

```powershell
docker run --rm -e OPENROUTER_API_KEY -e PYTHONPATH=/app -v "${PWD}/backend:/app" -v "${PWD}/scripts/ai-model-compare:/work" hr-resume-analyzer-api python /work/compare_models.py
```

Defaults: `deepseek/deepseek-v4.1-flash-1017` and
`nvidia/nemotron-3.5-super-vl`, 2 runs each. Options go at the end:

- `--models a/b c/d e/f`: other OpenRouter model IDs
- `--runs 1`: fewer requests (no stability column)
- `--providers deepinfra coreweave together`: preferred providers

Cost: about $0.002–0.005 per request, so 20 resumes × 2 models × 2 runs is
roughly $0.20–0.40.

## 3. Read the result

`results/report.md` has the tables. The numbers only show cost, speed and
stability; for quality, open a few files in `results/raw/` and check that
`summary`, `strengths` and `missing_requirements` are correct and do not
invent anything.
