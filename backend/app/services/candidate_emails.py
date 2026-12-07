"""Texts and HTML of the email that tells a candidate HR started reviewing
the CV HR uploaded for them (``review_started``).

The Uzbek text is the one the product owner approved; the other languages say
the same thing. Every value that comes from HR or the CV (name, position,
company) is escaped here; links are built by the caller from signed tokens.
"""

from __future__ import annotations

import html
from dataclasses import dataclass

from app.services.email import _BUTTON_STYLE, _render_email

#: Languages the email is written in (the vacancy form's language).
LANGUAGES = ("uz", "kiril", "ru", "en")
DEFAULT_LANGUAGE = "uz"

_TEXTS: dict[str, dict[str, str]] = {
    "uz": {
        "subject": "«{position}» vakansiyasi bo'yicha CV ingiz ko'rib chiqilmoqda",
        "greeting": "Assalomu alaykum, {name}!",
        "intro_company": (
            "{company} HR jamoasi «{position}» vakansiyasi uchun CV ingizni YolLab orqali "
            "ko'rib chiqishni boshladi. Sizdan hech narsa talab qilinmaydi."
        ),
        "intro_hidden": (
            "Bir kompaniyaning HR jamoasi «{position}» vakansiyasi uchun CV ingizni YolLab "
            "orqali ko'rib chiqishni boshladi. Sizdan hech narsa talab qilinmaydi."
        ),
        "track_lead": "Ariza holatini kuzatmoqchi bo'lsangiz:",
        "track_button": "Arizani kuzatish",
        "register_note": (
            "Ro'yxatdan o'tsangiz, muhim yangiliklar Telegram bot va saytga keladi; "
            "aks holda shu emailga yozamiz."
        ),
        "optout_lead": "Bu siz emasmisiz yoki xabar olishni istamaysizmi?",
        "optout_link": "Bu men emasman / xabar olmaslik",
        "signoff": "Hurmat bilan, YolLab",
        "language_name": "O'zbekcha",
    },
    "kiril": {
        "subject": "«{position}» вакансияси бўйича CV ингиз кўриб чиқилмоқда",
        "greeting": "Ассалому алайкум, {name}!",
        "intro_company": (
            "{company} HR жамоаси «{position}» вакансияси учун CV ингизни YolLab орқали "
            "кўриб чиқишни бошлади. Сиздан ҳеч нарса талаб қилинмайди."
        ),
        "intro_hidden": (
            "Бир компаниянинг HR жамоаси «{position}» вакансияси учун CV ингизни YolLab "
            "орқали кўриб чиқишни бошлади. Сиздан ҳеч нарса талаб қилинмайди."
        ),
        "track_lead": "Ариза ҳолатини кузатмоқчи бўлсангиз:",
        "track_button": "Аризани кузатиш",
        "register_note": (
            "Рўйхатдан ўтсангиз, муҳим янгиликлар Telegram бот ва сайтга келади; "
            "акс ҳолда шу emailга ёзамиз."
        ),
        "optout_lead": "Бу сиз эмасмисиз ёки хабар олишни истамайсизми?",
        "optout_link": "Бу мен эмасман / хабар олмаслик",
        "signoff": "Ҳурмат билан, YolLab",
        "language_name": "Ўзбекча",
    },
    "ru": {
        "subject": "Ваше резюме на вакансию «{position}» рассматривается",
        "greeting": "Здравствуйте, {name}!",
        "intro_company": (
            "HR-команда компании {company} начала рассматривать ваше резюме на вакансию "
            "«{position}» через YolLab. От вас ничего не требуется."
        ),
        "intro_hidden": (
            "HR-команда одной компании начала рассматривать ваше резюме на вакансию "
            "«{position}» через YolLab. От вас ничего не требуется."
        ),
        "track_lead": "Если хотите следить за статусом заявки:",
        "track_button": "Следить за заявкой",
        "register_note": (
            "Если зарегистрируетесь, важные новости будут приходить в Telegram-бот и на сайт; "
            "иначе мы напишем на этот email."
        ),
        "optout_lead": "Это не вы или не хотите получать сообщения?",
        "optout_link": "Это не я / не получать сообщения",
        "signoff": "С уважением, YolLab",
        "language_name": "Русский",
    },
    "en": {
        "subject": "Your CV for “{position}” is being reviewed",
        "greeting": "Hello, {name}!",
        "intro_company": (
            "The {company} HR team has started reviewing your CV for the “{position}” "
            "vacancy through YolLab. Nothing is needed from you."
        ),
        "intro_hidden": (
            "A company's HR team has started reviewing your CV for the “{position}” "
            "vacancy through YolLab. Nothing is needed from you."
        ),
        "track_lead": "If you'd like to follow your application's status:",
        "track_button": "Track application",
        "register_note": (
            "If you sign up, important updates come to the Telegram bot and the website; "
            "otherwise we'll write to this email."
        ),
        "optout_lead": "Not you, or don't want these emails?",
        "optout_link": "Not me / stop emails",
        "signoff": "Best regards, YolLab",
        "language_name": "English",
    },
}

#: The other languages linked at the bottom of each email ("Русский · English"
#: under the Uzbek one): they open the same message on the track page.
_OTHER_LANGUAGES: dict[str, tuple[str, ...]] = {
    "uz": ("ru", "en"),
    "kiril": ("ru", "en"),
    "ru": ("uz", "en"),
    "en": ("uz", "ru"),
}

#: ``<html lang>`` of each language.
_HTML_LANG = {"uz": "uz", "kiril": "uz-Cyrl", "ru": "ru", "en": "en"}

_MAX_SUBJECT_POSITION = 120


def normalize_language(language: str | None) -> str:
    return language if language in _TEXTS else DEFAULT_LANGUAGE


@dataclass(frozen=True)
class ReviewStartedEmail:
    subject: str
    html: str
    text: str


def _first_line(value: str, limit: int) -> str:
    """One line of HR-provided text, shortened (no header injection, no novel)."""
    line = " ".join((value or "").split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def render_review_started(
    *,
    language: str | None,
    name: str,
    position: str,
    company: str | None,
    track_url: str,
    optout_url: str,
    language_urls: dict[str, str],
) -> ReviewStartedEmail:
    """Subject, HTML and plain text of the "review started" email.

    ``company`` is ``None`` when the vacancy hides the company name.
    ``language_urls`` maps a language code to the track page in that language.
    """
    lang = normalize_language(language)
    texts = _TEXTS[lang]
    position_line = _first_line(position, _MAX_SUBJECT_POSITION)
    name_line = _first_line(name, 120)
    company_line = _first_line(company, 120) if company else None

    def esc(value: str) -> str:
        return html.escape(value, quote=True)

    intro_template = texts["intro_company"] if company_line else texts["intro_hidden"]
    intro_text = intro_template.format(position=position_line, company=company_line or "")
    intro_html = intro_template.format(
        position=esc(position_line), company=f"<strong>{esc(company_line)}</strong>" if company_line else ""
    )
    greeting = texts["greeting"].format(name=name_line)
    others = [code for code in _OTHER_LANGUAGES[lang] if code in language_urls]

    paragraph = "margin:0 0 14px;font-size:15px;line-height:1.55;color:#3f3f46"
    small = "margin:0 0 10px;font-size:13px;line-height:1.5;color:#71717a"
    language_links = " · ".join(
        f'<a href="{esc(language_urls[code])}" style="color:#71717a">{esc(_TEXTS[code]["language_name"])}</a>'
        for code in others
    )
    content = f"""\
                <p style="{paragraph}">{intro_html}</p>
                <p style="{paragraph}">{esc(texts["track_lead"])}</p>
                <p style="margin:0 0 18px">
                  <a href="{esc(track_url)}" style="{_BUTTON_STYLE}">{esc(texts["track_button"])}</a>
                </p>
                <p style="{paragraph}">{esc(texts["register_note"])}</p>
                <p style="{small}">{esc(texts["optout_lead"])}
                  <a href="{esc(optout_url)}" style="color:#71717a">{esc(texts["optout_link"])}</a>
                </p>
                <p style="margin:18px 0 0;font-size:14px;color:#3f3f46">{esc(texts["signoff"])}</p>
                <p style="margin:10px 0 0;font-size:12px;color:#a1a1aa">{language_links}</p>"""
    body_html = _render_email(esc(greeting), content, lang=_HTML_LANG[lang])

    text_lines = [
        greeting,
        "",
        intro_text,
        "",
        f"{texts['track_lead']} {texts['track_button']}: {track_url}",
        "",
        texts["register_note"],
        "",
        f"{texts['optout_lead']} {texts['optout_link']}: {optout_url}",
        "",
        texts["signoff"],
    ]
    if others:
        text_lines += [""] + [f"{_TEXTS[code]['language_name']}: {language_urls[code]}" for code in others]

    return ReviewStartedEmail(
        subject=texts["subject"].format(position=position_line),
        html=body_html,
        text="\n".join(text_lines),
    )
