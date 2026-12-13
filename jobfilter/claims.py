"""What a sentence says the person did, and how strongly: the activity rule of the evidence checker.

A text may name only true facts and still overstate them: "habe ich Dashboards entwickelt" where the fact says
"arbeitete an Dashboards mit", or "Meine Kenntnisse in Excel ermöglichen es mir, finanzielle Modelle zu erstellen"
where no fact names models (both written by real Claude Haiku 4.5 on 2026-12-07 and accepted by the checks of that
day). This module reads, with rules and word lists only (no model, no network):

- activities: verbs and the nouns made from them, each with a strength. 1 take part (mitarbeiten, mitwirken,
  unterstützen), 2 do (erstellen, prüfen, aufbauen, pflegen), 3 create or improve (entwickeln, einführen,
  automatisieren, optimieren), 4 lead (leiten, verantworten, führen, koordinieren). Results (senken, steigern,
  verkürzen, sicherstellen, schaffen) are strength 3 of their own family: only a fact with a result backs them.
  German separable verbs are read whole ("baut ... auf", "wirkte ... mit", "führte ... ein").
- parts of a sentence: clauses split at punctuation and at "und", "sowie", "oder" when both sides have an activity,
  so each activity keeps its own objects.
- objects: the content nouns of a part (tools included), without generic words (Erfahrung, Aufgabe, Team), the
  activity nouns themselves and the names of the person's stations.

``evidence._Checker.activities`` uses ``segments`` and ``Profile``: in a letter every part about the person (first
person or a station of theirs, no wish such as "möchte") must rest on facts of the station it names (or of any
station when it names none) that hold every object at the same strength or more. ``ability_claims`` finds claims
of an ability drawn from a fact ("ermöglicht mir", "qualifiziert mich", "fundierte Kenntnisse erworben").
``strongest`` serves the CV line check of ``jobfilter/atswriter.py`` (a reworded line never gets a stronger verb).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from .germantext import Token, clean, fold, split_compound, stem, tokens

SUPPORT, DO, CREATE, LEAD = 1, 2, 3, 4
NAMES = {SUPPORT: "take part", DO: "do", CREATE: "create or improve", LEAD: "lead"}

# (pattern on the folded word, or on particle + word for a separated verb; strength; family)
_LEXICON: list[tuple[str, int, str]] = [
    # take part, support
    (r"mit(ge)?(arbeit|wirk|half|hilf|helf|geholfen|gestalt)\w*|mitarbeit|mitwirkung|mithilfe", SUPPORT, "support"),
    (r"(ge)?unterstuetz\w*|unterstuetzung|beteilig\w*|begleit\w*|hospitier\w*|assistier\w*|zuarbeit\w*", SUPPORT, "support"),
    (r"kennen(ge|zu)?lern\w*|(ge)?sammel\w*|sammlung|arbeit(e|est|et|ete|eten|en)?|gearbeitet", SUPPORT, "support"),
    # do
    (r"erstell\w*|auf(ge)?bau(t|te|ten|en|e|st)?|aufbau|bereinig\w*|(ueber|ge)?pruef(e|t|te|ten|en|st|ung|ungen)?", DO, "do"),
    (r"analys\w*|auswert\w*|(ge)?pfleg\w*|pflege|(ge)?betreu\w*|aufbereit\w*|dokumentier\w*|dokumentation", DO, "do"),
    (r"ab(ge)?stimm\w*|abstimmung|bearbeit\w*|durch(ge)?fuehr\w*|vor(ge)?bereit\w*|vorbereitung|nutz\w*|(ge)?nutzt", DO, "do"),
    (r"anwend\w*|angewend\w*|angewandt|ein(ge)?setz\w*|verwend\w*|versionier\w*|programmier\w*|visualisier\w*", DO, "do"),
    (r"berechn\w*|recherchier\w*|ermittel\w*|(ge)?schrieb\w*|schreib\w*|bewert\w*|ueberwach\w*|kontrollier\w*", DO, "do"),
    (r"erfass\w*|bereitstell\w*|bereit(ge)?stellt|(ge)?test(e|et|ete|eten|en)|praesentier\w*|plan(e|t|te|ten|en)|geplant", DO, "do"),
    (r"(ge)?baut|bau(e|st|te|ten|en)|stimm(e|t|te|ten|en)\b", DO, "do"),
    (r"zusammen(ge)?(fuehr|stell|fass|trag)\w*|zusammenfuehrung|zusammenstellung|nach(ge)?(arbeit|halt|pfleg)\w*", DO, "do"),
    (r"heraus(ge)?(arbeit|fand|find|gefunden)\w*|her(ge)?stell\w*|weiter(ge)?(geb|gab|leit)\w*|zurueck(ge)?meld\w*", DO, "do"),
    # Fix round 2026-12-12: the verbs of a person's own noun lines ("Terminvereinbarung": "vereinbarte Termine").
    (r"(ge)?vereinbar(e|t|te|ten|en|ung|ungen)?|vereinbart", DO, "do"),
    (r"voran(ge)?(treib|trieb|getrieben)\w*|fort(ge)?(fuehr|setz)\w*", CREATE, "create"),
    # create or improve
    (r"(ge)?entwick\w*|entwicklung|konzipier\w*|konzeption|implementier\w*|ein(ge)?fuehr\w*|einfuehrung", CREATE, "create"),
    (r"automatisier\w*|(ge)?gestalt\w*|optimier\w*|verbesser\w*|auf(ge)?setz\w*|etablier\w*|initiier\w*", CREATE, "create"),
    (r"modellier\w*|aus(ge)?bau\w*|organisier\w*|moderier\w*|(ge)?schult|schul(e|te|ten|ung)|trainier\w*", CREATE, "create"),
    (r"design(e|t|te|ten|en)|(ge)?designt|eingericht\w*|ein(ge)?richt(e|et|ete|eten|en)|einrichtung", CREATE, "create"),
    # results
    (r"(ge)?steiger\w*|(ge)?senk\w*|verkuerz\w*|reduzier\w*|(ein)?(ge)?spar(e|t|te|ten|en|st)|erhoeh\w*", CREATE, "result"),
    (r"beschleunig\w*|sicher(ge)?stell\w*|sicher(e|t|te|ten|n)|gesichert|gewaehrleist\w*|(ge)?schaff\w*|schuf\w*", CREATE, "result"),
    (r"erziel\w*|erreich(e|t|te|ten|en)|(ge)?halbier\w*|verdoppel\w*|vermied\w*|vermeid\w*|gewonnen|gewann", CREATE, "result"),
    (r"gewinnung|gewinn(e|t|en)|gewannen", CREATE, "result"),   # "Neukundengewinnung": "gewann Neukunden"
    # lead
    # Instructing others ("leitet Auszubildende an", "Anleitung") is doing, not leading.
    (r"an(ge)?leit\w*|anleitung", DO, "do"),
    (r"leit(e|est|et|ete|eten|en|ung)|geleitet|(ge)?fuehr(e|t|te|ten|en|ung)|verantwort\w*", LEAD, "lead"),
    (r"manag(e|t|te|ten|en|ed)|gemanagt|koordinier\w*|koordination|steuer(e|t|te|ten|n|ung)|gesteuert", LEAD, "lead"),
    (r"verhandel(e|t|te|ten|n)|verhandelt|verhandlung(en)?|(ge)?gruend(e|et|ete|eten|en|ung)|beaufsichtig\w*", LEAD,
     "lead"),
]
_COMPILED = [(re.compile(f"(?:{pattern})"), level, family) for pattern, level, family in _LEXICON]
# Compound nouns whose last part is an activity of strength 3 or 4: "Projektleitung", "Softwareentwicklung".
_HEADS = [("leitung", LEAD), ("leiter", LEAD), ("leiterin", LEAD), ("fuehrung", LEAD), ("verantwortung", LEAD),
          ("steuerung", LEAD), ("koordination", LEAD), ("entwicklung", CREATE), ("optimierung", CREATE),
          ("automatisierung", CREATE), ("konzeption", CREATE), ("einfuehrung", CREATE)]
_NOT_ACTIVITY = {"leitfaden", "fuehrerschein", "gruendlich", "gruendliche", "gruendlichen", "gruendlicher",
                 "arbeitgeber", "arbeitsweise", "arbeitsplatz", "testat", "sicherheit", "sichere", "sicheren",
                 "sicherer", "sicher", "planung", "fuehrend", "fuehrende", "fuehrenden", "fuehrender",
                 "steuern", "nutzer", "nutzern", "nutzen", "pflegeheim", "schule", "schulen", "testen",
                 "analysen", "analyse", "arbeit", "arbeiten", "bauen", "entwickler", "entwicklerin"}
# Adjectives made of an activity ("verhandlungssicher", "entwicklungsstark", "leitungserfahren") describe, not claim:
# the ability rule and the language rule read them.
_QUALITY_ENDINGS = ("sicher", "faehig", "stark", "erfahren", "orientiert", "affin", "freudig", "bereit")
# Words that are activities only as a verb, never as the noun of the same letters ("die Analyse" is the subject's
# field, "analysierte" an activity): "analyse" and "arbeiten" above are kept out of the noun reading on purpose,
# but a sentence like "Die Analyse von Kundendaten entspricht meinen Fachkenntnissen" is read by the ability rule.
INFLATING = frozenset("""eigenstaendig eigenstaendige eigenstaendigen selbststaendig selbstaendig selbststaendige
eigenverantwortlich eigenverantwortliche federfuehrend federfuehrende massgeblich massgebliche alleinverantwortlich
erfolgreich erfolgreiche erfolgreichen hauptverantwortlich""".split())
PARTICLES = {"auf", "ab", "an", "ein", "mit", "vor", "durch", "aus", "fest", "sicher", "um", "bei", "dar", "zu", "weiter",
             "zusammen", "her", "hin", "nach", "fort", "los", "hoch", "dazu", "zurueck", "heraus", "voran"}
SPLIT = {"und", "sowie", "oder", "bzw"}
SUBORDINATE = {"wodurch", "wobei", "womit", "weshalb", "sodass", "indem", "weil", "wo", "was", "nachdem"}
WISH = {"moechte", "moechten", "wuerde", "wuerden", "werde", "werden", "will", "wollen", "gern", "gerne", "freue",
        "freuen", "freut", "koennte", "koennten", "hoffe", "anstrebe", "strebe"}
_GENERIC_WORDS = """erfahrung taetigkeit kenntnis kenntnisse interesse rahmen arbeit aufgabe stelle position team unternehmen
bereich faehigkeit werdegang beleg praxis zusammenhang jahr monat woche tag zeit weise art fall teil schritt blick sinn
umgang einsatz rolle funktion fokus kontext alltag anforderung anzeige stellenanzeige ausschreibung bewerbung
grundlage moeglichkeit chance herausforderung gelegenheit wunsch motivation begeisterung freude leidenschaft
anschreiben lebenslauf beispiel ergebnis detail thema themen punkt aspekt hinblick bezug grund zweck ziel basis
studium beruf berufserfahrung praxiserfahrung semester routine routineaufgabe tagesgeschaeft verantwortungsbereich
schwerpunkt kollege kollegin kollegen skript code abfrage query notebook datei version arbeitsweise frage
januar februar maerz april mai juni juli august september oktober november dezember montag dienstag mittwoch
donnerstag freitag samstag sonntag wochenende sommer winter herbst fruehling fruehjahr quartal niveau sprache
sprachniveau sprachkenntnis a1 a2 b1 b2 c1 c2 note abschlussnote gesamtnote abschluss""".split()
GENERIC = frozenset(stem(fold(word)) for word in _GENERIC_WORDS)
# The person's role after "als" ("Als Studentin der Kulturgeschichte") says who, not what was done; elsewhere these
# words are people an activity is about ("habe ich Auszubildende angeleitet") and are checked like any object.
ROLES = frozenset("""student studentin studierende studierender absolvent absolventin schueler schuelerin
auszubildender auszubildende azubi praktikant praktikantin werkstudent werkstudentin aushilfe trainee
quereinsteiger quereinsteigerin berufseinsteiger berufseinsteigerin mitarbeiter mitarbeiterin angestellte angestellter
beschaeftigte beschaeftigter""".split())


@dataclass
class Activity:
    word: str        # as written (a separated verb: "baut ... auf")
    level: int
    family: str
    position: int    # token index in the sentence


@dataclass
class Segment:
    """One part of a sentence: its tokens (indexes into the sentence), activities and objects."""
    first: int
    last: int        # exclusive
    activities: list[Activity] = field(default_factory=list)
    objects: list[int] = field(default_factory=list)

    @property
    def level(self) -> int:
        return max((item.level for item in self.activities), default=0)

    @property
    def families(self) -> set[str]:
        return {item.family for item in self.activities}


def activity_of(word: str) -> tuple[int, str] | None:
    """(strength, family) of one folded word, or None."""
    if re.fullmatch(r"lehr(e|te|ten|en|t)|gelehrt", word):
        return DO, "do"
    if word == "lehrunterstuetzung":
        return SUPPORT, "support"
    if not word or word in _NOT_ACTIVITY or len(word) < 4 or word.endswith(_QUALITY_ENDINGS):
        return None
    for pattern, level, family in _COMPILED:
        if pattern.fullmatch(word):
            return level, family
    for head, level in _HEADS:
        if word.endswith(head) and len(word) > len(head) + 2:
            return level, "lead" if level == LEAD else "create"
    return None


def _bounds(text: str, toks: Sequence[Token], offset: int = 0) -> list[int]:
    """Token indexes where a clause starts: after punctuation, at a subordinating word."""
    bounds = [0]
    for index in range(1, len(toks)):
        between = text[toks[index - 1].end - offset:toks[index].start - offset]
        if between in {",", "."} and toks[index - 1].text[-1:].isdigit() and toks[index].text[:1].isdigit():
            continue  # "2,5 Mio.", "1.200"
        if re.search(r"[,;:()\u2013\u2014]|\s-\s", between) or toks[index].folded in SUBORDINATE:
            if bounds[-1] != index:
                bounds.append(index)
    return bounds


def _activities(toks: Sequence[Token], first: int, last: int, masked: set[int],
                joined_to: Mapping[int, int] | None = None) -> list[Activity]:
    """Activities of one stretch of tokens; a particle that ends the stretch is joined to its verb. ``joined_to``: a
    verb and the particle at the end of a later list that belongs to it ("führte ich Befragungen, Interviews und
    Fokusgruppen durch")."""
    found: list[Activity] = []
    end = last
    particle = ""
    if last - first >= 2 and toks[last - 1].folded in PARTICLES:
        particle = toks[last - 1].folded
        end = last - 1
    joined = False
    for position in range(first, end):
        if position in masked:
            continue
        token = toks[position]
        word = token.folded
        if joined_to and position in joined_to:
            later = toks[joined_to[position]]
            combined = activity_of(later.folded + word)
            if combined is not None:
                found.append(Activity(f"{token.text} ... {later.text}", *combined, position))
                continue
        if particle and not joined and (token.text[:1].islower() or position == first):
            combined = activity_of(particle + word)
            if combined is not None:
                found.append(Activity(f"{token.text} ... {toks[last - 1].text}", *combined, position))
                joined = True
                continue
        plain = activity_of(word)
        if plain is None:
            continue
        if _attributive(toks, position):
            continue
        level, family = plain
        # A leading or creating noun in the genitive or dative names who, not what the person did: "auf Bitte der
        # Stationsleitung", "unter der Leitung von", "im Auftrag der Geschäftsführung".
        if token.text[:1].isupper() and level >= CREATE and position > 0 and \
                toks[position - 1].folded in {"der", "des", "dem", "vom", "beim", "zur", "zum", "ihrer", "seiner"}:
            continue
        # A capitalised word in the middle of a sentence is a noun: only the activity nouns count ("Erstellung",
        # "Leitung", "Aufbau", "Pflege"), not nouns that share a verb's letters ("Berichte", "Arbeit").
        if token.text[:1].isupper() and position > 0 and not _activity_noun(word):
            continue
        # A nominal activity governed by a contribution ("Mitarbeit am Aufbau")
        # describes the project. Its strength belongs to the contribution.
        if token.text[:1].isupper() and any(item.family == "support" for item in found):
            level, family = SUPPORT, "support"
        found.append(Activity(token.text, level, family, position))
    # "habe ich bei der Konzeption und Durchführung von Messeauftritten unterstützt": with the contribution's verb at
    # the end, the actions it names after "bei" or "an" are the contribution's too (Output quality review, 2026-12-11).
    if any(item.family == "support" for item in found):
        found = [Activity(item.word, SUPPORT, "support", item.position)
                 if toks[item.position].text[:1].isupper() and _contributed(toks, item.position) else item
                 for item in found]
    return found


def _contributed(toks: Sequence[Token], position: int) -> bool:
    """A noun after "bei", "beim", "an" or "am", also as the second of a pair ("bei der Konzeption und Durchführung")."""
    for back in range(position - 1, max(-1, position - 6), -1):
        word = toks[back].folded
        if word in {"bei", "beim", "an", "am"}:
            return True
        if not (word in _DETERMINERS or word in SPLIT or toks[back].text[:1].isupper()):
            return False
    return False


_DETERMINERS = {"der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "eines", "diese",
                "dieser", "dieses", "diesen", "diesem", "mein", "meine", "meinen", "meinem", "meiner", "ihre", "ihren",
                "ihrem", "ihrer", "unsere", "unseren", "jede", "jeden", "jeder", "alle", "allen", "viele", "vielen"}


def _attributive(toks: Sequence[Token], position: int) -> bool:
    """A participle used as an adjective before its noun ("die geprüften Daten", "sorgfältige und dokumentierte
    Arbeitsweise") is no activity: it stands after an article or another adjective and before a noun."""
    if position + 1 >= len(toks) or not toks[position + 1].text[:1].isupper() or position == 0:
        return False
    if not re.search(r"(?:e|en|er|es|em)$", toks[position].folded):
        return False
    before = toks[position - 1].folded
    if before in _DETERMINERS:
        return True
    return before in {"und", "oder", "sowie"} and position >= 2 and toks[position - 2].text[:1].islower() and bool(
        re.search(r"(?:e|en|er|es)$", toks[position - 2].folded)) and toks[position - 2].folded not in _DETERMINERS \
        and activity_of(toks[position - 2].folded) is None


_ACTIVITY_NOUN = re.compile(r".*(ung|ungen|tion|tionen|aufbau|pflege|analyse|analysen|mitarbeit|mithilfe|"
                            r"leiter|leiterin)$")


def compound_action(word: str) -> tuple[str, tuple[int, str]] | None:
    """("kunden", (strength, family)) for a compound whose last part is an action noun ("kundenbetreuung",
    "anfragenbearbeitung", "datenpflege"); None for any other word. The first part must be a word of its own (three
    letters or more, without the joining s)."""
    for cut in range(3, len(word) - 4):
        head = word[cut:]
        if not (head.endswith(("ung", "tion", "pflege", "aufbau")) or head in {"pflege", "aufbau"}):
            continue
        found = activity_of(head)
        # The head itself is an action word ("leitung", "betreuung"), not a compound of one ("jektleitung").
        whole = any(pattern.fullmatch(head) for pattern, _, _ in _COMPILED) or head in {item for item, _ in _HEADS}
        if found is None or head in _NOT_ACTIVITY or not whole:
            continue
        first = word[:cut]
        if first.endswith("s") and len(first) > 4 and not first.endswith("ss"):
            first = first[:-1]
        if len(first) < 3 or first in PARTICLES or first.endswith("-"):
            return None
        return first, found
    return None


def _activity_noun(word: str) -> bool:
    return bool(_ACTIVITY_NOUN.fullmatch(word)) and word not in {"auswertung", "auswertungen"} or word in {
        "aufbau", "pflege", "mitarbeit", "mithilfe"}


def segments(text: str, toks: Sequence[Token], *, offset: int = 0, masked: Iterable[int] = (),
             nouns: Iterable[int] | None = None) -> list[Segment]:
    """The parts of one sentence with their activities and objects (token indexes into ``toks``).

    ``offset``: where the sentence starts in ``text`` (token positions are positions in ``text``). ``masked``:
    tokens that name a station or the ad's employer (no activity, no object). ``nouns``: the content nouns (by
    default every capitalised word after the first and every tool-like word)."""
    masked = set(masked)
    bounds = _bounds(text, toks, offset) + [len(toks)]
    noun_set = set(nouns) if nouns is not None else {index for index, token in enumerate(toks)
                                                      if token.text[:1].isupper() and index > 0}
    joined_to = _dangling(toks, list(zip(bounds, bounds[1:])), masked)
    parts: list[Segment] = []
    for first, last in zip(bounds, bounds[1:]):
        # Split at "und", "sowie", "oder" when both sides carry an activity of their own.
        cuts = [index for index in range(first + 1, last) if toks[index].folded in SPLIT]
        pieces, start = [], first
        for cut in cuts + [last]:
            pieces.append((start, cut))
            start = cut + 1 if cut < last else cut
        merged: list[Segment] = []
        for begin, finish in pieces:
            if begin >= finish:
                continue
            acts = _activities(toks, begin, finish, masked, joined_to)
            if merged and not acts:
                merged[-1].last = finish
                continue
            if merged and not merged[-1].activities:
                merged[-1].last = finish
                merged[-1].activities = acts
                continue
            merged.append(Segment(begin, finish, acts))
        for part in merged:
            activity_positions = {item.position for item in part.activities}
            part.objects = [index for index in range(part.first, part.last) if index in noun_set
                            and index not in masked and index not in activity_positions
                            and toks[index].stem not in GENERIC and not _generic(toks[index].stem)]
        parts += merged
    return parts


def _dangling(toks: Sequence[Token], clauses: Sequence[tuple[int, int]], masked: set[int]) -> dict[int, int]:
    """Verbs whose particle stands at the end of a later list of the sentence (Output quality review, 2026-12-11):
    "konzipierte und führte ich Befragungen, Interviews und Fokusgruppen durch" is "durchführen", not "führen". The
    last clause holds no verb of its own; the particle joins the nearest earlier verb it makes an activity with."""
    found: dict[int, int] = {}
    for number, (first, last) in enumerate(clauses):
        if number == 0 or last - first < 2 or toks[last - 1].folded not in PARTICLES:
            continue
        particle = toks[last - 1].folded
        if _activities(toks, first, last - 1, masked) or any(
                activity_of(particle + toks[index].folded) for index in range(first, last - 1)
                if toks[index].text[:1].islower()):
            continue
        for earlier in range(number - 1, -1, -1):
            begin, end = clauses[earlier]
            verb = next((index for index in range(begin, end) if index not in masked
                         and (toks[index].text[:1].islower() or index == begin)
                         and activity_of(particle + toks[index].folded) is not None), None)
            if verb is not None:
                found[verb] = last - 1
                break
    return found


def _generic(word_stem: str) -> bool:
    return any(len(item) >= 6 and word_stem.endswith(item) for item in GENERIC)


def strongest(text: str) -> tuple[int, set[str], list[str]]:
    """(highest strength, families, words) of the activities in a short text such as a CV line."""
    clean_text = clean(text)
    toks = tokens(clean_text)
    level, families, words = 0, set(), []
    for part in segments(clean_text, toks, nouns=set()):
        for item in part.activities:
            level = max(level, item.level)
            families.add(item.family)
            words.append(item.word)
    return level, families, words


def backs(fact_level: int, fact_families: set[str], level: int, families: set[str]) -> bool:
    """Whether a fact's activity backs a claimed one: at least as strong, and from strength 3 on of the same kind
    (a result backs only a result: "verkürzte die Bearbeitungszeit" does not back "automatisierte"; creating needs
    creating or leading; leading needs leading)."""
    if fact_level < level:
        return False
    if level < CREATE:
        return True
    needed = {"result"} if "result" in families else {"lead"} if "lead" in families else {"create", "lead"}
    return bool(fact_families & needed)


# ------------------------------------------------------------------------------------------------- facts


@dataclass
class FactNouns:
    """One fact as the activity rule reads it: each noun stem with the strength and families it is stated with."""
    text: str
    station: str
    entry: str
    nouns: dict[str, tuple[int, set[str], str]]   # noun stem or word -> (strength, families, verb as written)
    pending: bool = False                         # unconfirmed or unclear: the person decides, nothing is blocked
    # What an activity acts on directly (Output quality review, 2026-12-11): the first noun after it ("Leitung eines
    # Teams": Team) and the first part of a compound activity ("Teamleitung": Team). A role ("als Leiterin des
    # Forschungsteams") is backed by a lead of what it names, not by any noun near a lead.
    direct: dict[str, tuple[int, set[str]]] = field(default_factory=dict)


def _strength(acts: Sequence[Activity]) -> tuple[int, set[str]]:
    """The strength and kinds of activities that act together on the same objects ("Konzeption und Durchführung von
    ..."): the strongest of them and all their kinds; a chain that begins with taking part ("Unterstützung bei der
    Konzeption und Durchführung von ...") is taking part only."""
    if not acts:
        return 0, set()
    if acts[0].family == "support":
        return SUPPORT, {"support"}
    return max(item.level for item in acts), {item.family for item in acts}


_ROLE_HEADS = ("leiterin", "leiter", "leitung", "fuehrung", "verantwortung", "verantwortliche", "verantwortlicher")


def modifier(word: str) -> str:
    """The first part of a compound activity or role, folded: "teamleitung" -> "team", "projektleiterin" -> "projekt",
    "abteilungsleiter" -> "abteilung"; "" for a word without one."""
    for head in _ROLE_HEADS:
        if word.endswith(head) and len(word) >= len(head) + 3:
            first = word[:-len(head)]
            return first[:-1] if first.endswith("s") and len(first) > 4 else first
    return ""


def profile(text: str, *, station: str = "", entry: str = "", default_level: int = 0, pending: bool = False) -> FactNouns:
    """The nouns of a fact with the strength of the activity they stand with. A fact without any activity word
    (a CV line such as "Masterarbeit zur Nachfrageprognose") holds its nouns at ``default_level``.

    CV lines are often written in nouns (Output quality review, 2026-12-11): in "Konzeption und Durchführung von
    Befragungen, Interviews und Fokusgruppen" both actions hold every object of the list; a list after a comma ("...,
    Interviews und Fokusgruppen") continues the actions before it; "Unterstützung bei der Konzeption und Durchführung
    von ..." is taking part in both; a truncated pair ("Forschungs- und Analyseprojekte") also holds its whole
    compounds ("Forschungsprojekte")."""
    clean_text = clean(text)
    toks = tokens(clean_text)
    nouns: dict[str, tuple[int, set[str], str]] = {}
    direct: dict[str, tuple[int, set[str]]] = {}
    parts = segments(clean_text, toks, nouns={index for index, token in enumerate(toks)
                                              if token.text[:1].isupper() or index == 0 or _tool_like(token)})
    chain: list[Activity] = []      # actions without objects of their own, waiting for the objects after "und"
    before: list[Activity] = []     # the actions of the last part with objects (a list after a comma continues it)
    supported = False               # the last part took part in an action named last ("bei der Konzeption")

    def objects_of(part: Segment) -> list[int]:
        positions = {item.position for item in part.activities}
        return [index for index in range(part.first, part.last) if index not in positions
                and (toks[index].text[:1].isupper() or _tool_like(toks[index])) and len(toks[index].stem) >= 2]

    def keep(key: str, level: int, families: set[str], verb: str, table: dict) -> None:
        old = table.get(key)
        if old is None or level > old[0]:
            table[key] = (level, set(families), verb) if table is nouns else (level, set(families))
        elif level == old[0]:
            old[1].update(families)

    for number, part in enumerate(parts):
        objects = objects_of(part)
        acts = list(part.activities)
        joined = part.first > 0 and toks[part.first - 1].folded in COORDINATORS
        if acts and supported and joined and acts[0].position == part.first:
            # "Unterstützung bei der Konzeption und Durchführung von Workshops": the support holds both.
            acts = [Activity(item.word, SUPPORT, "support", item.position) for item in acts]
        last_token = toks[part.last - 1] if part.last > part.first else None
        supported = bool(acts and acts[0].family == "support" and last_token is not None
                         and last_token.text[:1].isupper() and activity_of(last_token.folded) is not None)
        if acts and not objects:
            chain += acts
            continue
        if not acts and not chain:
            # A list after a comma continues the actions before it ("Durchführung von Befragungen, Interviews und
            # Fokusgruppen"); a lone noun after a comma ("Teamleitung Forschung, Gründerzentrum") does not.
            rest = [later for later in parts[number:] if not later.activities]
            listed = any(toks[index].folded in COORDINATORS for later in rest[:3]
                         for index in range(later.first, later.last))
            acts = list(before) if listed else []
        else:
            acts = chain + acts
        chain = []
        if part.activities:
            before = acts
        level, families = _strength(acts)
        level = level or default_level
        families = families or ({"do"} if level else set())
        verb = ", ".join(item.word for item in acts)
        held_by: tuple[int, set[str], str] | None = None
        for index in objects:
            token = toks[index]
            keys = {token.stem, token.folded}
            for whole in truncated(clean_text, toks, index):
                keys |= {whole, stem(whole)}
            for key in keys:
                keep(key, level, families, verb, nouns)
                if held_by is not None:
                    # What follows a compound action noun belongs to that action (fix round 2026-12-12):
                    # "Neukundengewinnung im Raum Hannover" backs "habe ich im Raum Hannover Neukunden gewonnen".
                    keep(key, *held_by, nouns)
            # A compound action noun holds its first part as the object of that action (Letters, 2026-12-11):
            # "Kundenbetreuung und Anfragenbearbeitung" backs "betreute ich Kunden" and "bearbeitete Anfragen".
            # Taking part in it ("Mitarbeit an der Kundenbetreuung") keeps the strength of taking part.
            split = compound_action(token.folded)
            if split:
                first, (own_level, own_family) = split
                compound_level, compound_families = (level, families) if acts else (own_level, {own_family})
                for key in {first, stem(first)}:
                    keep(key, compound_level, compound_families, verb or token.text, nouns)
                    keep(key, compound_level, compound_families, "", direct)
                if not acts:
                    held_by = (compound_level, set(compound_families), token.text)
        if acts and objects:
            begin = min(item.position for item in acts)
            after = [index for index in objects if index > begin] or objects
            first = toks[after[0]]
            for key in {first.stem, first.folded}:
                keep(key, level, families, verb, direct)
        for item in acts:
            first_part = modifier(fold(item.word.split(" ... ")[0])) if item.family == "lead" else ""
            if first_part and first_part not in PARTICLES:
                for key in {first_part, stem(first_part)}:
                    keep(key, level, families, verb, direct)
    if any(token.folded == "lehrunterstuetzung" for token in toks):
        for token in tokens("Lehre"):
            for key in (token.stem, token.folded):
                nouns.setdefault(key, (SUPPORT, {"support"}, "Lehrunterstützung"))
    return FactNouns(text, station, entry, nouns, pending, direct)


@dataclass
class Role:
    """"als Leiterin des Forschungsteams", "Als Teamleiter Forschung": a role that says the person led something
    (Output quality review, 2026-12-11). ``objects``: what it says was led, folded (the role's own first part and
    the noun after it); ``attributes``: token indexes of what further describes it ("von drei Hilfskräften")."""
    first: int
    last: int        # exclusive
    word: str
    objects: list[str]
    attributes: list[int]


_ROLE_ARTICLES = {"des", "der", "eines", "einer", "dem", "den"}
_POLITE = {"ihr", "ihre", "ihres", "ihrem", "ihren", "ihrer", "sie", "ihnen", "unser", "unsere", "unseres", "unserem",
           "unseren", "unserer"}
_ROLE_LINKS = {"von", "aus"}


def roles(toks: Sequence[Token]) -> list[Role]:
    """The roles after "als" that claim a lead: a word ending in -leiter or -leiterin, then what it leads ("des
    Forschungsteams", "eines interdisziplinären Teams von drei Hilfskräften", "Forschung"). A role that names nothing
    after it ("als Leiterin", "Als Teamleiter im Vertrieb") is left to the title rule."""
    found: list[Role] = []
    for index in range(len(toks) - 1):
        if toks[index].folded not in {"als", "as"}:
            continue
        position = index + 1
        role = toks[position]
        if not role.text[:1].isupper() or not role.folded.endswith(("leiter", "leiterin")):
            continue
        objects = [part for part in [modifier(role.folded)] if part and part not in PARTICLES]
        own = len(objects)
        end = position + 1
        attributes: list[int] = []
        if end < len(toks) and toks[end].folded in _ROLE_ARTICLES:
            cursor = end + 1
            while cursor < len(toks) and toks[cursor].text[:1].islower() and toks[cursor].folded not in SPLIT \
                    and cursor - end <= 3:
                cursor += 1  # "eines interdisziplinären Teams"
            if cursor < len(toks) and toks[cursor].text[:1].isupper():
                objects.append(toks[cursor].folded)
                end = cursor + 1
        elif end < len(toks) and toks[end].text[:1].isupper() and activity_of(toks[end].folded) is None \
                and toks[end].folded not in _DETERMINERS | _POLITE:
            objects.append(toks[end].folded)  # "Als Teamleiter Forschung"
            end += 1
        if len(objects) == own:
            continue  # nothing named after the role ("Als Teamleiter im Vertrieb"): the title rule decides
        if end < len(toks) and toks[end].folded in _ROLE_LINKS:
            cursor = end + 1
            while cursor < len(toks) and (toks[cursor].text[:1].islower() or toks[cursor].text[:1].isdigit()) \
                    and toks[cursor].folded not in SPLIT and cursor - end <= 3:
                cursor += 1  # "von drei studentischen Hilfskräften"
            if cursor < len(toks) and toks[cursor].text[:1].isupper():
                attributes.append(cursor)
                end = cursor + 1
        found.append(Role(position, end, role.text, objects, attributes))
    return found


COORDINATORS = {"und", "oder", "sowie", "bzw"}
_KNOWN: dict[str, bool] = {}


def _known_word(word: str) -> bool:
    """A German word of simplemma's word list (the lemmatizer ATS Match already uses); no list: no word."""
    if word not in _KNOWN:
        try:
            from simplemma import is_known
            _KNOWN[word] = bool(is_known(word, lang="de"))
        except Exception:  # noqa: BLE001 - without the word list a truncated pair keeps its parts only
            _KNOWN[word] = False
    return _KNOWN[word]


def truncated(text: str, toks: Sequence[Token], index: int) -> list[str]:
    """The whole compounds a truncated first part stands for, folded: "Forschungs- und Analyseprojekte" gives
    "forschungsprojekte" for "Forschungs"; "Bachelor-, Master- und Diplomarbeiten" gives "bachelorarbeiten". The
    head is a known German word at the end of the next whole word. [] for a word that is not truncated."""
    token = toks[index]
    if not text[token.end:token.end + 1] == "-" or index + 1 >= len(toks) or text[token.end + 1:token.end + 2].isalnum():
        return []
    joined = False
    for position in range(index + 1, min(len(toks), index + 8)):
        candidate = toks[position]
        if candidate.folded in COORDINATORS:
            joined = True
            continue
        if text[candidate.end:candidate.end + 1] == "-" and not text[candidate.end + 1:candidate.end + 2].isalnum():
            continue    # a further truncated part of the same list
        if not joined and "," not in text[token.end:candidate.start]:
            return []
        word = candidate.text
        heads = [word[cut:] for cut in range(1, len(word) - 3) if _known_word(word[cut:])]
        return [fold(token.text + head.lower()) for head in heads]
    return []


def _tool_like(token: Token) -> bool:
    return any(char.isdigit() or char in "+#" for char in token.text[1:]) or (token.text.islower() and len(token.text) >= 4
                                                                                and token.text in {"pandas", "scikit"})


def noun_match(claim: str, fact_nouns: Iterable[str], folded: str = "") -> str:
    """The fact noun that backs a claim noun (stems), or "". The fact may be more specific than the claim
    ("Zeitreihenmodelle" backs "Modelle"), never less ("Berichte" does not back "Managementberichte"); a claim
    compound backs when all its parts stand in the same fact ("Vertriebsberichte": "Vertrieb", "Berichte")."""
    known = set(fact_nouns)
    for form in filter(None, (claim, folded)):
        if form in known:
            return form
    for form in filter(None, (claim, folded)):
        for other in known:
            if len(form) >= 4 and len(other) > len(form) and other.endswith(form):
                return other
    if len(claim) >= 8:
        parts = split_compound(claim, frozenset(known), minimum=3)
        if len(parts) >= 2:
            return "+".join(parts)
    return ""


# "Geschäftskunden" for a fact that names the businesses served ("Betreuung von Krankenhäusern und Kliniken", "Vertrieb
# an Cafés und Einzelhändler"): fix round 2026-12-12, refused in a real run. Only organisations the person served:
# one after "in", "im", "auf", "bei" or "aus" is a workplace ("Pflege von Patienten in Kliniken"), not a customer.
BUSINESS_CUSTOMERS = frozenset("""geschaeftskunde geschaeftskunden firmenkunde firmenkunden gewerbekunde gewerbekunden
unternehmenskunde unternehmenskunden businesskunde businesskunden b2b-kunden b2b-kunde""".split())
_ORGANISATION = re.compile(
    r"(?:krankenh[a]e?us\w*|klinik\w*|klinikum|kliniken|praxis|praxen|arztpraxis\w*|apotheke\w*|pflegeheim\w*|"
    r"\w*haendler\w*|cafes?|restaurants?|hotels?|unternehmen|firmen|betrieben?|grosskunde\w*|firmenkunde\w*|"
    r"industriekunde\w*|kmus?|konzerne?n?|kanzlei\w*|werkstatt|werkstaetten|autohaus|autohaeuser\w*|labore?n?|"
    r"gastronomie\w*|handwerksbetrieb\w*|zahnarztpraxis\w*|stadtwerke\w*)")
_PLACE = {"in", "im", "auf", "bei", "beim", "aus"}
_JOIN = {"und", "sowie", "oder", ","}


def business_key(word: str, fact_text: str, fact_nouns: Iterable[str]) -> str:
    """The fact noun that backs "Geschäftskunden" (and its kin): an organisation the fact names as served, or ""."""
    if word not in BUSINESS_CUSTOMERS:
        return ""
    toks = tokens(fact_text)
    known = set(fact_nouns)
    for index, token in enumerate(toks):
        if not _ORGANISATION.fullmatch(token.folded):
            continue
        back = index - 1
        while back >= 0 and (toks[back].folded in _JOIN or _ORGANISATION.fullmatch(toks[back].folded)
                             or not toks[back].text[:1].isupper() and toks[back].folded not in _PLACE
                             and toks[back].folded not in {"von", "an", "fuer", "mit", "zu", "zur", "zum"}):
            back -= 1
        if back >= 0 and toks[back].folded in _PLACE:
            continue
        found = noun_match(token.stem, known, token.folded)
        if found and "+" not in found:
            return found
    return ""


_SYNONYMS: dict[str, frozenset[str]] = {}


def synonyms(word: str) -> frozenset[str]:
    """Single-word forms (folded, and their stems) of the glossary entry a word belongs to ("kpis" -> kennzahlen,
    kpi, ...): the same list that matched the ad's keyword to the fact matches the letter's word to it."""
    if word not in _SYNONYMS:
        forms: set[str] = set()
        try:
            from . import keywords
            table = keywords.glossary()
            concept = table.by_key.get(keywords._alias_key(word))
            entry = table.entries.get(concept) if concept else None
            if entry is not None and entry.kind != "tool":
                for alias, _ in entry.aliases:
                    folded = fold(alias)
                    if " " not in folded and "-" not in folded:
                        forms |= {folded, stem(folded)}
        except Exception:  # noqa: BLE001 - without the glossary there are no synonyms, never an error
            forms = set()
        _SYNONYMS[word] = frozenset(forms - {word})
    return _SYNONYMS[word]


# ------------------------------------------------------------------------------------------------- abilities

# Claims of an ability drawn from a fact. Those in ALWAYS are refused in every sentence of a letter ("Diese
# Erfahrungen bilden eine solide Grundlage"), those in PERSON only in a sentence about the person.
ALWAYS = [
    re.compile(r"\bermoeglich\w*\b(?=[^.]*\b(?:mir|mich)\b)|\b(?:mir|mich)\b[^.]*\bermoeglich\w*"),
    re.compile(r"\bbefaehig\w*"),
    re.compile(r"\bqualifizier\w*\b(?=[^.]*\b(?:mich|mir)\b)|\b(?:mich|mir)\b[^.]*\bqualifizier\w*"),
    re.compile(r"\b(?:solid|gut|stark|fundiert|ideal|wichtig|breit|fest|optimal|hervorragend|tragfaehig|"
               r"belastbar)\w*\s+(?:\w+\s+)?(?:grundlage|basis|fundament|voraussetzung)\b"),
    re.compile(r"\bfach(?:kenntnis\w*|kompetenz\w*|wissen\w*|expertise)\b"),
    re.compile(r"\b(?:fundiert|tiefgehend|tiefgreifend|umfassend|solid|ausgepraegt|profund|vertieft|breit|"
               r"weitreichend|langjaehrig|exzellent|hervorragend)\w*\s+(?:\w+\s+)?(?:kenntnis|wissen|"
               r"verstaendnis|know|expertise|kompetenz|faehigkeit)\w*"),
]
PERSON = [
    re.compile(r"\bvertraut\b"),
    re.compile(r"\b(?:kenntnis\w*|wissen|faehigkeit\w*|verstaendnis|kompetenz\w*|know how|expertise|erfahrung\w*|"
               r"fachkompetenz\w*)\b[^.]{0,90}\b(?:erworben|vertieft|gewonnen|erlangt|ausgebaut|angeeignet|erweitert|"
               r"gefestigt|geschaerft)\b"),
    re.compile(r"\b(?:erwarb|vertiefte|gewann|erlangte|erweiterte|festigte|schaerfte|eignete)\b[^.]{0,90}"
               r"\b(?:kenntnis\w*|wissen|faehigkeit\w*|verstaendnis|kompetenz\w*|expertise|erfahrung\w*)\b"),
    re.compile(r"\b(?:zeigt|zeigen|zeigte|belegt|belegen|beweist|unterstreicht)\b[^.]{0,40}\bmein\w*\s+(?:\w+\s+)?"
               r"(?:verstaendnis|kompetenz|faehigkeit|staerke|eignung|talent|gespuer)"),
    re.compile(r"\bmich\b[^.]{0,60}\bvorbereit\w*|\bbereitet\w*\s+mich\b"),
    re.compile(r"\b(?:beherrsch\w*|versiert\w*|souveraen\w*|routiniert\w*|sicher im umgang|bestens geeignet)\b"),
    # "Meine Erfahrung ... macht mich zu einem geeigneten Kandidaten" (real Claude Haiku, 2026-12-08).
    re.compile(r"\bmach(?:t|en|te)\s+mich\b|\bgeeignet\w*|\b(?:ideal|geeignet|passend|perfekt|optimal|richtig)\w*\s+"
               r"(?:kandidat\w*|bewerber\w*|besetzung)"),
    # "Ein Zertifikat ... ergänzt meine Qualifikation" (real Claude Haiku, 2026-12-08).
    re.compile(r"\bmein\w*\s+(?:\w+\s+)?(?:qualifikation|qualifikationen|eignung|kompetenzprofil|profil|expertise|"
               r"vertiefung|kompetenz\w*|faehigkeit\w*|know how|wissen)\b"),
    # "Das Zertifikat ... belegt meine Vertiefung", "dokumentiert meine vertieften Kenntnisse" (2026-12-08).
    re.compile(r"\b(?:belegt|belegen|dokumentiert|dokumentieren|bestaetigt|bestaetigen|untermauert|beweist|"
               r"unterstreicht)\s+mein\w*"),
]

# English words that do not belong in a German letter ("ein Data Warehouse in Snowflake zu design, build und zu
# maintain", real Claude Haiku, 2026-12-08). Lower case only: names of tools and fields (Business Intelligence,
# Snowflake) are written with capitals and stay.
ENGLISH = frozenset("""the and with for of to from our your their this that these those is are was were be been
design build maintain drive own deliver ensure develop create manage support improve run lead work
using across within strong good excellent experience skills team business units stakeholders""".split())


def english_words(text: str) -> list[str]:
    """Lower-case English words in a German text (a tool, a field or a quoted title keeps its capitals)."""
    found = list(tokens(clean(text)))
    out = []
    for index, token in enumerate(found):
        if not (token.text.islower() and token.folded in ENGLISH):
            continue
        before = found[index - 1].text if index else ""
        after = found[index + 1].text if index + 1 < len(found) else ""
        if before[:1].isupper() and after[:1].isupper() and len(token.text) <= 4:
            continue    # glue inside a proper name: "TUM Global Center for Family Enterprise", "Bank of America"
        out.append(token.text)
    return out


def ability_claims(text: str, *, about_person: bool) -> list[str]:
    """The ability claims in one sentence, as written (folded)."""
    folded = fold(text)
    found = [match.group(0) for pattern in ALWAYS for match in [pattern.search(folded)] if match]
    if about_person:
        found += [match.group(0) for pattern in PERSON for match in [pattern.search(folded)] if match]
    return found
