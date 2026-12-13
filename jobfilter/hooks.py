"""Prompt, parsing, and safety checks shared by automated cover-letter writing."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, Mapping

from .applications import usable_paragraph_bank as load_paragraph_bank
from .autofill import repair_mojibake
from . import evidence
from .paragraph_bank import _dash_problems, word_count

INTRO_WORDS = (18, 45)
PARAGRAPH_WORDS = (55, 140)
NUMBER = evidence.LEGACY_NUMBER  # digits as the old number rule reads them
FULL_AD_CHARS = 8000
RULES = """\
Ziel: Die Personalabteilung soll nach dem Lesen denken, dass dieser Bewerber die Aufgaben der Stelle erledigen kann.

Regeln für jeden Text:
1. Nutze nur die Fakten aus den Belegen, den Fakten für alle Stellen und der Anzeige. Erfinde nichts: keine Arbeitgeber, Projekte, Zahlen, Prozentwerte, Tools, Kurse, Zertifikate oder Branchenerfahrung.
2. "intro" hat ein bis zwei Sätze (20 bis 40 Wörter). Er nennt die Position und einen wahren Grund aus den Belegen: eine Tätigkeit, die dort steht. Er beginnt ohne Anrede, denn "Sehr geehrte Damen und Herren," steht schon im Brief, und beginnt deshalb klein. Nie "In Ihrer Anzeige nennen Sie ...".
3. "company_paragraph" hat 90 bis 130 Wörter. Er erzählt zwei oder drei belegte Erfahrungen, die zu Aufgaben der Stelle passen (Handlung, Methode, Ergebnis), jede so stark, wie der Beleg sie nennt. Höchstens ein Satz schlägt die Brücke zur Stelle: er nennt eine Aufgabe der Stelle und was der Bewerber dort einbringen, übernehmen oder lernen möchte ("Diese Erfahrung möchte ich bei ... einbringen."); er behauptet keine Tätigkeit, kein Werkzeug, kein Ergebnis und keine Rolle, die kein Beleg nennt, und steht nie in der Vergangenheit.
4. Schreibe nur über das, was der Bewerber kann. Erwähne NIE fehlende Erfahrung, fehlende Tools, einen anderen Studienabschluss oder ein niedrigeres Sprachniveau. Sätze wie "habe ich nicht", "gehört nicht zu meinen Erfahrungen", "sage ich offen" oder "fehlt mir" sind verboten.
5. Wiederhole keinen Satz und keine Aussage aus den zwei Belegen der eigenen Stelle (Abschnitt BELEGE, Kennung der Stelle): diese stehen bereits im Anschreiben. Nutze für den Passungsabsatz vor allem WEITERE BELEGE und die Fakten für alle Stellen.
6. {LETTER_LANGUAGE_RULE}
7. Verboten: hoch motiviert, leidenschaftlich, perfekt passend, freue mich sehr, dynamischer Teamplayer, ich brenne für.
8. Keine Gedankenstriche als Satzzeichen (weder — noch –). Nutze Komma, Doppelpunkt oder einen neuen Satz.
9. Formelles Deutsch in der Sie-Form, wie in einem Geschäftsbrief: sachlich, konkret, einfache korrekte Sätze. Kein Du, keine Umgangssprache, auch wenn die Anzeige duzt. Keine Zahl, die nicht in den Fakten steht.
10. Der Text ist ein Brief an das Unternehmen: kein Wort über diese Anweisungen oder ihre Begriffe (Beleg, Station, Fakt, Vorgabe, Kennung) und keine Anrede.
11. Normale deutsche Sätze: "Als <Berufsbezeichnung> bei <Arbeitgeber> ..." nur, wenn die Station eine Berufsbezeichnung hat (Analystin, Werkstudent, Mitgründerin); eine Abteilung oder ein Bereich ist keine Person: "Bei <Arbeitgeber> habe ich im Bereich <Abteilung> ...". Jeder Satz sagt, was der Bewerber getan hat; kein Satz wiederholt nur die Rolle, nennt nur eine Station oder nur ein Werkzeug, und kein Satz steht zweimal im Brief. "company_paragraph" nennt das Unternehmen oder die Stelle.

Antworte NUR mit JSON in einer Zeile, ohne Einleitung, ohne Erklärung, ohne Rückfragen:
{"hooks":[{"id":"<id>","intro":"<Einleitung>","company_paragraph":"<Absatz>"}]}"""


def _waiting(output_dir: Path) -> list[tuple[Path, dict[str, object]]]:
    found = []
    for manifest_path in sorted(output_dir.glob("*/application.json"), key=lambda item: item.parent.name.casefold()):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if manifest.get("submission_status") == "needs_hook" and not (manifest_path.parent / "hook.json").exists():
            found.append((manifest_path.parent, manifest))
    return found


def _facts(folder: Path, manifest: Mapping[str, object], bank: Mapping[str, tuple[str, str]]) -> dict[str, str]:
    """The job's facts for its letter parts. ``proof``: the two proof paragraphs in the letter (picked from the
    experience bank for this job, or the family's pair); ``further``: the next stories of the bank for the fit
    paragraph (empty without the bank: then every paragraph of the paragraph bank is the further evidence)."""
    brief_path = folder / "letter_brief.json"
    brief = json.loads(brief_path.read_text(encoding="utf-8-sig")) if brief_path.exists() else {}
    family = str(brief.get("family") or str(manifest.get("primary_cv_family", ""))[:3])
    source = str(brief.get("proof_source") or "")
    # Proofs stored in the brief: picked by the experience bank, or chosen from the paragraph bank by the ad's
    # must-haves (Output quality, 2026-12-10).
    stored = source in {"experience bank", "paragraph bank"} and len(brief.get("proof_paragraphs") or []) == 2
    picked = stored and source == "experience bank"
    proof = tuple(str(text) for text in brief["proof_paragraphs"]) if stored else bank.get(family, ("", ""))
    stories = [str(item.get("id") or "") for item in brief.get("proof_stories") or []] if picked else []
    from .paragraph_bank import strict
    if stored and evidence.ready() and (picked or strict()):
        # The stories and paragraphs were checked when the package was prepared; the ledger may have changed since.
        # Before any model call: a proof the checker now finds anything in is never printed. Stored paragraphs of the
        # paragraph bank only with strict_paragraph_bank (Output quality review, 2026-12-11; by default the keyword
        # window shows their warnings).
        job_facts = evidence.facts(ad=str(brief.get("ad_text_full") or brief.get("ad_text") or ""),
                                   title=str(manifest.get("title", "")), employer=str(manifest.get("employer", "")))
        if any(evidence.check(text, job_facts, kind="paragraph") for text in proof):
            raise ValueError(f"A {'story' if picked else 'proof paragraph'} picked for this letter no longer passes "
                             "the evidence check (nachweise.yaml or the paragraph bank changed). Prepare the package "
                             "again.")
    keys = [str(key) for key in brief.get("proof_keys") or []] if stored and not picked else []
    return {
        "id": str(manifest["application_id"]),
        "title": str(manifest.get("title", "")),
        "employer": str(manifest.get("employer", "")),
        "language": str(manifest.get("language_flags", "")),
        "ad": repair_mojibake(str(brief.get("ad_text_full") or brief.get("ad_text") or ""))[:FULL_AD_CHARS],
        "proof": "\n".join(proof),
        "proof_key": "+".join(stories) if stories else "+".join(key.replace(" paragraph ", "#") for key in keys)
        if keys else family or "B00",
        "further": "\n".join(str(text) for text in brief.get("further_proof") or []) if picked else "",
        "applicant": str(brief.get("applicant_facts") or ""),
    }


def all_evidence(bank: Mapping[str, tuple[str, str]]) -> str:
    """Every checked proof paragraph: all of it is the applicant's real, verified experience."""
    return "\n".join(text for pair in bank.values() for text in pair)


def further_evidence(facts: Mapping[str, str], bank: Mapping[str, tuple[str, str]]) -> str:
    """The evidence for the fit paragraph: the job's further stories of the experience bank, else every paragraph."""
    return str(facts.get("further") or "") or all_evidence(bank)


def letter_facts(
    facts: Mapping[str, str], bank: Mapping[str, tuple[str, str]] | None = None, *, text: str = "",
    extra: Iterable[str] = (),
) -> evidence.Facts:
    """What a letter part may rely on: the facts text of the old checks, the ad apart, the proof paragraphs and
    the applicant facts as already checked texts. With a ledger the evidence checker adds its rules."""
    proof = all_evidence(bank) if bank else str(facts.get("proof") or "")
    proof = " ".join(part for part in (proof, str(facts.get("proof") or ""), str(facts.get("further") or "")) if part)
    facts_text = text or " ".join([facts["title"], facts["employer"], facts["ad"], proof, facts["applicant"]])
    return evidence.facts(text=facts_text, ad=facts["ad"], title=facts["title"], employer=facts["employer"],
                          extra=(proof, facts["applicant"], *extra))


def extract_json(text: str) -> dict[str, object]:
    """Keep only the JSON object of a chat reply; greetings, notes and code fences around it are dropped."""
    cleaned = re.sub(r"```(?:json)?", "", text or "", flags=re.IGNORECASE)
    start = cleaned.find("{")
    if start < 0:
        raise ValueError("The model reply contains no JSON.")
    decoder = json.JSONDecoder()
    while start >= 0:
        try:
            value, _ = decoder.raw_decode(cleaned[start:])
        except json.JSONDecodeError:
            start = cleaned.find("{", start + 1)
            continue
        if isinstance(value, dict) and isinstance(value.get("hooks"), list):
            return value
        start = cleaned.find("{", start + 1)
    raise ValueError('The model reply has no readable {"hooks": [...]} object.')


# A letter never volunteers a gap: these phrasings announce missing experience, tools or level.
GAP_STATEMENT = re.compile(
    r"\bhabe ich (?:bisher |noch )?(?:nicht|keine?n?)\b|geh[öo]r(?:t|en) nicht zu meinen|sage ich offen|"
    r"fehl(?:t|en) mir|nicht (?:belegt|vorweisen|nachweisen)|keine (?:praktische |belegte )?erfahrung|"
    r"verf[üu]ge ich nicht|bringe ich (?:noch )?nicht mit|dieses niveau habe ich nicht|"
    r"(?:noch )?nicht (?:gearbeitet|eingesetzt|genutzt)|"
    r"\b(?:i have|i've|i do) (?:not|no)\b|\bno (?:direct |practical )?experience\b|"
    r"\b(?:have not|haven't) (?:used|worked|applied)\b|\bi lack\b",
    re.IGNORECASE,
)


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?;])\s+", text or "") if part.strip()]


def _overlap(sentence: str, other: str) -> float:
    a = {word for word in re.findall(r"\w{4,}", sentence.casefold())}
    b = {word for word in re.findall(r"\w{4,}", other.casefold())}
    return len(a & b) / len(a) if len(a) >= 6 else 0.0


FILLER = re.compile(
    r"Diese Erfahrung möchte ich in die Aufgaben Ihrer Stelle einbringen|Hiermit bewerbe ich mich[^.!?]*auf diese Stelle|"
    r"Die in der Anzeige beschriebenen Aufgaben und Anforderungen habe ich sorgfältig geprüft|"
    r"Meine dafür relevanten, belegten Erfahrungen habe ich in den vorangehenden Absätzen dargestellt|"
    r"Sie zeigen, welche Arbeitsweisen und Kenntnisse ich für die Position einbringen kann|"
    r"Die dort beschriebenen Beispiele bilden zugleich die Grundlage für meine Bewerbung|"
    r"Gern erläutere ich Ihnen im Gespräch, wie ich diese Erfahrungen auf Ihre Aufgaben übertrage", re.I)


# Text that talks about the writing task instead of to the employer (Output quality, 2026-12-10: a real fit
# paragraph began "In meinem Studium arbeite ich nicht an Belegen, die eine Station nennen müssen, daher beginne ich
# mit der Station:"; an opening read "in Ihrer Anzeige nennen Sie als Aufgabe unter anderem ..., weshalb ich mich
# ... bewerbe"). A word of the list is fine where the person's facts or the ad use it ("Belege kontieren", "auf der
# Station"); talk about the ad as a text never is.
TASK_WORDS = re.compile(r"\b(?:Beleg|Belege|Belegen|Belegs|Belegabsatz|Belegabsätze|Station|Stationen|Fakt|Fakten|"
                        r"Faktum|Vorgabe|Vorgaben|Prompt|Prompts|Antwortformat|Kennung|Passungsabsatz|"
                        r"Einleitungssatz)\b", re.IGNORECASE)
AD_TALK = re.compile(
    r"\b(?:Ihre|Ihrer|die|der|Ihr)\s+(?:Stellen)?(?:anzeige|ausschreibung)\s+"
    r"(?:nennt|nennen|nannte|benennt|beschreibt|beschreiben|führt\s+\w+\s+auf)"
    r"|\b(?:nennen|beschreiben)\s+Sie\s+(?:in\s+Ihrer\s+(?:Stellen)?(?:anzeige|ausschreibung)|als\s+Aufgabe)"
    r"|\bin\s+Ihrer\s+(?:Stellen)?(?:anzeige|ausschreibung)\s+(?:nennen|beschreiben|genannt|benannt|beschrieben|aufgeführt)"
    r"|\bals\s+Aufgabe\s+(?:unter\s+anderem\s+)?(?:nennen|genannt)", re.IGNORECASE)
# A greeting: the letter has its own ("Sehr geehrte Damen und Herren,"); an opening that starts with one doubles it.
GREETING_START = re.compile(
    r"^\s*(?:sehr\s+geehrte[rs]?\s+(?:damen\s+und\s+herren|frau\s+[\w.-]+(?:\s+[\w-]+)?|herr\s+[\w.-]+(?:\s+[\w-]+)?)"
    r"|guten\s+tag(?:\s+[\w-]+)?|hallo(?:\s+[\w-]+)?|liebes?\s+[\w-]+(?:\s+[\w-]+)?|lieber?\s+[\w-]+(?:\s+[\w-]+)?"
    r"|dear\s+(?:sir\s+or\s+madam|hiring\s+manager|[\w-]+(?:\s+[\w-]+)?))\s*[,!:]\s*", re.IGNORECASE)
GREETING = re.compile(r"\bsehr\s+geehrte[rs]?\s+(?:damen\s+und\s+herren|frau\b|herr\b)|\bguten\s+tag\s*,|"
                      r"^\s*hallo\b|\bdear\s+(?:sir|madam|hiring)", re.IGNORECASE)


def strip_greeting(text: str) -> str:
    """The opening without a greeting of its own: "sehr geehrte Damen und Herren, ich bewerbe mich ..." becomes
    "ich bewerbe mich ..." (the letter's greeting line stays the only one)."""
    value = str(text or "")
    stripped = GREETING_START.sub("", value, count=1)
    return stripped if stripped != value and stripped.strip() else value


def clean_hook(hook: Mapping[str, object]) -> dict[str, object]:
    """A written hook made ready for the checks: a greeting at the start of the opening is removed."""
    cleaned = dict(hook)
    cleaned["intro"] = strip_greeting(" ".join(str(hook.get("intro") or "").split()))
    return cleaned


def task_talk(text: str, facts: evidence.Facts | None = None) -> str:
    """The first phrase of ``text`` that talks about the writing task or about the ad as a text, or ""."""
    found = AD_TALK.search(text)
    if found:
        return found.group(0)
    known = " ".join(str(getattr(facts, name, "") or "") for name in ("text", "ad")) if facts is not None else ""
    known += " " + " ".join(str(item) for item in getattr(facts, "extra", ()) or ())
    known_words = {word.casefold() for word in re.findall(r"\w+", known)}
    for match in TASK_WORDS.finditer(text):
        if match.group(0).casefold() not in known_words:
            return match.group(0)
    return ""


def check_hook(
    hook: Mapping[str, object], facts_text: str, proof_text: str = "", *, facts: evidence.Facts | None = None,
) -> list[str]:
    """Rule violations of one hook (empty list when it may be used).

    The facts come from ``facts`` (``letter_facts``); without it ``facts_text`` is the facts text and, when a
    ledger is configured, also the ad. Every fact rule is the evidence checker's (kind "letter"); length, dashes,
    placeholders, gap statements and repeated proof sentences stay here.
    """
    return [item["problem"] for item in hook_items(hook, facts_text, proof_text, facts=facts)]


def hook_items(
    hook: Mapping[str, object], facts_text: str, proof_text: str = "", *, facts: evidence.Facts | None = None,
) -> list[dict[str, object]]:
    """The problems of one hook with what they are about (fix round, 2026-12-12): ``problem`` (the line check_hook
    returns), ``part`` (intro or company_paragraph, "letter" for both), ``sentence`` (the sentence it is about, "" for
    the whole part), ``rule`` (the evidence rule, or "") and ``kind``: "hard" (a stop in every letter_check mode),
    "fact" (a doubt of the fact check) or "form" (length and shape)."""
    from . import lettercheck
    items: list[dict[str, object]] = []

    def add(key: str, problem: str, *, sentence: str = "", rule: str = "", kind: str = "") -> None:
        if not kind:
            kind = "hard" if lettercheck.HARD.search(problem) else (
                "form" if lettercheck.FORM_ONLY.search(problem) else "fact")
        items.append({"problem": problem, "part": key, "sentence": sentence, "rule": rule, "kind": kind})

    proof_sentences = _sentences(proof_text)
    checked = facts if facts is not None else evidence.facts(text=facts_text, ad=facts_text)
    for key, (low, high) in (("intro", INTRO_WORDS), ("company_paragraph", PARAGRAPH_WORDS)):
        text = " ".join(str(hook.get(key) or "").split())
        standard = hook.get("source") == "standard" and not hook.get("company_paragraph") and str(hook.get("intro", "")).startswith("ich bewerbe mich um ")
        if not text:
            if standard and key == "company_paragraph":
                continue
            add(key, f"{key}: empty", kind="hard")
            continue
        if FILLER.search(text):
            add(key, f"{key}: generic filler", kind="form")
        words = word_count(text)
        if not (0 if standard else low) <= words <= high:
            # Far too short (a quarter of the length) or too long is no letter at all: a hard stop in every mode (fix
            # round, 2026-12-12); a short paragraph of a real letter is not.
            far = not standard and (words < low / 4 or words > high * 2)
            add(key, f"{key}: {words} words, expected {low} to {high}", kind="hard" if far else "form")
        seen: set[str] = set()
        for finding in evidence.check(text, checked, kind="letter"):
            line = finding.message if finding.severity == "block" else f"needs confirmation: {finding.message}"
            if line in seen:
                continue
            seen.add(line)
            add(key, f"{key}: {line}", sentence=lettercheck.sentence_of(text, finding.text), rule=finding.rule,
                kind="hard" if finding.rule in lettercheck.HARD_RULES and finding.severity == "block" else "fact")
        for problem in _dash_problems(text):
            add(key, f"{key}: {problem}", kind="form")
        if "[" in text or "<" in text:
            add(key, f"{key}: contains a placeholder", kind="hard")
        gap = GAP_STATEMENT.search(text)
        if gap:
            add(key, f"{key}: states a gap ('{gap.group(0)}'); write only what the applicant can do",
                sentence=lettercheck.sentence_of(text, gap.group(0)), kind="fact")
        talk = task_talk(text, checked)
        if talk:
            add(key, f"{key}: talks about the writing task or the ad as a text ('{talk}'); a letter speaks to "
                "the employer", kind="hard")
        if GREETING.search(text):
            add(key, f"{key}: contains a greeting; the letter's own greeting is the only one", kind="hard")
        if checked.uses_ledger and not standard:
            # Each paragraph: at least one sentence of the person's experience, at most one bridge to the job
            # (Output quality, 2026-12-10).
            classes = [kind for _, kind in evidence.sentence_classes(text, checked)]
            if classes.count("bridge") > 1:
                add(key, f"{key}: {classes.count('bridge')} bridge sentences (what you want to bring or "
                    "take on); at most one per paragraph", kind="form")
            if "experience" not in classes:
                add(key, f"{key}: no sentence tells your experience from your facts; each paragraph needs one",
                    kind="form")
        for sentence in _sentences(text):
            if any(_overlap(sentence, proof) >= 0.6 for proof in proof_sentences):
                add(key, f"{key}: repeats a proof paragraph sentence: '{sentence[:80]}'", sentence=sentence,
                    kind="fact")
                break
    # The same sentence twice in one letter (Letters, 2026-12-11: the opening's sentence came again in the fit
    # paragraph).
    own = [(key, sentence) for key in ("intro", "company_paragraph") for sentence in _sentences(str(hook.get(key) or ""))]
    names = f"{checked.title} {checked.employer}"
    for number, (key, sentence) in enumerate(own):
        twin = next(((other_key, other) for other_key, other in own[number + 1:]
                     if _same_sentence(sentence, other, names)), None)
        if twin:
            add(twin[0], f"letter: the same sentence twice: '{sentence[:80]}'", sentence=twin[1], kind="fact")
            break
    # A fit paragraph names the employer or the job (Letters, 2026-12-11): one that names neither is about nobody.
    paragraph = " ".join(str(hook.get("company_paragraph") or "").split())
    if paragraph and hook.get("source") != "standard" and not names_job(paragraph, checked.employer, checked.title):
        add("company_paragraph", "company_paragraph: names neither the company nor the job", kind="form")
    return items


def judge_hook(
    hook: Mapping[str, object], facts_text: str, proof_text: str = "", *, facts: evidence.Facts | None = None,
    mode: str | None = None,
) -> tuple[list[str], list[dict[str, object]]]:
    """(problems that refuse the draft, marks) in the letter_check mode (fix round, 2026-12-12).

    strict: every problem refuses, no marks. review: the fact check never refuses; every sentence it doubts stays
    and becomes a mark {part, sentence, reasons} (a sentence the person confirmed before is not marked); hard stops
    and form problems (length, filler, dashes, bridge sentences, no experience) still refuse the draft, so the writer
    gets its correction as before. off: hard stops and form problems refuse, nothing is marked."""
    from . import lettercheck
    chosen = mode or lettercheck.mode()
    items = hook_items(hook, facts_text, proof_text, facts=facts)
    if chosen == "strict":
        return [str(item["problem"]) for item in items], []
    hard = [str(item["problem"]) for item in items if item["kind"] in {"hard", "form"}]
    if chosen == "off":
        return hard, []
    marks: dict[tuple[str, str], dict[str, object]] = {}
    for item in items:
        if item["kind"] != "fact":
            continue
        part = str(item["part"])
        sentence = str(item["sentence"] or "") or lettercheck.sentence_of(str(hook.get(part) or ""), "")
        if not sentence or lettercheck.is_confirmed(sentence):
            continue
        reason = lettercheck.plain(str(item["rule"]), str(item["problem"]).split(": ", 1)[-1]) if item["rule"] else \
            str(item["problem"]).split(": ", 1)[-1]
        entry = marks.setdefault((part, sentence), {"part": part, "sentence": sentence, "reasons": []})
        if reason not in entry["reasons"]:
            entry["reasons"].append(reason)
    return hard, list(marks.values())


_SMALL_WORDS = {"mich", "mir", "habe", "hatte", "eine", "einen", "einem", "einer", "dass", "sowie", "auch", "dabei",
                "diese", "dieser", "dieses", "diesem", "nach", "durch", "meine", "meiner", "meinem", "meinen", "ihre",
                "ihrer", "ihrem", "ihren", "wird", "werden", "sind", "bitte", "gern", "gerne", "sehr"}


def _same_sentence(sentence: str, other: str, names: str = "") -> bool:
    """Two sentences that say the same: most of their own words are the same, in either direction. Small words and
    the words of the job's title and employer (named in many sentences of a letter) do not count."""
    skip = _SMALL_WORDS | {word for word in re.findall(r"\w{4,}", names.casefold())}
    a = {word for word in re.findall(r"\w{4,}", sentence.casefold())} - skip
    b = {word for word in re.findall(r"\w{4,}", other.casefold())} - skip
    return min(len(a), len(b)) >= 3 and len(a & b) >= 0.8 * min(len(a), len(b))


_LEGAL_WORDS = {"gmbh", "mbh", "ag", "se", "kg", "kgaa", "ug", "ohg", "gbr", "ev", "inc", "ltd", "llc", "plc", "co",
                "haftungsbeschraenkt", "und", "der", "die", "das", "fuer", "von"}


def names_job(text: str, employer: str, title: str) -> bool:
    """Does a paragraph name the employer (a word of its name) or the job (a word of the ad's title)? True when
    neither is known."""
    from .germantext import fold
    words = {fold(word) for word in re.findall(r"[\wÄÖÜäöüß]+", text)}
    employer_words = {fold(word) for word in re.findall(r"[\wÄÖÜäöüß]+", employer or "")} - _LEGAL_WORDS
    title_words = {fold(word) for word in re.findall(r"[\wÄÖÜäöüß]+", title or "") if len(word) >= 4} - _LEGAL_WORDS
    if not employer_words and not title_words:
        return True
    employer_words = {word for word in employer_words if len(word) >= 3}
    return bool(words & employer_words) or bool(words & title_words) or any(
        word.startswith(other) or other.startswith(word) for word in words for other in title_words if len(word) >= 5)


def import_hooks(
    output_dir: str | Path, bank_path: str | Path, reply: str, *, force: bool = False,
) -> dict[str, object]:
    """Write hook.json for every hook in the reply that passes the checks."""
    destination = Path(output_dir)
    bank = load_paragraph_bank(bank_path)
    payload = extract_json(reply)
    folders: dict[str, tuple[Path, dict[str, object]]] = {}
    for manifest_path in destination.glob("*/application.json"):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        folders[str(manifest.get("application_id", "")).lower()] = (manifest_path.parent, manifest)
    written: list[str] = []
    rejected: dict[str, list[str]] = {}
    for item in payload["hooks"]:
        if not isinstance(item, dict):
            continue
        application_id = str(item.get("id", "")).strip().lower()
        if application_id not in folders:
            rejected[application_id or "?"] = ["no package with this id"]
            continue
        folder, manifest = folders[application_id]
        if manifest.get("submission_status") != "needs_hook" and not force:
            rejected[application_id] = [f"package is {manifest.get('submission_status')}, not needs_hook (use --force to replace)"]
            continue
        if (folder / "hook.json").exists() and not force:
            rejected[application_id] = ["hook.json already exists (use --force to replace)"]
            continue
        facts = _facts(folder, manifest, bank)
        facts_text = " ".join([facts["title"], facts["employer"], facts["ad"], all_evidence(bank), facts["proof"],
                               facts["further"], facts["applicant"]])
        hook = clean_hook({key: " ".join(str(item.get(key) or "").split()) for key in ("intro", "company_paragraph")})
        problems = check_hook(hook, facts_text, facts["proof"], facts=letter_facts(facts, bank))
        if problems:
            from .claude_writer import save_refused
            save_refused(folder, "batch", hook, problems)
            rejected[application_id] = problems
            continue
        (folder / "hook.json").write_text(json.dumps(hook, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(application_id)
    return {"written": written, "rejected": rejected}
