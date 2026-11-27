from abc import ABC, abstractmethod
from enum import Enum


class SearchWhere(Enum):
    Title = 1
    Abstract = 2
    TitleAbstract = 3  # Keywords have to be in Title OR Abstract
    Text = 4
    All = 5  # Search across every field the library's own "all fields" mode covers


class Library(Enum):
    IEEE = 1
    ACM = 2
    ScienceDirect = 3
    Scopus = 4


class LibraryCrawler(ABC):
    """
    Interface every library crawler must implement so crawl() in pylitreview.py can treat them interchangeably via the CRAWLERS registry.
    """

    @abstractmethod
    def build_search_url(self, infos):
        """
        Build the search-results URL for this library from `infos` (Keyword, SearchWhere, YearStart, YearEnd, DateStart, DateEnd, ...).
        """

    @abstractmethod
    def save_results(self, driver, infos, output_folder_bib):
        """
        Run the search in `driver`, download the matching .bib file(s) into output_folder_bib, and return (success, url, search_result_count).
        """

    def configure_chrome_options(self, options):
        """Add any library-specific Chrome options. No-op by default."""
