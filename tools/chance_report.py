"""How often each chance band led to an invitation (Winnability chat, 2026-12-10; setting ``queue_order: chance``).

Reads the tracker (Bewerbungen/Bewerbungs_Tracker.xlsx, sheet "Bewerbungen"): the column "Chance" (the score when
the person pressed "Ich bewerbe mich") and the column "Ergebnis" (kept by hand). An application counts once its
Ergebnis is no longer "Offen": "Interview" and "Angebot" are invitations, "Abgelehnt ..." are not. Once at least 20
applications have both, it prints the invitation rate per band (Strong, Good, Stretch, Long shot). It never changes
a weight: whether the weights should change is a decision for the person and HQ.

Usage: python tools/chance_report.py [--tracker PATH] [--config config.yaml] [--min 20]
"""
from __future__ import annotations

import argparse
import statistics
import sys
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable, Mapping

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jobfilter import chance  # noqa: E402

INVITED = ("interview", "angebot", "einladung", "offer")
REJECTED = ("abgelehnt", "absage", "rejected")
MINIMUM = 20


def outcomes(path: Path) -> list[tuple[int, bool]]:
    """(chance, invited) of every row that has a chance and a decided Ergebnis."""
    from openpyxl import load_workbook
    workbook = load_workbook(BytesIO(path.read_bytes()), read_only=True, data_only=True)
    try:
        if "Bewerbungen" not in workbook.sheetnames:
            return []
        rows = workbook["Bewerbungen"].iter_rows(values_only=True)
        headers = [str(value or "").strip() for value in next(rows, ())]
        if "Chance" not in headers or "Ergebnis" not in headers:
            return []
        at_chance, at_result = headers.index("Chance"), headers.index("Ergebnis")
        found = []
        for values in rows:
            score, result = values[at_chance] if at_chance < len(values) else None, \
                str(values[at_result] or "").casefold() if at_result < len(values) else ""
            try:
                number = int(float(score))
            except (TypeError, ValueError):
                continue
            if any(word in result for word in INVITED):
                found.append((number, True))
            elif any(word in result for word in REJECTED):
                found.append((number, False))
        return found
    finally:
        workbook.close()


def report(found: Iterable[tuple[int, bool]], bands: Mapping[str, float] | None = None,
           minimum: int = MINIMUM) -> dict[str, Any]:
    found = list(found)
    result: dict[str, Any] = {"outcomes": len(found), "minimum": minimum, "ready": len(found) >= minimum, "bands": {}}
    if not result["ready"]:
        return result
    for name in chance.BANDS:
        rows = [invited for score, invited in found if chance.band(score, bands) == name]
        result["bands"][name] = {"applications": len(rows), "invited": sum(rows),
                                 "rate": round(100 * sum(rows) / len(rows), 1) if rows else None}
    invited = [score for score, yes in found if yes]
    others = [score for score, yes in found if not yes]
    result["median_invited"] = statistics.median(invited) if invited else None
    result["median_not_invited"] = statistics.median(others) if others else None
    return result


def lines(result: Mapping[str, Any]) -> list[str]:
    if not result["ready"]:
        return [f"{result['outcomes']} application(s) have a chance and an outcome in the tracker; the report needs "
                f"{result['minimum']} ({result['minimum'] - result['outcomes']} more). Keep the column Ergebnis up to date."]
    out = [f"Invitation rate per band ({result['outcomes']} applications with an outcome):"]
    for name, row in result["bands"].items():
        rate = "no application" if row["rate"] is None else f"{row['rate']} % ({row['invited']} of {row['applications']})"
        out.append(f"  {name:<9} {rate}")
    out.append(f"Median chance: invited {result['median_invited']}, not invited {result['median_not_invited']}.")
    out.append("No weight was changed. If the bands do not separate invitations, tell HQ.")
    return out


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tracker", type=Path)
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--min", type=int, default=MINIMUM, help="outcomes needed before rates are printed")
    args = parser.parse_args(argv)
    bands = None
    tracker = args.tracker
    if tracker is None or args.config.exists():
        from jobfilter.config import Config
        try:
            config = Config.load(args.config, validate=False)
        except (OSError, ValueError) as error:
            print(f"config not readable: {error}")
            return 1
        bands = chance.settings(config.chance_weights or {})["bands"]
        tracker = tracker or config.application_archive_dir / "Bewerbungs_Tracker.xlsx"
    if not tracker.is_file():
        print(f"Tracker not found: {tracker}")
        return 1
    for line in lines(report(outcomes(tracker), bands, args.min)):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
