"""The proposal of CV versions for the person (Setup for anyone, 2026-12-11; guide stages 4 and sitting 2).

How the number of CV versions is decided (guide/04_families_optimum_n.md, step 6): the smallest number of families
that covers the person's market while keeping a different positioning; a family needs its own market (about 10 to 15
ads, or a niche with a reason) and its own proofs. This tool makes the last part mechanical: two families that would
lead with the same proofs (their primary evidence ids, the facts the CV and the letter put first) are one CV in two
names, so it recommends merging the smaller into the larger. It writes, per family, one line of reason (its
definition), the number of ads found for it and its proofs, so the person can confirm the whole proposal with one
click in the results box of sitting 2.

What justifies one, two or three CV versions:
  one    every group of ads asks for the same proofs (the top two primary evidence ids are the same), or only one
         group has its own market;
  two    two groups of ads, each with its own market and each led by other proofs (different top two evidence ids,
         so the CV's first lines and the letter's two proof paragraphs differ);
  three  a third group that passes the same two tests against both others.

Inputs: workspace/families/role_families.json (schema templates/role_families.schema.json: family_id, name_de,
definition, market_count, evidence_ids_primary) and, when given, the vacancies of stage 3 (their claude_family labels
are counted instead of market_count). No network, no model.

Usage: python3 tools/family_proposal.py workspace/families/role_families.json [--vacancies workspace/market/vacancies]
                                         [--out workspace/families/proposal.json] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass

NICHE = 10           # fewer ads than this: a niche that needs its own reason (guide/04 step 6, market support)
SHARED = 2 / 3       # the share of primary proofs two families have in common from which they are one CV


def counts(vacancies: Path | None) -> dict[str, int]:
    """Main ads per family code, from the vacancies' claude_family labels."""
    if not vacancies or not vacancies.is_dir():
        return {}
    from vacancy_io import load
    found: dict[str, int] = {}
    for item in load(vacancies, "main"):
        code = str(item.get("family") or "").strip()
        if code:
            found[code] = found.get(code, 0) + 1
    return found


def proofs(family: dict) -> list[str]:
    return [str(value) for value in family.get("evidence_ids_primary") or [] if str(value).strip()]


def shared(left: list[str], right: list[str]) -> float:
    a, b = set(left[:2]), set(right[:2])
    return len(a & b) / len(a | b) if a and b else 0.0


def propose(families: list[dict], ads: dict[str, int]) -> dict:
    """Each family with its ads, reason and proofs; the merges of families that share their proofs."""
    rows = []
    for family in families:
        code = str(family["family_id"])
        rows.append({"family": code, "name": str(family.get("name_de") or code),
                     "reason": str(family.get("definition") or "").strip(),
                     "ads": int(ads.get(code, family.get("market_count") or 0)), "proofs": proofs(family),
                     "titles": [str(title) for title in family.get("representative_titles_de") or []][:3]})
    merges = []
    merged: dict[str, str] = {}
    order = sorted(rows, key=lambda row: -row["ads"])
    for index, row in enumerate(order):
        if row["family"] in merged:
            continue
        for other in order[index + 1:]:
            if other["family"] in merged or not row["proofs"] or not other["proofs"]:
                continue
            if shared(row["proofs"], other["proofs"]) >= SHARED:
                merged[other["family"]] = row["family"]
                common = sorted(set(row["proofs"][:2]) & set(other["proofs"][:2]))
                merges.append({"merge": other["family"], "into": row["family"], "proofs": common,
                               "why": f"{other['name']} would lead with the same proofs ({', '.join(common)}) as {row['name']}"})
    kept = [row for row in rows if row["family"] not in merged]
    for row in kept:
        row["ads_after"] = row["ads"] + sum(other["ads"] for other in rows if merged.get(other["family"]) == row["family"])
        row["niche"] = row["ads_after"] < NICHE
    return {"families": rows, "merges": merges, "versions": len(kept), "kept": [row["family"] for row in kept],
            "ads": sum(row["ads"] for row in rows)}


def question(result: dict) -> dict:
    """The one question of the results box about the CV versions: one click confirms the whole proposal."""
    names = "; ".join(f"{row['name']} ({row['ads_after']} ads)" for row in result["families"] if row["family"] in result["kept"])
    joined = " ".join(f"{item['why']}, so it joins {item['into']}." for item in result["merges"])
    text = f"These are the {result['versions']} CV version(s) I propose: {names}. {joined} Is this right?".replace("  ", " ")
    return {"id": "market", "question": text.strip(), "options": ["Ja, so passt es", "Ändern"],
            "example": "Ändern: Stellen im Einkauf bitte auch"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("families", type=Path, help="workspace/families/role_families.json")
    parser.add_argument("--vacancies", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", type=Path, help="also write the proposal as JSON (workspace/families/proposal.json)")
    args = parser.parse_args(argv)
    families = json.loads(args.families.read_text(encoding="utf-8"))
    result = propose(families, counts(args.vacancies))
    result["question"] = question(result)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    print(f"Proposal: {result['versions']} CV version(s) from {len(result['families'])} candidate(s), {result['ads']} ads read")
    for row in result["families"]:
        merge = next((item for item in result["merges"] if item["merge"] == row["family"]), None)
        line = f"  {row['family']} {row['name']}: {row['ads']} ads; {row['reason']} (proofs {', '.join(row['proofs']) or 'none'})"
        if merge:
            line += f"  -> merge into {merge['into']}: same proofs {', '.join(merge['proofs'])}"
        elif row.get("niche"):
            line += f"  (a niche with {row['ads_after']} ads: keep it only with a reason)"
        print(line)
    print(f"Question: {result['question']['question']} ({' / '.join(result['question']['options'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
