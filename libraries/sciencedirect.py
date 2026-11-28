import math
import time

import numpy as np
import tqdm
from selenium.common.exceptions import NoSuchElementException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from . import utils
from .base import LibraryCrawler
from .utils import print_debug, save_screenshot


class ScienceDirectCrawler(LibraryCrawler):
    """
    Field notes from ScienceDirect's own advanced-search help page:

    - `qs` ("Find articles with these terms") searches all parts of the
      document, excluding references -- this is the genuine "search
      everything" field, used when `search_where` is empty.
    - `tak` ("Title, abstract, or author-specified keywords") is the
      closest thing to an Abstract- or Keywords-only search; ScienceDirect
      has no separate abstract or keywords field, so any non-empty
      `search_where` other than exactly {"Title"} falls back to `tak`
      rather than searching title/abstract/keywords independently -- it
      always includes Title too, even if Title wasn't requested.
    - `title` is title-only, used when `search_where` is exactly {"Title"}.
    - Boolean operators AND, OR, NOT (also `-` for NOT) must be uppercase;
      default precedence without parentheses is NOT > AND > OR.
    - Quotes group adjacent terms into a phrase, but punctuation inside a
      phrase is ignored (`"heart-attack"` == `"heart attack"`), and
      ScienceDirect auto-includes plurals and British/American spelling
      variants -- there is no quote-only-breaks-wildcards tradeoff like
      ACM/IEEE have, because...
    - ...ScienceDirect has NO wildcard syntax at all. `*`/`?` aren't
      documented operators; non-alphanumeric characters are described as
      "ignored", so a keyword like `personali*` is not guaranteed to work
      as a prefix match here the way it does on ACM/IEEE -- it relies
      entirely on ScienceDirect's own automatic stemming/spelling-variant
      matching instead.
    - Proximity operators (NEAR-style) are not supported; ScienceDirect
      uses semantic search instead of explicit proximity syntax.
    - A fixed list of common English stop words (the, and, of, in, ...) is
      never searchable, regardless of quoting.
    """

    def build_search_url(self, infos):
        """
        Get the URL for the ScienceDirect search

        Attributes
        ----------
        infos : dict
            The information about the search
        """
        concatentation="AND"
        search = ""

        fields = infos["SearchWhere"]
        if not fields:
            titleSearch = "qs="
        elif set(fields) == {"Title"}:
            titleSearch = "title="
        else:
            titleSearch = "tak="

        for i, keyword in enumerate(infos["Keyword"]):
            search += f"%22{keyword}%22"
            if (i < len(infos["Keyword"])-1):
                search += f"%20{concatentation}%20"

        # `date=` is a single combined range -- only include it when both
        # bounds are actually present; an unconfirmed one-sided form (e.g.
        # "date=2021-") is not risked here, so a lone bound is dropped too.
        date_param = f'date={infos["YearStart"]}-{infos["YearEnd"]}&' if (infos.get("YearStart") and infos.get("YearEnd")) else ""
        url = f'https://www.sciencedirect.com/search?{date_param}'
        url = url+ f'{titleSearch}{search}&show=50&offset='
        return url

    def _login(self, driver, username, password):
        Login_URL = "https://www.sciencedirect.com/"
        driver.get(Login_URL)
        time.sleep(5)

        if utils.DEBUG > 1:
            driver.save_screenshot("./screenshots/init.png")

        driver.find_element(by=By.LINK_TEXT, value="Sign in").click()
        time.sleep(10)
        mail = driver.find_element(by=By.ID, value="bdd-email")
        mail.send_keys(username)
        time.sleep(1)
        mail.send_keys(Keys.ENTER)
        time.sleep(1)

        if utils.DEBUG > 1:
            driver.save_screenshot("./screenshots/login.png")

        time.sleep(1)
        driver.find_element(by=By.ID, value="bdd-elsPrimaryBtn").click()
        time.sleep(1)
        driver.find_element(by=By.ID, value="username").send_keys(username)
        time.sleep(1)
        pwd = driver.find_element(by=By.ID, value="password")
        pwd.send_keys(password)
        time.sleep(1)
        pwd.send_keys(Keys.ENTER)
        time.sleep(2)

        try:
            driver.find_element(by=By.ID, value="institution-button").click()
        except:
            print_debug("Error: intitution button apparently no accessable", 0)
            driver.save_screenshot("./screenshots/StaleElement.png")
            driver.find_element(by=By.ID, value="institution-button").click()
        time.sleep(2)
        return driver

    def _load_bib(self, toOpen, driver):
        driver.get(toOpen)
        time.sleep(5)
        if utils.DEBUG > 1: driver.save_screenshot("./screenshots/sciencedirect.png")
        driver.find_element(by=By.ID, value="select-all-results").click()
        time.sleep(1)
        if utils.DEBUG > 1: driver.save_screenshot("./screenshots/sciencedirect_clickall.png")
        driver.find_element(by=By.CLASS_NAME, value="button-link.export-all-link-button.button-link-primary").click()
        time.sleep(5)
        driver.find_elements(by=By.CLASS_NAME, value="button-link.button-link-primary.export-option.u-display-block")[2].click()
        time.sleep(10)
        return True

    def save_results(self, driver, infos, output_folder_bib):
        sd_maxpage = 19
        url = self.build_search_url(infos)
        driver.get("https://www.sciencedirect.com/")

        save_screenshot(driver, infos)

        try:
            driver = self._login(driver)
        except NoSuchElementException:
            print_debug("Already logged in or wrong credentials", 1)

        save_screenshot(driver, infos)

        print_debug(f'Search for: {infos["Keyword"]}', 1)
        url = self.build_search_url(infos)
        driver.get(url)
        time.sleep(3)
        try:
            searchResultCount = driver.find_element(by=By.CLASS_NAME, value="search-body-results-text")
            searchResultCount = searchResultCount.text.split(" ")[0]
            if "," in searchResultCount:
                searchResultCount = searchResultCount.replace(",", "")
            searchResultCount = int(searchResultCount)
        except NoSuchElementException:
            searchResultCount = 0

        r = np.min([math.ceil(searchResultCount / 50), sd_maxpage])

        if (r > sd_maxpage):
            print_debug(f'Warning: Too many results for ScienceDirect search: {"".join(infos["Keyword"])}, only downloading the first {sd_maxpage} pages', 0)
            return False, url, searchResultCount

        for i in tqdm.tqdm(range(r), desc="pages"):
            toOpen = url + str(i*50)
            success = self._load_bib(toOpen, driver)
            if not success:
                return False, url, searchResultCount

        return True, url, searchResultCount
