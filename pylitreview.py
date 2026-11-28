import os

from selenium import webdriver

from libraries import CRAWLERS, Library
from libraries.utils import print_debug

globalLastLibrary = None
driver = None


def setupCrawler(targetLibrary, outputFolderBib, headless=True):
    """
    Setup the crawler for the target library and return the selenium driver object

    Attributes
    ----------
    targetLibrary : Library Enum
        The target library to crawl
    outputFolderBib : str
        The output folder for the bib files
    headless : bool
        Run Chrome headless (default True). Scopus ignores this and always
        runs visibly, regardless of the value passed here -- see
        ScopusCrawler.configure_chrome_options.
    """
    options = webdriver.ChromeOptions()
    options.add_argument('window-size=1920,1080')

    CRAWLERS[targetLibrary].configure_chrome_options(options, headless=headless)

    p = {"download.default_directory": outputFolderBib}
    options.add_experimental_option("prefs", p)
    driver = webdriver.Chrome(options=options)

    # Needed for non-headless runs: a webdriver-controlled, non-headless Chrome
    # session silently drops downloads (no dialog, no exception -- the click
    # just does nothing) unless this is granted explicitly. Headless Chrome
    # allows downloads by default, which is why this never mattered before.
    driver.execute_cdp_cmd(
        "Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": os.path.abspath(outputFolderBib)}
    )

    print_debug("Driver setup complete.", 1)
    return driver


def build_url(infos):
    """
    Build the search URL for infos["Library"] without driving a browser.

    Attributes
    ----------
    infos : dict
        The information about the search
    """
    crawler = CRAWLERS.get(infos["Library"])
    if crawler is None:
        print_debug(f'Error: Library {infos["Library"]} not yet supported', 0)
        return ""

    return crawler.build_search_url(infos)


def crawl(infos, outputFolderBib, headless=True):
    """
    Crawl the target library and save the bib file

    Attributes
    ----------
    infos : dict
        The information about the search
    outputFolderBib : str
        The output folder for the bib file
    headless : bool
        Run Chrome headless (default True); see setupCrawler.
    """
    global globalLastLibrary
    global driver

    if (globalLastLibrary != infos["Library"]):
        driver = setupCrawler(infos["Library"], outputFolderBib, headless=headless)
        globalLastLibrary = infos["Library"]
        print_debug(f'Setup Crwaler for {infos["Library"]}', 1)

    print_debug(f'Start crawling {infos["Library"]}', 1)

    crawler = CRAWLERS.get(infos["Library"])
    if crawler is None:
        print_debug(f'Error: Library {infos["Library"]} not yet supported', 0)
        return False, "", -1

    return crawler.save_results(driver, infos, outputFolderBib)
