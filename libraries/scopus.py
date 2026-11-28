import glob
import os
import re
import time
import urllib.parse

from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By

from .base import LibraryCrawler
from .utils import getElement, getFileNameOutput, print_debug, sanitize_bibtex_keys

ADVANCED_SEARCH_URL = "https://www.scopus.com/pages/search/publications?type=advanced"

# Dedicated, persistent Chrome profile for Scopus -- keeps the manually-entered
# sign-in cookie across runs instead of starting logged out every time.
PROFILE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".chrome-profile-scopus")


class ScopusCrawler(LibraryCrawler):
    """
    Architecturally different from ACM/IEEE/ScienceDirect: Scopus has no
    navigable search-results URL. A real search lands on e.g.
    .../pages/search/publications?searchId=<uuid> -- an opaque ID the server
    assigns after processing the query, not an encoding of the query itself.
    `build_search_url` below builds a readable query string for
    debugging/logging only; `driver.get()`-ing it will NOT reproduce the
    search. `_submit_query` drives the UI directly instead (type the query
    into the Monaco editor, click Search, read back the resulting searchId
    URL).

    Browsing/searching needs no sign-in (institutional IP access covers it,
    same as ScienceDirect/IEEE). Exporting to BibTeX does need an
    authenticated session ("To use this feature you must have a Scopus
    account" when signed out). Signing in is never automated here --
    `configure_chrome_options` points Chrome at a dedicated, persistent
    `--user-data-dir` (PROFILE_DIR) so a person only has to sign in by hand
    once, and the cookie then survives across runs like a normal browser
    profile. `save_results` checks `_is_signed_in` on every row and, if that
    profile isn't signed in (first use, or an expired cookie), blocks on an
    `input()` prompt asking for a manual sign-in in the visible window.

    Query syntax (from Scopus's own field-code picker and search guide):
    - Field codes: ALL(...) (no field code is the same as ALL), TITLE(...),
      ABS(...), KEY(...) (Keywords) -- see FIELD_CODES -- plus others not
      used here: TITLE-ABS(...), TITLE-ABS-KEY(...), AUTHOR-NAME(...),
      INDEXTERMS(...), AUTHKEY(...) (Author Keywords), SRCTITLE(...),
      VOLUME(...), ISSUE(...), PAGES(...), DOI(...), LANGUAGE(...),
      DOCTYPE(...), PUBYEAR.
    - Boolean operators: OR, AND, AND NOT (a bare NOT is not valid, unlike
      ACM/ScienceDirect). Proximity: W/n (unordered), PRE/n (ordered).
      Precedence without parentheses: OR > W/n,PRE/n > AND > AND NOT.
    - Wildcards `*` (any number of characters) and `?` (exactly one) are
      supported, e.g. `*somatic complaint wom?n` -- Scopus's own example
      uses them unquoted, so they're sent unquoted here too (unconfirmed
      whether quoting would actually break them, as it does on ACM).
    - Publication year is filtered inline in the query string itself
      (`PUBYEAR AFT yyyy`/`PUBYEAR BEF yyyy`), not via a separate URL
      parameter like ACM/IEEE/ScienceDirect. Whether AFT/BEF are inclusive
      or exclusive of the given year is unconfirmed; only year-level
      precision exists (no day/month syntax).
    """

    # Canonical SearchWhere field name -> Scopus field code.
    FIELD_CODES = {"Title": "TITLE", "Abstract": "ABS", "Keywords": "KEY"}

    def configure_chrome_options(self, options, headless=True):
        # Deliberately NOT headless, regardless of the `headless` flag --
        # Scopus's export flow needs a real, interactive sign-in (see the
        # class docstring), which a person must do by hand in a visible
        # window. --user-data-dir makes that sign-in persist across runs
        # instead of starting logged out every time.
        os.makedirs(PROFILE_DIR, exist_ok=True)
        options.add_argument(f"--user-data-dir={PROFILE_DIR}")

    def _is_wildcard(self, keyword):
        """Scopus's own example sends wildcards unquoted; mirrored here defensively."""
        return "*" in keyword or "?" in keyword

    def _build_query(self, infos):
        fields = [f for f in ("Title", "Abstract", "Keywords") if f in infos["SearchWhere"]]

        def group(keyword):
            term = keyword if self._is_wildcard(keyword) else f'"{keyword}"'
            if not fields:
                return f'ALL({term})'
            # Each keyword may match in any one of `fields` (OR), but every
            # keyword must still be present somewhere (AND across keywords).
            return "(" + " OR ".join(f'{self.FIELD_CODES[f]}({term})' for f in fields) + ")"

        terms = " AND ".join(group(keyword) for keyword in infos["Keyword"])

        # Blank YearStart/YearEnd (no year requested at all) omits PUBYEAR
        # entirely rather than defaulting it -- each bound is independent here.
        year_clauses = []
        if infos.get("YearStart"):
            year_clauses.append(f'PUBYEAR AFT {infos["YearStart"]}')
        if infos.get("YearEnd"):
            year_clauses.append(f'PUBYEAR BEF {infos["YearEnd"]}')

        return " AND ".join([terms, *year_clauses])

    def build_search_url(self, infos):
        # NOT a navigable URL -- Scopus assigns an opaque searchId server-side
        # instead of encoding the query in the URL. This is only a readable
        # packaging of the query string, for debugging/logging.
        return f'https://www.scopus.com/results/results.uri?query={urllib.parse.quote(self._build_query(infos))}'

    def _submit_query(self, driver, query):
        """
        Drives Scopus's advanced-search UI -- type `query` into its Monaco
        query editor and click Search -- since there's no URL to just
        driver.get() to. Returns the resulting searchId URL, or None if a
        step failed. editor.send_keys() doesn't work
        (ElementNotInteractableException -- the wrapper div isn't itself an
        editable element), so ActionChains is used instead to send keys to
        whatever has OS/browser-level focus.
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
        """A signed-out page has a data-testid="header-sign-in" element in the header; it disappears once signed in."""
        return len(driver.find_elements(By.CSS_SELECTOR, '[data-testid="header-sign-in"]')) == 0

    def _read_result_count(self, driver, timeout=15, poll=1, zero_confirm=2):
        """
        Reads the result count after a search. The results header
        (data-testid="label-search-results-header") shows e.g. "771
        documents found" when there are matches; on a genuine zero-results
        page it never renders at all, showing "No documents matching your
        keywords were found" instead. Both can take a moment to appear after
        the search is submitted, and Scopus's SPA can also leave the
        *previous* search's "No documents" banner on screen for a moment
        while a new, real-result search is still loading.

        To handle this: the header (real content) is checked first on every
        poll and wins immediately if present; the no-results text is only
        trusted once it has been seen continuously for `zero_confirm`
        seconds, since a real zero-results page stays that way while a stale
        leftover banner gets replaced quickly. Bounded by `timeout` either way.
        """
        deadline = time.time() + timeout
        zero_since = None
        while time.time() < deadline:
            headers = driver.find_elements(By.CSS_SELECTOR, '[data-testid="label-search-results-header"]')
            if headers:
                match = re.search(r"[\d,]+", headers[0].text)
                if match:
                    return True, int(match.group().replace(",", ""))
                # Header element exists but hasn't been populated with a count
                # yet (e.g. mid-animation/loading placeholder) -- keep polling.
                zero_since = None
            elif driver.find_elements(By.XPATH, '//*[contains(text(), "No documents matching your keywords were found")]'):
                if zero_since is None:
                    zero_since = time.time()
                elif time.time() - zero_since >= zero_confirm:
                    return True, 0
            else:
                zero_since = None

            time.sleep(poll)

        print_debug("Error: Scopus results-count header not found (neither a count nor a zero-results message appeared)", 0)
        return False, -1

    def _export_to_bib(self, driver, count):
        """
        Opens the results-toolbar Export dropdown, picks BibTeX, switches the
        resulting dialog's document selection from the "all documents on
        this page" default to the explicit range radio, types `count` into
        the (now-enabled) "to" field, and clicks the dialog's own submit
        button. The toolbar's Export trigger is disambiguated from the
        dialog's own buttons (several of which also say "Export") via
        aria-haspopup="menu", which only the trigger has.
        """
        success, export_button = getElement(
            driver, by=By.XPATH, value='//button[@aria-haspopup="menu" and normalize-space(.)="Export"]', number=0
        )
        if not success:
            print_debug("Error: Scopus results-toolbar Export button not found", 0)
            return False
        export_button.click()
        time.sleep(1)

        success, bibtex_item = getElement(driver, by=By.CSS_SELECTOR, value='[data-testid="export-to-bibTex"]', number=0)
        if not success:
            print_debug("Error: Scopus Export dropdown has no BibTeX option", 0)
            return False
        bibtex_item.click()
        time.sleep(2)

        success, range_radio = getElement(driver, by=By.ID, value="select-range", number=0)
        if not success:
            print_debug("Error: Scopus export dialog's document-range radio not found", 0)
            return False
        range_radio.click()
        time.sleep(1)

        success, to_input = getElement(
            driver, by=By.CSS_SELECTOR, value='input[data-testid="input-range-to"][max]', number=0
        )
        if not success:
            print_debug("Error: Scopus export dialog's range 'to' input not found", 0)
            return False
        to_input.click()
        to_input.send_keys(str(count))
        time.sleep(1)

        success, submit_button = getElement(driver, by=By.CSS_SELECTOR, value='[data-testid="submit-export-button"]', number=0)
        if not success:
            print_debug("Error: Scopus export dialog's submit button not found", 0)
            return False
        submit_button.click()
        time.sleep(8)
        return True

    def _wait_for_download(self, output_folder_bib, max_wait=60):
        """
        Polls output_folder_bib for the `export_<uuid>_<timestamp>.bib` file
        Scopus's export produces. Chrome writes it as `.crdownload` until the
        download finishes and only then renames it to the final `.bib` name,
        so a glob match on the finished name alone is enough.
        """
        deadline = time.time() + max_wait
        while time.time() < deadline:
            finished = glob.glob(os.path.join(output_folder_bib, "export_*.bib"))
            if finished:
                return True, max(finished, key=os.path.getmtime)
            time.sleep(1)

        print_debug("Error: Scopus .bib download did not appear in time", 0)
        return False, None

    def save_results(self, driver, infos, output_folder_bib):
        query = self._build_query(infos)
        print_debug(f'Search for: {infos["Keyword"]}', 1)

        url = self._submit_query(driver, query)
        if url is None:
            return False, "", -1

        if not self._is_signed_in(driver):
            print_debug(
                "Scopus: not signed in (persistent profile has no valid session yet, or it expired). "
                "Sign in by hand in the open Chrome window, then press Enter here to continue...",
                0,
            )
            input()
            driver.refresh()
            time.sleep(2)
            if not self._is_signed_in(driver):
                print_debug("Error: still not signed in to Scopus -- Export is blocked for signed-out sessions; skipping this row", 0)
                return False, url, -1

        success, count = self._read_result_count(driver)
        if not success:
            return False, url, -1
        if count == 0:
            return True, url, 0

        if not self._export_to_bib(driver, count):
            return False, url, count

        success, downloaded = self._wait_for_download(output_folder_bib)
        if not success:
            return False, url, count

        final_path = getFileNameOutput(infos, output_folder_bib, 0)
        os.rename(downloaded, final_path)
        sanitize_bibtex_keys(final_path)

        return True, url, count
