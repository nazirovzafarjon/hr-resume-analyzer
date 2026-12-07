"""Compare OpenRouter models on real resumes with YolLab's own CV-analysis prompt.

Every model gets exactly what production sends: the same system prompt, user
prompt, JSON mode, ``reasoning: disabled`` and the same response validation
(``ApplicationAnalysis``). On top of that the request asks OpenRouter to skip
providers that store or train on prompts (``data_collection: deny``), because
resumes are personal data.

Inputs (``--samples``, default ``samples/`` next to this file):

* ``job.txt``                     the vacancy text (required)
* ``*.pdf`` / ``*.docx`` / ``*.txt`` one resume per file
* ``<resume name>.answers.txt``   optional application-form answers for it

Outputs (``--out``, default ``results/`` next to this file):

* ``report.md``  side-by-side table + per-model summary (quality, speed, cost)
* ``raw/``       every request's parsed result or error, for a closer read

Run it in Docker (see README.md); the OpenRouter key comes from the
``OPENROUTER_API_KEY`` environment variable and is never written anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app.core.config import settings
from app.services.ai.application_analyzer import (
    _ANALYSIS_MAX_TOKENS,
    _SYSTEM_PROMPT,
    _parse_analysis_response,
    build_prompt,
)
from app.services.resume_text import (
    _decode_text_file,
    _extract_docx_text,
    _extract_pdf_text,
)

HERE = Path(__file__).resolve().parent
DEFAULT_MODELS = [
    "deepseek/deepseek-v4.1-flash-1017",
    "nvidia/nemotron-3.5-super-vl",
]
URL = "https://openrouter.ai/api/v1/chat/completions"
RESUME_SUFFIXES = {".pdf", ".docx", ".txt"}


@dataclass
class Run:
    model: str
    resume: str
    attempt: int
    ok: bool = False
    error: str = ""
    seconds: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cost: float | None = None
    served_by: str = ""
    analysis: dict[str, Any] = field(default_factory=dict)


def read_resume(path: Path) -> str:
    content = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        text = _extract_pdf_text(content)
    elif suffix == ".docx":
        text = _extract_docx_text(content)
    else:
        text = _decode_text_file(content)
    return " ".join(text.split())[: settings.APPLICATION_RESUME_MAX_CHARS]


def load_samples(folder: Path) -> tuple[str, list[tuple[str, str, str]]]:
    job_file = folder / "job.txt"
    if not job_file.is_file():
        sys.exit(f"Missing {job_file} - put the vacancy text there.")
    job = job_file.read_text(encoding="utf-8")

    resumes = []
    for path in sorted(folder.iterdir()):
        if path.name == "job.txt" or path.name.endswith(".answers.txt"):
            continue
        if path.suffix.lower() not in RESUME_SUFFIXES:
            continue
        text = read_resume(path)
        if not text:
            print(f"  ! {path.name}: no readable text (scanned image?) - skipped")
            continue
        answers_file = folder / f"{path.stem}.answers.txt"
        answers = answers_file.read_text(encoding="utf-8") if answers_file.is_file() else ""
        resumes.append((path.name, text, answers))
    if not resumes:
        sys.exit(f"No readable resumes (.pdf/.docx/.txt) in {folder}.")
    return job, resumes


def build_payload(model: str, prompt: str, providers: list[str] | None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": _ANALYSIS_MAX_TOKENS,
        "response_format": {"type": "json_object"},
        "reasoning": {"enabled": False},
        "usage": {"include": True},
        "provider": {"data_collection": "deny"},
    }
    if providers:
        payload["provider"]["order"] = providers
    return payload


def call(client: httpx.Client, key: str, model: str, prompt: str, providers: list[str] | None, run: Run) -> None:
    started = time.perf_counter()
    try:
        response = client.post(
            URL,
            headers={
                "Authorization": f"Bearer {key}",
                "X-Title": "YolLab model comparison",
            },
            json=build_payload(model, prompt, providers),
        )
    except httpx.HTTPError as exc:
        run.error = f"network: {exc.__class__.__name__}"
        return
    finally:
        run.seconds = time.perf_counter() - started

    try:
        body = response.json()
    except ValueError:
        run.error = f"HTTP {response.status_code}: not JSON"
        return
    if response.status_code != 200 or "error" in body:
        message = (body.get("error") or {}).get("message", "") if isinstance(body, dict) else ""
        run.error = f"HTTP {response.status_code}: {message[:160]}"
        return

    usage = body.get("usage") or {}
    run.prompt_tokens = usage.get("prompt_tokens") or 0
    run.completion_tokens = usage.get("completion_tokens") or 0
    run.reasoning_tokens = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    run.cost = usage.get("cost")
    run.served_by = body.get("provider", "")

    choice = (body.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content") or ""
    if choice.get("finish_reason") == "length":
        run.error = "cut off at max_tokens (reasoning or a too-long answer)"
        return
    try:
        analysis = _parse_analysis_response(content, model)
    except Exception as exc:  # the app's own validation errors
        run.error = f"invalid answer: {exc}"
        return
    run.ok = True
    run.analysis = analysis.model_dump(mode="json")


def short(model: str) -> str:
    return model.split("/")[-1]


def cell(runs: list[Run]) -> str:
    good = [r for r in runs if r.ok]
    if not good:
        return "❌ " + (runs[0].error if runs else "")
    scores = [r.analysis.get("match_percentage") for r in good]
    rec = good[0].analysis.get("ai_recommendation", "")
    failed = len(runs) - len(good)
    note = f" ({failed} failed)" if failed else ""
    return f"{'/'.join(str(round(s)) for s in scores)}% · {rec}{note}"


def write_report(out: Path, models: list[str], resumes: list[str], runs: list[Run], attempts: int) -> Path:
    lines = [
        "# Model comparison",
        "",
        f"{len(resumes)} resume(s), {attempts} run(s) per model per resume. "
        "Cells: match % of each run · recommendation of the first run.",
        "",
        "| Resume | " + " | ".join(short(m) for m in models) + " |",
        "|---|" + "---|" * len(models),
    ]
    for name in resumes:
        row = [cell([r for r in runs if r.model == m and r.resume == name]) for m in models]
        lines.append(f"| {name} | " + " | ".join(row) + " |")

    lines += [
        "",
        "## Per model",
        "",
        "| Model | Valid answers | Avg time | Avg tokens in/out | Avg cost per CV | "
        "Cost per 1000 CVs | Score spread between runs | Served by |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for model in models:
        mine = [r for r in runs if r.model == model]
        good = [r for r in mine if r.ok]
        costs = [r.cost for r in good if r.cost is not None]
        avg_cost = statistics.mean(costs) if costs else None
        spreads = []
        for name in resumes:
            scores = [r.analysis["match_percentage"] for r in good if r.resume == name]
            if len(scores) > 1:
                spreads.append(max(scores) - min(scores))
        lines.append(
            "| {m} | {ok}/{n} | {t:.1f}s | {pin:.0f} / {pout:.0f}{rsn} | {c} | {k} | {s} | {by} |".format(
                m=short(model),
                ok=len(good),
                n=len(mine),
                t=statistics.mean(r.seconds for r in mine) if mine else 0,
                pin=statistics.mean(r.prompt_tokens for r in good) if good else 0,
                pout=statistics.mean(r.completion_tokens for r in good) if good else 0,
                rsn=" (reasoning!)" if any(r.reasoning_tokens for r in good) else "",
                c=f"${avg_cost:.5f}" if avg_cost is not None else "?",
                k=f"${avg_cost * 1000:.2f}" if avg_cost is not None else "?",
                s=f"±{statistics.mean(spreads):.0f} pts" if spreads else "-",
                by=", ".join(sorted({r.served_by for r in good if r.served_by})) or "-",
            )
        )

    errors = [r for r in runs if not r.ok]
    if errors:
        lines += ["", "## Errors", ""]
        lines += [f"- {short(r.model)} · {r.resume} · run {r.attempt}: {r.error}" for r in errors]

    lines += [
        "",
        "## What to check by hand",
        "",
        "Open `raw/` and, for a few resumes, read each model's `summary`, "
        "`strengths` and `missing_requirements`: are they correct, in sensible "
        "language, and free of invented facts? Numbers above only show cost, "
        "speed and stability, not whether the judgement is right.",
    ]
    report = out / "report.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS, help="OpenRouter model IDs to compare")
    parser.add_argument("--runs", type=int, default=2, help="runs per model per resume, to see how stable the score is")
    parser.add_argument(
        "--providers", nargs="+", help="preferred OpenRouter provider slugs, e.g. deepinfra coreweave together"
    )
    parser.add_argument("--samples", type=Path, default=HERE / "samples")
    parser.add_argument("--out", type=Path, default=HERE / "results")
    args = parser.parse_args()

    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        sys.exit("Set OPENROUTER_API_KEY (your OpenRouter key) first.")

    job, resumes = load_samples(args.samples)
    raw_dir = args.out / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    total = len(args.models) * len(resumes) * args.runs
    print(f"{len(resumes)} resume(s) x {len(args.models)} model(s) x {args.runs} run(s) = {total} requests")

    runs: list[Run] = []
    with httpx.Client(timeout=120) as client:
        for name, text, answers in resumes:
            prompt = build_prompt(job, answers, text)
            for model in args.models:
                for attempt in range(1, args.runs + 1):
                    run = Run(model=model, resume=name, attempt=attempt)
                    call(client, key, model, prompt, args.providers, run)
                    runs.append(run)
                    status = f"{run.analysis['match_percentage']}%" if run.ok else f"ERROR {run.error}"
                    print(f"  {name} · {short(model)} · run {attempt}: {status} ({run.seconds:.1f}s)")
                    raw_file = raw_dir / f"{Path(name).stem}__{short(model)}__{attempt}.json"
                    raw_file.write_text(json.dumps(run.__dict__, ensure_ascii=False, indent=2), encoding="utf-8")

    report = write_report(args.out, args.models, [n for n, _, _ in resumes], runs, args.runs)
    print(f"\nReport: {report}")


if __name__ == "__main__":
    main()
