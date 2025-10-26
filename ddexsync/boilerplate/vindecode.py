""" Automatically Download the NISS/CISS CDR PDF Datasets

This Downloads all zip file and extracts to pdfs.
The zip files are deleted,
The pdfs are globbed to create a flat list and files deleted.


"""
import asyncio
import fnmatch
import math
import os
import re
import shutil
from collections import defaultdict
from copy import copy
from datetime import datetime

from glob import glob
from itertools import groupby
from math import isclose
from pathlib import Path
from statistics import mean
from typing import Dict, List, Optional, Union
from urllib.parse import urljoin, urlparse

import aiohttp

import numpy as np
import pandas as pd

from aiohttp import ClientSession
from bs4 import BeautifulSoup

from regex import B
from sas7bdat import SAS7BDAT

from ddexsync.boilerplate.pdf_utils import PDFUtil
from ddexsync.utils.parser import GenLT
from ddexsync.utils.utils import unzip_and_delete


RID = re.compile(
    r"(?P<year>\d{4})-(?P<region>\d{2})-(?P<case>\d{3})-v(?P<veh>\d+)(?:[-_](?P<module>ROS|ACM))?",
    re.IGNORECASE
)



def group_items(
    items: List[T],
    key_func: Callable[[T], float],
    similarity_func: Callable[[T, T, float], bool],
    tol: float = 4.0,
) -> Dict[int, List[T]]:
    """
    Group items based on a similarity function and key extraction.

    Very practical for grouping spatially.

    Args:

        items (List[T]):
            List of items to group.

        key_func (Callable[[T], float]):
            Function to extract the key used for sorting.

        similarity_func (Callable[[T, T, float], bool]):
                Function to determine similarity between items.
        tol (float):
            Tolerance for determining similarity.

    Returns:
        Dict[int, List[T]]: A dictionary where the key is a group ID,
            and the value is a list of grouped items.
    """
    groups = defaultdict(list)  # Store grouped items
    group_id = 0

    # Sort items by the extracted key (e.g., descending y-coordinate)
    for item in sorted(items, key=key_func, reverse=True):
        matched = False
        for key, group in groups.items():
            if any(similarity_func(item, g, tol) for g in group):
                groups[key].append(item)
                matched = True
                break
        if not matched:
            groups[group_id].append(item)
            group_id += 1

    return groups


async def get_vin_extended(vin, year, session: ClientSession):
    url = f"https://vpic.nhtsa.dot.gov/api/vehicles/decodevinextended/{vin}?format=json&modelyear={year}"
    async with session.get(url) as response:
        if response.status == 200:
            return await response.json()
        else:
            print(f"Failed to retrieve data for VIN {vin} with status code {response.status}")
            return None


def extract_zip(opth):
    print("Globbing all .zip files...")
    while True:
        zip_files = glob(os.path.join(opth, '**', '*.zip'), recursive=True)
        if not zip_files:
            print("Finished unzipping .zip files.")
            break
        for zip_file in zip_files:
            extract_dir = os.path.dirname(zip_file)
            unzip_and_delete(zip_file, extract_dir)


async def download_file(session: ClientSession,
                        url: str,
                        file_path: Union[str, Path],
                        max_retries: int = 3):
    """
    Download a file in chunks from `url` to `file_path`,
    retrying up to `max_retries` times if partial/incomplete downloads occur.
    """
    for attempt in range(1, max_retries + 1):
        try:
            async with session.get(url) as response:
                if response.status == 200:
                    # Download in chunks
                    with open(file_path, 'wb') as f:
                        async for chunk in response.content.iter_chunked(1024 * 32):
                            f.write(chunk)
                    print(f"Downloaded {file_path}")
                    return
                else:
                    print(f"Failed to download {url} with status code {response.status}")
                    return
        except aiohttp.ClientPayloadError as e:
            # This error often indicates the server closed the connection early
            # or there's a mismatch with Content-Length
            print(f"[Attempt {attempt}/{max_retries}] ClientPayloadError for {url}: {e}")
            if attempt == max_retries:
                print(f"Max retries reached. Skipping {url}...")
                return
        except Exception as e:
            # Catch any other network/connection errors
            print(f"[Attempt {attempt}/{max_retries}] Unexpected error for {url}: {e}")
            if attempt == max_retries:
                print(f"Max retries reached. Skipping {url}...")
                return


async def get_nass_case_link_by_number(
        session: ClientSession,
        case_num: str,
        case_year: str,
        psu: str) -> str:
    """
    Asynchronously fetches the NASS dataset link for a given Case Number, Year, and PSU.

    Args:
        session (ClientSession): An active aiohttp ClientSession.
        case_num (str): The Case Number to search for.
        case_year (str): The Case Year (e.g., '2015').
        psu (str): The PSU number.

    Returns:
        str: The URL to view the case or an error message.
    """
    viewer_root = "https://crashviewer.nhtsa.dot.gov/nass-cds"
    api_url = "https://crashviewer.nhtsa.dot.gov/LegacyCDS/CaseNum"

    # Simple validation (similar to ValidateCaseNum in JS)
    if not (case_num.isdigit() and case_year.isdigit() and psu.isdigit()):
        return "Invalid input. Case Number, Year, and PSU must be numeric."

    try:
        # Send async GET request to the API
        async with session.get(api_url, params={
            "caseNum": case_num,
            "caseYear": case_year,
            "psu": psu
        }) as response:

            if response.status == 200:
                data = await response.json()

                if data and "caseid" in data:
                    # Construct the viewer URL
                    url = f"{viewer_root}/CaseForm.aspx?xsl=main.xsl&CaseID={data['caseid']}"
                    return url
                else:
                    return "Case not found!"
            else:
                return f"Error: Server responded with status code {response.status}"

    except aiohttp.ClientError as e:
        return f"Error during request: {e}"


async def download_files_concurrently(links, dest_dir, max_concurrent=8):
    async with ClientSession() as session:
        sem = asyncio.Semaphore(max_concurrent)
        tasks = []
        for link in links:
            file_name = link.split('/')[-1]
            file_path = dest_dir / file_name
            if not file_path.exists():
                async def bound_download(link=link, file_path=file_path):
                    async with sem:
                        await download_file(session, link, file_path)
                tasks.append(asyncio.create_task(bound_download()))
        await asyncio.gather(*tasks)


async def parse_links(session: ClientSession,
                      url: str,
                      file_extension: Optional[str] ='.zip'):
    """
    Fetch all links on the page that match `file_extension`.
    """
    try:
        async with session.get(url) as response:
            if response.status == 200:
                soup = BeautifulSoup(await response.text(), 'html.parser')

                if isinstance(file_extension, str):
                    return [
                        urljoin(url, a['href'])
                        for a in soup.find_all('a', href=True)
                        if a['href'].lower().endswith(file_extension)
                    ]
                else:
                    return [
                        urljoin(url, a['href'])
                        for a in soup.find_all('a', href=True)
                    ]
            else:
                print(f"Failed to retrieve links from {url} (status code {response.status})")
                return []
    except Exception as e:
        print(f"Error parsing links from {url}: {e}")
        return []


async def download_nass(opt: Union[str, Path]):
    """Download all the EDR Reports from NASS Database."""
    opt = Path(opt)
    # If we see any existing files, assume it's already downloaded
    if any(opt.iterdir()):
        print("NASS data already downloaded.")
        return

    nass_url = "https://www.nhtsa.gov/file-downloads?p=nhtsa/downloads/NASS/EDR_Reports/"
    async with ClientSession() as session:
        links = await parse_links(session, nass_url)
        await download_files_concurrently(links, opt)
    extract_zip(opt)
    clean_folders(opt)


# async def download_nass_case_data(opt: Union[str, Path]):
#     """ Get NASS CASEID - Used to Cross Reference Website

#     """
#     opt = Path(opt)
#     # If we see any existing files, assume it's already downloaded
#     if any(opt.iterdir()):
#         print("NASS data already downloaded.")
#         return

#     nass_url = "https://www.nhtsa.gov/file-downloads?p=nhtsa/downloads/NASS/"
#     async with ClientSession() as session:
#         links = await parse_links(session, nass_url)
#         await download_files_concurrently(links, opt)
#     extract_zip(opt)
#     clean_folders(opt)


async def download_ciss(opth: Union[str, Path]):
    opth = Path(opth)
    # If we see any existing files, assume it's already downloaded
    if any(opth.iterdir()):
        print("CISS data already downloaded.")
        return

    main_url = "https://www.nhtsa.gov/file-downloads?p=nhtsa/downloads/CISS/CDR%20Files/"
    async with ClientSession() as session:
        # We look for folder links first (some sites have subfolders).
        folder_links = await parse_links(session, main_url, '/')
        print(folder_links)
        all_zip_links = []

        for folder in folder_links:

            #folder_url = main_url + folder
            zip_links = await parse_links(session, folder)

            if len(zip_links) == 1:
                all_zip_links.append(zip_links)
            elif len(zip_links) > 1:
                zip_links = [
                    ln for ln in zip_links
                    if "pdf" in str(urlparse(ln).path).lower()]
                if len(zip_links) == 1:
                    all_zip_links.append(zip_links[0])

            print(zip_links)
        await download_files_concurrently(all_zip_links, opth)

    extract_zip(opth)
    clean_folders(opth)


def clean_folders(pth: Union[str, Path]):
    """
    Flatten all PDFs in `pth` by moving nested PDFs to the root of `pth`
    and removing empty directories afterward.
    """
    pth = Path(pth).resolve()

    if not pth.exists():
        print(f"[ERROR] The path {pth} does not exist.")
        return

    print(f"[INFO] Cleaning folders in: {pth}")

    # 1. Move nested PDFs to the root of `pth`
    files_moved = 0
    for file_path in pth.rglob("*"):
        if file_path.is_file() and fnmatch.fnmatch(file_path.name.lower(), "*.pdf"):
            # Skip if already in the root directory
            if file_path.parent == pth:
                # Debug: Already in root
                continue

            # Create a destination that avoids collisions
            new_path = pth / file_path.name
            counter = 1
            while new_path.exists():
                new_path = pth / f"{file_path.stem}_{counter}{file_path.suffix}"
                counter += 1

            # Move the file
            try:
                shutil.move(str(file_path), str(new_path))
                files_moved += 1
                print(f"[MOVED] {file_path} -> {new_path}")
            except Exception as e:
                print(f"[ERROR] Failed to move {file_path} -> {new_path}, reason: {e}")

    if files_moved == 0:
        print(f"[INFO] No PDFs were moved. Check if no nested PDFs exist or if extensions differ.")

    # 2. Remove empty directories (deepest first)
    dirs_removed = 0
    for dir_path in sorted(pth.rglob("*"), key=lambda x: -len(str(x))):
        if dir_path.is_dir() and not any(dir_path.iterdir()):
            try:
                dir_path.rmdir()
                dirs_removed += 1
                print(f"[REMOVED] Empty directory: {dir_path}")
            except Exception as e:
                print(f"[ERROR] Failed to remove directory {dir_path}, reason: {e}")

    if dirs_removed == 0:
        print(f"[INFO] No empty directories removed.")

    print(f"[INFO] Done. Moved {files_moved} PDFs and removed {dirs_removed} empty directories.")







corr_text_path = "/home/wpierce/SimpleDDEX_backup/ddexsync/boilerplate/data_lims_text_corrections.txt"
corr_dict = {}
with open(corr_text_path, 'r') as ofile:
    corr_dict = {}
    for ln in ofile.readlines():
        data = ln.strip().split("|")
        corr_dict[data[0]] = data[1]


def remove_extra_spaces(stval: str):
    stval = re.sub("(?:\w)\s{2,}(?:\w)", " ", stval)
    for k, v in corr_dict.items():
        if k in stval:
            return stval.replace(k, v)
    if not isinstance(stval, str):
        raise ValueError("Input must be a string.")
    pattern = re.compile(r"^\-?(.{65}[a-zA-Z\"\(\)])(?:\s)([a-zA-Z\"\(\)].*)$")
    replacement = r"\1" + r"\2"
    return pattern.sub(replacement, stval)

def process_data_limitations(section_data, report: CDRReport):

    cur_text_group = None  # Stores active text group
    cur_subtopic = None    # Stores active subtopic

    # Assign generic Root subtopic in case a subtopic
    # does not immediately exist. If subtopic does exists, it will
    # overwrite the 'Root' subtopic.
    if cur_subtopic is None:
        cur_subtopic = CDRDataTopic(
            topic_name="Root")

    if len(section_data) > 1:
        for bidx, bullet_grouping in groupby(list(section_data),
                                                key=lambda x: (x['section']['bsub_section'],
                                                            x['section']['bidx'])):
            blist = list(bullet_grouping)
            blist = sorted(blist, key=lambda x: -x['aln']['y'])
            # print(f"LENGTH OF BLIST: {len(blist)} {blist[0]['section']['bsub_section']}")
            # Check if the start of a new CDRDataTopic (bold text with colon).
            if blist[0]['section']['bsub_section'] and blist[0]['section']['bold']:
                # If current topic does not have data, skip and overwrite
                # If CDRTopic exists, copy existing GroupText to Subtopic.
                if cur_subtopic.has_data():
                    if isinstance(cur_text_group, CDRGroupText):
                        copy_to_store = copy(cur_text_group)
                        cur_subtopic.text_groups.append(copy_to_store)

                        # Reset text group to None.
                        cur_text_group = None

                    # Copy current subtopic to the data limit subtopics.
                    copy_subtopic = copy(cur_subtopic)
                    report.data_limitations.subtopics.append(copy_subtopic)

                # Create/replace subtopic with new subtopic object.
                cur_subtopic = CDRDataTopic(
                    topic_name=remove_extra_spaces(blist[0]['str'][0]))

                if len(blist) > 1:
                    init_text = " ".join(
                        remove_extra_spaces(x['str'][0].strip())
                        for x in blist[1:])
                    data_text = CDRTextItem(
                        text=init_text,
                        b=blist[0]['section']['it'],
                        x=blist[0]['aln']['x'][0],
                        y=blist[0]['aln']['y'],
                        fid=report.font_size.get_level(blist[0]['aln']['v']))

                    cur_subtopic.texts.append(data_text)

                continue
            elif blist[0]['section']['bsub_section'] and not blist[0]['section']['bold']:

                # If an existing CDRGroupText is active, go ahead and copy completed
                # data to the current subtopic's text groups, and rest the cur_text_group
                # object.
                if isinstance(cur_text_group, CDRGroupText):
                    copy_to_store = copy(cur_text_group)
                    cur_subtopic.text_groups.append(copy_to_store)
                    cur_text_group = None

                group_heading = CDRTextItem(
                    text=remove_extra_spaces(blist[0]['str'][0].strip()),
                    b=blist[0]['section']['it'],
                    x=min(blist[0]['aln']['x']),
                    y=blist[0]['aln']['y'],
                    fid=report.font_size.get_level(blist[0]['aln']['v']))

                # Create a CDRGroupText object.
                cur_text_group = CDRGroupText(
                    group_heading=group_heading)

                # populare any initial texts as needed
                if len(blist) > 1:

                    init_text = " ".join(
                        remove_extra_spaces(x['str'][0].strip())
                        for x in blist[1:])

                    data_text = CDRTextItem(
                        text=init_text,
                        b=blist[0]['section']['it'],
                        x=min(blist[1:]['aln']['x']),
                        y=blist[0]['aln']['y'],
                        fid=report.font_size.get_level(blist[0]['aln']['v']))

                    cur_text_group.texts.append(data_text)
                continue

            if all(('str' in x and len(x['str']) == 1) for x in blist):
                combined_text = " ".join(remove_extra_spaces(x['str'][0].strip()) for x in blist)
                combined_text = re.sub("^-", "", combined_text)

                data_text = CDRTextItem(
                    text=combined_text,
                    b=blist[0]['section']['it'],
                    x=min(blist[0]['aln']['x']),
                    y=blist[0]['aln']['y'],
                    fid=report.font_size.get_level(blist[0]['aln']['v']))

                # If a text group is active, append the text data to current group.
                # Otherwise assign the data to current subtopic.
                if isinstance(cur_text_group, CDRGroupText):

                    # Detect indent changes that indicate break.
                    if not cur_text_group.is_break(data_text):
                        print(f"ADDING TEXT: {data_text} to {cur_text_group}")
                        cur_text_group.texts.append(data_text)
                    else:
                        # If break, add the text group to current subtopic,
                        print(f"BREAK: {data_text}")
                        copy_to_store = copy(cur_text_group)
                        cur_subtopic.text_groups.append(copy_to_store)
                        cur_text_group = None  # reset cur_text_group
                else:
                    cur_subtopic.texts.append(data_text)

    # If any CDRGroupText remains, add to current subtopic, and close
    # out final subtopic, to finalize DataLimitations model.
    if cur_text_group or any(cur_subtopic.texts):
        if isinstance(cur_text_group, CDRGroupText):
            copy_to_store = copy(cur_text_group)
            cur_subtopic.text_groups.append(copy_to_store)

        copy_subtopic = copy(cur_subtopic)
        report.data_limitations.subtopics.append(copy_subtopic)
    return report



def parse_table_fields(section_data, report: CDRReport):
    
    cur_page = None
    any_page_chart = False
    for bidx, bullet_grouping in groupby(list(section_data),
                                            key=lambda x: (x['section']['bsub_section'],
                                                           x['section']['bidx'],
                                                           x['section']['page'])):
        if cur_page != bidx[2]:
            cur_page = bidx[2]
            any_page_chart = False  # reset page chart on new page
            chart_active = False

            print(f"PAGE NUMBER = {cur_page}")


        # Generic series data exists on pages w/no charts.
        # pages, and horizontal series can exist on pages with charts.
        blist = list(bullet_grouping)
        blist = list(sorted(blist, key=lambda x: -x['aln']['y']))

        print("-" * 80)
        # Read fields from top of page

        # Group by similar x to identify a chart y-axis
        groups = group_items(
            blist,
            key_func=lambda item: item["aln"]["y"],
            similarity_func=similarity_func_by_x,
            tol=0.05
        )

        for k, vlnn in groups.items():
            vln2 = list(vlnn)
            #vln2 = list(sorted(vln, key=lambda x: -x['aln']['y']))

            # Skip over chart y-axis data
            if len(vln2) > 4:
                if all('numeric' in x
                        and len(x['numeric']) == 1
                        and 'str' not in x
                        for x in vln2):
                    chart_active = True
                    any_page_chart = True
                    print("&" * 100)
                    print("CHART ACTIVE:", chart_active)

                    continue
            # print("CHART ACTIVE:", chart_active)

            olines = []
            for ln in vln2:
                #print(ln, chart_active, 'numeric' in ln, len(ln['numeric']), 'str' not in ln)
                # Skip over x-axis if y-axis active.
                if (chart_active
                        and 'numeric' in ln
                        and len(ln['numeric']) > 5
                        and 'str' not in ln):
                    continue
                if (chart_active and 'str' in ln):
                    chart_active = False
                    print("CHART OFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF")
                    continue

                olines.append(ln)

            # Here we will extract generic field values
            if any_page_chart:
                decend = sorted(olines, key=lambda x: -x['aln']['y'])
                rows = []
                cur_row = []
                field_name = None
                for ln in decend:
                    if 'str' in ln and not 'numeric' in ln:
                        cur_row.append(ln)
                    elif 'str' in ln and 'numeric' in ln:
                        cur_row.append(ln)
                        rows.append(copy(cur_row))
                        cur_row.clear()
                CDRDataFrame()
                for row_it in rows:
                    if len(row_it) > 1:
                        field_name = " ".join(x['str'] for x in row_it)
                    else:
                        field_name = row_it[0]['str']
                    data = max([x for x in row_it if 'numeric' in x],
                               key=lambda x: len(x['numeric']))
                    crds = [CDRCoord(x=min(x['aln']['x']),
                                     y=x['aln']['y'])for x in row_it]
                    print(f"FIELD NAME: {field_name}: {data}")
                    data_series = CDRDataSeries(name=field_name,
                                                data=data,
                                                xy=CDRCoord.mean(crds))
                    


def parse_cdr_report(pdf_path: Union[str, Path]) -> CDRReport:
    """
    Parse the given PDF into a structured CDRReport.
    """
    if isinstance(pdf_path, str):
        pdf_path = Path(pdf_path)

    # 1. Parse filename with RID
    match = RID.search(pdf_path.stem)
    if not match:
        raise ValueError(f"Filename {pdf_path.stem} does not match CDR pattern!")

    font_size = FontSizes()
    outlines = []
    # # 4. Extract text lines with pdfminer-based PDFUtil (your code)
    pdf_util = PDFUtil(pdf_path)
    page_objects = list(pdf_util.extract_pages())  # each is GenLTPage(...)
    bidx = 0
    for idp, pg in enumerate(page_objects):
        ll = pg.group_lines_by_y()

        for k, v in ll.items():
            odict = defaultdict(list)

            res = [(v.b, str(v.txt).strip()) for v in sorted(v, key=lambda x: x.x)]

            # X Column position important for grouping operations,
            # Y mean for gen, and V for text height
            aln = {
                'x': [round(av.x, 2) for av in sorted(v, key=lambda x: x.x)],
                "v": mean([round(av.h, 2) for av in v]),
                "y": mean([round(av.y, 2) for av in v])
                }

            cur_bullent = {}
            odict['aln'] = aln
            has_bullet = False

            for ibold, r in res:
                is_subheading = False
                linee = re.match(r"(?P<bullet_heading>\-.*\:)|(?P<bullet>\-[A-Za-z\,\(\)\"\,].*)|(?P<heading>.*\:$)", r)

                floater = re.match(r"(?P<float2>[-]*[0-9]+\.[0-9]{2})|(?P<na>N/A)", r)
                ints = re.match(r"^(?P<ints>[-]*[0-9]+)+$", r)
                bools = re.match(r"^(?P<true>ON)|(?P<false>OFF)", r)
                if linee:
                    cur_bullent = {k: v for k, v in linee.groupdict().items() if v}
                    is_subheading = 'heading' in cur_bullent or 'bullet_heading' in cur_bullent # and len(cur_bullent['heading'].split(" "))
                    if 'bullet' in cur_bullent or is_subheading:
                        bidx += 1
                    has_bullet = 'bullet' in cur_bullent or 'bullet_heading' in cur_bullent

                if floater:
                    if floater.group('na'):
                        odict['numeric'].append(np.nan)
                    else:
                        odict['numeric'].append(float(r))
                elif ints:
                    odict['numeric'].append(int(r))
                elif bools:
                    if bools.group('true'):
                        odict['numeric'].append(True)
                    elif bools.group('false'):
                        odict['numeric'].append(False)
                else:
                    odict['str'].append(r)

                if cur_bullent:
                    odict['section'] = {
                        "it": has_bullet,
                        "bold": ibold,
                        "bsub_section": is_subheading,
                        "bidx": bidx,
                        "page": idp}

                odict['section'] = {
                    "it": has_bullet,
                    "bold": ibold,
                    "bsub_section": is_subheading,
                    "bidx": bidx,
                    "page": idp}
                font_size.add(odict['aln']['v'])

            if 'str' in odict:

                gf = CDRPageFooter.get_footer(odict['str'])
                if gf and gf.page is not None:
                    
                    # print(gf)
                    continue
                elif gf is not None:
                    print(f"ODICT: {odict}")

            outlines.append(odict)

    section_header = "Report Header"
    pg_dict = defaultdict(list)

    genid = None  # Placeholder for generic identifier
    for idx, gln in groupby(outlines, key=lambda x: (x['section']['page'], x['section']['bidx'])):

        olns2 = list(gln)
        groups = group_items(
            olns2,
            key_func=lambda item: item["aln"]["y"],      # or however you want to sort
            similarity_func=similarity_func_by_x,        # our function from above
            tol=0.05                                  # pass the relative tolerance
        )

        cur_solution = []
        misc_data = []

        print("-" * 80)
        for k, vln in groups.items():
            # Need to implement CDRDataSeries and CDRDataFrame here
            # this will allow for populating multiple columns with data
            # associated with similar field names.

            olns = list(vln)
            print(olns)

            # Evaluate isolated strings as potential field names.
            if all(('str' in o and not 'numeric' in o) for o in olns):
                if len(cur_solution) > 0:

                    # If the current y-pos is exceeds 3 line heights
                    # away from previous y-pos. Assume data is not related
                    # to same field, clear the solution to misc data.
                    if abs(cur_solution[-1]['aln']['y'] - olns[0]['aln']['y']) > olns[0]['aln']['v'] * 3:
                        while len(cur_solution) > 0:
                            misc_data.append(cur_solution.pop(0))

                cur_solution.extend(olns)

                continue

            elif len(cur_solution) > 0:
                field_names = group_strings_by_x_mixed(cur_solution)

                num_fieldnames = len(field_names['field_names'])
                if num_fieldnames > 0:
                    if all(len(x['numeric']) == num_fieldnames for x in olns):
                        df = pd.DataFrame([x['numeric'] for x in olns],
                                          columns=field_names['field_names'])
                        field_names['field_names'].clear()
                        cur_solution.clear()
                        continue
                    else:
                        while len(cur_solution) > 0:
                            misc_data.append(cur_solution.pop(0))
                        field_names['field_names'].clear()
                        # print(f"NON_solution field names: {field_names}")

            misc_data.extend(olns)

        if len(cur_solution) > 0:
            while len(cur_solution) > 0:
                misc_data.append(cur_solution.pop(0))

        # Group the remaining data by (font level, bullet_idx)
        for bidx, data_entry_grp in groupby(misc_data, key=lambda x: (font_size.get_level(x['aln']['v']), x['section']['bidx'])):
            data_entry_list = list(data_entry_grp)
            #print("SECTION-----------------")
            for dentry in data_entry_list:

                #print(f"DENTRY: {dentry} {font_size.get_level(dentry['aln']['v'])}")

                # Parse string for general identifier info.  If found, continue.
                if not isinstance(genid, GenericIdentifier):
                    genid = GenericIdentifier.parse(dentry['str'][0].strip())
                    if isinstance(genid, GenericIdentifier):
                        continue
                if 'str' in dentry and len(dentry['str']) == 1 and font_size.get_level(dentry['aln']['v']) == 0:
                    if not pg_dict[section_header]:
                        pg_dict[section_header].append(None)
                    section_header = dentry['str'][0]
                    print(f"NEW HEADER: {section_header}")

                    continue
                pg_dict[section_header].append(dentry)
        if not pg_dict[section_header]:
            pg_dict[section_header].append(None)

    print(font_size)
    report = CDRReport(generic_identifier=genid,
                       font_size=font_size)


    for header, section_data in pg_dict.items():
        print("HEADER", header)
        if "limitations" in header.lower():
            report = process_data_limitations(section_data, report)
        elif any(section_data):

            parse_table_fields(section_data, report)




def get_unique_years(pdfs: List[Path]):
    year_set = set([])
    for r in sorted(pdfs, key=lambda x: x.stem):
        res = RID.match(Path(r).stem)
        if res.group("year") not in year_set:
            year_set.add(res.group("year"))
            print(res)
            continue
        continue
    return year_set


if __name__ == "__main__":
    from tqdm import tqdm
    myfiles = Path("/mnt/chromeos/MyFiles/Downloads")
    cdr = myfiles.joinpath("cdr")
    ciss = cdr.joinpath("ciss")
    nass = cdr.joinpath("nass")

    cdr.mkdir(parents=True, exist_ok=True)
    ciss.mkdir(parents=True, exist_ok=True)
    nass.mkdir(parents=True, exist_ok=True)

    sas_case = cdr.glob("*.sas7bdat")

    # # Run the .sas script
    # for scase in sas_case:
    #     print(scase)

    #     with SAS7BDAT(str(scase), skip_header=False) as reader:
    #         df = reader.to_data_frame()
    #         print(df)

    #     sas_fmat = cdr.glob("PCSAS/*.sas7bdat")
    #     for s in sas_fmat:
    #         with SAS7BDAT(str(s), skip_header=False) as reader:
    #             df = reader.to_data_frame()
    #             print(df)
    #             for col in df.columns:
    #                 if "CASEID" in col:
    #                     print(df['CASEID'])

        # print(df.head())
        # sas_df = sas.sasdata2dataframe(table='newdata', libref='work')
        # print(sas_df.head())
            #for row in reader:
            #    print(row)
    #exit()
    # asyncio.run(download_ciss(ciss))
    # asyncio.run(download_nass(nass))

    pdfs = list(nass.glob("*.pdf"))
    pdfs.extend(list(nass.glob("*.PDF")))

    get_unique_years(pdfs)
    for r in tqdm(pdfs):

        samp = str(r)
        print(samp)

        res = parse_cdr_report(samp)

        break

    # for p in ["/mnt/chromeos/MyFiles/Downloads/cdr/nass/2013-48-037-v2.pdf",
    #  "/mnt/chromeos/MyFiles/Downloads/cdr/nass/2013-48-037-v3.pdf",
    #  "/mnt/chromeos/MyFiles/Downloads/cdr/nass/2013-48-037-v3-ROS.pdf",
    #  "/mnt/chromeos/MyFiles/Downloads/cdr/nass/2013-74-045-V1_ACM.pdf",
    #  "/mnt/chromeos/MyFiles/Downloads/cdr/nass/2013-78-069-V1_ACM.pdf",
    #  "/mnt/chromeos/MyFiles/Downloads/cdr/nass/2013-78-072-v1.pdf"]:
    #     res = RID.match(Path(p).stem)
    #     print(res)
    #     print(res.groupdict())
    #exit()

    # clean_folders(nass)

    # if not res:
    #     print(f"{r} did not match!!!")
    #     raise ValueError()
    # print(res.groupdict())
    # if "2000-81-150-v1" not in str(r.stem):
    #     print(r)

    #     continue
    # import json
    # reps = []
    # data_path = cdr.joinpath("raw_data.jsonl")
    # if not data_path.exists():
    #     data_path.touch()
    # else:
    #     with open(data_path, "r") as ofile:
    #         for ln in ofile.readlines():
    #             res = json.loads(ln)
    #             rep_n = CDRReport(**res)
    #             reps.append(Path(rep_n.filename).stem)
    # print(reps)
    # for r in tqdm(pdfs):
    #     if r.stem in reps:
    #         print(f"SKIPPING: {r.stem}")
    #         continue
    #     samp = str(r)
    #     print(samp)
    #     res = parse_cdr_report(samp)
    #     print(res)

    #     with open(data_path, "a") as ofile:
    #         ofile.write(res.model_dump_json() + "\n")
