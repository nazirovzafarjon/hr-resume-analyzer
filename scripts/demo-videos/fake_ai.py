"""OpenAI-compatible stand-in for the AI provider, for the demo stack only.

The demo API points AI_BASE_URL here, so the recordings show the real
"analyse with AI" flows (vacancy extraction, resume screening) without any
paid API call. Answers are canned Uzbek text shaped by the request: the
vacancy answer matches the requirements file used in the video, and resume
scores come from which required skills the resume text actually mentions.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VACANCY = {
    "company_name": "Navo Digital",
    "position": "Data analitik",
    "description": (
        "Navo Digital mahsulot jamoasiga ma'lumotlar asosida qaror qabul qilishga yordam beradigan "
        "data analitik qidirmoqda. Siz savdo va foydalanuvchi xatti-harakatlari ma'lumotlarini tahlil "
        "qilasiz, dashboardlar yaratasiz va rahbariyat uchun haftalik hisobotlar tayyorlaysiz.\n\n"
        "Vazifalar:\n- SQL orqali ma'lumotlarni yig'ish va tozalash\n"
        "- Power BI'da interaktiv dashboardlar yaratish\n"
        "- A/B testlar natijalarini tahlil qilish\n\n"
        "Biz taklif qilamiz: gibrid format, ta'lim byudjeti, tibbiy sug'urta."
    ),
    "required_skills": "SQL, Python, Power BI, Excel, Statistika, A/B testlar",
    "required_experience": "2+ yil",
    "application_fields": [
        {"key": "full_name", "label": "To'liq ism", "type": "text", "required": True,
         "description": "Ism va familiyangiz.", "options": []},
        {"key": "email", "label": "Email", "type": "email", "required": True,
         "description": "Siz bilan shu manzil orqali bog'lanamiz.", "options": []},
        {"key": "phone", "label": "Telefon raqam", "type": "phone", "required": True,
         "description": "", "options": []},
        {"key": "resume", "label": "Rezyume", "type": "file", "required": True,
         "description": "PDF, DOC, DOCX yoki TXT (10MB gacha).", "options": []},
        {"key": "years_of_experience", "label": "Analitika sohasidagi tajribangiz (yil)", "type": "number",
         "required": True, "description": "", "options": []},
        {"key": "bi_tools", "label": "Qaysi BI vositalari bilan ishlagansiz?", "type": "multi_select",
         "required": True, "description": "Bir nechtasini tanlashingiz mumkin.",
         "options": ["Power BI", "Tableau", "Looker Studio", "Metabase"]},
        {"key": "sql_level", "label": "SQL bilimingiz darajasi", "type": "select", "required": True,
         "description": "", "options": ["Boshlang'ich", "O'rta", "Yuqori"]},
        {"key": "portfolio_or_linkedin_url", "label": "Portfolio yoki GitHub havolasi", "type": "url",
         "required": False, "description": "Dashboard yoki tahlil namunalaringiz.", "options": []},
    ],
}


def _section(text: str, name: str) -> str:
    match = re.search(rf"<<<{name}\n(.*?)\n{name}", text, re.S)
    return match.group(1) if match else ""


def _field(block: str, label: str) -> str:
    match = re.search(rf"^{re.escape(label)}:\s*(.*)$", block, re.M)
    return match.group(1).strip() if match else ""


def analyse_application(prompt: str) -> dict:
    job = _section(prompt, "JOB_REQUIREMENTS")
    form = _section(prompt, "APPLICATION_FORM_DATA")
    resume = _section(prompt, "RESUME")
    skills = [s.strip() for s in _field(job, "Required skills").split(",") if s.strip()]
    experience = _field(job, "Required experience") or "talab qilingan"
    name = (form.splitlines()[0].split(":", 1)[-1].strip() if form else "") or "Nomzod"
    first = name.split()[0]
    years_match = re.search(r"(\d+)\s*yillik", resume)
    years = int(years_match.group(1)) if years_match else 0
    need = int(re.match(r"\d+", experience).group()) if re.match(r"\d+", experience) else 0

    haystack = resume.lower()
    matched = [s for s in skills if s.lower() in haystack]
    missing = [s for s in skills if s not in matched]
    coverage = len(matched) / len(skills) if skills else 0.5
    jitter = int(hashlib.sha256(name.encode()).hexdigest(), 16) % 9 - 4
    score = max(15, min(97, round(30 + coverage * 60 + (8 if years >= need else -6) + jitter)))
    rec = "strong_hire" if score >= 85 else "hire" if score >= 70 else "weak_hire" if score >= 50 else "do_not_hire"
    # The API joins extracted PDF text with spaces, so parse by section words.
    company = re.search(r"Ish tajribasi (.+?) — ", resume)
    company = company.group(1).strip() if company else "oldingi ish joyi"
    bullets = re.findall(r" - (.+?)(?= - | Ko'nikmalar|$)", resume)

    return {
        "match_percentage": score,
        "summary": (
            f"{first} {years} yillik tajribaga ega. Talab qilingan {len(skills)} ta ko'nikmadan "
            f"{len(matched)} tasi rezyumeda tasdiqlangan"
            + (f"; {', '.join(missing)} bo'yicha ma'lumot yo'q." if missing else ".")
            + (" Lavozimga kuchli nomzod, suhbatga taklif qilish tavsiya etiladi." if score >= 80 else
               " Qo'shimcha suhbatda ko'nikmalarini aniqlashtirish tavsiya etiladi.")
        ),
        "matched_requirements": [f"{experience} tajriba"] if years >= need else [],
        "missing_requirements": [] if years >= need else [f"{experience} tajriba (rezyumeda {years} yil)"],
        "matched_skills": matched,
        "missing_skills": missing,
        "strengths": [b.strip() for b in bullets][:3] or [f"{', '.join(matched[:3])} bo'yicha amaliy tajriba"],
        "weaknesses": [f"{', '.join(missing)} bo'yicha tajriba ko'rsatilmagan"] if missing else [],
        "risks": [] if score >= 70 else ["Lavozimga moslashish uchun qo'shimcha vaqt kerak bo'lishi mumkin"],
        "experience_analysis": f"{company} kompaniyasida {years} yil ishlagan. "
        + ("Tajribasi lavozim darajasiga mos." if years >= need else "Tajriba talab qilinganidan kam."),
        "education_analysis": "Oliy ma'lumotli, mutaxassislik lavozimga mos.",
        "relevant_experience": [f"{company} — {years} yil"],
        "relevant_projects": [],
        "ai_recommendation": rec,
    }


def read_cv(prompt: str) -> dict:
    """HR's "upload CV" draft: the owner's name and total experience.

    The name is the CV's first line (the demo CVs start with it). Experience
    runs from the earliest year in the work history to today; with more than
    one job the periods may overlap, so the answer is marked as a guess and
    the CRM shows that field in yellow for HR to check.
    """
    cv = _section(prompt, "CV")
    today = re.search(r'"present" means (\d{4})', prompt)
    this_year = int(today.group(1)) if today else time.gmtime().tm_year
    name = " ".join(cv.split()[:2])
    periods = re.findall(r"\((\d{4})\s*[-–]\s*(?:\d{4}|hozir|present)\)", cv)
    years = this_year - min(int(p) for p in periods) if periods else None
    return {
        "full_name": name or None,
        "full_name_confident": bool(name),
        "years_of_experience": years,
        "years_confident": len(periods) == 1,
    }


def translate(prompt: str) -> dict:
    # The demo answers are already in the form language: return the payload.
    start = prompt.find("{", prompt.find("JSON:"))
    return json.loads(prompt[start:]) if start >= 0 else {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quieter container logs
        print("fake-ai:", fmt % args, flush=True)

    def do_GET(self):  # /models for "test connection"
        self._send({"object": "list", "data": [{"id": "gemini-3.5-flash", "object": "model"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        messages = body.get("messages") or []
        system = next((m["content"] for m in messages if m.get("role") == "system"), "")
        prompt = next((m["content"] for m in messages if m.get("role") == "user"), "")
        if "job vacancy extraction" in system:
            time.sleep(3.0)
            answer = VACANCY
        elif "translate" in system.lower():
            time.sleep(1.0)
            answer = translate(prompt)
        elif "<<<CV" in prompt:
            time.sleep(1.5)
            answer = read_cv(prompt)
        elif "<<<RESUME" in prompt:
            time.sleep(2.5)
            answer = analyse_application(prompt)
        else:
            answer = {"ok": True}
        self._send({
            "id": "demo",
            "object": "chat.completion",
            "model": body.get("model", "gemini-3.5-flash"),
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 600, "total_tokens": 1500},
        })

    def _send(self, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
