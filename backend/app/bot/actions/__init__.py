"""What each bot command does, as plain synchronous functions.

The aiogram handlers only translate a Telegram message into a call here and
send the returned text back, so the behaviour is tested without Telegram.
Every function opens its own short database session (the handlers run them in
a worker thread so the event loop never blocks on PostgreSQL).

One module per area (see each module's docstring); this package re-exports
them all, so callers keep using ``actions.<name>``. Time comes from
``actions.clock`` (tests move it with ``monkeypatch.setattr(clock, "now", ...)``).
"""

from app.bot.actions import clock
from app.bot.actions.candidate import (
    _candidate_for,  # noqa: F401
    application_detail,
    applications_page,
)
from app.bot.actions.common import (
    CANCEL_INPUT,
    CANDIDATE_ROLE,
    HR_ROLE,
    PAGE_SIZE,
    Buttons,
    Reply,
    _button,  # noqa: F401
    _cancel_input,  # noqa: F401
    _not_candidate,  # noqa: F401
    _not_hr,  # noqa: F401
    _role,  # noqa: F401
    home_row,
)
from app.bot.actions.home import (
    HOME_MENUS,
    ROLE_ORDER,
    _home_rows,  # noqa: F401
    _linked_emails,  # noqa: F401
    _menu_role,  # noqa: F401
    _site_line,  # noqa: F401
    help_text,
    home,
    home_buttons,
    start,
    status,
    unlink,
    unlink_choice,
)
from app.bot.actions.hr_applications import (
    _CLOSED_STATUSES,  # noqa: F401
    BULK_ANALYSIS_LIMIT,
    HR_FILTERS,
    HR_TARGETS,
    MIN_SEARCH,
    _ai_line,  # noqa: F401
    _analysable_count,  # noqa: F401
    _back_to_card,  # noqa: F401
    _back_to_list,  # noqa: F401
    _current_status,  # noqa: F401
    _filter_label,  # noqa: F401
    _hr_card,  # noqa: F401
    _hr_for,  # noqa: F401
    _load_owned,  # noqa: F401
    _next_interview,  # noqa: F401
    _owned_application,  # noqa: F401
    _owned_applications,  # noqa: F401
    applications_entry,
    hr_application_detail,
    hr_jobs_picker,
    hr_list,
    hr_new_page,
    hr_search,
    hr_search_prompt,
)
from app.bot.actions.hr_review import (
    _ITEM_LIMIT,  # noqa: F401
    _MESSAGE_LIMIT,  # noqa: F401
    CONFIRM_TARGETS,
    _clip,  # noqa: F401
    _fit,  # noqa: F401
    hr_analysis_summary,
    hr_analyze_all,
    hr_form_answers,
    hr_resume,
    hr_set_status,
    hr_start_analysis,
)
from app.bot.actions.hr_workspace import (
    INTERVIEW_TABS,
    NOTE_LIMIT,
    PAST_DAYS,
    STATS_RANGES,
    _change,  # noqa: F401
    _interview_card,  # noqa: F401
    _interview_status_label,  # noqa: F401
    _load_interview,  # noqa: F401
    _local_midnight,  # noqa: F401
    _local_time,  # noqa: F401
    _owned_interview,  # noqa: F401
    _owned_interviews,  # noqa: F401
    _site_link,  # noqa: F401
    _tab_window,  # noqa: F401
    hr_add_note,
    hr_interview_card,
    hr_interview_done,
    hr_interviews,
    hr_job_detail,
    hr_jobs,
    hr_note_prompt,
    hr_stats,
)
from app.bot.actions.preferences import (
    LANGUAGE_OPEN,
    PREFERENCES,
    _language_button,  # noqa: F401
    choose_language,
    language_page,
    settings_page,
    toggle_setting,
)
from app.bot.actions.scheduling import (
    _DAY_FORMAT,  # noqa: F401
    _RESCHEDULE,  # noqa: F401
    _SCHEDULE,  # noqa: F401
    _SLOT_FORMAT,  # noqa: F401
    DEFAULT_DURATION,
    DURATIONS,
    MIN_LEAD,
    SCHEDULE_DAYS,
    SLOT_TIMES,
    _bookable_days,  # noqa: F401
    _clean_meeting_link,  # noqa: F401
    _day_label,  # noqa: F401
    _Flow,  # noqa: F401
    _free_slots,  # noqa: F401
    _initial_duration,  # noqa: F401
    _load_reschedulable,  # noqa: F401
    _load_schedulable,  # noqa: F401
    _load_target,  # noqa: F401
    _owned_upcoming_interview,  # noqa: F401
    _parse_day,  # noqa: F401
    _parse_slot,  # noqa: F401
    _pick_day,  # noqa: F401
    _pick_time,  # noqa: F401
    _review,  # noqa: F401
    _schedule_heading,  # noqa: F401
    _scheduled_reply,  # noqa: F401
    _Target,  # noqa: F401
    hr_cancel_interview,
    hr_meeting_link_prompt,
    hr_reschedule_confirm,
    hr_reschedule_days,
    hr_reschedule_review,
    hr_reschedule_times,
    hr_schedule_confirm,
    hr_schedule_days,
    hr_schedule_review,
    hr_schedule_times,
    hr_set_meeting_link,
)

__all__ = [
    "BULK_ANALYSIS_LIMIT",
    "Buttons",
    "CANCEL_INPUT",
    "CANDIDATE_ROLE",
    "CONFIRM_TARGETS",
    "DEFAULT_DURATION",
    "DURATIONS",
    "HOME_MENUS",
    "HR_FILTERS",
    "HR_ROLE",
    "HR_TARGETS",
    "INTERVIEW_TABS",
    "LANGUAGE_OPEN",
    "MIN_LEAD",
    "MIN_SEARCH",
    "NOTE_LIMIT",
    "PAGE_SIZE",
    "PAST_DAYS",
    "PREFERENCES",
    "ROLE_ORDER",
    "Reply",
    "SCHEDULE_DAYS",
    "SLOT_TIMES",
    "STATS_RANGES",
    "application_detail",
    "applications_entry",
    "applications_page",
    "choose_language",
    "clock",
    "help_text",
    "home",
    "home_buttons",
    "home_row",
    "hr_add_note",
    "hr_analysis_summary",
    "hr_analyze_all",
    "hr_application_detail",
    "hr_cancel_interview",
    "hr_form_answers",
    "hr_interview_card",
    "hr_interview_done",
    "hr_interviews",
    "hr_job_detail",
    "hr_jobs",
    "hr_jobs_picker",
    "hr_list",
    "hr_meeting_link_prompt",
    "hr_new_page",
    "hr_note_prompt",
    "hr_reschedule_confirm",
    "hr_reschedule_days",
    "hr_reschedule_review",
    "hr_reschedule_times",
    "hr_resume",
    "hr_schedule_confirm",
    "hr_schedule_days",
    "hr_schedule_review",
    "hr_schedule_times",
    "hr_search",
    "hr_search_prompt",
    "hr_set_meeting_link",
    "hr_set_status",
    "hr_start_analysis",
    "hr_stats",
    "language_page",
    "settings_page",
    "start",
    "status",
    "toggle_setting",
    "unlink",
    "unlink_choice",
]
