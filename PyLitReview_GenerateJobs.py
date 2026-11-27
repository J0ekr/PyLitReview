#!/usr/bin/env python3
import argparse
import datetime
import itertools
import json
import os
import time

import pandas as pd

VALID_LIBRARIES = {"IEEE", "ACM", "ScienceDirect"}
VALID_SEARCH_WHERE = {"Title", "Abstract", "TitleAbstract", "Text"}


def load_search_spec(path):
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)

    required = [
        "version", "created", "author",
        "year_start", "year_end", "libraries", "search_where", "keyword_groups",
    ]
    missing = [k for k in required if k not in spec]
    if missing:
        raise ValueError(f"Missing required field(s) in {path}: {', '.join(missing)}")

    try:
        datetime.date.fromisoformat(spec["created"])
    except ValueError as e:
        raise ValueError(f"'created' must be an ISO date (YYYY-MM-DD), got {spec['created']!r}") from e

    unknown_libs = set(spec["libraries"]) - VALID_LIBRARIES
    if unknown_libs:
        raise ValueError(f"Unknown library/libraries {unknown_libs}, must be one of {VALID_LIBRARIES}")

    if spec["search_where"] not in VALID_SEARCH_WHERE:
        raise ValueError(f"search_where must be one of {VALID_SEARCH_WHERE}, got {spec['search_where']!r}")

    if not spec["keyword_groups"] or any(not group for group in spec["keyword_groups"]):
        raise ValueError("keyword_groups must be a non-empty list of non-empty keyword lists")

    return spec


def build_job_rows(spec):
    # Each keyword group is a list of alternative terms; one term is taken from
    # every group and the terms are AND-ed together in the resulting search (see
    # pylitreview.py), matching the Key1..KeyN columns the crawler expects.
    combos = list(itertools.product(*spec["keyword_groups"]))
    num_keys = len(spec["keyword_groups"])

    rows = []
    for library in spec["libraries"]:
        for combo in combos:
            row = {"Library": library}
            for i, keyword in enumerate(combo, start=1):
                row[f"Key{i}"] = keyword
            row["YearStart"] = spec["year_start"]
            row["YearEnd"] = spec["year_end"]
            row["SearchWhere"] = spec["search_where"]
            row["Done"] = ""
            row["Url"] = ""
            rows.append(row)

    key_columns = [f"Key{i}" for i in range(1, num_keys + 1)]
    columns = ["Library"] + key_columns + ["YearStart", "YearEnd", "SearchWhere", "Done", "Url"]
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
