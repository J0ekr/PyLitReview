#!/usr/bin/env python3
import argparse
import datetime
import itertools
import json
import os
import sys
import time

import pandas as pd

# Libraries pylitreview.py actually has crawling logic for.
# Keep in sync with pylitreview.Library.
VALID_LIBRARIES = {"IEEE", "ACM", "ScienceDirect", "Scopus"}

# Simple field names a user can pick for `search_where`; each selected field is
# OR-ed per keyword (a keyword may match in any one of them), keywords
# themselves stay AND-ed together. An empty list means no field restriction at
# all -- search everywhere. Keep in sync with libraries.base.VALID_SEARCH_FIELDS.
VALID_SEARCH_FIELDS = {"Title", "Abstract", "Keywords"}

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


def _filter_search_fields(requested, path):
    """
    Like _filter_supported, but for `search_where`: an empty result is valid
    (it means "search everywhere"), so unsupported values are dropped with a
    warning instead of raising.
    """
    valid = []
    for item in requested:
        if item in VALID_SEARCH_FIELDS:
            valid.append(item)
        else:
            _warn(
                f"search_where value {item!r} not implemented in pylitreview.py yet "
                f"(only {sorted(VALID_SEARCH_FIELDS)} are supported) in {path} -- skipping it"
            )
    return valid


def _parse_date_bound(value, field_name, default_year, path):
    """
    Returns (year, exact_date). `year` feeds the live query (IEEE/ACM/
    ScienceDirect search URLs only accept a bare year); `exact_date` -- the
    original full date, if one was given -- is kept so a day-precise filter
    can be applied later against each entry's own date metadata, once bib
    files have been downloaded and merged.

    A whole year of 0 or less (e.g. a `year_start` of "0" meaning "no real
    lower bound") is normalized to `default_year` instead of being sent to a
    library's search URL literally -- IEEE/ACM/Scopus's date-range params
    expect a plausible real year, not a sentinel like 0.
    """
    try:
        year = int(value)
    except (TypeError, ValueError):
        pass
    else:
        if year <= 0:
            _warn(
                f"'{field_name}' is {value!r} in {path} -- treated as \"no real bound\" and normalized "
                f"to {default_year} for the live query (library search URLs need a plausible year, not {value!r})"
            )
            return default_year, None
        return year, None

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

    if "IEEE" in spec.get("libraries", []) and "Keywords" in spec["search_where"]:
        _warn(
            "IEEE has no confirmed query field-tag for a Keywords field in Command Search, so 'Keywords' is "
            "dropped from the OR-group for IEEE rows; if no other requested search_where field is supported "
            f"either, IEEE falls back to an unrestricted 'All Metadata' search for those rows in {path}"
        )

    if "ScienceDirect" in spec.get("libraries", []) and spec["search_where"] and set(spec["search_where"]) != {"Title"}:
        _warn(
            "ScienceDirect only exposes three search-field presets (title-only, 'tak' for title+abstract+"
            "keywords combined, or everywhere) -- any search_where other than exactly ['Title'] or [] is "
            f"approximated via 'tak', which also includes Title even if it wasn't requested, in {path}"
        )

    if spec.get("publication_types"):
        _warn(
            f"'publication_types' ({spec['publication_types']}) is not enforced by any crawler yet -- it's "
            "carried into the job CSV as documentation only, so every row searches across all publication "
            "types regardless of this setting. ACM has confirmed facets (ConceptID=118222 Proceedings / "
            "118230 Journals, single-valued -- can't request both in one query; ContentItemType=research-"
            "article filters by content type instead, excluding semi-archival content like abstracts/posters/"
            "tutorials, but it's unconfirmed whether that also covers full conference papers) -- which axis "
            f"to use is still an open decision, deferred for now, in {path}"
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
    spec["search_where"] = sorted(set(_filter_search_fields(search_where, path)))

    if not spec["keyword_groups"] or any(not group for group in spec["keyword_groups"]):
        raise ValueError("keyword_groups must be a non-empty list of non-empty keyword lists")

    year_start_given = "year_start" in spec
    year_end_given = "year_end" in spec

    default_year_end = datetime.date.today().year
    spec["year_start"], spec["date_start"] = _parse_date_bound(
        spec.get("year_start", DEFAULT_YEAR_START), "year_start", DEFAULT_YEAR_START, path
    )
    spec["year_end"], spec["date_end"] = _parse_date_bound(
        spec.get("year_end", default_year_end), "year_end", default_year_end, path
    )

    # Track whether a bound was actually requested, separately from its resolved
    # value -- if neither was given, no year restriction should reach the live
    # query at all (not even "1900-<this year>"); build_job_rows uses this to
    # leave YearStart/YearEnd blank in that case instead of writing the defaults.
    spec["year_start_given"] = year_start_given
    spec["year_end_given"] = year_end_given

    if year_start_given or year_end_given:
        _warn(
            f"Year range limited to {spec['year_start']}-{spec['year_end']} for the live query -- double-check "
            "this is the range you intended. IEEE/ACM/ScienceDirect/Scopus all only filter by whole publication "
            "year here (no month/day precision), regardless of whether year_start/year_end was given as a bare "
            f"year or a full date in {path}"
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
    #
    # TODO (publication_types, revisit later): confirmed from ACM's own advanced-search
    # UI that `&ConceptID=118222` filters to Proceedings and `&ConceptID=118230` to
    # Journals -- but it's a single-valued facet (repeating the param is AND, not OR,
    # and an item can't be in both), so there's no one-query way to request both
    # "Conference Paper" and "Journal Article" together. Also, Proceedings still
    # includes semi-archival content (abstracts/posters/tutorials/panels), so source
    # type (Proceedings vs Journal) may not even be the right axis -- ACM's
    # `&ContentItemType=research-article` facet filters by content type instead
    # (excludes that semi-archival content regardless of venue) and might be a better
    # fit for "real research contributions only", but it's unconfirmed whether it also
    # covers full conference papers or only journal-style articles. Unresolved; not
    # implemented for ACM or any other library yet.
    languages = "; ".join(spec.get("languages", []))
    publication_types = "; ".join(spec.get("publication_types", []))
    date_start = spec.get("date_start") or ""
    date_end = spec.get("date_end") or ""
    search_where = ";".join(spec["search_where"])

    # Only carry a resolved year bound into the rows if the user actually asked
    # for at least one; otherwise leave both blank so no library applies a year
    # restriction at all (rather than silently restricting to "1900-<this
    # year>"). If only one side was given, the other still falls back to its
    # resolved default (e.g. "after 2021" implicitly means "...through now").
    year_restricted = spec.get("year_start_given") or spec.get("year_end_given")
    year_start = spec["year_start"] if year_restricted else ""
    year_end = spec["year_end"] if year_restricted else ""

    rows = []
    for library in spec["libraries"]:
        for combo in combos:
            row = {"Library": library}
            for i, keyword in enumerate(combo, start=1):
                row[f"Key{i}"] = keyword
            row["YearStart"] = year_start
            row["YearEnd"] = year_end
            row["DateStart"] = date_start
            row["DateEnd"] = date_end
            row["SearchWhere"] = search_where
            row["Languages"] = languages
            row["PublicationTypes"] = publication_types
            row["Done"] = ""
            row["Url"] = ""
            rows.append(row)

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
