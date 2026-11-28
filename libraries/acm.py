import glob
import math
import os
import time

import numpy as np
import tqdm
from selenium.webdriver.common.by import By

from .base import LibraryCrawler
from .utils import getElement, getFileNameOutput, monthFromDate, print_debug, save_screenshot


class ACMCrawler(LibraryCrawler):
    """
    Query syntax notes from ACM's own advanced-search page ("Search Tips for
    text fields" and the "Search Within" field dropdown):

    - `field1`'s options include AllField (Anywhere), Title,
      ContentGroupTitle (Publication Title), ContribAuthor (Author),
      Abstract, Fulltext (Full text), Affiliation, Keyword (Author
      Keyword), ConferenceLocation, ConferenceSponsor, Contrib (Name),
      PubIdSortField (ISBN/ISSN), DOI -- only Title, Abstract, and Keyword
      have crawling logic here (see FIELD_CODES), selectable via
      `search_where`; an empty `search_where` searches AllField instead.
    - Boolean operators AND, OR, NOT; AND is assumed by default both
      between words within one term and between terms.
    - Double quotes (straight or curly) give an exact-phrase match; single
      quotes are ignored.
    - Wildcards: `*` for any number of characters, `?` for exactly one.
      NOTE: wildcards do NOT work at the start of a term or inside a
      quoted phrase -- the opposite of IEEE, where wildcards require
      quotes. So any keyword containing `*`/`?` must be sent unquoted here.
    - Special characters `+ - && || ! ( ) { } [ ] ^ " ~ * ? : /` need a
      backslash to be taken literally rather than as query syntax.
    - "Search items from" defaults to `expand=dl` (the ACM Full-Text
      Collection, ACM-sponsored/published content only); the broader
      `expand=all` (ACM Guide to Computing Literature, which adds citations
      to other publishers) is never used -- every URL below hardcodes
      `expand=dl`.
    """

    # Canonical SearchWhere field name -> ACM's own field1/advanced-search field code.
    FIELD_CODES = {"Title": "Title", "Abstract": "Abstract", "Keywords": "Keyword"}

    def configure_chrome_options(self, options, headless=True):
        super().configure_chrome_options(options, headless)
        options.add_argument("disable-gpu")

    def _is_wildcard(self, keyword):
        """ACM's search tips say wildcards (`*`/`?`) don't work inside quoted phrases, so such keywords must be sent unquoted."""
        return "*" in keyword or "?" in keyword

    def _get_year_range_params(self, infos):
        """
        Build the AfterYear/BeforeYear (and, when an exact DateStart/DateEnd is available, AfterMonth/BeforeMonth) query params for ACM's advanced search.
        A blank YearStart/YearEnd (no year requested at all) omits that side's params entirely rather than defaulting it.
        """
        params = ""
        if infos.get("YearStart"):
            afterMonth = monthFromDate(infos.get("DateStart"))
            if afterMonth is not None:
                params += f'&AfterMonth={afterMonth}'
            params += f'&AfterYear={infos["YearStart"]}'

        if infos.get("YearEnd"):
            beforeMonth = monthFromDate(infos.get("DateEnd"))
            if beforeMonth is not None:
                params += f'&BeforeMonth={beforeMonth}'
            params += f'&BeforeYear={infos["YearEnd"]}'

        return params

    def build_search_url(self, infos):
        """
        Get the URL for the ACM search

        Attributes
        ----------
        infos : dict
            The information about the search

        Returns
        -------
        str
            The URL for the search
        """

        keywords = infos["Keyword"]
        concatentation="AND"
        search = ""
        for i, keyword in enumerate(keywords):
            search += keyword if self._is_wildcard(keyword) else f"%22{keyword}%22"
            if (i < len(keywords)-1):
                search += f"+{concatentation}+"

        fields = [f for f in ("Title", "Abstract", "Keywords") if f in infos["SearchWhere"]]

        if not fields:
            # No field restriction -- search every field ACM's AllField covers.
            titleSearch = f"doSearch?fillQuickSearch=false&target=advanced&expand=dl&AllField={search}"
            url = f'https://dl.acm.org/action/{titleSearch}&pageSize=50'
            url = url + self._get_year_range_params(infos) + '&startPage='
            return url

        # Each keyword may match in any one of `fields` (OR), but every
        # keyword must still be present somewhere (AND across keywords) --
        # e.g. for two keywords and fields=[Title, Abstract]:
        # [Title:("kw1") OR Abstract:("kw1")]+AND+[Title:("kw2") OR Abstract:("kw2")]
        # The Field:(term) parens (confirmed from ACM's own advanced-search UI
        # output) wrap just the term; the outer [...] grouping per keyword is
        # this crawler's own addition for AND/OR precedence across keywords,
        # unconfirmed against ACM's own UI for the multi-keyword case.
        key = ''
        for i, keyword in enumerate(infos["Keyword"]):
            key = key + '['
            for j, field in enumerate(fields):
                term = keyword.replace(" ", "+")
                term = term if self._is_wildcard(keyword) else f'"{term}"'
                key = f'{key}{self.FIELD_CODES[field]}:({term})'
                if (len(fields) - j > 1):
                    key = key + '+OR+'
            key = key + ']'
            if (len(infos["Keyword"]) - i > 1):
                key = key + '+AND+'

        titleSearch = key.replace(":","%3A").replace("[","%28").replace("]","%29").replace("\"","%22").replace("(","%28").replace(")","%29")

        url = f'https://dl.acm.org/action/doSearch?fillQuickSearch=false&target=advanced&expand=dl&pageSize=50'
        url += self._get_year_range_params(infos)
        url += f'&AllField={titleSearch}&startPage='
        return url

    def _load_bib(self, toOpen, driver):
        """
        Load the ACM bib file

        Attributes
        ----------
        toOpen : str
            The URL to open
        driver : selenium.webdriver
            The selenium driver

        Returns
        -------
        bool
            True if the bib file was loaded
        int
            0 if no results were found, 1 if results were found, -1 if an error occured
        """
        try:
            driver.get(toOpen)
        except:
            print_debug(f'Error: Failed to open {toOpen}', 0)
            return False, -1

        #iterate over middle navbar to see if query found paper results or only people
        successElement, navMiddle = getElement(driver, by=By.CLASS_NAME, value="search-result__nav", number=0, maxTry=2)
        found = False
        for a in navMiddle.find_elements(by=By.TAG_NAME, value="a"):
            if(a.text =="RESULTS"):
                if "active" not in a.get_attribute("class"):
                    a.click()
                found = True
                break

        if found == False:
            return True, 0

        # Select "Select All" to download all entries
        successElement, element = getElement(driver, by=By.CLASS_NAME, value="item-results__checkbox", number=0)
        if (successElement):
            element.click()
        else:
            return False, -1

        # Seach and click the "Export Citations" button
        successElement, element = getElement(driver, by=By.CLASS_NAME, value="export-citation", number=0)
        if (successElement):
            element.click()
        else:
            return False, -1

        time.sleep(5)
        # Get the Download button from the overlay and Dowload the bib file
        successElement, elementOverlayExport = getElement(driver, by=By.CLASS_NAME, value="exportCitation__tabs", number=0)
        if (successElement):
            successElement, elementButtonDownload = getElement(elementOverlayExport, by=By.CLASS_NAME, value="download__btn", number=0)
            if (successElement):
                elementButtonDownload.click()
            else:
                return False, -1
        else:
            return False, -1

        return True, 1

    def save_results(self, driver, infos, output_folder_bib):
        acm_maxpage = 39

        keyword = [item.replace(" ", "+") for item in infos["Keyword"]]

        print_debug(f"Search for: {keyword}", 1)

        url = self.build_search_url(infos)

        print_debug(url, 1)

        driver.get(url)
        time.sleep(7)

        successElement, navbar = getElement(driver, by=By.CLASS_NAME, value="search-result__nav-container", number=0)
        if not successElement:
            return False, url, -1

        successElement, navelements = getElement(navbar, by=By.XPATH, value=".//*", number=None)
        if not successElement:
            return False, url, -1

        foundResults = False
        for nav_element in navelements:
            if "RESULTS" in nav_element.text:
                foundResults = True

        if foundResults == False:
            print_debug("Only people in results - next keyword", 2)
            return False, url, -1

        save_screenshot(driver, infos)

        successElement, searchResultCount = getElement(driver, by=By.CLASS_NAME, value="result__count", number=0)
        if not successElement:
            return False, url, -1

        searchResultCount = searchResultCount.text.split(" ")[0]
        if "," in searchResultCount:
            searchResultCount = searchResultCount.replace(",", "")
        searchResultCount = int(searchResultCount)

        if searchResultCount == 0:
            return True, url, searchResultCount

        r = np.min([math.ceil(searchResultCount / 50), acm_maxpage])

        if (r > acm_maxpage):
            print_debug(f'Warning: Too many results for ACM search: {"".join(infos["Keyword"])}, only downloading the first {acm_maxpage} pages', 0)
            return False, url, searchResultCount

        # Loop through all pages and save resulting bib files
        for i in tqdm.tqdm(range(r), desc="pages"):
            toOpen = url + str(i)

            # Captured before _load_bib triggers the download, so every file it
            # produces is guaranteed to land after this point in time. Matching
            # by name alone isn't reliable: a multi-entry export downloads as
            # the fixed name 'acm.bib', a single-entry export as 'acm_<id>.bib'
            # where <id> isn't guaranteed to contain a dot (e.g. 'acm_3816419.bib'),
            # and both name shapes collide with this crawler's own renamed output
            # files already sitting in the same folder from earlier rows (also
            # 'acm_...bib'). Filtering by mtime instead of name sidesteps all of
            # that -- only files written during *this* download can match.
            download_started_at = time.time() - 2

            success, count = self._load_bib(toOpen, driver)
            if success and (count > 0):
                time.sleep(1)
                tmpFile = ""
                deadline = time.time() + 60
                while True:
                    freshFiles = [
                        f for f in glob.glob(f'{output_folder_bib}/acm*.bib')
                        if os.path.getmtime(f) >= download_started_at
                    ]
                    if (len(freshFiles) == 1):
                        tmpFile = freshFiles[0]
                        break
                    elif (len(freshFiles) > 1):
                        print_debug(f'Error: More than one ACM file downloaded at once in {output_folder_bib}', 0)
                        break

                    if time.time() > deadline:
                        print_debug(f'Error: ACM bib file did not appear in {output_folder_bib} in time', 0)
                        break

                    time.sleep(1)
                    print_debug(f'Wait for file ACM bib file.', 2)

                if not tmpFile:
                    return False, url, searchResultCount
                os.rename(tmpFile, getFileNameOutput(infos, output_folder_bib, i))
            else:
                return False, url, searchResultCount

        return True, url, searchResultCount
