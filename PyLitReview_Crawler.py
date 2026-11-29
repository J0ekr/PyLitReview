#!/usr/bin/env python3
import argparse
import glob

import pandas as pd
import tqdm
from selenium.common.exceptions import InvalidSessionIdException, NoSuchWindowException

import pylitreview
from libraries import LibraryBlockedError, parse_search_where, serialize_search_where
from libraries.utils import print_debug
from pylitreview import Library

# Exceptions that mean the browser session/window itself is gone, not just a
# single page interaction failing -- every remaining row would fail
# identically forever if we didn't recreate the driver on these (see run_job).
SESSION_DEAD_EXCEPTIONS = (NoSuchWindowException, InvalidSessionIdException)

MAP_LIBRARY = {
    "ACM": Library.ACM,
    "IEEE": Library.IEEE,
    "ScienceDirect": Library.ScienceDirect,
    "Scopus": Library.Scopus,
}


def fill_job_urls(file_job):
    """Compute and write the search URL for every row in file_job without driving a browser."""
    df_job = pd.read_csv(file_job)
    df_job.Done = df_job.Done.fillna("")
    df_job.Url = df_job.Url.fillna("")
    df_job.SearchWhere = df_job.SearchWhere.fillna("")
    df_job.YearStart = df_job.YearStart.fillna("")
    df_job.YearEnd = df_job.YearEnd.fillna("")
    df_job.Library = df_job.Library.map(MAP_LIBRARY)
    df_job.SearchWhere = df_job.SearchWhere.apply(parse_search_where)

    for i, row in df_job.iterrows():
        infos = row.to_dict()
        infos["Keyword"] = [infos[k] for k in infos if k.startswith("Key")]
        df_job.loc[i, "Url"] = pylitreview.build_url(infos)

    df_job.Library = df_job.Library.apply(lambda x: str(x).split(".")[-1])
    df_job.SearchWhere = df_job.SearchWhere.apply(serialize_search_where)
    df_job.to_csv(file_job, index=False)


def run_job(file_job, output_folder_bib, headless=True):
    df_job = pd.read_csv(file_job)
    df_job.Done = df_job.Done.fillna("")
    df_job.Url = df_job.Url.fillna("")
    df_job.SearchWhere = df_job.SearchWhere.fillna("")
    df_job.YearStart = df_job.YearStart.fillna("")
    df_job.YearEnd = df_job.YearEnd.fillna("")

    key_columns = sorted(
        (c for c in df_job.columns if c.startswith("Key")), key=lambda c: int(c[len("Key"):])
    )
    sort_columns = ["Library", *key_columns, "YearStart", "YearEnd", "SearchWhere"]
    ascending = [True] * len(sort_columns)
    df_job = df_job.sort_values(sort_columns, ascending=ascending)
    df_job.Library = df_job.Library.map(MAP_LIBRARY)
    df_job.SearchWhere = df_job.SearchWhere.apply(parse_search_where)

    blocked_libraries = set()

    for i, row in tqdm.tqdm(df_job.iterrows(), total=len(df_job), desc="Searches in job"):
        if row.Done != "":
            continue

        if row.Library in blocked_libraries:
            continue

        infos = row.to_dict()
        infos["Keyword"] = [infos[k] for k in infos if k.startswith("Key")]

        try:
            success, url, search_result_count = pylitreview.crawl(infos, output_folder_bib, headless=headless)
        except LibraryBlockedError as e:
            blocked_libraries.add(row.Library)
            print_debug(
                f"Error: {row.Library} blocked this session ({e}). Skipping all remaining {row.Library} rows "
                "in this job run -- re-run the job later (e.g. after a cooldown, on a different network, or "
                "with an official API key) to pick them up.",
                0,
            )
            continue
        except SESSION_DEAD_EXCEPTIONS as e:
            # The browser session/window itself is gone (confirmed live: this
            # cascaded through 759 straight rows in one run before this fix,
            # since nothing ever recreated the driver) -- every remaining row
            # would fail identically forever otherwise. Tear down and force
            # setupCrawler to run again on the next row for this library.
            print_debug(f"Error: {row.Library}'s browser session died ({e!r}) -- recreating the driver.", 0)
            try:
                pylitreview.driver.quit()
            except Exception:
                pass
            pylitreview.globalLastLibrary = None
            continue
        except Exception as e:
            # A single row's unexpected failure (a flaky page interaction, an
            # unhandled site quirk, ...) must not take down a multi-hour run
            # over 2400 rows -- log it and move on to the next row, the same
            # way an unsuccessful save_results() (success=False) already does.
            # It stays un-Done, so a later re-run still picks it up.
            print_debug(f"Error: row {i} ({row.Library}, {infos['Keyword']}) raised {e!r} -- skipping it.", 0)
            continue

        df_job.loc[i, "Url"] = url
        if success:
            df_job.loc[i, "Done"] = True
            df_job.loc[i, "Results"] = search_result_count

            df_job_out = df_job.copy()
            df_job_out.Library = df_job_out.Library.apply(lambda x: str(x).split(".")[-1])
            df_job_out.SearchWhere = df_job_out.SearchWhere.apply(serialize_search_where)
            df_job_out.to_csv(file_job, index=False)


def main():
    parser = argparse.ArgumentParser(description="Run all pending PyLitReview crawl jobs in a jobs folder.")
    parser.add_argument("--jobs-dir", default="./jobs/", help="Folder containing job CSVs (default: ./jobs/)")
    parser.add_argument(
        "--output-folder-bib", default="./files/", help="Folder to download .bib files into (default: ./files/)"
    )
    parser.add_argument(
        "--headless",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Run Chrome headless (default: on; pass --no-headless to watch it run). Scopus and IEEE both "
        "always run visibly regardless of this flag -- Scopus's export flow needs a real, interactive "
        "sign-in, and IEEE Xplore's bot detection blocks headless Chrome specifically.",
    )
    args = parser.parse_args()

    job_files = glob.glob(f"{args.jobs_dir}/*.csv")

    for file_job in tqdm.tqdm(job_files, desc="Filling URLs"):
        fill_job_urls(file_job)

    for file_job in tqdm.tqdm(job_files, desc="Jobs"):
        run_job(file_job, args.output_folder_bib, headless=args.headless)


if __name__ == "__main__":
    main()
