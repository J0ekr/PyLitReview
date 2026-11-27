#!/usr/bin/env python3
import argparse
import datetime
import itertools
import json
import os
import sys
import time

import pandas as pd

# Libraries/search-fields pylitreview.py actually has crawling logic for.
# Keep in sync with pylitreview.Library / pylitreview.SearchWhere.
VALID_LIBRARIES = {"IEEE", "ACM", "ScienceDirect", "Scopus"}
VALID_SEARCH_WHERE = {"Title", "Abstract", "TitleAbstract", "Text", "All"}

# (library, search_where) combos that are valid individually but have no
# crawling logic for that pair and would raise at crawl time (e.g. ACM's
# quick/Text search raises NotImplementedError) -- skipped per-row with a
# warning instead of generating a job guaranteed to crash the whole batch.
UNSUPPORTED_LIBRARY_SEARCH_WHERE = {("ACM", "Text")}

WILDCARD_CHARS = set("*?")

DEFAULT_YEAR_START = 1900


def _warn(message):
    print(f"Warning: {message}", file=sys.stderr)


def _filter_supported(requested, valid, field_name, path):
    supported = [item for item in requested if item in valid]
    for item in requested:
        if item not in valid:
            _warn(
                f"{field_name} value {item!r} not implemented in pylitreview.py yet "
                f"(only {sorted(valid)} are supported) in {path} -- skipping it"
            )
    if not supported:
        raise ValueError(f"No supported {field_name} value left after filtering {requested} in {path}")
    return supported


def _parse_date_bound(value, field_name, default_year, path):
    """
    Returns (year, exact_date). `year` feeds the live query (IEEE/ACM/
    ScienceDirect search URLs only accept a bare year); `exact_date` -- the
    original full date, if one was given -- is kept so a day-precise filter
    can be applied later against each entry's own date metadata, once bib
    files have been downloaded and merged.
    """
    try:
        return int(value), None
    except (TypeError, ValueError):
        pass

    try:
        parsed = datetime.date.fromisoformat(str(value))
        print(
            f"Note: '{field_name}' is a full date ({value!r}) in {path} -- IEEE/ACM/ScienceDirect's search "
            f"URLs only filter by year, so {parsed.year} is used for the live query; the exact date is kept "
            "in the job CSV for day-precise filtering after the bib files are merged.",
            file=sys.stderr,
        )
        return parsed.year, str(value)
    except ValueError:
        pass

    _warn(
        f"'{field_name}' must be a whole year (e.g. 2026) or an ISO date (YYYY-MM-DD), got {value!r} "
        f"in {path} -- falling back to {default_year}"
    )
    return default_year, None


def _warn_library_limitations(spec, path):
    """Flag known per-library query-syntax gaps (see libraries/*.py docstrings) that a bare pandas/CSV job row can't otherwise surface before the live crawl runs."""
    multiword_wildcard_keywords = sorted(
        {kw for group in spec["keyword_groups"] for kw in group if WILDCARD_CHARS & set(kw) and " " in kw}
    )
    if multiword_wildcard_keywords:
        _warn(
            f"These keyword_groups terms combine a wildcard (*/?) with a multi-word phrase -- untested "
            f"across all libraries: ACM/Scopus send wildcard terms unquoted, which loses phrase adjacency, "
            f"and IEEE always quotes terms, so it's unconfirmed whether a wildcard still works inside a "
            f"quoted multi-word phrase there: {multiword_wildcard_keywords} in {path}"
        )

    if "ScienceDirect" in spec["libraries"]:
        wildcard_keywords = sorted(
            {kw for group in spec["keyword_groups"] for kw in group if WILDCARD_CHARS & set(kw)}
        )
        if wildcard_keywords:
            _warn(
                f"ScienceDirect has no wildcard (*/?) syntax -- non-alphanumeric characters are simply "
                f"ignored there, so these keyword_groups terms won't prefix-match the way they do on "
                f"ACM/IEEE: {wildcard_keywords} in {path}"
            )

    if "IEEE" in spec.get("libraries", []) and (spec.get("date_start") or spec.get("date_end")):
        _warn(
            "IEEE's day-precise date filtering is NOT publication date -- it's confirmed to be "
            "\"Date Added to IEEE Xplore\" (index/add date). A full date was given, so IEEE rows will use "
            "that day-precise index-date range; give IEEE a bare year instead if you want publication-date "
            f"filtering in {path}"
        )

    if "Scopus" in spec.get("libraries", []) and (spec.get("date_start") or spec.get("date_end")):
        _warn(
            "Scopus has no day/month-precise date filtering -- only PUBYEAR AFT/BEF (year-level) is used, "
            f"so the exact date given is truncated to its year for the live Scopus query in {path}"
        )


def load_search_spec(path):
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)

    required = ["version", "created", "author", "libraries", "search_where", "keyword_groups"]
    missing = [k for k in required if k not in spec]
    if missing:
        raise ValueError(f"Missing required field(s) in {path}: {', '.join(missing)}")

    try:
        datetime.date.fromisoformat(spec["created"])
    except ValueError as e:
        raise ValueError(f"'created' must be an ISO date (YYYY-MM-DD), got {spec['created']!r}") from e

    spec["libraries"] = _filter_supported(spec["libraries"], VALID_LIBRARIES, "libraries", path)

    search_where = spec["search_where"]
    if isinstance(search_where, str):
        search_where = [search_where]
    spec["search_where"] = _filter_supported(search_where, VALID_SEARCH_WHERE, "search_where", path)

    if not spec["keyword_groups"] or any(not group for group in spec["keyword_groups"]):
        raise ValueError("keyword_groups must be a non-empty list of non-empty keyword lists")

    default_year_end = datetime.date.today().year
    spec["year_start"], spec["date_start"] = _parse_date_bound(
        spec.get("year_start", DEFAULT_YEAR_START), "year_start", DEFAULT_YEAR_START, path
    )
    spec["year_end"], spec["date_end"] = _parse_date_bound(
        spec.get("year_end", default_year_end), "year_end", default_year_end, path
    )

    _warn_library_limitations(spec, path)

    return spec


def build_job_rows(spec):
    # Each keyword group is a list of alternative terms; one term is taken from
    # every group and the terms are AND-ed together in the resulting search (see
    # pylitreview.py), matching the Key1..KeyN columns the crawler expects.
    combos = list(itertools.product(*spec["keyword_groups"]))
    num_keys = len(spec["keyword_groups"])

    # languages/publication_types have no matching filter logic in pylitreview.py
    # yet, so they're carried through as documentation only, not enforced.
    languages = "; ".join(spec.get("languages", []))
    publication_types = "; ".join(spec.get("publication_types", []))
    date_start = spec.get("date_start") or ""
    date_end = spec.get("date_end") or ""

    rows = []
    for library in spec["libraries"]:
        for search_where in spec["search_where"]:
            if (library, search_where) in UNSUPPORTED_LIBRARY_SEARCH_WHERE:
                _warn(
                    f"{library} has no crawling logic for search_where {search_where!r} (would raise at "
                    "crawl time) -- skipping this combo"
                )
                continue

            for combo in combos:
                row = {"Library": library}
                for i, keyword in enumerate(combo, start=1):
                    row[f"Key{i}"] = keyword
                row["YearStart"] = spec["year_start"]
                row["YearEnd"] = spec["year_end"]
                row["DateStart"] = date_start
                row["DateEnd"] = date_end
                row["SearchWhere"] = search_where
                row["Languages"] = languages
                row["PublicationTypes"] = publication_types
                row["Done"] = ""
                row["Url"] = ""
                rows.append(row)

    if not rows:
        raise ValueError("No (library, search_where) combo left to crawl after skipping unsupported ones")

    key_columns = [f"Key{i}" for i in range(1, num_keys + 1)]
    columns = (
        ["Library"] + key_columns
        + ["YearStart", "YearEnd", "DateStart", "DateEnd", "SearchWhere", "Languages", "PublicationTypes", "Done", "Url"]
    )
    return pd.DataFrame(rows, columns=columns)


def main():
    parser = argparse.ArgumentParser(description="Generate a PyLitReview crawl job CSV from a JSON search spec.")
    parser.add_argument("search_spec", help="Path to the JSON file describing the search")
    parser.add_argument("--jobs-dir", default="./jobs/", help="Output folder for the job CSV (default: ./jobs/)")
    args = parser.parse_args()

    spec = load_search_spec(args.search_spec)
    df = build_job_rows(spec)

    os.makedirs(args.jobs_dir, exist_ok=True)
    out_path = os.path.join(args.jobs_dir, f"job_{int(time.time())}.csv")
    df.to_csv(out_path, index=False)

    library_count = len(spec["libraries"])
    print(f"Wrote {len(df)} search jobs across {library_count} librar{'y' if library_count == 1 else 'ies'} to {out_path}")
    print(f"Search spec v{spec['version']} created {spec['created']} by {spec['author']}")


if __name__ == "__main__":
    main()
