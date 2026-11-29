#!/usr/bin/env python3

import argparse
import glob
import os
import re
import sys

sys.path.insert(0, './pybtex/')
from pybtex.database import parse_file
from pybtex.database import BibliographyData, Entry

import unidecode
import csv
import html

mergedCont = 0 

#=============================================================
def mergeEntry(original, novo):
    global mergedCont
    merged = False

    yearOut = getEntryYearStr(original)
    year2 = getEntryYearStr(novo)
    if (year2 != '' and yearOut != '' and year2 < yearOut):
        original.fields['year'] = novo.fields['year']
        merged = True

    for novoKey in novo.fields:
        if novoKey not in original.fields:
            original.fields[novoKey] = novo.fields[novoKey]
            merged = True

    abs1 = ""
    abs2 = ""
    if "abstract" in original.fields:
        abs1 = original.fields['abstract']
    if "abstract" in novo.fields:
        abs2 = novo.fields['abstract']
    if (len(abs2)>len(abs1)):
        original.fields['abstract'] = novo.fields['abstract']
        merged = True

    if merged:
        mergedCont = mergedCont + 1

    original.fields['source'] = original.fields['source'] +";" + novo.fields['source']

    return original

#=============================================================
def getEntryDOIStr(entry):
    doi = ''
    if 'doi' in entry.fields:
        doi = str(entry.fields['doi']).strip()
        doi = re.sub(r'^https?://(dx\.)?doi\.org/', '', doi, flags=re.IGNORECASE)
        doi = re.sub(r'^doi:\s*', '', doi, flags=re.IGNORECASE)
        doi = doi.lower()
    return doi

def getEntryAuthorStr(entry):
    author = ''
    if 'author' in entry.persons:
        author = ' and '.join([''.join(p.last()) + ', ' + ''.join(p.first()) for p in entry.persons['author']])
    return author

def getEntryYearStr(entry):
    year = ''
    if 'year' in entry.fields:
        try:
            year = int(str(entry.fields['year']))
        except (ValueError, TypeError):
            return ''
        if year == 0:
            year = ''
    return year

def getEntryTitleStr(entry):
    title = ''
    if 'title' in entry.fields:
        title = str(entry.fields['title'])
    return title

def getEntryPublishStr(entry):
    publish = ''
    if 'journal' in entry.fields:
        publish = str(entry.fields['journal'])
    elif 'journaltitle' in entry.fields:
        publish = str(entry.fields['journaltitle'])
    elif 'booktitle' in entry.fields:
        publish = str(entry.fields['booktitle'])
    elif 'howpublished' in entry.fields:
        publish = str(entry.fields['howpublished'])
    elif 'type' in entry.fields:
        publish = str(entry.fields['type'])
    elif 'url' in entry.fields:
        publish = "URL {}".format(entry.fields['url'])
    elif 'crossref' in entry.fields:
        publish = entry.fields['crossref'].replace("_", " ")
        publish = capwords(publish)
    elif 'publisher' in entry.fields:
        publish = str(entry.fields['publisher'])
    elif 'arxivId' in entry.fields:
        publish = "arXiv"
    return publish

def getEntryAbstractStr(entry):
    abstract = ''
    if 'abstract' in entry.fields:
        # abstract = str(entry.fields['abstract'])
        abstract = entry.fields['abstract']
    if (abstract != ''):
        abstract = html.unescape(abstract).replace('\\%','%')
    return abstract

def cleanStringToCompare(xStr):
    return xStr.lower().replace(' ','').replace('.','').replace(',','').replace('-','').replace(':','').replace('/','').replace('\\','').replace("'",'').replace('`','')


#=============================================================
def run(folderPath, fileList, fileNameOut, logProcess):
    global mergedCont

    if logProcess:
        fRemoved = open(os.path.join(folderPath, 'BibFilesMerge_removed.csv'),'w', encoding='utf-8')
        csvRemoved = csv.writer(fRemoved, delimiter=';', quotechar='"')
        csvRemoved.writerow(['cause','source','key','doi','author','year','title','publish'])
        fFinal = open(os.path.join(folderPath, 'BibFilesMerge_final.csv'),'w', encoding='utf-8')
        csvFinal = csv.writer(fFinal, delimiter=';', quotechar='"')
        csvFinal.writerow(['key','source','doi','author','year','title','publish','abstract'])

    fileNamePathOut = os.path.join(folderPath, fileNameOut)

    bibDataOut = BibliographyData()

    # Incremental dedup lookup indexes, maintained alongside bibDataOut.entries
    # so each new entry only has to look itself up instead of scanning every
    # entry accepted so far (which was O(n^2) in the total entry count).
    doiIndex = {}
    titleIndex = {}

    total = 0
    mergedCont = 0
    withoutAuthor = 0
    withoutYear = 0
    withoutTitle = 0
    withoutJornal = 0
    duplicates = 0

    print()
    print()

    for bibFileName in fileList:
       

        bibData = parse_file(os.path.join(folderPath,bibFileName))

        print(bibFileName + ':',len(bibData.entries.values()),"                                             ")    

        for entry in bibData.entries.values():
            total = total + 1
            doi = getEntryDOIStr(entry)
            author = getEntryAuthorStr(entry)
            year = getEntryYearStr(entry)
            title = getEntryTitleStr(entry)
            publish = getEntryPublishStr(entry)

            if author == '':
                withoutAuthor = withoutAuthor + 1
                if logProcess:
                    #cause;source;key;doi;author;year;title;publish
                    csvRemoved.writerow(['no author', bibFileName, entry.key, doi, author, year, title, publish])
                
            elif year == '':
                withoutYear = withoutYear + 1
                if logProcess:
                    #cause;source;key;doi;author;year;title;publish
                    csvRemoved.writerow(['no year', bibFileName, entry.key, doi, author, year, title, publish])
                
            elif publish == '':
                withoutJornal = withoutJornal + 1
                if logProcess:
                    #cause;source;key;doi;author;year;title;publish
                    csvRemoved.writerow(['no journal', bibFileName, entry.key, doi, author, year, title, publish])

            elif title == '':
                withoutTitle = withoutTitle + 1
                if logProcess:
                    #cause;source;key;doi;author;year;title;publish
                    csvRemoved.writerow(['no title', bibFileName, entry.key, doi, author, year, title, publish])

            else:
                key =  entry.key.lower()
                print("Key "+key+"               \r", end="", flush=True)

                entry.fields['source'] = bibFileName
                oldEntry = None
                cleanTitle = cleanStringToCompare(title)

                if (doi != '' and doi in doiIndex):
                    oldEntry = doiIndex[doi]
                else:
                    for entryOut in titleIndex.get(cleanTitle, []):
                        yearOut = getEntryYearStr(entryOut)
                        if (year == '' or yearOut == ''):
                            continue
                        diff = abs(year-yearOut)
                        if (diff==0):
                            oldEntry = entryOut
                            break
                        elif (diff==1 or diff==2):
                            try:
                                lastname = unidecode.unidecode(entry.persons['author'][0].last_names[0]).lower()
                            except :
                                lastname = ""

                            try:
                                lastNameOut = unidecode.unidecode(entryOut.persons['author'][0].last_names[0]).lower()
                            except :
                                lastNameOut = ""

                            try:
                                firstName = unidecode.unidecode(entry.persons['author'][0].firstNames[0]).lower()
                            except :
                                firstName = ""

                            try:
                                firstNameOut = unidecode.unidecode(entryOut.persons['author'][0].firstNames[0]).lower()
                            except :
                                firstNameOut = ""

                            if (lastname==lastNameOut or lastname==firstNameOut or lastNameOut==firstName):
                                oldEntry = entryOut
                                break

                if (oldEntry != None):
                    duplicates = duplicates + 1

                    if logProcess:
                        #cause;source;key;doi;author;year;title;publish
                        csvRemoved.writerow(['duplicate of next', bibFileName, entry.key, doi, author, year, title, publish])

                        doi = getEntryDOIStr(oldEntry)
                        author = getEntryAuthorStr(oldEntry)
                        year = getEntryYearStr(oldEntry)
                        title = getEntryTitleStr(oldEntry)
                        publish = getEntryPublishStr(oldEntry)
                        csvRemoved.writerow(['duplicate of prev', oldEntry.fields['source'], oldEntry.key, doi, author, year, title, publish])

                    bibDataOut.entries[oldEntry.key] = mergeEntry(oldEntry, entry)

                    # mergeEntry() can cause oldEntry to acquire a DOI it
                    # didn't have before (copying any field novo has that
                    # original is missing) -- index it now so a future
                    # duplicate sharing that DOI can still be found.
                    mergedDoi = getEntryDOIStr(oldEntry)
                    if (mergedDoi != ''):
                        doiIndex[mergedDoi] = oldEntry

                else:
                    while (key in bibDataOut.entries.keys()):
                        key = key +"_a"
                    bibDataOut.entries[key] = entry

                    if (doi != ''):
                        doiIndex[doi] = entry
                    titleIndex.setdefault(cleanTitle, []).append(entry)

    print("                                                     ")
    print("Total:\t\t", total)

    print("No Author:\t", withoutAuthor)
    print("No Year:\t", withoutYear)
    print("No Publisher:\t", withoutJornal)
    print("No Title:\t", withoutTitle)

    print("Duplicates:", duplicates, "| Merged:",mergedCont)
    print("Final:\t\t", len(bibDataOut.entries))


    withoutAbstractList = {i: 0 for i in fileList}
    withoutAbstract = 0 
    for entry in bibDataOut.entries.values():
        if logProcess:
            doi = getEntryDOIStr(entry)
            author = getEntryAuthorStr(entry)
            year = getEntryYearStr(entry)
            title = getEntryTitleStr(entry)
            publish = getEntryPublishStr(entry)
            abstract = getEntryAbstractStr(entry)

            #key;source;doi;author;year;title;publish;abstract
            csvFinal.writerow([entry.key, entry.fields['source'], doi, author, year, title, publish, abstract])

    #     if not 'abstract' in entry.fields:
    #         withoutAbstract = withoutAbstract + 1
    #         withoutAbstractList[entry.fields['source']] = withoutAbstractList[entry.fields['source']] + 1

    # print("without Abstract ", withoutAbstract, withoutAbstractList)

    bibDataOut.to_file(fileNamePathOut)

    if logProcess:
        fRemoved.close()
        fFinal.close()


#=============================================================
def main():
    parser = argparse.ArgumentParser(
        description="Merge and deduplicate raw .bib files downloaded by PyLitReview into one bibliography."
    )
    parser.add_argument(
        "folder",
        help="Folder containing the input .bib files; the merged output and (with --log) the removed/final "
        "CSV logs are written here too.",
    )
    parser.add_argument(
        "--files",
        nargs="+",
        default=None,
        help="Input .bib filenames, relative to --folder (default: every *.bib file in --folder except "
        "--output).",
    )
    parser.add_argument("--output", default="merged.bib", help="Output filename, written inside --folder (default: merged.bib).")
    parser.add_argument(
        "--log",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write BibFilesMerge_removed.csv/_final.csv alongside the output (default: on).",
    )
    args = parser.parse_args()

    file_list = args.files
    if file_list is None:
        file_list = sorted(
            os.path.basename(f)
            for f in glob.glob(os.path.join(args.folder, "*.bib"))
            if os.path.basename(f) != args.output
        )
        if not file_list:
            parser.error(f"No .bib files found in {args.folder!r} (and --files was not given)")

    run(args.folder, file_list, args.output, args.log)


if __name__ == "__main__":
    main()

