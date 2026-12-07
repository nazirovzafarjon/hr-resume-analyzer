"""Seed the isolated demo database used to record the YolLab feature videos.

Runs inside the API image against DATABASE_URL (the ``yollab_demo`` database,
never the preview one). Everything is fictional: the company, the HR user and
every candidate. Re-running wipes the demo HR user's data and seeds it again.

    python /demo/seed.py            # prints the demo login on success
"""

from __future__ import annotations

import os
import random
import secrets
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, "/app")

from app.core.database import SessionLocal  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models.application import (  # noqa: E402
    SOURCE_HR_UPLOAD,
    AnalysisStatus,
    Application,
    ApplicationStatus,
    HiringStatus,
)
from app.models.application import InterviewStatus as AppInterviewStatus  # noqa: E402
from app.models.application_form import ApplicationForm, ApplicationResponse  # noqa: E402
from app.models.application_status_history import ApplicationStatusHistory  # noqa: E402
from app.models.interview import Interview, InterviewStatus  # noqa: E402
from app.models.job import Job  # noqa: E402
from app.models.job_draft import JobDraft  # noqa: E402
from app.models.notification import Notification  # noqa: E402
from app.models.user import User  # noqa: E402
from app.schemas.job_draft import JobDraftData  # noqa: E402
from app.schemas.notifications import NotificationType  # noqa: E402
from reportlab import rl_config  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

# The API's PDF reader handles FlateDecode streams but not ASCII85, which
# reportlab adds by default.
rl_config.useA85 = 0

DEMO_EMAIL = os.environ.get("DEMO_EMAIL", "demo@yollab.uz")
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "")
COMPANY = "Navo Digital"
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", "/app/uploads"))
TASHKENT = timedelta(hours=5)

rng = random.Random(20261130)
NOW = datetime.now(UTC).replace(second=0, microsecond=0)

# --------------------------------------------------------------------------
# Jobs
# --------------------------------------------------------------------------

JOBS = [
    {
        "key": "python",
        "position": "Senior Python dasturchi",
        "skills": ["Python", "FastAPI", "PostgreSQL", "Docker", "Redis", "Celery", "REST API", "Git"],
        "experience": "4+ yil",
        "count": 15,
        "description": (
            "Navo Digital to'lov va logistika platformalari uchun backend jamoasini kengaytirmoqda. "
            "Siz yuqori yuklamali API xizmatlarini loyihalaysiz, kod sifatiga mas'ul bo'lasiz "
            "va junior dasturchilarga mentorlik qilasiz.\n\n"
            "Vazifalar:\n- FastAPI asosida mikroxizmatlar yozish\n- PostgreSQL so'rovlarini optimallashtirish\n"
            "- CI/CD va Docker infratuzilmasini qo'llab-quvvatlash\n\n"
            "Biz taklif qilamiz: gibrid format, raqobatbardosh maosh, tibbiy sug'urta."
        ),
    },
    {
        "key": "frontend",
        "position": "Frontend dasturchi (React)",
        "skills": ["React", "TypeScript", "Tailwind CSS", "REST API", "Git", "Jest"],
        "experience": "2+ yil",
        "count": 11,
        "description": (
            "Mijozlar kabineti va ichki CRM interfeyslarini React va TypeScript'da yaratadigan "
            "dasturchi qidiryapmiz. Dizaynerlar bilan yaqin hamkorlik, toza komponentlar va testlar."
        ),
    },
    {
        "key": "sales",
        "position": "Sotuv menejeri (B2B)",
        "skills": ["B2B savdo", "CRM", "Muzokaralar", "Rus tili", "Ingliz tili", "Taqdimot"],
        "experience": "2+ yil",
        "count": 9,
        "description": (
            "Korporativ mijozlar bilan ishlash, yangi shartnomalar tuzish va savdo voronkasini "
            "boshqarish. Oylik bonus tizimi va karyera o'sishi."
        ),
    },
    {
        "key": "smm",
        "position": "SMM mutaxassisi",
        "skills": ["Instagram", "Telegram", "Kontent reja", "Canva", "Target reklama", "Copywriting"],
        "experience": "1+ yil",
        "count": 7,
        "description": "Brendimiz ijtimoiy tarmoqlarini yuritish, kontent reja va reklama kampaniyalari.",
    },
    {
        "key": "design",
        "position": "UI/UX dizayner",
        "skills": ["Figma", "Prototiplash", "Dizayn tizimi", "UX tadqiqot", "Mobil dizayn"],
        "experience": "3+ yil",
        "count": 6,
        "description": "Mobil ilova va web mahsulotlarimiz uchun foydalanuvchi tajribasini loyihalash.",
    },
    {
        "key": "accounting",
        "position": "Bosh buxgalter",
        "skills": ["1C: Buxgalteriya", "Soliq hisoboti", "Excel", "MHXS", "Ish haqi hisobi"],
        "experience": "5+ yil",
        "count": 5,
        "description": "Kompaniya moliyaviy hisobini yuritish, soliq va statistik hisobotlarni topshirish.",
    },
]

FIRST_F = ["Aziza", "Madina", "Nilufar", "Sevara", "Kamola", "Dildora", "Gulnoza", "Zarina", "Malika",
           "Shahnoza", "Feruza", "Mohira", "Nodira", "Laylo", "Ozoda", "Sabina", "Iroda", "Munisa"]
FIRST_M = ["Javohir", "Sardor", "Bekzod", "Jasur", "Otabek", "Sherzod", "Doniyor", "Ulug'bek", "Akmal",
           "Bobur", "Shohruh", "Islom", "Temur", "Farrux", "Rustam", "Asadbek", "Nodir", "Sanjar", "Kamron"]
LAST = ["Rahimov", "Karimov", "Toshmatov", "Yusupov", "Ismoilov", "Abdullayev", "Nazarov", "Saidov",
        "Ergashev", "Qodirov", "Mirzayev", "Xolmatov", "Sobirov", "Aliyev", "Hasanov", "Normatov",
        "Usmonov", "Jo'rayev", "Tursunov", "Rasulov", "Sultonov", "Mahmudov", "Olimov", "Fayzullayev"]

UNIVERSITIES = [
    "Toshkent axborot texnologiyalari universiteti (TATU)",
    "O'zbekiston Milliy universiteti",
    "Inha universiteti (Toshkent)",
    "Westminster xalqaro universiteti (Toshkent)",
    "Toshkent davlat iqtisodiyot universiteti",
    "Samarqand davlat universiteti",
]
PREV_COMPANIES = ["Uzum", "Kapitalbank IT", "EPAM", "Click", "Payme", "Artel", "Beeline IT", "Express24",
                  "IT Park rezidenti startap", "Yandex Go", "Korzinka", "Hamkorbank"]
CITIES = ["Toshkent", "Toshkent", "Toshkent", "Samarqand", "Namangan", "Buxoro"]

# Pipeline status mix per job (counts sum to the job's application count).
STATUS_PLAN = {
    "python": ["hired", "interview", "interview", "interview", "shortlisted", "shortlisted", "reviewing",
               "reviewing", "rejected", "rejected", "new", "new", "new", "new", "new"],
    "frontend": ["interview", "interview", "shortlisted", "shortlisted", "reviewing", "reviewing",
                 "rejected", "new", "new", "new", "hired"],
    "sales": ["hired", "interview", "shortlisted", "reviewing", "reviewing", "rejected", "rejected", "new", "new"],
    "smm": ["interview", "shortlisted", "reviewing", "rejected", "new", "new", "new"],
    "design": ["interview", "shortlisted", "reviewing", "rejected", "new", "new"],
    "accounting": ["shortlisted", "reviewing", "rejected", "new", "new"],
}

# Hand-written stars of the Python vacancy (the AI-analysis video opens them).
HEROES = {
    "python": [
        {
            "name": "Aziza Rahimova", "gender": "f", "score": 94, "years": 6, "status": "interview", "days_ago": 9,
            "company": "Uzum", "university": UNIVERSITIES[2],
            "summary": (
                "Aziza 6 yillik backend tajribaga ega, shundan 3 yili yuqori yuklamali to'lov tizimida "
                "FastAPI va PostgreSQL bilan ishlagan. Vakansiyadagi barcha asosiy talablarga mos keladi, "
                "jamoani boshqarish tajribasi ham bor. Texnik intervyuga taklif qilish tavsiya etiladi."
            ),
            "strengths": [
                "FastAPI'da kuniga 2 mln so'rovga xizmat qiluvchi API'ni loyihalagan",
                "PostgreSQL so'rovlarini optimallashtirib javob vaqtini 40% qisqartirgan",
                "4 kishilik backend jamoasiga texnik rahbarlik qilgan",
                "Docker va GitLab CI orqali avtomatik deploy jarayonini qurgan",
            ],
            "weaknesses": ["Kubernetes bilan ishlash tajribasi rezyumeda ko'rsatilmagan"],
            "risks": ["Hozirgi ish joyidan chiqish uchun 1 oylik ogohlantirish muddati bor"],
            "projects": [
                "Uzum Market to'lov shlyuzi — FastAPI, PostgreSQL, Redis",
                "Ochiq manbali FastAPI rate-limiter kutubxonasi (GitHub, 300+ yulduz)",
            ],
            "missing": [],
        },
        {
            "name": "Bekzod Ismoilov", "gender": "m", "score": 86, "years": 5, "status": "hired", "days_ago": 26,
            "company": "Click", "university": UNIVERSITIES[0],
            "summary": (
                "Bekzod 5 yil davomida fintech loyihalarda Python backend dasturchisi bo'lib ishlagan. "
                "Celery va Redis bilan fon vazifalarini qurishda kuchli. Talablarning aksariyatiga mos."
            ),
            "strengths": [
                "Click ilovasida Celery asosidagi bildirishnomalar tizimini yozgan",
                "Redis keshlash orqali yuklamani 3 baravar kamaytirgan",
                "Kod review madaniyatini joriy qilgan",
            ],
            "weaknesses": ["Jamoani boshqarish tajribasi cheklangan"],
            "risks": [],
            "projects": ["Click bildirishnomalar xizmati — Celery, Redis, PostgreSQL"],
            "missing": ["Git"],
        },
        {
            "name": "Sardor Yusupov", "gender": "m", "score": 58, "years": 2, "status": "reviewing", "days_ago": 6,
            "company": "IT Park rezidenti startap", "university": UNIVERSITIES[5],
            "summary": (
                "Sardor 2 yillik tajribaga ega Django dasturchisi. Python asoslari mustahkam, ammo FastAPI, "
                "Celery va yuqori yuklamali tizimlar bilan tajribasi yo'q. Vakansiya talab qilgan 4+ yillik "
                "tajribadan kam."
            ),
            "strengths": ["Django REST Framework bo'yicha amaliy tajriba", "Tez o'rganuvchan, sertifikatlari bor"],
            "weaknesses": ["Tajriba talab qilinganidan 2 yil kam", "Docker faqat lokal muhitda ishlatilgan"],
            "risks": ["Senior darajadagi mas'uliyatga hali tayyor bo'lmasligi mumkin"],
            "projects": ["Onlayn do'kon uchun Django backend"],
            "missing": ["FastAPI", "Celery", "Redis"],
        },
        {
            # Arrived this morning and not analysed yet: the AI-analysis video
            # runs the analysis on this one live.
            "name": "Jasur Qodirov", "gender": "m", "score": 0, "years": 5, "status": "new",
            "days_ago": 0.15, "unanalyzed": True,
            "company": "Express24", "university": UNIVERSITIES[0],
            "strengths": [
                "FastAPI va PostgreSQL asosida buyurtmalar xizmatini noldan qurgan",
                "Redis va Celery bilan kuryerlarga real vaqt bildirishnomalarini yo'lga qo'ygan",
                "Docker va GitHub Actions orqali CI/CD jarayonini sozlagan",
            ],
            "missing": ["Git"],
        },
    ],
}

RECOMMENDATION_BY_SCORE = [
    (85, "strong_hire"),
    (70, "hire"),
    (50, "weak_hire"),
    (0, "do_not_hire"),
]

# Generic per-job strengths/weaknesses used for the generated candidates.
STRENGTHS = {
    "python": ["Python'da toza va testlangan kod yozadi", "REST API loyihalash tajribasi bor",
               "PostgreSQL indekslari va so'rov rejalarini tushunadi", "Docker bilan deploy qilgan"],
    "frontend": ["React hook'lari va holat boshqaruvini yaxshi biladi",
                 "TypeScript bilan tiplangan komponentlar yozadi",
                 "Responsive interfeyslar portfoliosi bor", "Jest bilan unit testlar yozgan"],
    "sales": ["Korporativ mijozlar bilan muzokara tajribasi bor", "Rus va ingliz tillarida erkin so'zlashadi",
              "Oylik savdo rejasini doimiy bajargan", "CRM'da voronka yuritishni biladi"],
    "smm": ["Instagram sahifani 0 dan 25 ming obunachigacha o'stirgan", "Kontent reja tuzishda tizimli",
            "Target reklamada CPL ni kamaytirgan", "Canva va CapCut'da tez ishlaydi"],
    "design": ["Figma'da dizayn tizimi yaratgan", "Mobil ilovalar uchun kuchli portfolio",
               "Foydalanuvchi intervyulari o'tkazgan", "Prototiplarni tez tayyorlaydi"],
    "accounting": ["1C: Buxgalteriya'da erkin ishlaydi", "Soliq hisobotlarini o'z vaqtida topshirgan",
                   "MHXS bo'yicha sertifikati bor", "Excel'da murakkab hisob-kitoblar qiladi"],
}
WEAKNESSES = ["Talab qilingan tajriba yillari to'liq emas", "Jamoada ishlash tajribasi haqida ma'lumot kam",
              "Rezyumeda aniq natijalar (raqamlar) ko'rsatilmagan", "Ingliz tili darajasi ko'rsatilmagan"]


def recommendation(score: float) -> str:
    for threshold, rec in RECOMMENDATION_BY_SCORE:
        if score >= threshold:
            return rec
    return "do_not_hire"


def unique_names(count: int, used: set[str]) -> list[tuple[str, str]]:
    names = []
    while len(names) < count:
        gender = rng.choice("fm")
        first = rng.choice(FIRST_F if gender == "f" else FIRST_M)
        last = rng.choice(LAST)
        if gender == "f":
            last = last + "a"
        full = f"{first} {last}"
        if full in used:
            continue
        used.add(full)
        names.append((full, gender))
    return names


def email_for(name: str) -> str:
    first, last = name.lower().replace("'", "").split(" ", 1)
    return f"{first}.{last}@example.com"


def phone() -> str:
    return f"+998 9{rng.choice('01345789')} {rng.randint(100, 999)} {rng.randint(10, 99)} {rng.randint(10, 99)}"


def write_resume_pdf(path: Path, cand: dict, job: dict) -> None:
    """A one-page CV so 'open resume' in the videos shows a real document."""
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4
    c.setFillColorRGB(0.07, 0.36, 0.33)
    c.rect(0, height - 120, width, 120, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 24)
    c.drawString(50, height - 65, cand["name"])
    c.setFont("Helvetica", 12)
    c.drawString(50, height - 88, f"{job['position']}  |  {cand['city']}  |  {cand['email']}  |  {cand['phone']}")
    y = height - 160
    c.setFillColorRGB(0.1, 0.1, 0.1)

    def section(title: str, lines: list[str]) -> None:
        nonlocal y
        c.setFont("Helvetica-Bold", 13)
        c.setFillColorRGB(0.07, 0.36, 0.33)
        c.drawString(50, y, title)
        y -= 6
        c.line(50, y, width - 50, y)
        y -= 18
        c.setFont("Helvetica", 11)
        c.setFillColorRGB(0.1, 0.1, 0.1)
        for line in lines:
            c.drawString(58, y, line)
            y -= 16
        y -= 10

    section("Qisqacha", [f"{cand['years']} yillik tajriba. {job['position']} lavozimiga da'vogar."])
    section("Ish tajribasi", cand.get("history") or [
        f"{cand['company']} — {job['position'].split(' (')[0]} ({NOW.year - cand['years']} – hozir)",
        *[f"- {s}" for s in cand["strengths"][:3]],
    ])
    section("Ko'nikmalar", [", ".join(cand["matched"] or job["skills"][:2])])
    section("Ta'lim", [cand["university"]])
    section("Tillar", ["O'zbek (ona tili), Rus (erkin), Ingliz (B2)"])
    c.showPage()
    c.save()


def form_fields() -> list[dict]:
    def fld(i: int, key: str, label: str, ftype: str, required: bool, desc: str = "", options=None):
        return {"id": f"fld_demo{i:02d}{key[:6]}", "key": key, "label": label, "type": ftype,
                "required": required, "description": desc, "options": options or [], "order": i}

    return [
        fld(0, "full_name", "To'liq ism", "text", True, "Ism va familiyangiz."),
        fld(1, "email", "Email", "email", True, "Siz bilan shu manzil orqali bog'lanamiz."),
        fld(2, "phone", "Telefon raqam", "phone", True),
        fld(3, "resume", "Rezyume", "file", True, "PDF, DOC, DOCX yoki TXT (10MB gacha)."),
        fld(4, "years_of_experience", "Tajriba (yil)", "number", True),
        fld(5, "work_format", "Qaysi formatda ishlashni xohlaysiz?", "select", True, "",
            ["Ofisda", "Gibrid", "Masofaviy"]),
        fld(6, "github_url", "GitHub profili", "url", False, "Masalan: https://github.com/username"),
        fld(7, "linkedin_url", "LinkedIn profili", "url", False, "Masalan: https://www.linkedin.com/in/username"),
        fld(8, "motivation", "Nega aynan Navo Digital?", "textarea", False),
    ]


def handle(email: str) -> str:
    return email.split("@")[0].replace(".", "-")


# Jobs whose candidates usually share a GitHub profile.
GITHUB_JOBS = {"python", "frontend", "design"}


MOTIVATIONS = [
    "Mahsulotlaringizdan o'zim ham foydalanaman va jamoangizda o'sishni xohlayman.",
    "Katta yuklamali tizimlarda ishlash va kuchli jamoadan o'rganish imkoniyati uchun.",
    "Kompaniyangiz madaniyati va gibrid ish formati menga juda mos keladi.",
    "O'z tajribamni real mijozlarga foyda keltiradigan loyihada qo'llamoqchiman.",
]


def created_time(index: int, total: int) -> datetime:
    """Spread submissions over ~9 weeks with more in recent days (growth trend)."""
    frac = (index + rng.random()) / total
    days_ago = 0.3 + 62 * (1 - frac) ** 1.3
    hour = rng.randint(4, 14)  # 09:00–19:00 Tashkent
    t = NOW - timedelta(days=days_ago)
    return t.replace(hour=hour, minute=rng.randint(0, 59))


def main() -> None:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == DEMO_EMAIL).one_or_none()
        if user:
            for job in db.query(Job).filter(Job.owner_id == user.id).all():
                db.delete(job)
            db.query(Interview).filter(Interview.hr_id == user.id).delete()
            db.query(Notification).filter(Notification.user_id == user.id).delete()
            db.query(JobDraft).filter(JobDraft.owner_id == user.id).delete()
            db.commit()
        else:
            user = User(email=DEMO_EMAIL, full_name="Dilnoza Karimova", is_active=True)
            db.add(user)
        user.hashed_password = hash_password(DEMO_PASSWORD)
        user.is_email_verified = True
        user.is_superuser = False
        user.created_at = NOW - timedelta(days=90)
        db.commit()
        db.refresh(user)

        used: set[str] = {h["name"] for hs in HEROES.values() for h in hs}
        all_apps: list[tuple[Application, str, dict]] = []

        for j_index, spec in enumerate(JOBS):
            job = Job(
                public_id=uuid.uuid4(),
                owner_id=user.id,
                company_name=COMPANY,
                position=spec["position"],
                description=spec["description"],
                required_skills=", ".join(spec["skills"]),
                required_experience=spec["experience"],
                leads_count=spec["count"],
                created_at=NOW - timedelta(days=66 - j_index * 4),
            )
            db.add(job)
            db.flush()
            form = ApplicationForm(job_id=job.id, public_token=secrets.token_urlsafe(24),
                                   fields=form_fields(), language="uz")
            db.add(form)
            db.flush()

            heroes = HEROES.get(spec["key"], [])
            others = unique_names(spec["count"] - len(heroes), used)
            statuses = list(STATUS_PLAN[spec["key"]])
            # Heroes take their own statuses out of the plan.
            for h in heroes:
                statuses.remove(h["status"])
            # Older submissions are further down the pipeline; the newest are "new".
            rank = {"hired": 0, "rejected": 1, "interview": 2, "shortlisted": 3, "reviewing": 4, "new": 5}
            statuses.sort(key=lambda st: rank[st] + rng.random() * 1.6)
            times = sorted(created_time(i, len(statuses)) for i in range(len(statuses)))

            candidates = []
            for h in heroes:
                candidates.append({**h, "hero": True})
            for (name, gender), status, when in zip(others, statuses, times):
                base = {"hired": 84, "interview": 80, "shortlisted": 74, "reviewing": 64,
                        "rejected": 38, "new": 66}[status]
                score = max(18, min(97, base + rng.randint(-14, 12)))
                candidates.append({
                    "name": name, "gender": gender, "score": score, "status": status,
                    "years": rng.randint(1, 8), "company": rng.choice(PREV_COMPANIES),
                    "university": rng.choice(UNIVERSITIES), "created": when,
                })

            for c_index, cand in enumerate(candidates):
                skills = spec["skills"]
                if "missing" in cand:
                    missing = [s for s in cand["missing"] if s in skills]
                else:
                    n_missing = round(len(skills) * (1 - cand["score"] / 100) * 0.9)
                    missing = rng.sample(skills, k=min(len(skills) - 1, max(0, n_missing)))
                matched = [s for s in skills if s not in missing]
                cand.setdefault("strengths", rng.sample(STRENGTHS[spec["key"]], k=3))
                cand.setdefault("weaknesses", rng.sample(WEAKNESSES, k=1 if cand["score"] > 75 else 2))
                cand.setdefault("risks", [] if cand["score"] > 70 else [
                    "Lavozim talablariga moslashish uchun vaqt kerak bo'lishi mumkin"])
                cand.setdefault("projects", [])
                cand["matched"] = matched
                cand["email"] = email_for(cand["name"])
                cand["phone"] = phone()
                cand["city"] = rng.choice(CITIES)
                rec = recommendation(cand["score"])
                cand.setdefault("summary", (
                    f"{cand['name'].split()[0]} {cand['years']} yillik tajribaga ega. "
                    f"{len(skills)} ta talab qilingan ko'nikmadan {len(matched)} tasi rezyumeda tasdiqlangan"
                    + (f", {', '.join(missing)} bo'yicha tajriba ko'rsatilmagan." if missing else ".")
                ))

                created = cand.get("created") or NOW - timedelta(days=cand["days_ago"])
                if not cand.get("created") and cand["days_ago"] >= 1:
                    created = created.replace(hour=6, minute=12)
                stored = f"resumes/{uuid.uuid4().hex}.pdf"
                write_resume_pdf(UPLOAD_DIR / stored, cand, spec)

                status = ApplicationStatus(cand["status"])
                analyzed = not cand.get("unanalyzed") and (status != ApplicationStatus.NEW or rng.random() < 0.45)
                details = None
                if analyzed:
                    enough = cand["years"] >= int(spec["experience"][0])
                    details = {
                        "match_percentage": float(cand["score"]),
                        "summary": cand["summary"],
                        "matched_requirements": [f"{spec['experience']} tajriba"] if enough else [],
                        "missing_requirements": [] if enough else [
                            f"{spec['experience']} tajriba (rezyumeda {cand['years']} yil)"],
                        "matched_skills": matched,
                        "missing_skills": missing,
                        "strengths": cand["strengths"],
                        "weaknesses": cand["weaknesses"],
                        "risks": cand["risks"],
                        "experience_analysis": (
                            f"{cand['company']} kompaniyasida {cand['years']} yil ishlagan. "
                            + ("Tajribasi lavozim darajasiga to'liq mos keladi." if cand["score"] >= 75
                               else "Tajribasi qisman mos, qo'shimcha suhbatda aniqlashtirish kerak.")
                        ),
                        "education_analysis": f"{cand['university']} bitiruvchisi. Mutaxassislik lavozimga mos.",
                        "relevant_experience": [
                            f"{cand['company']} — {spec['position'].split(' (')[0]}, {cand['years']} yil"],
                        "relevant_projects": cand["projects"],
                        "ai_recommendation": rec,
                        "resume_text_available": True,
                        "analyzed_at": (created + timedelta(minutes=2)).isoformat(),
                        "model": "gemini-3.5-flash",
                    }

                app = Application(
                    job_id=job.id,
                    name=cand["name"],
                    email=cand["email"],
                    resume_path=stored,
                    ai_score=float(cand["score"]) if analyzed else 0.0,
                    ai_analysis_details=details,
                    application_status=status,
                    analysis_status=AnalysisStatus.COMPLETED if analyzed else AnalysisStatus.NEW,
                    hiring_status=HiringStatus(rec) if analyzed else HiringStatus.HIRE,
                    interview_status=AppInterviewStatus.NOT_COMPLETED,
                    created_at=created,
                    submitted_at=created,
                )
                if status in (ApplicationStatus.SHORTLISTED, ApplicationStatus.INTERVIEW, ApplicationStatus.HIRED):
                    app.candidate_at = created + timedelta(days=1, hours=2)
                if status == ApplicationStatus.INTERVIEW:
                    app.interview_status = AppInterviewStatus.IN_PROCESS
                if status == ApplicationStatus.HIRED:
                    app.interview_status = AppInterviewStatus.COMPLETED
                db.add(app)
                db.flush()

                github = spec["key"] in GITHUB_JOBS and (cand.get("hero") or rng.random() < 0.6)
                db.add(ApplicationResponse(application_id=app.id, created_at=created, responses=[
                    {"field_id": f["id"], "key": f["key"], "label": f["label"], "type": f["type"], "value": v}
                    for f, v in zip(form_fields(), [
                        cand["name"], cand["email"], cand["phone"], stored, str(cand["years"]),
                        rng.choice(["Gibrid", "Ofisda", "Masofaviy", "Gibrid"]),
                        f"https://github.com/{handle(cand['email'])}" if github else "",
                        f"https://www.linkedin.com/in/{handle(cand['email'])}",
                        rng.choice(MOTIVATIONS),
                    ])
                ]))

                # Status history walks the pipeline up to the current status.
                path = {"new": ["new"], "reviewing": ["new", "reviewing"],
                        "shortlisted": ["new", "reviewing", "shortlisted"],
                        "interview": ["new", "reviewing", "shortlisted", "interview"],
                        "hired": ["new", "reviewing", "shortlisted", "interview", "hired"],
                        "rejected": ["new", "reviewing", "rejected"]}[status.value]
                for step, st in enumerate(path):
                    when = min(NOW, created + timedelta(days=step, hours=step * 3))
                    db.add(ApplicationStatusHistory(application_id=app.id, status=st, created_at=when))
                all_apps.append((app, spec["key"], cand))

        db.commit()

        # Interviews: upcoming this week for "interview", completed for "hired".
        interviewers = ["Dilnoza Karimova", "Javohir Tursunov (Tech Lead)", "Malika Saidova (HR direktor)"]
        slot_hours = [10, 11, 14, 15, 16]
        upcoming = [a for a in all_apps if a[0].application_status == ApplicationStatus.INTERVIEW]
        upcoming.sort(key=lambda a: -a[2]["score"])
        for i, (app, key, cand) in enumerate(upcoming):
            day = NOW + TASHKENT
            local = (day + timedelta(days=1 + i // 2)).replace(
                hour=slot_hours[i % len(slot_hours)], minute=0 if i % 2 == 0 else 30)
            db.add(Interview(
                candidate_id=app.id, hr_id=user.id,
                interviewer=interviewers[0] if key != "python" else interviewers[1],
                scheduled_at=local - TASHKENT, duration_minutes=45 if i % 3 else 60,
                status=InterviewStatus.UPCOMING,
                meeting_link="https://meet.google.com/nav-odig-ital" if i % 2 == 0 else None,
                notes="Texnik savollar + jamoa bilan tanishuv" if key in ("python", "frontend") else "Tanishuv suhbati",
                created_at=app.candidate_at or NOW - timedelta(days=2),
            ))
        done = [a for a in all_apps if a[0].application_status == ApplicationStatus.HIRED]
        done += [a for a in all_apps if a[0].application_status == ApplicationStatus.REJECTED][:3]
        for i, (app, key, cand) in enumerate(done):
            when = app.created_at + timedelta(days=4 + i)
            when = min(when, NOW - timedelta(days=1)).replace(hour=6 + i % 4, minute=0)
            db.add(Interview(
                candidate_id=app.id, hr_id=user.id, interviewer=interviewers[2],
                scheduled_at=when, duration_minutes=60, status=InterviewStatus.COMPLETED,
                notes="Kuchli nomzod, taklif yuborildi." if app.application_status == ApplicationStatus.HIRED
                else "Texnik bilimlari yetarli emas.",
                created_at=when - timedelta(days=2),
            ))
        db.add(Interview(
            candidate_id=all_apps[5][0].id, hr_id=user.id, interviewer=interviewers[0],
            scheduled_at=NOW - timedelta(days=6), duration_minutes=30, status=InterviewStatus.CANCELLED,
            notes="Nomzod boshqa taklifni qabul qildi.", created_at=NOW - timedelta(days=9),
        ))
        db.commit()
        seed_hr_upload(db, all_apps)
        seed_job_draft(db, user)
        seed_notifications(db, user, all_apps)
        print(f"Seeded {len(JOBS)} jobs, {len(all_apps)} applications for {DEMO_EMAIL}")
    finally:
        db.close()


def seed_hr_upload(db, all_apps) -> None:
    """One CV that HR uploaded yesterday (badge "HR uploaded", candidate not told)."""
    app, _key, cand = next(a for a in all_apps if a[1] == "frontend" and a[0].application_status == ApplicationStatus.NEW)
    app.source = SOURCE_HR_UPLOAD
    app.candidate_notified_at = None
    app.created_at = app.submitted_at = NOW - timedelta(hours=20)
    response = db.query(ApplicationResponse).filter(ApplicationResponse.application_id == app.id).one()
    # Shaped like app.services.cv_upload._answers: no form questions were asked.
    response.responses = [
        {"field_id": f"cv_{key}", "key": key, "label": label, "type": kind, "value": value}
        for key, label, kind, value in [
            ("full_name", "Full name", "text", cand["name"]),
            ("email", "Email", "email", cand["email"]),
            ("phone", "Phone", "phone", cand["phone"]),
            ("resume", "Resume", "file", app.resume_path),
            ("years_of_experience", "Years of experience", "number", cand["years"]),
        ]
    ]
    db.commit()


def seed_job_draft(db, user: User) -> None:
    """An unfinished vacancy HR saved as a draft this morning."""
    data = JobDraftData(
        step="input",
        form_language="uz",
        company_name=COMPANY,
        position="Mobil dasturchi (Flutter)",
        required_experience="3+ yil",
        required_skills=["Flutter", "Dart", "REST API", "Firebase"],
        description="Yetkazib berish ilovamizning mobil versiyasini Flutter'da rivojlantirish.",
    ).model_dump(mode="json")
    saved = NOW - timedelta(hours=3, minutes=10)
    db.add(JobDraft(owner_id=user.id, data=data, created_at=saved - timedelta(days=1), updated_at=saved))
    db.commit()


def seed_notifications(db, user: User, all_apps) -> None:
    """The header bell: a few unread events from today, older ones read."""
    def find(name: str):
        return next(a for a in all_apps if a[0].name == name)[0]

    def data_of(app: Application, **extra) -> dict:
        return {"candidate_name": app.name, "position": app.job.position, "company": app.job.company_name, **extra}

    jasur = find("Jasur Qodirov")
    aziza = find("Aziza Rahimova")
    sardor = find("Sardor Yusupov")
    interview = db.query(Interview).filter(Interview.candidate_id == aziza.id).first()
    scored = sorted((a[0] for a in all_apps if a[0].analysis_status == AnalysisStatus.COMPLETED
                     and a[0].application_status == ApplicationStatus.NEW), key=lambda a: -a.ai_score)
    top = scored[0]
    rows = [
        # (minutes ago, type, app, extra data, read)
        (18, NotificationType.INTERVIEW_UPCOMING, aziza,
         {"scheduled_at": interview.scheduled_at.isoformat()} if interview else {}, False),
        (int((NOW - jasur.created_at).total_seconds() // 60), NotificationType.APPLICATION_RECEIVED, jasur, {}, False),
        (5 * 60 + 40, NotificationType.AI_ANALYSIS_COMPLETED, top, {"score": int(top.ai_score)}, False),
        (26 * 60, NotificationType.APPLICATION_STATUS_CHANGED, sardor,
         {"field": "application_status", "status": "reviewing"}, True),
        (27 * 60, NotificationType.AI_BATCH_COMPLETED, None, {"total": 12, "succeeded": 12}, True),
        (int((NOW - aziza.candidate_at).total_seconds() // 60), NotificationType.CANDIDATE_CONVERTED, aziza, {}, True),
    ]
    # Oldest first: the panel lists by id, newest on top.
    for minutes, kind, app, extra, read in sorted(rows, key=lambda r: -r[0]):
        when = NOW - timedelta(minutes=minutes)
        db.add(Notification(
            user_id=user.id, type=kind.value,
            job_id=app.job_id if app else None, application_id=app.id if app else None,
            interview_id=interview.id if kind == NotificationType.INTERVIEW_UPCOMING and interview else None,
            data={**(data_of(app) if app else {}), **extra},
            created_at=when, read_at=when + timedelta(minutes=5) if read else None,
        ))
    db.commit()


# The CV HR uploads in the product tour ("Upload CV"). Two jobs with
# overlapping years, so the AI marks the experience as a guess for HR to check.
UPLOAD_CV = {
    "name": "Diyor Hamidov", "city": "Toshkent", "email": "diyor.hamidov@example.com",
    "phone": "+998 97 514 28 63", "years": 7, "university": UNIVERSITIES[0],
    "matched": ["Python", "FastAPI", "PostgreSQL", "Docker", "Redis", "Celery", "Git"],
    "history": [
        "Express24 — Backend dasturchi (2021 – hozir)",
        "- FastAPI va PostgreSQL asosida buyurtmalar xizmatini qurgan",
        "- Redis va Celery bilan real vaqt bildirishnomalarini yo'lga qo'ygan",
        "Freelance — Python dasturchi (2019 – 2022)",
        "- Django va Celery bilan onlayn do'konlar uchun backend yozgan",
    ],
}


if __name__ == "__main__":
    if sys.argv[1:2] == ["--upload-cv"]:
        # python seed.py --upload-cv <out.pdf>: (re)write the tour's upload CV.
        write_resume_pdf(Path(sys.argv[2]), UPLOAD_CV, JOBS[0])
    else:
        main()
