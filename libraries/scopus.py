import time
import urllib.parse

from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By

from .base import LibraryCrawler, SearchWhere
from .utils import getElement, print_debug

ADVANCED_SEARCH_URL = "https://www.scopus.com/pages/search/publications?type=advanced"


class ScopusCrawler(LibraryCrawler):
    """
    STUB, and architecturally different from ACM/IEEE/ScienceDirect:
    CONFIRMED that Scopus has no navigable search-results URL at all. A real
    search there lands on e.g. .../pages/search/publications?searchId=<uuid>
    -- an opaque ID the server assigns after processing the query, not an
    encoding of the query itself. So build_search_url below can build a
    *correct query string* (useful for debugging/logging), but
    `driver.get()`-ing the URL it returns will NOT reproduce that search --
    there's nothing for the server to decode. _submit_query drives the UI
    directly instead (type the query into the Monaco editor, click Search,
    read the resulting searchId URL) -- CONFIRMED working in a live,
    non-headless run (see _submit_query's docstring).

    CONFIRMED live: browsing/searching needs no sign-in at all -- it ran
    anonymously and returned full results (institutional access was
    recognized by IP, same as ScienceDirect/IEEE on a university network),
    with a clean "{n} documents found" count and an Export button right in
    the results toolbar. CONFIRMED live: clicking Export while signed out
    blocks with "To use this feature you must have a Scopus account. Sign
    in or create account" -- so, unlike the search step, save_results's
    export-to-bib path will need an authenticated session. Not yet
    attempted (needs real credentials, done interactively by a person, not
    scripted blind), and the signed-in export dialog's DOM structure is
    still unknown. Not registered in libraries/__init__.py or
    VALID_LIBRARIES yet.

    - Field codes (confirmed from Scopus's own field-code picker):
      ALL(...) (no field code is the same as ALL), TITLE(...), ABS(...),
      TITLE-ABS(...) (title+abstract only -- exactly our TitleAbstract
      semantics, unlike ACM/ScienceDirect's broader tak-style field),
      TITLE-ABS-KEY(...) (adds Keywords on top of TITLE-ABS, not used
      here), AUTHOR-NAME(...), INDEXTERMS(...), KEY(...) (Keywords),
      AUTHKEY(...) (Author Keywords specifically), SRCTITLE(...),
      VOLUME(...), ISSUE(...), PAGES(...), DOI(...), LANGUAGE(...),
      DOCTYPE(...), PUBYEAR.
    - Boolean operators: OR, AND, AND NOT (a bare NOT is not valid, unlike
      ACM/ScienceDirect). Proximity: W/n (unordered), PRE/n (ordered).
      Precedence without parentheses: OR > W/n,PRE/n > AND > AND NOT.
    - Wildcards `*` (any number of characters) and `?` (exactly one) are
      supported, e.g. `*somatic complaint wom?n` -- Elsevier's own example
      uses them unquoted, suggesting wildcards and quoted phrases are
      mutually exclusive here too, like ACM, though that isn't explicitly
      confirmed.
    - Publication year is filtered inline in the query string itself
      (`PUBYEAR AFT 1993`/`PUBYEAR BEF ...`), not via a separate URL
      parameter like ACM/IEEE/ScienceDirect -- and whether AFT/BEF are
      inclusive or exclusive of the given year isn't confirmed. Only
      year-level precision has been seen; no day/month syntax found.
    """

    def configure_chrome_options(self, options):
        options.add_argument('headless')
        options.add_argument("disable-gpu")

    def _is_wildcard(self, keyword):
        """Elsevier's own example query uses `*`/`?` unquoted, suggesting wildcards and quoted phrases are mutually exclusive here too, like ACM -- unconfirmed but applied defensively."""
        return "*" in keyword or "?" in keyword

    def _build_query(self, infos):
        field_dict = {
            SearchWhere.Title: "TITLE",
            SearchWhere.Abstract: "ABS",
            SearchWhere.TitleAbstract: "TITLE-ABS",
        }
        field = field_dict.get(infos["SearchWhere"], "ALL")

        terms = " AND ".join(
            keyword if self._is_wildcard(keyword) else f'"{keyword}"' for keyword in infos["Keyword"]
        )
        return f'{field}({terms}) AND PUBYEAR AFT {infos["YearStart"]} AND PUBYEAR BEF {infos["YearEnd"]}'

    def build_search_url(self, infos):
        # NOT a navigable URL -- CONFIRMED Scopus assigns an opaque searchId
        # server-side instead of encoding the query in the URL. This is only
        # a readable packaging of the query string, for debugging/logging.
        return f'https://www.scopus.com/results/results.uri?query={urllib.parse.quote(self._build_query(infos))}'

    def _submit_query(self, driver, query):
        """
        CONFIRMED working in a live, non-headless run: drives Scopus's
        advanced-search UI -- type `query` into its Monaco query editor and
        click Search -- since there's no URL to just driver.get() to.
        Returns the resulting searchId URL, or None if a step failed.
        editor.send_keys() does NOT work (ElementNotInteractableException --
        the wrapper div isn't itself an editable element), so ActionChains
        is used instead to send keys to whatever has OS/browser-level focus.
        No cookie-consent banner or sign-in wall was encountered in testing.
        """
        driver.get(ADVANCED_SEARCH_URL)
        time.sleep(3)

        success, editor = getElement(
            driver, by=By.CSS_SELECTOR, value='[data-testid="advanced-search-query-editor"]', number=0
        )
        if not success:
            print_debug("Error: Scopus advanced-search query editor not found", 0)
            return None
        editor.click()
        time.sleep(0.5)
        # editor.send_keys() fails with ElementNotInteractableException -- the
        # wrapper div isn't itself an editable element, Monaco's real input
        # capture is nested deeper. ActionChains sends keys to whatever has
        # OS/browser-level focus instead, which the click above set.
        ActionChains(driver).send_keys(query).perform()
        time.sleep(0.5)

        success, button = getElement(driver, by=By.CSS_SELECTOR, value='[data-testid="advanced-search-button"]', number=0)
        if not success:
            print_debug("Error: Scopus advanced-search Search button not found", 0)
            return None
        button.click()
        time.sleep(5)

        return driver.current_url

    def _is_signed_in(self, driver):
        """CONFIRMED live: a signed-out page has a data-testid="header-sign-in" element in the header; it disappears once signed in."""
        return len(driver.find_elements(By.CSS_SELECTOR, '[data-testid="header-sign-in"]')) == 0

    def save_results(self, driver, infos, output_folder_bib):
        query = self._build_query(infos)
        print_debug(f'Search for: {infos["Keyword"]}', 1)

        url = self._submit_query(driver, query)
        if url is None:
            return False, "", -1

        if not self._is_signed_in(driver):
            print_debug(
                "Error: not signed in to Scopus -- CONFIRMED live that Export is blocked for signed-out "
                "sessions ('To use this feature you must have a Scopus account'); sign in manually first",
                0,
            )
            return False, url, -1

        raise NotImplementedError(
            f"ScopusCrawler is signed in and reached a results page ({url}), but reading the result "
            "count and exporting to .bib is still unimplemented -- Scopus's signed-in export-dialog DOM "
            "structure hasn't been provided yet."
        )
