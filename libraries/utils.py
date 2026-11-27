import os
import re
import string
import time

from selenium.common.exceptions import NoSuchElementException

DEBUG = 0


def print_debug(text, level=1):
    if DEBUG >= level:
        print(text)


def getElement(driver, by, value, number=None, timeOut=3, maxTry=5):
    """
    Get the element from the driver in a safe way by waiting for the element to appear

    Attributes
    ----------
    driver : selenium.webdriver
        The selenium driver
    by : selenium.webdriver.common.by
        The search method
    value : str
        The search value
    number : int, optional
        The number of the element to return (default is None)
        If None all elements are returned as a list
    timeOut : int, optional
        The time to wait for the element to appear (default is 3)
    maxTry : int, optional
        The maximum number of tries to find the element (default is 5)

    Returns
    -------
    bool
        True if the element was found
    selenium.webdriver.element
        The element if found
        None if no element was found
    """

    i = 0
    while True:
        if (number != None):
            if len(driver.find_elements(by=by, value=value)) > number:
                try:
                    element = driver.find_elements(by=by, value=value)[number]
                    return True, element
                except:
                    if i >= maxTry:
                        print_debug(f'Error: Failed to find {value} by {by}', 0)
                        return False, None
                    else:
                        print_debug(f'Retrying to find to find {value} by {by}', 2)
                    i +=1
        else:
            try:
                driver.find_element(by=by, value=value)
                elements = driver.find_elements(by=by, value=value)
                return True, elements
            except NoSuchElementException:
                if i >= maxTry:
                    print_debug(f'Warning: Failed to find {value} by {by}', 0)
                    return False, None
                else:
                    print_debug(f'Retrying to find to find {value} by {by}', 2)
                i +=1
        time.sleep(timeOut)
    return False, None


def getFileNameOutput(infos, outputFolderBib, pagenr):
    """
    Get the output file name for the bib file
    Attributes
    ----------
    infos : dict
        The information about the search
    outputFolderBib : str
        The output folder for the bib file
    pagenr : int
        The page number
    """
    library = str(infos["Library"]).split(".")[-1].lower()
    name = ("--".join(infos["Keyword"])).replace(" ","-")
    searchWhere = str(infos["SearchWhere"]).split(".")[-1]
    return f'{outputFolderBib}{library}_{name}_{searchWhere}_page{pagenr}_{infos["YearStart"]}-{infos["YearEnd"]}.bib'


def sanitize_bibtex_keys(path):
    """
    Rewrite `path` in place so every entry key is pybtex-safe. CONFIRMED
    needed for Scopus's raw BibTeX export, which can emit keys containing a
    space (e.g. from a compound surname -- invalid BibTeX syntax, hard parse
    error) and duplicate keys across entries (e.g. two different papers both
    keyed the same AuthorYear -- pybtex raises BibliographyDataError, not
    just a warning). Strips whitespace from each key and appends an a/b/c...
    suffix to later duplicates.
    """
    with open(path, encoding="utf-8") as f:
        content = f.read()

    seen = {}

    def fix_key(match):
        entry_type = match.group(1)
        key = re.sub(r"\s+", "", match.group(2))
        if key in seen:
            seen[key] += 1
            suffix = string.ascii_lowercase[seen[key] - 1] if seen[key] <= 26 else str(seen[key])
            key = key + suffix
        else:
            seen[key] = 0
        return f"{entry_type}{{{key},"

    fixed = re.sub(r"(@\w+)\{([^,{}\n]+),", fix_key, content)

    with open(path, "w", encoding="utf-8") as f:
        f.write(fixed)


def save_screenshot(driver, infos, path = "./screenshots/"):
    """
    Save a screenshot of the current page

    Attributes
    ----------
    driver : selenium.webdriver
        The selenium driver
    infos : dict
        The information about the search
    path : str, optional
        The path to save the screenshot (default is "./screenshots/")
    """
    library = str(infos["Library"]).split(".")[-1]
    name = "".join(infos["Keyword"])
    searchWhere = str(infos["SearchWhere"]).split(".")[-1]

    os.makedirs(path, exist_ok=True)
    driver.save_screenshot(f"{path}{library}_{name}_{searchWhere}_{int(time.time())}.png")


def monthFromDate(value):
    """
    Extract the month (1-12) from a 'YYYY-MM-DD' value, e.g. the DateStart/ DateEnd columns PyLitReview_GenerateJobs.py writes when an exact date (not just a year) was given. Returns None if there is no exact date.
    """
    if not isinstance(value, str):
        return None
    match = re.match(r'^\d{4}-(\d{2})-\d{2}$', value)
    return int(match.group(1)) if match else None


def isExactDate(value):
    return isinstance(value, str) and re.match(r'^\d{4}-\d{2}-\d{2}$', value) is not None
