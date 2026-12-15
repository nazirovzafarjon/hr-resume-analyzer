"""Texts and HTML of the emails to candidates.

* ``render_review_started``: HR started reviewing the CV HR uploaded. The
  Uzbek text is the one the product owner approved; the other languages say
  the same thing.
* ``render_update``: news on an application (shortlisted, invited, hired,
  rejected, an interview scheduled / moved / cancelled / given a link).

Every value that comes from HR or the CV (name, position,
company) is escaped here; links are built by the caller from signed tokens.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import datetime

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

#: Texts of ``render_update``. ``{team}`` is the HR team with or without the
#: company name. See ``_UPDATE_EVENTS`` for the messages.
_UPDATE_TEXTS: dict[str, dict[str, str]] = {
    "uz": {
        "team_company": "{company} HR jamoasi",
        "team_hidden": "Kompaniyaning HR jamoasi",
        "when": "Vaqti: {when}",
        "duration": "Davomiyligi: {minutes} daqiqa",
        "link_note": "Suhbat havolasi va arizangiz holati shu sahifada:",
        "track_lead": "Arizangiz holatini shu yerda ko'rishingiz mumkin:",
        "register_note": (
            "Shu email bilan ro'yxatdan o'tsangiz, arizani YolLab kabinetingizga qo'sha olasiz."
        ),
    },
    "kiril": {
        "team_company": "{company} HR жамоаси",
        "team_hidden": "Компаниянинг HR жамоаси",
        "when": "Вақти: {when}",
        "duration": "Давомийлиги: {minutes} дақиқа",
        "link_note": "Суҳбат ҳаволаси ва аризангиз ҳолати шу саҳифада:",
        "track_lead": "Аризангиз ҳолатини шу ерда кўришингиз мумкин:",
        "register_note": (
            "Шу email билан рўйхатдан ўтсангиз, аризани YolLab кабинетингизга қўша оласиз."
        ),
    },
    "ru": {
        "team_company": "HR-команда компании {company}",
        "team_hidden": "HR-команда компании",
        "when": "Время: {when}",
        "duration": "Длительность: {minutes} мин.",
        "link_note": "Ссылка на собеседование и статус заявки на этой странице:",
        "track_lead": "Статус заявки можно посмотреть здесь:",
        "register_note": (
            "Если зарегистрируетесь с этим email, сможете добавить заявку в свой кабинет YolLab."
        ),
    },
    "en": {
        "team_company": "The {company} HR team",
        "team_hidden": "The company's HR team",
        "when": "Time: {when}",
        "duration": "Duration: {minutes} minutes",
        "link_note": "The meeting link and your application's status are on this page:",
        "track_lead": "You can see your application's status here:",
        "register_note": (
            "If you sign up with this email, you can add the application to your YolLab account."
        ),
    },
}

#: event -> language -> (subject, message).
_UPDATE_EVENTS: dict[str, dict[str, tuple[str, str]]] = {
    "shortlisted": {
        "uz": (
            "«{position}»: arizangiz birinchi saralashdan o'tdi",
            "Yaxshi yangilik: «{position}» vakansiyasi bo'yicha arizangiz birinchi saralashdan o'tdi. "
            "{team} uni ko'rib chiqishni davom ettirmoqda.",
        ),
        "kiril": (
            "«{position}»: аризангиз биринчи саралашдан ўтди",
            "Яхши янгилик: «{position}» вакансияси бўйича аризангиз биринчи саралашдан ўтди. "
            "{team} уни кўриб чиқишни давом эттирмоқда.",
        ),
        "ru": (
            "«{position}»: ваша заявка прошла первый отбор",
            "Хорошие новости: ваша заявка на вакансию «{position}» прошла первый отбор. "
            "{team} продолжает её рассматривать.",
        ),
        "en": (
            "“{position}”: your application passed the first screening",
            "Good news: your application for the “{position}” vacancy passed the first screening. "
            "{team} is continuing to review it.",
        ),
    },
    "interview": {
        "uz": (
            "«{position}»: sizni suhbatga taklif qilishmoqda",
            "{team} sizni «{position}» vakansiyasi bo'yicha suhbatga taklif qilmoqda. "
            "Suhbat vaqti belgilangach, sizga yozamiz.",
        ),
        "kiril": (
            "«{position}»: сизни суҳбатга таклиф қилишмоқда",
            "{team} сизни «{position}» вакансияси бўйича суҳбатга таклиф қилмоқда. "
            "Суҳбат вақти белгилангач, сизга ёзамиз.",
        ),
        "ru": (
            "«{position}»: вас приглашают на собеседование",
            "{team} приглашает вас на собеседование на вакансию «{position}». "
            "Мы напишем, когда будет назначено время.",
        ),
        "en": (
            "“{position}”: you are invited to an interview",
            "{team} is inviting you to an interview for the “{position}” vacancy. "
            "We will write to you once the time is set.",
        ),
    },
    "hired": {
        "uz": (
            "«{position}»: arizangiz qabul qilindi",
            "Tabriklaymiz! «{position}» vakansiyasi bo'yicha arizangiz qabul qilindi. "
            "{team} keyingi qadamlar bo'yicha siz bilan bog'lanadi.",
        ),
        "kiril": (
            "«{position}»: аризангиз қабул қилинди",
            "Табриклаймиз! «{position}» вакансияси бўйича аризангиз қабул қилинди. "
            "{team} кейинги қадамлар бўйича сиз билан боғланади.",
        ),
        "ru": (
            "«{position}»: ваша заявка одобрена",
            "Поздравляем! Ваша заявка на вакансию «{position}» одобрена. "
            "{team} свяжется с вами по поводу следующих шагов.",
        ),
        "en": (
            "“{position}”: your application was accepted",
            "Congratulations! Your application for the “{position}” vacancy was accepted. "
            "{team} will contact you about the next steps.",
        ),
    },
    "rejected": {
        "uz": (
            "«{position}» vakansiyasi bo'yicha arizangiz haqida",
            "«{position}» vakansiyasiga qiziqish bildirganingiz va vaqt ajratganingiz uchun rahmat. "
            "{team} bu safar boshqa nomzodlar bilan davom etishga qaror qildi. "
            "Ishingizda muvaffaqiyat tilaymiz!",
        ),
        "kiril": (
            "«{position}» вакансияси бўйича аризангиз ҳақида",
            "«{position}» вакансиясига қизиқиш билдирганингиз ва вақт ажратганингиз учун раҳмат. "
            "{team} бу сафар бошқа номзодлар билан давом этишга қарор қилди. "
            "Ишингизда муваффақият тилаймиз!",
        ),
        "ru": (
            "О вашей заявке на вакансию «{position}»",
            "Спасибо за интерес к вакансии «{position}» и за уделённое время. "
            "{team} решила в этот раз продолжить с другими кандидатами. Желаем вам успехов!",
        ),
        "en": (
            "About your application for “{position}”",
            "Thank you for your interest in the “{position}” vacancy and for your time. "
            "{team} has decided to continue with other candidates this time. We wish you every success!",
        ),
    },
    "interview_scheduled": {
        "uz": (
            "«{position}»: suhbat belgilandi, {when}",
            "{team} siz bilan «{position}» vakansiyasi bo'yicha suhbat belgiladi.",
        ),
        "kiril": (
            "«{position}»: суҳбат белгиланди, {when}",
            "{team} сиз билан «{position}» вакансияси бўйича суҳбат белгилади.",
        ),
        "ru": (
            "«{position}»: назначено собеседование, {when}",
            "{team} назначила вам собеседование на вакансию «{position}».",
        ),
        "en": (
            "“{position}”: interview scheduled, {when}",
            "{team} scheduled an interview with you for the “{position}” vacancy.",
        ),
    },
    "interview_moved": {
        "uz": (
            "«{position}»: suhbat vaqti o'zgardi, {when}",
            "«{position}» vakansiyasi bo'yicha suhbatingiz vaqti o'zgardi. Yangi vaqti quyida.",
        ),
        "kiril": (
            "«{position}»: суҳбат вақти ўзгарди, {when}",
            "«{position}» вакансияси бўйича суҳбатингиз вақти ўзгарди. Янги вақти қуйида.",
        ),
        "ru": (
            "«{position}»: время собеседования изменилось, {when}",
            "Время вашего собеседования на вакансию «{position}» изменилось. Новое время указано ниже.",
        ),
        "en": (
            "“{position}”: interview moved, {when}",
            "The time of your interview for the “{position}” vacancy has changed. The new time is below.",
        ),
    },
    "interview_link": {
        "uz": (
            "«{position}»: suhbat havolasi yangilandi",
            "«{position}» vakansiyasi bo'yicha suhbatingiz havolasi yangilandi.",
        ),
        "kiril": (
            "«{position}»: суҳбат ҳаволаси янгиланди",
            "«{position}» вакансияси бўйича суҳбатингиз ҳаволаси янгиланди.",
        ),
        "ru": (
            "«{position}»: обновлена ссылка на собеседование",
            "Ссылка на ваше собеседование на вакансию «{position}» обновлена.",
        ),
        "en": (
            "“{position}”: interview link updated",
            "The link to your interview for the “{position}” vacancy has been updated.",
        ),
    },
    "interview_cancelled": {
        "uz": (
            "«{position}»: suhbat bekor qilindi",
            "«{position}» vakansiyasi bo'yicha {when} ga belgilangan suhbat bekor qilindi. "
            "Yangi vaqt belgilansa, sizga yozamiz.",
        ),
        "kiril": (
            "«{position}»: суҳбат бекор қилинди",
            "«{position}» вакансияси бўйича {when} га белгиланган суҳбат бекор қилинди. "
            "Янги вақт белгиланса, сизга ёзамиз.",
        ),
        "ru": (
            "«{position}»: собеседование отменено",
            "Собеседование на вакансию «{position}», назначенное на {when}, отменено. "
            "Если назначат новое время, мы вам напишем.",
        ),
        "en": (
            "“{position}”: interview cancelled",
            "The interview for the “{position}” vacancy set for {when} was cancelled. "
            "If a new time is set, we will write to you.",
        ),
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
class CandidateEmail:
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
) -> CandidateEmail:
    """Subject, HTML and plain text of the "review started" email.

    ``company`` is ``None`` when the vacancy hides the company name.
    ``language_urls`` maps a language code to the track page in that language.
    """
    lang = normalize_language(language)
    texts = _TEXTS[lang]
    position_line = _first_line(position, _MAX_SUBJECT_POSITION)
    company_line = _first_line(company, 120) if company else None

    intro_template = texts["intro_company"] if company_line else texts["intro_hidden"]
    intro_text = intro_template.format(position=position_line, company=company_line or "")
    intro_html = intro_template.format(
        position=_esc(position_line),
        company=f"<strong>{_esc(company_line)}</strong>" if company_line else "",
    )
    return _compose(
        lang,
        subject=texts["subject"].format(position=position_line),
        name=name,
        message=[(intro_html, intro_text)],
        track_lead=texts["track_lead"],
        track_url=track_url,
        note=texts["register_note"],
        optout_url=optout_url,
        language_urls=language_urls,
    )


def _format_when(value: datetime) -> str:
    """``20.12.2026 14:30 (GMT+5)`` in the platform's time zone."""
    from app.services.telegram.notifier import format_date, local_timezone

    offset = value.astimezone(local_timezone()).strftime("%z")  # "+0500"
    hours, minutes = int(offset[1:3]), offset[3:5]
    zone = f"GMT{offset[0]}{hours}" + (f":{minutes}" if minutes != "00" else "")
    return f"{format_date(value, with_time=True)} ({zone})"


def render_update(
    *,
    event: str,
    language: str | None,
    name: str,
    position: str,
    company: str | None,
    track_url: str,
    optout_url: str,
    language_urls: dict[str, str],
    can_register: bool,
    when: datetime | None = None,
    duration_minutes: int | None = None,
) -> CandidateEmail:
    """One piece of news; ``event`` is a key of ``_UPDATE_EVENTS``.

    ``can_register`` adds the hint for candidates without an account.
    """
    lang = normalize_language(language)
    texts = _UPDATE_TEXTS[lang]
    subject, body = _UPDATE_EVENTS[event][lang]
    position_line = _first_line(position, _MAX_SUBJECT_POSITION)
    company_line = _first_line(company, 120) if company else None
    when_text = _format_when(when) if when else ""

    if company_line:
        team_text = texts["team_company"].format(company=company_line)
        team_html = texts["team_company"].format(company=f"<strong>{_esc(company_line)}</strong>")
    else:
        team_text = texts["team_hidden"]
        team_html = _esc(team_text)
    message = [
        (
            body.format(position=_esc(position_line), team=team_html, when=when_text),
            body.format(position=position_line, team=team_text, when=when_text),
        )
    ]
    has_details = event in ("interview_scheduled", "interview_moved", "interview_link")
    if has_details:
        line = texts["when"].format(when=when_text)
        message.append((f"<strong>{_esc(line)}</strong>", line))
        if duration_minutes:
            line = texts["duration"].format(minutes=duration_minutes)
            message.append((_esc(line), line))
    return _compose(
        lang,
        subject=subject.format(position=position_line, when=when_text),
        name=name,
        message=message,
        track_lead=texts["link_note"] if has_details else texts["track_lead"],
        track_url=track_url,
        note=texts["register_note"] if can_register else None,
        optout_url=optout_url,
        language_urls=language_urls,
    )


def _esc(value: str) -> str:
    return html.escape(value, quote=True)


def _compose(
    lang: str,
    *,
    subject: str,
    name: str,
    message: list[tuple[str, str]],
    track_lead: str,
    track_url: str,
    note: str | None,
    optout_url: str,
    language_urls: dict[str, str],
) -> CandidateEmail:
    """The shared frame: greeting, message, track button, opt-out, languages.

    ``message`` holds the paragraphs as (HTML, plain text); the HTML half is
    already escaped by the caller.
    """
    esc = _esc
    texts = _TEXTS[lang]
    name_line = _first_line(name, 120)
    greeting = texts["greeting"].format(name=name_line)
    others = [code for code in _OTHER_LANGUAGES[lang] if code in language_urls]

    paragraph = "margin:0 0 14px;font-size:15px;line-height:1.55;color:#3f3f46"
    small = "margin:0 0 10px;font-size:13px;line-height:1.5;color:#71717a"
    language_links = " · ".join(
        f'<a href="{esc(language_urls[code])}" style="color:#71717a">{esc(_TEXTS[code]["language_name"])}</a>'
        for code in others
    )
    message_html = "\n".join(
        f'                <p style="{paragraph}">{part_html}</p>' for part_html, _ in message
    )
    note_html = f'\n                <p style="{paragraph}">{esc(note)}</p>' if note else ""
    content = f"""\
{message_html}
                <p style="{paragraph}">{esc(track_lead)}</p>
                <p style="margin:0 0 18px">
                  <a href="{esc(track_url)}" style="{_BUTTON_STYLE}">{esc(texts["track_button"])}</a>
                </p>{note_html}
                <p style="{small}">{esc(texts["optout_lead"])}
                  <a href="{esc(optout_url)}" style="color:#71717a">{esc(texts["optout_link"])}</a>
                </p>
                <p style="margin:18px 0 0;font-size:14px;color:#3f3f46">{esc(texts["signoff"])}</p>
                <p style="margin:10px 0 0;font-size:12px;color:#a1a1aa">{language_links}</p>"""
    body_html = _render_email(esc(greeting), content, lang=_HTML_LANG[lang])

    text_lines = [
        greeting,
        "",
        *[part_text for _, part_text in message],
        "",
        f"{track_lead} {texts['track_button']}: {track_url}",
        "",
        *([note, ""] if note else []),
        f"{texts['optout_lead']} {texts['optout_link']}: {optout_url}",
        "",
        texts["signoff"],
    ]
    if others:
        text_lines += [""] + [f"{_TEXTS[code]['language_name']}: {language_urls[code]}" for code in others]

    return CandidateEmail(
        subject=subject,
        html=body_html,
        text="\n".join(text_lines),
    )
