# PyLitReview
19.05.2022:
Updated for Python 3.10 usage (Fixed deprecated selenium code and added enums & match cases)

## Installation
* `pip install -r requirements.txt`
* Download Chromdriver with same version as current Google Chrome installation
  + You might need to have undetected_chromedriver installed to do `import undetected_chromedriver as uc` in case you get blocked

## Getting Started
* Copy `search/search_template.json` to e.g. `search/search.json` and describe your search:
  + `libraries`: any of `IEEE`, `ACM`, `ScienceDirect` (only these have crawling logic in `pylitreview.py`)
  + `search_where`: a single mode or a list of `Title`, `Abstract`, `TitleAbstract`, `Text` (a list generates one job per mode)
  + `keyword_groups`: a list of keyword lists; one term per group is AND-ed together, across all combinations
  + `year_start`/`year_end`: optional whole years (not full dates); omit for an unrestricted range
  + `languages`/`publication_types`: optional, recorded in the job CSV for documentation but not yet enforced by any crawler
  + any unsupported value is skipped with a warning when you run `PyLitReview_GenerateJobs.py`, not a hard error
* Generate the job CSV with `python PyLitReview_GenerateJobs.py search/search.json`
* Run the crawling jobs using `PyLitReview_Crawler`