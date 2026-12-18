from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml


# Job formats the application queue can take (setting application_formats), each with the
# employment_format label that scoring writes into jobs_vollzeit.xlsx and jobs_other.xlsx.
APPLICATION_FORMATS: dict[str, str] = {
    "vollzeit": "FULL-TIME / VOLLZEIT",
    "teilzeit": "PART-TIME / TEILZEIT",
    "werkstudent": "WERKSTUDENT / WORKING STUDENT",
    "praktikum": "PRAKTIKUM / INTERNSHIP",
    "hilfskraft": "STUDENT ASSISTANT",
    "trainee": "GRADUATE / TRAINEE",
    "ausbildung": "AUSBILDUNG / DUALES STUDIUM",  # Farzad 2026-12-02: Ausbildung, Azubi, duale Ausbildung, duales Studium
}


@dataclass(frozen=True)
class Config:
    contact_email: str = "replace-with-your-email@example.com"
    keywords_path: Path = Path("keywords.json")
    cache_dir: Path = Path("cache")
    cache_enabled: bool = False
    database_path: Path = Path("seen.sqlite")
    output_dir: Path = Path("out")
    companies_enabled: bool = False
    companies_path: Path = Path("companies.yaml")
    indeed_import_enabled: bool = False
    indeed_import_path: Path = Path("imports/indeed_jobs.csv")
    indeed_default_employment_type: str = "Vollzeit"
    # Setup for anyone (2026-12-11): the Arbeitsagentur searches the setup writes (guide stage 11 step 5, one search URL
    # per line in urls_path). true: "run", and so Prepare, always reads them. Not set (a config.yaml written before this
    # setting): read only when no other source is on, so an older setup without companies or an Indeed import still
    # gets jobs and one with them keeps its sources as they were. false: never read. New setups have true
    # (config.example.yaml).
    urls_enabled: bool | None = None
    urls_path: Path = Path("urls.txt")
    job_documents_dir: Path = Path("Job App Docs")
    application_workbook: Path = Path("out/jobs_vollzeit.xlsx")
    application_formats: tuple[str, ...] = ("vollzeit",)
    application_output_dir: Path = Path("out/applications")
    application_limit: int = 20
    application_max_age_days: int = 21
    applicant_status: str = "needs_confirmation"
    graduation_date: str = ""
    application_attachment_allowlist: tuple[str, ...] = ()
    application_residence_attachment_names: tuple[str, ...] = ()
    enrolment_attachment_names: tuple[str, ...] = ("immatbescheinigung.pdf",)
    # Attachments chat (2026-12): send the attachments by category from the attachment index (guide stage 1 writes
    # Job App Docs/anlagen.yaml with tools/attachments.py) instead of application_attachment_allowlist: each category
    # (Zeugnisse und Zertifikate, Arbeitszeugnisse, Weitere Unterlagen) into its own form field, or all in one PDF with
    # education first; ID and residence documents only into a field that explicitly asks for them and only when the
    # person allowed it for that document. Only confirmed entries are sent. On by default since Setup for Everyone
    # (HQ 2026-12-02, after all five personas passed with it); false goes back to the two lists above.
    attachment_index: bool = True
    attachment_index_path: Path = Path("Job App Docs/anlagen.yaml")
    checkpoint_every: int = 100
    github_projects_enabled: bool = False
    github_user: str = ""
    github_catalog_path: Path = Path("Job App Docs/github_projekte.yaml")
    github_cache_path: Path = Path("cache/github_repos.json")
    github_sync_max_age_days: int = 7
    applicant_profile_path: Path = Path("Job App Docs/bewerberprofil.yaml")
    answer_bank_path: Path = Path("Job App Docs/antworten.yaml")
    cv_data_path: Path = Path("Job App Docs/lebenslauf_daten.yaml")
    # Evidence ledger (Evidence Core chat, 2026-11): one entry per fact about the applicant. When the file exists and
    # is valid, every letter, form answer, proof paragraph and CV built from data passes the evidence checker
    # (jobfilter/evidence.py); without it the old checks run alone. No setting switches it on or off.
    evidence_path: Path = Path("Job App Docs/nachweise.yaml")
    # Evidence Core chat (2026-11): build each job's CV from lebenslauf_daten.yaml and the family's selection file in
    # cv_selection_dir (B01.yaml, ...) instead of copying the family DOCX; the evidence checker runs on the CV text.
    # On since CV Tailoring (HQ, 2026-11-29). A family without a selection file, a missing lebenslauf_daten.yaml or
    # a missing python-docx keeps the family DOCX as it is; false always copies the family DOCX.
    cv_from_data: bool = True
    cv_selection_dir: Path = Path("Job App Docs/lebenslauf_auswahl")
    # CV Tailoring chat (2026-11): with cv_from_data, adapt each job's CV to its ad from the person's own data
    # (jobfilter/tailoring.py): bullets, their order, skills order, the profile, T1 skills the ad asks for. Needs the
    # evidence ledger; every change is listed in the package with its reason and can be undone in the app.
    cv_tailoring: bool = True
    # CV Tailoring chat (2026-11, on by the owner's decision): after "Ich bewerbe mich", one Claude Haiku request rewords
    # the CV lines where an ad term fits the fact but is not written yet (jobfilter/cvrephrase.py). Every reworded
    # line passes the evidence checker and a no-new-content check or the original wording stays; without a signed-in
    # Claude Code, or with letter_writer other than claude, the rule-based CV stays.
    cv_rephrase: bool = True
    # Story Agent chat (2026-11): the experience bank of guide stage 5b (jobfilter/storybank.py): per experience a
    # STAR story, CV bullets and a 50- and a 150-word form answer, every sentence told from confirmed ledger entries.
    experience_bank_path: Path = Path("Job App Docs/erfahrungen.yaml")
    # Story Agent chat (2026-11): letters take their two proof paragraphs from the experience bank, picked per job by
    # the ad's requirements (those the CV leaves open first; jobfilter/storypick.py), and form questions about the
    # person's experience are answered from it before any Claude request. Off in the code: guide stage 11 (step 3d)
    # switches it on for a person whose bank prints OK (tools/check_erfahrungen.py); without a valid bank and ledger
    # the paragraph bank is used as before.
    experience_bank: bool = False
    # Tracker and Answers chat (2026-12-04), both off in the code; guide stage 12 says how to switch them on.
    # tracker_texts: the tracker gets a sheet "Texte" with one row per sent application: the full job ad, the CV and the
    # cover letter that were sent (jobfilter/archive.py); the main sheet links each row to it.
    tracker_texts: bool = False
    # answer_review: what the person typed or changed in a form and every question that went to Claude are collected
    # and, once the application is sent, listed in the app to save, edit and save, or drop (jobfilter/answerreview.py).
    # Saved answers go into the answer bank and fill similar questions on later forms before Claude is asked. Off: the
    # answer bank learns from sent forms on its own, as before.
    answer_review: bool = False
    # ATS Match chat (2026-12-05), off in the code; HQ decides when it goes on, after Farzad tried it on real ads.
    # ats_match: the keywords of each ad are found locally (jobfilter/keywords.py: no model, no tokens), matched to the
    # person's confirmed facts (jobfilter/atsmatch.py), given to Claude Haiku after "Ich bewerbe mich" to write the
    # skills, the task bullets and the letter (jobfilter/atswriter.py), and measured in the finished CV and letter:
    # the app shows per job the match estimate and the keywords no confirmed fact backs. Off: today's tailoring.
    ats_match: bool = False
    # Winnability chat (2026-12-10), off in the code; HQ switches it on after review. queue_order "chance": Prepare
    # scores every ad it checks with the chance of being invited (jobfilter/chance.py: no model, no tokens) and
    # packages the best; the queue, the export order and "Apply next" follow it (manual jobs first). "lists": the
    # order of the Excel lists (PRIORITY, DE Required, INDUSTRY-PhD, REVIEW) and the relevance score, as before.
    # chance_weights: the person's own weights and steps on top of jobfilter/chance.py DEFAULTS (empty = defaults).
    queue_order: str = "lists"
    chance_weights: dict[str, Any] = field(default_factory=dict)
    # Optional: entry, professional, senior or lead. Empty = the setup's answer (workspace/intake.yaml), else the
    # working years outside studies in the CV data (under 2 entry, 2 to 5 professional, more senior).
    seniority: str = ""
    # Form Filling chat (2026-11): repeating CV entries, skills, languages, special controls and portal
    # adapters in the extension. On since the read-only check of real German portal pages (HQ, 2026-11-29);
    # false goes back to the standard filler, and the export then leaves the CV data out.
    extended_form_filling: bool = True
    # Form Agent chat (2026-11): fields the rules do not recognise are mapped to the person's key names by one Claude
    # Haiku request per new form, after "Ich bewerbe mich" (jobfilter/formagent.py, extension/agent.js); the mapping is
    # stored per portal and form and replayed without a model call, and knock-out questions wait for the person in the
    # panel. Needs extended_form_filling. On since the real Claude Haiku measurement on a signed-in PC mapped 13 of 14
    # fields of the test pages right (92.9 %, Release 2026-11-30); false keeps the rules alone.
    form_agent: bool = True
    applicant_file_stem: str = ""
    autofill_extension_dir: Path = Path("extension")
    application_archive_dir: Path = Path("Bewerbungen")
    letter_writer: str = "claude"
    # writer (Writer B, Track B app 2026-12-12): "agent" = on "Ich bewerbe mich" Claude Code runs as a session (Sonnet,
    # thinking on) with the skill .claude/skills/jobappauto-write; it reads the package and Job App Docs and writes
    # only <package>/writer_out/ (letter, CV changes, keywords, notes). The app checks form and hard stops only and
    # shows the notes; no fact gate. "classic" = the letter_writer path. When Claude Code cannot be reached, the
    # classic path writes the letter and the window says so.
    writer: str = "agent"
    writer_model: str = "sonnet"
    writer_effort: str = "medium"
    writer_timeout: int = 600
    # writer_reply (HQ 14 Dec, tokens): the four files come back in the session's one reply, without tools; false =
    # the Write tool (two requests a session). writer_repair: the short second pass for a fixable failed check.
    writer_reply: bool = True
    writer_provider: str = "claude-code"   # HQ 14 Dec: the writer's provider is a setting; claude-code is the only one
    writer_repair: bool = True
    # daily_jobs (Track B, 2026-12-12): how many new jobs one daily run takes (python -m jobfilter.daily).
    daily_jobs: int = 10
    # The daily plan (Track B, Farzad's decision 2026-12-12): up to daily_prepare jobs that pass the filter and the
    # cheap check are rated and ordered; the best daily_auto get letter, CV and form automatically, the rest wait in
    # "Next, when you are here" (no tokens). daily_read_limit raises the search's ad limit for the daily run;
    # daily_min_chance is the lowest chance that counts as a good job (never fill places with weak jobs).
    daily_prepare: int = 20
    daily_auto: int = 10
    # Runs a day (Farzad's decision 2026-12-13): a run at the start and then every daily_every_hours while the computer
    # is on (python -m jobfilter.daily auto, from the scheduled task), at most daily_max_runs a day, never two at once.
    # 0 = only by hand.
    daily_every_hours: int = 5
    daily_max_runs: int = 4
    daily_read_limit: int = 250   # at most 250 new ads per run, newest first (HQ 14 Dec)
    daily_min_chance: int = 55
    # daily_token_budget (HQ 14 Dec): the tokens one run may use (letters, checks, forms; cache reads not counted).
    # When reached, the run prepares no new job and says so in Today.md; 0 = no budget. Set in My search.
    daily_token_budget: int = 300000
    # daily_start_requests (HQ 14 Dec 23:20): the running app starts one run when out/daily/start_request.json
    # appears (jobfilter/startrequest.py) and stays open for it after its window is closed ("Quit jobfilter" ends it).
    daily_start_requests: bool = True
    # auto_send (HQ 15 Dec, item 2): off by default. Off: a yes on her phone marks the job "approved, send it
    # yourself" and nothing is submitted; Farzad switches it on later.
    auto_send: bool = False
    # Forms (Track B): "claude" = Claude in Chrome through Claude Code (one session per form, form_model);
    # "extension" = the app's own extension. form_permission_mode: Claude Code's permission mode of a form session.
    form_filler: str = "claude"
    # The app's extension beside Claude in Chrome: "uploads" = it only puts the files into the file fields of every
    # page (Claude fills the text and walks the steps); "full" = it fills the whole form (Track A).
    extension_mode: str = "full"
    # Once per daily run Claude Sonnet reads the three weakest and the three best applications (six short requests).
    quality_review: bool = True
    form_model: str = "haiku"
    form_timeout: int = 420
    form_permission_mode: str = "dontAsk"
    # writer_workdir: the one working folder of every writer B session ("" = the app-data folder of this computer).
    writer_workdir: str = ""
    letter_prefetch: int = 0
    # letter_model: the model that writes everything in the CV and the cover letter (letter, keyword lines, CV
    # rewording, "Rewrite with Claude"). "sonnet" (Farzad's decision 2026-12-08, the default since the fix round of
    # 2026-12-12; an empty value means sonnet too, never Haiku) writes better German and follows the rules more
    # reliably, at about 3 to 5 times the tokens per letter; "opus" is allowed; "haiku" only when written. Form
    # answers, field reading and the panel chat always stay on claude_model (Haiku 4.5).
    letter_model: str = "sonnet"
    # letter_effort: the effort of the same CV and letter requests: low, medium or high. Empty = today's requests
    # ("--thinking disabled --effort low"). A set level sends "--effort <level>" alone; Claude Haiku 4.5 has no effort
    # setting, so a level needs letter_model sonnet or opus (doctor says so; claude_writer.effort_problem).
    letter_effort: str = ""
    # letter_check (fix round, HQ 2026-12-12): how the fact check treats a letter and the CV lines Claude wrote for an
    # ad. "review" (default): never refused or replaced by the standard letter because of the check; each doubted
    # sentence stays, is marked and waits for "True, keep" or "Remove" (jobfilter/lettercheck.py). "off": no fact
    # check. "strict": a failing draft is refused (the behaviour before). Hard stops refuse in every mode.
    letter_check: str = "review"
    # Output quality review (2026-12-11): a stored paragraph that fails the fact check stays usable in letters and the
    # doctor and the keyword window warn; true leaves such paragraphs out of letters (the strict behaviour).
    strict_paragraph_bank: bool = False
    claude_model: str = "claude-haiku-4-5"  # "haiku" means the same (claude_writer.resolve_model)
    answer_language: str = "de"
    openai_model: str = "gpt-5-mini"
    home_city: str = ""
    home_coordinates: tuple[float, float] | None = None
    browser: str = "auto"
    jd_archive_dir: Path = Path("Bewerbungen/Stellenarchiv")
    company_ats_location_terms: tuple[str, ...] = (
        "germany", "deutschland", "baden-württemberg", "bavaria", "bayern", "berlin", "bonn",
        "cologne", "düsseldorf", "frankfurt", "hamburg", "hannover", "heidelberg",
        "köln", "munich", "münchen", "nuremberg", "stuttgart", "remote germany", "germany remote",
        "remote - germany", "dach", "emea", "europe",
    )
    staffing_agency_names: tuple[str, ...] = ("FERCHAU", "Brunel")
    # Filter quality (HQ, 2026-12-11): at most this many of every 10 packages of one Prepare come from one staffing
    # agency (recognised from its name, staffing_agency_names or its own words in the ad); the others wait for the
    # next Prepare. 0 switches the cap off.
    staffing_agency_cap: int = 3
    # My search (the person's own settings, HQ 2026-12-13; jobfilter/mysearch.py): "" = from her setup and profile.
    staffing_agencies: str = "yes"       # yes | no
    remote: str = ""                     # yes | no
    travel: str = ""                     # none | some | any
    field_sales: str = ""                # yes | no
    avoid_fields: list[str] = field(default_factory=list)    # words of a job title or employer to leave out
    skip_employers: list[str] = field(default_factory=list)  # employers to leave out
    # career_pages (HQ 14 Dec): addresses of employers' own search-results pages, read like the other sources
    # (no model, robots.txt respected). A line starting with "#" is switched off. Set in My search.
    career_pages: list[str] = field(default_factory=list)
    min_delay: float = 2.5
    max_delay: float = 6.0
    long_pause_every: int = 25
    long_pause_min: float = 15.0
    long_pause_max: float = 30.0
    position_delay_min: float = 3.0
    position_delay_max: float = 5.0
    position_batch_size_min: int = 50
    position_batch_size_max: int = 100
    position_batch_pause_min: float = 60.0
    position_batch_pause_max: float = 120.0
    max_retries: int = 3
    request_timeout: float = 30.0
    max_ads: int = 0
    max_pages: int = 0
    arbeitsagentur_use_api: bool = True
    thresholds: dict[str, int] = field(default_factory=lambda: {"priority": 12, "review": 6})
    user_agents: tuple[str, ...] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    )

    @classmethod
    def load(cls, path: str | Path = "config.yaml", *, validate: bool = True, **overrides: Any) -> "Config":
        config_path = Path(path).expanduser().resolve()
        raw: dict[str, Any] = {}
        if config_path.exists():
            raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        allowed = {item.name for item in fields(cls)}
        unknown = set(raw) - allowed
        if unknown:
            raise ValueError(f"Unknown config keys: {', '.join(sorted(unknown))}")
        raw.update({key: value for key, value in overrides.items() if value is not None})
        base = config_path.parent
        for key in (
            "keywords_path",
            "cache_dir",
            "database_path",
            "output_dir",
            "companies_path",
            "indeed_import_path",
            "urls_path",
            "job_documents_dir",
            "application_workbook",
            "application_output_dir",
            "github_catalog_path",
            "github_cache_path",
            "applicant_profile_path",
            "answer_bank_path",
            "cv_data_path",
            "evidence_path",
            "cv_selection_dir",
            "experience_bank_path",
            "attachment_index_path",
            "autofill_extension_dir",
            "application_archive_dir",
            "jd_archive_dir",
        ):
            if key in raw:
                value = Path(raw[key]).expanduser()
                raw[key] = value if value.is_absolute() else (base / value).resolve()
        for key in (
            "user_agents",
            "application_attachment_allowlist",
            "application_residence_attachment_names",
            "enrolment_attachment_names",
            "staffing_agency_names",
            "home_coordinates",
            "company_ats_location_terms",
        ):
            if key in raw and raw[key] is not None:
                raw[key] = tuple(raw[key])
        if "application_formats" in raw:
            value = raw["application_formats"]
            items = [value] if isinstance(value, str) else list(value or ())
            raw["application_formats"] = tuple(dict.fromkeys(
                str(item).strip().casefold() for item in items if str(item).strip()
            ))
        if "urls_path" not in raw:  # an older config.yaml: the setup writes urls.txt next to it
            raw["urls_path"] = (base / "urls.txt").resolve()
        if "jd_archive_dir" not in raw:
            archive = raw.get("application_archive_dir") or (base / "Bewerbungen").resolve()
            raw["jd_archive_dir"] = Path(archive) / "Stellenarchiv"
        if not str(raw.get("letter_model") or "").strip():
            raw["letter_model"] = "sonnet"   # an empty value means sonnet for letters and CV lines (2026-12-12)
        result = cls(**raw)
        if validate:
            result.validate()
        from . import applicant, evidence, lettercheck, paragraph_bank, queueorder
        queueorder.configure(result.queue_order)
        lettercheck.configure(result.letter_check,
                              Path(result.answer_bank_path).parent / lettercheck.CONFIRMED_NAME)
        paragraph_bank.configure(strict=result.strict_paragraph_bank)
        applicant.configure(result.applicant_profile_path, result.answer_bank_path)
        # The evidence checker reads lebenslauf_daten.yaml, nachweise.yaml, the profile and the answer bank once per
        # change; without a valid nachweise.yaml only the old checks run.
        evidence.configure(cv_data_path=result.cv_data_path, ledger_path=result.evidence_path,
                           profile=result.applicant_profile_path, bank=result.answer_bank_path,
                           keywords_path=result.keywords_path, selection_dir=result.cv_selection_dir)
        return result

    def validate(self) -> None:
        if not self.contact_email or "@" not in self.contact_email:
            raise ValueError("contact_email must be a real contact email")
        if self.letter_writer not in {"claude", "openai", "standard"}:
            raise ValueError("letter_writer must be claude, openai, or standard")
        if self.writer not in {"agent", "classic"}:
            raise ValueError("writer must be agent or classic")
        if str(self.writer_effort or "").strip().casefold() not in {"low", "medium", "high", "xhigh", "max"}:
            raise ValueError("writer_effort must be low, medium, high, xhigh or max")
        if not 0 <= int(self.daily_jobs or 0) <= 50:
            raise ValueError("daily_jobs must be 0 to 50")
        if not 0 <= int(self.daily_every_hours or 0) <= 24:
            raise ValueError("daily_every_hours must be 0 to 24")
        if not 1 <= int(self.daily_max_runs or 0) <= 24:
            raise ValueError("daily_max_runs must be 1 to 24")
        if not 1 <= int(self.daily_prepare or 0) <= 50:
            raise ValueError("daily_prepare must be 1 to 50")
        if not 0 <= int(self.daily_auto or 0) <= int(self.daily_prepare):
            raise ValueError("daily_auto must be 0 to daily_prepare")
        for name, allowed in (("staffing_agencies", {"yes", "no"}), ("remote", {"", "yes", "no"}),
                              ("travel", {"", "none", "some", "any"}), ("field_sales", {"", "yes", "no"})):
            if str(getattr(self, name) or "") not in allowed:
                raise ValueError(f"{name} must be one of: {', '.join(sorted(item or '(empty)' for item in allowed))}")
        for name in ("avoid_fields", "skip_employers", "career_pages"):
            if not isinstance(getattr(self, name), list):
                raise ValueError(f"{name} must be a list")
        for address in self.career_pages:
            text = str(address or "").strip().lstrip("#").strip()
            if text and not text.startswith(("https://", "http://")):
                raise ValueError(f"career_pages: {text[:80]} is not a web address (https://...)")
        if self.extension_mode not in {"full", "uploads"}:
            raise ValueError("extension_mode must be full or uploads")
        if self.form_filler not in {"claude", "extension"}:
            raise ValueError("form_filler must be claude or extension")
        if self.form_permission_mode not in {"dontAsk", "auto", "acceptEdits", "default"}:
            raise ValueError("form_permission_mode must be dontAsk, auto, acceptEdits or default")
        if not 60 <= int(self.writer_timeout or 0) <= 3600:
            raise ValueError("writer_timeout must be 60 to 3600 seconds")
        if self.letter_model and not any(name in self.letter_model.casefold() for name in ("haiku", "sonnet", "opus")):
            raise ValueError("letter_model must be Sonnet, Opus or Haiku (empty means Sonnet)")
        if str(self.letter_check or "").strip().casefold() not in {"review", "off", "strict"}:
            raise ValueError("letter_check must be review, off or strict")
        if str(self.letter_effort or "").strip().casefold() not in {"", "low", "medium", "high"}:
            raise ValueError("letter_effort must be empty, low, medium or high")
        if "haiku" not in self.claude_model.casefold():
            raise ValueError("claude_model must be Haiku, the lowest Claude model used by jobfilter")
        if self.queue_order not in {"lists", "chance"}:
            raise ValueError("queue_order must be lists or chance")
        if self.urls_enabled is not None and not isinstance(self.urls_enabled, bool):
            raise ValueError("urls_enabled must be true or false (or left out)")
        if self.seniority and self.seniority not in {"entry", "professional", "senior", "lead"}:
            raise ValueError("seniority must be empty, entry, professional, senior or lead")
        if self.chance_weights:
            from .chance import settings as chance_settings
            chance_settings(self.chance_weights)   # a wrong key or value stops here, with its name
        if self.answer_language not in {"de", "en", "auto"}:
            raise ValueError("answer_language must be de, en or auto")
        if self.letter_prefetch not in {0, 1}:
            raise ValueError("letter_prefetch must be 0 or 1")
        if self.min_delay < 2.5 or self.max_delay < self.min_delay:
            raise ValueError("delays must satisfy 2.5 <= min_delay <= max_delay")
        if self.long_pause_every < 1:
            raise ValueError("long_pause_every must be positive")
        if self.position_delay_min < 0 or self.position_delay_max < self.position_delay_min:
            raise ValueError("position delays must satisfy 0 <= position_delay_min <= position_delay_max")
        if self.position_batch_size_min < 1 or self.position_batch_size_max < self.position_batch_size_min:
            raise ValueError("position batch sizes must satisfy 1 <= position_batch_size_min <= position_batch_size_max")
        if self.position_batch_pause_min < 0 or self.position_batch_pause_max < self.position_batch_pause_min:
            raise ValueError(
                "position batch pauses must satisfy 0 <= position_batch_pause_min <= position_batch_pause_max"
            )
        if not 0 <= self.max_retries <= 3:
            raise ValueError("max_retries must be between 0 and 3")
        if self.max_ads < 0:
            raise ValueError("max_ads must be zero (unlimited) or positive")
        if self.max_pages < 0:
            raise ValueError("max_pages must be zero (unlimited) or positive")
        if self.application_limit < 1:
            raise ValueError("application_limit must be positive")
        if not isinstance(self.staffing_agency_cap, int) or isinstance(self.staffing_agency_cap, bool) \
                or not 0 <= self.staffing_agency_cap <= 10:
            raise ValueError("staffing_agency_cap must be a whole number from 0 (off) to 10")
        if self.application_max_age_days < 1:
            raise ValueError("application_max_age_days must be positive")
        unknown_formats = [name for name in self.application_formats if name not in APPLICATION_FORMATS]
        if not self.application_formats or unknown_formats:
            raise ValueError(
                "application_formats must list one or more of: " + ", ".join(APPLICATION_FORMATS)
                + (f" (unknown: {', '.join(unknown_formats)})" if unknown_formats else "")
            )
        if self.applicant_status not in {"enrolled", "graduating", "exams_done", "graduated", "professional", "needs_confirmation"}:
            raise ValueError(
                "applicant_status must be enrolled, graduating, exams_done, graduated, professional, or needs_confirmation"
            )
        if self.applicant_status == "graduated" and not self.graduation_date.strip():
            raise ValueError("graduation_date is required when applicant_status is graduated")
        if self.checkpoint_every < 1:
            raise ValueError("checkpoint_every must be positive")
        if self.github_projects_enabled and not self.github_user.strip():
            raise ValueError("github_user is required when github_projects_enabled is true")
        if self.github_sync_max_age_days < 0:
            raise ValueError("github_sync_max_age_days must be 0 (never sync automatically) or positive")
        if not self.user_agents:
            raise ValueError("at least one user agent is required")
        if bool(self.home_city.strip()) != (self.home_coordinates is not None):
            raise ValueError("Set home_city and home_coordinates in config.yaml (guide/11)")
        if self.home_coordinates is not None and (len(self.home_coordinates) != 2 or not all(isinstance(value, (int, float)) for value in self.home_coordinates)):
            raise ValueError("home_coordinates must contain latitude and longitude")
        if self.browser not in {"auto", "edge", "chrome"}:
            raise ValueError("browser must be auto, edge, or chrome")
        if not self.company_ats_location_terms:
            raise ValueError("company_ats_location_terms must not be empty")
