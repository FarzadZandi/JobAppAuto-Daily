"""The two proof paragraphs of a letter, chosen by the ad's must-haves (Output quality, 2026-12-10).

Three real letters used proof paragraphs that had nothing to do with the job (pitch coding for a railway operations
role): the family's fixed pair went into every letter of the family. Now every paragraph of the bank that passes the
fact check (``applications.usable_paragraph_bank``) is a candidate, of any family. The ad's keywords are found as
ATS Match finds them (``keywords.extract``); a must-have counts when the person's confirmed facts back it
(``atsmatch.match`` over the ledger and the CV data) and the paragraph names it (the same matching, whole terms only).
The first proof serves the most backed must-haves, the second the most of those still open; nice-to-haves and the
family's own paragraphs break ties, then the bank's order. When neither proof serves a backed must-have the choice
says so (``fit`` False): the keyword window then shows "No example of yours fits this job's requirements" before
"Write my CV and letter". No model, no network.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

MUST_WEIGHT = 3.0


@dataclass
class Choice:
    keys: list[str]                     # "B01 paragraph 1", ...
    paragraphs: list[str]
    fit: bool                           # a chosen proof serves a backed must-have
    must: list[str] = field(default_factory=list)          # backed must-haves the two proofs name
    must_backed: list[str] = field(default_factory=list)   # every backed must-have of the ad

    def brief(self) -> dict[str, Any]:
        """The keys letter_brief.json keeps (``applications.package_proof`` reads them)."""
        return {"proof_source": "paragraph bank", "proof_paragraphs": list(self.paragraphs), "proof_keys": list(self.keys),
                "proof_fit": self.fit, "proof_must": list(self.must), "proof_must_backed": list(self.must_backed)}


def candidates(bank: Mapping[str, tuple[str, str]]) -> list[tuple[str, str, str]]:
    """(key, family, text) of every usable paragraph, in the bank's order (a paragraph still marked [FEHLT ...] or
    left empty by the fact check is none)."""
    from .applications import MISSING_EVIDENCE
    return [(f"{family} paragraph {number}", family, text) for family, pair in bank.items()
            for number, text in enumerate(pair, 1) if str(text or "").strip() and MISSING_EVIDENCE not in text]


def _backed_rows(ad: str, title: str, employer: str) -> tuple[Any, list[Any]]:
    from . import atsmatch, evidence, keywords
    configured = evidence.configured()
    cv = configured.get("cv") or {}
    bank = configured.get("bank") or {}
    tier2 = [str(item) for item in (bank.get("tier2_skills") or [])] if isinstance(bank, Mapping) else []
    extraction = keywords.extract(ad, title, employer, tools=[str(item) for item in cv.get("skills") or []])
    found = atsmatch.match(extraction, atsmatch.facts_of(cv, configured.get("ledger"), tier2=tier2), cv_data=cv)
    return extraction, [row for row in found.rows if row.status == "backed" and row.keyword.kind != "field"]


def served(extraction: Any, backed: list[Any], text: str) -> dict[str, float]:
    """The backed keywords one paragraph names, with their weight (must-haves count three times)."""
    from . import atsmatch
    rows = atsmatch.match(extraction, [atsmatch.Fact("proof", text, "cv", "applied")]).rows
    named = {row.keyword.concept for row in rows if row.status == "backed"}
    return {row.keyword.concept: float(row.keyword.weight) * (MUST_WEIGHT if row.keyword.is_must else 1.0)
            for row in backed if row.keyword.concept in named}


def choose(bank: Mapping[str, tuple[str, str]], family: str, *, ad: str, title: str = "", employer: str = "",
           fixed: Iterable[str] = ()) -> Choice | None:
    """Two proofs for this ad from the usable paragraphs, or None when fewer than two are usable. ``fixed``: keys that
    must stay (a letter already written against them)."""
    pool = candidates(bank)
    if len(pool) < 2:
        return None
    extraction, backed = _backed_rows(ad, title, employer)
    must = {row.keyword.concept: row.keyword.term for row in backed if row.keyword.is_must}
    scores = {key: served(extraction, backed, text) for key, _, text in pool}
    order = {key: index for index, (key, _, _) in enumerate(pool)}
    own = {key for key, owner, _ in pool if owner == family}
    texts = {key: text for key, _, text in pool}
    chosen: list[str] = [key for key in fixed if key in texts][:2]
    while len(chosen) < 2:
        covered = {concept for key in chosen for concept in scores[key]}
        left = [key for key, _, text in pool if key not in chosen and text not in {texts[item] for item in chosen}]
        if not left:
            return None
        chosen.append(max(left, key=lambda key: (
            sum(value for concept, value in scores[key].items() if concept not in covered and concept in must),
            sum(value for concept, value in scores[key].items() if concept not in covered),
            key in own, -order[key])))
    named = [must[concept] for concept in must if any(concept in scores[key] for key in chosen)]
    return Choice(keys=chosen, paragraphs=[texts[key] for key in chosen], fit=bool(named), must=named,
                  must_backed=list(must.values()))


def fit_of(texts: Iterable[str], *, ad: str, title: str = "", employer: str = "") -> dict[str, Any]:
    """For proofs chosen another way (experience bank, family pair): do they serve a backed must-have?"""
    extraction, backed = _backed_rows(ad, title, employer)
    must = {row.keyword.concept: row.keyword.term for row in backed if row.keyword.is_must}
    named_concepts = {concept for text in texts for concept in served(extraction, backed, text)}
    named = [term for concept, term in must.items() if concept in named_concepts]
    return {"proof_fit": bool(named), "proof_must": named, "proof_must_backed": list(must.values())}
