import os
import platform
import subprocess

from selenium import webdriver

from libraries import CRAWLERS, Library
from libraries.utils import print_debug

globalLastLibrary = None
driver = None


def _frontmost_app():
    """macOS-only best-effort lookup of the currently-active app; None on any other platform or failure."""
    if platform.system() != "Darwin":
        return None
    try:
        result = subprocess.run(
            [
                "osascript",
                "-e",
                'tell application "System Events" to get name of first application process whose frontmost is true',
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.stdout.strip() or None
    except Exception:
        return None


def _restore_focus(previous_app):
    """
    Best-effort: hand OS focus back to whatever app was active before a
    non-headless Chrome window grabbed it on launch (IEEE/Scopus can't run
    headless -- see their configure_chrome_options -- so every real window
    they open steals focus on creation; this is a pure UX nicety and never
    worth failing the crawl over if it doesn't work).
    """
    if not previous_app or platform.system() != "Darwin":
        return
    try:
        subprocess.run(
            ["osascript", "-e", f'tell application "{previous_app}" to activate'],
            capture_output=True,
            timeout=5,
        )
    except Exception:
        pass


def _hide_window(driver):
    """
    Hide this driver's Chrome window from the UI entirely (the same effect
    as Cmd+H -- the process keeps running and stays fully drivable, it's
    just not shown or in the way). Only called for a crawler whose
    HIDE_WINDOW is True (see LibraryCrawler) -- i.e. a crawler forced
    non-headless purely to dodge bot detection (IEEE), with no person ever
    needing to see or use the window, unlike Scopus's manual sign-in.

    A `--window-position` far off-screen does NOT achieve this: confirmed
    live that macOS snaps a window back onto a real display if it would be
    entirely off every connected screen. Hiding the actual OS process by PID
    (found by walking from chromedriver's own PID to the Chrome child
    process it launched) is what actually works. macOS-only, best-effort --
    never worth failing the crawl over if this doesn't work.
    """
    if platform.system() != "Darwin":
        return
    try:
        chromedriver_pid = driver.service.process.pid
        children = subprocess.run(
            ["pgrep", "-P", str(chromedriver_pid)], capture_output=True, text=True, timeout=5
        ).stdout.split()
        for pid in children:
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    f'tell application "System Events" to set visible of (first process whose unix id is {pid}) to false',
                ],
                capture_output=True,
                timeout=5,
            )
    except Exception:
        pass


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
        Run Chrome headless (default True). Scopus and IEEE both ignore this
        and always run visibly, regardless of the value passed here -- see
        ScopusCrawler.configure_chrome_options (interactive sign-in) and
        IEEECrawler.configure_chrome_options (IEEE's bot detection blocks
        headless Chrome specifically).
    """
    previous_app = _frontmost_app()

    options = webdriver.ChromeOptions()
    options.add_argument('window-size=1920,1080')

    CRAWLERS[targetLibrary].configure_chrome_options(options, headless=headless)

    p = {"download.default_directory": outputFolderBib}
    options.add_experimental_option("prefs", p)
    driver = webdriver.Chrome(options=options)

    _restore_focus(previous_app)
    if CRAWLERS[targetLibrary].HIDE_WINDOW:
        _hide_window(driver)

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
