from abc import ABC, abstractmethod
from enum import Enum

from .utils import print_debug

# Simple field names a user can pick for `search_where`. Each selected field
# is OR-ed per keyword (a keyword may match in any one of them); keywords
# themselves are still AND-ed together. An empty selection means no field
# restriction at all -- search everywhere, using each library's own
# "all fields" mode. Keep in sync with PyLitReview_GenerateJobs.VALID_SEARCH_FIELDS.
VALID_SEARCH_FIELDS = frozenset({"Title", "Abstract", "Keywords"})


def parse_search_where(value):
    """
    Parse a job CSV's SearchWhere cell (a ';'-joined string of field names,
    or '' for "search everywhere") into a frozenset of field names.
    """
    fields = {f for f in str(value).split(";") if f}
    unknown = fields - VALID_SEARCH_FIELDS
    if unknown:
        print_debug(f"Warning: unknown SearchWhere field(s) {sorted(unknown)} in job CSV -- ignoring them", 0)
        fields -= unknown
    return frozenset(fields)


def serialize_search_where(fields):
    """Inverse of parse_search_where, for writing a job CSV's SearchWhere column back out."""
    return ";".join(sorted(fields))


class Library(Enum):
    IEEE = 1
    ACM = 2
    ScienceDirect = 3
    Scopus = 4


class LibraryBlockedError(Exception):
    """
    Raised by a crawler's save_results when the library's own site returns a
    bot-detection/rate-limit page instead of real results (e.g. IEEE Xplore's
    "Unusual Traffic Detected" page), so the caller can stop hammering that
    library instead of burning through every remaining row as a guaranteed,
    silent failure.
    """


class LibraryCrawler(ABC):
    """
    Interface every library crawler must implement so crawl() in pylitreview.py can treat them interchangeably via the CRAWLERS registry.
    """

    # When this crawler's configure_chrome_options forces a non-headless
    # window (see IEEECrawler), set this True so pylitreview.setupCrawler
    # hides that window from the UI right after creating it (no human ever
    # needs to see or interact with it). Leave False (the default) for a
    # crawler whose non-headless window a person DOES need to see/use, e.g.
    # ScopusCrawler's manual sign-in.
    HIDE_WINDOW = False

    @abstractmethod
    def build_search_url(self, infos):
        """
        Build the search-results URL for this library from `infos` (Keyword,
        SearchWhere -- a frozenset of field names from VALID_SEARCH_FIELDS,
        empty meaning no field restriction -- YearStart, YearEnd, DateStart,
        DateEnd, ...).
        """

    @abstractmethod
    def save_results(self, driver, infos, output_folder_bib):
        """
        Run the search in `driver`, download the matching .bib file(s) into output_folder_bib, and return (success, url, search_result_count).
        """

    def configure_chrome_options(self, options, headless=True):
        """
        Add any library-specific Chrome options. Headless by default; a
        subclass overrides to add its own extra options, or to force
        non-headless regardless of `headless` (e.g. Scopus's sign-in flow, or
        IEEE's bot detection blocking headless Chrome specifically).
        """
        if headless:
            options.add_argument('headless')
