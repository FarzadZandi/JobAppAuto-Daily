from __future__ import annotations

import heapq
import logging
import random
import re
import sqlite3
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, Iterator, Mapping

from .adapters import adapter_for_url
from .adapters.base import JobAd, JobStub
from .adapters.arbeitsagentur import extract_external_job_text
from .config import Config
from .jdarchive import archive_drop
from .export import ScoredJob, write_checkpoint_outputs, write_outputs
from .fetch import FetchError, Fetcher
from .known import KnownPositions
from .scoring import load_keywords, score_text
from .store import SeenStore, canonicalize_url, identity_hash


LOGGER = logging.getLogger(__name__)
# The flag of an ad whose text could not be read (other_flags of the lists): Prepare lists it "open the ad yourself".
NO_AD_TEXT = "NO AD TEXT: open the ad yourself"


def is_staffing_agency(employer: str, configured_names: Iterable[str] = (), text: str = "") -> bool:
    """Flag likely staffing firms for review without removing their jobs: by the employer's name, a name of
    staffing_agency_names, or the agency's own words in the ad (Filter quality, 2026-12-11: "Personalvermittlung",
    "Arbeitnehmerüberlassung", "für unseren Kunden")."""
    normalized = unicodedata.normalize("NFKD", employer).encode("ascii", "ignore").decode("ascii").casefold()
    normalized = " ".join(normalized.split())
    generic_terms = ("arbeitnehmeruberlassung", "personalmanagement", "personaldienstleistung")
    configured = (
        unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").casefold().strip()
        for name in configured_names
    )
    if any(term in normalized for term in (*generic_terms, *(term for term in configured if term))):
        return True
    from .fitgate import is_agency
    return is_agency(employer, text)


def no_ad_text(ad: JobAd) -> bool:
    """Filter quality (2026-12-11): after the employer's page could not be read, the ad has no text of its own when
    the board's page had no description (only the link to the employer) or what is left is a stub."""
    from .fitgate import is_stub
    return ad.raw_meta.get("description_found") is False or is_stub(ad.full_text, ad.title, ad.employer)


@dataclass
class BoardStats:
    pages_walked: int = 0
    advertised_total: int | None = None
    listings_seen: int = 0
    details_considered: int = 0
    new_advertisements: int = 0
    previously_seen: int = 0
    already_handled: int = 0
    in_run_duplicates: int = 0
    priority: int = 0
    review: int = 0
    de_required: int = 0
    academische: int = 0
    industry_phd: int = 0
    failures: int = 0
    external_details_used: int = 0
    external_detail_failures: int = 0
    full_time_results: int = 0
    other_results: int = 0
    dropped: Counter[str] = field(default_factory=Counter)
    families: Counter[str] = field(default_factory=Counter)
    elapsed: float = 0.0
    # Search fix (2026-12-12): per CV version of urls.txt, the ads read (detail pages) and kept (not dropped).
    group_read: Counter[str] = field(default_factory=Counter)
    group_kept: Counter[str] = field(default_factory=Counter)


def _since_cutoff(value: str | None) -> date | None:
    if not value:
        return None
    match = re.fullmatch(r"(\d+)d", value.strip().lower())
    if not match:
        raise ValueError("--since must look like 3d or 14d")
    return date.today() - timedelta(days=int(match.group(1)))


def _is_recent(stub: JobStub, cutoff: date | None) -> bool:
    if cutoff is None or not stub.posted_date:
        return True
    try:
        posted = date.fromisoformat(stub.posted_date) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stub.posted_date) else date(*map(int, reversed(stub.posted_date.split("."))))
        return posted >= cutoff
    except (ValueError, TypeError):
        return True


def enrich_external_description(ad: JobAd, fetcher: Fetcher) -> tuple[JobAd, bool]:
    external_url = str(ad.raw_meta.get("external_url") or "")
    if not external_url:
        return ad, False
    external = fetcher.get(external_url, cache_detail=True)
    external_text = extract_external_job_text(external.text)
    if len(external_text) < 200:
        raise ValueError(f"External description was too short: {external_url}")
    return replace(
        ad,
        full_text=f"{ad.full_text}\n{external_text}".strip(),
        raw_meta=ad.raw_meta | {
            "external_final_url": external.url,
            "external_description_used": True,
        },
    ), True


def _pause_before_position(completed: int, next_position: int, config: Config, *, batch_pause: bool = False) -> float:
    """Pause between advertisements even when their detail pages come from cache."""
    if completed <= 0:
        return 0.0
    if batch_pause:
        pause = random.uniform(config.position_batch_pause_min, config.position_batch_pause_max)
        LOGGER.info(
            "Batch pause after %s positions before detail %s: %.1f seconds",
            completed,
            next_position,
            pause,
        )
    else:
        pause = random.uniform(config.position_delay_min, config.position_delay_max)
        LOGGER.info("Short pause before detail %s: %.1f seconds", next_position, pause)
    time.sleep(pause)
    return pause


def _posted(stub: JobStub) -> date:
    """The day an ad was published (date.min when the board gives none or an unknown form)."""
    text = str(stub.posted_date or "").strip()
    try:
        if re.match(r"\d{4}-\d{2}-\d{2}", text):
            return date.fromisoformat(text[:10])
        if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}", text):
            day, month, year = map(int, text.split("."))
            return date(year, month, day)
    except ValueError:
        pass
    return date.min


@dataclass
class _Search:
    url: str
    adapter: object
    board_stats: BoardStats
    closed: bool = False



def _newest_first(search: _Search, fetcher: Fetcher, page_cap: int | None, window: int) -> Iterator[tuple[JobStub, object, BoardStats]]:
    """One search's ads, each listing page newest first. A listing failure ends this search only (counted)."""
    listing = search.adapter.iter_listing(search.url, fetcher, page_cap)
    buffer: list[JobStub] = []
    try:
        while True:
            started = time.monotonic()
            try:
                stub = next(listing)
            except StopIteration:
                break
            except (FetchError, ValueError, KeyError, OSError) as exc:
                search.board_stats.failures += 1
                LOGGER.warning("Skipping source %s after listing failure: %s", search.url, exc)
                break
            except Exception:
                search.board_stats.failures += 1
                raise
            finally:
                search.board_stats.elapsed += time.monotonic() - started
            buffer.append(stub)
            if len(buffer) >= window:
                buffer.sort(key=_posted, reverse=True)
                for item in buffer:
                    yield item, search.adapter, search.board_stats
                buffer = []
        buffer.sort(key=_posted, reverse=True)
        for item in buffer:
            yield item, search.adapter, search.board_stats
    finally:
        _close(search)


def _close(search: _Search) -> None:
    if not search.closed:
        search.closed = True
        search.board_stats.pages_walked += getattr(search.adapter, "pages_walked", 0)
        total = getattr(search.adapter, "last_total_results", None)
        if total is not None:
            search.board_stats.advertised_total = total
        note = getattr(search.adapter, "last_note", "")
        if note:
            LOGGER.warning("Source %s: %s", search.url, note)
            print(f"Career page {search.url.split(':', 1)[-1][:100]}: {note}", flush=True)


def _close_searches(searches: list[_Search]) -> None:
    """Count the pages of the searches the cap stopped (a finished search counted itself)."""
    for search in searches:
        _close(search)


def _window(ad_cap: int | None, groups: int) -> int:
    """How many listed ads a search reads ahead to put the newest first: the Jobsuche has no sort order to ask for,
    so twice a version's share of the cap, in whole listing pages of 25, two to four pages (all ads read: one)."""
    if not ad_cap:
        return 25
    share = -(-ad_cap // max(1, groups))
    return 25 * min(4, max(2, -(-2 * share // 25)))


def _search_streams(urls: list[str], groups: Mapping[str, str], fetcher: Fetcher, page_cap: int | None,
                    stats: dict[str, BoardStats], ad_cap: int | None = None) -> tuple[dict[str, Iterator[tuple[JobStub, object, BoardStats]]], list[_Search]]:
    """Search fix (2026-12-12): one stream of ads per CV version (a search without a version is its own stream), in
    the order of urls; inside a version its searches are merged, the newest ad first."""
    members: dict[str, list[_Search]] = {}
    for url in urls:
        adapter = adapter_for_url(url)
        search = _Search(url, adapter, stats.setdefault(adapter.name, BoardStats()))
        members.setdefault(groups.get(url) or url, []).append(search)
    window = _window(ad_cap, len(members))
    streams: dict[str, Iterator[tuple[JobStub, object, BoardStats]]] = {}
    for name, searches in members.items():
        parts = [_newest_first(search, fetcher, page_cap, window) for search in searches]
        streams[name] = parts[0] if len(parts) == 1 else heapq.merge(*parts, key=lambda item: _posted(item[0]), reverse=True)
    return streams, [search for searches in members.values() for search in searches]


def run(
    urls: Iterable[str], config: Config, *, max_pages: int | None = None, max_ads: int | None = None,
    since: str | None = None, output_dir: str | Path | None = None, groups: Mapping[str, str] | None = None,
) -> tuple[Path, Path, dict[str, BoardStats]]:
    """Read the searches' ads and write the job lists. `groups` maps a search URL to its CV version (the "# B01"
    lines of urls.txt): the detail cap is shared between the versions (Search fix, 2026-12-12)."""
    urls = [url.strip() for url in urls if url.strip()]
    if not urls:
        raise ValueError("At least one --url or a non-empty --urls-file is required")
    configured_max_pages = config.max_pages if max_pages is None else max_pages
    configured_max_ads = config.max_ads if max_ads is None else max_ads
    if configured_max_pages < 0:
        raise ValueError("--max-pages must be zero (unlimited) or positive")
    if configured_max_ads < 0:
        raise ValueError("--max-ads must be zero (unlimited) or positive")
    page_cap = configured_max_pages or None
    ad_cap = configured_max_ads or None
    keywords, cutoff = load_keywords(config.keywords_path), _since_cutoff(since)
    # Filter quality (2026-12-11): the person's stations, degrees and targets for the profession and split gates.
    from .fitgate import background_from_config
    person = background_from_config(config)
    fetcher, store = Fetcher(config), SeenStore(config.database_path)
    # Jobs in the tracker (also those entered by hand) or with a package are never loaded again.
    known = KnownPositions.load(config.application_archive_dir / "Bewerbungs_Tracker.xlsx", config.application_output_dir)
    run_id, started_all = store.start_run(), time.monotonic()
    scored_jobs: list[ScoredJob] = []
    pending_seen: list[tuple[str, str, str, str]] = []
    pending_urls: set[str] = set()
    pending_identities: set[str] = set()
    stats: dict[str, BoardStats] = {}
    searches: list[_Search] = []
    details_attempted, status = 0, "complete"
    outputs_written = False
    next_batch_pause_at = random.randint(config.position_batch_size_min, config.position_batch_size_max)
    try:
        # Search fix (2026-12-12): the detail cap is shared. Each CV version (the "# B01" groups of urls.txt) takes its
        # turn, so the last version's searches are read too; inside a version its searches are merged, newest ad first.
        streams, searches = _search_streams(urls, groups or {}, fetcher, page_cap, stats, ad_cap)
        for name in streams:
            if name in (groups or {}).values():
                for board_stats in stats.values():
                    board_stats.group_read[name] += 0
                    board_stats.group_kept[name] += 0
        cap_reached = False
        while streams and not cap_reached:
            for name in list(streams):
                stream = streams[name]
                while True:
                    try:
                        item = next(stream)
                    except StopIteration:
                        del streams[name]
                        break
                    stub, adapter, board_stats = item
                    started = time.monotonic()
                    board_stats.listings_seen += 1
                    if not _is_recent(stub, cutoff):
                        continue
                    stub_url_key = canonicalize_url(stub.url)
                    stub_identity_key = identity_hash(stub.title, stub.employer)
                    if stub_url_key in pending_urls or stub_identity_key in pending_identities:
                        board_stats.in_run_duplicates += 1
                        continue
                    if store.is_seen(stub.url, stub.title, stub.employer):
                        board_stats.previously_seen += 1
                        continue
                    if known.match(stub.title, stub.employer):
                        board_stats.already_handled += 1
                        pending_seen.append((stub.url, stub.title, stub.employer, adapter.name))
                        pending_urls.add(stub_url_key)
                        pending_identities.add(stub_identity_key)
                        continue
                    if ad_cap is not None and details_attempted >= ad_cap:
                        LOGGER.warning("Reached the configured detail-page cap of %s", ad_cap)
                        cap_reached = True
                        break
                    if adapter.requires_position_delay:
                        is_batch_pause = details_attempted >= next_batch_pause_at
                        _pause_before_position(
                            details_attempted,
                            details_attempted + 1,
                            config,
                            batch_pause=is_batch_pause,
                        )
                        if is_batch_pause:
                            next_batch_pause_at = details_attempted + random.randint(
                                config.position_batch_size_min,
                                config.position_batch_size_max,
                            )
                    board_stats.new_advertisements += 1
                    board_stats.details_considered += 1
                    details_attempted += 1
                    if name in (groups or {}).values():
                        board_stats.group_read[name] += 1
                    LOGGER.info("Detail %s/%s: %s", details_attempted, ad_cap or "all", stub.title)
                    try:
                        ad = adapter.load_detail(stub, fetcher)
                        external_url = str(ad.raw_meta.get("external_url") or "")
                        no_text = False
                        if external_url:
                            try:
                                ad, used = enrich_external_description(ad, fetcher)
                                if used:
                                    board_stats.external_details_used += 1
                            except (FetchError, ValueError) as exc:
                                board_stats.external_detail_failures += 1
                                LOGGER.warning("Could not retrieve external description %s: %s", external_url, exc)
                                # The employer's page was too short or failed: without its own description the ad
                                # has no text and never gets a package ("open the ad yourself").
                                no_text = no_ad_text(ad)
                        ad = replace(
                            ad,
                            raw_meta=ad.raw_meta | {
                                "is_staffing_agency": is_staffing_agency(
                                    ad.employer, config.staffing_agency_names, ad.full_text),
                            },
                        )
                        result = score_text(
                            ad.title,
                            ad.full_text,
                            keywords,
                            config.thresholds,
                            employment_type=ad.employment_type,
                            employer=ad.employer,
                            person=person,
                        )
                        # Search fix (2026-12-12): a saved text that is only page code is no ad text either.
                        if not no_text:
                            from .fitgate import page_code_only
                            no_text = page_code_only(ad.full_text, ad.title, ad.employer)
                        if no_text:
                            result = replace(result, other_flags=(*result.other_flags, NO_AD_TEXT))
                        scored_jobs.append(ScoredJob(ad, adapter.name, result))
                        if result.employment_format == "FULL-TIME / VOLLZEIT":
                            board_stats.full_time_results += 1
                        else:
                            board_stats.other_results += 1
                        pending_seen.append((ad.url, ad.title, ad.employer, adapter.name))
                        pending_urls.update((stub_url_key, canonicalize_url(ad.url)))
                        pending_identities.update((stub_identity_key, identity_hash(ad.title, ad.employer)))
                        kept = True
                        if result.band == "PRIORITY":
                            board_stats.priority += 1
                        elif result.band == "REVIEW":
                            board_stats.review += 1
                        elif result.band == "DE REQUIRED":
                            board_stats.de_required += 1
                        elif result.band == "ACADEMISCHE":
                            board_stats.academische += 1
                        elif result.band in {"TOP", "CHECK"}:
                            board_stats.industry_phd += 1
                        else:
                            kept = False
                            board_stats.dropped[result.drop_stage or "ranking"] += 1
                            archive_drop(config.jd_archive_dir, ad, result, reason=result.reason or result.drop_stage or "ranking")
                        if kept and name in (groups or {}).values():
                            board_stats.group_kept[name] += 1
                        if result.primary_cv_family:
                            board_stats.families[result.primary_cv_family.split()[0]] += 1
                    except (FetchError, ValueError, KeyError) as exc:
                        board_stats.failures += 1
                        LOGGER.warning("Skipping %s after detail failure: %s", stub.url, exc)
                    finally:
                        board_stats.elapsed += time.monotonic() - started
                    if details_attempted % config.checkpoint_every == 0:
                        write_checkpoint_outputs(
                            scored_jobs,
                            output_dir or config.output_dir,
                            run_id,
                            home_coordinates=config.home_coordinates,
                        )
                    break  # one ad, then the next CV version's turn
                if cap_reached:
                    break
        _close_searches(searches)
        paths = write_outputs(
            scored_jobs, output_dir or config.output_dir, keywords=keywords,
            home_coordinates=config.home_coordinates, person=person,
        )
        outputs_written = True
        for seen_args in pending_seen:
            store.mark_seen(*seen_args)
        summary = {name: vars(value) | {"dropped": dict(value.dropped), "families": dict(value.families)} for name, value in stats.items()}
        summary["elapsed_total"] = time.monotonic() - started_all
        store.finish_run(run_id, status, summary)
        _maintain_store(store, config.application_output_dir)
        return paths[0], paths[1], stats
    except BaseException:
        _close_searches(searches)
        status = "interrupted" if isinstance(__import__('sys').exc_info()[1], KeyboardInterrupt) else "failed"
        if scored_jobs and not outputs_written:
            try:
                write_outputs(
                    scored_jobs, output_dir or config.output_dir, keywords=keywords,
                    home_coordinates=config.home_coordinates, person=person,
                )
                outputs_written = True
            except Exception as exc:
                LOGGER.error("Could not write final partial workbooks: %s", exc)
        if outputs_written:
            for seen_args in pending_seen:
                store.mark_seen(*seen_args)
        summary = {
            name: vars(value) | {"dropped": dict(value.dropped), "families": dict(value.families)}
            for name, value in stats.items()
        }
        summary["elapsed_total"] = time.monotonic() - started_all
        store.finish_run(run_id, status, summary)
        _maintain_store(store, config.application_output_dir)
        raise


def _packaged_urls(output_dir: str | Path) -> set[str]:
    urls: set[str] = set()
    for path in Path(output_dir).glob("*/application.json"):
        try:
            manifest = __import__("json").loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        for key in ("url", "application_url", "original_url"):
            if manifest.get(key):
                urls.add(str(manifest[key]))
    return urls


def _maintain_store(store: SeenStore, output_dir: str | Path) -> None:
    try:
        store.maintain(_packaged_urls(output_dir))
    except (OSError, sqlite3.Error) as error:
        LOGGER.warning("Could not compact seen history: %s", error)


def format_summary(stats: dict[str, BoardStats]) -> str:
    lines = ["Run summary"]
    totals = Counter()
    families = Counter()
    elapsed = 0.0
    for value in stats.values():
        for key in (
            "listings_seen", "details_considered", "new_advertisements", "previously_seen", "already_handled", "in_run_duplicates",
            "priority", "review", "failures", "full_time_results", "other_results",
            "de_required", "academische", "industry_phd",
            "external_details_used", "external_detail_failures",
        ):
            totals[key] += getattr(value, key)
        families.update(value.families)
        elapsed += value.elapsed
        totals["dropped_total"] += sum(value.dropped.values())
        for stage, count in value.dropped.items():
            totals[f"drop_{stage}"] += count
    lines.append(
        "listings seen={listings_seen}, detail pages considered={details_considered}, new advertisements={new_advertisements}, "
        "previously seen={previously_seen}, already applied or rejected={already_handled}, in-run duplicates={in_run_duplicates}, dropped={dropped_total}, PRIORITY={priority}, REVIEW={review}, "
        "DE Required={de_required}, Academische={academische}, INDUSTRY-PhD={industry_phd}, "
        "failures={failures}, external descriptions used={external_details_used}, "
        "external description failures={external_detail_failures}, elapsed={elapsed:.1f}s".format(**totals, elapsed=elapsed)
    )
    drop_stages = sorted(
        (key.removeprefix("drop_"), count)
        for key, count in totals.items()
        if key.startswith("drop_") and count
    )
    lines.append("Drops by stage: " + (", ".join(f"{stage}={count}" for stage, count in drop_stages) or "none"))
    lines.append("Output groups: Vollzeit={full_time_results}, Other={other_results}".format(**totals))
    lines.append("Primary CV families: " + (", ".join(f"{code}={families[code]}" for code in sorted(families)) or "none"))
    read, kept = group_counts(stats)
    if read:
        lines.append("Ads per CV version of urls.txt: " + "; ".join(
            f"{name} read={read[name]} kept={kept.get(name, 0)}" for name in read))
    return "\n".join(lines)


def group_counts(stats: dict[str, BoardStats]) -> tuple[dict[str, int], dict[str, int]]:
    """Search fix (2026-12-12): per CV version of urls.txt, the ads read and kept, versions in urls.txt order."""
    read: dict[str, int] = {}
    kept: dict[str, int] = {}
    for value in stats.values():
        for name, count in value.group_read.items():
            read[name] = read.get(name, 0) + count
        for name, count in value.group_kept.items():
            kept[name] = kept.get(name, 0) + count
    return read, kept
