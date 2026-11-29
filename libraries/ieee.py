import glob
import math
import os
import random
import time

import numpy as np
import tqdm
from selenium.webdriver.common.by import By

from .base import LibraryBlockedError, LibraryCrawler
from .utils import getElement, getFileNameOutput, isExactDate, print_debug, save_screenshot

# Exact heading IEEE Xplore's bot-detection page shows instead of real results
# once it rate-limits/blocks this session's requests (confirmed live via
# screenshot: "Unusual Traffic Detected (Error 418)").
BLOCKED_PAGE_MARKER = "Unusual Traffic Detected"


def _dismiss_cookie_banner(driver):
    """
    IEEE Xplore shows an Osano cookie-consent banner on every fresh session
    (confirmed live: a button with class 'osano-cm-accept-all', text
    "Accept All") that physically overlays the page and intercepts clicks on
    content underneath it (e.g. "Select All on Page") until dismissed. Since
    this crawler always gets a fresh temp Chrome profile, it reappears every
    run, not just on a site's first-ever visit -- so this must be called
    after every fresh page load that's about to click something, not just
    once ever.

    Best-effort: swallows its own click failure (e.g. the banner is present
    but mid-animation and not yet interactable) rather than raising, since
    failing to dismiss it shouldn't itself abort the caller's real action --
    better to let that real click get its own fair attempt (and its own,
    properly-handled failure) than crash here over a nicety.
    """
    for e in driver.find_elements(by=By.CLASS_NAME, value="osano-cm-accept-all"):
        try:
            e.click()
        except Exception:
            pass
        break


class IEEECrawler(LibraryCrawler):
    """
    `queryText` is built as an IEEE Xplore Command Search query, not just raw field:"value" pairs -- see https://ieeexplore.ieee.org help > Searching > Search Examples for the authoritative reference. Relevant rules:

    - Operators AND, OR, NOT, NEAR/n, ONEAR/n must be all caps; without parentheses the default precedence is NEAR/ONEAR > NOT > AND > OR.
    - A field tag (e.g. "Document Title":"value") restricts a term to that field. An unqualified quoted term (no field tag, used when `search_where` is empty) searches "All Metadata" by default -- but IEEE's own docs say it searches full text *and* metadata instead if the querying account is signed in and has set that preference, so an empty `search_where`'s unqualified queryText is metadata-only unless the account used to run the crawl has that preference enabled. "Metadata" itself means abstract, title, and indexing terms -- not the paper's body text. There's no confirmed field tag for a Keywords-only restriction, so `search_where` containing "Keywords" has no effect here (see FIELD_CODES below).
    - Wildcards only work inside quotes or alongside NEAR/ONEAR.
    - A multi-word phrase, or any term containing a non-alphanumeric character (e.g. a hyphen), must be quoted.
    - Up to 25 search terms per clause; each word in a quoted phrase counts separately toward that limit.

    IEEE's structured advanced search UI exposes a separate, explicit "in" field dropdown (All Metadata / Full Text & Metadata / Full Text Only / Document Title / Authors / Abstract / Author Keywords / ... 26 fields total) that this crawler does not use -- it only ever builds Command Search field-tag queries, which support a narrower overlapping set of field names (see titAbsDict below).
    """

    # Canonical SearchWhere field name -> IEEE Command Search field tag.
    # No confirmed tag exists for "Keywords" -- it's dropped from the OR-group.
    FIELD_CODES = {"Title": "Document%20Title", "Abstract": "Abstract"}

    # No human interaction is ever needed for IEEE (unlike Scopus's manual
    # sign-in), so pylitreview.setupCrawler hides this crawler's Chrome
    # window right after creating it -- see HIDE_WINDOW on LibraryCrawler.
    HIDE_WINDOW = True

    def configure_chrome_options(self, options, headless=True):
        # Deliberately NOT headless, regardless of the `headless` flag --
        # confirmed live that IEEE Xplore's bot detection blocks headless
        # Chrome specifically: a fresh headless session (both the legacy
        # `headless` and newer `headless=new` modes) gets its very first
        # request blocked with IEEE's "Unusual Traffic Detected" page, while
        # an otherwise-identical, visible Selenium-controlled Chrome window
        # hitting the exact same URL is never blocked. Not a generic
        # IP/rate-limit issue -- it reproduces instantly, regardless of how
        # much prior traffic this session has sent.
        #
        # (A `--window-position` far off-screen does NOT work around the
        # multi-hour visible window this implies -- confirmed live that
        # macOS clamps a window back onto a real display if it would be
        # entirely off every connected screen. HIDE_WINDOW above is the
        # actual fix: hide the specific OS process by PID after launch,
        # the same mechanism as Cmd+H, which stays fully drivable.)
        options.add_argument("disable-gpu")

    def _get_range_param(self, infos):
        """
        Build IEEE Xplore's 'ranges' query param. Defaults to a publication-year range ('_Year'); if an exact DateStart/DateEnd is available, uses a day-precise range instead ('_Search Latest Date'). Per IEEE's own advanced-search form, that day-precise option is explicitly labeled "Date Added to IEEE Xplore", a separate, mutually exclusive radio button from "Publication Year" -- so this day-precise range filters by index/add date, not the paper's own publication date, and IEEE has no day- or month-precise publication-date filter at all.
        Returns None (omit the 'ranges' param entirely) when no year was requested at all.
        """
        dateStart = infos.get("DateStart")
        dateEnd = infos.get("DateEnd")
        if isExactDate(dateStart) and isExactDate(dateEnd):
            start = dateStart.replace("-", "")
            end = dateEnd.replace("-", "")
            return f'{start}_{end}_Search%20Latest%20Date'
        if infos.get("YearStart") and infos.get("YearEnd"):
            return f'{infos["YearStart"]}_{infos["YearEnd"]}_Year'
        return None

    def build_search_url(self, infos):
        """
        Get the URL for the IEEE search

        Attributes
        ----------
        infos : dict
            The information about the search

        Returns
        -------
        str
            The URL for the search
        """
        concatentation="AND"
        URL = ""
        key = ""

        fields = [f for f in ("Title", "Abstract") if f in infos["SearchWhere"]]

        if fields:
            # Each keyword may match in any one of `fields` (OR), but every
            # keyword must still be present somewhere (AND across keywords).
            key = '('
            for i, keyword in enumerate(infos["Keyword"]):
                key = key + '('
                for j, field in enumerate(fields):
                    key = f'{key}"{self.FIELD_CODES[field]}":"{keyword}"'
                    if (len(fields) - j > 1):
                        key = key + ' OR '
                key = key + ')'
                if (len(infos["Keyword"]) - i > 1):
                    key = key + ' AND '
            key = key + ')'
        else:
            # No (supported) field restriction -- unqualified "All Metadata" search.
            for i, keyword in enumerate(infos["Keyword"]):
                key += f"%22{keyword}%22"
                if (i < len(infos["Keyword"])-1):
                    key += f"+{concatentation}+"
        search = key.replace("\"","%22").replace(" ","%20")

        # The url must end with the page number so we can attach the page number later
        url = f"https://ieeexplore.ieee.org/search/searchresult.jsp?action=search&matchBoolean=true"
        url = url + f"&queryText={search}&highlight=true&returnFacets=ALL"
        url = url + f'&returnType=SEARCH&matchPubs=true'
        range_param = self._get_range_param(infos)
        if range_param is not None:
            url = url + f'&ranges={range_param}'
        url = url + f"&rowsPerPage=50&pageNumber="
        return url

    def _load_bib(self, toOpen, driver, output_folder_bib):
        """
        Load the IEEE bib file

        Attributes
        ----------
        toOpen : str
            The URL to open
        driver : selenium.webdriver
            The selenium driver
        output_folder_bib : str
            The output folder for the bib file

        Returns
        -------
        bool
            True if the bib file was loaded
        str
            The path to the downloaded bib file Empy if the file was not downloaded
        """
        driver.get(toOpen)

        time.sleep(random.uniform(5,20))

        _dismiss_cookie_banner(driver)

        if BLOCKED_PAGE_MARKER in driver.page_source:
            raise LibraryBlockedError(
                f'IEEE Xplore returned its "{BLOCKED_PAGE_MARKER}" bot-detection page instead of search '
                f"results for {toOpen} -- this session's requests are being rate-limited/blocked by IEEE, "
                "not a crawler bug."
            )

        #Click SELECT ALL to export all papers
        found = False
        for e in driver.find_elements(by=By.CLASS_NAME, value="results-actions-selectall"):
            if e.text == 'Select All on Page':
                found = True
                e.click()
        if not found:
            print_debug("Warning: element not found 'Select All on Page'", 2)
            return False, ""
        time.sleep(5)

        # Find EXPORT and open the overlay
        # (class confirmed live: IEEE renamed this button's class from
        # xpl-toggle-btn to xpl-btn-primary at some point since this was
        # last verified -- site markup drift, not a crawler bug)
        found = False
        for e in driver.find_elements(by=By.CLASS_NAME, value="xpl-btn-primary"):
            if e.text == "Export":
                found = True
                e.click()
                break
        if not found:
            print_debug("Warning: element not found 'Export'", 2)
            return False, ""
        time.sleep(random.uniform(2,7))

        # Press "Cistion" in the Overlay
        elementOverlay = driver.find_elements(by=By.CLASS_NAME, value="modal-content")
        if (len(elementOverlay) != 1):
            print_debug("Warning: element not found Citation Overlay", 2)
            return False, ""
        else:
            elementOverlay = elementOverlay[0]

        found = False
        for e in elementOverlay.find_elements(by=By.CLASS_NAME, value="nav-item"):
            if e.text == "Citations":
                found = True
                e.click()
                break
        if not found:
            print_debug("Warning: element not found 'Citations'", 2)
            return False, ""
        time.sleep(random.uniform(2,5))

        found = False
        for e in elementOverlay.find_elements(by=By.TAG_NAME, value="label"):
            if e.get_attribute("for") == "download-bibtex":
                found = True

                elementRadio = e.find_elements(by=By.TAG_NAME, value="input")
                if len(elementRadio) != 1:
                    print_debug("Warning: element not found Dowload Bibtex", 2)
                    return False, ""
                else:
                    elementRadio = elementRadio[0]
                    elementRadio.click()
                break
        if not found:
            print_debug("Warning: element not found 'BibTeX'", 2)
            return False, ""
        time.sleep(random.uniform(2,3))

        found = False
        for e in elementOverlay.find_elements(by=By.TAG_NAME, value="label"):
            if e.get_attribute("for") == "citation-abstract":
                found = True

                elementRadio = e.find_elements(by=By.TAG_NAME, value="input")
                if len(elementRadio) != 1:
                    print_debug("Warning: element not found Citation Format", 2)
                    return False, ""
                else:
                    elementRadio = elementRadio[0]
                    elementRadio.click()
                break
        if not found:
            print_debug("Warning: element not found 'Citation and Abstract'", 2)
            return False, ""
        time.sleep(random.uniform(2,3))

        # Press Downloadbutton
        found = False
        for e in elementOverlay.find_elements(by=By.TAG_NAME, value="button"):
            if e.text == "Download":
                found = True
                e.click()
                break
        if not found:
            print_debug("Warning: element not found 'Download'", 2)
            return False, ""
        time.sleep(random.uniform(3,7))

        lstFiles = glob.glob(f'{output_folder_bib}/IEEE Xplore Citation BibTeX Download*.bib')
        if len(lstFiles) != 1:
            print_debug("Error: Too many IEEE Explore files in the Download folder, remove old ones before proceeding.", 1)
            return False, ""

        pathToDownloadedFile = lstFiles[0]

        return True, pathToDownloadedFile

    def save_results(self, driver, infos, output_folder_bib):
        ieee_maxpage = math.inf

        print_debug(f'Search for: {infos["Keyword"]}', 1)

        url = self.build_search_url(infos)

        print_debug(url)

        driver.get(url)
        time.sleep(7)

        _dismiss_cookie_banner(driver)
        save_screenshot(driver, infos)

        if BLOCKED_PAGE_MARKER in driver.page_source:
            raise LibraryBlockedError(
                f'IEEE Xplore returned its "{BLOCKED_PAGE_MARKER}" bot-detection page instead of search '
                f"results for {url} -- this session's requests are being rate-limited/blocked by IEEE, not "
                "a crawler bug."
            )

        searchResultCount = -1
        successElement, element = getElement(driver, by=By.CLASS_NAME, value="Dashboard-header", number=0)
        if (successElement):
            successElement, element = getElement(element, by=By.TAG_NAME, value="span", number=0)
            if (successElement):
                if (element.text == "No results found"):
                    searchResultCount = 0
                else:
                    successElement, element = getElement(element, by=By.TAG_NAME, value="span", number=1)
                    if successElement:
                        searchResultCount = int(element.text)
                    else:
                        return False, url, searchResultCount
            else:
                return False, url, searchResultCount
        else:
            return False, url, searchResultCount

        if searchResultCount == 0:
            return True, url, searchResultCount

        r = int(np.min([math.ceil(searchResultCount / 50), ieee_maxpage]))

        for i in tqdm.tqdm(range(r), desc="pages"):
            toOpen = url + str(i+1)

            success, pathToDownloadedFile = self._load_bib(toOpen, driver, output_folder_bib)

            if success:
                os.rename(pathToDownloadedFile, getFileNameOutput(infos, output_folder_bib, i))
            else:
                return False, url, searchResultCount

            time.sleep(2)

        return True, url, searchResultCount
