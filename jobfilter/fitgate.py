"""Filter quality (HQ, 2026-12-11): which found jobs are another profession, the other side of a split field, a
staffing agency's, the same ad posted again, or an ad without text. Local, no model, no network and no tokens.

Everything is judged against the person's own files: the stations and degrees of the CV data
(lebenslauf_daten.yaml) and the targets of keywords.json (the titles of stage 9: priority_title_evidence,
title_boost, the families and the professions the person excluded).

- Profession gate: a job that needs a profession the person does not have goes to REVIEW or out, never to
  PRIORITY. Decided from the title and from what the ad requires, each against the person's stations and degrees
  (PROFESSIONS below). HQ's review of pull request #10: out only when the title names the profession AND the ad
  strictly requires its training or licence with no alternative the person has; everything else is REVIEW with the
  reason. Only an explicit training or licence asks for a profession ("Ausbildung zum Bankkaufmann", "Approbation",
  "Meisterbrief"); knowing a regulation (WpHG, PSD2) does not. A list of alternative degrees is met when any
  alternative is a degree or field of the person's, and a list ending open ("or a related field", "oder
  vergleichbar", "or equivalent experience") never rejects. A title of software and data ("Data Engineer",
  "Solution Engineer") is no other profession for a person whose CV data show data or IT skills.
- Far from the targets: a job whose title shares no field with the person's target titles, families or stations
  and whose tasks name fewer than two of the person's family terms, skills or station fields never gets a package in
  Prepare and is never above Long shot; it stays in the lists and the app offers "Prepare anyway" (far_from_targets).
- Split of a field: some families hold jobs that are different jobs although they share their words: sales inside
  (Innendienst) and in the field (Außendienst, Area Sales Manager, Gebietsverkaufsleiter), dispatching in the office
  and driving. The person's side comes from their own targets and stations; an ad of a side the person has neither
  in a target nor in a station (and that is no target of theirs either) is a different job: out when its title says
  so, REVIEW when only the text does (for example 70 % travel). Another family gets its split by one entry in SPLITS:
  its words, and per side the title words and the text words.
- Staffing agencies are recognised from the employer and the text ("Personalvermittlung",
  "Arbeitnehmerüberlassung", "für unseren Kunden"); one Prepare takes at most ``staffing_agency_cap`` (3) of every ten
  packages from one agency (AgencyCap; 0 switches it off).
- The same ad posted several times (same employer or agency, text similarity 0.8 or more, another title or town) is
  one job: the newest stays, the others are "same ad as ..." and never get a package (same_ads).
- An ad without text (an Arbeitsagentur stub whose employer page was too short) never gets a package; it is listed
  "open the ad yourself" with its link (is_stub).
Every verdict carries one line that says why, in plain English, shown to the person only.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .chance import FIELD_GROUPS
from .keywords import fold, heading, raw_lines

# ------------------------------------------------------------------------------------------------- the person


@dataclass(frozen=True)
class Background:
    """What the gates know of the person: each folded."""
    stations: tuple[str, ...] = ()        # title and description of every work station
    titles: tuple[str, ...] = ()          # the station titles alone
    education: tuple[str, ...] = ()       # degree, field and school of every education entry
    targets: tuple[str, ...] = ()         # target titles and words of keywords.json
    excluded: tuple[str, ...] = ()        # professions the person excluded (keywords.json excluded_title_roles)
    skills: tuple[str, ...] = ()          # the skills of the CV data (applied, not the basic ones of the bank)
    families: tuple[str, ...] = ()        # the strong terms of the families of keywords.json
    tools: tuple[str, ...] = ()           # tools_strong of keywords.json
    labels: tuple[str, ...] = ()          # the parts of the family labels ("Prognose und Planung": prognose, planung)
    wanted: tuple[str, ...] = ()          # the target titles alone (priority_title_evidence, title_boost)
    no_travel: bool = False               # the person excluded travel or field work (Search fix, 2026-12-12)

    @property
    def text(self) -> str:
        return " | ".join((*self.stations, *self.education))

    @property
    def empty(self) -> bool:
        return not (self.stations or self.education)


def _terms(group: object) -> list[str]:
    values = group.get("terms", []) if isinstance(group, Mapping) else group if isinstance(group, list) else []
    return [str(value) for value in values or [] if str(value).strip()]


def background(cv_data: Mapping[str, Any] | None, keywords: Mapping[str, Any] | None = None,
               intake: Mapping[str, Any] | None = None) -> Background:
    """The person's background from the CV data and keywords.json; ``intake`` may give {"travel": answer} (the
    profile's travel willingness)."""
    cv_data = cv_data or {}
    stations, titles, education = [], [], []
    for station in cv_data.get("work") or []:
        if not isinstance(station, Mapping):
            continue
        title = fold(station.get("title") or "")
        lines = [fold(line) for line in station.get("description") or [] if str(line).strip()]
        stations.append(" ".join([title, *lines]).strip())
        titles.append(title)
    for entry in cv_data.get("education") or []:
        if isinstance(entry, Mapping):
            parts = [entry.get(name) for name in ("degree", "field", "school")]
            parts += list(entry.get("description") or [])
            education.append(fold(" ".join(str(part) for part in parts if part)))
    targets: list[str] = []
    excluded: list[str] = []
    families: list[str] = []
    labels: list[str] = []
    tools: list[str] = []
    wanted: list[str] = []
    if keywords:
        for name in ("priority_title_evidence", "title_boost"):
            targets += [fold(term) for term in _terms(keywords.get(name))]
        wanted = [term.strip() for term in targets if term.strip()]
        for family in (keywords.get("cv_families") or {}).values():
            if isinstance(family, Mapping):
                label = fold(family.get("label") or "")
                targets.append(label)
                labels += [part.strip() for part in re.split(r",|&|/|\bund\b|\band\b", label) if part.strip()]
                families += [fold(term) for term in _terms(family.get("strong_terms"))]
        targets += families
        tools = [fold(term) for term in _terms(keywords.get("tools_strong"))]
        exclusion = (keywords.get("hard_exclusion") or {}).get("excluded_title_roles") or {}
        excluded = [fold(term) for term in _terms(exclusion)]
    skills = tuple(fold(str(skill)) for skill in cv_data.get("skills") or [] if str(skill).strip())
    travel = (intake or {}).get("travel") if isinstance(intake, Mapping) else None
    no_travel = any(TRAVEL_EXCLUSION.search(term) for term in excluded) or says_no_travel(travel)
    return Background(tuple(stations), tuple(titles), tuple(education),
                      tuple(term for term in targets if term), tuple(term for term in excluded if term), skills,
                      tuple(dict.fromkeys(term for term in families if term)),
                      tuple(dict.fromkeys(term for term in tools if term)),
                      tuple(dict.fromkeys(part for part in labels if len(part) >= 4)),
                      tuple(dict.fromkeys(wanted)), no_travel)


# Search fix (2026-12-12): a person excluded travel when an excluded word is field work or travel, or when the profile's
# travel answer (travel_willingness, constraints.travel) is a no.
TRAVEL_EXCLUSION = re.compile(r"aussendienst|field sales|reise|travel|dienstreise|montage")


def says_no_travel(value: object) -> bool:
    """A travel answer that is a no: "nein", "keine", "keine Reisetätigkeit", "no", "none", "0 %"."""
    text = fold(value or "").strip(" .!")
    return bool(re.match(r"(?:nein|keine?|no|none|not|nicht)\b|0 ?%", text))


def background_from_config(config: Any) -> Background | None:
    """The background of the person whose config.yaml this is; None when neither CV data nor keywords can be read."""
    from .cvdata import CvDataError, load_cv_data
    from .scoring import load_keywords
    try:
        cv_data = load_cv_data(config.cv_data_path)
    except (CvDataError, OSError, ValueError, TypeError, AttributeError):
        cv_data = {}
    try:
        keywords = load_keywords(config.keywords_path)
    except (OSError, ValueError, TypeError, AttributeError):
        keywords = {}
    if not cv_data and not keywords:
        return None
    travel = ""
    try:
        import yaml
        profile = yaml.safe_load(Path(config.applicant_profile_path).read_text(encoding="utf-8-sig")) or {}
        if isinstance(profile, Mapping):
            travel = str(profile.get("travel_willingness") or (profile.get("constraints") or {}).get("travel") or "")
    except (OSError, ValueError, TypeError, AttributeError, ImportError):
        pass
    except Exception:  # noqa: BLE001 - a broken profile file never stops the search
        pass
    from .mysearch import adjust
    return adjust(background(cv_data, keywords, {"travel": travel}), config)   # her My search settings


# ------------------------------------------------------------------------------------------------- the verdict


@dataclass(frozen=True)
class Verdict:
    rule: str          # profession_gate or split_gate
    out: bool          # True: out; False: REVIEW (never PRIORITY)
    reason: str        # one line, plain English

    @property
    def stage(self) -> str:
        return self.rule


# ------------------------------------------------------------------------------------------------- the ad's lines

_SKIP = {"offer", "about", "legal", "apply", "contact", "benefits"}
NICE = re.compile(r"von vorteil|wuenschenswert|nice to have|a plus|is a plus|preferred|ideally|idealerweise|"
                  r"gerne?\b|waere schoen|optional|willkommen|erwuenscht|hilfreich|pluspunkt")


def requirement_lines(ad: str) -> list[str]:
    """The ad's lines outside the company text, the benefits and the legal text, folded (an ad the lists keep on one
    line is cut before its headings and bullets first)."""
    lines, section = [], ""
    for raw in raw_lines(ad):
        found = heading(raw) if raw.strip() else None
        if found is not None:
            section = found[0]
            if not found[1]:
                continue
        if section in _SKIP or not raw.strip():
            continue
        lines += [fold(part) for part in re.split(r"(?<=[.!?])\s+", raw) if part.strip()]
    return lines


# ------------------------------------------------------------------------------------------------- professions

@dataclass(frozen=True)
class Profession:
    key: str
    label: str
    title: re.Pattern[str]          # the profession in a job title (folded)
    asks: re.Pattern[str]           # the profession asked in a requirement line (folded)
    has: re.Pattern[str]            # the profession in the person's stations and degrees (folded)


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


# What a profession needs: a training (Ausbildung), a degree, an exam or a licence the person's CV must show. The
# patterns read folded text (ä = ae, ß = ss). HQ's review of pull request #10: only an explicit training or licence
# asks for a profession ("abgeschlossene Ausbildung zum Bankkaufmann", "Approbation", "Meisterbrief", "Zulassung als
# Rechtsanwalt"); knowing a regulation (WpHG, PSD2, MaRisk, KWG, § 34d) is knowledge, no profession.
_DEGREE = r"(?:studium|studiums|studienabschluss|hochschulabschluss|abschluss|degree|bachelor|master|diplom)"
_TRAINING = r"(?:ausbildung|lehre|gesellenbrief|gesellen\w*|abschluss|examen|pruefung|qualifikation|weiterbildung)"
PROFESSIONS: tuple[Profession, ...] = (
    Profession("engineer", "an engineering degree",
               _rx(r"ingenieur|dipl\.?-?\s?ing\b|\b(?:sales|vertriebs|service|field|application|applications|process|"
                   r"prozess|project|projekt|mechanical|electrical|maschinenbau|elektro|design|test|konstruktions|"
                   r"entwicklungs|automation|automatisierungs)[\s-]?engineer\b"),
               _rx(_DEGREE + r"\b[^.;]{0,60}\b(?:des |der |im |in |of )?(?:maschinenbau\w*|elektrotechnik|"
                   r"verfahrenstechnik|mechatronik|automatisierungstechnik|ingenieur\w*|engineering|nachrichtentechnik|"
                   r"versorgungstechnik|kunststofftechnik|feinwerktechnik|antriebstechnik|bauingenieur\w*)|"
                   r"(?:maschinenbau\w*|elektrotechnik|verfahrenstechnik|ingenieurwissenschaft\w*)[^.;]{0,25}"
                   r"(?:studium|studiums)|ingenieurstudium|technische[sn]? (?:studium|studiums|hochschulstudium)|"
                   r"dipl\.?-?\s?ing\b"),
               _rx(r"ingenieur|engineer|maschinenbau|elektrotechnik|verfahrenstechnik|mechatronik|"
                   r"automatisierungstechnik|ingenieurwesen|physik\b|b\.? ?eng|m\.? ?eng")),
    Profession("technician", "a technical training (technician, electronics or mechanics)",
               _rx(r"techniker|technician|mechatroniker|elektroniker|elektriker|mechaniker|\bmonteur|"
                   r"anlagenmechaniker|installateur|kaelteanlagenbauer|anlagenbauer|schlosser|"
                   r"elektrofachkraft|servicemonteur"),
               _rx(r"(?:ausbildung|lehre|gesellenbrief|gesellen)\b[^.;]{0,70}(?:mechatroniker\w*|elektroniker\w*|"
                   r"mechaniker\w*|elektriker\w*|anlagenmechaniker\w*|kaelteanlagenbauer\w*|anlagenbauer\w*|"
                   r"installateur\w*|metallbauer\w*|schlosser\w*|kfz\w*|elektrofachkraft|medizintechniker\w*)|"
                   r"staatlich gepruefte?r? techniker|\btechniker\b[^.;]{0,30}(?:elektro|maschinen|automatisierung|"
                   r"fachrichtung|mechatronik)|technische ausbildung|technischen ausbildung|elektrofachkraft|"
                   r"\bmeister(?:brief|pruefung|titel)\b|\bmeister\b(?! ?(?:schule|haft))[^.;]{0,30}(?:pruefung|brief|titel)|"
                   r"medizintechniker"),
               _rx(r"techniker|technician|mechatronik|mechatroniker|elektroniker|elektriker|mechaniker|monteur|"
                   r"installateur|anlagenmechaniker|schlosser|meister\b|elektrotechnik")),
    Profession("trade", "a craft training (for example carpenter)",
               _rx(r"tischler|schreiner|zimmerer|maler\b|lackierer|fliesenleger|dachdecker|maurer|"
                   r"kuechenmonteur|moebelmonteur|bodenleger|glaser\b|steinmetz|stuckateur"),
               _rx(r"(?:ausbildung|lehre|gesellen\w*)\b[^.;]{0,60}(?:tischler\w*|schreiner\w*|zimmerer\w*|maler\w*|"
                   r"lackierer\w*|fliesenleger\w*|dachdecker\w*|maurer\w*|bodenleger\w*|glaser\w*|stuckateur\w*)|"
                   r"handwerkliche ausbildung|abgeschlossene handwerk\w*|\bmeisterbrief\b"),
               _rx(r"tischler|schreiner|zimmerer|maler\b|lackierer|fliesenleger|dachdecker|maurer|bodenleger|"
                   r"glaser\b|handwerk")),
    Profession("bank", "a banking training (Bankkaufmann or Bankkauffrau)",
               _rx(r"bankkauf|bankberater|firmenkundenberater|privatkundenberater|kreditsachbearbeit|"
                   r"anlageberater|vermoegensberater|finanzberater|kundenberater (?:bank|sparkasse)"),
               _rx(r"bankkauf(?:mann|frau|leute)\w*|bankfachwirt\w*|bankbetriebswirt\w*|bankausbildung|"
                   r"(?:ausbildung|lehre)\b[^.;]{0,30}(?:bank|sparkasse)\w*|"
                   r"sachkunde\w*[^.;]{0,40}(?:34 ?[fhi]\b|wphg|wertpapier\w*|finanzanlage\w*)|"
                   r"(?:34 ?[fhi]|wphg)[^.;]{0,30}(?:erlaubnis|zulassung|sachkunde)\w*|"
                   r"(?:erlaubnis|zulassung)[^.;]{0,30}34 ?[fhi]\b"),
               _rx(r"bankkauf|bankfachwirt|bankbetriebswirt|\bbank\b|sparkasse|kreditinstitut|finanzberat|"
                   r"anlageberat|banking|finance\b|finanzwirt")),
    Profession("insurance", "an insurance training or the licence under § 34d GewO",
               _rx(r"versicherungskauf|versicherungsfach|versicherungsvertret|versicherungsmakler|versicherungsberater|"
                   r"vorsorgeberater|kauf(?:mann|frau|leute) fuer versicherungen"),
               _rx(r"versicherungskauf\w*|kauf(?:mann|frau|leute) fuer versicherungen\w*|versicherungsfachwirt\w*|"
                   r"versicherungsfach(?:mann|frau)\w*|sachkunde\w*[^.;]{0,40}(?:34 ?d\b|versicherung\w*)|"
                   r"34 ?d\b[^.;]{0,30}(?:erlaubnis|zulassung|sachkunde|ihk)\w*|(?:erlaubnis|zulassung)[^.;]{0,30}34 ?d\b"),
               _rx(r"versicherung|34 ?d\b|vorsorge")),
    Profession("real_estate", "a real-estate licence (§ 34c GewO) or training",
               _rx(r"immobilien(?:berater|makler|kauf|verwalter|fachwirt)|makler"),
               _rx(r"34 ?c\b[^.;]{0,30}(?:erlaubnis|zulassung|sachkunde)\w*|(?:erlaubnis|zulassung|sachkunde)\w*"
                   r"[^.;]{0,30}34 ?c\b|immobilienkauf(?:mann|frau|leute)\w*|immobilienfachwirt\w*|"
                   r"(?:ausbildung|lehre)\b[^.;]{0,30}immobilien\w*"),
               _rx(r"immobilien|makler|34 ?c\b")),
    Profession("care", "a nursing or care exam",
               _rx(r"pflegefach|krankenpfleg|altenpfleg|kinderkrankenpfleg|pflegekraft|pflegehelfer|hebamme|"
                   r"heilerziehungspfleg"),
               _rx(r"examiniert\w*|pflegeexamen|staatlich anerkannte\w* (?:pflege|alten|kranken|heilerziehung)\w*|"
                   r"(?:ausbildung|abschluss|examen)\b[^.;]{0,40}(?:pflegefach\w*|krankenpfleg\w*|altenpfleg\w*|"
                   r"kinderkrankenpfleg\w*|heilerziehungspfleg\w*|pflege)\b|(?:pflegefach(?:kraft|frau|mann)|"
                   r"krankenpfleger\w*|altenpfleger\w*)[^.;]{0,30}(?:ausbildung|examen|abschluss)|hebamme"),
               _rx(r"pflege|krankenpfleg|altenpfleg|nursing|hebamme|heilerziehung")),
    Profession("medical", "a medical training (for example Medizinische Fachangestellte)",
               _rx(r"medizinische[rn]? fachangestellte|\bmfa\b|arzthelfer|zahnmedizinische|\bpta\b|apotheker|"
                   r"physiotherapeut|ergotherapeut|logopaed|\barzt\b|aerztin|rettungssanitaeter|notfallsanitaeter"),
               _rx(r"approbation|(?:ausbildung|abschluss|examen|staatlich anerkannt)\w*\b[^.;]{0,40}"
                   r"(?:medizinische\w* fachangestellte\w*|\bmfa\b|arzthelfer\w*|zahnmedizinische\w*|\bpta\b|"
                   r"physiotherapeut\w*|ergotherapeut\w*|logopaed\w*|rettungssanitaeter\w*|notfallsanitaeter\w*)|"
                   r"(?:medizinische\w* fachangestellte|\bmfa\b|arzthelfer|physiotherapeut|ergotherapeut|"
                   r"notfallsanitaeter|rettungssanitaeter)\w*[^.;]{0,30}(?:ausbildung|examen|abschluss)"),
               _rx(r"medizinisch|arzthelfer|\bmfa\b|zahnmedizin|pharmazeut|apothek|physiotherap|ergotherap|"
                   r"sanitaeter|medizin")),
    Profession("tax_law", "a tax or law training",
               _rx(r"steuerfachangestellte|steuerberater|rechtsanwaltsfachangestellte|notarfachangestellte|"
                   r"rechtsanwalt|syndikus|jurist|justiziar|justitiar|bilanzbuchhalter|lohnbuchhalter|legal counsel|"
                   r"\bcounsel\b|lawyer|attorney"),
               _rx(r"(?:ausbildung|abschluss|examen|qualifikation|weiterbildung|pruefung)\w*\b[^.;]{0,40}"
                   r"(?:steuerfachangestellte|steuerberater|rechtsanwaltsfachangestellte|notarfachangestellte|"
                   r"bilanzbuchhalter|lohnbuchhalter|steuerfachwirt)\w*|(?:steuerfachangestellte|"
                   r"rechtsanwaltsfachangestellte|notarfachangestellte|bilanzbuchhalter|steuerfachwirt)\w*[^.;]{0,30}"
                   r"(?:ausbildung|abschluss|pruefung)|steuerberaterexamen|steuerberaterpruefung|"
                   r"(?:zweite\w*|zwei|beide\w*) (?:juristische\w* )?staatsexam\w*|volljurist\w*|"
                   r"zulassung als rechtsanwalt\w*|anwaltszulassung|rechtsanwaltszulassung"),
               _rx(r"steuer|rechtsanwalt|jura\b|rechtswissenschaft|jurist|notar|bilanzbuchhalt|lohnbuchhalt|"
                   r"\blaw\b|ll\.? ?m\b")),
    Profession("education", "a teaching or childcare qualification",
               _rx(r"erzieher|lehrer|lehrkraft|sozialpaedagog|kindheitspaedagog|kinderpfleger"),
               _rx(r"staatlich anerkannte\w* (?:erzieher|kinderpfleger|heilpaedagog|sozialpaedagog)\w*|"
                   r"(?:ausbildung|abschluss|studium)\b[^.;]{0,40}(?:erzieher|kinderpfleger|sozialpaedagog|"
                   r"kindheitspaedagog|heilpaedagog)\w*|lehramt\w*|referendariat|lehrbefaehigung"),
               _rx(r"erzieher|lehramt|lehrer|paedagog|kinderpfleg")),
    # Software and data (HQ's review: "Data Engineer", "Solution Engineer", "Forward Deployed Engineer" are this,
    # not engineering); a person whose CV data show data or IT skills has it (skilled_professions).
    Profession("software", "an IT degree (Informatik or computer science)",
               _rx(r"softwareentwickler|software[- ]?(?:engineer|developer|architect)|(?<!business )(?<!business-)"
                   r"(?<!new )developer|programmierer|data engineer|solutions? engineer|forward deployed engineer|"
                   r"machine learning engineer|\bml engineer|devops|backend engineer|frontend engineer|"
                   r"full[- ]?stack"),
               _rx(_DEGREE + r"\b[^.;]{0,60}(?:informatik|computer science|software engineering)|informatikstudium"),
               _rx(r"informatik|computer science|software|entwickler|developer|programmier|data engineer")),
    Profession("it_ops", "an IT training (Fachinformatiker)",
               _rx(r"fachinformatiker|systemadministrator|it-administrator|netzwerkadministrator|"
                   r"it-systemelektroniker|systemintegrator|it-support\w*|helpdesk"),
               _rx(r"(?:ausbildung|abschluss|lehre)\b[^.;]{0,40}(?:fachinformatiker|it-systemelektroniker|"
                   r"it-systemkaufmann|it-systemkauffrau)\w*|(?:fachinformatiker|it-systemelektroniker)\w*[^.;]{0,30}"
                   r"(?:ausbildung|abschluss)"),
               _rx(r"fachinformatiker|systemadministr|it-administr|netzwerkadministr|it-systemelektroniker|it-support")),
    Profession("logistics", "a logistics training (for example Fachkraft für Lagerlogistik) or a truck licence",
               _rx(r"fachkraft fuer lagerlogistik|fachlagerist|berufskraftfahrer|lkw-fahrer|kraftfahrer|"
                   r"staplerfahrer"),
               _rx(r"fachkraft fuer lagerlogistik|fachlagerist\w*|staplerschein|gabelstaplerschein|"
                   r"fuehrerschein\w* (?:der )?(?:klasse )?c(?:e|1e?)?\b|berufskraftfahrer\w*|modul 95|"
                   r"(?:ausbildung|abschluss)\b[^.;]{0,40}(?:kaufmann|kauffrau|kaufleute) fuer (?:spedition|"
                   r"verkehrsservice|lagerlogistik)\w*|speditionskauf(?:mann|frau|leute)"),
               _rx(r"lager|logistik|kraftfahrer|stapler|fahrer|spedition")),
)
_TITLE_ONLY_MARK = re.compile(r"\b(?:m/w/d|w/m/d|m/f/d|d/m/w|all genders?)\b")
# A requirement line offering a way the person has: a commercial training or degree ("kaufmännische Ausbildung",
# "Studium der BWL") or "comparable" with a commercial word; checked against the person's own degrees.
COMMERCIAL = re.compile(r"kaufmaenn\w*|kauf(?:mann|frau|leute)\b|betriebswirt\w*|\bbwl\b|wirtschaftswissenschaft\w*|"
                        r"business administration|wirtschaftsstudium|oekonom\w*")


def _commercial(bg: Background) -> bool:
    return bool(COMMERCIAL.search(bg.text) or re.search(r"management|marketing|vertrieb|sales|wirtschaft", " ".join(bg.education)))


def professions_of(bg: Background) -> set[str]:
    """The professions the person's station titles and degrees show (not the descriptions: "Großkunden aus dem
    Maschinenbau" is a customer, no engineering degree): the trainings they have."""
    text = " | ".join((*bg.titles, *bg.education))
    return {profession.key for profession in PROFESSIONS if profession.has.search(text)}


# Data and IT skills (HQ's review of pull request #10): a person whose CV data name two or more of them in the skills
# or in the stations works in software and data, so "Data Engineer" or "Solution Engineer" is no other profession.
DATA_IT_SKILLS = re.compile(r"(?<![a-z0-9])(?:python|sql|r|java|javascript|typescript|scala|c\+\+|c#|dbt|spark|"
                            r"airflow|pandas|numpy|scikit-learn|sklearn|tensorflow|pytorch|git|github|docker|kubernetes|"
                            r"aws|azure|gcp|terraform|power bi|tableau|looker|snowflake|databricks|etl)(?![a-z0-9])")


def skilled_professions(bg: Background) -> set[str]:
    """The professions the person's applied skills show (only software and data so far)."""
    found = set(DATA_IT_SKILLS.findall(" | ".join((*bg.skills, *bg.stations))))
    return {"software"} if len(found) >= 2 else set()


# Fields of study and work that stand for one another in a list of alternative degrees (HQ's review of #10, A1).
FIELDS: tuple[tuple[str, ...], ...] = (
    ("betriebswirtschaft", "bwl", "business", "management", "wirtschaftswissenschaft", "economics", "oekonom",
     "volkswirtschaft", "vwl", "wirtschaftsstudium", "kaufmaenn", "commerce", "finance", "finanzwirtschaft", "marketing"),
    ("informatik", "computer science", "business informatics", "wirtschaftsinformatik", "information systems",
     "software engineering"),
    ("data science", "data analytics", "statistik", "statistics", "mathematik", "mathematics", "quantitativ",
     "datenanalyse", "data analysis", "analytics"),
    ("ingenieur", "engineering", "maschinenbau", "elektrotechnik", "verfahrenstechnik", "mechatronik"),
    ("physik", "physics", "chemie", "chemistry", "biologie", "biology", "naturwissenschaft", "natural science"),
    ("sozialwissenschaft", "social science", "soziologie", "sociology", "psychologie", "psychology",
     "politikwissenschaft", "political science"),
    ("geisteswissenschaft", "humanities", "geschichte", "history", "germanistik", "philosophie", "philosophy",
     "kulturwissenschaft", "linguistik", "literaturwissenschaft"),
    ("rechtswissenschaft", "jura", "law", "jurist"),
    ("pflege", "nursing", "medizin", "medicine", "gesundheit", "health"),
    ("paedagogik", "erziehungswissenschaft", "lehramt", "education"),
    ("lebensmittel", "food", "ernaehrung", "nutrition"),
    ("logistik", "logistics", "supply chain", "verkehrswirtschaft"),
)
# A list of alternatives that ends open ("or a related field", "oder vergleichbar", "or equivalent experience")
# never rejects.
OPEN_LIST = re.compile(
    r"\bor (?:a |an |any )?(?:other )?(?:related|similar|comparable|relevant|equivalent)\b|\bor equivalent\b|"
    r"equivalent (?:practical |work |professional )?experience|\boder (?:eine?[nmrs]? )?(?:vergleichbar|aehnlich|"
    r"verwandt|entsprechend|gleichwertig)\w*|\bbzw\.? (?:eine?[nmrs]? )?vergleichbar\w*|\bo\.\s?ae\.|"
    r"vergleichbare\w* (?:qualifikation|ausbildung|studiengang|studiengangs|abschluss|fachrichtung|studium)|"
    r"(?:related|similar|comparable) (?:field|discipline|degree|area|subject)")
_ALTERNATIVES = re.compile(r",|;|/|\b(?:oder|or|bzw\.?|und/oder|and/or|alternativ\w*)\b")
_ALTERNATIVE_WORD = re.compile(r"/|\b(?:oder|or|bzw\.?|alternativ\w*)\b")


def person_fields(bg: Background) -> list[tuple[str, ...]]:
    """The fields of the person's degrees and station titles (FIELDS)."""
    text = " | ".join((*bg.education, *bg.titles))
    return [group for group in FIELDS if any(member in text for member in group)]


def _strict(line: str, profession: Profession, bg: Background, mine: set[str],
            fields: Sequence[tuple[str, ...]] = ()) -> bool:
    """The line requires ``profession`` with no alternative the person has: not as a nice-to-have, no list that
    ends open ("or a related field"), and no alternative of the list that matches a degree or field of the person,
    a commercial training or degree she has, or another profession she has (HQ's review of #10, A1)."""
    if NICE.search(line) or OPEN_LIST.search(line):
        return False
    # "A, B oder C" is a list of alternatives; "A, B" without "oder" asks for both.
    pieces = [piece for piece in (_ALTERNATIVES.split(line) if _ALTERNATIVE_WORD.search(line) else [line])
              if piece.strip()]
    if len(pieces) > 1:
        for piece in pieces:
            if profession.asks.search(piece):
                continue          # "zur Bankkauffrau oder zum Bankkaufmann": the same training twice
            if any(member in piece for group in fields for member in group):
                return False      # "Wirtschaftsinformatik, BWL ...": the business degree is hers
            if COMMERCIAL.search(piece) and _commercial(bg):
                return False      # "technische oder kaufmännische Ausbildung": the commercial way is hers
            if any(other.key in mine and other is not profession and other.asks.search(piece) for other in PROFESSIONS):
                return False
    return True


def _snippet(line: str, match: re.Match[str]) -> str:
    start = max(0, match.start() - 30)
    text = line[start:match.end() + 30].strip(" ,;.")
    return (("..." if start else "") + text)[:90]


def _target_title(title: str, bg: Background) -> bool:
    folded = fold(title)
    return any(len(term) > 3 and term in folded for term in bg.targets if term)


def profession_gate(title: str, ad: str, bg: Background | None) -> Verdict | None:
    """Another profession (HQ's review of #10, A4): out only when the title names a profession the person does not
    have AND the ad strictly requires its training with no alternative she has; a strict requirement alone or the
    title alone moves the job to REVIEW with the reason. A title of software and data is no other profession for a
    person whose CV data show data or IT skills."""
    if bg is None or bg.empty:
        return None
    trained = professions_of(bg)
    mine = trained | skilled_professions(bg)
    fields = person_fields(bg)
    folded_title = _TITLE_ONLY_MARK.sub(" ", fold(title))
    title_missing = [item for item in PROFESSIONS if item.key not in mine and item.title.search(folded_title)]
    asked: list[tuple[Profession, str]] = []
    for line in requirement_lines(ad):
        for item in PROFESSIONS:
            if item.key in trained or any(item is found for found, _ in asked):
                continue
            match = item.asks.search(line)
            if match and _strict(line, item, bg, trained, fields):
                asked.append((item, _snippet(line, match)))
    for item, snippet in asked:
        if any(found.key == item.key for found in title_missing):
            return Verdict("profession_gate", True,
                           f"Needs {item.label} (\"{snippet}\"), which your CV does not show")
    if asked:
        item, snippet = asked[0]
        return Verdict("profession_gate", False, f"Asks for {item.label} (\"{snippet}\"), which your CV does not show")
    if title_missing:
        return Verdict("profession_gate", False,
                       f"The title names a profession your CV does not show ({title_missing[0].label})")
    return None


# ------------------------------------------------------------------------------------------------- splits of a field

@dataclass(frozen=True)
class Side:
    name: str
    title: re.Pattern[str]
    text: re.Pattern[str] | None = None
    office: bool = False            # field sales: the title and the whole ad decide together (field_sales below)


@dataclass(frozen=True)
class Split:
    name: str
    family: re.Pattern[str]          # the field's words: the split applies to a person with a target in it
    sides: tuple[Side, ...]


SPLITS: tuple[Split, ...] = (
    Split("sales", _rx(r"vertrieb|sales|verkauf|verkaeufer|key account|account manag|kundenbetreu|kundenberat|"
                       r"business develop|akquise|aussendienst|innendienst"), (
        Side("inside sales (Innendienst)",
             _rx(r"innendienst|inside sales|insidesales|telesales|tele-sales|telefonvertrieb|telefonische\w* vertrieb|"
                 r"telefonische\w* verkauf|sales support|vertriebsassist|auftragsabwicklung|auftragssachbearb|"
                 r"backoffice|back office|customer success|sales operations|vertriebssachbearb")),
        Side("field sales (Außendienst)",
             _rx(r"aussendienst|field sales|area sales|regional sales|gebietsverkauf|gebietsleiter|gebietsverkaeufer|"
                 r"gebietsrepraesentant|regionalverkauf|bezirksleiter|reisende[rnm]?\b|handelsvertret|"
                 r"territory manager|verkaufsrepraesentant|vertriebsrepraesentant|mobile[rn]? vertrieb"),
             _rx(r"reisetaetigkeit (?:von )?(?:ca\.? |etwa |rund |bis zu |ueber )?(?:[5-9]\d|100) ?%|"
                 r"(?:[5-9]\d|100) ?% reisetaetigkeit|ueberwiegend (?:im aussendienst|unterwegs|beim kunden)|"
                 r"besuch(?:en|e)? (?:und betreuung )?(?:von |ihrer |unserer )?(?:kunden|haendlern|maerkten|"
                 r"handwerksbetrieben|bauunternehmen|hausbesitzern)[^.;]{0,30}(?:region|gebiet|vor ort|raum)|"
                 r"an der haustuer"), office=True),
    )),
    Split("logistics", _rx(r"disposition|disponent|logistik|spedition|fuhrpark|tourenplan"), (
        Side("dispatching in the office (Disposition)",
             _rx(r"disponent|disposition|logistikkauf|speditionskauf|sachbearbeit\w* logistik|tourenplan")),
        Side("driving (Fahrer)",
             _rx(r"fahrer\b|fahrerin\b|kraftfahrer|berufskraftfahrer|kurierfahrer|auslieferungsfahrer|lkw-?fahrer|"
                 r"busfahrer|zusteller")),
    )),
)


# Field sales from the title and the ad together (HQ, from a real setup, 2026-12-11): excluding "Außendienst" by the
# title dropped office jobs that only name the field team ("Außendienstkoordination", "Innendienst mit
# Außendienstunterstützung"), and field ads whose title does not say so got through.
OFFICE_FOR_FIELD = _rx(
    r"aussendienst(?:koordinat|unterstuetz|steuer|disposition|planung|assist|support|betreu|organisat|controlling|"
    r"auswert|sachbearb)\w*|(?:koordinat\w*|assistenz|assistent\w*|unterstuetzung|steuerung|disposition|"
    r"sachbearbeit\w*|support|planung|organisation|backoffice|innendienst\w*)\s+(?:des\s+|der\s+|im\s+|fuer\s+den\s+|"
    r"mit\s+|und\s+)?aussendienst\w*|innendienst\w*[^|]{0,40}aussendienst")
# HQ Monday test 14 Dec, item 4d: the title's "Außendienst" drops a job only when the job itself is field work
# ("Außendienstmitarbeiter", "im Außendienst", "Vertriebsaußendienst", "Gebietsverkaufsleiter"); a compound about the
# field staff ("Servicedisponent Außendienstpersonal") is an office job.
FIELD_TITLE = _rx(r"aussendienstmitarbeit\w*|aussendienstler\w*|aussendienst(?:verkaeuf|vertrieb|berat|referent)\w*|"
                  r"(?:im|fuer den|in den|und|/)\s*aussendienst\b|\baussendienst\b(?!\w)|vertriebsaussendienst\w*|"
                  r"gebietsverkaufsleit\w*|gebietsleit\w*|field sales|sales representative")
_TRAVEL_WORD = r"(?:reisetaetigkeit|reiseanteil|reisebereitschaft|reisen|travel(?:ling)?)"
FIELD_SIGNALS = (
    ("travel share of half or more", _rx(
        _TRAVEL_WORD + r"\D{0,25}?(?<!\d)(?:[5-9]\d|100) ?%|(?<!\d)(?:[5-9]\d|100) ?% (?:der zeit )?" + _TRAVEL_WORD +
        r"|ueberwiegend (?:im aussendienst|unterwegs|beim kunden)|(?:drei|vier|3|4) tage (?:pro|die|in der) woche "
        r"(?:beim kunden|unterwegs)")),
    ("a company car", _rx(r"firmenwagen|dienstwagen|firmenfahrzeug|geschaeftswagen|firmen-pkw|company car")),
    ("willingness to travel", _rx(r"reisebereitschaft|willingness to travel|travel(?:ling)? (?:is )?required")),
    ("a sales territory", _rx(
        r"(?:vertriebs|verkaufs|betreuungs|kunden|plz-)gebiet\w*|(?:ihrem|ihr|im|eigenen?|ganzen) gebiet\b|"
        r"wohn(?:ort|sitz) im gebiet|territory|beim kunden vor ort|vor ort (?:bei|beim) (?:unseren |den |ihren )?kunden|"
        r"(?:besuch(?:e|en)?|kundenbesuche?) (?:von|bei|unserer|ihrer)\b|kundenbesuche\b|an der haustuer")),
)
OFFICE_SIGNALS = _rx(
    r"keine reisetaetigkeit|ohne reisetaetigkeit|kein aussendienst|vom buero aus|"
    r"(?:gelegentlich|vereinzelt|selten|gering)\w*\s+(?:\w+\s+)?(?:reise|dienstreise|reisen)\w*|"
    + _TRAVEL_WORD + r"\D{0,25}?(?:unter|max\.?|maximal|hoechstens|bis zu|ca\.?|rund|etwa)\s*(?<!\d)(?:[0-2]?\d) ?%")
# Search fix (2026-12-12): for a person who excluded travel, these count as travel signs next to FIELD_SIGNALS.
TRAVEL_SIGNALS = (
    ("customer visits", _rx(r"kundenbesuch\w*|besuch\w* (?:bei|von) (?:unseren |ihren |den )?kunden|customer visits|"
                            r"visit(?:ing|s)? (?:our |your )?customers")),
    # Being at a fair, not preparing one in the office ("Vorbereitung von Messen" is no travel).
    ("trade fairs", _rx(r"(?:teilnahme an|besuch(?:e|en)? (?:von|auf)|reise\w* zu|auf|bei) (?:\w+ ){0,2}messen\b|"
                        r"messebesuch\w*|messeteilnahm\w*|messen im in- und ausland|"
                        r"(?:attend\w*|visit\w*|represent\w*)[^.;|]{0,30}trade (?:fairs?|shows?)")),
    ("business trips", _rx(r"dienstreise\w*|geschaeftsreise\w*|business trips?|business travel")),
    ("international customers on site", _rx(
        r"international\w* kunden[^.;|]{0,40}vor ort|vor ort bei (?:unseren |ihren )?international\w* kunden|"
        r"international (?:customers|clients) on[- ]site|on[- ]site (?:at|with) international (?:customers|clients)")),
)
NO_TRAVEL_AT_ALL = _rx(r"keine reisetaetigkeit|ohne reisetaetigkeit|kein aussendienst|keine dienstreisen|no travel")
# A travel share the ad states between 30 and 49 %: partly in the field, never more than "maybe".
PART_TRAVEL = _rx(_TRAVEL_WORD + r"\D{0,25}?(?<!\d)[34]\d ?%|(?<!\d)[34]\d ?% (?:der zeit )?" + _TRAVEL_WORD)


def field_sales(ad: str, no_travel: bool = False) -> tuple[str, list[str]]:
    """Field sales read from the whole ad: ("field", signs) with a travel share of half or more, or two other signs
    (a company car, willingness to travel, a sales territory); ("maybe", signs) with one (a car alone is none), or
    with a stated travel
    share of 30 to 49 %; ("office", []) when the ad says the travel is little (under 30 %) or none; ("", []) when it
    says nothing. For a person who excluded travel (``no_travel``) customer visits, trade fairs, business trips and
    international customers on site are signs too."""
    text = " ".join(fold(ad).split())
    if no_travel:
        if NO_TRAVEL_AT_ALL.search(text):
            return "office", []
        signs = [name for name, pattern in FIELD_SIGNALS if pattern.search(text)]
        visits = TRAVEL_SIGNALS[0][1].search(text) is not None
        signs = ["customer visits" if name == "a sales territory" and visits else name for name in signs]
        signs += [name for name, pattern in TRAVEL_SIGNALS if pattern.search(text) and name not in signs]
        if OFFICE_SIGNALS.search(text):
            return "office", []    # little travel stated (under 30 %, "vereinzelt"): fine, as the labelled fits say
        if not signs or signs == ["a company car"]:
            return "", []
        if signs[0] == "travel share of half or more":
            return "field", signs
        if PART_TRAVEL.search(text):
            return "maybe", ["a travel share under half", *signs]
        return ("field" if len(signs) >= 2 else "maybe"), signs
    if OFFICE_SIGNALS.search(text):
        return "office", []
    signs = [name for name, pattern in FIELD_SIGNALS if pattern.search(text)]
    if not signs or signs == ["a company car"]:
        return "", []      # a car alone is a benefit, no field work (a Fachberater who measures at the customer's)
    if signs[0] == "travel share of half or more":
        return "field", signs
    if PART_TRAVEL.search(text):
        return "maybe", ["a travel share under half", *signs]
    return ("field" if len(signs) >= 2 else "maybe"), signs


def _sides_of(split: Split, bg: Background) -> set[str]:
    """The sides of ``split`` the person's targets or stations show."""
    own = " | ".join((*bg.targets, *bg.stations))
    return {side.name for side in split.sides if side.title.search(own)}


def split_gate(title: str, ad: str, bg: Background | None) -> Verdict | None:
    """The other side of a split field (see the module text)."""
    if bg is None or bg.empty or not bg.targets:
        return None
    folded_title = fold(title)
    targets = " | ".join(bg.targets)
    for split in SPLITS:
        if not split.family.search(targets):
            continue
        mine = _sides_of(split, bg)
        if not mine or len(mine) == len(split.sides):
            continue
        own_text = " | ".join(bg.stations)
        for side in split.sides:
            if side.name in mine:
                continue
            excluded = any(side.title.search(term) for term in bg.excluded)
            office_title = side.office and OFFICE_FOR_FIELD.search(folded_title) is not None
            in_title = bool(side.title.search(folded_title)) and not office_title
            other_title = office_title or any(item.title.search(folded_title) for item in split.sides
                                              if item.name in mine)
            where = " and ".join(sorted(mine))
            if in_title and not other_title:
                why = "you excluded it in the setup" if excluded else f"your targets and stations are {where}"
                return Verdict("split_gate", True, f"{side.name[:1].upper() + side.name[1:]}: {why}")
            if office_title:
                # An office job for the field team by its title; only an ad that reads like field sales says otherwise.
                found, signs = field_sales(ad)
                if found == "field":
                    return Verdict("split_gate", False, f"The title is an office job, the ad reads like {side.name} "
                                   f"({', '.join(signs)}); your targets and stations are {where}")
                continue
            if side.office and not other_title and not in_title and not side.text.search(own_text):
                # The title says neither side: the ad decides (travel share, company car, travel, territory).
                found, signs = field_sales(ad, bg.no_travel)
                if bg.no_travel and found in {"field", "maybe"}:
                    # Search fix (2026-12-12): the person excluded travel; a job of her own targets (Key Account)
                    # is out for the travel, not for being "the other side".
                    shown = ", ".join(signs)
                    if found == "field":
                        return Verdict("split_gate", True, f"The ad asks for travel ({shown}), which you excluded")
                    return Verdict("split_gate", False, f"The ad may ask for travel ({shown}), which you excluded")
                if found == "field":
                    return Verdict("split_gate", True, f"{side.name[:1].upper() + side.name[1:]} by the ad "
                                   f"({', '.join(signs)}); your targets and stations are {where}")
                if found == "maybe":
                    return Verdict("split_gate", False, f"Maybe {side.name} ({signs[0]} in the ad); your targets "
                                   f"and stations are {where}")
                continue
            if side.text is not None and not other_title and not in_title:
                body = " ".join(requirement_lines(ad))
                match = side.text.search(body)
                if match and not side.text.search(own_text):
                    where = " and ".join(sorted(mine))
                    return Verdict("split_gate", False, f"Looks like {side.name} (\"{_snippet(body, match)}\"); "
                                   f"your targets and stations are {where}")
    return None


def check(title: str, ad: str, bg: Background | None) -> Verdict | None:
    """The gate a job meets first (out before REVIEW), or None."""
    verdicts = [verdict for verdict in (profession_gate(title, ad, bg), split_gate(title, ad, bg)) if verdict]
    if not verdicts:
        return None
    return next((verdict for verdict in verdicts if verdict.out), verdicts[0])


# ------------------------------------------------------------------------------------------------- far from the targets

# HQ's review of pull request #10 (B): twelve professions cannot cover every misfit ("Legal Counsel", "Fachkraft für
# Arbeitssicherheit", "HR Business Partner"), so the person's own side decides too. A job is far from the targets when
# its title has none of the person's target titles, family terms, family label parts or station titles, and its tasks
# and requirements name fewer than FAR_MIN_HITS distinct family terms, tools_strong, skills or station words of the
# person (office tools and weak terms never count). Such a job stays in the lists, never gets a package in Prepare ("Left out by the
# last Prepare", with "Prepare anyway") and is never above Long shot. Its error on both labelled sets:
# docs/benchmarks/filter_quality.json.
FAR_MIN_HITS = 2
# Words of a station title that name a level or a role, no field ("Werkstudentin Vertriebsinnendienst": the field is
# Vertriebsinnendienst).
GENERIC_TITLE_WORDS = frozenset("""
    mitarbeiter mitarbeiterin mitarbeitende sachbearbeiter sachbearbeiterin manager managerin assistent assistentin
    assistenz werkstudent werkstudentin werkstudierende praktikant praktikantin praktikum intern internship trainee
    junior senior leiter leiterin leitung teamleiter teamleiterin studentische studentischer hilfskraft aushilfe
    minijob referent referentin spezialist spezialistin specialist fachkraft mitgruender mitgruenderin gruender
    gruenderin founder cofounder co-founder geschaeftsfuehrer geschaeftsfuehrerin inhaber inhaberin head lead und and
    im in fuer for der die das des of the m w d f x mwd
""".split())
OFFICE_TOOLS = re.compile(r"^(?:ms |microsoft )?(?:excel|word|powerpoint|outlook|office|office 365|365|teams|"
                          r"google workspace|google docs|google sheets|ms-office|ms office)$")


# Words that qualify a field but name none ("Inside Sales": sales is the field; "Business Intelligence": intelligence).
FIELDLESS_WORDS = frozenset("""
    business management development service services partner operations office project projekt projekte inside
    international global regional technical technisch technische technischer kaufmaennisch kaufmaennische
    kaufmaennischer general corporate team center centre support customer kunden b2b b2c digital new neue
""".split())
_WORD_SPLIT = re.compile(r"[\s/&(),;:+|]+")


def _words(phrase: str) -> list[str]:
    return [word.strip("-.'\"") for word in _WORD_SPLIT.split(phrase) if word.strip("-.'\"")]


def _station_terms(bg: Background) -> list[str]:
    """The field of every station title: the title without its level and role words ("Praktikant Business
    Intelligence": business intelligence)."""
    found = []
    for title in bg.titles:
        phrase = " ".join(word for word in _words(title) if word not in GENERIC_TITLE_WORDS)
        if len(phrase) >= 4:
            found.append(phrase)
    return found


def _field_words(bg: Background) -> set[str]:
    """The single words that name the person's fields: each word of a station title, and every target title and
    family label part of one word (a target of several words stays a phrase: "business analyst" is no "business");
    never a level, role or qualifier word, never one of fewer than 4 letters."""
    words = {word for phrase in _station_terms(bg) for word in _words(phrase)}
    words |= {phrase for phrase in (*bg.wanted, *bg.labels) if len(_words(phrase)) == 1}
    return {word for word in words if len(word) >= 4 and word not in GENERIC_TITLE_WORDS | FIELDLESS_WORDS}


def _same_field(word: str, mine: str) -> bool:
    """Two words of one field, compounds included: equal, one inside the other (5 letters or more: Telesales and
    sales, Vertrieb and Vertriebsinnendienst), or the same first 7 letters (Vertriebsassistenz and
    Vertriebsinnendienst, Controller and Controlling)."""
    if word == mine:
        return True
    if (len(mine) >= 5 and mine in word) or (len(word) >= 5 and word in mine):
        return True
    return len(word) >= 7 and len(mine) >= 7 and word[:7] == mine[:7]


def _mentions(text: str, term: str) -> bool:
    """``term`` in ``text`` at the start of a word; short terms (SQL, R, ERP) as a whole word."""
    if not term:
        return False
    end = r"(?![a-z0-9])" if len(term) < 5 else ""
    return re.search(r"(?<![a-z0-9])" + re.escape(term) + end, text) is not None


def title_field(title: str, bg: Background) -> str:
    """What the job title shares with the person's fields: a target title, family term, family label part or
    station title in it, or one of its words of the same field as a word of the person's (_same_field); "" when
    nothing."""
    folded = _TITLE_ONLY_MARK.sub(" ", fold(title))
    for term in (*bg.targets, *bg.labels, *_station_terms(bg)):
        term = term.strip()
        if len(term) >= 4 and term in folded:
            return term
        if 2 <= len(term) < 4 and _mentions(folded, term):
            return term
    mine = _field_words(bg)
    for word in _words(folded):
        if word in GENERIC_TITLE_WORDS or word in FIELDLESS_WORDS or len(word) < 4:
            continue
        for own in sorted(mine):
            if _same_field(word, own):
                return own
    # The field groups of chance.py (the years in a field): "Telefonischer Verkäufer" and a station "Inside Sales
    # Manager" are both sales. Only the stations: a target such as "business development" would make every sales
    # title close to an analyst.
    stations = " | ".join(bg.titles)
    for group in FIELD_GROUPS:
        if any(stem in folded for stem in group) and any(stem in stations for stem in group):
            return next(stem for stem in group if stem in folded)
    return ""


def _station_words(bg: Background) -> list[str]:
    """The words of the person's station titles that name a field ("Anwendungsbetreuer ERP": anwendungsbetreuer, erp)."""
    words = [word for phrase in _station_terms(bg) for word in _words(phrase)]
    return [word for word in dict.fromkeys(words)
            if len(word) >= 3 and word not in GENERIC_TITLE_WORDS and word not in FIELDLESS_WORDS]


def field_hits(ad: str, bg: Background) -> list[str]:
    """The distinct family terms, tools_strong, skills and station words of the person that the ad's tasks and
    requirements name ("Pflege der Stammdaten im ERP-System" shares ERP with a station "Anwendungsbetreuer ERP")."""
    text = " | ".join(requirement_lines(ad))
    terms = dict.fromkeys(term.strip() for term in (*bg.families, *bg.tools, *bg.skills, *_station_words(bg))
                          if term.strip() and not OFFICE_TOOLS.match(term.strip()))
    return [term for term in terms if _mentions(text, term)]


def far_from_targets(title: str, ad: str, bg: Background | None) -> Verdict | None:
    """Far from the targets (see above): a verdict with the reason, or None. Without keywords.json targets the rule
    cannot say anything (None)."""
    if bg is None or not (bg.targets or bg.families):
        return None
    if title_field(title, bg):
        return None
    hits = field_hits(ad, bg)
    if len(hits) >= FAR_MIN_HITS:
        return None
    named = f" (only \"{hits[0]}\")" if hits else ""
    return Verdict("far_from_targets", True,
                   "Far from your targets: the title has none of your target titles, families or stations, and the "
                   f"tasks name fewer than {FAR_MIN_HITS} of your family terms, skills or station fields{named}")


# ------------------------------------------------------------------------------------------------- staffing agencies

AGENCY_NAME = re.compile(r"personaldienst|personalvermittlung|personalservice|personalberatung|personal ?leasing|"
                         r"zeitarbeit|arbeitnehmerueberlassung|personalmanagement|staffing|recruiting|"
                         r"personal(?:partner|kontor|werk)|\bpersonal\b")
AGENCY_TEXT = re.compile(r"fuer unseren kunden|fuer unsere (?:\w+ ){0,2}kunden (?:mit sitz |aus |in )[^.!?]{0,60}suchen wir|"
                         r"fuer einen unserer kunden|im auftrag unsere[rs]? (?:kunden|mandanten)|"
                         r"unser(?:e)? (?:kunde|kundin|mandant)\b|unseres mandanten|arbeitnehmerueberlassung|"
                         r"personalvermittlung|direktvermittlung|personaldienstleist\w*|zeitarbeit\w*|"
                         r"uebernahme (?:durch|beim|bei unserem) kunden|einsatz bei unserem kunden|"
                         r"on behalf of our client|for our client")


def is_agency(employer: str, text: str = "", names: Iterable[str] = ()) -> bool:
    """A staffing agency: its name, a name the person listed (staffing_agency_names) or its own words in the ad."""
    folded = fold(employer or "")
    if any(fold(name).strip() and fold(name).strip() in folded for name in names):
        return True
    # Soft hyphens hide words ("Personal\u00advermittlung"). The Arbeitsagentur's own label "Stelle im Rahmen der
    # Personalvermittlung" does not count: direct employers carry it too (fix of 2026-12-17).
    plain = fold(str(text or "").replace("\u00ad", ""))
    plain = re.sub(r"stelle im rahmen der (?:personalvermittlung|arbeitnehmerueberlassung)", " ", plain)
    return bool(AGENCY_NAME.search(folded) or AGENCY_TEXT.search(plain[:4000]))


LEGAL_FORM = re.compile(r"\b(?:gmbh|ag|se|kg|kgaa|ohg|ug|e\.?\s?v\.?|mbh|co\.?|ltd\.?|inc\.?|haftungsbeschraenkt|"
                        r"deutschland|germany|holding|gruppe|group)\b")


def employer_key(employer: str) -> str:
    """The employer's name without its legal form, for comparing two ads."""
    folded = LEGAL_FORM.sub(" ", fold(employer or ""))
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", folded).split())


class AgencyCap:
    """At most ``per_ten`` of every ten packages of one Prepare from one staffing agency (0: no cap)."""

    def __init__(self, per_ten: int, names: Iterable[str] = ()) -> None:
        self.per_ten = max(0, int(per_ten or 0))
        self.names = tuple(names)
        self.taken: dict[str, int] = {}
        self.total = 0

    def _agency(self, job: Any) -> str:
        employer = str(getattr(job, "employer", "") or "")
        flagged = bool(getattr(job, "staffing_agency", False))
        if flagged or is_agency(employer, str(getattr(job, "full_text", "") or ""), self.names):
            # "Muster Personal Germany", "Muster Personal Industrie" and "Muster Personal Office & Management" are one agency.
            listed = next((fold(name).strip() for name in self.names
                           if fold(name).strip() and fold(name).strip() in fold(employer)), "")
            return listed or employer_key(employer) or employer
        return ""

    def refuse(self, job: Any) -> str:
        """Why ``job`` waits for the next Prepare, or "" when it may be packaged."""
        if not self.per_ten:
            return ""
        agency = self._agency(job)
        if not agency:
            return ""
        allowed = self.per_ten * max(1, math.ceil((self.total + 1) / 10))
        if self.taken.get(agency, 0) >= allowed:
            return (f"{self.taken[agency]} of this Prepare's packages already come from the staffing agency "
                    f"{getattr(job, 'employer', '')} (at most {self.per_ten} of every 10)")
        return ""

    def take(self, job: Any) -> None:
        agency = self._agency(job)
        if agency:
            self.taken[agency] = self.taken.get(agency, 0) + 1
        self.total += 1


# ------------------------------------------------------------------------------------------------- the same ad again

_WORD = re.compile(r"[a-z0-9]+")


def _job_text(text: str) -> str:
    """The job's own part of the ad: the lines of the tasks and the requirements, else the whole text."""
    lines = requirement_lines(text)
    own = " ".join(lines)
    return own if len(own.split()) >= 15 else fold(text)


def _shingles(text: str, drop: set[str]) -> set[tuple[str, ...]]:
    words = [word for word in _WORD.findall(text) if word not in drop and not word.isdigit()]
    return {tuple(words[index:index + 3]) for index in range(max(0, len(words) - 2))}


def similarity(first: str, second: str, *, titles: Sequence[str] = ("", ""), places: Sequence[str] = ("", "")) -> float:
    """Jaccard similarity of the word triples of two ads' own parts; the words of both titles and both towns are left
    out of both, so a new title or town alone changes nothing."""
    drop = {"m", "w", "d"}
    for value in (*titles, *places):
        drop |= set(_WORD.findall(fold(value or "")))
    a = _shingles(_job_text(first), drop)
    b = _shingles(_job_text(second), drop)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _posted(job: Any) -> str:
    from .applications import _date_value
    value = _date_value(str(getattr(job, "posted", "") or ""))
    return value.isoformat() if value else ""


def same_ads(jobs: Sequence[Any], *, threshold: float = 0.8, existing: Sequence[Mapping[str, str]] = ()
             ) -> dict[str, str]:
    """Jobs that repeat another ad: {application id: "Title, Town"} of the job they repeat. Of each group the newest
    stays (the first in ``jobs`` when equal); ``existing`` (packages already made: id, title, employer, location,
    text) always stays, so a repeat of a package never gets one."""
    from .applications import _application_id
    groups: dict[str, list[tuple[str, Any]]] = {}
    for item in existing:
        groups.setdefault(employer_key(str(item.get("employer") or "")), []).append(("package", item))
    for job in jobs:
        groups.setdefault(employer_key(str(getattr(job, "employer", "") or "")), []).append(("job", job))
    out: dict[str, str] = {}
    for key, members in groups.items():
        if not key or sum(kind == "job" for kind, _ in members) < 1 or len(members) < 2:
            continue

        def text(member: tuple[str, Any]) -> str:
            kind, item = member
            return str(item.get("text") or "") if kind == "package" else str(getattr(item, "full_text", "") or "")

        def label(member: tuple[str, Any]) -> tuple[str, str, str]:
            kind, item = member
            get = item.get if kind == "package" else (lambda name, default="": getattr(item, name, default))
            return str(get("title", "") or ""), str(get("location", "") or ""), kind

        # The packages first, then the jobs newest first (stable: the given order among equals).
        order = [member for member in members if member[0] == "package"]
        order += sorted((member for member in members if member[0] == "job"),
                        key=lambda member: _posted(member[1]), reverse=True)
        kept: list[tuple[str, Any]] = []
        for member in order:
            title, place, kind = label(member)
            match = None
            for other in kept:
                other_title, other_place, _ = label(other)
                if similarity(text(member), text(other), titles=(title, other_title),
                              places=(place, other_place)) >= threshold:
                    match = other
                    break
            if match is None:
                kept.append(member)
            elif kind == "job":
                other_title, other_place, other_kind = label(match)
                where = f"{other_title}, {other_place}".strip(", ")
                out[_application_id(member[1])] = where + (" (your package)" if other_kind == "package" else "")
    return out


# ------------------------------------------------------------------------------------------------- ads without text

STUB_PHRASES = re.compile(r"(?:die )?(?:vollstaendige )?stellenbeschreibung finden sie[^.]*|zur stellenbeschreibung|"
                          r"externe stellenbeschreibung|weiter zur (?:stelle|anzeige|bewerbung)|"
                          r"(?:mehr|weitere) (?:informationen|details) (?:finden sie )?(?:auf|unter)[^.]*|"
                          r"jetzt (?:online )?bewerben|vollzeit|teilzeit|befristet|unbefristet|\(m/w/d\)|m/w/d")
STUB_WORDS = 15


_BULLET = re.compile(r"^\s*(?:[-*•·▪►▸‣✓✔○●◦–+→]|\d{1,2}[.)])\s+")


# Search fix (2026-12-12): page code saved as an ad's text (style sheets, scripts, the data of a page that builds
# itself in the browser). A word is code when it holds code signs, a style value ("display:flex;", "16px", "#1a1a1a")
# or a script's dotted call; when code is at least a third of the words, the ad is read without it.
_CODE_WORD = re.compile(r"[{}();=<>\[\]]|^[.#@][\w-]|^--|[a-z-]:[^\s/]|^\w+\.\w+\.|^\.?\d+(?:\.\d+)?"
                        r"(?:px|em|rem|vh|vw|pt|ms|s|%)\W*$|^#[0-9a-f]{3,8}\W*$|!important|^[\w$]+\.[\w$]+\($",
                        re.IGNORECASE)
CODE_SHARE = 1 / 3


def _code_words(text: str) -> tuple[list[str], list[str]]:
    words = str(text or "").split()
    code = [word for word in words if _CODE_WORD.search(word) and not word.casefold().startswith(("http://", "https://", "www."))]
    return words, code


def without_page_code(text: str) -> str:
    """The ad's text without page code: unchanged unless code is at least a third of its words (an ad's own text has
    hardly any); then the code words go and the rest is kept, line by line."""
    words, code = _code_words(text)
    if not words or len(code) < CODE_SHARE * len(words):
        return str(text or "")
    return "\n".join(" ".join(word for word in line.split() if not _CODE_WORD.search(word))
                     for line in str(text or "").splitlines())


def page_code_only(text: str, title: str = "", employer: str = "") -> bool:
    """The saved text is page code, and nothing of an ad is left once the code is gone (Search fix, 2026-12-12)."""
    words, code = _code_words(text)
    return bool(words) and len(code) >= CODE_SHARE * len(words) and is_stub(without_page_code(text), title, employer)


def is_stub(text: str, title: str = "", employer: str = "", flags: str = "") -> bool:
    """An ad without its text: marked by the search run ("NO AD TEXT"), or no list and no heading of tasks or
    requirements and fewer than 15 words once its title, its employer, the board's own sentences and any page code
    (style sheets, scripts; Search fix, 2026-12-12) are left out (the shortest real ad has more)."""
    if "NO AD TEXT" in str(flags or ""):
        return True
    text = without_page_code(text)
    for line in raw_lines(text):
        found = heading(line) if line.strip() else None
        if _BULLET.match(line) or (found is not None and found[0] in {"tasks", "must", "nice"}):
            return False
    folded = STUB_PHRASES.sub(" ", fold(text or ""))
    for part in (title, employer):
        for word in _WORD.findall(fold(part or "")):
            folded = re.sub(rf"\b{re.escape(word)}\b", " ", folded)
    return len(_WORD.findall(folded)) < STUB_WORDS
