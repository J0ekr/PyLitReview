import glob
import math
import os
import time

import numpy as np
import tqdm
from selenium.webdriver.common.by import By

from .base import LibraryCrawler, SearchWhere
from .utils import getElement, getFileNameOutput, monthFromDate, print_debug, save_screenshot


class ACMCrawler(LibraryCrawler):

    def configure_chrome_options(self, options):
        options.add_argument('headless')
        options.add_argument("disable-gpu")

    def _get_year_range_params(self, infos):
        """
        Build the AfterYear/BeforeYear (and, when an exact DateStart/DateEnd is available, AfterMonth/BeforeMonth) query params for ACM's advanced search.
        """
        params = ""
        afterMonth = monthFromDate(infos.get("DateStart"))
        if afterMonth is not None:
            params += f'&AfterMonth={afterMonth}'
        params += f'&AfterYear={infos["YearStart"]}'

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
        titleSearch = "doSearch?AllField="
        for i, keyword in enumerate(keywords):
            search += f"%22{keyword}%22"
            if (i < len(keywords)-1):
                search += f"+{concatentation}+"

        if infos["SearchWhere"] == SearchWhere.Title:
            print_debug("Searching ACM for title only", 0)
            titleSearch = f"doSearch?fillQuickSearch=false&expand=dl&field1=Title&text1={search}"

        elif infos["SearchWhere"] == SearchWhere.Abstract:
            print_debug("Searching ACM for abstract only", 0)
            titleSearch = f"doSearch?fillQuickSearch=false&expand=dl&field1=Abstract&text1={search}"

        elif infos["SearchWhere"] ==  SearchWhere.TitleAbstract:
            titAbsDict = {SearchWhere.Title: "Title", SearchWhere.Abstract: "Abstract"}
            if (infos["SearchWhere"] == SearchWhere.TitleAbstract):
                lstWhere = [SearchWhere.Title, SearchWhere.Abstract]
                key = ''
                for i, keyword in enumerate(infos["Keyword"]):

                    key = key + '['
                    for j, w in enumerate(lstWhere):
                        key = f'{key}{titAbsDict[w]}:"{keyword.replace(" ", "+")}"'
                        if (len(lstWhere) - j > 1):
                            key = key + '+OR+'
                    key = key + ']'
                    if (len(infos["Keyword"]) - i > 1):
                        key = key + '+AND+'
                key = key + ''

            titleSearch = key.replace(":","%3A").replace("[","%28").replace("]","%29")

            url = f'https://dl.acm.org/action/doSearch?fillQuickSearch=false&target=advanced&expand=dl&pageSize=50'
            url += self._get_year_range_params(infos)
            url += f'&AllField={titleSearch}&startPage='
            return url

        elif infos["SearchWhere"] == SearchWhere.All:
            print_debug("Searching ACM across all fields", 0)
            titleSearch = f"doSearch?fillQuickSearch=false&target=advanced&expand=dl&AllField={search}"

        elif infos["SearchWhere"] == SearchWhere.Text:
            print_debug("Quicksearching ACM")
            raise NotImplementedError("Can't use 'set' on an ADC!")
        else:
            print_debug("Error: Not a supproted search type", 0)

        # The url must end with the page number so we can attach the page number later
        url = f'https://dl.acm.org/action/{titleSearch}&pageSize=50'
        url = url + self._get_year_range_params(infos) + '&startPage='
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
                False, -1
        else:
            False, -1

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

            success, count = self._load_bib(toOpen, driver)
            if success and (count > 0):
                time.sleep(1)
                #try:
                tmpFile = ""
                while True:
                    # If more than one bib element is in the file
                    if os.path.isfile(f'{output_folder_bib}acm.bib'):
                        tmpFile = f'{output_folder_bib}acm.bib'
                        break

                    # IF only one element is in the file
                    filesAvailable = glob.glob(f'{output_folder_bib}/acm_*.*.bib')
                    if (len(filesAvailable) == 1):
                        tmpFile = filesAvailable[0]
                        break
                    elif (len(filesAvailable) > 2):
                        print_debug(f'Error: Too many ACM files in {output_folder_bib}', 0)
                        break

                    time.sleep(1)
                    print_debug(f'Wait for file ACM bib file.', 2)
                os.rename(tmpFile, getFileNameOutput(infos, output_folder_bib, i))
            else:
                return False, url, searchResultCount

        return True, url, searchResultCount
