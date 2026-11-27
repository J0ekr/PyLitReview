# PyLitReview
19.05.2022:
Updated for Python 3.10 usage (Fixed deprecated selenium code and added enums & match cases)

## Installation
* `pip install -r requirements.txt`
* Download Chromdriver with same version as current Google Chrome installation
  + You might need to have undetected_chromedriver installed to do `import undetected_chromedriver as uc` in case you get blocked

## Getting Started
* Copy `search/search_template.json` to e.g. `search/search.json` and describe your search (year range, libraries, search mode, keyword groups)
* Generate the job CSV with `python PyLitReview_GenerateJobs.py search/search.json`
* Run the crawling jobs using `PyLitReview_Crawler`