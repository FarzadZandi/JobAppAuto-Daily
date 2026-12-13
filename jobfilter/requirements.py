"""Requirement matrix of one job ad (CV Tailoring chat, step 1): tasks, must, nice to have, tools.

Rules and data only, no model and no network. The ad's sections are found by their headings, German or English,
written on a line of their own or inline before a colon ("Ihre Aufgaben: ...", "Das bringst du mit"). Each line
or sentence of a section is one item. An item's priority is its section's (task, must, nice) unless a cue in the
item itself says otherwise ("wünschenswert", "von Vorteil", "idealerweise", "ist ein Plus" make it nice to have).
Offers, company text and the application process are never read for terms.

Terms are the tools of the catalogue (``evidence.TOOLS`` plus the person's own tools) and the nouns of an item:
German nouns are written with a capital letter, so function words ("von", "der", "sehr") and adjectives ("gute",
"abgeschlossenes") never become terms, and generic ad words ("Erfahrung", "Kenntnisse", "Team") are dropped.
English ads give their content words. Language levels, the degree and the years of experience are read apart.
An ad without recognised headings is never rejected: its text counts as body text with a lower weight.

Weights follow ndf14685/resume-as-code (MIT; requirement matrix with priority, weight and mentions, ideas only,
no code copied, see THIRD_PARTY_NOTICES.md): must 1.0, title 1.0, task 0.8, nice 0.45, body 0.4 (0.6 when the ad
has no headings at all), tools 1.15 times, soft skills 0.5 times, plus 0.25 for each further mention (up to four).
A term that appears in several sections keeps its strongest priority.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .germantext import clean, fold, split_compound, stem, tokens

SECTIONS = ("tasks", "must", "nice", "offer", "about", "apply", "body")
READ = {"tasks": "task", "must": "must", "nice": "nice", "body": "body"}  # sections whose terms count
PRIORITY_WEIGHT = {"must": 1.0, "title": 1.0, "task": 0.8, "nice": 0.45, "body": 0.4}
STRENGTH = {"must": 5, "title": 4, "task": 3, "nice": 2, "body": 1}
KIND_FACTOR = {"tool": 1.15, "concept": 1.0, "field": 0.8, "soft": 0.5}


def _p(text: str) -> str:
    """A heading pattern written with umlauts matches "ü", "ue" and "u" (the 1:1 folding below)."""
    out = text
    for umlaut, plain in (("ä", "a"), ("ö", "o"), ("ü", "u")):
        out = out.replace(umlaut, f"(?:{plain}e|{plain})")
    return out.replace("ß", "(?:ss|s)")


# Heading phrases per section, matched at the start of a line (1:1 folded: lower case, ä->a, ö->o, ü->u, ß->s).
HEADINGS: tuple[tuple[str, str], ...] = (
    ("nice", _p(r"kann[- ]?anforderungen|(?:das |was )?(?:ist |wäre |wären )?(?:wünschenswert(?: (?:sind|ist|wäre|wären))?|von vorteil|nice[- ]to[- ]haves?|pluspunkte|"
                r"bonuspunkte|idealerweise (?:bringst du|bringen sie|hast du|haben sie)(?: (?:noch )?mit)?|ein plus|"
                r"darüber freuen wir uns|was uns (?:noch |besonders )?freut|"
                r"(?:das |was )?(?:wäre|ist) (?:schön|toll|ein plus)|(?:preferred|desirable|bonus)(?: qualifications| skills| points)?|"
                r"darüber hinaus (?:wünschenswert|von vorteil)|optional)")),
    ("tasks", _p(r"(?:ihre|deine|eure|unsere|die|deine neuen|ihre neuen|ihre zukünftigen|deine zukünftigen)?\s*"
                 r"(?:haupt)?aufgaben(?:gebiet|bereich|bereiche|schwerpunkte|feld|felder|beschreibung)?|"
                 r"(?:ihr|dein) (?:aufgabengebiet|tätigkeitsfeld|tätigkeitsbereich|aufgabenbereich)|"
                 r"tätigkeit(?:en|sbereich|sfeld|sbeschreibung)?|(?:ihre|deine) tätigkeiten|"
                 r"(?:das|was) erwartet (?:dich|sie)(?: bei uns)?|was (?:dich|sie) (?:bei uns )?erwartet|"
                 r"was (?:du|sie) (?:bei uns )?(?:bewegst|bewegen|tust|tun|machst|machen|gestaltest|gestalten)|"
                 r"(?:dein|ihr|deine|ihre) (?:job|rolle|aufgabe|mission|beitrag|verantwortung|verantwortungsbereich)|"
                 r"(?:ihre |deine )?verantwortlichkeiten|stellenbeschreibung|(?:diese|das) (?:sind|werden) (?:deine|ihre) aufgaben|"
                 r"(?:das|dies) gehört zu (?:deinen|ihren) aufgaben|(?:ihre|deine) herausforderung(?:en)?|"
                 r"das (?:machst du|machen sie|wirst du (?:tun|machen|bewegen)|werden sie (?:tun|machen|bewegen))|"
                 r"hier (?:bringst du dich|bringen sie sich) ein|"
                 r"wofür (?:du|sie) (?:zuständig|verantwortlich) (?:bist|sind)|"
                 r"(?:your |key |main |the )?(?:tasks|responsibilities|duties)|what you(?:'ll| will) do|"
                 r"(?:the|your) role|your impact|about the (?:role|job|position)|what awaits you")),
    ("must", _p(r"muss[- ]?anforderungen|(?:ihr|dein|euer|unser wunsch|das) profil|profil|anforderungen|anforderungsprofil|"
                r"(?:ihre|deine) (?:qualifikation|qualifikationen|kenntnisse|skills|stärken|kompetenzen|erfahrungen?)|"
                r"qualifikation(?:en)?|voraussetzungen|was (?:du|sie|ihr) mitbring(?:st|en|t)(?: solltest| sollten| solltet)?|"
                r"(?:das|was) (?:bringst du|bringen sie) mit|(?:das|was) wir (?:erwarten|uns wünschen|von (?:dir|ihnen) erwarten)|"
                r"damit (?:überzeugst du|überzeugen sie)(?: uns)?|was (?:du|sie) (?:brauchst|benötigst|benötigen)|"
                r"(?:wen|wer|was) wir suchen|(?:dein|ihr) (?:skillset|background|hintergrund)|must[- ]haves?|"
                r"(?:das|was) (?:solltest du|sollten sie) mitbringen|(?:das|was) wünschen wir uns|unsere anforderungen|"
                r"damit (?:begeisterst du|begeistern sie|punktest du|punkten sie)(?: uns)?|"
                r"was (?:dich|sie) auszeichnet|(?:das|was) zeichnet (?:dich|sie) aus|(?:dein|ihr) können|"
                r"(?:your )?(?:profile|requirements|qualifications|skills)|what you(?:'ll)? (?:bring|need|have)|"
                r"who you are|(?:what )?we(?:'re| are)? looking for|(?:minimum|basic|required) qualifications")),
    ("offer", _p(r"(?:wir bieten(?: dir| ihnen)?|was wir (?:dir |ihnen )?bieten|unser angebot|(?:deine|ihre) vorteile|"
                 r"(?:unsere )?benefits|das bieten wir(?: dir| ihnen)?|darauf (?:kannst du dich|können sie sich) freuen|"
                 r"warum (?:wir|bei uns|du zu uns)|what we offer|we offer|perks|why (?:us|join us))")),
    ("about", _p(r"(?:über uns|wer wir sind|(?:das|unser) unternehmen|unternehmensprofil|about us|who we are|"
                 r"(?:dein|ihr|unser) (?:team|arbeitsumfeld)|das team)")),
    ("apply", _p(r"(?:kontakt|(?:deine|ihre) bewerbung|bewerbung|interesse|interessiert|haben wir (?:dein|ihr) interesse geweckt|"
                 r"so bewirbst du dich|bewerbungsprozess|ansprechpartner(?:in)?|how to apply|contact|application process|"
                 r"klingt gut|neugierig geworden)")),
)
_HEADING = [(name, re.compile(rf"^\s*(?:{pattern})\b\s*[?!]?\s*(?::|$)", re.IGNORECASE)) for name, pattern in HEADINGS]
# An inline heading inside running text: "... im Vertrieb. Ihre Aufgaben: Analyse ..."
_INLINE = re.compile("|".join(rf"(?:{pattern})\b" for _, pattern in HEADINGS), re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*•·▪►▸‣✓✔○●◦–—+]|\d{1,2}[.)]|[a-z][)])\s+")
_MARKUP = re.compile(r"^\s*#{1,6}\s*|\*\*|__")
NICE_CUES = re.compile(_p(
    r"\b(?:wünschenswert|von vorteil|idealerweise|ideal wäre|wäre (?:schön|toll|wünschenswert|ein plus)|"
    r"(?:ist|sind|wäre|wären) ein plus|ein plus|gerne auch|gern gesehen|willkommen|optional|pluspunkt\w*|"
    r"nice to have|preferred|preferably|is a plus|are a plus|would be a plus|a plus|bonus|desirable|ideally)\b"),
    re.IGNORECASE)
MUST_CUES = re.compile(_p(r"\b(?:zwingend|erforderlich|setzen \w+ voraus|voraussetzung|unabdingbar|unerlässlich|"
                          r"required|must have|mandatory)\b"), re.IGNORECASE)
GENDER = re.compile(r"\(\s*(?:[mwfdxi*]\s*[/|,]\s*){1,3}[mwfdxi*]\s*\)|\b(?:m|w|f|d)/(?:m|w|f|d)(?:/(?:m|w|f|d|x))?\b|"
                    r"\((?:all genders|alle geschlechter|gn\*?)\)", re.IGNORECASE)

# Function words (folded: ä->ae, ö->oe, ü->ue, ß->ss). Never a term; the tests check every fictional ad with them.
FUNCTION_WORDS = frozenset("""
der die das den dem des ein eine einen einem einer eines kein keine keinen keinem keiner keines
ich du er sie es wir ihr mich dich sich uns euch mir dir ihm ihnen ihn man jemand etwas nichts
mein meine meinen meinem meiner meines dein deine deinen deinem deiner deines sein seine seinen seinem seiner seines
ihre ihren ihrem ihrer ihres unser unsere unseren unserem unserer unseres euer eure euren eurem eurer
dieser diese dieses diesen diesem jener jene jenes welche welcher welches welchen welchem jede jeder jedes jeden jedem
alle allen aller alles beide beiden einige einigen mehrere mehreren viele vielen vieler wenige wenigen
und oder sowie aber denn sondern doch bzw beziehungsweise sowohl als auch weder noch entweder ob dass damit
in im ins an am ans auf aus bei beim mit nach seit von vom vor zu zum zur ueber unter um durch fuer gegen ohne
neben zwischen hinter waehrend wegen trotz innerhalb ausserhalb gemaess laut per pro via ab bis samt
ist sind war waren sein bist seid wird werden wurde wurden worden hat haben hast habt hatte hatten kann koennen
konnte konnten muss muessen soll sollen sollte sollten will wollen moechte moechten darf duerfen mag magst
bringst bringen bringt mitbringst mitbringen hast suchst suchen sucht bieten bietest bietet freuen freust
nicht nur auch noch schon sehr mehr weniger viel gerne gern idealerweise insbesondere bereits zudem ausserdem
dabei dazu hierbei hierfuer wenn als wie so da dort hier heute jetzt immer stets oft etwa ca rund circa ggf evtl
usw etc z b zb u a ua bspw vgl inkl sowie
gut gute guten guter gutes sicher sichere sicheren sicherer sicheres erste ersten erster erstes neue neuen neuer
neues hohe hohen hoher hohes hoch grosse grossen grosser grosses gross selbst eigene eigenen eigener eigenes
mindestens maximal wichtig wichtige wichtigen besonders besondere
m w d mwd f x
""".split())
# Generic ad nouns (folded stems): they say nothing the CV could cover.
GENERIC_NOUNS = frozenset(stem(word) for word in """
erfahrung erfahrungen berufserfahrung praxiserfahrung kenntnis kenntnisse grundkenntnisse fachkenntnisse
faehigkeit faehigkeiten bereich bereiche aufgabe aufgaben aufgabengebiet profil unternehmen firma konzern gruppe
mitarbeitende mitarbeiter mitarbeiterin mitarbeiterinnen kollege kollegen kollegin kolleginnen team teams
moeglichkeit moeglichkeiten arbeit umfeld rahmen thema themen art weise jahr jahre jahren monat monate woche
stunde stunden tag tage abschluss hochschulabschluss ausbildung studium sprache sprachen wort schrift niveau
freude spass interesse leidenschaft begeisterung lust motivation bewerbung bewerbungen stelle stellen position
positionen job jobs rolle standort gehalt verguetung urlaub unterstuetzung mitarbeit mitwirkung durchfuehrung
erstellung aufbau begleitung weiterentwicklung entwicklung umsetzung einsatz verantwortung basis grundlage
vorteil vorteile plus bonus chance chancen perspektive perspektiven karriere teil ziel ziele zukunft welt menschen
mensch person personen alltag wert werte kultur atmosphaere homeoffice office remote vollzeit teilzeit
festanstellung beginn eintritt eintrittstermin start zeitpunkt sinne form fall herausforderung herausforderungen
angebot benefits anstellung vertrag kontakt ansprechpartner ansprechpartnerin stellenanzeige anzeige
ausschreibung lebenslauf anschreiben zeugnisse unterlagen gehaltsvorstellung kuendigungsfrist mwd uebernahme
vielzahl reihe mix kombination umgang einblick einblicke einarbeitung schwerpunkt schwerpunkte hand haende
weiteres weitere sonstiges zusatz neues neue bedarf qualifikation qualifikationen definition sicherstellung
bezug system systeme systems inhalt inhalte master bachelor diplom promotion studiengang hochschule universitaet
level first second
""".split())
SOFT_NOUNS = frozenset(stem(word) for word in """
teamfaehigkeit kommunikationsfaehigkeit kommunikationsstaerke kommunikation zusammenarbeit eigeninitiative
selbststaendigkeit zuverlaessigkeit sorgfalt belastbarkeit flexibilitaet engagement organisationstalent
organisationsfaehigkeit arbeitsweise denkvermoegen denken verstaendnis affinitaet lernbereitschaft neugier
problemloesungskompetenz durchsetzungsvermoegen ueberzeugungskraft kundenorientierung dienstleistungsorientierung
teamgeist empathie kreativitaet offenheit genauigkeit hands mentalitaet kommunikationsgeschick auffassungsgabe
teamplayer sozialkompetenz
""".split())
SENIORITY = {"junior", "senior", "lead", "head", "principal", "chief", "leitend", "leitender", "leitende", "trainee",
             "werkstudent", "werkstudentin", "praktikant", "praktikantin", "praktikum", "intern", "internship",
             "student", "studentin", "working", "werkstudierende", "mitarbeiterin", "mitarbeiter"}
# Adjective endings: a capitalised word that starts a sentence and ends like this is no noun ("Abgeschlossenes").
ADJECTIVE = re.compile(r"(?:isch|lich|ig|bar|iert|sam|haft|los|ell|al|iv|end|ent|ant|ier|ert|oren|ossen|ahren|"
                       r"etzt|aendig|staendig|eigen|fliessend|sicher|fundiert|einschlaegig|mehrjaehrig|erst|gut|"
                       r"hoh|gross|neu|stark|ausgepraegt|ausgezeichnet|exzellent)(?:e|es|er|en|em)?$")
ADVERBS = {"idealerweise", "gerne", "gern", "zudem", "ausserdem", "insbesondere", "vorzugsweise", "bestenfalls",
           "selbstverstaendlich", "natuerlich", "sehr", "erste", "ersten", "erstes", "gute", "guter", "gutes",
           "sichere", "sicherer", "sicheres", "mehrjaehrige", "mehrjaehriger", "abgeschlossene", "abgeschlossenes",
           "abgeschlossener", "fundierte", "fundiertes", "fundierter", "ausgepraegte", "ausgepraegtes", "hohe",
           "hohes", "hoher", "starke", "starkes", "selbststaendige", "selbststaendiges", "strukturierte",
           "strukturiertes", "analytische", "analytisches", "eigenverantwortliche", "eigenverantwortliches",
           "einschlaegige", "verhandlungssichere", "fliessende", "exzellente", "teamorientierte", "kommunikative",
           "souveraene", "sorgfaeltige", "zuverlaessige", "freundliches", "offenes", "motivierte", "engagierte"}
ENGLISH_STOP = frozenset("""
a an the and or but if of to in on at by for from with without into onto over under about as is are was were be
been being have has had do does did will would shall should can could may might must you your yours we our ours
they their them it its this that these those who whom whose which what where when why how all any both each
few more most other some such no nor not only own same so than too very just also well strong good great
excellent solid deep first new high plus etc including include includes using use used able ability abilities
experience experienced experiences knowledge skill skills year years team teams company role position job
opportunity opportunities work working environment degree similar related field fields equivalent level
proficiency proficient familiarity familiar understanding fluent fluency written spoken language languages
english german french preferably ideally least minimum plus bonus nice have looking seeking join help support
within across like make makes ensure ensuring drive driving based way ways day days part parts kind
build builds building maintain maintaining prepare preparing clean cleaning document documenting develop developing
create creating manage managing deliver delivering own owning analyse analyze analysing analyzing improve improving
design designing implement implementing collaborate collaborating communicate present presenting apply applying
large larger small smaller higher high low new modern complex relevant hands similar fictional company companies
retailers retailer software customers clients holiday holidays hybrid learning budget
""".split())
PHRASE_ADJECTIVES = frozenset(stem(word) for word in """
maschinell maschinelles maschinellem maschinellen statistisch statistische statistischer statistischen statistisches
kuenstlich kuenstliche kuenstlicher kuenstlichen agil agile agilen agiler digital digitale digitalen kaufmaennisch
kaufmaennische kaufmaennischen technisch technische technischen betriebswirtschaftlich betriebswirtschaftliche
betriebswirtschaftlichen quantitativ quantitative quantitativen qualitativ qualitative qualitativen relational
relationale relationalen explorativ explorative explorativen praediktiv praediktive praediktiven
""".split())
# English phrases kept together ("time series", "computer science").
ENGLISH_PHRASES = frozenset(phrase.strip() for phrase in """
time series|computer science|data science|demand forecasting|supply chain|machine learning|deep learning|data quality|
data analysis|data analytics|data engineering|data visualization|data visualisation|data modeling|data modelling|
project management|product management|process mining|business intelligence|stakeholder management|master data|
key user|customer success|financial reporting|management reporting|statistical analysis|predictive modeling|
predictive modelling|data pipelines|data warehouse
""".replace("\n", "").split("|"))
STRONG_ENGLISH = frozenset("""
reporting controlling analytics analyst scientist engineer forecasting marketing sales finance operations governance
dashboard dashboards insights visualization visualisation planning stakeholder stakeholders consultant developer
excellence warehouse
""".split())
EXTRA_TOOLS = ("microsoft dynamics 365",)
TITLE_HEADS_EN = frozenset({"analyst", "scientist", "engineer", "manager", "consultant", "developer", "architect",
                            "specialist", "owner", "lead"})
# English words that German ads write with a capital letter and that are no term ("First- und Second-Level").
ENGLISH_IN_GERMAN = frozenset({"first", "second", "third", "level", "plus", "bonus", "hands", "nice", "have", "must",
                               "new", "good", "skills", "know", "how", "mindset", "the", "and", "of", "for"})
# English words that join with their capitalised neighbours into one term in German ads ("Data Science").
ENGLISH_TERMS = frozenset("""
data science scientist analyst analytics analysis business intelligence machine learning deep engineer engineering
management manager project product owner process mining customer success supply chain operations quality
reporting controlling marketing sales performance cloud platform developer consultant digital finance financial
risk insights insight dashboard dashboards visualization visualisation governance office excellence planning
demand forecasting real estate human resources artificial intelligence big lake warehouse warehousing
pipeline pipelines modeling modelling engineering lifecycle stakeholder stakeholders key user account bi
""".split())
LANGUAGE_NAMES = {
    "deutsch": "Deutsch", "german": "Deutsch", "englisch": "Englisch", "english": "Englisch",
    "franzoesisch": "Französisch", "french": "Französisch", "spanisch": "Spanisch", "spanish": "Spanisch",
    "italienisch": "Italienisch", "italian": "Italienisch", "niederlaendisch": "Niederländisch", "dutch": "Niederländisch",
    "polnisch": "Polnisch", "polish": "Polnisch", "tuerkisch": "Türkisch", "turkish": "Türkisch",
    "russisch": "Russisch", "russian": "Russisch", "chinesisch": "Chinesisch", "chinese": "Chinesisch",
    "arabisch": "Arabisch", "arabic": "Arabisch", "portugiesisch": "Portugiesisch", "portuguese": "Portugiesisch",
}
LEVEL_WORDS = (  # folded, most demanding first; written next to a language
    ("muttersprach", "Muttersprache"), ("native", "Muttersprache"), ("verhandlungssicher", "C1"),
    ("fliessend", "C1"), ("fluent", "C1"), ("sehr gut", "C1"), ("excellent", "C1"), ("gut", "B2"), ("good", "B2"),
    ("grundkenntnis", "A2"), ("basic", "A2"),
)
LEVEL = re.compile(r"\b([ABC][12])\b")
DEGREE_WORDS = re.compile(_p(r"\b(?:studium|studiums|studiengang|hochschulabschluss|hochschulstudium|universitätsstudium|"
                             r"master\w*|bachelor\w*|diplom\w*|promotion|doktor\w*|abschluss|degree|msc|bsc|"
                             r"ausbildung|berufsausbildung)\b"), re.IGNORECASE)
DEGREE_LEVELS = (("doctorate", r"promotion|doktor|phd|ph\.d"), ("master", r"master|m\.?\s?sc|msc|diplom"),
                 ("bachelor", r"bachelor|b\.?\s?sc|bsc"), ("vocational", r"ausbildung"))
YEARS = re.compile(r"(?:(?:mindestens|min\.?|mehr als|über|ueber|at least|over)\s+)?(\d{1,2})\s*\+?\s*"
                   r"(?:jahre|jahren|jährige|jaehrige|years?)\b", re.IGNORECASE)
YEAR_WORDS = {"ein": 1, "einem": 1, "einjaehrige": 1, "zwei": 2, "zweijaehrige": 2, "drei": 3, "dreijaehrige": 3,
              "vier": 4, "fuenf": 5, "mehrjaehrige": 3, "mehrjaehriger": 3, "mehrjaehrigen": 3, "langjaehrige": 5,
              "langjaehriger": 5, "langjaehrigen": 5}
# Nouns that are common in ads and are split into parts ("Vertriebs|daten") when a compound is not in the ad.
BASE_NOUNS = frozenset(stem(fold(word)) for word in """
Daten Analyse Bericht Prozess Projekt Qualität Kunde Kunden Vertrieb Markt Modell Steuerung Planung Management
Kennzahl Kennzahlen System Stamm Lieferant Material Einkauf Logistik Lager Produkt Finanz Finanzen Controlling
Auswertung Prüfung Sicherung Optimierung Koordination Dokumentation Visualisierung Prognose Absatz Nachfrage Zeit
Reihe Statistik Befragung Gewichtung Anwender Support Schulung Test Release Geschäft Betrieb Organisation
Kommunikation Stärke Arbeit Stakeholder Anforderung Schnittstelle Verbesserung Ablauf Struktur Bank Quelle
Monitoring Pflege Bereinigung Aufbereitung Satz Sätze Automatisierung Fach Abteilung Leitung Führung Personal
Rechnung Rechnungswesen Buchhaltung Kosten Preis Umsatz Ergebnis Vorhersage Lernen Methode Methoden Verfahren
Hochrechnung Stichprobe Forschung Lehre Vermittlung Tutorium Tutorien Übung Übungen Lagerstandort Standorte
Bestand Bestände Plan Pläne Werk Produktion Fertigung Wartung Service Beratung Strategie Portfolio Risiko Audit
Revision Recht Vertrag Verträge Personal Recruiting Marketing Kampagne Kampagnen Kanal Kanäle Web Shop
Behandlung Versorgung Patient Patienten Betreuung Begleitung Station Dienst Kasse Ware Waren Verkauf Handel Holz
Montage Werkstatt Büro Verwaltung Auftrag Aufträge Angebot Angebote Termin Termine Text Texte Redaktion Ausstellung
Sammlung Archiv Veranstaltung Veranstaltungen Bildung Unterricht Gast Gäste Küche Reinigung Transport Fahrzeug
""".split())
_EMAIL_URL = re.compile(r"\S+@\S+|https?://\S+|www\.\S+")
_SENTENCE = re.compile(r"(?<=[.!?;])\s+(?=[\"'(]?[A-ZÄÖÜ0-9])")


def _fold1(text: str) -> str:
    """Lower case with ä->a, ö->o, ü->u, ß->s: one character for one, so positions stay the same."""
    out = []
    for char in text:
        lower = char.lower()
        lower = lower if len(lower) == 1 else char
        out.append({"ä": "a", "ö": "o", "ü": "u", "ß": "s"}.get(lower, lower))
    return "".join(out)


@dataclass
class Item:
    text: str
    section: str        # tasks, must, nice, body
    priority: str       # task, must, nice, body
    terms: list[str] = field(default_factory=list)  # requirement keys found in the item


@dataclass
class Requirement:
    term: str           # as first written ("Datenqualität", "Power BI")
    key: str            # identity: "tool:powerbi" or the noun's folded stem ("datenqualitaet")
    kind: str           # tool, concept, field, soft
    priority: str       # must, title, task, nice, body (the strongest it has)
    weight: float
    mentions: int = 1
    sources: list[str] = field(default_factory=list)
    stems: tuple[str, ...] = ()   # folded stems of the term's words
    parts: tuple[str, ...] = ()   # compound parts of its last word ("vertrieb", "daten"); empty when not split

    @property
    def is_must(self) -> bool:
        return self.priority in {"must", "title"}


@dataclass
class Matrix:
    title: str = ""
    employer: str = ""
    language: str = "de"
    structure: str = "sections"   # "sections" or "flat" (no heading recognised)
    sections: dict[str, list[str]] = field(default_factory=dict)
    items: list[Item] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    languages: list[dict[str, str]] = field(default_factory=list)
    degree: dict[str, Any] = field(default_factory=dict)
    years: int | None = None
    phrases: list[str] = field(default_factory=list)   # the ad's own 2- and 3-word phrases (folded), for wording

    def get(self, key: str) -> Requirement | None:
        return next((item for item in self.requirements if item.key == key), None)

    def musts(self) -> list[Requirement]:
        return [item for item in self.requirements if item.is_must]

    def tools(self) -> list[Requirement]:
        return [item for item in self.requirements if item.kind == "tool"]

    def terms(self, *priorities: str) -> list[str]:
        return [item.term for item in self.requirements if not priorities or item.priority in priorities]

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["requirements"] = [{key: value for key, value in item.items() if key not in {"stems", "parts"}}
                                for item in data["requirements"]]
        return data


# ------------------------------------------------------------------------------------------------- sections


def strip_gender(title: str) -> str:
    return " ".join(GENDER.sub(" ", str(title or "")).split()).strip(" -–,")


def _heading(line: str, *, flat: bool = False) -> tuple[str, str] | None:
    """(section, rest of the line) when the line starts with a heading. ``flat``: the line was cut at a heading of
    an ad on one line, so the content after it belongs to that heading."""
    probe = _MARKUP.sub("", _BULLET.sub("", line)).strip()
    folded = _fold1(probe)
    for name, pattern in _HEADING:
        match = pattern.match(folded) if not flat else re.compile(rf"^\s*(?:{dict(HEADINGS)[name]})\b", re.IGNORECASE).match(folded)
        if not match:
            continue
        rest = probe[match.end():].strip(" :-–")
        if flat:
            return name, rest
        # A heading is short, or it ends with a colon and the content follows on the same line.
        if not rest and len(probe.split()) <= 9:
            return name, ""
        if folded[: match.end()].rstrip().endswith(":") or (match.end() < len(folded) and ":" in folded[: match.end() + 1]):
            return name, rest
        if len(probe.split()) <= 6 and not rest.endswith((".", "!")):
            return name, rest
    return None


def _inline_breaks(text: str) -> str:
    """Put a heading that stands inside running text before a colon on a line of its own."""
    folded = _fold1(text)
    cuts = []
    for match in _INLINE.finditer(folded):
        # A pattern may begin with optional words and spaces: the heading starts at its first letter.
        start, end = match.start() + len(match.group(0)) - len(match.group(0).lstrip()), match.end()
        after = folded[end:end + 3]
        if not re.match(r"\s*:", after):
            continue
        before = folded[max(0, start - 2):start]
        if start == 0 or "\n" in before or re.search(r"[.!?;)]\s*$", folded[max(0, start - 3):start]):
            cuts.append(start)
    if not cuts:
        return text
    pieces, last = [], 0
    for cut in cuts:
        pieces.append(text[last:cut])
        last = cut
    pieces.append(text[last:])
    return "\n".join(piece.strip() for piece in pieces if piece.strip())


def _split_items(line: str) -> list[str]:
    """One item per sentence; a long line made of a list after a heading is split at semicolons and commas."""
    line = _MARKUP.sub("", _BULLET.sub("", line)).strip()
    if not line:
        return []
    parts = [part.strip() for part in _SENTENCE.split(line) if part.strip()]
    items: list[str] = []
    for part in parts:
        for piece in (piece.strip() for piece in re.split(r"\s*;\s*", part)):
            if not piece:
                continue
            # A list written as one sentence ("Studium der Statistik, sehr gute Kenntnisse in R, SPSS ist von
            # Vorteil, ...") gives one item per entry, so each entry's own cue decides its priority. Commas inside
            # brackets stay ("Python (pandas, scikit-learn)").
            commas = _top_level_commas(piece)
            if len(commas) >= 3 or (commas and len(piece.split()) > 25):
                bounds = [0, *[position + 1 for position in commas], len(piece) + 1]
                items.extend(piece[start:end - 1].strip(" .") for start, end in zip(bounds, bounds[1:])
                             if piece[start:end - 1].strip(" ."))
            else:
                items.append(piece)
    return items


def _top_level_commas(text: str) -> list[int]:
    depth, found = 0, []
    for position, char in enumerate(text):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            found.append(position)
    return found


_ELLIPSIS = re.compile(r"\b([A-ZÄÖÜ][a-zäöüß]{2,})-\s+(und|oder|sowie|bzw\.?)\s+([A-ZÄÖÜ][a-zäöüß]{3,})(?![-\w])")


def _head(word: str, known: set[str] | frozenset[str]) -> str:
    """The second word without its first part: "Lieferantenstammdaten" -> "stammdaten", "Kundendaten" -> "daten"."""
    folded = fold(word)
    for cut in range(3, len(folded) - 3):
        left = folded[:cut]
        for linker in ("", "s", "es", "n", "en", "e"):
            base = left[: len(left) - len(linker)] if linker and left.endswith(linker) else ("" if linker else left)
            if len(base) < 3 or (stem(base) not in known and base not in known):
                continue
            rest = folded[cut:]
            if stem(rest) in known or rest in known or split_compound(rest, known):
                return word[cut:]
    # The first part is no known word ("Behandlungspflege", "Ausstellungstexte"): the longest known last part is the
    # head, so "Grund- und Behandlungspflege" still reads "Grundpflege und Behandlungspflege".
    for cut in range(3, len(folded) - 3):
        rest = folded[cut:]
        if len(rest) >= 4 and (stem(rest) in known or rest in known):
            return word[cut:]
    return ""


def expand_ellipsis(text: str, known: set[str] | frozenset[str]) -> str:
    """"Vertriebs- und Kundendaten" -> "Vertriebsdaten und Kundendaten": the first word takes the second's head."""
    def replace(match: re.Match) -> str:
        first, joiner, second = match.group(1), match.group(2), match.group(3)
        if fold(first) in LANGUAGE_NAMES:
            return match.group(0)
        head = _head(second, known)
        return f"{first}{head} {joiner} {second}" if len(head) >= 4 else match.group(0)
    return _ELLIPSIS.sub(replace, text)


# Words that start a list entry in an ad written on one line (the app's workbook keeps ads on one line, so lists lose
# their line breaks and often their bullets): "... mit SQL und Python Aufbau von Dashboards ... Erfahrung mit ...".
STARTERS = frozenset("""
erfahrung erfahrungen kenntnisse kenntnis sehr gute guter gutes erste ersten erster abgeschlossenes abgeschlossene
abgeschlossener studium ausbildung sicherer sichere sicheres analytisches analytische analytischer strukturierte
strukturiertes strukturierter eine ein idealerweise fliessende fliessendes fliessender mindestens mehrjaehrige
mehrjaehriger mehrjaehriges fundierte fundiertes fundierter hohe hohes hoher ausgepraegte ausgepraegtes ausgepraegter
selbststaendige selbststaendiges eigenverantwortliche eigenverantwortliches freude spass interesse begeisterung
teamfaehigkeit kommunikationsstaerke kommunikationsfaehigkeit deutschkenntnisse englischkenntnisse
verhandlungssichere sorgfaeltige master bachelor hochschulabschluss aufbereitung aufbau analyse analysen erstellung
definition sicherstellung pflege betreuung mitarbeit unterstuetzung entwicklung durchfuehrung koordination planung
steuerung optimierung dokumentation konzeption begleitung weiterentwicklung praesentation evaluation
automatisierung ansprechpartner ansprechpartnerin umsetzung beratung schulung du
experience degree good strong fluent knowledge build prepare work document nice
""".split())
HEADING_MARK = "\x01"
HEADING_WORDS = {"wunschenswert", "wuenschenswert", "pluspunkte", "bonuspunkte", "benefits", "stellenbeschreibung",
                 "verantwortlichkeiten", "anforderungsprofil", "muss-anforderungen", "kann-anforderungen", "nice to have",
                 "nice-to-have", "responsibilities", "requirements", "qualifications"}
_FLAT_BULLET = re.compile(r"\s(?:[-*•·▪►▸‣✓✔○●◦]|\d{1,2}\.)\s+(?=[A-ZÄÖÜ0-9])")


def _flat_breaks(text: str) -> str:
    """Line breaks for an ad on one line: before headings written as headings (capital letter, content after them)
    and before inline bullets."""
    folded = _fold1(text)
    cuts = {0}
    headings: set[int] = set()
    for match in _INLINE.finditer(folded):
        # A pattern may begin with optional words and spaces: the heading starts at its first letter.
        start, end = match.start() + len(match.group(0)) - len(match.group(0).lstrip()), match.end()
        if start and folded[start - 1] not in " \t":
            continue
        if not text[start:start + 1].isupper() or (end < len(folded) and folded[end].isalnum()):
            continue
        colon = text[end:end + 2].strip().startswith(":")
        after = text[end:end + 4].lstrip(" :-–*•")
        if not (after[:1].isupper() or after[:1].isdigit() or colon):
            continue
        # A heading of one word is also a common noun ("eine vergleichbare Qualifikation"): only after a full stop,
        # at the start or before a colon, unless the word is a heading word only ("Wünschenswert", "Benefits").
        word = folded[start:end].strip()
        if len(word.split()) == 1 and word not in HEADING_WORDS and not colon and start \
                and not re.search(r"[.!?:)]\s*$", text[:start]):
            continue
        cuts.add(start)
        headings.add(start)
    for match in _FLAT_BULLET.finditer(text):
        cuts.add(match.start() + 1)
    bounds = sorted(cuts) + [len(text)]
    # A line cut at a heading starts with HEADING_MARK, so only those lines are read as headings with content.
    return "\n".join((HEADING_MARK if start in headings else "") + text[start:end].strip()
                     for start, end in zip(bounds, bounds[1:]) if text[start:end].strip())


def _starter_split(line: str) -> list[str]:
    """A long line of a task or requirement section without punctuation, cut where a new entry starts."""
    toks = tokens(line)
    if len(toks) < 14 or re.search(r"[.;]\s+[A-ZÄÖÜ]", line):
        return [line]
    cuts = [0]
    folded = [token.folded for token in toks]
    inside: set[int] = set()  # never cut inside a tool's name ("Power BI")
    for parts, _ in _catalogue(()):
        if len(parts) < 2:
            break
        for start in range(len(toks) - len(parts) + 1):
            if tuple(folded[start:start + len(parts)]) == parts:
                inside.update(range(start + 1, start + len(parts)))
    for index in range(3, len(toks)):
        token, previous = toks[index], toks[index - 1]
        if index in inside:
            continue
        # "... Erfahrung mit Tableau Python ist ein Plus": the subject of a nice-to-have clause starts an entry.
        following = [value.folded for value in toks[index + 1:index + 5]]
        subject = token.text[:1].isupper() and any(word in {"ist", "sind", "waere", "waeren"} for word in following[:3]) \
            and NICE_CUES.search(_fold1(line[token.start:token.start + 80]))
        if subject and previous.folded not in FUNCTION_WORDS and "-" not in line[previous.end:token.start]:
            cuts.append(token.start)
            continue
        if not token.text[:1].isupper() or token.folded not in STARTERS:
            continue
        gap = line[previous.end:token.start]
        if "-" in gap or previous.folded in FUNCTION_WORDS or index - next(
                position for position, value in enumerate(toks) if value.start >= cuts[-1]) < 3:
            continue
        cuts.append(token.start)
    if len(cuts) == 1:
        return [line]
    bounds = cuts + [len(line)]
    return [line[start:end].strip(" ,") for start, end in zip(bounds, bounds[1:]) if line[start:end].strip(" ,")]


def sections(text: str) -> tuple[dict[str, list[str]], str]:
    """The ad's lines by section, and "sections" or "flat" (no heading found)."""
    found: dict[str, list[str]] = {}
    current = "body"
    seen_heading = False
    source = _EMAIL_URL.sub(" ", clean(text).replace("\r", "\n"))
    one_line = source.count("\n") < 3 and len(source.split()) >= 8
    if one_line:
        source = _flat_breaks(" ".join(source.split()))
    for raw in _inline_breaks(source).split("\n"):
        line = raw.strip()
        if not line:
            continue
        marked = line.startswith(HEADING_MARK)
        line = line.lstrip(HEADING_MARK).strip()
        heading = _heading(line) or (_heading(line, flat=True) if marked else None)
        if heading:
            current, rest = heading
            seen_heading = True
            if not rest:
                continue
            line = rest
        items = _split_items(line)
        if one_line and current in {"tasks", "must", "nice", "body"}:
            items = [piece for item in items for piece in _starter_split(item)]
        found.setdefault(current, []).extend(items)
    return found, ("sections" if seen_heading else "flat")


# ------------------------------------------------------------------------------------------------- terms


_CATALOGUES: dict[tuple[str, ...], list[tuple[tuple[str, ...], str]]] = {}


def _catalogue(extra: Iterable[str]) -> list[tuple[tuple[str, ...], str]]:
    """Tool names as folded token tuples, longest first (cached per set of extra names)."""
    key = tuple(sorted({fold(name) for name in extra if str(name).strip()}))
    if key not in _CATALOGUES:
        _CATALOGUES[key] = _build_catalogue(key)
    return _CATALOGUES[key]


def _build_catalogue(extra: Iterable[str]) -> list[tuple[tuple[str, ...], str]]:
    from .evidence import TOOLS
    names = {fold(name) for name in (*TOOLS, *EXTRA_TOOLS)} | {fold(name) for name in extra if str(name).strip()}
    seen: set[tuple[str, ...]] = set()
    entries = []
    for name in sorted(names):
        parts = tuple(token.folded for token in tokens(name))
        if parts and parts not in seen:
            seen.add(parts)
            entries.append((parts, name))
    entries.sort(key=lambda entry: (-len(entry[0]), entry[1]))
    return entries


def _english(text: str) -> bool:
    words = [token.folded for token in tokens(clean(text))]
    english = sum(word in {"the", "and", "you", "your", "with", "for", "our", "we", "of", "to", "in", "are"} for word in words)
    german = sum(word in {"der", "die", "das", "und", "sie", "ihre", "mit", "fuer", "von", "wir", "du", "ist"} for word in words)
    return english > german


def _tool_display(name: str, written: str) -> str:
    from .evidence import CASE_SENSITIVE_TOOLS
    if name in CASE_SENSITIVE_TOOLS:
        return CASE_SENSITIVE_TOOLS[name]
    return written if any(char.isupper() for char in written) else name


@dataclass
class _Term:
    term: str
    key: str
    kind: str
    stems: tuple[str, ...]


def _languages(item: str) -> list[dict[str, str]]:
    """Languages an item asks for, each with the level written in its own clause ("C1", "fließend", "gute")."""
    found: dict[str, dict[str, str]] = {}
    carried = ""  # "gute Deutsch- und Englischkenntnisse": the level before the hyphen holds for both
    for clause in re.split(r",|;|\bund\b|\bsowie\b|\boder\b|\band\b|\bor\b", clean(item)):
        folded = fold(clause)
        names = []
        for token in tokens(clause):
            word = token.folded
            name = next((LANGUAGE_NAMES[key] for key in LANGUAGE_NAMES if word.startswith(key)), "")
            if name and (word in LANGUAGE_NAMES or word.endswith(("kenntnisse", "kenntnis"))):
                names.append(name)
        if not names:
            continue
        match = LEVEL.search(clause)
        level = match.group(1).upper() if match else next((value for word, value in LEVEL_WORDS if word in folded), "")
        level, carried = level or carried, (level or carried) if clause.rstrip().endswith("-") else ""
        for name in names:
            entry = found.setdefault(name, {"language": name, "level": ""})
            entry["level"] = entry["level"] or level
    return list(found.values())


def terms_of(text: str, *, catalogue: Sequence[tuple[tuple[str, ...], str]], english: bool = False) -> list[_Term]:
    """The terms of one item, in order: tools where they stand, then nouns and phrases."""
    from .evidence import CASE_SENSITIVE_TOOLS, tool_key
    source = clean(text)
    toks = tokens(source)
    folded = [token.folded for token in toks]
    used = [False] * len(toks)
    found: list[tuple[int, _Term]] = []
    for parts, name in catalogue:
        size = len(parts)
        for index in range(len(toks) - size + 1):
            if any(used[index:index + size]) or tuple(folded[index:index + size]) != parts:
                continue
            written = source[toks[index].start:toks[index + size - 1].end]
            if name in CASE_SENSITIVE_TOOLS and written != CASE_SENSITIVE_TOOLS[name]:
                continue
            if name == "r" and not re.search(r"(?:\b(?:in|mit|und|sowie|oder|or|and)\s+R\b|\bR\s*(?:,|und|oder|sowie|\)|-|/))",
                                             source[max(0, toks[index].start - 8):toks[index].end + 9]):
                continue
            for position in range(index, index + size):
                used[position] = True
            found.append((index, _Term(_tool_display(name, written), f"tool:{tool_key(name)}", "tool", tuple(parts))))
    # Language names, levels and numbers are read apart; they are no terms.
    for index, token in enumerate(toks):
        if any(token.folded.startswith(key) for key in LANGUAGE_NAMES) and (
                token.folded in LANGUAGE_NAMES or token.folded.endswith(("kenntnisse", "kenntnis"))):
            used[index] = True
        if LEVEL.fullmatch(token.text) or token.text.isdigit():
            used[index] = True
    degree_item = bool(DEGREE_WORDS.search(source))

    def joined(index: int) -> bool:
        """The token follows the previous one directly or with a hyphen ("Operations-Team")."""
        return index > 0 and source[toks[index - 1].end:toks[index].start].strip() in {"", "-"}

    index = 0
    while index < len(toks):
        token = toks[index]
        word = token.folded
        if used[index]:
            index += 1
            continue
        if english:
            if word in ENGLISH_STOP or len(word) < 3 or word.isdigit() or word in SENIORITY:
                index += 1
                continue
            following = toks[index + 1].folded if index + 1 < len(toks) and not used[index + 1] else ""
            if following and f"{word} {following}" in ENGLISH_PHRASES:
                phrase = source[token.start:toks[index + 1].end]
                found.append((index, _Term(phrase, f"{stem(word)} {stem(following)}", "concept",
                                           (stem(word), stem(following)))))
                index += 2
                continue
            found.append((index, _Term(token.text, stem(word), "field" if degree_item else "concept", (stem(word),))))
            index += 1
            continue
        capital = token.text[:1].isupper()
        if not capital or word in FUNCTION_WORDS or len(word) < 2 or word in ENGLISH_IN_GERMAN:
            # An adjective that belongs to the noun after it is kept with it: "maschinelles Lernen".
            if not capital and stem(word) in PHRASE_ADJECTIVES and index + 1 < len(toks) and not used[index + 1] \
                    and toks[index + 1].text[:1].isupper() and stem(toks[index + 1].folded) not in GENERIC_NOUNS:
                noun = toks[index + 1]
                found.append((index, _Term(f"{token.text} {noun.text}", f"{stem(word)} {stem(noun.folded)}", "concept",
                                           (stem(word), stem(noun.folded)))))
                used[index + 1] = True
                index += 2
                continue
            index += 1
            continue
        # Capitalised English words in a row are one term ("Business Intelligence", "Reporting Analyst"); the
        # strong ones also count on their own ("Reporting", "Controlling").
        run = index
        while run < len(toks) and not used[run] and toks[run].text[:1].isupper() and toks[run].folded in ENGLISH_TERMS \
                and (run == index or joined(run)):
            run += 1
        if run - index >= 2:
            kept = [position for position in range(index, run) if toks[position].folded not in SENIORITY]
            pairs = [kept] if len(kept) == 2 else [
                [first, second] for first, second in zip(kept, kept[1:])
                if f"{toks[first].folded} {toks[second].folded}" in ENGLISH_PHRASES or toks[second].folded in TITLE_HEADS_EN]
            for group in pairs:
                words = [toks[position].folded for position in group]
                phrase = " ".join(toks[position].text for position in group)
                found.append((group[0], _Term(phrase, " ".join(stem(word) for word in words), "concept",
                                              tuple(stem(word) for word in words))))
            for position in range(index, run):
                if toks[position].folded in STRONG_ENGLISH:
                    found.append((position, _Term(toks[position].text, stem(toks[position].folded), "concept",
                                                  (stem(toks[position].folded),))))
            index = run
            continue
        first = index == 0 or re.search(r"[.!?:;•]\s*$", source[max(0, token.start - 3):token.start]) is not None
        following = toks[index + 1] if index + 1 < len(toks) else None
        if first and (word in ADVERBS or (ADJECTIVE.search(word) and following is not None and following.text[:1].isupper())):
            index += 1
            continue
        key = stem(word)
        if key in GENERIC_NOUNS or word in SENIORITY or key in SENIORITY or (len(word) < 3 and not token.text.isupper()):
            index += 1
            continue
        kind = "soft" if key in SOFT_NOUNS or any(key.endswith(soft) for soft in SOFT_NOUNS if len(soft) > 6) else (
            "field" if degree_item else "concept")
        previous = toks[index - 1] if index > 0 else None
        if previous is not None and not used[index - 1] and not previous.text[:1].isupper() \
                and previous.folded not in FUNCTION_WORDS and kind == "soft" and ADJECTIVE.search(previous.folded):
            # An adjective before a soft-skill noun belongs to it: "strukturierte Arbeitsweise".
            found.append((index - 1, _Term(f"{previous.text} {token.text}", f"{stem(previous.folded)} {key}", "soft",
                                           (stem(previous.folded), key))))
        else:
            found.append((index, _Term(token.text, key, kind, (key,))))
        index += 1
    return [term for _, term in sorted(found, key=lambda pair: pair[0])]


# ------------------------------------------------------------------------------------------------- matrix


def build(
    ad: str, title: str = "", employer: str = "", *, tools: Iterable[str] = (),
) -> Matrix:
    """The requirement matrix of one ad. ``tools`` adds the person's own tool names to the catalogue."""
    text = str(ad or "")
    title_text = strip_gender(title)
    english = _english(text)
    found, structure = sections(text)
    if structure == "sections" and not any(found.get(name) for name in ("tasks", "must", "nice")):
        # Headings were found, but none for tasks or requirements (an employer's own wording after "Über uns"):
        # read everything except the offer as an ad without headings, so its tools and terms are not lost.
        kept = [line for name, lines in found.items() if name in {"about", "body"} for line in lines]
        if kept:
            found = {**{name: lines for name, lines in found.items() if name not in {"about", "body"}}, "body": kept}
            structure = "flat"
    matrix = Matrix(title=title_text, employer=str(employer or ""), language="en" if english else "de",
                    structure=structure, sections=found)
    catalogue = _catalogue(tools)
    known = set(BASE_NOUNS)
    for token in tokens(clean(f"{text} {title_text}")):
        if len(token.folded) >= 3:
            known.add(token.stem)
    accumulated: dict[str, Requirement] = {}
    body_weight = PRIORITY_WEIGHT["body"] if structure == "sections" else 0.6

    def add(term: _Term, priority: str, source: str) -> None:
        if not term.key.strip():
            return
        weight = (body_weight if priority == "body" else PRIORITY_WEIGHT[priority]) * KIND_FACTOR[term.kind]
        existing = accumulated.get(term.key)
        if existing is None:
            parts = split_compound(term.stems[-1], known) if term.kind != "tool" and term.stems else ()
            accumulated[term.key] = Requirement(term.term, term.key, term.kind, priority, round(weight, 4), 1,
                                                [source[:220]], term.stems, parts)
            return
        existing.mentions += 1
        if len(existing.sources) < 4 and source[:220] not in existing.sources:
            existing.sources.append(source[:220])
        if STRENGTH[priority] > STRENGTH[existing.priority]:
            existing.priority = priority
        existing.weight = max(existing.weight, round(weight, 4))

    for term in terms_of(title_text, catalogue=catalogue, english=_english(title_text) and english):
        if term.kind == "field":
            term = _Term(term.term, term.key, "concept", term.stems)
        add(term, "title", title_text)
    for section, lines in found.items():
        if section not in READ:
            continue
        for line in lines:
            priority = READ[section]
            if section in {"must", "body", "tasks"} and NICE_CUES.search(_fold1(line)):
                priority = "nice"
            elif section == "nice" and MUST_CUES.search(_fold1(line)):
                priority = "must"
            item = Item(line, section, priority)
            expanded = expand_ellipsis(_without(line, employer), known)
            for term in terms_of(expanded, catalogue=catalogue, english=english):
                add(term, priority, line)
                if term.key not in item.terms:
                    item.terms.append(term.key)
            matrix.items.append(item)
            for language in _languages(line):
                if all(entry["language"] != language["language"] for entry in matrix.languages):
                    matrix.languages.append({**language, "priority": priority})
            if DEGREE_WORDS.search(line) and not matrix.degree:
                folded = fold(line)
                level = next((name for name, pattern in DEGREE_LEVELS if re.search(pattern, folded)), "")
                fields = [term.term for term in terms_of(expanded, catalogue=catalogue, english=english) if term.kind == "field"]
                matrix.degree = {"level": level, "fields": fields, "text": line[:220], "priority": priority}
            years = YEARS.search(line)
            if years and matrix.years is None:
                matrix.years = int(years.group(1))
            elif matrix.years is None:
                line_tokens = tokens(clean(line))
                for position, token in enumerate(line_tokens):
                    following = line_tokens[position + 1].folded if position + 1 < len(line_tokens) else ""
                    if token.folded in YEAR_WORDS and ("jaehrig" in token.folded or following.startswith("jahr")) \
                            and re.search(r"(?:jahr|berufserfahrung|erfahrung)", fold(line)):
                        matrix.years = YEAR_WORDS[token.folded]
                        break
    phrases: set[str] = set()
    for item in matrix.items:
        if item.priority in {"task", "must", "nice"}:
            phrases |= phrases_of(item.text)
    matrix.phrases = sorted(phrases)
    for requirement in accumulated.values():
        emphasis = 1.0 + 0.25 * min(requirement.mentions - 1, 4)
        requirement.weight = round(requirement.weight * emphasis, 4)
    matrix.requirements = sorted(accumulated.values(), key=lambda item: (-item.weight, item.term.casefold()))
    return matrix


def _without(line: str, employer: str) -> str:
    """The line with the employer's name blanked out: its words are no requirement ("Lindenhof Marktforschung GmbH")."""
    name = " ".join(str(employer or "").split())
    if len(name) < 3:
        return line
    pattern = re.compile(r"\s+".join(re.escape(part) for part in name.split()), re.IGNORECASE)
    return pattern.sub(lambda match: " " * len(match.group(0)), line)


def phrases_of(text: str) -> set[str]:
    """Folded 2- and 3-word phrases that neither start nor end with a function word ("wiederkehrender berichte")."""
    words = [token.folded for token in tokens(clean(text))]
    found = set()
    for size in (2, 3):
        for start in range(len(words) - size + 1):
            gram = words[start:start + size]
            if gram[0] in FUNCTION_WORDS or gram[-1] in FUNCTION_WORDS or any(len(word) < 2 for word in gram):
                continue
            found.add(" ".join(gram))
    return found


def summary(matrix: Matrix, top: int = 12) -> str:
    """One line per priority for the app and the report: the strongest terms first."""
    lines = []
    for priority, label in (("must", "Must"), ("title", "Title"), ("task", "Tasks"), ("nice", "Nice to have")):
        terms = [item.term for item in matrix.requirements if item.priority == priority][:top]
        if terms:
            lines.append(f"{label}: {', '.join(terms)}")
    if matrix.languages:
        lines.append("Languages: " + ", ".join(f"{entry['language']} {entry['level']}".strip() for entry in matrix.languages))
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------- prompt text

PROMPT_AD_CHARS = 3000  # what a model request gets of the ad (Real Use Fixes, 2026-12-02)
_PROMPT_SECTIONS = (("tasks", "Aufgaben"), ("must", "Anforderungen"), ("nice", "Wünschenswert"))


def compact_ad(text: str, limit: int = PROMPT_AD_CHARS) -> str:
    """The part of an ad a letter or an answer can use: the opening lines, tasks and requirements, at most ``limit``
    characters. Benefits, the company profile and the application process are left out of the request.

    For the prompt only: every check of a generated text still uses the full ad. An ad without headings, or without
    a task or requirement section, is sent as it is (cut at ``limit``).
    """
    raw = clean(str(text or ""))
    if len(raw) <= limit:
        return raw
    found, mode = sections(raw)
    parts = []
    intro = " ".join(found.get("body", []))
    if intro:
        parts.append(intro[:400].rsplit(" ", 1)[0] if len(intro) > 400 else intro)
    for name, title in _PROMPT_SECTIONS:
        if found.get(name):
            parts.append(f"{title}:\n" + "\n".join(f"- {item}" for item in found[name]))
    kept = "\n\n".join(parts)
    if mode != "sections" or not (found.get("tasks") or found.get("must")):
        return raw[:limit]
    return kept[:limit]
