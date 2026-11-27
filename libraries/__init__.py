from .acm import ACMCrawler
from .base import Library, LibraryCrawler, SearchWhere
from .ieee import IEEECrawler
from .sciencedirect import ScienceDirectCrawler
from .scopus import ScopusCrawler

CRAWLERS = {
    Library.ACM: ACMCrawler(),
    Library.IEEE: IEEECrawler(),
    Library.ScienceDirect: ScienceDirectCrawler(),
    Library.Scopus: ScopusCrawler(),
}
