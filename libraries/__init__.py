from .acm import ACMCrawler
from .base import (
    Library,
    LibraryBlockedError,
    LibraryCrawler,
    VALID_SEARCH_FIELDS,
    parse_search_where,
    serialize_search_where,
)
from .ieee import IEEECrawler
from .sciencedirect import ScienceDirectCrawler
from .scopus import ScopusCrawler

CRAWLERS = {
    Library.ACM: ACMCrawler(),
    Library.IEEE: IEEECrawler(),
    Library.ScienceDirect: ScienceDirectCrawler(),
    Library.Scopus: ScopusCrawler(),
}
