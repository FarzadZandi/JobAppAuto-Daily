"""Evidence checker: the one function, ``check()``, that every generated text passes before it is printed.

``check(text, facts, kind=...)`` returns findings. Severity "block": the text states something the facts do not back
(an employer, job title, degree, school, date, tool, certificate, language level or number), presents basic
knowledge (T2) as applied experience, or uses a number outside its own context or with the wrong provenance.
Severity "confirm": the detail is in the ledger but the person has not confirmed it yet (or the entry is unclear,
tier U): it is shown to the person and never printed.

The facts are the applicant's own: ``lebenslauf_daten.yaml``, ``nachweise.yaml`` (the evidence ledger, see
``jobfilter/ledger.py``), the profile and the answer bank (tier2_skills, tools, allow_list, forbidden_phrases), plus
texts a caller already checked (the family CV, the proof paragraphs). Names and numbers from the job ad are the
ad's own facts: allowed when the text speaks about the employer or the position, blocked as the applicant's
experience. ``configure()`` (called by ``Config.load``) reads the files; ``facts()`` adds one job's texts.

Without a valid ledger the checker runs the old rules only, exactly as before this module existed: banned phrases,
Grundkenntnisse (tier2_skills), a German level above the profile, numbers missing from the facts text, and for form
answers product-like or capitalised names missing from the check vocabulary. Rules and data only: no model, no
network. Provenance design after leansii/vouch-skills (MIT), allow and forbid lists after career-ops (MIT); see
THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

from . import applicant
from .germantext import Number, Token, clean, contains_phrase, fold, numbers, same_value, stem, stems, tokens, unit_factor

KINDS = ("letter", "answer", "chat", "paragraph", "cv")
BANNED_PHRASES = (
    "hoch motiviert", "hochmotiviert", "leidenschaftlich", "perfekt passend",
    "freue mich sehr", "dynamischer teamplayer", "ich brenne für",
    "highly motivated", "passionate about", "excited to apply",
)
GERMAN_LEVEL_CLAIM = re.compile(
    r"\bdeutsch\w*\b[^.]{0,60}\b(?:c1|c2|fließend|fliessend|verhandlungssicher|muttersprach\w*)\b",
    re.IGNORECASE,
)
LEGACY_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# Typical endings of German nouns; a capitalised word with one of them is a noun, not a product or employer.
GERMAN_NOUN = re.compile(
    r"(?:ung|ungen|keit|keiten|heit|heiten|schaft|schaften|nis|nisse|tion|tionen|t[äa]t|t[äa]ten|ik|iken|ismus|"
    r"ment|mente|enz|anz|ie|ien|ur|uren|er|ern|en|el|eln|chen|lein|ling|linge|sse|isse|te|ten|de|den|e)$"
)


@dataclass(frozen=True)
class Finding:
    severity: str   # "block" or "confirm"
    rule: str       # employer, title, degree, school, date, tool, tier2, certificate, language, number, ...
    text: str       # the words of the checked text the finding is about
    message: str    # plain English for the person
    entry: str = "" # ledger id the finding rests on, if any

    def as_dict(self) -> dict[str, str]:
        return {"severity": self.severity, "rule": self.rule, "text": self.text, "message": self.message,
                "entry": self.entry}


def problems(findings: Iterable[Finding]) -> list[str]:
    """Findings as the problem lines the gates show: blocks as they are, confirm items marked as such."""
    lines = []
    for finding in findings:
        lines.append(finding.message if finding.severity == "block" else f"needs confirmation: {finding.message}")
    return list(dict.fromkeys(lines))


# ------------------------------------------------------------------------------------------------- vocabulary

LEGAL_FORMS = (
    "gmbh & co. kgaa", "gmbh & co. kg", "ag & co. kg", "ggmbh", "gmbh", "mbh", "ag", "se", "kgaa", "kg", "ohg", "gbr",
    "ug (haftungsbeschränkt)", "ug", "e.v.", "e. v.", "eg", "inc.", "inc", "ltd.", "ltd", "llc", "plc", "s.a.", "n.v.",
    "b.v.", "corp.", "corp", "co. kg",
)
_LEGAL = re.compile(
    r"(?<![\w-])((?:[A-ZÄÖÜ0-9][\wÄÖÜäöüß&'+.-]*[ \t]+){1,5})"
    r"(GmbH\s*&\s*Co\.\s*KGaA|GmbH\s*&\s*Co\.\s*KG|AG\s*&\s*Co\.\s*KG|gGmbH|GmbH|mbH|AG|SE|KGaA|KG|OHG|GbR|UG|"
    r"e\.\s?V\.|eG|Inc\.?|Ltd\.?|LLC|plc|S\.A\.|N\.V\.|B\.V\.|Corp\.?)(?![\wÄÖÜäöüß])"
)
LEADING_WORDS = {
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einer", "einem", "einen", "bei", "fuer", "von", "vom",
    "mit", "seit", "zur", "zum", "im", "in", "an", "am", "auf", "aus", "nach", "als", "ihre", "ihr", "ihrer", "ihrem",
    "ihren", "unsere", "unser", "meine", "mein", "meiner", "meinem", "meinen", "dort", "the", "at", "for", "with",
    "sie", "ich", "wir", "und", "oder", "sowie", "auch", "zuletzt", "aktuell", "derzeit", "bisher", "ihnen", "uns",
    "euch", "dieser", "diesem", "diesen", "dieses",
}
# Tools the checker recognises in a text even when no fact names them. Matched on whole tokens, case folded, so
# "SQL-Abfragen" and "Power-BI-Dashboards" count. Names that are also ordinary words are matched as written only.
TOOLS = (
    "python", "r", "sql", "sas", "spss", "ibm spss", "stata", "matlab", "scala", "java", "javascript", "typescript",
    "c++", "c#", "php", "rust", "kotlin", "vba", "dax", "excel", "microsoft excel", "ms excel", "powerpoint",
    "microsoft word", "ms word", "word", "outlook", "access", "microsoft teams", "ms teams", "sharepoint", "visio",
    "power bi", "powerbi", "power query", "power automate", "power apps", "tableau", "qlik", "qlikview",
    "qlik sense", "looker", "looker studio", "google data studio", "metabase", "superset", "grafana", "kibana",
    "sap", "sap hana", "sap bw", "sap s/4hana", "s/4hana", "sap erp", "sap ariba", "sap analytics cloud", "oracle",
    "mysql", "postgresql", "postgres", "sql server", "microsoft sql server", "sqlite", "mongodb", "cassandra",
    "redis", "snowflake", "databricks", "bigquery", "redshift", "synapse", "azure", "microsoft azure", "aws",
    "amazon web services", "gcp", "google cloud", "spark", "pyspark", "hadoop", "hive", "kafka", "airflow", "dbt",
    "docker", "kubernetes", "terraform", "git", "github", "gitlab", "bitbucket", "jenkins", "jira", "confluence",
    "trello", "asana", "notion", "salesforce", "hubspot", "google analytics", "ga4", "adobe analytics", "matomo",
    "qualtrics", "soscisurvey", "nvivo", "maxqda", "pandas", "numpy", "scipy", "scikit-learn", "sklearn",
    "tensorflow", "pytorch", "keras", "xgboost", "lightgbm", "statsmodels", "matplotlib", "seaborn", "plotly",
    "ggplot2", "tidyverse", "dplyr", "shiny", "streamlit", "flask", "django", "fastapi", "selenium",
    "beautifulsoup", "scrapy", "jupyter", "anaconda", "rstudio", "r studio", "vs code", "linux", "bash",
    "powershell", "uipath", "alteryx", "knime", "rapidminer", "datarobot", "celonis", "signavio", "aris", "camunda",
    "workday", "successfactors", "datev", "lexware", "navision", "dynamics 365", "microsoft dynamics", "odoo",
    "shopify", "wordpress", "figma", "photoshop", "adobe photoshop", "illustrator", "indesign", "latex", "eviews",
    "gurobi", "cplex", "pyomo", "simpy", "anylogic", "minitab", "jmp", "palantir", "langchain", "hugging face",
    "spacy", "nltk", "gensim", "opencv", "d3.js", "react", "angular", "vue", "node.js", "informatica", "talend",
    "ssis", "ssrs", "ssas", "cognos", "microstrategy", "anaplan", "jedox", "tm1", "chatgpt", "copilot", "sap fiori",
    "abap", "servicenow", "zendesk", "pipedrive", "monday.com", "miro", "lucidchart", "smartsheet", "ms project",
    "microsoft project", "primavera",
)
CASE_SENSITIVE_TOOLS = {"r": "R", "word": "Word", "outlook": "Outlook", "access": "Access", "spark": "Spark",
                        "hive": "Hive", "shiny": "Shiny", "notion": "Notion", "looker": "Looker", "rust": "Rust",
                        "react": "React", "vue": "Vue", "aris": "ARIS", "miro": "Miro", "copilot": "Copilot"}
TITLE_HEADS = {
    "analyst", "scientist", "engineer", "ingenieur", "entwickler", "developer", "manager", "consultant", "berater",
    "referent", "sachbearbeiter", "assistent", "assistant", "leiter", "teamleiter", "abteilungsleiter", "head",
    "lead", "director", "direktor", "werkstudent", "praktikant", "intern", "trainee", "hilfskraft", "mitarbeiter",
    "specialist", "spezialist", "koordinator", "coordinator", "architect", "architekt", "administrator", "betreuer",
    "anwendungsbetreuer", "controller", "owner", "projektleiter", "projektmanager", "produktmanager",
    "geschaeftsfuehrer", "gruender", "founder", "expert", "experte", "fachkraft", "techniker", "wissenschaftler",
    "doktorand", "tutor", "dozent", "officer", "associate", "principal", "kaufmann", "kauffrau", "volontaer",
    # Roles of other fields (Setup for Everyone, 2026-12-02): an invented role outside analytics is caught too.
    "kurator", "archivar", "bibliothekar", "redakteur", "lektor", "journalist", "texter", "pfleger", "pflegekraft",
    "pflegefachkraft", "pflegefachfrau", "pflegefachmann", "krankenpfleger", "altenpfleger", "stationsleitung",
    "praxisanleiter", "hebamme", "therapeut", "arzt", "erzieher", "lehrer", "lehrkraft", "sozialarbeiter",
    "paedagoge", "verkaeufer", "kassierer", "aushilfe", "auszubildende", "auszubildender", "azubi", "tischler",
    "schreiner", "geselle", "meister", "monteur", "mechaniker", "elektriker", "handwerker", "koch", "kellner",
    "fahrer", "helfer", "fachangestellte", "fachangestellter", "angestellte", "angestellter", "buchhalter",
    "disponent", "kundenberater", "fachberater", "filialleiter", "teamleitung",
}
# Words that name a person (a role) rather than a field or a department (Letters, 2026-12-11): "Als Vertrieb &
# Kundenbetreuung bei der X" uses a field as a person.
_PERSON_ENDINGS = ("er", "erin", "ent", "entin", "ant", "antin", "eur", "eurin", "ist", "istin", "or", "orin", "mann",
                   "frau", "kraft", "ling", "e", "in")
_NOT_PERSON = {"labor", "sektor", "motor", "center", "zentrum", "computer", "server", "service", "vertrieb", "marketing",
               "controlling", "einkauf", "kundenservice", "innendienst", "aussendienst", "personal", "finanzen",
               "logistik", "technik", "medizintechnik", "verwaltung", "buchhaltung", "kundenbetreuung", "beratung",
               "management", "sales", "support", "office", "team", "abteilung", "bereich", "projekt", "filiale",
               "lager", "einzelhandel", "handel", "presse", "redaktion", "forschung", "lehre", "pflege", "praxis",
               "klinik", "station", "schule", "kasse", "theke", "kueche", "rezeption", "zentrale", "leitstelle",
               "partnerschaft", "partner", "e", "und", "sowie"}
_PERSON_WORDS = {"manager", "managerin", "assistant", "assistent", "assistentin", "analyst", "analystin", "specialist",
                 "consultant", "engineer", "developer", "lead", "head", "officer", "representative", "associate",
                 "intern", "trainee", "agent", "executive", "coordinator", "director", "owner", "founder", "cofounder",
                 "azubi", "aushilfe", "hilfskraft", "fachkraft", "teammitglied", "leitung"}


def _person_noun(word: str) -> bool:
    """Does a folded word name a person ("Mitgründerin", "Inside Sales Manager", "Werkstudentin")?"""
    word = word.strip("-&")
    if not word or word in _NOT_PERSON or len(word) < 3:
        return False
    from . import claims
    if word in _PERSON_WORDS or word in claims.ROLES or word in TITLE_HEADS or stem(word) in _HEAD_STEMS:
        return True
    if any(word.endswith(item) for item in ("leitung", "leiter", "leiterin", "fuehrer", "fuehrerin")):
        return True
    return word.endswith(_PERSON_ENDINGS[:-2]) and not word.endswith(("ung", "heit", "keit", "schaft", "tum", "ik",
                                                                         "ment", "ice", "ing"))


# Generic role nouns: they say the person worked there, not which title they had (Letters, 2026-12-11).
GENERIC_ROLES = {"mitarbeiter", "mitarbeiterin", "angestellte", "angestellter", "beschaeftigte", "beschaeftigter",
                 "teammitglied"}
_GENERIC_ROLE_STEMS = frozenset(stem(word) for word in GENERIC_ROLES) | {"mitarbeiter", "angestellt"}
# Words before "als" that make what follows the job applied for, and words that make it a job held.
_APPLYING = re.compile(r"\bbewerb\w*|\b(?:die|der|diese|dieser|ihre|ihrer|ausgeschriebene|ausgeschriebenen|offene|offenen)"
                       r"\s+(?:stelle|position)\b|\bapply\w*")
_WORKED = re.compile(r"\b(?:war|bin|arbeit\w*|taetig|beschaeftigt|angestellt|sammelte|gesammelt)\b")
_HEAD_STEMS = frozenset(stem(word) for word in TITLE_HEADS | {"leitung", "meisterin", "leiterin"})
SENIORITY = {"senior", "junior", "lead", "principal", "head", "chief", "leitend", "leitender", "leitende",
             "stellvertretend", "stellvertretender", "stellvertretende", "staff"}
ENGLISH_TITLE_HEADS = {"analyst", "scientist", "engineer", "manager", "consultant", "developer", "architect",
                       "specialist", "owner", "director"}
SCHOOL_PARTS = ("universitaet", "university", "hochschule", "gymnasium", "akademie", "academy", "college")
# A unit of an institution in an employer's name: "Fakultät für Management der Universität Musterstadt" (Output quality
# review, 2026-12-11); split only where the rest names a school.
_UNIT_LINK = re.compile(r"\s+(?:der|des|an der|an dem|am)\s+", re.IGNORECASE)
# Short forms of a school's name in letters (stems): "TU Musterstadt" for "Technische Universität Musterstadt".
SHORT_SCHOOLS = {"tu": ("technisch", "universitaet"), "th": ("technisch", "hochschul"), "fh": ("fachhochschul",),
                 "uni": ("universitaet",), "hs": ("hochschul",)}
SCHOOL_TOKENS = {"tu", "lmu", "rwth", "kit", "eth", "fh", "institut", "institute"}
GENERIC_SCHOOLS = {"fachhochschule", "berufsschule", "realschule", "hauptschule", "gesamtschule", "grundschule",
                   "privatuniversitaet", "partneruniversitaet", "partnerhochschule", "exzellenzuniversitaet",
                   "musikhochschule", "kunsthochschule", "sommerakademie", "hochschulen", "universitaeten"}
CERT_NAMES = (
    "pmp", "prince2", "itil", "istqb", "scrum master", "psm", "csm", "pspo", "safe", "six sigma", "green belt",
    "black belt", "yellow belt", "toefl", "ielts", "toeic", "testdaf", "dsh", "goethe zertifikat", "telc", "cae",
    "cpe", "fce", "cfa", "acca", "cpa", "cisa", "cissp", "comptia", "ccna", "ccnp", "az 900", "dp 900", "pl 300",
    "ipma", "capm", "aws certified", "tableau desktop specialist", "cambridge advanced", "cambridge proficiency",
)
CERT_WORDS = re.compile(r"zertifi\w*|certifi\w*|certificate\w*|lizenz\w*", re.IGNORECASE)
LANGUAGES = {
    "deutsch": "Deutsch", "german": "Deutsch", "englisch": "Englisch", "english": "Englisch",
    "franzoesisch": "Französisch", "french": "Französisch", "spanisch": "Spanisch", "spanish": "Spanisch",
    "italienisch": "Italienisch", "italian": "Italienisch", "tuerkisch": "Türkisch", "turkish": "Türkisch",
    "russisch": "Russisch", "russian": "Russisch", "arabisch": "Arabisch", "arabic": "Arabisch",
    "chinesisch": "Chinesisch", "chinese": "Chinesisch", "mandarin": "Chinesisch", "japanisch": "Japanisch",
    "japanese": "Japanisch", "polnisch": "Polnisch", "polish": "Polnisch", "portugiesisch": "Portugiesisch",
    "portuguese": "Portugiesisch", "niederlaendisch": "Niederländisch", "dutch": "Niederländisch",
    "persisch": "Persisch", "farsi": "Persisch", "persian": "Persisch", "hindi": "Hindi", "koreanisch": "Koreanisch",
    "korean": "Koreanisch", "ukrainisch": "Ukrainisch", "ukrainian": "Ukrainisch", "griechisch": "Griechisch",
    "schwedisch": "Schwedisch", "daenisch": "Dänisch", "norwegisch": "Norwegisch", "tschechisch": "Tschechisch",
    "ungarisch": "Ungarisch", "rumaenisch": "Rumänisch", "kroatisch": "Kroatisch", "serbisch": "Serbisch",
    "bulgarisch": "Bulgarisch", "hebraeisch": "Hebräisch", "urdu": "Urdu", "vietnamesisch": "Vietnamesisch",
    "kurdisch": "Kurdisch", "albanisch": "Albanisch",
}
RANK = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6, "Muttersprache": 7}
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_LANGUAGE_WORDS = set(LANGUAGES) | {"a1", "a2", "b1", "b2", "c1", "c2", "muttersprache", "niveau"}
RANK_NAME = {value: key for key, value in RANK.items()}
LEVEL_WORDS = (  # folded word stems -> rank; checked right next to a language
    ("muttersprach", 7), ("erstsprach", 7), ("native", 7), ("verhandlungssicher", 5), ("fliessend", 5),
    ("fluent", 5), ("proficient", 5), ("exzellent", 6), ("hervorragend", 6), ("perfekt", 6), ("grundkenntnis", 2),
    ("basiskenntnis", 2), ("basic", 2), ("intermediate", 3),
)
# Level words that describe nothing but a language; far from it they still most likely mean it.
STRONG_LEVEL_WORDS = ("muttersprach", "erstsprach", "native", "verhandlungssicher", "fliessend", "fluent")
ESTIMATE_WORDS = {"rund", "etwa", "circa", "ca", "zirka", "ungefaehr", "schaetzungsweise", "annaehernd", "knapp",
                  "geschaetzt", "geschaetzte", "geschaetzten", "grob", "about", "around", "approximately", "roughly",
                  "approx", "nearly", "almost"}
GRADE_WORDS = {stem(word) for word in ("note", "abschlussnote", "gesamtnote", "endnote", "durchschnitt",
                                        "notendurchschnitt", "abschluss", "grade", "gpa")}
LOWER_BOUND = {"ueber", "mehr", "mindestens", "over", "more", "least"}
UPPER_BOUND = {"fast", "knapp", "nahezu", "beinahe", "almost", "nearly"}
BASIC_WORDS = re.compile(r"grundkenntnis\w*|grundlage\w*|basiswissen|basiskenntnis\w*|erste\w* kenntnis\w*|"
                         r"kennengelernt|kurs\w*|schulung\w*|lehrgang\w*|seminar\w*|weiterbildung\w*|basic knowledge",
                         re.IGNORECASE)
FIRST_PERSON = {"ich", "mich", "mir", "mein", "meine", "meinen", "meinem", "meiner", "meines", "wir", "uns", "unser",
                "unsere", "unseren", "unserem", "unserer", "i", "me", "my", "we", "our", "myself"}
SECOND_PERSON = {"Sie", "Ihnen", "Ihr", "Ihre", "Ihren", "Ihrem", "Ihrer", "Ihres"}
CLAIM_VERBS = {"erfuelle", "erfuellen", "beherrsche", "beherrschen", "verfuege", "verfuegen", "bringe", "kenne",
               "nutze", "nutzte", "setze", "setzte", "beherrscht", "erfuellt", "mitbringe"}
AD_WORDS = {"stelle", "position", "anzeige", "stellenanzeige", "ausschreibung", "ausgeschrieben", "ausgeschriebene",
            "ausgeschriebenen", "bewerbe", "bewerben", "bewerbung", "stellenbeschreibung", "you", "your", "posting",
            "role", "vacancy"}
# Bridge sentences (Output quality, 2026-12-10; Farzad's decision): a sentence that says how the person's experience
# transfers to the job. It may name the employer, the position, tasks and tools of the ad and what the person wants to
# bring, take on or learn; it never states or implies a past activity, tool, result, role or level no fact backs, and
# never tells a task of the ad in the past or perfect tense. Words that make a sentence a bridge (folded):
BRIDGE_WORDS = {"moechte", "moechten", "wuerde", "wuerden", "werde", "werden", "will", "wollen", "gern", "gerne",
                "freue", "freuen", "hoffe", "koennte", "koennten", "anstrebe", "strebe", "reizt", "reizen", "interessiert",
                "interessieren", "begeistert", "begeistern", "wichtig", "bewerbe", "bewerben", "einarbeiten",
                "dazulernen", "lernen", "vertiefen", "weiterentwickeln", "einbringen", "beitragen"}
# Words that refer to the person's own past ("meine Erfahrung mit ...", "wie bereits bei ..."): what follows them is
# experience, checked like an experience sentence even inside a bridge.
EXPERIENCE_NOUNS = re.compile(r"erfahrung\w*|arbeit|taetigkeit\w*|praxis|kenntnis\w*|zeit|routine|wissen|expertise|"
                              r"hintergrund|werdegang|laufbahn|vorkenntnis\w*|know-how")
POSSESSIVE = {"mein", "meine", "meiner", "meinen", "meinem", "meines"}
REFERENCE_ARTICLES = {"der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "eines"}
# Nouns of a wish or of the application, never experience of their own ("meinen Beitrag zu dieser Position").
NOT_EXPERIENCE = {"beitrag", "beitraege", "interesse", "motivation", "begeisterung", "wunsch", "ziel", "ziele",
                  "bewerbung", "unterlagen", "gespraech", "starttermin", "verfuegbarkeit", "neugier", "bereitschaft"}
AGAIN = {"bereits", "schon", "zuvor", "bisher", "gewohnt"}
BRIDGE_LEVEL = re.compile(r"(?:erfahren|langjaehrig|routiniert|versiert|ausgewiesen|bewaehrt)(?:e|er|en|em|es)?")
PAST_AUX = {"habe", "hatte", "hatten", "hab", "war", "waren"}
STRONG_PAST = {"uebernahm", "nahm", "schrieb", "half", "fand", "gab", "trug", "lief", "hielt", "traf", "bezog",
               "unterstuetzte", "verantwortete", "leitete", "fuehrte", "baute", "pruefte", "betreute"}
READING_VERBS = re.compile(r"gelesen|gesehen|entdeckt|gefunden|bemerkt|verfolgt|erfahren|gehoert")
# Abbreviations that are ordinary vocabulary, never a product or an employer of their own.
COMMON_ABBREVIATIONS = {
    "it", "ki", "edv", "hr", "kpi", "kpis", "bi", "erp", "crm", "scm", "qm", "pm", "ux", "ui", "cv", "ceo", "cfo",
    "cto", "coo", "cio", "usa", "eu", "uk", "dach", "mint", "bwl", "vwl", "ihk", "tuev", "din", "iso", "pdf", "csv",
    "xml", "json", "html", "css", "rest", "api", "apis", "okr", "okrs", "roi", "sla", "faq", "poc", "mvp", "esg",
    "csr", "b2b", "b2c", "nlp", "ml", "ai", "llm", "llms", "ocr", "etl", "elt", "olap", "dwh", "bpmn", "uml",
    "dsgvo", "gdpr", "iot", "saas", "devops", "mlops", "gmbh", "ggmbh", "mbh", "ag", "se", "kg", "kgaa", "ug", "ohg",
    "gbr", "eg", "inc", "ltd", "llc", "plc", "msc", "bsc", "mba", "phd", "dr", "prof", "dipl", "ing", "a1", "a2",
    "b1", "b2", "c1", "c2", "z", "ca", "bzw", "usw", "etc", "inkl", "ggf", "nr", "tel", "mio", "mrd", "tsd", "eur",
    "usd", "ok", "ab", "pc", "tv", "ki-", "fue", "rd", "qa", "qs", "ap", "ar", "fx", "pr", "b", "u", "a", "d", "h",
    "s", "e", "v", "m", "sc", "ii", "iii", "iv", "vs", "mwd", "m/w/d", "w", "f", "x", "ihk-", "dhbw", "nrw",
    # Job platforms: where the person read the ad, never a claim about their experience.
    "linkedin", "xing", "stepstone", "indeed", "glassdoor", "kununu",
}
FIXED_PHRASES = ("industrie 4.0", "logistik 4.0", "arbeit 4.0", "web 2.0", "web 3.0", "24/7", "360 grad")
MONTHS = {"januar": 1, "jan": 1, "februar": 2, "feb": 2, "maerz": 3, "mrz": 3, "april": 4, "apr": 4, "mai": 5,
          "juni": 6, "jun": 6, "juli": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
          "oktober": 10, "okt": 10, "november": 11, "nov": 11, "dezember": 12, "dez": 12, "january": 1,
          "february": 2, "march": 3, "may": 5, "june": 6, "july": 7, "october": 10, "oct": 10, "december": 12,
          "dec": 12}
_MONTH_NAMES = r"(?:Januar|Februar|März|Maerz|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember|" \
               r"Jan\.|Feb\.|Mrz\.|Apr\.|Jun\.|Jul\.|Aug\.|Sep\.|Sept\.|Okt\.|Nov\.|Dez\.|January|February|March|" \
               r"May|June|July|October|December)"
_DATE = re.compile(
    r"(?<![\d.,/])(?:(?P<day>\d{1,2})\.\s?(?P<dmonth>\d{1,2})\.\s?(?P<dyear>(?:19|20)\d{2})"
    r"|(?P<mmonth>0?[1-9]|1[0-2])\s?/\s?(?P<myear>(?:19|20)\d{2})"
    r"|(?P<month>" + _MONTH_NAMES + r")\s+(?P<nyear>(?:19|20)\d{2})"
    r"|(?P<year>19[5-9]\d|20[0-4]\d))(?![\d]|[.,]\d)"
)
_SENTENCE = re.compile(r"(?<=[.!?;])\s+(?=[\"'(]?[A-ZÄÖÜ0-9])|\n+")
_ABBREVIATIONS = {"z", "b", "ca", "bzw", "dr", "nr", "u", "a", "d", "h", "sc", "eng", "m", "e", "v", "usw", "etc",
                  "inkl", "ggf", "evtl", "vgl", "max", "min", "mio", "mrd", "tsd", "co", "str", "prof", "dipl", "ing",
                  "kfm", "st", "bspw", "o", "s", "jan", "feb", "apr", "aug", "sep", "sept", "okt", "nov", "dez"}
# Words that follow a degree but never name its field ("Master in Data Science und Erfahrung in ...").
NOT_FIELDS = {"erfahrung", "erfahrungen", "berufserfahrung", "praxiserfahrung", "kenntnisse", "kenntnissen", "interesse",
              "schwerpunkt", "schwerpunkten", "note", "abschlussnote", "gesamtnote", "auszeichnung", "praxis"}
STOPWORDS = {
    "und", "oder", "sowie", "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer",
    "eines", "mit", "fuer", "von", "vom", "bei", "beim", "im", "in", "an", "am", "auf", "aus", "zu", "zum", "zur",
    "nach", "ueber", "unter", "durch", "als", "auch", "dabei", "damit", "dass", "sich", "ich", "wir", "sie", "ihr",
    "ihre", "mein", "meine", "meiner", "meinem", "meinen", "es", "ist", "sind", "war", "waren", "habe", "hat",
    "haben", "wurde", "wurden", "werden", "wird", "kann", "konnte", "moechte", "so", "wie", "nicht", "noch", "nur",
    "sehr", "mehr", "pro", "je", "jede", "jeden", "jeder", "um", "bis", "seit", "ab", "the", "and", "of", "to",
    "for", "with", "at", "on", "by", "is", "was", "my", "our", "your",
}


# ------------------------------------------------------------------------------------------------- state

_STATE: dict[str, Any] = {"cv": None, "ledger": None, "profile": {}, "bank": {}, "tools": (), "error": "",
                          "signature": None, "selections": ()}


def reset() -> None:
    """Forget the configured facts: the checker runs the old rules only (tests start here)."""
    _STATE.update({"cv": None, "ledger": None, "profile": {}, "bank": {}, "tools": (), "error": "", "signature": None,
                   "selections": ()})


def _read_yaml(path: str | Path | None) -> Mapping[str, Any]:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) if path else {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, Mapping) else {}


def _signature(paths: Sequence[str | Path | None]) -> tuple:
    found = []
    for path in paths:
        try:
            info = Path(path).stat() if path else None
        except OSError:
            info = None
        found.append((str(path), info.st_mtime_ns if info else 0, info.st_size if info else 0))
    return tuple(found)


def _selection_files(selection_dir: str | Path | None) -> list[Path]:
    try:
        return sorted(Path(selection_dir).glob("*.yaml")) if selection_dir and Path(selection_dir).is_dir() else []
    except OSError:
        return []


def load_selections(selection_dir: str | Path | None, cv_data: Mapping[str, Any] | None) -> tuple[dict[str, Any], ...]:
    """The family CVs the person approved (``lebenslauf_auswahl/B01.yaml`` ...), as the CV builder reads them. A file
    that does not fit the CV data is left out: the CV builder reports it."""
    if not cv_data:
        return ()
    from .cvbuild import CvBuildError, load_selection
    found = []
    for path in _selection_files(selection_dir):
        try:
            found.append(load_selection(path, cv_data))
        except (CvBuildError, OSError, KeyError, TypeError, ValueError):
            continue
    return tuple(found)


def configure(
    *, cv_data_path: str | Path | None = None, ledger_path: str | Path | None = None,
    profile: Mapping[str, Any] | str | Path | None = None, bank: Mapping[str, Any] | str | Path | None = None,
    keywords_path: str | Path | None = None, selection_dir: str | Path | None = None,
) -> None:
    """Read the applicant's facts once per change of the files. A missing or broken ledger leaves the old rules.

    ``selection_dir``: the family CVs (``lebenslauf_auswahl``); their station bullets are the person's own lines too
    (Output quality review, 2026-12-11)."""
    paths = [cv_data_path, ledger_path, keywords_path, *_selection_files(selection_dir)]
    paths += [profile] if not isinstance(profile, Mapping) else []
    paths += [bank] if not isinstance(bank, Mapping) else []
    signature = None if isinstance(profile, Mapping) or isinstance(bank, Mapping) else _signature(paths)
    if signature is not None and signature == _STATE["signature"]:
        return
    reset()
    profile_data = profile if isinstance(profile, Mapping) else _read_yaml(profile)
    bank_data = bank if isinstance(bank, Mapping) else _read_yaml(bank)
    _STATE.update({"profile": dict(profile_data), "bank": dict(bank_data), "signature": signature})
    tools: list[str] = []
    keywords = _read_yaml(keywords_path) if keywords_path and str(keywords_path).endswith((".yaml", ".yml")) else {}
    if keywords_path and not keywords:
        try:
            import json
            keywords = json.loads(Path(keywords_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            keywords = {}
    for section in ("tools_strong", "tools_basic_or_adjacent"):
        value = keywords.get(section) if isinstance(keywords, Mapping) else None
        if isinstance(value, Mapping):
            tools += [str(term) for term in value.get("terms") or [] if str(term).strip()]
    _STATE["tools"] = tuple(tools)
    if not ledger_path or not Path(ledger_path).is_file():
        return
    from .cvdata import CvDataError, load_cv_data
    from .ledger import LedgerError, load_ledger
    tier2 = [str(item) for item in bank_data.get("tier2_skills") or [] if str(item).strip()]
    try:
        cv_data = load_cv_data(cv_data_path, tier2_skills=tier2, profile=profile_data) if cv_data_path else None
    except CvDataError as error:
        cv_data = None
        _STATE["error"] = f"lebenslauf_daten.yaml: {error}"
    try:
        ledger = load_ledger(ledger_path, cv_data=cv_data, tier2_skills=tier2)
    except LedgerError as error:
        _STATE["error"] = str(error) + (f" ({_STATE['error']})" if _STATE["error"] else "")
        return
    _STATE.update({"cv": cv_data, "ledger": ledger, "selections": load_selections(selection_dir, cv_data)})


def configure_data(
    *, cv_data: Mapping[str, Any] | None, ledger: Mapping[str, Any] | None, profile: Mapping[str, Any] | None = None,
    bank: Mapping[str, Any] | None = None, tools: Iterable[str] = (), selections: Iterable[Mapping[str, Any]] = (),
) -> None:
    """Configure from data already loaded (tests, benchmarks, the CV builder)."""
    reset()
    _STATE.update({"cv": cv_data, "ledger": ledger, "profile": dict(profile or {}), "bank": dict(bank or {}),
                   "tools": tuple(tools), "selections": tuple(dict(item) for item in selections)})


def ready() -> bool:
    """True when a valid ledger is configured: the new rules run in addition to the old ones."""
    return _STATE["ledger"] is not None


def status() -> dict[str, Any]:
    ledger = _STATE["ledger"] or {}
    return {"ready": ready(), "entries": len(ledger.get("entries") or []), "error": _STATE["error"]}


def configured() -> dict[str, Any]:
    """The configured applicant facts (CV data, ledger, profile, answer bank), for the CV tailoring."""
    return {key: _STATE[key] for key in ("cv", "ledger", "profile", "bank", "tools")}


# ------------------------------------------------------------------------------------------------- facts


@dataclass
class Facts:
    """What one check may rely on. ``text`` and ``vocabulary`` feed the old rules as before."""
    text: str = ""
    vocabulary: str = ""
    tier2: tuple[str, ...] | None = None   # explicit tier2 names (paragraph bank); None = the answer bank's
    tier2_patterns: tuple[str, ...] | None = None  # the old rule's own patterns, when a caller gives them
    german_level: str = ""                 # explicit German level (paragraph bank); "" = the profile's
    ad: str = ""
    title: str = ""
    employer: str = ""
    extra: tuple[str, ...] = ()
    cv: Mapping[str, Any] | None = None
    ledger: Mapping[str, Any] | None = None
    profile: Mapping[str, Any] = field(default_factory=dict)
    bank: Mapping[str, Any] = field(default_factory=dict)
    tools: tuple[str, ...] = ()
    selections: tuple[Mapping[str, Any], ...] = ()   # the family CVs (lebenslauf_auswahl), with the ledger only
    _index: "_Index | None" = field(default=None, repr=False)

    @property
    def uses_ledger(self) -> bool:
        return self.ledger is not None

    def index(self) -> "_Index":
        if self._index is None:
            self._index = _Index(self)
        return self._index


def facts(
    *, text: str = "", vocabulary: str = "", ad: str = "", title: str = "", employer: str = "",
    extra: Iterable[str] = (), tier2: Iterable[str] | None = None, tier2_patterns: Iterable[str] | None = None,
    german_level: str = "", use_ledger: bool = True,
) -> Facts:
    """The facts for one check: the configured applicant facts plus this job's texts."""
    with_ledger = use_ledger and ready()
    # Sentences the person confirmed with "True, keep" (fix round, 2026-12-12) count as their own facts.
    from . import lettercheck
    extra = (*extra, *lettercheck.confirmed_sentences())
    return Facts(
        text=str(text or ""), vocabulary=str(vocabulary or ""), tier2=tuple(tier2) if tier2 is not None else None,
        tier2_patterns=tuple(tier2_patterns) if tier2_patterns is not None else None,
        german_level=german_level, ad=str(ad or ""), title=str(title or ""), employer=str(employer or ""),
        extra=tuple(str(item) for item in extra if str(item or "").strip()),
        cv=_STATE["cv"] if with_ledger else None, ledger=_STATE["ledger"] if with_ledger else None,
        profile=_STATE["profile"], bank=_STATE["bank"], tools=_STATE["tools"],
        selections=tuple(_STATE.get("selections") or ()) if with_ledger else (),
    )


@dataclass
class _Source:
    text: str
    backing: str          # "confirmed", "unconfirmed" or "unclear"
    entry: str = ""
    station: str = ""
    tier: str = ""
    stems: list[str] = field(default_factory=list)


@dataclass
class _FactNumber:
    value: float
    unit: str             # "%", "€" or ""
    context: set[str]     # stems of what the number counts or measures
    provenance: str
    backing: str
    entry: str = ""
    station: str = ""
    label: str = ""


def _span(start: str, end: str, current: bool) -> tuple[tuple[int, int], tuple[int, int]] | None:
    from .cvdata import parse_month_year
    begin = parse_month_year(start)
    if not begin:
        return None
    finish = parse_month_year(end) if end else None
    today = date.today()
    first = (begin[0], begin[1] or 1)
    last = (today.year, today.month) if current or not finish else (finish[0], finish[1] or 12)
    return first, last


def _months(span: tuple[tuple[int, int], tuple[int, int]]) -> int:
    (y1, m1), (y2, m2) = span
    return (y2 * 12 + m2) - (y1 * 12 + m1) + 1


def _is_noun(token: Token, position: int) -> bool:
    return token.text[:1].isupper() and position > 0 and token.folded not in STOPWORDS


def _number_context(toks: list[Token], start: int, end: int, *, percent: bool, english: bool) -> tuple[set[str], set[str]]:
    """(stems right after the number, stems before it) that say what a number counts or measures."""
    after = [index for index, token in enumerate(toks) if token.start >= end]
    before = [index for index, token in enumerate(toks) if token.end <= start]
    right: set[str] = set()
    left: set[str] = set()
    for index in after[:4]:
        token = toks[index]
        if token.folded in {"%", "prozent", "prozentpunkte", "euro", "eur", "mio", "millionen", "tsd", "mrd"}:
            continue
        if (english and token.folded not in STOPWORDS and len(token.folded) > 3) or _is_noun(token, index):
            right.add(token.stem)
            break
    for index in reversed(before[-(8 if percent else 5):]):
        token = toks[index]
        if (english and token.folded not in STOPWORDS and len(token.folded) > 3) or _is_noun(token, index):
            left.add(token.stem)
            if not percent:
                break
    return right, left


def tool_key(name: object) -> str:
    """"Power BI", "PowerBI" and "power-bi" are one tool; "S/4HANA" is "s4hana"."""
    return re.sub(r"[\s./\-]+", "", fold(name))


def _similar(left: str, right: str) -> bool:
    if left == right:
        return True
    shorter, longer = sorted((left, right), key=len)
    return len(shorter) >= 5 and (longer.startswith(shorter) or longer.endswith(shorter))


def _same_title_word(word: str, other: str) -> bool:
    """A title word of the claim and one of the CV: similar, unless the claim adds a role to the CV's word
    ("Tischlermeister" for "Tischler", "Pflegedienstleiter" for "Pfleger"): that is another, higher role."""
    if not _similar(word, other):
        return False
    shorter, longer = sorted((word, other), key=len)
    if longer == word and longer.startswith(shorter) and longer != shorter:
        rest = longer[len(shorter):].lstrip("s")
        return not any(len(head) >= 4 and (rest == head or rest.endswith(head)) for head in _HEAD_STEMS)
    return True


class _Index:
    """Everything the new rules look up, built once per Facts."""

    def __init__(self, facts: Facts) -> None:
        self.facts = facts
        cv = facts.cv or {}
        ledger = facts.ledger or {}
        bank = facts.bank or {}
        profile = facts.profile or {}
        self.sources: list[_Source] = []
        self.stations: dict[str, dict[str, Any]] = {}
        from .cvdata import degree_level, language_level, stations
        for station_id, entry in stations(cv).items():
            span = _span(entry.get("start", ""), entry.get("end", ""), bool(entry.get("current")))
            names = [entry.get("employer", ""), entry.get("title", ""), entry.get("school", ""),
                     " ".join(filter(None, (entry.get("degree", ""), entry.get("field", ""))))]
            self.stations[station_id] = {
                **entry, "span": span, "name_stems": [stems(name) if name else [] for name in names],
                "level": degree_level(entry.get("degree", "")) if entry.get("section") == "education" else "",
                # Months the station's own title names: a role change inside one station (2026-12-08).
                "label_months": {(int(y), int(m)) for m, y in re.findall(r"\b(\d{1,2})/(\d{4})\b",
                                                                        str(entry.get("title", "")))},
            }
            parts = [entry.get(key, "") for key in ("title", "employer", "school", "degree", "field", "field_en",
                                                   "city", "country")]
            parts += list(entry.get("description") or [])
            for part in parts:
                if part:
                    self.sources.append(_Source(str(part), "confirmed", station=station_id))
        for skill in cv.get("skills") or []:
            self.sources.append(_Source(str(skill), "confirmed"))
        for language in cv.get("languages") or []:
            self.sources.append(_Source(f"{language.get('language', '')} {language.get('level', '')}", "confirmed"))
        for entry in ledger.get("entries") or []:
            backing = "unclear" if entry["tier"] == "U" else ("confirmed" if entry["confirmed"] else "unconfirmed")
            self.sources.append(_Source(" ".join([entry["statement"], *entry["tools"]]), backing, entry["id"],
                                        entry["station"], entry["tier"]))
        for key in ("first_name", "last_name", "street", "house_number", "postal_code", "city", "country",
                    "highest_education", "current_employment", "start_date", "birth_date", "language_statement_de",
                    "driving_licence", "linkedin", "xing", "github", "website"):
            if str(profile.get(key) or "").strip():
                self.sources.append(_Source(str(profile[key]), "confirmed"))
        for item in bank.get("tools") or []:
            if isinstance(item, Mapping) and item.get("name"):
                names = [str(item.get("name")), *[str(alias) for alias in item.get("aliases") or []]]
                example = item.get("example") or {}
                self.sources.append(_Source(" ".join(names), "confirmed"))
                for language in ("de", "en"):
                    if isinstance(example, Mapping) and str(example.get(language) or "").strip():
                        self.sources.append(_Source(str(example[language]), "confirmed"))
        for wording in (bank.get("facts") or {}).values():
            if isinstance(wording, Mapping):
                for language in ("de", "en"):
                    if str(wording.get(language) or "").strip():
                        self.sources.append(_Source(str(wording[language]), "confirmed"))
        for text in facts.extra:
            self.sources.append(_Source(text, "confirmed"))
        for source in self.sources:
            source.stems = stems(source.text)
        self.ad_text = " ".join(filter(None, (facts.title, facts.employer, facts.ad)))
        self.ad_stems = stems(self.ad_text)
        self.ad_folded = set(token.folded for token in tokens(clean(self.ad_text)))
        # Tools: T2 first (most cautious), then T1 with its backing, then unclear.
        self.basic: dict[str, str] = {}
        tier2 = facts.tier2 if facts.tier2 is not None else tuple(bank.get("tier2_skills") or ())
        for name in tier2:
            self.basic[tool_key(name)] = str(name)
        for entry in ledger.get("entries") or []:
            if entry["tier"] == "T2":
                for tool in entry["tools"]:
                    self.basic[tool_key(tool)] = tool
        self.applied: dict[str, dict[str, Any]] = {}

        def applied(name: str, backing: str, entry: str = "") -> None:
            key = tool_key(name)
            if not key or key in self.basic:
                return
            item = self.applied.setdefault(key, {"name": name, "backings": set(), "entries": set()})
            item["backings"].add(backing)
            if entry:
                item["entries"].add(entry)

        for skill in cv.get("skills") or []:
            applied(str(skill), "confirmed")
        for item in bank.get("tools") or []:
            if isinstance(item, Mapping) and item.get("name"):
                for name in [item.get("name"), *list(item.get("aliases") or [])]:
                    applied(str(name), "confirmed")
        for entry in ledger.get("entries") or []:
            if entry["tier"] == "T1":
                for tool in entry["tools"]:
                    applied(tool, "confirmed" if entry["confirmed"] else "unconfirmed", entry["id"])
            elif entry["tier"] == "U":
                for tool in entry["tools"]:
                    applied(tool, "unclear", entry["id"])
        # A suite whose parts the facts back ("MS Office" from Excel, PowerPoint and Word; jobfilter/suites.py) is an
        # applied tool in letters and ATS lines too (Letters, 2026-12-11; before, only the CV build knew it).
        from . import suites
        confirmed_names = [item["name"] for item in self.applied.values() if "confirmed" in item["backings"]]
        for suite, spellings, _ in suites.backed(confirmed_names, self.basic.values()):
            for name in (suite, *spellings):
                applied(name, "confirmed")
        names = {fold(name) for name in TOOLS} | {fold(name) for name in facts.tools}
        names |= {fold(item) for item in self.basic.values()} | {fold(item["name"]) for item in self.applied.values()}
        parts_seen: set[tuple[str, ...]] = set()
        self.catalogue: list[tuple[tuple[str, ...], str]] = []
        for name in sorted(names):
            parts = tuple(token.folded for token in tokens(name))
            if parts and parts not in parts_seen:
                parts_seen.add(parts)
                self.catalogue.append((parts, name))
        self.catalogue.sort(key=lambda item: len(item[0]), reverse=True)
        # Tools named in already checked texts (the family CV, the proof paragraphs) are applied, never T2.
        for text in facts.extra:
            folded = [token.folded for token in tokens(clean(text))]
            for parts, name in self.catalogue:
                if tool_key(name) not in self.basic and contains_phrase(folded, list(parts)):
                    applied(name, "confirmed")
        self.source_folded = {token.folded for source in self.sources for token in tokens(clean(source.text))}
        self.languages: dict[str, int] = {}
        for item in cv.get("languages") or []:
            level = language_level(item.get("level"))
            if level:
                self.languages[str(item.get("language", ""))] = RANK[level]
        for key, name in (("german_level", "Deutsch"), ("english_level", "Englisch")):
            level = language_level(profile.get(key))
            if level:
                self.languages[name] = RANK[level]
        self.numbers = self._numbers()
        self.dates = self._dates()
        self.allow = [fold(item) for item in bank.get("allow_list") or [] if str(item).strip()]
        self.forbidden = [str(item) for item in bank.get("forbidden_phrases") or [] if str(item).strip()]
        employers = [entry.get("employer", "") for entry in self.stations.values() if entry.get("employer")]
        employers += [entry.get("school", "") for entry in self.stations.values() if entry.get("school")]
        self.employer_stems = [stems(name) for name in employers if name]
        self.title_stems = [_title_stems(entry.get("title", "")) for entry in self.stations.values() if entry.get("title")]
        self.ad_title_stems = _title_stems(facts.title)

    # -- activities -------------------------------------------------------------------------------------

    def activity_facts(self) -> list["claims.FactNouns"]:
        """Every fact as the activity rule reads it (jobfilter/claims.py): station lines and ledger statements hold
        their nouns at the strength of their verbs (2, "do", when a line has none); a confirmed skill or tool is used
        (2, "do"); texts already checked (the family CV, the proof paragraphs) count with their own verbs only.
        Basic knowledge (T2) backs nothing here. An unconfirmed or unclear entry (U) is marked pending: a sentence
        resting on it goes to the person (the overlap and number rules), it is not blocked here."""
        if getattr(self, "_activity_facts", None) is None:
            from . import claims
            found: list[claims.FactNouns] = []
            cv = self.facts.cv or {}
            for station_id, entry in self.stations.items():
                # The station's own names (title, field of study): words that may stand with it, never an activity.
                names = " ".join(str(entry.get(key) or "") for key in ("title", "degree", "field", "field_en"))
                if names.strip():
                    found.append(claims.profile(names, station=station_id))
                for line in [*(entry.get("description") or []), entry.get("thesis") or ""]:
                    if str(line).strip():
                        found.append(claims.profile(str(line), station=station_id, default_level=claims.DO))
            for project in cv.get("projects") or []:
                if isinstance(project, Mapping):
                    text = " ".join(str(project.get(key) or "") for key in ("name", "description"))
                    if text.strip():
                        found.append(claims.profile(text, default_level=claims.DO))
            # The family CVs the person approved (lebenslauf_auswahl; Output quality review, 2026-12-11): a stored
            # paragraph is written from them, and their bullets often word a station line more strongly than
            # lebenslauf_daten.yaml ("Eigenverantwortliche Führung von sieben ..."). Each bullet holds its station.
            seen: set[tuple[str, str]] = set()
            for selection in self.facts.selections:
                for item in selection.get("stations") or []:
                    station_id = str(item.get("id") or "")
                    for line in item.get("bullets") or []:
                        if str(line).strip() and station_id in self.stations and (station_id, str(line)) not in seen:
                            seen.add((station_id, str(line)))
                            found.append(claims.profile(str(line), station=station_id, default_level=claims.DO))
                texts = [str(selection.get("profile") or "")]
                texts += [" ".join(str(project.get(key) or "") for key in ("name", "description"))
                          for project in selection.get("projects") or [] if isinstance(project, Mapping)]
                for text in texts:
                    if text.strip() and ("", text) not in seen:
                        seen.add(("", text))
                        found.append(claims.profile(text))
            for entry in (self.facts.ledger or {}).get("entries") or []:
                if entry["tier"] in {"T1", "U"}:
                    fact = claims.profile(" ".join([entry["statement"], *entry["tools"]]), station=entry["station"],
                                          entry=entry["id"], default_level=claims.DO,
                                          pending=entry["tier"] == "U" or not entry["confirmed"])
                    # What a number counts is part of the statement ("20" "Forschungs- und Analyseprojekte"): its
                    # words stand at the statement's strength (Output quality review, 2026-12-11).
                    level, families, words = claims.strongest(entry["statement"])
                    for number in entry.get("numbers") or []:
                        unit = claims.profile(str(number.get("unit") or ""), default_level=claims.DO)
                        for key, (_, _, _) in unit.nouns.items():
                            fact.nouns.setdefault(key, (max(level, claims.DO), set(families) or {"do"},
                                                        ", ".join(words)))
                    found.append(fact)
            for item in self.applied.values():
                found.append(claims.profile(str(item["name"]), default_level=claims.DO))
            for skill in cv.get("skills") or []:
                found.append(claims.profile(str(skill), default_level=claims.DO))
            for wording in (self.facts.bank.get("facts") or {}).values() if isinstance(self.facts.bank, Mapping) else []:
                if isinstance(wording, Mapping) and str(wording.get("de") or "").strip():
                    found.append(claims.profile(str(wording["de"])))
            for text in self.facts.extra:
                for line in re.split(r"\n+|(?<=[.!?])\s+", text):
                    if line.strip():
                        found.append(claims.profile(line))
            self._activity_facts = found
        return self._activity_facts

    def place_names(self) -> dict[tuple[str, ...], set[str]]:
        """Every way a letter names a station's employer or school (stems -> station ids), Output quality review
        2026-12-11. The whole name; for a unit of an institution ("Universität Musterstadt, Fakultät für ...",
        "Wissenschafts- und Technologiepark der Universität Musterstadt") also the institution and the unit on their
        own; each compound of a truncated pair ("Technologiepark", "Wissenschaftspark"); and the short form of a
        school ("TU Musterstadt", "Uni Musterstadt"). A city alone is never a name."""
        if getattr(self, "_place_names", None) is None:
            from . import claims
            found: dict[tuple[str, ...], set[str]] = {}

            def add(words: Sequence[str], station_id: str) -> None:
                if words:
                    found.setdefault(tuple(words), set()).add(station_id)

            for station_id, entry in self.stations.items():
                name = clean(str(entry.get("employer") or entry.get("school") or "")).strip()
                if not name:
                    continue
                where = {fold(entry.get("city") or ""), fold(entry.get("country") or "")}
                parts = [name]
                for piece in re.split(r"\s*[,;|]\s*|\s+[-\u2013]\s+", name):
                    split = _UNIT_LINK.split(piece, maxsplit=1)
                    pieces = [piece] + (split if len(split) == 2 and any(school in fold(split[1]) for school in SCHOOL_PARTS)
                                        else [])
                    for part in pieces:
                        part = part.strip()
                        if part and part not in parts and fold(part) not in where and (
                                len(tokens(part)) >= 2 or any(school in fold(part) for school in SCHOOL_PARTS)):
                            parts.append(part)
                for part in parts:
                    words = stems(part)
                    add(words, station_id)
                    for short, long in SHORT_SCHOOLS.items():
                        size = len(long)
                        for position in range(len(words) - size + 1):
                            if tuple(words[position:position + size]) == long and position + size < len(words):
                                add([*words[:position], short, *words[position + size:]], station_id)
                    part_toks = tokens(part)
                    for index in range(len(part_toks)):
                        wholes = claims.truncated(part, part_toks, index)
                        for whole in wholes:
                            add([stem(whole)], station_id)
                        if wholes:  # the pair's last compound on its own ("Technologiepark")
                            head = next((token for token in part_toks[index + 1:] if token.folded not in claims.COORDINATORS
                                         and part[token.end:token.end + 1] != "-"), None)
                            if head is not None:
                                add([head.stem], station_id)
            self._place_names = found
        return self._place_names

    def places(self, toks: Sequence[Token]) -> list[tuple[int, int, frozenset[str]]]:
        """Where a sentence names stations by employer or school: (first token, end, station ids). A name inside a
        longer one counts as the longer one ("Universität Musterstadt" in "Technischen Universität Musterstadt"); a
        unit and its institution written together ("Technologiepark der Universität Musterstadt", "Universität
        Musterstadt, Fakultät für ...") name the stations both stand for."""
        folded = [token.stem for token in toks]
        spans: dict[tuple[int, int], set[str]] = {}
        for words, owners in self.place_names().items():
            size = len(words)
            for position in range(len(folded) - size + 1):
                if tuple(folded[position:position + size]) == words:
                    spans.setdefault((position, position + size), set()).update(owners)
        kept = sorted((start, end, owners) for (start, end), owners in spans.items()
                      if not any(other_start <= start and end <= other_end and other_end - other_start > end - start
                                 for other_start, other_end in spans))
        joined: list[tuple[int, int, frozenset[str]]] = []
        for start, end, owners in kept:
            if joined:
                first, last, before = joined[-1]
                between = {toks[index].folded for index in range(last, start)}
                if start >= last and between <= {"der", "des", "dem", "an", "am", "im", "zur", "zum"} and before & owners:
                    joined[-1] = (first, end, frozenset(before & owners))
                    continue
            joined.append((start, end, frozenset(owners)))
        return joined

    def station_words(self) -> tuple[set[str], set[str]]:
        """(places, title words) of the stations: the cities and countries always say where, never what was done;
        a title's words (also with a female ending, "Werkstudentin") do so where they follow "als"."""
        if getattr(self, "_station_words", None) is None:
            places: set[str] = set()
            titles: set[str] = set()
            for entry in self.stations.values():
                for key in ("title", "employer", "school", "city", "country", "degree", "field", "field_en"):
                    for token in tokens(clean(str(entry.get(key) or ""))):
                        if token.folded in STOPWORDS or len(token.folded) < 2:
                            continue
                        if key == "title":
                            titles |= {token.stem, token.folded, token.folded + "in", token.folded + "innen",
                                       stem(token.folded + "innen")}
                        else:
                            places |= {token.stem, token.folded}
            self._station_words = (places, titles)
        return self._station_words

    # -- numbers and dates ----------------------------------------------------------------------------

    def _numbers(self) -> list[_FactNumber]:
        found: list[_FactNumber] = []
        ledger = self.facts.ledger or {}
        for entry in ledger.get("entries") or []:
            backing = "unclear" if entry["tier"] == "U" else ("confirmed" if entry["confirmed"] else "unconfirmed")
            statement = clean(entry["statement"])
            toks = tokens(statement)
            written = numbers(statement)
            for number in entry["numbers"]:
                if number["number"] is None:
                    continue
                multiplier = unit_factor(number["unit"])[1] != 1.0 or fold(number["unit"]) in {"€", "euro", "eur"}
                context = {token.stem for token in tokens(clean(number["unit"]))} \
                    if number["unit_kind"] == "" and not multiplier else set()
                place = next((item for item in written if same_value(item.value, number["number"])), None)
                percent = number["unit_kind"] == "%"
                if place is not None:
                    right, left = _number_context(toks, place.start, place.end, percent=percent, english=False)
                    context |= right if not percent else right | left
                    if not context:
                        context |= left
                if percent:
                    context |= {token.stem for position, token in enumerate(toks) if _is_noun(token, position)}
                station = self.stations.get(entry["station"], {})
                where = station.get("employer") or station.get("school") or ""
                excerpt = entry["statement"] if len(entry["statement"]) <= 70 else entry["statement"][:67].rstrip() + "..."
                found.append(_FactNumber(number["number"], number["unit_kind"], context, number["provenance"],
                                         backing, entry["id"], entry["station"],
                                         f"{where + ': ' if where else ''}{excerpt}"))
        for source in self.sources:
            if source.entry:
                continue  # ledger statements: their numbers are tagged above
            text = clean(source.text)
            toks = tokens(text)
            for number in numbers(text):
                percent = number.unit == "%"
                right, left = _number_context(toks, number.start, number.end, percent=percent, english=False)
                context = right | (left if percent or not right else set())
                if not context:
                    context = {token.stem for token in toks if token.folded not in STOPWORDS}
                found.append(_FactNumber(number.value, number.unit, context, "from-cv", "confirmed",
                                         station=source.station, label=number.shown))
        for station_id, entry in self.stations.items():
            grade = str(entry.get("grade") or "")
            for number in numbers(grade):
                found.append(_FactNumber(number.value, number.unit, GRADE_WORDS, "from-cv", "confirmed",
                                         station=station_id, label=f"Note {grade}"))
        bank = self.facts.bank or {}
        for item in bank.get("tools") or []:
            if isinstance(item, Mapping) and str(item.get("years") or "").strip():
                for number in numbers(str(item["years"])):
                    names = {token.stem for token in tokens(clean(str(item.get("name"))))}
                    found.append(_FactNumber(number.value, "", {"jahr", "year", *names}, "from-cv", "confirmed",
                                             label=f"{item['years']} Jahre {item.get('name')}"))
        return found

    def ad_numbers(self, english: bool) -> list[tuple[float, str, set[str]]]:
        if not hasattr(self, "_ad_numbers"):
            text = clean(self.ad_text)
            toks = tokens(text)
            found = []
            for number in numbers(text, english=english):
                right, left = _number_context(toks, number.start, number.end, percent=number.unit == "%", english=english)
                found.append((number.value, number.unit, right | left))
            self._ad_numbers = found
        return self._ad_numbers

    def legacy_text(self) -> str:
        """Every fact as one text for the old rules: sources, station dates, grades, durations."""
        parts = [source.text for source in self.sources]
        for entry in self.stations.values():
            parts += [str(entry.get(key) or "") for key in ("start", "end", "grade")]
        return " ".join(part for part in parts if part) + " " + self.durations()

    def durations(self) -> str:
        """Whole years and months of every station and of all work together, as text for the old number rule."""
        spans = [entry["span"] for entry in self.stations.values() if entry.get("span")]
        work = [entry["span"] for entry in self.stations.values() if entry.get("section") == "work" and entry.get("span")]
        months = [_months(span) for span in spans] + ([_merged_months(work)] if work else [])
        values = {str(value) for value in months} | {str(value // 12) for value in months} | {str(round(value / 12)) for value in months}
        return " ".join(sorted(values))

    def _dates(self) -> list[tuple[int, int, int, str, str]]:
        """(year, month or 0, day or 0, backing, station) of every date the facts state."""
        found: list[tuple[int, int, int, str, str]] = []
        for source in self.sources:
            for match in _DATE.finditer(clean(source.text)):
                year, month, day = _date_parts(match)
                found.append((year, month, day, source.backing, source.station))
        return found


_ROLE_ADJECTIVE = re.compile(r"[a-z]{3,}(?:isch|lich|iert|ig|ell|al|iv|end)(?:e|er|es|en)?")


def _title_stems(title: str) -> list[str]:
    parts = []
    for token in tokens(clean(title)):
        word = token.folded
        if word in {"m", "w", "d", "f", "x", "mwd"}:
            continue
        for suffix in ("innen", "in"):
            base = word[: -len(suffix)]
            if word.endswith(suffix) and (base in TITLE_HEADS or stem(base) in {stem(head) for head in TITLE_HEADS}):
                word = base
                break
        parts.append(stem(word))
    return parts


def _date_parts(match: re.Match) -> tuple[int, int, int]:
    if match.group("dyear"):
        return int(match.group("dyear")), int(match.group("dmonth")), int(match.group("day"))
    if match.group("myear"):
        return int(match.group("myear")), int(match.group("mmonth")), 0
    if match.group("nyear"):
        return int(match.group("nyear")), MONTHS.get(fold(match.group("month")).strip("."), 0), 0
    return int(match.group("year")), 0, 0


# ------------------------------------------------------------------------------------------------- text analysis


@dataclass
class _Sentence:
    start: int
    end: int
    text: str
    toks: list[Token]
    applicant: list[int]   # token indexes of first-person words and the applicant's own stations
    ad: list[int]          # token indexes of second-person words and words about the position
    stations: set[str]     # station ids the sentence names


def _split_sentences(text: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for match in _SENTENCE.finditer(text):
        before = text[start:match.start()].rstrip()
        # "u. a." and "z. B." do not end a sentence; "FP&A." and "M&A." do (Output quality, 2026-12-10).
        last = re.findall(r"(?<![\w&/-])[^\W\d_]+(?=\.$)", before)
        if match.group(0).strip() == "" and "\n" not in match.group(0) and last and fold(last[-1]) in _ABBREVIATIONS:
            continue
        spans.append((start, match.start()))
        start = match.end()
    spans.append((start, len(text)))
    return [(begin, end) for begin, end in spans if text[begin:end].strip()]


def _analyse(text: str, index: _Index | None) -> list[_Sentence]:
    sentences = []
    for begin, end in _split_sentences(text):
        part = text[begin:end]
        toks = [Token(token.text, token.folded, token.stem, token.start + begin, token.end + begin) for token in tokens(part)]
        applicant_marks, ad_marks = [], []
        # "für die ich mich hiermit als Data Analyst bewerbe": in a clause that applies, "ich" and "mich" belong to
        # the application, not to the applicant's experience.
        clause_of, clause = [], 0
        for position, token in enumerate(toks):
            if position and re.search(r"[,;:()]", part[toks[position - 1].end - begin:token.start - begin]):
                clause += 1
            clause_of.append(clause)
        applying = {clause_of[position] for position, token in enumerate(toks)
                    if token.folded in {"bewerbe", "bewerben", "bewerbung", "apply", "applying"}}
        for position, token in enumerate(toks):
            in_application = clause_of[position] in applying
            if token.folded in FIRST_PERSON and not (in_application and token.folded in {"ich", "mich", "i"}):
                applicant_marks.append(position)
            elif token.text in SECOND_PERSON or token.folded in AD_WORDS:
                ad_marks.append(position)
        named: set[str] = set()
        if index is not None:
            folded_stems = [token.stem for token in toks]
            for station_id, station in index.stations.items():
                for number, name in enumerate(station["name_stems"]):
                    if number in {1, 3} and name and contains_phrase(folded_stems, name):
                        named.add(station_id)
            # Employer or school (also a unit or the short form): the sentence speaks about the applicant's station.
            for start, _end, owners in index.places(toks):
                named |= owners
                applicant_marks.append(start)
            employer = stems(index.facts.employer) if index.facts.employer else []
            if employer and contains_phrase(folded_stems, employer):
                for position in range(len(folded_stems) - len(employer) + 1):
                    if folded_stems[position:position + len(employer)] == employer:
                        ad_marks.append(position)
        sentences.append(_Sentence(begin, end, part, toks, sorted(applicant_marks), sorted(ad_marks), named))
    return sentences


def _participle(folded: str) -> bool:
    """A past participle, as far as rules can tell: "aufgebaut", "mitgestaltet", "analysiert", "übernommen",
    "verantwortet", "betreut"."""
    if len(folded) < 5:
        return False
    if folded.endswith("iert"):
        return True
    if re.match(r"^(?:\w{0,8}?)ge\w{2,}(?:t|en)$", folded) and not folded.startswith(("gern", "gegen", "genau")):
        return True
    return bool(re.match(r"^(?:be|ver|er|ent|ueber|unter|zer|emp|miss)\w{2,}(?:t|en)$", folded))


def _past_positions(toks: list[Token]) -> list[int]:
    """Token positions of a first-person past or perfect verb: "habe ... übernommen", "analysierte ich"."""
    from . import claims
    found = []
    auxiliary = [index for index, token in enumerate(toks) if token.folded in PAST_AUX]
    if auxiliary:
        participles = [index for index, token in enumerate(toks) if index > auxiliary[0] and _participle(token.folded)]
        if participles:
            found += auxiliary[:1] + participles[-1:]
    for index, token in enumerate(toks):
        near = toks[max(0, index - 1):index + 2]
        if not any(other.folded == "ich" for other in near):
            continue
        word = token.folded
        if word in STRONG_PAST or (word.endswith(("te", "ten")) and len(word) > 5 and claims.activity_of(word)):
            found.append(index)
    return sorted(set(found))


def references_of(toks: list[Token]) -> list[tuple[int, int]]:
    """Token spans that refer to the person's own past inside a sentence: "meine Erfahrung mit SQL und Python",
    "wie bereits bei meiner Arbeit mit Aufsichtsbehörden", "meine Routine im Umgang mit ..."."""
    spans = []
    stop_words = BRIDGE_WORDS | {"ich", "sie", "ihnen", "ihr", "ihre", "ihrer", "ihren", "ihrem", "ihres", "fuer",
                                 "dort", "hier", "darauf", "damit", "dabei"}
    for index, token in enumerate(toks):
        start = None
        if token.folded in {"wie", "so"} and index + 1 < len(toks) and toks[index + 1].folded in AGAIN:
            start = index
        elif token.folded in POSSESSIVE:
            ahead = [other.folded for other in toks[index + 1:index + 3]]
            if any(EXPERIENCE_NOUNS.fullmatch(word) for word in ahead):
                start = index
        if start is None:
            continue
        end = start + 1
        while end < len(toks):
            word = toks[end].folded
            if word in stop_words or toks[end].text in SECOND_PERSON:
                break
            # "in die Analyse Ihrer Vertriebsdaten": the place the experience goes, not the experience.
            if word == "in" and end + 1 < len(toks) and toks[end + 1].folded in {"die", "das", "den", "ihr", "ihre"}:
                break
            if word in {"und", "sowie", "oder"} and end + 1 < len(toks) and (
                    toks[end + 1].folded in BRIDGE_WORDS | POSSESSIVE | REFERENCE_ARTICLES):
                break   # "meine Erfahrung und meinen Beitrag", "auf meinen Erfahrungen aufbauen und den Beruf lernen"
            # The verb that ends the clause ("... aus dem Minijob aufbauen", "... zu berichten"): the reference ends.
            following = toks[end + 1].text if end + 1 < len(toks) else ""
            if toks[end].text[:1].islower() and word.endswith("en") and len(word) > 4 and (
                    not following or not following[:1].isupper()):
                break
            end += 1
        spans.append((start, end))
    return spans


def sentence_class(sentence: "_Sentence") -> tuple[str, list[tuple[int, int]]]:
    """("experience", "bridge" or "other", character spans of references to the person's past).

    Experience: the person did something (a first-person past or perfect verb, or an activity at a named station
    of theirs). Bridge: no such statement, but a wish, an interest or the application itself ("möchte ich ...
    einbringen", "reizt mich", "ist mir wichtig", "bewerbe mich"), or only the employer's side."""
    from . import claims
    toks = sentence.toks
    spans = [(toks[first].start, toks[min(last, len(toks)) - 1].end) for first, last in references_of(toks)
             if last > first]
    folded = {token.folded for token in toks}
    past = _past_positions(toks)
    # Clauses (split at punctuation): one with "ich" and an activity verb and no wish states what the person does
    # ("weil ich monatlich Vertriebsdaten mit SQL prüfe"); "möchte ich ... prüfen" does not.
    bounds = [0] + [position for position in range(1, len(toks)) if re.search(
        r"[,;:()]", sentence.text[toks[position - 1].end - sentence.start:toks[position].start - sentence.start])]
    ranges = list(zip(bounds, bounds[1:] + [len(toks)]))

    def active(first: int, last: int) -> bool:
        # An activity word, or a separated verb read whole ("werte ... aus", "stimme ... ab").
        return any(claims.activity_of(toks[position].folded) for position in range(first, last)
                   if toks[position].folded not in BRIDGE_WORDS) or bool(claims._activities(toks, first, last, set()))

    doing = any(any(toks[position].folded == "ich" for position in range(first, last))
                and not {toks[position].folded for position in range(first, last)} & BRIDGE_WORDS
                and active(first, last) for first, last in ranges)
    station_activity = bool(sentence.stations) and not folded & BRIDGE_WORDS and any(
        active(first, last) for first, last in ranges)
    # A claim in the present ("erfülle ich", "beherrsche", "verfüge über") states experience too.
    if past or folded & CLAIM_VERBS or doing or station_activity:
        return "experience", spans
    if folded & BRIDGE_WORDS or folded & {"reizt", "interessiert"} or sentence.ad:
        return "bridge", spans
    return "other", spans


def sentence_classes(text: str, facts: "Facts | None" = None) -> list[tuple[str, str]]:
    """Each sentence of a letter part with its class (see ``sentence_class``), for the paragraph rule of
    jobfilter/hooks.py: at most one bridge sentence and at least one experience sentence per paragraph."""
    facts = facts if facts is not None else globals()["facts"]()
    index = facts.index() if facts.uses_ledger else None
    return [(sentence.text, sentence_class(sentence)[0]) for sentence in _analyse(clean(text), index)]


def _sentence_at(sentences: list[_Sentence], position: int) -> _Sentence | None:
    return next((sentence for sentence in sentences if sentence.start <= position < sentence.end), None)


def _context(sentences: list[_Sentence], start: int, kind: str, end: int | None = None) -> str:
    """"applicant" when the words around speak about the applicant, "ad" about the employer or position.

    The nearest marker before the term in its clause decides ("Ihre Analyse in Snowflake" is the ad's, "ich habe
    Snowflake" the applicant's); a first-person verb of claiming in the clause ("erfülle ich", "beherrsche ich")
    makes every term in it a claim. Without a marker before, the nearest one after decides; none: neutral.
    """
    if kind in {"cv", "paragraph"}:
        return "applicant"
    sentence = _sentence_at(sentences, start)
    if sentence is None:
        return "neutral"
    here = next((index for index, token in enumerate(sentence.toks) if token.end > start), len(sentence.toks))
    bounds = [0]
    for index in range(1, len(sentence.toks)):
        if re.search(r"[,;:()]", sentence.text[sentence.toks[index - 1].end - sentence.start:
                                              sentence.toks[index].start - sentence.start]):
            bounds.append(index)
    first = max(bound for bound in bounds if bound <= here)
    following = [bound for bound in bounds if bound > here]
    last = following[0] if following else len(sentence.toks)
    clause = range(first, last)
    if any(index in clause and sentence.toks[index].folded in CLAIM_VERBS for index in sentence.applicant) or any(
            sentence.toks[index].folded in CLAIM_VERBS for index in clause) and any(index in clause for index in sentence.applicant):
        return "applicant"
    own = {index for index, token in enumerate(sentence.toks) if end is not None and start <= token.start < end}
    marks = sorted([(index, "applicant") for index in sentence.applicant if index not in own]
                   + [(index, "ad") for index in sentence.ad if index not in own])
    for scope in (clause, range(len(sentence.toks))):
        before = [mark for mark in marks if mark[0] in scope and mark[0] <= here]
        if before:
            return before[-1][1]
        after = [mark for mark in marks if mark[0] in scope and mark[0] > here]
        if after:
            return after[0][1]
    return "neutral"


# ------------------------------------------------------------------------------------------------- old rules


def _tier2_patterns(facts: Facts) -> list[str]:
    if facts.tier2_patterns is not None:
        return list(facts.tier2_patterns)
    if facts.tier2 is not None:
        return [rf"\b{re.escape(skill)}\b" for skill in facts.tier2]
    return list(applicant.FORBIDDEN_SKILLS)


_TIER2_MESSAGES = {
    "letter": "'{0}' is Grundkenntnisse only",
    "answer": "unverified Tier-2 term '{0}'",
    "chat": "unverified Tier-2 term '{0}'",
    "paragraph": "'{0}' is Grundkenntnisse only and cannot be a proof",
    "cv": "'{0}' is Grundkenntnisse only: it belongs on the Grundkenntnisse line",
}


def _legacy(text: str, facts: Facts, kind: str, *, by_value: bool = False,
            decided: Iterable[tuple[int, int]] = ()) -> list[Finding]:
    """The rules that ran before the Evidence Core. ``by_value`` (with a ledger): "1200" equals "1.200".

    ``decided`` (with a ledger): spans the new rules judged in context, a basic-knowledge tool quoted from the ad
    or a language level the facts or the ad back. The old tier2 and German-level rules skip them.
    """
    found: list[Finding] = []
    lowered = text.casefold()
    ruled = _blank(text, decided)
    ruled_lowered = ruled.casefold()
    found += [Finding("block", "banned_phrase", phrase, f"banned phrase '{phrase}'")
              for phrase in BANNED_PHRASES if phrase in lowered]
    for pattern in _tier2_patterns(facts):
        if kind == "cv":
            lines = [line for line in ruled.splitlines() if not BASIC_WORDS.search(line)]
            match = next((m for line in lines if (m := re.search(pattern, line.casefold(), flags=re.IGNORECASE))), None)
        else:
            match = re.search(pattern, ruled_lowered, flags=re.IGNORECASE)
        if match:
            found.append(Finding("block", "tier2", match.group(0), _TIER2_MESSAGES[kind].format(match.group(0))))
    if kind in {"answer", "chat"}:
        found += _legacy_names(text, facts.vocabulary)
    if kind == "paragraph":
        level = facts.german_level or applicant.german_level()
        if level.casefold() not in applicant.HIGH_LEVELS and GERMAN_LEVEL_CLAIM.search(ruled):
            found.append(Finding("block", "language", "Deutsch", f"claims a German level above {level or 'the profile level'}"))
    elif kind != "cv":
        # An English level in the same sentence ("Deutsch B2, Englisch C1") is not a German claim.
        if applicant.german_capped() and GERMAN_LEVEL_CLAIM.search(re.sub(r"\bEnglisch\w*[^.,;]{0,40}", "", ruled)):
            found.append(Finding("block", "language", "Deutsch",
                                 f"claims a German level above {applicant.german_level() or 'the profile level'}"))
    if kind in {"letter", "answer", "chat"}:
        if by_value:
            english = _english(text)
            known = [item.value for item in numbers(facts.text, english=english, words=False)]
            known += [float(item) for item in LEGACY_NUMBER.findall(facts.text) if item.isdigit()]
            invented = sorted({item.shown for item in numbers(text, english=english, words=False)
                               if not any(same_value(item.value, value) for value in known)})
        else:
            invented = sorted(set(LEGACY_NUMBER.findall(text)) - set(LEGACY_NUMBER.findall(facts.text)))
        if invented:
            found.append(Finding("block", "number", ", ".join(invented), "number(s) not in the facts: " + ", ".join(invented)))
    return found


def _blank(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """The text with the given spans replaced by spaces (offsets stay the same)."""
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


# Words that make a sentence a claim about the applicant (Real Use Fixes 2). "we" and "our" are left out: in a view
# about the employer they mean the employer.
PERSON_WORDS = re.compile(r"\b(?:ich|mich|mir|mein\w*|i|me|my|myself|mine)\b", re.IGNORECASE)
# Words in front of a name that make it an employer or a role: "bei X", "als X", "at X", "as a X".
_ARTICLE = r"(?:\s+(?:der|die|dem|den|des|einer|einem|eines|the|an?))?"
TITLE_CONNECTORS = {"fuer", "for", "im", "in", "der", "des", "bereich", "of"}
NAME_MARKERS = re.compile(r"\b(?:bei|beim|als|at|as|for|f[uü]r|with|mit|using|via|in)" + _ARTICLE + r"\s*$", re.IGNORECASE)
EMPLOYMENT_MARKERS = re.compile(r"\b(?:bei|beim|als|at|as)" + _ARTICLE + r"\s*$", re.IGNORECASE)
# German words in front of a noun that make it a common noun, not a name ("die Klicks", "den Warenwert", "hohem").
GERMAN_DETERMINER = re.compile(
    r"\b(?:der|die|das|den|dem|des|ein|eine|einen|einem|einer|eines|kein\w*|alle\w*|viele\w*|jede\w*|diese\w*|"
    r"solche\w*|welche\w*|ihre\w*|seine\w*|unsere\w*|meine\w*|zwischen|pro|je|[a-zäöüß]+(?:e|en|er|es|em))\s*$")
CONJUNCTION = re.compile(r"(?:\b(?:und|oder|sowie|and|or)|,)\s*$", re.IGNORECASE)


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(mark, 0, start) for mark in (". ", "! ", "? ", "; ", ": ", "\n"))
    rights = [index for index in (text.find(mark, end) for mark in (". ", "! ", "? ", "; ", "\n")) if index >= 0]
    return text[left + 1 if left >= 0 else 0:min(rights) if rights else len(text)]


def _in_vocabulary(word: str, folded_vocabulary: str, vocabulary_words: set[str]) -> bool:
    """A word of the vocabulary, also in another form: "Klicks" for "Klick", "touchpoints" for "touchpoint"."""
    folded = word.casefold()
    if folded in folded_vocabulary:
        return True
    for ending in ("s", "es", "en", "n", "e", "er", "ern"):
        if folded.endswith(ending) and len(folded) - len(ending) >= 4 and folded[:-len(ending)] in vocabulary_words:
            return True
    return any(other.startswith(folded[:max(5, len(folded) - 3)]) and abs(len(other) - len(folded)) <= 3
               for other in vocabulary_words if len(folded) >= 6 and other[:3] == folded[:3])


def _legacy_names(text: str, vocabulary: str) -> list[Finding]:
    from .answerbank import question_language
    found = []
    suspicious = []
    for token in re.findall(r"(?u)\b[\w][\w.+#-]{2,}\b", text):
        for part in [piece for piece in token.split("-") if len(piece) >= 2] or [token]:
            letters = [character for character in part if character.isalpha()]
            looks_product = (
                any(character.isdigit() for character in part)
                or any(character.isupper() for character in part[1:])
                or (len(letters) >= 2 and all(character.isupper() for character in letters))
            )
            if looks_product and part.casefold() not in vocabulary.casefold():
                suspicious.append(part)
    if suspicious:
        names = ", ".join(sorted(set(suspicious)))
        found.append(Finding("block", "product", names, "product-like term(s) not in the facts: " + names))
    invented_names = []
    folded_vocabulary = vocabulary.casefold()
    vocabulary_words = set(re.findall(r"(?u)\w{3,}", folded_vocabulary))
    german = question_language(text) == "de"
    common_before = None  # in a list ("die Klicks und Warenwert") a word is what the word before it was
    for match in re.finditer(r"(?u)\b[A-ZÄÖÜ][\wÄÖÜäöüß-]{3,}\b", text):
        before = text[:match.start()]
        # The first word of the answer, of a sentence, of a line or of a list item is capitalised in any language.
        if not before.strip() or re.search(r"(?:[.!?:]|^|\n)\s*(?:[-*•–]\s*|\d+[.)]\s*)?[\"'„“(]*$", before):
            continue
        sentence = _sentence_around(text, match.start(), match.end())
        marked = bool(NAME_MARKERS.search(before[-24:]))
        # A sentence about the employer, the market or a method (an opinion question) claims nothing about the
        # applicant: a name there is no invented fact about the person. Numbers and products are still checked.
        if not PERSON_WORDS.search(sentence) and not EMPLOYMENT_MARKERS.search(before[-24:]):
            continue
        listed = common_before is not None and bool(CONJUNCTION.search(before[-8:]))
        if german and not marked and (GERMAN_DETERMINER.search(before[-30:]) or (listed and common_before)):
            common_before = True
            continue  # "die Klicks", "den hohen Warenwert": a German common noun
        common_before = False
        for part in [piece for piece in match.group(0).split("-") if len(piece) >= 4]:
            if not part[0].isupper() or _in_vocabulary(part, folded_vocabulary, vocabulary_words):
                continue
            if german and GERMAN_NOUN.search(part):
                continue  # German capitalises every noun: "Fähigkeiten", "Projekten" are not names
            invented_names.append(part)
    if invented_names:
        names = ", ".join(sorted(set(invented_names)))
        found.append(Finding("block", "name", names, "capitalised term(s) not in the check vocabulary: " + names))
    return found


# ------------------------------------------------------------------------------------------------- new rules


class _Checker:
    def __init__(self, text: str, facts: Facts, kind: str) -> None:
        self.original = clean(text)
        self.facts = facts
        self.kind = kind
        self.index = facts.index()
        self.english = _english(self.original)
        self.text = self._mask(self.original)
        self.sentences = _analyse(self.text, self.index)
        self.toks = [token for sentence in self.sentences for token in sentence.toks]
        self.claimed: list[tuple[int, int]] = []
        self.found: list[Finding] = []
        # Spans the new rules decided are fine: a basic-knowledge tool the text quotes from the ad, and a language
        # level that is the ad's requirement or within the facts. With a ledger the new rules decide these, the old
        # tier2 and German-level rules do not read them (owner's decision, 2026-11-29).
        self.decided: list[tuple[int, int]] = []
        # Degree words ("M.Sc.", "Bachelor", "Masterarbeit"): the degree rule judges them, the activity rule does not
        # read them as objects (Output quality review, 2026-12-11).
        self.degree_spans: list[tuple[int, int]] = []

    # -- helpers -----------------------------------------------------------------------------------------

    def _mask(self, text: str) -> str:
        """Allow-listed and fixed phrases are blanked out: no rule reads them."""
        folded = fold(text)
        chars = list(text)
        for phrase in [*self.index.allow, *FIXED_PHRASES]:
            for match in re.finditer(re.escape(phrase), folded):
                # Folding may lengthen the text (ä -> ae); map back by searching the same words in the original.
                for original in re.finditer(r"(?i)" + r"\W*".join(re.escape(word) for word in re.findall(r"\w+", phrase)), text):
                    chars[original.start():original.end()] = " " * (original.end() - original.start())
                break
        for match in re.finditer(r"(?i)\(\s*m\s*/\s*w\s*/\s*d\s*\)|\(\s*w\s*/\s*m\s*/\s*d\s*\)|\(\s*all genders\s*\)", text):
            chars[match.start():match.end()] = " " * (match.end() - match.start())
        return "".join(chars)

    def add(self, severity: str, rule: str, text: str, message: str, entry: str = "", span: tuple[int, int] | None = None) -> None:
        self.found.append(Finding(severity, rule, text, message, entry))
        if span:
            self.claimed.append(span)

    def claim(self, start: int, end: int) -> None:
        self.claimed.append((start, end))

    def taken(self, start: int, end: int) -> bool:
        return any(start < other_end and other_start < end for other_start, other_end in self.claimed)

    def context(self, start: int, end: int | None = None) -> str:
        return _context(self.sentences, start, self.kind, end)

    def sentence(self, start: int) -> _Sentence | None:
        return _sentence_at(self.sentences, start)

    def backing(self, phrase: list[str]) -> tuple[str, str]:
        """Best backing of a phrase (its stems): confirmed, unconfirmed, unclear, ad or none; and the ledger id."""
        if not phrase:
            return "confirmed", ""
        best, entry = "", ""
        order = {"confirmed": 0, "unconfirmed": 1, "unclear": 2}
        for source in self.index.sources:
            if contains_phrase(source.stems, phrase):
                if not best or order[source.backing] < order[best]:
                    best, entry = source.backing, source.entry
                if best == "confirmed":
                    return best, ""
        if best:
            return best, entry
        if contains_phrase(self.index.ad_stems, phrase):
            return "ad", ""
        return "none", ""

    # -- bridge sentences (Output quality, 2026-12-10) -------------------------------------------------------

    def bridges_of(self) -> dict[int, tuple[str, list[tuple[int, int]]]]:
        """Per sentence (by its start): its class ("experience", "bridge" or "other") and the character spans of
        the references to the person's own past inside it ("meine Erfahrung mit SQL", "wie bereits bei ...")."""
        if getattr(self, "_bridges", None) is None:
            self._bridges = {sentence.start: sentence_class(sentence) for sentence in self.sentences}
        return self._bridges

    def _bridge_free(self, start: int) -> bool:
        """In a bridge sentence and outside its references to the person's past: names of the ad (the employer, the
        position, its tools and numbers) are the ad's own there, not the person's experience."""
        if self.kind != "letter":
            return False
        sentence = self.sentence(start)
        if sentence is None:
            return False
        kind, references = self.bridges_of().get(sentence.start, ("other", []))
        return kind == "bridge" and not any(first <= start < last for first, last in references)

    def judge(self, rule: str, label: str, text: str, phrase: list[str], start: int, end: int, *,
              hint: str = "") -> None:
        """The common verdict for a name: backed, to confirm, from the ad, or not in the facts."""
        backing, entry = self.backing(phrase)
        self.claim(start, end)
        if backing == "confirmed":
            return
        if backing in {"unconfirmed", "unclear"}:
            why = "is not confirmed by the person yet" if backing == "unconfirmed" else "rests on an unclear entry (tier U)"
            self.add("confirm", rule, text, f"{label} '{text}' {why} ({entry})", entry)
            return
        if backing == "ad":
            if self.context(start) == "applicant" and not self._bridge_free(start):
                self.add("block", "ad_as_experience", text,
                         f"{label} '{text}' comes from the job ad, not from the applicant's experience")
            return
        self.add("block", rule, text, f"{label} '{text}' is not in the facts" + (f" ({hint})" if hint else ""))

    # -- rules -----------------------------------------------------------------------------------------------

    def forbidden(self) -> None:
        folded = fold(self.original)
        for phrase in self.index.forbidden:
            if fold(phrase) in folded:
                self.add("block", "forbidden", phrase, f"forbidden phrase '{phrase}' (answer bank)")

    def employers(self) -> None:
        for match in _LEGAL.finditer(self.text):
            words = list(re.finditer(r"\S+", match.group(1)))
            cut = 0
            for position, word in enumerate(words):
                part = word.group(0)
                if fold(part.rstrip(".,;:")) in LEADING_WORDS or part.endswith((".", ",", ";", ":")):
                    cut = position + 1
            if cut >= len(words):
                continue
            start = match.start(1) + words[cut].start()
            end = match.end(2)
            text = self.text[start:end].strip()
            phrase = stems(text)
            known = [name for name in self.index.employer_stems
                     if len(name) >= 2 and (phrase[-len(name):] == name or name[-len(phrase):] == phrase)]
            if known:
                self.claim(start, end)
                continue
            core = phrase[:-1]
            hint = next((" ".join(token.text for token in tokens(entry.get("employer", "")))
                         for entry in self.index.stations.values()
                         if entry.get("employer") and core and stems(entry["employer"])[:-1] == core), "")
            if self.backing(phrase)[0] == "ad":
                self.claim(start, end)
                before = fold(self.text[max(0, start - 14):start])
                sentence = self.sentence(start)
                applying = sentence is not None and re.search(
                    r"bewerb|interesse|stelle|position|ausschreibung|anzeige|ihnen|ihr\w*\b|einbringen|unterstuetz|beitragen",
                    fold(sentence.text))
                if re.search(r"\b(?:bei|fuer|at)\s+(?:der|die|dem|den)?\s*$", before) and not applying \
                        and self.context(start, end) == "applicant" and not self._bridge_free(start):
                    self.add("block", "ad_as_experience", text,
                             f"employer '{text}' comes from the job ad: the applicant never worked there")
                continue
            self.judge("employer", "employer", text, phrase, start, end,
                       hint=f"the CV data has {hint}" if hint else "")
        work = re.compile(r"gearbeitet|arbeite\w*|t[äa]tig|angestellt|besch[äa]ftigt|praktikum|werkstudent\w*|"
                          r"station|erfahrung\w*|gesammelt|war ich|mitarbeit\w*|worked|employed", re.IGNORECASE)
        for match in re.finditer(r"\b(?:bei|für|at)[ \t]+([A-ZÄÖÜ][\wÄÖÜäöüß&-]+(?:[ \t]+[A-ZÄÖÜ][\wÄÖÜäöüß&-]+){0,2})",
                                 self.text):
            start, end = match.start(1), match.end(1)
            if self.taken(start, end):
                continue
            words = match.group(1).split()
            first = fold(words[0])
            if first in LEADING_WORDS or GERMAN_NOUN.search(words[0]) or first in COMMON_NOUNS:
                continue
            # A known employer followed by the next noun of the sentence ("bei Kelvana Medizintechnik Preise ...")
            # is that employer; the noun is no part of its name (Letters, 2026-12-11).
            phrase = stems(match.group(1))
            if any(len(name) >= 1 and len(name) < len(phrase) and phrase[:len(name)] == name
                   for name in self.index.employer_stems):
                continue
            sentence = self.sentence(start)
            if sentence is None or not work.search(sentence.text):
                continue
            self.judge("employer", "employer", match.group(1), stems(match.group(1)), start, end)

    def schools(self) -> None:
        for sentence in self.sentences:
            toks = sentence.toks
            position = 0
            while position < len(toks):
                token = toks[position]
                compound = token.folded not in GENERIC_SCHOOLS and any(
                    token.folded.find(part) > 0 for part in SCHOOL_PARTS)
                keyword = token.folded in SCHOOL_PARTS or token.folded in SCHOOL_TOKENS or token.folded in GENERIC_SCHOOLS
                if not (compound or keyword) or self.taken(token.start, token.end):
                    position += 1
                    continue
                first = last = position

                def joined(left: int, right: int) -> bool:
                    """No comma, semicolon, colon, bracket or line break between two neighbouring tokens."""
                    return not re.search(r"[,;:()\n]", self.text[toks[left].end:toks[right].start])

                if keyword:
                    while first > 0 and toks[first - 1].text[:1].isupper() and toks[first - 1].folded not in LEADING_WORDS \
                            and first - 1 > 0 and joined(first - 1, first):
                        first -= 1
                    while last + 1 < len(toks) and (toks[last + 1].text[:1].isupper() or toks[last + 1].folded in {"of", "zu", "fuer"}) \
                            and toks[last + 1].folded not in LEADING_WORDS - {"zu", "fuer"} and last - position < 4 \
                            and joined(last, last + 1):
                        last += 1
                    while last > position and toks[last].folded in {"of", "zu", "fuer"}:
                        last -= 1
                if first == last and keyword:
                    position += 1
                    continue  # "an der Universität" names no school
                start, end = toks[first].start, toks[last].end
                if self.context(start) == "ad" and contains_phrase(self.index.ad_stems, [t.stem for t in toks[first:last + 1]]):
                    self.claim(start, end)
                elif any(toks[place_start].start == start and toks[place_end - 1].end == end
                         for place_start, place_end, _ in self.index.places(toks)):
                    # A station's school or employer as letters write it ("TU Musterstadt" for "Technische
                    # Universität Musterstadt", "Technologiepark der Universität ..."; Output quality review 2026-12-11).
                    self.claim(start, end)
                else:
                    self.judge("school", "school", self.text[start:end], [t.stem for t in toks[first:last + 1]], start, end)
                position = last + 1

    def degrees(self) -> None:
        patterns = (
            ("master", r"\b(?:m\.\s?sc\.?|msc|m\.\s?a\.|m\.\s?eng\.?|mba|master(?:s|studium|studiums|studiengang|studiengangs|"
                       r"abschluss|abschlusses|arbeit|of science|of arts|'s degree)?|diplom\w*)(?![\w-])"),
            ("bachelor", r"\b(?:b\.\s?sc\.?|bsc|b\.\s?a\.|b\.\s?eng\.?|bachelor(?:s|studium|studiums|studiengang|"
                         r"studiengangs|abschluss|abschlusses|arbeit|of science|of arts|'s degree)?)(?![\w-])"),
            ("doctorate", r"\b(?:promotion|promoviert\w*|doktor(?:arbeit|grad|and\w*)?|ph\.?\s?d\.?)(?![\w-])"),
            ("high_school", r"\b(?:abitur|allgemeine hochschulreife|fachabitur|fachhochschulreife)(?![\w-])"),
            ("", r"\b(?:studium|studiums|studiengang|studiengangs|studierte|studiere|studiert)\b|\b\w{4,}studium\b"),
        )
        levels = {entry["level"] for entry in self.index.stations.values() if entry.get("section") == "education"}
        for level, pattern in patterns:
            for match in re.finditer(pattern, self.text, flags=re.IGNORECASE):
                start, end = match.start(), match.end()
                self.degree_spans.append((start, end))
                if self.taken(start, end) or self.context(start) != "applicant":
                    continue
                if level == "master" and re.search(r"scrum\s*$", self.text[max(0, start - 8):start], re.IGNORECASE):
                    continue
                field_text = self._degree_field(match)
                label = self.text[start:end] + (f" {field_text}" if field_text else "")
                self.claim(start, end)
                if level and level not in levels:
                    self.add("block", "degree", label, f"degree '{label}' is not in the facts")
                    continue
                if not field_text:
                    continue
                wanted = stems(field_text)
                entries = [entry for entry in self.index.stations.values() if entry.get("section") == "education"
                           and (not level or entry["level"] == level)]
                fields = [stems(" ".join(filter(None, (entry.get("field", ""), entry.get("field_en", ""),
                                                        entry.get("degree", ""))))) for entry in entries]
                if not any(all(any(_similar(word, other) for other in candidate) for word in wanted) for candidate in fields):
                    backing, entry_id = self.backing(stems(label))
                    if backing == "confirmed":
                        continue
                    if backing in {"unconfirmed", "unclear"}:
                        self.add("confirm", "degree", label, f"degree '{label}' is not confirmed by the person yet ({entry_id})", entry_id)
                    else:
                        self.add("block", "degree", label, f"degree '{label}' is not in the facts")

    def _degree_field(self, match: re.Match) -> str:
        word = match.group(0)
        if re.fullmatch(r"\w{4,}studium", word, flags=re.IGNORECASE) and not re.match(r"(?i)master|bachelor", word):
            return word[:-len("studium")]
        rest = self.text[match.end():match.end() + 80]
        found = re.match(r"\s*(?:(?:in|der|des|im fach|im studiengang|of science in|of arts in|in the field of|ich)\s+)?"
                         r"((?:[A-ZÄÖÜ][\wÄÖÜäöüß-]+)(?:\s+(?:und\s+)?[A-ZÄÖÜ][\wÄÖÜäöüß-]+){0,2})", rest)
        if not found:
            return ""
        value = found.group(1)
        parts = []
        for part in value.split():
            if fold(part).strip(".,") in NOT_FIELDS:
                break  # "M.Sc. Data Science und Erfahrung in Statistik": the field ends before "Erfahrung"
            if fold(part) not in LEADING_WORDS and not any(school in fold(part) for school in SCHOOL_PARTS):
                parts.append(part)
        return " ".join(parts)

    def titles(self) -> None:
        heads = {stem(word) for word in TITLE_HEADS}
        known = {word for title in self.index.title_stems for word in title} | set(self.index.ad_title_stems)
        candidates: list[tuple[int, int]] = []
        for match in re.finditer(r"\b(?:als|as(?: an?)?)\s+", self.text, flags=re.IGNORECASE):
            start = match.end()
            toks = [token for token in self.toks if token.start >= start][:6]
            taken: list[Token] = []
            for index, token in enumerate(toks):
                word = _title_stems(token.text)
                if not word:
                    break
                # A line break or the end of a sentence ends a title ("als Multiplikatoren.\nMitgründerin ..." is
                # no title of two lines; Letters, 2026-12-11).
                gap = self.text[(taken[-1].end if taken else start):token.start]
                if "\n" in gap or re.search(r"[.!?;:]", gap):
                    break
                if token.text[:1].isupper() or word[0] in heads or word[0] in known or token.folded in SENIORITY:
                    if token.folded in LEADING_WORDS and taken:
                        break
                    taken.append(token)
                    continue
                # "als wissenschaftliche Mitarbeiterin", "als examinierte Pflegekraft": an adjective before the role
                if not taken and _ROLE_ADJECTIVE.fullmatch(token.folded) and token.folded not in STOPWORDS \
                        and index + 1 < len(toks) and toks[index + 1].text[:1].isupper():
                    taken.append(token)
                    continue
                break
            if taken:
                candidates.append((taken[0].start, taken[-1].end))
        heads_en = re.compile(r"\b(?:[A-Z][\w-]+[ \t]+){0,3}(?:" + "|".join(word.capitalize() for word in ENGLISH_TITLE_HEADS)
                              + r")s?\b")
        for match in heads_en.finditer(self.text):
            if self.context(match.start()) != "applicant":
                continue
            words = match.group(0).split()
            while len(words) > 1 and (fold(words[0]) in LEADING_WORDS | STOPWORDS | AD_WORDS
                                      or (GERMAN_NOUN.search(words[0]) and fold(words[0]) not in SENIORITY)):
                words.pop(0)
            begin = match.end() - len(" ".join(words))
            candidates.append((begin, match.end()))
        role_spans: list[tuple[int, int]] = []
        if self.kind in {"letter", "paragraph"} and self.facts.uses_ledger:
            from . import claims
            for sentence in self.sentences:
                for role in claims.roles(sentence.toks):
                    role_spans.append((sentence.toks[role.first].start, sentence.toks[role.last - 1].end))
        for start, end in sorted(set(candidates)):
            if self.taken(start, end):
                continue
            if any(begin <= start and end <= finish for begin, finish in role_spans):
                # "als Leiterin des Forschungsteams": a role that claims a lead; the activity rule checks it against
                # the facts that state a lead (Output quality review, 2026-12-11).
                self.decided.append((start, end))
                continue
            text = self.text[start:end]
            words = _title_stems(text)
            if not any(word in heads or word in SENIORITY or any(_similar(word, head) for head in heads) for word in words):
                continue
            sentence = self.sentence(start)
            # Only the clause of the title counts: "Ich bewerbe mich als ..., nachdem ich als Teamleiterin ..." names a
            # job held in its second clause.
            before = re.split(r"[,;:]", fold(self.text[sentence.start if sentence else 0:start]))[-1]
            if _APPLYING.search(before) and not _WORKED.search(before):
                # The job applied for, named as the target ("ich bewerbe mich als Customer Service Mitarbeiter", "die
                # Stelle als ..."): no claim about the person's past (Letters, 2026-12-11).
                self.claim(start, end)
                self.decided.append((start, end))
                continue
            if all(word in _GENERIC_ROLE_STEMS for word in words) and sentence is not None and sentence.stations:
                # A generic role noun with the person's real station ("Als Mitarbeiterin in Vertrieb und Kundenbetreuung
                # bei der X"): no invented title; the station's own words are checked as usual.
                self.claim(start, end)
                continue
            context = self.context(start)
            in_cv = any(all(word in title or any(_same_title_word(word, other) for other in title) for word in words)
                        for title in self.index.title_stems)
            self.claim(start, end)
            if in_cv:
                continue
            in_ad = bool(self.index.ad_title_stems) and all(
                word in self.index.ad_title_stems or any(_similar(word, other) for other in self.index.ad_title_stems)
                for word in words)
            if (in_ad or contains_phrase(self.index.ad_stems, words)) and context != "applicant":
                # The ad's own job title ("die Stelle als SAP FI/CO Berater"): a basic-knowledge tool in it is the
                # ad's word, not a claim, so the old rules do not read it either (Output quality, 2026-12-10).
                self.decided.append((start, end))
                continue
            backing, entry = self.backing(words)
            if backing == "confirmed":
                continue
            if backing in {"unconfirmed", "unclear"}:
                self.add("confirm", "title", text, f"job title '{text}' is not confirmed by the person yet ({entry})", entry)
            elif in_ad or backing == "ad":
                if not self._bridge_free(start):
                    self.add("block", "ad_as_experience", text,
                             f"job title '{text}' comes from the job ad, not from the applicant's CV")
                else:
                    self.decided.append((start, end))
            else:
                self.add("block", "title", text, f"job title '{text}' is not in the facts")

    def certificates(self) -> None:
        folded = [token.folded for token in self.toks]
        for name in CERT_NAMES:
            parts = name.split()
            for position in range(len(folded) - len(parts) + 1):
                if folded[position:position + len(parts)] == parts:
                    start, end = self.toks[position].start, self.toks[position + len(parts) - 1].end
                    if self.taken(start, end):
                        continue
                    phrase = [token.stem for token in self.toks[position:position + len(parts)]]
                    # A level written next to a language certificate is part of its name ("Goethe-Zertifikat C1").
                    following = self.toks[position + len(parts)] if position + len(parts) < len(self.toks) else None
                    if following is not None and following.folded in {"a1", "a2", "b1", "b2", "c1", "c2"}:
                        phrase.append(following.stem)
                        end = following.end
                    self.judge("certificate", "certificate", self.text[start:end], phrase, start, end)
        for match in CERT_WORDS.finditer(self.text):
            start, end = match.start(), match.end()
            if self.taken(start, end) or self.context(start) != "applicant":
                continue
            after = [token for token in self.toks if token.start >= end][:5]
            name_tokens = []
            for token in after:
                if self.taken(token.start, token.end):
                    break
                if token.folded in LEADING_WORDS or token.folded in {"als", "fuer", "in", "im"}:
                    if name_tokens:
                        break
                    continue
                if token.text[:1].isupper() or any(c.isdigit() for c in token.text):
                    name_tokens.append(token)
                    continue
                break
            if not name_tokens:
                continue
            phrase = [token.stem for token in name_tokens]
            last = name_tokens[-1].end
            self.judge("certificate", "certificate", self.text[start:last], phrase, start, last)

    def languages(self) -> None:
        mentions: list[tuple[int, str]] = []
        for position, token in enumerate(self.toks):
            name = _language_of(token)
            if name:
                mentions.append((position, name))
        if not mentions:
            return
        clause = self._clauses()
        levels: list[tuple[int, int, str]] = []
        for position, token in enumerate(self.toks):
            if token.folded in {"a1", "a2", "b1", "b2", "c1", "c2"}:
                levels.append((position, RANK[token.folded.upper()], token.text))
                continue
            word = next((rank for word, rank in LEVEL_WORDS if token.folded.startswith(word)), None)
            if word is None and _language_of(token) and "muttersprach" in token.folded:
                word = 7
            if word is not None:
                levels.append((position, word, token.text))
            elif token.folded in {"gut", "gute", "guten", "gutes", "guter"}:
                previous = self.toks[position - 1].folded if position else ""
                levels.append((position, 5 if previous == "sehr" else 4,
                               f"sehr {token.text}" if previous == "sehr" else token.text))
        assigned: dict[int, list[tuple[int, str, int]]] = {}
        far: list[tuple[int, int, str, tuple[int, str]]] = []  # strong level words far from the one language
        for position, rank, text in levels:
            sentence = self.sentence(self.toks[position].start)
            same = [m for m in mentions if sentence and sentence.start <= self.toks[m[0]].start < sentence.end]
            if not same:
                continue
            local = [m for m in same if clause[m[0]] == clause[position]] or same
            before = [m for m in local if m[0] <= position]
            after = [m for m in local if m[0] > position]
            choice = None
            # "an Deutsch auf C1-Niveau: Deutsch spreche ich": a colon ends the level's phrase; the language
            # before it on the same side wins over the one right after the colon.
            colon_between = bool(after) and ":" in self.text[self.toks[position].end:self.toks[after[0][0]].start]
            same_side = bool(before) and ":" not in self.text[self.toks[before[-1][0]].end:self.toks[position].start]
            if colon_between and same_side:
                after = []
            if after and (after[0][0] - position <= 2 or not before):
                choice = after[0]
            elif before:
                choice = before[-1]
            if choice is None or abs(choice[0] - position) > 8:
                # "Deutsch spreche ich auf B2-Niveau, in Fachgesprächen inzwischen nahezu verhandlungssicher": a
                # word that only describes languages, in a sentence with one language, most likely means it.
                if self.toks[position].folded.startswith(STRONG_LEVEL_WORDS) and len({m[1] for m in same}) == 1:
                    far.append((position, rank, text, same[0]))
                continue
            if text.casefold().startswith(("gut", "sehr")) and abs(choice[0] - position) > 3:
                continue  # "gut" far from the language is ordinary praise, not a level
            assigned.setdefault(choice[0], []).append((rank, text, position))
            # "Deutsch und Englisch spreche ich fließend": the level covers both languages.
            for other_position, _ in same:
                if other_position < choice[0] and other_position not in assigned and choice[0] - other_position <= 3 and \
                        all(self.toks[i].folded in {"und", "sowie", "oder"} for i in range(other_position + 1, choice[0])):
                    assigned.setdefault(other_position, []).append((rank, text, position))
        allowed, refused = set(), set()
        for position, claims in assigned.items():
            name = _language_of(self.toks[position])
            known = self.index.languages.get(name)
            if self.context(self.toks[position].start) == "ad" and fold(name) in fold(self.index.ad_text):
                allowed.update(level for _, _, level in claims)
                continue  # the ad asks for a level; the text speaks about the ad
            for rank, text, level in claims:
                if known is None:
                    refused.add(level)
                    self.add("block", "language", f"{name} {text}", f"{name} is not in the facts (no level in the profile or CV data)")
                elif rank > known:
                    refused.add(level)
                    self.add("block", "language", f"{name} {text}",
                             f"{name} '{text}' is above the level in the facts ({RANK_NAME[known]})")
                else:
                    allowed.add(level)
        self.decided += [(self.toks[level].start, self.toks[level].end) for level in sorted(allowed - refused)]
        for position, rank, text, (_, name) in far:
            known = self.index.languages.get(name)
            if known is not None and rank > known and self.context(self.toks[position].start) != "ad":
                self.add("confirm", "language", f"{name} {text}",
                         f"'{text}' stands far from '{name}' but may claim a level above the facts ({RANK_NAME[known]})")
        speaking = re.compile(r"spreche|beherrsche|sprachkenntnis|kenntnisse|\bspeak|fluent", re.IGNORECASE)
        for position, name in mentions:
            if name in self.index.languages or position in assigned:
                continue
            sentence = self.sentence(self.toks[position].start)
            if sentence and self.context(self.toks[position].start) == "applicant" and speaking.search(sentence.text):
                self.add("block", "language", name, f"{name} is not in the facts (no level in the profile or CV data)")

    def _clauses(self) -> list[int]:
        """Clause number of every token: commas, semicolons and brackets separate clauses ("Deutsch: B2" is one)."""
        numbers_of = []
        for sentence in self.sentences:
            for token in sentence.toks:
                numbers_of.append(len(re.findall(r"[,;()]", self.text[sentence.start:token.start])) + sentence.start * 1000)
        return numbers_of

    def tools(self) -> None:
        folded = [token.folded for token in self.toks]
        basic_parts = [tuple(token.folded for token in tokens(name)) for name in self.index.basic.values()]
        for parts, name in self.index.catalogue:
            size = len(parts)
            for position in range(len(folded) - size + 1):
                if tuple(folded[position:position + size]) != parts:
                    continue
                start, end = self.toks[position].start, self.toks[position + size - 1].end
                if self.taken(start, end):
                    continue
                written = self.original[start:end]
                if name in CASE_SENSITIVE_TOOLS and written != CASE_SENSITIVE_TOOLS[name]:
                    continue
                if name == "r" and not re.search(r"(?:\b(?:in|mit|und|sowie)\s+R\b|\bR\s*(?:,|und|sowie|\)|-)|R-Skript|R-Paket)",
                                                 self.original[max(0, start - 8):end + 9]):
                    continue
                self.claim(start, end)
                # "SAP S/4HANA" is as basic as "SAP": a name that contains a T2 tool is T2.
                inner = any(len(other) < size and contains_phrase(list(parts), list(other)) for other in basic_parts)
                self._tool(tool_key(name), written, start, basic=inner)

    def _tool(self, key: str, written: str, start: int, *, basic: bool = False) -> None:
        context = self.context(start)
        if key in self.index.basic or basic:
            sentence = self.sentence(start)
            line = sentence.text if sentence else ""
            if self.kind == "cv" and BASIC_WORDS.search(line):
                return
            if (context == "ad" or self._bridge_free(start)) and contains_phrase(self.index.ad_stems, stems(written)):
                self.decided.append((start, start + len(written)))
                return  # the ad asks for it (or a bridge names it as a task of the job); the text does not claim it
            self.add("block", "tier2", written, f"'{written}' is basic knowledge only (T2), never applied experience")
            return
        item = self.index.applied.get(key)
        if item:
            if "confirmed" in item["backings"]:
                return
            entry = ", ".join(sorted(item["entries"]))
            if "unconfirmed" in item["backings"]:
                self.add("confirm", "tool", written, f"tool '{written}' rests only on entries the person has not confirmed ({entry})", entry)
            else:
                self.add("confirm", "tool", written, f"tool '{written}' rests on an unclear entry (tier U, {entry})", entry)
            return
        if contains_phrase(self.index.ad_stems, stems(written)):
            if context == "applicant" and not self._bridge_free(start):
                self.add("block", "ad_as_experience", written, f"tool '{written}' comes from the job ad, not from the applicant's experience")
            return
        self.add("block", "tool", written, f"tool '{written}' is not in the facts")

    def products(self) -> None:
        for token in self.toks:
            word = token.text
            if self.taken(token.start, token.end) or token.folded in COMMON_ABBREVIATIONS:
                continue
            letters = [c for c in word if c.isalpha()]
            looks = (any(c.isdigit() for c in word) and letters) or any(c.isupper() for c in word[1:]) or (
                len(letters) >= 2 and all(c.isupper() for c in letters))
            if not looks:
                continue
            if token.folded in self.index.source_folded:
                backing, entry = self.backing([token.stem])
                if backing in {"unconfirmed", "unclear"}:
                    self.add("confirm", "name", word, f"name '{word}' is not confirmed by the person yet ({entry})", entry)
                continue
            if token.folded in self.index.ad_folded:
                if self.context(token.start) == "applicant" and not self._bridge_free(token.start):
                    self.add("block", "ad_as_experience", word, f"name '{word}' comes from the job ad, not from the applicant's experience")
                continue
            self.add("block", "name", word, f"name '{word}' is not in the facts")

    def dates(self) -> None:
        for match in _DATE.finditer(self.text):
            start, end = match.start(), match.end()
            if self.taken(start, end):
                continue
            year, month, day = _date_parts(match)
            shown = match.group(0)
            self.claim(start, end)
            before = fold(self.text[max(0, start - 14):start])
            prefix = "start" if re.search(r"(?:seit|ab|von|vom|since|from)\s*(?:dem\s+|der\s+)?$", before) else (
                "end" if re.search(r"(?:bis|until|to)\s*(?:zum\s+|ende\s+)?$", before) else "")
            if re.search(r"[–-]\s*$", self.text[max(0, start - 3):start]):
                prefix = "end"
            if re.match(r"\s*(?:[–-]|bis\b)", self.text[end:end + 5]):
                prefix = "start" if not prefix else prefix
            sentence = self.sentence(start)
            named = sentence.stations if sentence else set()
            spans = [(station_id, self.index.stations[station_id]["span"]) for station_id in named
                     if self.index.stations[station_id].get("span")]
            ok = False
            if day:
                ok = any((y, m, d) == (year, month, day) for y, m, d, backing, _ in self.index.dates if backing == "confirmed")
                ok = ok or (self.context(start) != "applicant" and self._ad_date(year, month, day))
            elif spans:
                ok = any(_fits(span, year, month, prefix) for _, span in spans)
                # A CV line is the person's own CV data: a period inside its station (a project from 03/2025 to
                # 04/2025 in a job since 11/2024) is no claim about the length of the job. Letters stay strict.
                ok = ok or (self.kind == "cv" and bool(prefix) and any(_fits(span, year, month, "") for _, span in spans))
                # A year a confirmed fact of the named station states itself ("... gegründet (2021–2023)" at a station
                # of 03/2022 – 09/2023; Letters, 2026-12-11): the fact is the person's own word for it.
                ok = ok or any(y == year and (not month or not m or m == month) and backing == "confirmed"
                               and station in named for y, m, _, backing, station in self.index.dates)
            else:
                every = [entry["span"] for entry in self.index.stations.values() if entry.get("span")]
                ok = any(_fits(span, year, month, prefix) for span in every)
                ok = ok or any(y == year and (not month or not m or m == month) for y, m, _, backing, _ in self.index.dates
                               if backing == "confirmed")
                ok = ok or (self.context(start) != "applicant" and self._ad_date(year, month, 0))
            if not ok and month:
                pool = named or set(self.index.stations)
                ok = any((year, month) in self.index.stations[sid].get("label_months", ()) for sid in pool
                         if sid in self.index.stations)
            if ok:
                continue
            where = ""
            if spans:
                station = self.index.stations[spans[0][0]]
                (y1, m1), (y2, m2) = spans[0][1]
                label = station.get("employer") or station.get("school") or spans[0][0]
                until = "heute" if station.get("current") else f"{m2:02d}/{y2}"
                where = f": {label} is {m1:02d}/{y1} – {until}"
            self.add("block", "date", shown, f"date '{shown}' is not in the facts{where}")

    def _ad_date(self, year: int, month: int, day: int) -> bool:
        for match in _DATE.finditer(clean(self.index.ad_text)):
            y, m, d = _date_parts(match)
            if y == year and (not month or not m or m == month) and (not day or not d or d == day):
                return True
        return False

    def numbers(self) -> None:
        written = numbers(self.text, english=self.english)
        # A number right after a known tool's name that ends the item ("NVivo 12, MAXQDA 11", "SmartPLS 3.") is the
        # tool's version, no figure about the person. "mit SQL 40 Abfragen" stays a figure: a word follows.
        names = {fold(str(item["name"])) for item in self.index.applied.values()} | {fold(str(item)) for item in self.index.basic.values()}
        names |= {fold(str(item)) for item in (self.facts.cv or {}).get("skills") or []} | {fold(name) for name in TOOLS}
        names |= {fold(name) for name in self.facts.tools}
        names |= {match.group(1) for match in (re.match(r"^(.*\S)\s+\d+(?:[.,]\d+)?$", name) for name in names) if match}
        names = {name for name in names if len(name) >= 2}
        for number in written:
            if self.taken(number.start, number.end):
                continue
            before = fold(self.text[max(0, number.start - 40):number.start]).rstrip()
            after = self.text[number.end:number.end + 8]
            if not number.unit and re.match(r"\s*(?:[,;.)/]|$|\n|und\b|sowie\b|and\b)", after) and any(
                    before.endswith(name) and not before[:-len(name)][-1:].isalnum() for name in names):
                continue
            self.claim(number.start, number.end)
            self._number(number)

    def _number(self, number: Number) -> None:
        sentence = self.sentence(number.start)
        toks = sentence.toks if sentence else self.toks
        percent = number.unit == "%"
        # The sentence's own language: an English CV still has German names and headings ("Beispieluniversität",
        # "Berufserfahrung"), which make the whole text read as German.
        english = self.english or bool(sentence and _english(sentence.text) and sum(
            token.folded in _ENGLISH_WORDS for token in tokens(clean(sentence.text))) >= 3)
        right, left = _number_context(toks, number.start, number.end, percent=percent, english=english)
        named = sentence.stations if sentence else set()
        shown = number.shown
        context = self.context(number.start)
        candidates = [fact for fact in self.index.numbers if same_value(fact.value, number.value)
                      and (fact.unit == number.unit or {fact.unit, number.unit} == {"", "€"})]
        if context == "ad" and self._in_ad(number, right, left):
            return
        matching = []
        close = [token for token in toks if token.end <= number.start][-3:]
        for fact in candidates:
            if fact.context == GRADE_WORDS and any(token.stem in GRADE_WORDS for token in close):
                # "an der TU Musterstadt (Note 1,5) behandelt meine Masterarbeit ...": the grade stands right after its
                # word, whatever follows (Output quality review, 2026-12-11). It is the grade of the degree the
                # sentence names, if it names one.
                fits = self._grade_of(fact, sentence, named)
            elif not fact.context:
                fits = True
            elif percent:
                fits = any(_similar(word, other) for word in right | left for other in fact.context)
            elif right:
                fits = any(_similar(word, other) for word in right for other in fact.context)
            elif left:
                fits = any(_similar(word, other) for word in left for other in fact.context)
            else:
                fits = True  # a bare number: nothing says it belongs elsewhere
            station = self.index.stations.get(fact.station, {})
            if fits and named and fact.station and fact.station not in named and station.get("section") == "work" \
                    and any(self.index.stations[other].get("section") == "work" for other in named):
                fits = False  # the sentence names another station than the one the number belongs to
            if fits:
                matching.append(fact)
        if matching:
            if any(fact.provenance == "cannot-confirm" for fact in matching):
                fact = next(fact for fact in matching if fact.provenance == "cannot-confirm")
                self.add("block", "cannot_confirm", shown, f"'{shown}' cannot be confirmed ({fact.entry}: {fact.label}) and is never printed", fact.entry)
                return
            estimate = [fact for fact in matching if fact.provenance == "estimate"]
            if estimate and not self._estimate_words(number):
                fact = estimate[0]
                self.add("block", "estimate", shown,
                         f"'{shown}' is an estimate ({fact.entry}): write it as an estimate (rund, etwa, circa)", fact.entry)
                return
            if all(fact.backing != "confirmed" for fact in matching):
                fact = matching[0]
                why = "is not confirmed by the person yet" if fact.backing == "unconfirmed" else "rests on an unclear entry (tier U)"
                self.add("confirm", "number", shown, f"'{shown}' {why} ({fact.entry}: {fact.label})", fact.entry)
            return
        if self._duration(number, toks, named):
            return
        if self._in_ad(number, right, left):
            if context == "applicant":
                self.add("block", "ad_as_experience", shown, f"number '{shown}' comes from the job ad, not from the applicant's facts")
            return
        if candidates:
            fact = candidates[0]
            phrase = self._phrase(number, toks)
            owner = f"{fact.entry} ({fact.label})" if fact.entry else f"'{fact.label}'"
            if english and any(not named or not item.station or item.station in named for item in candidates):
                # The ledger is German: an English text cannot be matched word by word, so the person decides.
                self.add("confirm", "number_context", phrase,
                         f"check that '{shown}' in '{phrase}' is the fact of {owner}", fact.entry)
                return
            self.add("block", "number_context", phrase, f"'{shown}' belongs to {owner}, not to '{phrase}'", fact.entry)
            return
        self.add("block", "number", shown, f"number '{shown}' is not in the facts")

    def _grade_of(self, fact: _FactNumber, sentence: "_Sentence | None", named: set[str]) -> bool:
        """A grade fits the degree the sentence names: by school, else by level (Master, Bachelor)."""
        station = self.index.stations.get(fact.station, {})
        schools = {item for item in named if self.index.stations.get(item, {}).get("section") == "education"}
        if schools and fact.station not in schools:
            return False
        text = fold(sentence.text) if sentence else ""
        levels = {level for level, pattern in (("master", r"\b(?:master\w*|m\.\s?sc|msc|m\.\s?a\.)"),
                                                ("bachelor", r"\b(?:bachelor\w*|b\.\s?sc|bsc|b\.\s?a\.)"))
                  if re.search(pattern, text)}
        return not (levels and station.get("level") and station["level"] not in levels)

    def _phrase(self, number: Number, toks: list[Token]) -> str:
        before = [token for token in toks if token.end <= number.start][-2:]
        after = [token for token in toks if token.start >= number.end][:1]
        start = before[0].start if before else number.start
        end = after[-1].end if after else number.end
        return " ".join(self.text[start:end].split())

    def _in_ad(self, number: Number, right: set[str] | None = None, left: set[str] | None = None) -> bool:
        """The ad states this number about the same thing ("3 Standorte" does not make "3 Jahre" the ad's)."""
        mine = (right or set()) | (left or set())
        for value, unit, context in self.index.ad_numbers(self.english):
            if not same_value(value, number.value) or unit != number.unit:
                continue
            if not mine or not context or any(_similar(word, other) for word in mine for other in context):
                return True
        return False

    def _estimate_words(self, number: Number) -> bool:
        before = [token.folded for token in self.toks if token.end <= number.start][-3:]
        return any(word in ESTIMATE_WORDS for word in before) or "~" in self.text[max(0, number.start - 2):number.start]

    def _duration(self, number: Number, toks: list[Token], named: set[str]) -> bool:
        """"sechs Jahre" and "über 6 Jahre Berufserfahrung" are checked against the stations' own dates."""
        after = [token for token in toks if token.start >= number.end][:2]
        unit = next((token.folded for token in after if token.folded.startswith(("jahr", "monat", "year", "month"))), "")
        if not unit:
            return False
        before = [token.folded for token in toks if token.end <= number.start][-2:]
        months_per = 1 if unit.startswith(("monat", "month")) else 12
        spans = [self.index.stations[station]["span"] for station in named if self.index.stations[station].get("span")]
        work = [entry["span"] for entry in self.index.stations.values() if entry.get("section") == "work" and entry.get("span")]
        values = [_months(span) / months_per for span in (spans or work)]
        if not spans and work:
            values.append(_merged_months(work) / months_per)
        value = number.value
        for duration in values:
            if any(word in LOWER_BOUND for word in before):
                if duration >= value:
                    return True
            elif any(word in UPPER_BOUND for word in before):
                if value - 0.5 <= duration <= value:
                    return True
            elif any(word in ESTIMATE_WORDS for word in before):
                if abs(duration - value) <= 0.5:
                    return True
            elif int(duration) == value or round(duration) == value:
                return True
        return False

    def overlap(self) -> None:
        """A sentence that retells an unconfirmed or unclear entry goes to the person, even without a number."""
        confirmed = {word for source in self.index.sources if source.backing == "confirmed" for word in source.stems}
        pending = []
        for source in self.index.sources:
            if source.backing == "confirmed" or not source.entry:
                continue
            nouns = {token.stem for position, token in enumerate(tokens(clean(source.text)))
                     if _is_noun(token, position) and len(token.stem) >= 5 and token.stem not in confirmed}
            if len(nouns) >= 2:
                pending.append((source, nouns))
        for sentence in self.sentences:
            if self.kind not in {"cv", "paragraph"} and self.context(sentence.start) == "ad" and not sentence.applicant:
                continue
            nouns = {token.stem for position, token in enumerate(sentence.toks)
                     if _is_noun(token, position) and len(token.stem) >= 5}
            for source, distinctive in pending:
                shared = {word for word in nouns if any(word == other or (min(len(word), len(other)) >= 6 and (
                    word in other or other in word)) for other in distinctive)}
                if len(shared) >= 2:
                    why = "is not confirmed by the person yet" if source.backing == "unconfirmed" else "rests on an unclear entry (tier U)"
                    excerpt = " ".join(sentence.text.split())[:80]
                    self.add("confirm", "unconfirmed" if source.backing == "unconfirmed" else "unclear", excerpt,
                             f"'{excerpt}' retells {source.entry}, which {why}", source.entry)
                    break

    def activities(self) -> None:
        """A letter states only what the facts state, and never stronger (jobfilter/claims.py).

        In every part of a sentence about the person (first person or one of their stations; not a wish such as
        "möchte" and not the application itself), each activity needs facts that hold every object of that part at
        the same strength or more: of the station the sentence names, else of any station. Ability claims drawn
        from a fact ("ermöglicht mir", "qualifiziert mich", "fundierte Kenntnisse erworben") are refused."""
        from . import claims
        # Stored paragraphs too (Output quality, 2026-12-10): a bank paragraph said "habe ich ETL-Strecken ...
        # aufgebaut" where the fact says "Mitarbeit am Aufbau".
        if self.kind not in {"letter", "paragraph"} or not self.facts.uses_ledger:
            return
        facts_all = self.index.activity_facts()
        ad_employer = stems(self.facts.employer) if self.facts.employer else []
        ad_title = [word for word in stems(self.facts.title)] if self.facts.title else []
        tool_words = {part for parts, _ in self.index.catalogue for part in parts}
        for sentence in self.sentences:
            toks = sentence.toks
            if not toks:
                continue
            folded_stems = [token.stem for token in toks]
            # Station names in the sentence: masked, and where they stand (employer and school always; a title
            # only after "als", so "als Data Analyst" of the application does not name the person's "Analyst").
            masked: set[int] = set()
            named_at: list[tuple[int, str]] = []
            employers_at: list[tuple[int, str]] = []
            for station_id, station in self.index.stations.items():
                for number, name in enumerate(station["name_stems"]):
                    if not name or number in {0, 2}:
                        continue
                    for position in range(len(folded_stems) - len(name) + 1):
                        if folded_stems[position:position + len(name)] != name:
                            continue
                        if number == 1 and not any(toks[index].folded in {"als", "as"}
                                                   for index in range(max(0, position - 2), position)):
                            continue
                        masked.update(range(position, position + len(name)))
                        named_at.append((position, station_id))
            # Employers and schools, also a unit of one or its short form (Output quality review, 2026-12-11).
            for start, end, owners in self.index.places(toks):
                masked.update(range(start, end))
                for station_id in owners:
                    named_at.append((start, station_id))
                    employers_at.append((start, station_id))
            for position in range(len(folded_stems) - len(ad_employer) + 1):
                if ad_employer and folded_stems[position:position + len(ad_employer)] == ad_employer:
                    masked.update(range(position, position + len(ad_employer)))
            # The ad's job title, also in part ("die Position Pflegefachkraft ambulante Pflege", "als Data Analyst"):
            # a run of two or more of its words, or one of them after "Position", "Stelle" or "als".
            title_words = set(ad_title) - {"m", "w", "d", "f", "x", "mwd"}
            run: list[int] = []
            for position in range(len(toks) + 1):
                if position < len(toks) and folded_stems[position] in title_words:
                    run.append(position)
                    continue
                if len(run) >= 2 or (run and run[0] > 0 and (toks[run[0] - 1].folded in AD_WORDS | {"als", "as"})):
                    masked.update(run)
                run = []
            places, title_words = self.index.station_words()
            masked.update(index for index, token in enumerate(toks) if token.stem in places
                          or token.folded in places or token.folded in _LANGUAGE_WORDS
                          or any(begin <= token.start and token.end <= end for begin, end in self.degree_spans))
            # A station's title after "als" ("Als Werkstudentin bei ...", "in meiner Tätigkeit als Analyst"),
            # also in part or with a female ending, names where; elsewhere its words are words like any other.
            # "im Bereich Vertrieb & Kundenbetreuung" (Letters, 2026-12-11): a station's title as its field names where,
            # like a title after "als".
            for index, token in enumerate(toks):
                if token.folded == "bereich":
                    after = index + 1
                    while after < len(toks) and (toks[after].stem in title_words or toks[after].folded in title_words
                                                 or (toks[after].folded in {"und", "sowie"} and after + 1 < len(toks)
                                                     and toks[after + 1].stem in title_words)):
                        masked.add(after)
                        after += 1
            for index, token in enumerate(toks):
                if token.folded in {"als", "as"}:
                    after = index + 1
                    def titled(position: int) -> bool:
                        return position < len(toks) and (toks[position].stem in title_words
                                                         or toks[position].folded in title_words
                                                         or toks[position].folded in claims.ROLES)
                    while titled(after):
                        masked.add(after)
                        after += 1
                        # "als Werkstudent für Datenanalyse", "als Werkstudentin im Bereich Controlling": the title
                        # told with a small connector is still the title.
                        for gap in (1, 2):
                            if (after > index + 1 and all(toks[p].folded in TITLE_CONNECTORS | {"und", "sowie"}
                                                          for p in range(after, min(after + gap, len(toks))))
                                    and titled(after + gap)):
                                masked.update(range(after, after + gap))
                                after += gap
                                break
            nouns = {index for index, token in enumerate(toks)
                     if (_is_noun(token, index) or token.folded in tool_words) and token.folded not in FIRST_PERSON
                     and token.text not in SECOND_PERSON and token.folded not in AD_WORDS}
            # Nouns of the employer's side ("Ihre Dashboards", "Ihrer Abteilung") are not the person's.
            for index, token in enumerate(toks):
                if token.text in SECOND_PERSON:
                    nouns -= {index + 1, index + 2}
            about_person = bool(sentence.applicant) or bool(named_at)
            for claim in claims.ability_claims(sentence.text, about_person=about_person):
                self.add("block", "ability", claim,
                         f"'{claim}' claims an ability drawn from a fact; write what the person did, as the fact says")
            # A role that claims a lead ("als Leiterin des Forschungsteams", "Als Teamleiter Forschung"; Output quality
            # review, 2026-12-11): what it says was led needs a fact of the named station that states a lead of it.
            # The rest of the sentence is read with its own verbs.
            sentence_words = {token.folded for token in toks}
            wish = bool(sentence_words & claims.WISH or sentence_words & {"bewerbe", "bewerben", "bewerbung", "apply"})
            again = any(toks[index].folded in {"wie", "so"} and index + 1 < len(toks)
                        and toks[index + 1].folded in AGAIN for index in range(len(toks)))
            for role in claims.roles(toks):
                masked.update(range(role.first, role.last))
                if about_person and (not wish or again):
                    named = {station for _, station in named_at}
                    self._role(role, toks, [fact for fact in facts_all if not named or fact.station in named], named)
            parts = claims.segments(self.text, toks, masked=masked, nouns=nouns)
            bounds = claims._bounds(self.text, toks) + [len(toks)]
            for part in parts:
                if not part.activities and not (named_at and part.objects):
                    continue
                clause = max(bound for bound in bounds if bound <= part.first)
                clause_end = min(bound for bound in bounds if bound > part.first)
                window = range(min(clause, part.first), max(clause_end, part.last))
                words = {toks[index].folded for index in window}
                # "Wie schon bei der Beispiel GmbH möchte ich Prognosemodelle entwickeln" says it was done before: the
                # wish does not hide the claim (Output quality, 2026-12-10).
                again = any(toks[index].folded in {"wie", "so"} and index + 1 < len(toks)
                            and toks[index + 1].folded in AGAIN for index in range(len(toks)))
                if (words & claims.WISH or words & {"bewerbe", "bewerben", "bewerbung", "apply"}) and not again:
                    continue
                # A clause without a subject of its own ("um ... zu sichern", "wodurch ...") speaks about the
                # person when the sentence does and the clause has no word of the employer's side.
                person = any(index in window for index in sentence.applicant) or any(
                    position in window for position, _ in named_at) or (
                    bool(sentence.applicant or named_at) and not any(index in window for index in sentence.ad))
                if not person:
                    continue
                stations = {station for position, station in named_at if position < max(clause_end, part.last)}
                # A shared title such as Analyst must not import facts from a different employer.
                explicit = [(pos, station) for pos, station in employers_at if pos < clause_end]
                if explicit:
                    last_name = max(pos for pos, _ in explicit)
                    stations = {station for pos, station in explicit if pos == last_name}
                scope = [fact for fact in facts_all if not stations or fact.station in stations]
                where = (" of " + " / ".join(sorted(self.index.stations[station].get("employer")
                                                      or self.index.stations[station].get("school") or station
                                                      for station in stations))) if stations else ""
                # Words of autonomy or success ("eigenständig", "federführend", "erfolgreich") claim more than a
                # fact unless a fact of the station says so.
                for index in window:
                    word = toks[index].folded
                    if word in claims.INFLATING and not any(word in fact.text.casefold().translate(_UMLAUTS)
                                                            for fact in scope):
                        self.add("block", "overstated", toks[index].text,
                                 f"'{toks[index].text}' claims more than the facts{where} say")
                if not part.activities:
                    # No verb, but a station named in this very clause ("Als Analyst bei der Beispiel GmbH gehörte
                    # dazu: Masterarbeit ..."): what the part names must stand in that station's facts.
                    own = {station for position, station in named_at if position in window or
                           clause <= position < part.first}
                    subordinate = toks[clause].folded in {"um", "wodurch", "wobei", "womit", "was", "die", "der",
                                                          "das", "dass", "damit", "weil", "indem", "sodass", "wenn",
                                                          "welche", "welcher", "welches", "wie"}
                    if not own and (subordinate or not stations):
                        continue
                    for index in part.objects:
                        token = toks[index]
                        if token.folded in tool_words:
                            continue
                        if not any(claims.noun_match(token.stem, fact.nouns, token.folded) or any(
                                form in fact.nouns for form in claims.synonyms(token.folded))
                                or claims.business_key(token.folded, fact.text, fact.nouns) for fact in scope):
                            self.add("block", "activity", token.text,
                                     f"'{token.text}' is in no fact{where}: the text puts it under the wrong station "
                                     "or adds it")
                    continue
                strongest = max(part.activities, key=lambda item: item.level)
                objects = part.objects
                if not objects:
                    # A compound of a general word ("Abschlussarbeiten", "Familienunternehmen") is no object of its
                    # own; with no other object it is what the verb is about (Output quality review, 2026-12-11).
                    positions = {item.position for item in part.activities}
                    objects = [index for index in range(part.first, part.last) if index in nouns
                               and index not in masked and index not in positions
                               and toks[index].stem not in claims.GENERIC and claims._generic(toks[index].stem)]
                if not objects:
                    # Nothing to compare ("habe ich eigenständig entwickelt"): a strong verb still needs a fact of
                    # that strength in the station (or anywhere, when none is named).
                    if part.level >= claims.CREATE and not any(
                            claims.backs(level, families, part.level, part.families)
                            for fact in scope for level, families, _ in fact.nouns.values()):
                        self.add("block", "overstated", strongest.word,
                                 f"'{strongest.word}' says more than any fact{where} states")
                    continue
                for index in objects:
                    token = toks[index]
                    best_fact, enough = None, False
                    for fact in sorted(scope, key=lambda item: item.pending):
                        found = claims.noun_match(token.stem, fact.nouns, token.folded) or next(
                            (form for form in claims.synonyms(token.folded) if form in fact.nouns), "") or \
                            claims.business_key(token.folded, fact.text, fact.nouns)
                        if not found:
                            continue
                        keys = found.split("+")
                        level = min(fact.nouns[key][0] for key in keys if key in fact.nouns) if all(
                            key in fact.nouns for key in keys) else 0
                        families = set().union(*(fact.nouns[key][1] for key in keys if key in fact.nouns))
                        if claims.backs(level, families, part.level, part.families):
                            best_fact, enough = fact, True
                            break
                        if best_fact is None or level > max(best_fact.nouns.get(key, (0,))[0] for key in keys):
                            best_fact = fact
                    if best_fact is None:
                        if token.folded in tool_words:
                            continue  # a tool: the tool rule decides
                        self.add("block", "activity", token.text,
                                 f"'{token.text}' with '{strongest.word}' is in no fact{where}: the text adds an activity, "
                                 "tool or result that no fact states")
                        continue
                    if enough and best_fact.pending:
                        # Rests on an entry the person has not confirmed (or a tier U entry): the person decides.
                        why = "rests on an unclear entry (tier U)" if best_fact.entry and any(
                            entry["id"] == best_fact.entry and entry["tier"] == "U"
                            for entry in (self.facts.ledger or {}).get("entries") or []) else \
                            "is not confirmed by the person yet"
                        self.add("confirm", "unclear" if "tier U" in why else "unconfirmed", token.text,
                                 f"'{strongest.word}' with '{token.text}' {why} ({best_fact.entry})", best_fact.entry)
                        continue
                    if not enough:
                        verb = best_fact.nouns.get((claims.noun_match(token.stem, best_fact.nouns, token.folded) or next(
                            (form for form in claims.synonyms(token.folded) if form in best_fact.nouns), ""))
                                                   .split("+")[0], (0, set(), ""))[2]
                        excerpt = best_fact.text if len(best_fact.text) <= 70 else best_fact.text[:67].rstrip() + "..."
                        said = f"'{verb}'" if verb else "no stronger verb"
                        self.add("block", "overstated", strongest.word,
                                 f"'{strongest.word}' says more than the fact{where} about '{token.text}' "
                                 f"({best_fact.entry + ': ' if best_fact.entry else ''}{excerpt}, which says {said})",
                                 best_fact.entry)
                        break

    def _role(self, role: "claims.Role", toks: list[Token], scope: list["claims.FactNouns"], named: set[str]) -> None:
        """A role's lead needs a fact that states a lead of what it names (a "Leitung eines Teams" backs "Leiterin des
        Teams"; also of a "Forschungsteams" when the station's facts name the Forschung); what further describes it
        ("von drei Hilfskräften") must stand in a fact."""
        from . import claims
        where = (" of " + " / ".join(sorted(self.index.stations[station].get("employer")
                                            or self.index.stations[station].get("school") or station
                                            for station in named))) if named else ""
        phrase = " ".join(token.text for token in toks[role.first:role.last])
        keys = {key for fact in scope for key in fact.nouns}

        def present(word: str) -> bool:
            return any(key == word or (len(word) >= 4 and key.startswith(word)) for key in keys)

        for wanted in role.objects:
            forms = {wanted, stem(wanted)}
            shown = next((token.text for token in toks[role.first:role.last] if token.folded == wanted), wanted)
            backing = None
            for fact in sorted(scope, key=lambda item: item.pending):
                for key, (level, families) in fact.direct.items():
                    if not claims.backs(level, families, claims.LEAD, {"lead"}) or len(key) < 3:
                        continue
                    for form in forms:
                        if form == key or (len(form) >= 4 and key.endswith(form)):
                            backing = fact
                        elif len(key) >= 4 and form.endswith(key):
                            first = form[:-len(key)]
                            first = first[:-1] if first.endswith("s") and len(first) > 4 else first
                            if len(first) >= 3 and present(first):
                                backing = fact  # "Forschungsteam": a lead of a team at a station that names Forschung
                        if backing:
                            break
                    if backing:
                        break
                if backing:
                    break
            if backing is None:
                self.add("block", "overstated", phrase,
                         f"'{phrase}' says the person led '{shown}', but no fact{where} states a lead of it "
                         "(such as 'Leitung eines ...')")
            elif backing.pending:
                self.add("confirm", "unconfirmed", phrase,
                         f"'{phrase}' rests on a fact the person has not confirmed yet ({backing.entry})", backing.entry)
        for index in role.attributes:
            token = toks[index]
            if not any(claims.noun_match(token.stem, fact.nouns, token.folded) for fact in scope):
                self.add("block", "activity", token.text,
                         f"'{token.text}' is in no fact{where}: the text puts it under the wrong station or adds it")

    def empty(self) -> None:
        """Sentences a reader learns nothing from (Letters, 2026-12-11): a field or department used as a person ("Als
        Vertrieb & Kundenbetreuung bei der X sammelte ich ..."), a sentence that only repeats its role ("Als
        Mitgründerin bei X war ich Mitgründerin"), says nothing beyond the station ("Bei der X gründete ich mit.") or
        only that a tool was used, without any station ("In meinem Beruf arbeitete ich mit MS Office.")."""
        from . import claims
        if self.kind not in {"letter", "paragraph"} or not self.facts.uses_ledger:
            return
        places, title_words = self.index.station_words()
        tool_words = {part for parts, _ in self.index.catalogue for part in parts}
        for sentence in self.sentences:
            toks = sentence.toks
            if len(toks) < 2:
                continue
            words = {token.folded for token in toks}
            if words & claims.WISH or any(word.startswith("bewerb") for word in words) or not sentence.applicant:
                continue
            station_at: set[int] = set()
            for start, end, _ in self.index.places(toks):
                station_at.update(range(start, end))
            # B1: "Als <a field> bei <employer>": the words after "als" up to "bei", "an", "in", "im" or "für".
            for index, token in enumerate(toks):
                if token.folded != "als" or index + 1 >= len(toks):
                    continue
                phrase = []
                for after in range(index + 1, min(index + 8, len(toks))):
                    if toks[after].folded in {"bei", "beim", "an", "am", "fuer", "in", "im"} or after in station_at:
                        break
                    phrase.append(toks[after])
                else:
                    phrase = []
                named = phrase and any(after in station_at for after in range(index + len(phrase) + 1,
                                                                             min(index + len(phrase) + 5, len(toks))))
                if named and phrase[0].text[:1].isupper() and not any(_person_noun(item.folded) for item in phrase):
                    shown = self.original[phrase[0].start:phrase[-1].end]
                    self.add("block", "role", shown,
                             f"'Als {shown}' uses a field or department as a person: write 'Bei <employer> habe ich im "
                             f"Bereich {shown} ...' or name the role")
            # B2: what is left once the station, its title, places, tools and general words are taken away.
            content, titles, tools_seen = [], [], []
            for index, token in enumerate(toks):
                if index in station_at or token.folded in FIRST_PERSON or token.text in SECOND_PERSON:
                    continue
                if token.folded in tool_words:
                    tools_seen.append(token)
                    continue
                if token.stem in title_words or token.folded in title_words:
                    titles.append(token)
                    continue
                if not (token.text[:1].isupper() and (index > 0 or token.folded not in STOPWORDS)):
                    continue
                if token.folded in STOPWORDS or token.folded in places or token.stem in places or token.folded in AD_WORDS \
                        or token.stem in claims.GENERIC or token.folded in {"als", "bei"}:
                    continue
                content.append(token)
            if content:
                continue
            from .germantext import NUMBER_WORDS
            has_number = bool(re.search(r"\d", sentence.text)) or any(token.folded in NUMBER_WORDS for token in toks)
            repeated = len({token.stem for token in titles}) < len(titles)
            if titles and repeated and not tools_seen:
                self.add("block", "empty", sentence.text.strip(),
                         "the sentence only repeats its role: say what the person did there, as a fact states")
            elif not titles and not tools_seen and not has_number and sentence.stations:
                self.add("block", "empty", sentence.text.strip(),
                         "the sentence says nothing beyond the station: say what the person did, as a fact states")
            elif tools_seen and not titles and not sentence.stations and not has_number \
                    and claims.strongest(sentence.text)[0] <= claims.SUPPORT:
                self.add("block", "empty", sentence.text.strip(),
                         "the sentence only says that a tool was used, without a station or a task: tell the fact "
                         "it comes from")

    def run(self) -> list[Finding]:
        self.forbidden()
        self.languages()
        self.dates()
        self.employers()
        self.schools()
        self.degrees()
        self.titles()
        self.certificates()
        self.tools()
        self.products()
        self.numbers()
        self.overlap()
        self.activities()
        self.bridges()
        self.owners()
        self.empty()
        return self.found

    def owners(self) -> None:
        """A result keeps its owner (Output quality, 2026-12-10): a stored paragraph said "Business Case ..., der zu
        einer Seed-Finanzierung führte" where the fact credits the founders with the financing. A result word
        (Finanzierung, Förderung, Zuschlag, Auszeichnung, ...) that every fact naming it credits to someone else
        ("die Gründer", "das Team", "der Kunde") needs that owner in the same or the sentence before."""
        if self.kind not in {"letter", "paragraph", "answer", "chat"} or not self.facts.uses_ledger:
            return
        sources: list[tuple[str, str]] = []
        for entry in self.index.stations.values():
            for line in [*(entry.get("description") or []), entry.get("thesis") or ""]:
                if str(line).strip():
                    sources.append((str(line), ""))
        for project in (self.facts.cv or {}).get("projects") or []:
            if isinstance(project, Mapping):
                sources.append((" ".join(str(project.get(key) or "") for key in ("name", "description")), ""))
        for entry in (self.facts.ledger or {}).get("entries") or []:
            if entry["tier"] in {"T1", "U"}:
                sources.append((str(entry["statement"]), str(entry["id"])))
        credited: dict[str, list[tuple[list[str], str, str]]] = {}
        shown: dict[str, str] = {}
        owner_stems = {stem(word) for word in RESULT_OWNERS}
        for text, entry_id in sources:
            found = tokens(clean(text))
            owners = [token.folded for token in found if token.folded in RESULT_OWNERS or token.stem in owner_stems]
            shown.update({token.folded: token.text for token in found
                          if token.folded in RESULT_OWNERS or token.stem in owner_stems})
            for token in found:
                head = RESULT_WORD.fullmatch(token.folded)
                if head:
                    credited.setdefault(head.group("head"), []).append((owners, text, entry_id))
        if not credited:
            return
        previous: list[str] = []
        for sentence in self.sentences:
            # "für einen Kunden eingeworben": the one a result is for is not the one it is credited to (Output quality
            # review, 2026-12-11).
            words = [token.folded for position, token in enumerate(sentence.toks)
                     if not any(sentence.toks[before].folded in {"fuer", "for"}
                                for before in range(max(0, position - 3), position))]
            nearby = previous + words
            for token in sentence.toks:
                head = RESULT_WORD.fullmatch(token.folded)
                facts_of_head = credited.get(head.group("head")) if head else None
                if not facts_of_head or any(not owners for owners, _, _ in facts_of_head):
                    continue   # no fact names this result, or one names it as the person's own
                if any(any(word.startswith(owner[:6]) or word.endswith(owner) for word in nearby)
                       for owners, _, _ in facts_of_head for owner in owners):
                    continue
                owners, text, entry_id = facts_of_head[0]
                excerpt = text if len(text) <= 90 else text[:87].rstrip() + "..."
                self.add("block", "owner", token.text,
                         f"'{token.text}' is a result the fact credits to '{shown.get(owners[0], owners[0])}' "
                         f"({entry_id + ': ' if entry_id else ''}{excerpt}); a result keeps its owner",
                         entry_id)
            previous = words

    def bridges(self) -> None:
        """Bridge sentences (Output quality, 2026-12-10). In every sentence about the person: a task of the ad told in
        the past or perfect tense ("Die Betreuung Ihrer Standorte habe ich bereits übernommen") is refused. In a
        bridge: a level word ("erfahrener", "langjährige") and every noun of a reference to the person's own past
        ("wie bereits bei meiner Arbeit mit Aufsichtsbehörden") must stand in a fact."""
        if self.kind != "letter" or not self.facts.uses_ledger:
            return
        from . import claims
        facts_all = self.index.activity_facts()
        tool_words = {part for parts, _ in self.index.catalogue for part in parts}
        places, title_words = self.index.station_words()
        station_names = {word for station in self.index.stations.values() for name in station["name_stems"]
                         for word in name}
        for sentence in self.sentences:
            toks = sentence.toks
            kind, references = self.bridges_of().get(sentence.start, ("other", []))
            past = _past_positions(toks)
            if past and any(token.folded in {"ich", "i"} for token in toks):
                for index, token in enumerate(toks):
                    if token.text not in SECOND_PERSON or index + 1 >= len(toks):
                        continue
                    objects = [other for other in toks[index + 1:index + 4] if _is_noun(other, 1)]
                    if not objects or objects[0].folded in AD_WORDS or READING_VERBS.search(
                            " ".join(toks[position].folded for position in past)):
                        continue
                    self.add("block", "ad_task_done", objects[0].text,
                             f"'{token.text} {objects[0].text}' is a task of the job ad, told as done: a bridge sentence "
                             "may say what you want to take on, never that you did it")
                    break
            if kind != "bridge":
                continue
            for token in toks:
                if BRIDGE_LEVEL.fullmatch(token.folded) and not any(
                        token.folded[:7] in fact.text.casefold().translate(_UMLAUTS) for fact in facts_all):
                    self.add("block", "bridge_level", token.text,
                             f"'{token.text}' claims a level no fact states; a bridge sentence never does")
            # "Wie schon bei der Beispiel GmbH möchte ich Prognosemodelle entwickeln": "wie schon" says the wish was
            # done before, so every noun of the sentence must stand in a fact (of the station it names).
            again = any(token.folded in {"wie", "so"} and position + 1 < len(toks) and toks[position + 1].folded in AGAIN
                        for position, token in enumerate(toks))
            if again:
                references = [(sentence.start, sentence.end)]
            scope = [fact for fact in facts_all if not sentence.stations or fact.station in sentence.stations] \
                if again else facts_all
            for first, last in references:
                for index, token in enumerate(toks):
                    if not (first <= token.start < last) or not _is_noun(token, index):
                        continue
                    if token.folded in FIRST_PERSON or token.folded in tool_words or token.stem in places \
                            or token.folded in places or token.stem in station_names or token.folded in title_words \
                            or claims._generic(token.stem) or EXPERIENCE_NOUNS.fullmatch(token.folded) \
                            or token.folded in NOT_EXPERIENCE \
                            or token.folded in COMMON_ABBREVIATIONS or token.text in SECOND_PERSON:
                        continue
                    if any(claims.noun_match(token.stem, fact.nouns, token.folded) or any(
                            form in fact.nouns for form in claims.synonyms(token.folded)) for fact in scope):
                        continue
                    self.add("block", "bridge_experience", token.text,
                             f"'{token.text}' is told as the person's own experience, but no fact states it; a bridge "
                             "sentence may name it only as something to take on or learn")


# Results that belong to someone (Output quality, 2026-12-10, "a result keeps its owner"): the word's head, and the
# words that name another owner than the person.
RESULT_WORD = re.compile(r"(?:\w*?)(?P<head>finanzierung|foerderung|foerdermittel|investition|zuschlag|auszeichnung|"
                         r"stipendium|stipendi|patent|award|funding)(?:en|n|e|s)?")
RESULT_OWNERS = {"gruender", "gruenderin", "gruenderinnen", "gruenderteam", "team", "teams", "projektteam", "kunde",
                 "kunden", "kundin", "unternehmen", "firma", "geschaeftsfuehrung", "management", "startup", "lehrstuhl",
                 "abteilung", "fachbereich", "kollegen", "kolleginnen", "partner", "auftraggeber", "investoren",
                 "konsortium", "arbeitsgruppe", "founders", "founder", "client", "customer"}


COMMON_NOUNS = {
    "bedarf", "fachbereich", "vertrieb", "einkauf", "kontakt", "projekt", "projekten", "bericht", "prozess", "team",
    "ziel", "markt", "erfolg", "einsatz", "ablauf", "aufbau", "ueberblick", "umgang", "austausch", "dashboard",
    "reporting", "controlling", "marketing", "konzept", "produkt", "modell", "format", "fokus", "kurs", "status",
    "standort", "bereich", "kontext", "aspekt", "wert", "plan", "weg", "blick", "schritt", "teil", "fall", "zweck",
    "grund", "rahmen", "einkauf", "service", "support", "kunden", "fragen", "rueckfragen", "interesse", "beispiel",
}


def _fits(span: tuple[tuple[int, int], tuple[int, int]], year: int, month: int, prefix: str) -> bool:
    (y1, m1), (y2, m2) = span
    if prefix == "start":
        return year == y1 and (not month or month == m1)
    if prefix == "end":
        return year == y2 and (not month or month == m2)
    if month:
        return (y1, m1) <= (year, month) <= (y2, m2)
    return y1 <= year <= y2


def _merged_months(spans: list[tuple[tuple[int, int], tuple[int, int]]]) -> int:
    ordered = sorted((y1 * 12 + m1, y2 * 12 + m2) for (y1, m1), (y2, m2) in spans)
    total, current = 0, None
    for start, end in ordered:
        if current is None or start > current[1] + 1:
            if current:
                total += current[1] - current[0] + 1
            current = [start, end]
        else:
            current[1] = max(current[1], end)
    if current:
        total += current[1] - current[0] + 1
    return total


def _language_of(token: Token) -> str:
    word = token.folded
    if word in LANGUAGES:
        if word in {"german", "english", "turkish", "french", "spanish", "italian", "polish", "dutch", "chinese"} \
                and not token.text[:1].isupper():
            return ""
        return LANGUAGES[word]
    for name, canonical in LANGUAGES.items():
        if word.startswith(name) and word[len(name):] in {"kenntnis", "kenntnisse", "kenntnissen", "niveau",
                                                         "sprachkenntnisse", "e", "en", "er", "es"} and token.text[:1].isupper():
            return canonical
    return ""


_GERMAN_WORDS = {"der", "die", "das", "den", "dem", "des", "und", "ich", "bei", "mit", "von", "fuer", "ein", "eine",
                 "einem", "einen", "ist", "habe", "hat", "nicht", "auch", "im", "zu", "sich", "auf", "als", "wir",
                 "sie", "meine", "meiner", "mein", "seit", "zur", "zum", "aus", "dass", "oder", "sowie", "ihre", "ihr"}
_ENGLISH_WORDS = {"the", "and", "i", "with", "at", "for", "of", "is", "my", "have", "has", "in", "to", "as", "a",
                  "an", "was", "were", "our", "your", "this", "that", "from", "on", "by", "am", "worked", "since"}


def _english(text: str) -> bool:
    """True when a text is English rather than German (function words decide; umlauts mean German)."""
    words = [token.folded for token in tokens(clean(text))]
    if re.search(r"[äöüßÄÖÜ]", text):
        return False
    return sum(word in _ENGLISH_WORDS for word in words) > sum(word in _GERMAN_WORDS for word in words)


def check(text: str, facts: Facts | None = None, *, kind: str = "letter") -> list[Finding]:
    """Findings for one text. ``kind``: letter, answer, chat, paragraph or cv (the old rules differ by kind)."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    facts = facts if facts is not None else globals()["facts"]()
    text = " ".join(str(text or "").split()) if kind != "cv" else str(text or "")
    if not text.strip():
        return []
    if facts.uses_ledger:
        index = facts.index()
        known = index.legacy_text()
        legacy = Facts(**{**facts.__dict__, "_index": index, "text": f"{facts.text} {known}",
                          "vocabulary": f"{facts.vocabulary} {known}"})
        checker = _Checker(text, facts, kind)
        new = checker.run()
        found = _merge(_legacy(checker.text, legacy, kind, by_value=True, decided=checker.decided), new) + new
    else:
        found = _legacy(text, facts, kind)
    unique: dict[tuple[str, str, str], Finding] = {}
    for finding in found:
        unique.setdefault((finding.severity, finding.rule, finding.message), finding)
    return list(unique.values())


def _merge(old: list[Finding], new: list[Finding]) -> list[Finding]:
    """The old findings the new rules do not already state more precisely (same number, same T2 tool)."""
    values_new = [item.value for finding in new if finding.rule in {
        "number", "number_context", "estimate", "cannot_confirm", "ad_as_experience"} for item in numbers(finding.text)]
    tools_new = {fold(finding.text) for finding in new if finding.rule == "tier2"}

    def stated(value: str) -> bool:
        return any(same_value(item.value, other) for item in numbers(value) for other in values_new)

    kept = []
    for finding in old:
        if finding.rule == "number":
            left = [value for value in finding.text.split(", ") if not stated(value)]
            if not left:
                continue
            if len(left) < len(finding.text.split(", ")):
                finding = Finding("block", "number", ", ".join(left), "number(s) not in the facts: " + ", ".join(left))
        if finding.rule == "tier2" and fold(finding.text) in tools_new:
            continue
        kept.append(finding)
    return kept


def blocks(findings: Iterable[Finding]) -> list[Finding]:
    return [finding for finding in findings if finding.severity == "block"]


def to_confirm(findings: Iterable[Finding]) -> list[Finding]:
    return [finding for finding in findings if finding.severity == "confirm"]
