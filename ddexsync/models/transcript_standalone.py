"""Transcript Base Model.

High-level extraction and processing of PDF deposition transcripts.

The page extractor uses pdfminer.six to extract lines of text from a
transcript. It has been tested on many various styles of transcripts,
including both single page, and 4-to-a-page formats horizontal/vertical
arrangements. The extraction process is designed for simplicity and
speed. It will NOT handle poorly ocr'd transcripts - while it can be
done, it would require a substantially more complex (slower) process.

While sixminer is not the fastest PDF parser, it has been found to
be the most reliable open-source package for parsing PDFs up to par
if not better than commercial packages. The extraction process has
been fine-tuned and optimized for speed and accuracy in the most
common deposition transcript formats. It can handle things like:

1. timestamps next to line numbers
2. page numbers located in various locations in the header footer.
3. appendix references at the end of the transcript.
4. cover pages that are either single or multiple pages.
5. 4-to-a-page formats with multiple pages missing line numbers.

Earlier versions required a more complex process with several
intermediate classes to handle the extraction process. Further,
the entire transcript had to first be extracted, then converted
to an intermediate format, and then processed for summarizaiton.
The current workflow relies on a page generator that yields pages
to `TranscriptPD` for processing, which has counters in place to
handle sending asynchronous requests to the Chat-GPT while it is
still processing.

The `TranscriptPD` class is designed to asynchronously parse a
deposition file, with focus on capturing the introduction first.
Once the introduction is captured, a checksum is created from the
filtered introduction text + userid. This checksum is considered the
`DepoID` which is unique. Therefore, if user previously upladed the
same deposition, in any format, it would be flagged as a duplicate
and user would be notified if they would like to proceed with the
duplicate.

If no checksum is found, a request is sent to Chat-GPT to extract
detailed case, attorney, deponent, information asynchonously. This
is done to avoid blocking, allowing more requests to be made as
chunks of question/answer pairs are parsed and also asynchronously
sent to Chat-GPT for summarization.

As soon as the CaseInfo information is returned, it is
cross-referenced with the user's 'DepoID' table to ensure that the
deponents name is not more than 80 percent match AND the deeposition
date is the same (a deponent can have multiple depositions on
different dates).
"""

import asyncio
import datetime
import io
import pathlib
import pickle
import re
from collections import defaultdict
from copy import deepcopy
from math import isclose
from typing import (AsyncIterator, Coroutine, Dict, Iterator, List, Optional,
                    Tuple, Union)

from fuzzywuzzy.process import extractOne, fuzz

from pdfminer.high_level import extract_pages
from pdfminer.layout import (LTChar, LTFigure, LTTextBox,
                             LTLine, LTTextLineHorizontal, LTAnno)
from pydantic import Field, PrivateAttr, model_validator

import logging
from ddexsync.models.base import BaseModelPD, Incrementer
from ddexsync.models.case import DepoID
from ddexsync.models.constructors import AttorneyPD, ExamRangePD, SummaryItemPD
from ddexsync.models.gpt import (CaseInfoPD, DDResponse, DetailedSummaryPD,
                                 ExamSummary, ExecSummaryPD, GPTResponse,
                                 Intro, QARequestPD, SummaryPD, TopicDetailPD)
from ddexsync.models.text import QADataPD, QAGroupPD, TextGroupPD, TextLinePD
from ddexsync.models.font import DocFonts, FontType
from ddexsync.parser_exceptions import (AttorneyReError, ExtraExamError,
                                        NoExamError, PageMismatchError)
from ddexsync.utils.langmod import calculate_word_validity
from ddexsync.utils.parser import LT, LTGroup, sort_pages
from statistics import mode


logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


APPENDIX = re.compile(
    r"(?<!\d:)(?P<page>\d+):(?P<line>(?:[1-9]|1[0-9]|2[0-5])(?:,(?:[1-9]|"
    r"1[0-9]|2[0-5]))*)(?:[;\s]+(?P<next_page>\d+):(?P<next_line>(?:[1-9]|"
    r"1[0-9]|2[0-5])(?:,(?:[1-9]|1[0-9]|2[0-5]))*))\b"
)

COMMENTER = re.compile(
    r"(?:^.*\b[A-Z\.]{2,}\s+)+((?P<witness>WITNESS|DEPONENT)|"
    r"(?P<comment>[A-Z]{2,})+)(?:\:.*$)"
)

EXAMINATION = re.compile(r"E[\s\-.]*[Xx][\s\-.]*[Aa][\s\-.]*[Mm][\s\-.]*[Ii][\s\-.]"
                         r"*[Nn][\s\-.]*[Aa][\s\-.]*[Tt][\s\-.]*[Ii][\s\-.]*[Oo][\s\-.]*[Nn]")

# ATTORNEY_RE = re.compile(r"(?:([\s·]*B[Yy]\s+)+)(?P<attorney>(?P<prefix>(?!VIDEO|THE WITNESS|COURT)[A-Z\.]{1,}[a-z\.]*)(?:[\s·]+)(?P<last_name>[A-Z\.\']{1,}[a-z\.\']*))")
EXAM_INDEX_RE = re.compile(r"(?i)(?:.*)(?P<examby>Examination By[\s·]+)*(?P<attorney>(?P<prefix>M[RrSs]+\.)(?:[\s·]+)((?P<first_name>[A-Z\.\']{1,}[a-z\.\'])[\s·])*(?P<last_name>[A-Z\.\']{1,}[a-z\.\']*)(?:[\s·]+))(?P<page_start>[0-9\,\s]+)$", re.MULTILINE)
ATTORNEY_RE = re.compile(r"(?i).*(?:([A-Z\s·\()]*B[Yy]\s+)+)(?P<attorney>(?P<prefix>(?!VIDEO|THE WITNESS|COURT)[A-Z][A-Za-z]{1,}|MR\.|MRS\.|MS\.)(?:[\s·]+)((?P<first_name>[A-Z\.\']{1,}[a-z\.\']*)[\s·]+)*(?P<last_name>[A-Z\.\']{1,}[a-z\.\']*)(?:[\:\)\s]+))$")
ATTORNEY_RE_NO_BY2 = re.compile(r".*(?P<attorney>(?P<prefix>A[tT].*|M[rR]\.?|M[sS]\.?|M[rRsS]\.?)(?:[\s·].*\b)(?P<last_name>[A-Z\.\']{1,}[a-z\.\'\·]*)(?=\:[\)·]?))")


def is_same_line2(first: LTChar, other: List[LTChar]) -> bool:
    """Check if the LT object is on the same line as another LT object."""
    oht = min(first.height, other.height)
    return isclose(first.y0, other.y0, abs_tol=oht * 0.1)


QA_RE = re.compile(
    r"(?P<question>^[\s·]*Q\.[\s\·]*.*$|^[\s·]*Q[\s\·]{2,}.*$)|"
    r"(?P<answer>^[\s·]*A\.[\s\·]*.*$|^[\s·]*A[\s\·]{2,}.*$)"
)
        

# def get_char_width_dict(lt: LTTextBox) -> Dict[str, float]:
#     if isinstance(lt, LTChar):
#         return {lt.get_text(): lt.width}
#     return {ch.get_text(): ch.width for ch in lt if isinstance(ch, LTChar)}

def convert_to_lt(line):
    """
    Yields one LT per '\n'-split line, always ending with '\n' except last.
    """
    ltext = line.get_text()
    if not ltext.strip():
        return
    cwid_list = [ch.width for ch in line if hasattr(ch, 'width')]
    cwid = max(cwid_list, default=6)
    split_lines = ltext.split('\n')
    n_lines = len(split_lines)
    h = line.height / n_lines if n_lines else line.height

    for i, txt in enumerate(split_lines):
        if not txt.strip():
            continue
        yield LT(
            x=line.x0,
            y=line.y0 + h * i,
            txt=txt + ('\n' if i < n_lines-1 else ''),
            char_wid=cwid,
            w=line.width,
            h=h
        )


# def convert_to_lt(line: LTTextBox) -> Iterator[LT]:
#     """ Converts pdfminer.six into ddexsync `LT` objects.

#     `LT` objects are line primitives that can be grouped into `LTGroup`
#     objects. Both of these objects have methods specifically for
#     accurately identifying line and page numbers, which is important,
#     in condensed (four-to-page) formats.

#     This function further splits all lines by `\n`, and interpolates new
#     bounding boxes by interpolating number of lines by height.
#     """
#     ltext = line.get_text()

#     if not ltext.strip():  # Handle empty or whitespace-only text
#         return

#     if isinstance(line, LTChar):
#         cwid = ltext.width
#     elif isinstance(line, (LTTextBox, LTTextLineHorizontal)):

#         cwid_list = [ch.width for ch in line if isinstance(ch, LTChar)]
#         cwid = mode(cwid_list)
#     else:
#         return
#         # ncnt = ltext.count('\n') + (1 if ltext and ltext[-1] != '\n' else 0)

#         # char_width_dict = 6


#     # Case of a single line
#     #if ncnt <= 1:
#     yield LT(
#         x=line.x0,
#         y=line.y0,
#         txt=ltext,
#         char_wid=cwid,
#         w=line.width,
#         h=line.height)
#     return  # Ends the generator.

#     # # Split lines by `\n`
#     # new_lines = ltext.split('\n')
#     # lht = (line.y1 - line.y0) / ncnt

#     # # Interpolate new y-coordinates based on overall height and number of lines
#     # for idl, ln_txt in enumerate(new_lines):

#     #     if not ln_txt.strip():  # Skip empty lines from splitting
#     #         continue
#     #     yield LT(
#     #         x=line.x0,               # Same left-align.
#     #         y=line.y0 + lht * idl,   # Interpolated y0.
#     #         txt=ln_txt,              # Original text.
#     #         char_wid=char_width_dict,
#     #         w=line.width,            # Same line width.
#     #         h=lht)                   # Same line height.


def quad_is_valid_sequence(quad_dpages):
    """Check if quad page numbers are in a recognized 4-up pattern."""
    if len(quad_dpages) != 4 or not all(isinstance(pg, int) for pg in quad_dpages):
        return False, None
    # Straight: [N, N+1, N+2, N+3]
    if (quad_dpages[1] == quad_dpages[0]+1 and
        quad_dpages[2] == quad_dpages[1]+1 and
        quad_dpages[3] == quad_dpages[2]+1):
        return True, 'straight'
    # N-shape (vertical): [N, N+2, N+1, N+3]
    if (quad_dpages[1] == quad_dpages[0]+2 and
        quad_dpages[2] == quad_dpages[0]+1 and
        quad_dpages[3] == quad_dpages[0]+3):
        return True, 'nshape'
    return False, None


def page_extractor(file_object: Union[pathlib.Path, str, io.IOBase]
                   ) -> Iterator[Tuple[LTGroup, bool]]:
    """
    Extract pages from a deposition PDF and robustly assign sequential
    page numbers, handling single cover/signature pages and 4-up quads.

    Yields (LTGroup page, is_single) where `is_single` indicates whether
    the document appears to be single-up overall (True) or contains any
    multi-quad pages (False).
    """
    last_quad_order = None
    last_quad_pages = None
    last_max_page = None
    last_pattern = None  # 'straight', 'nshape', or 'unknown'
    manual_page_counter = 0

    quad_buf: List[Dict[str, LTGroup]] = []
    page_buf: List[LTGroup] = []

    started = False
    is_single = True  # flipped to False once we see a 4-up

    for idp, page in enumerate(extract_pages(file_object)):
        logger.info(f"Extracting page {idp + 1}")

        lines = LTGroup([])
        page_quads: Dict[str, LTGroup] = {}

        # --- LT extraction ---
        for ltb in page:
            if isinstance(ltb, LTTextBox):
                for line in ltb:
                    if isinstance(line, (LTLine, LTTextLineHorizontal)) and not isinstance(line, LTAnno):
                        ltext = line.get_text()
                        if len(ltext.strip()) == 0:
                            continue
                        for sub_line in convert_to_lt(line):
                            # print(f"SUBLINE: {sub_line}")
                            lines.append(sub_line)
            elif isinstance(ltb, LTFigure):
                grps = defaultdict(list)
                idl = 1
                if not any(isinstance(ln, LTChar) for ln in ltb):
                    continue
                for ln in ltb:
                    if isinstance(ln, LTChar):
                        matched = False
                        for g in grps.values():
                            if is_same_line2(ln, g[0]):
                                g.append(ln)
                                matched = True
                                break
                        if not matched:
                            grps[idl].append(ln)
                            idl += 1
                for _, chars in grps.items():
                    ls = sorted(chars, key=lambda x: x.x0)
                    char_wids = [ch.width for ch in chars]
                    cwidth = mode(char_wids) if char_wids else 6
                    line_str = "".join([ln.get_text() for ln in ls])
                    x0, y0, x1, y1 = (
                        min(ch.x0 for ch in chars),
                        min(ch.y0 for ch in chars),
                        max(ch.x1 for ch in chars),
                        max(ch.y1 for ch in chars)
                    )
                    sub_line = LT(
                        x=x0, y=y0, txt=line_str,
                        w=x1 - x0, h=y1 - y0, char_wid=cwidth
                    )
                    lines.append(sub_line)

        # Check for end-of-file appendix
        if started:
            ref_cnt = sum(len(APPENDIX.findall(ln.txt)) for ln in lines)
            if ref_cnt > 20:
                logger.info("Reached appendix via appendix refs heuristic.")
                break

        # Process the page into quads
        page_quads = lines.process_page(False, page.width, page.height)

        # Early finish / appendix signal
        if isinstance(page_quads, str) and page_quads == "FINISHED":
            logger.info("Extra columns detected - reached appendix (FINISHED).")
            break

        if not isinstance(page_quads, dict) or len(page_quads) == 0:
            logger.debug("No quads returned from process_page; skipping.")
            continue

        # Track whether we saw a multi-quad page at all
        if len(page_quads) > 1:
            is_single = False

        quad_keys = list(page_quads.keys())
        quad_dpages = [page_quads[k].dpage for k in quad_keys]
        logger.debug(f"quad_keys={quad_keys}, quad_dpages={quad_dpages}")

        # --- 4-up de-dup normalization (fix the 'duplicate 367' bug) ---
        # If there are four quads and we have three unique numbers spanning a window of four,
        # enforce canonical mapping TL,BL,TR,BR to base..base+3.
        if len(quad_keys) == 4:
            non_none = [p for p in quad_dpages if p is not None]
            if len(non_none) == 4:
                uniq = sorted(set(non_none))
                # Window of four numbers should be 4 unique ints; if we only have 3 uniques and
                # the min..max span is exactly 3, we can infer the missing one.
                if (len(uniq) == 3) and (max(uniq) - min(uniq) == 3):
                    base = min(uniq)
                    expected = {'TL': base, 'BL': base + 1, 'TR': base + 2, 'BR': base + 3}
                    before = {k: page_quads[k].dpage for k in quad_keys}
                    for k in quad_keys:
                        if k in expected:
                            page_quads[k].dpage = expected[k]
                    after = {k: page_quads[k].dpage for k in quad_keys}
                    logger.debug(f"4-up normalize (dedup fix): before={before} -> after={after}")
                    quad_dpages = [page_quads[k].dpage for k in quad_keys]

        # --- Assign page numbers robustly ---
        detected = [v.dpage for v in page_quads.values() if v.dpage is not None]
        any_detected = len(detected) > 0
        max_detected = max(detected) if detected else None

        if len(page_quads) == 1 and all(v.dpage is None for v in page_quads.values()):
            # Single page, no explicit page number detected — assign manual
            manual_page_counter += 1
            only_quad = next(iter(page_quads.values()))
            only_quad.dpage = manual_page_counter
            logger.info(f"Manual page numbering: set dpage={manual_page_counter} on single quad")
        elif any_detected:
            # We have at least one detected page number on this PDF page
            if manual_page_counter is None:
                manual_page_counter = max_detected or 0
            elif max_detected and manual_page_counter < max_detected:
                manual_page_counter = max_detected
            logger.debug(f"Detected page numbers present; manual_page_counter={manual_page_counter}")
        elif len(page_quads) > 1 and all(v.dpage is None for v in page_quads.values()):
            # Multi-quad, none detected: assign sequentially to maintain continuity
            for k in quad_keys:
                manual_page_counter += 1
                page_quads[k].dpage = manual_page_counter
            logger.info(f"Manual page numbering (multi-quad): "
                        f"{ {k: page_quads[k].dpage for k in quad_keys} }")

        # --- 4-up sequence pattern logic (don't warn if everything is assigned) ---
        quad_valid, quad_pattern = quad_is_valid_sequence([page_quads[k].dpage for k in quad_keys])
        all_assigned = all(page_quads[k].dpage is not None for k in quad_keys)
        any_missing = any(page_quads[k].dpage is None for k in quad_keys)

        if all_assigned:
            last_quad_order = quad_keys.copy()
            last_quad_pages = [page_quads[k].dpage for k in quad_keys]
            last_max_page = max(last_quad_pages)
            last_pattern = quad_pattern if quad_valid else 'unknown'
            logger.debug(f"All quads assigned. last_pattern={last_pattern}, last_max_page={last_max_page}")
        elif quad_valid:
            last_quad_order = quad_keys.copy()
            last_quad_pages = [page_quads[k].dpage for k in quad_keys]
            last_max_page = max(pg for pg in last_quad_pages if pg is not None)
            last_pattern = quad_pattern
            logger.debug(f"Pattern recognized ({quad_pattern}). Seed for next quad.")
        else:
            # Try to infer missing quads when we have prior context
            if (last_quad_order and last_quad_pages and last_pattern and
                len(quad_keys) == 4 and all(page_quads[k].dpage is None for k in quad_keys)):
                base_n = last_quad_pages[-4] + 4
                if last_pattern == 'straight':
                    next_pages = [base_n, base_n + 1, base_n + 2, base_n + 3]
                elif last_pattern == 'nshape':
                    next_pages = [base_n, base_n + 2, base_n + 1, base_n + 3]
                else:
                    next_pages = [None] * 4
                for k, pg in zip(quad_keys, next_pages):
                    page_quads[k].dpage = pg
                last_quad_order = quad_keys.copy()
                last_quad_pages = next_pages.copy()
                if any(p is not None for p in next_pages):
                    last_max_page = max(p for p in next_pages if p is not None)
                logger.info(f"UPDATED PAGE QUAD NUMBERS: {dict(zip(quad_keys, next_pages))}")
            elif len(quad_keys) == 4 and any_missing:
                # Only warn if we *still* have missing numbers and can’t infer
                logger.warning("Unable to infer page numbers for this quad (some missing).")

        # Handle final partial quad (assign incrementally from last known max)
        if (
            len(quad_keys) > 0
            and any(page_quads[k].dpage is None for k in quad_keys)
            and last_max_page is not None
        ):
            for i, k in enumerate(quad_keys):
                if page_quads[k].dpage is None:
                    page_quads[k].dpage = last_max_page + 1 + i
            logger.info("FINAL PAGE ASSIGN: "
                        f"{ {k: page_quads[k].dpage for k in quad_keys} }")

        # --- Yield logic (sequential) ---
        if not started and any(v.dpage for v in page_quads.values()):
            started = True

        if not started and not page_quads:
            continue
        if started and not page_quads:
            break

        if not started:
            quad_buf.append(page_quads)

        if started and quad_buf:
            quad_buf.append(page_quads)
            page_buf = sort_pages(quad_buf)
            quad_buf.clear()
            while page_buf:
                out_page = page_buf.pop(0)
                logger.debug(f"Popping page from buffer: {out_page.dpage}")
                yield out_page, is_single
        elif started:
            sorted_q = sort_pages([page_quads])
            while sorted_q:
                out_page = sorted_q.pop(0)
                tpg = str(out_page)
                val = calculate_word_validity(tpg)
                if idp < 3 and val < 0.4 and len(tpg) > 300:
                    logger.warning(
                        f"Poor OCR detected {val}, which will affect exam attorneys."
                    )
                yield out_page, is_single

        # Buffer logic for very first pages (covers/singles)
        if not started and idp >= 8:
            logger.debug("No numbered quads detected in first 8 pages, "
                         "assuming single-up and assigning sequentially.")
            if sum(len(q) for q in quad_buf) == idp + 1:
                started = True
                for q in quad_buf:
                    if not isinstance(q, dict):
                        raise ValueError("Quad buffer not a dictionary.")
                    for pg in q.values():
                        if not isinstance(pg, LTGroup):
                            raise ValueError("Page not an LTGroup.")
                        manual_page_counter += 1
                        pg.dpage = manual_page_counter
                        yield pg, is_single
                quad_buf.clear()
            else:
                raise ValueError("Page Numbers not Detected!")

# def page_extractor(file_object: Union[pathlib.Path, str, io.IOBase]
#                    ) -> Iterator[Tuple[LTGroup, bool]]:
#     """Parse a deposition PDF using the Sixminer method.

#     This method extracts pages from a PDF file, and identifies line numbers
#     and page numbers associated with OCR PDFs of deposition transcripts.
#     It automatically filters out the extraneous text from headers and
#     footers, and stops when it reaches and appendix of the end of file.

#     This is used in conjunction with the `TranscriptPD` class, which further
#     processes the transcript, by identifying the introduction and exam
#     sections.
#     """
#     # Track last page quad order
#     last_quad_order = None
#     last_quad_pages = None
#     last_max_page = None
#     manual_page_counter = None

#     quad_buf = []
#     page_buf = []

#     started = False

#     manual_page = False
#     is_single = True

#     for idp, page in enumerate(extract_pages(file_object)):
#         logger.info(f"Extracting page {idp + 1}")

#         lines = LTGroup([])
#         page_quads = {}

#         for ltb in page:
#             print(f"LTB: {ltb}")
#             # Supports both LTTextBox and LTFigure now.
#             if isinstance(ltb, LTTextBox):
#                 for line in ltb:
#                     if isinstance(line,
#                                   (LTLine, LTTextLineHorizontal)) and not isinstance(line, LTAnno):
#                         ltext = line.get_text()
#                         if len(ltext.strip()) == 0:
#                             continue

#                         for sub_line in convert_to_lt(line):
#                             print(f"CONVERTING TO LINE: {sub_line}")
#                             lines.append(sub_line)

#             elif isinstance(ltb, LTFigure):

#                 grps = defaultdict(list)
#                 idl = 1
#                 if not any(isinstance(ln, LTChar) for ln in ltb):
#                     continue

#                 for ln in ltb:
#                     if isinstance(ln, LTChar):
#                         matched = False
#                         for g in grps.values():
#                             if is_same_line2(ln, g[0]):
#                                 g.append(ln)
#                                 matched = True
#                                 break
#                         if not matched:
#                             grps[idl].append(ln)
#                             idl += 1

#                 for ln, chars in grps.items():
#                     ls = sorted(chars, key=lambda x: x.x0)
#                     # char_wids = {ch.get_text(): ch.width for ch in chars}
#                     char_wids = [ch.width for ch in chars]
#                     if len(char_wids) > 0:
#                         cwidth = mode(char_wids)
#                     else:
#                         char_wids = 6
#                     line_str = "".join([ln.get_text() for ln in ls])

#                     x0, y0, x1, y1 = (
#                         min(ch.x0 for ch in chars),
#                         min(ch.y0 for ch in chars),
#                         max(ch.x1 for ch in chars),
#                         max(ch.y1 for ch in chars))

#                     sub_line = LT(
#                         x=x0,
#                         y=y0,
#                         txt=line_str,
#                         w=x1 - x0,
#                         h=y1 - y0,
#                         char_wid=cwidth)
#                     lines.append(sub_line)
#                 # print(lines)

#         # for lnum, lngroup in lines.group_lines_by_y().items():
#         #     print(lngroup.lines)
#         # print(f"LINES: {lines}")

#         # Check if appendix reached.
#         if started:
#             ref_cnt = sum(len(APPENDIX.findall(ln.txt)) for ln in lines)
#             if ref_cnt > 20:
#                 logger.info("Reached appendix.")
#                 break

#         page_quads = lines.process_page(False, page.width, page.height)

#         if len(page_quads) == 1 and all(v.dpage is None for v in page_quads.values()):
#             if manual_page_counter is None:
#                 manual_page_counter = 1
#             else:
#                 manual_page_counter += 1
#             only_quad = next(iter(page_quads.values()))
#             only_quad.dpage = manual_page_counter
#             logger.info(f"Manual page numbering: set dpage={manual_page_counter} on single quad")

#         # print(f"PAGE QUADS: {page_quads}")

#         if isinstance(page_quads, str) and page_quads == "FINISHED":
#             logger.info("Extra columns detected - reached appendix.")
#             break

#         if page_quads:
#             if any([v.dpage for v in page_quads.values()
#                     if v.dpage is not None]):
#                 logger.debug(
#                     f"Quad Pages: {[v.dpage for v in page_quads.values()]}")
#             if len(page_quads) > 1:
#                 is_single = False

#         # --- Begin Page Number Inference for Multi-Quad Pages
#         quad_keys = list(page_quads.keys())
#         quad_dpages = [page_quads[k].dpage for k in quad_keys]

#         # Use global or outer-scope variables:
#         # last_quad_order, last_quad_pages, last_pattern

#         quad_valid, quad_pattern = quad_is_valid_sequence(quad_dpages)
#         if quad_valid:
#             # This is a good 4-up sequence, remember it.
#             last_quad_order = quad_keys.copy()
#             last_quad_pages = quad_dpages.copy()
#             last_max_page = max(quad_dpages)
#             last_pattern = quad_pattern
#         else:
#             # Try to infer only if pattern is established, all dpages are missing, and 4 keys
#             if (last_quad_order and last_quad_pages and last_pattern and
#                 len(quad_keys) == 4 and all(page_quads[k].dpage is None for k in quad_keys)):
#                 base_n = last_quad_pages[-4] + 4
#                 if last_pattern == 'straight':
#                     # [N, N+1, N+2, N+3]
#                     next_pages = [base_n, base_n+1, base_n+2, base_n+3]
#                 elif last_pattern == 'nshape':
#                     # [N, N+2, N+1, N+3]
#                     next_pages = [base_n, base_n+2, base_n+1, base_n+3]
#                 else:
#                     next_pages = [None] * 4

#                 for k, pg in zip(quad_keys, next_pages):
#                     page_quads[k].dpage = pg
#                 last_quad_order = quad_keys.copy()
#                 last_quad_pages = next_pages.copy()
#                 last_max_page = max(next_pages)
#                 print(f"UPDATED PAGE QUAD NUMBERS: {dict(zip(quad_keys, next_pages))}")
#             else:
#                 # Can't infer: leave as-is, but optionally log a warning
#                 print("WARNING: Unable to infer page numbers for this quad.")
#         # --- End Page Number Inference
        
#         # If this is the last page (likely a partial quad), assign page numbers incrementally
#         if (
#             len(quad_keys) > 0
#             and any(page_quads[k].dpage is None for k in quad_keys)
#             and last_max_page is not None
#         ):
#             # Figure out how many were left (e.g., 1, 2, or 3 subpages)
#             remaining = len([k for k in quad_keys if page_quads[k].dpage is None])
#             # Assign page numbers incrementally from last_max_page + 1
#             # Find the correct order (use quad_keys order, or whatever matches your display)
#             for i, k in enumerate(quad_keys):
#                 if page_quads[k].dpage is None:
#                     page_quads[k].dpage = last_max_page + 1 + i
#             print(f"FINAL PAGE ASSIGN: {dict((k, page_quads[k].dpage) for k in quad_keys)}")


#         if not started and any(v.dpage for v in page_quads.values()):
#             started = True
#         if not started and not page_quads:
#             continue
#         if started and not page_quads:
#             break

#         if not started:
#             quad_buf.append(page_quads)

#         # Keep 'if' here.
#         if started and quad_buf:
#             quad_buf.append(page_quads)
#             page_buf = sort_pages(quad_buf)
#             quad_buf.clear()  # Clear the buffer to avoid re-processing
#             while page_buf:
#                 page = page_buf.pop(0)
#                 logger.debug(f"Popping page from buffer: {page.dpage}")
#                 yield page, is_single
#         elif started:

#             if manual_page:
#                 if len(page_quads) > 1:
#                     raise PageMismatchError(value=page_quads)
#                 for pg in page_quads.values():
#                     pg.dpage = idp + 1
#             sorted_q = sort_pages([page_quads])
#             while sorted_q:
#                 page = sorted_q.pop(0)
#                 tpg = str(page)
#                 val = calculate_word_validity(str(page))
#                 if idp < 3 and val < 0.4 and len(tpg) > 300:
#                     logger.warning(
#                         f"Poor OCR detected {val}, which will affect "
#                         "exam attorneys.")
#                 yield page, is_single

#         if not started and idp >= 8:
#             logger.debug("No pages, idp==4, checking single page.")

#             if sum(len(q) for q in quad_buf) == idp + 1:
#                 manual_page = True
#                 logger.debug("Single page layout, assuming pdf page numbers.")
#                 started = True
#                 for idq, q in enumerate(quad_buf):
#                     # print(f"QUAD BUF: {idq}, {q}")
#                     if not isinstance(q, dict):
#                         raise ValueError("Quad buffer not a dictionary.")
#                     if isinstance(q, dict):
#                         for pg in q.values():
#                             if not isinstance(pg, LTGroup):
#                                 raise ValueError("Page not an LTGroup.")
#                             pg.dpage = idq + 1
#             else:
#                 raise ValueError("Page Numbers not Detected!")


# from dataclasses import dataclass, field
class ExamStat(BaseModelPD):
    attorney_re: str = Field(...)
    start_page: int = Field(...)

    def __lt__(self, other: 'ExamStat'):
        return self.start_page < other.start_page

    def isclose(self, other: 'ExamStat', tol=4):
        return abs(self.start_page - other) > tol

    def nearest(self, listing: List['ExamStat']) -> 'ExamStat':
        """Find which page index is closes on other list."""
        return min(listing, key=lambda x: abs(self.start_page - x.start_page))

    def is_line_mat(self, ln: TextLinePD, thresh=90):
        return fuzz.partial_ratio(self.attorney_re, ln.text) > thresh

    @classmethod
    def fuzzy_attorney_line_match(cls,
                                  page,
                                  listing: List['ExamStat'],
                                  ln: TextGroupPD = None,
                                  tol=1) -> 'ExamStat':
        if len(listing) == 0:
            return None
        if len(listing) == 1:
            res = listing[0]
        else:
            res = min(listing, key=lambda x: abs(x.start_page - page))

        dif = (res.start_page - page)
        if ln is None:
            return dif

        if dif < tol and res.is_line_mat(ln):
            return cls(res.attorney_re, page)
        return None


class TranscriptStats(BaseModelPD):
    """Parsing tracker.

    The tracker checks for unusual features during the parsing process.
    """
    path: str = Field(...)
    qs: int = Field(default=0)
    ans: int = Field(default=0)
    q_enabled: bool = Field(default=False)
    cur_page: int = Field(default=0)
    exam_index: List[ExamStat] = Field(default_factory=list)
    exams: List[ExamStat] = Field(default_factory=list)
    full: bool = Field(default=True)
    wcount: int = Field(default=0)
    errors: Optional[str] = Field(default_factory=list)
    exam_res: List[TextLinePD] = Field(default_factory=list)
    exam_ind_res: List[TextLinePD] = Field(default_factory=list)
    att_res: List[TextLinePD] = Field(default_factory=list)
    pre_exam_qas: List[TextLinePD] = Field(default_factory=list)
    att_reg: re.Pattern = Field(default_factory=lambda: ATTORNEY_RE_NO_BY2)

    class Config:
        extra = "allow"  # Allow extra fields

    @property
    def exam_found(self) -> bool:
        return len(self.exams) > 0

    @property
    def is_first_exam(self) -> bool:
        """We get through three full question and answers."""
        return self.qs >= 4 and self.ans == 4 and not self.exam_found

    def attorney_pages(self):
        return [ex.start_page for ex in self.exam_index]

    def attorney_names(self):
        return [ex.attorney_re for ex in self.exam_index]

    def verify_id(self, att_name: str, page: int, thresh=80) -> str:
        """Verify an attorney name at specific page.

        If an examination index is not provided, skip this.
        """
        if not any(self.attorney_names()):
            return "CannotVerify"

        result = ExamStat(att_name, page).nearest(self.exam_res)
        if result.isclose():
            rat = fuzz.partial_ratio(att_name, result.attorney_re)
            if rat >= thresh:
                logger.info(f"verified {att_name} exam ({page}) with "
                            f"index ({result.start_page}).")
                return "Verified"
            if not rat > thresh:
                logger.debug("page is within tolerance, but exam page off."
                             f" {att_name} was not found of current list.")
                return "MismatchedID"
        res = extractOne(att_name, [x.lower() for x in self.attorney_names()],
                         scorer=fuzz.partial_ratio, score_cutoff=thresh)
        if not res:
            logger.debug(f"possible mismatched id. {att_name} was not "
                         f"found of current list.")
            return "MismatchedID"
        else:
            return "WrongAttorneyIndex"

    def add_exam(self, ln: TextLinePD):
        mat = self.att_reg.finditer(ln.text)

        for m in mat:
            if m:
                estat = ExamStat(
                    attorney_re=m.group("attorney"),
                    start_page=int(self.cur_page)
                )
                self.exams.append(estat)
                self.att_reg = ATTORNEY_RE

    def check_exam_refs(self):
        """ Check
        """
        if len(self.exam_index) > 0:
            for ei in self.exam_index:
                found = False
                for ex in self.exams:

                    # Give 4 page of tolerance
                    if ex.start_page - 4 < ei.start_page < ex.start_page + 4:
                        found = True
                        if found:
                            break
                if not found:
                    err = ExtraExamError(
                            f"Missing indexed exam: {ei.start_page}), "
                            f"Attorney: {ei.attorney_re}"
                        )
                    self.errors.append(err)
                    return err

    def parse_line(self, ln: 'TextLinePD'):

        if not ln.line_num:
            return

        self.wcount += len(ln.clean_text())

        if not self.exam_found:
            imat = EXAM_INDEX_RE.finditer(ln.text)

            for mat in imat:
                if mat:
                    self.exam_ind_res.append(ln)
                    ps = [v.strip()
                          for v in mat.group("page_start").strip().split(',')
                          if len(v.strip()) > 0]
                    for ees in ps:
                        for es in [int(ev) for ev in ees.split(' ')
                                   if len(ev) > 0 and ev.isnumeric()]:
                            if es >= ln.page + 1:
                                estat = ExamStat(
                                    attorney_re=mat.group("attorney"),
                                    start_page=int(es)
                                )
                                self.exam_index.append(estat)

            if not ln.line_num:
                return
            # qa_mat = QA_RE.match(ln.text)
            qa_mat = ln.patterns
            #print(ln.text)

            if qa_mat.is_new_question:
                if (len(self.pre_exam_qas) == 0 and self.q_enabled
                        or self.qs > self.ans + 1):
                    self.pre_exam_qas = [ln]
                    self.qs = 1
                    self.ans = 0
                else:
                    self.qs += 1
                    self.pre_exam_qas.append(ln)
                    self.q_enabled = True
            if qa_mat.is_new_answer:
                if self.q_enabled:
                    self.q_enabled = False
                    self.ans += 1
                    self.pre_exam_qas.append(ln)
                elif self.exam_found:
                    self.q_enabled = False

            if qa_mat.is_new_question or qa_mat.is_new_answer:
                if self.exam_found:
                    self.att_reg = ATTORNEY_RE
            # if qa_mat:
            #     #logger.debug(f"qa_mat found in {ln.text}")
            #     logger.debug(f"Qs found={self.qs}, As found: {self.ans}")

            #     if qa_mat.group('question'):
            #         if (len(self.pre_exam_qas) == 0 and self.q_enabled
            #                 or self.qs > self.ans + 1):
            #             self.pre_exam_qas = [ln]
            #             self.qs = 1
            #             self.ans = 0
            #         else:
            #             self.qs += 1
            #             self.pre_exam_qas.append(ln)
            #             self.q_enabled = True

                # elif qa_mat.group('answer'):
                #     if self.q_enabled:
                #         self.q_enabled = False
                #         self.ans += 1
                #         self.pre_exam_qas.append(ln)
                #     elif self.exam_found:
                #         self.q_enabled = False

            elif self.q_enabled and not self.exam_found:
                self.pre_exam_qas.append(ln)

        elif len(self.exam_index) > 0:
            new_att = ExamStat.fuzzy_attorney_line_match(
                self.cur_page, self.exam_index, ln
                )
            if new_att and new_att.attorney_re != self.exams[-1].attorney_re:
                return new_att


class TranscriptPD(BaseModelPD):
    """Represents a deposition transcript and a summary."""

    depo_id: Optional[DepoID] = Field(
        default=None,
        description="Transcript ID")
    exams: List[ExamRangePD] = Field(
        default_factory=list,
        description="List of exam ranges."
    )
    intro: Intro = Field(
        default_factory=Intro,
        description="Introduction."
    )
    qas: QAGroupPD = Field(
        default_factory=QAGroupPD,
        description="All the question and answer groups."
    )
    case_info: Optional[CaseInfoPD] = Field(
        default=None,
        description="Case information."
    )
    summaries: List[SummaryPD] = Field(
        default_factory=list,
        description="List of summary chunks."
    )
    topics: List[TopicDetailPD] = Field(
        default=None,
        description="Executive summary."
    )
    date_summarized: datetime.datetime = Field(
        default=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        description="Date of summary generation."
    )
    gpt_log: List[GPTResponse] = Field(
        default_factory=list,
        description="list of GPTResponse metadata associated with summary."
    )

    _intro: bool = PrivateAttr(True)
    _exam_magic: bool = PrivateAttr(False)
    _request: Optional[QARequestPD] = PrivateAttr(default=None)
    _current_qa_type: str = PrivateAttr("None")
    _is_single: bool = PrivateAttr(False)
    _ts: TranscriptStats = PrivateAttr(None)
    _no_req: bool = PrivateAttr(False)
    _exam_mag_cache: List[TextLinePD] = PrivateAttr(default_factory=list)
    _indent_exam_att: int = PrivateAttr(None)

    def __post_init__(self):
        """Post initialization."""
        # Incrementer.reset_all()  # Reset all incrementers
        self._intro = True

    @model_validator(mode='after')
    def validate_fields(self):
        """
        Validates that all required fields are present and not empty.
        """
        # Check if all fields are None or empty
        if (
            self.depo_id is None and len(self.exams) == 0
            and len(self.intro) == 0 and len(self.qas) == 0
            and (self.case_info is None or self.case_info.is_empty())
            and len(self.summaries) == 0 and self.topics is None
        ):
            return self  # Empty object, skip further validation

        # Validate required fields
        errors = []

        if not self.exams:
            errors.append("Exams are required.")
        if not self.intro:
            errors.append("Introduction is required.")
        if not self.qas:
            errors.append("QAs are required.")
        if not self.summaries:
            errors.append("Summaries are required.")
        if not self.topics:
            errors.append("Topics are required.")

        if errors:
            error_message = " | ".join(errors)
            logger.error(f"Validation errors: {error_message}")
            raise ValueError(error_message)

        return self

    def validate_for_s3(self):
        """
        Run the same validation checks before uploading to S3.
        Call this method before invoking the S3 upload.
        """
        logger.info("Validating TranscriptPD before uploading to S3.")
        self.validate_fields()
        logger.info("Validation passed.")

    @classmethod
    async def iterline(cls,
                       file_object: Union[pathlib.Path, pathlib.PurePath,
                                          str, io.IOBase]
                       ) -> AsyncIterator[TextLinePD]:
        """Iterate over the lines of a deposition file asynchronously."""
        try:
            for page, is_single in page_extractor(file_object):
                for ln in TextLinePD.iterline(page):
                    # print(ln.__repr__())
                    await asyncio.sleep(0.01)  # Allow other tasks to run
                    yield ln, is_single
        except ValueError as e:
            yield e, False

    @property
    def exam(self) -> Optional[ExamRangePD]:
        """Get the current exam range object."""
        if len(self.exams) == 0:
            return None
        return self.exams[-1]

    @property
    def exam_attorney(self) -> Optional[str]:
        """Get the current attorney name."""
        if len(self.exams) == 0:
            return None
        return self.exams[-1].attorney_name

    @property
    def short_case_summary(self) -> Dict[str, str]:
        """Get the short info.

        Includes case name, deponent, deposition date, and attorneys present.
        """
        assert isinstance(self.case_info, CaseInfoPD)
        # Need to get_attorney_short_info from CaseInfoPD instead of CaseInfoID
        atts = self.case_info.get_attorney_short_info()
        return {
            "case_name": self.case_info.case.abbrev_name,
            "deponent": self.case_info.deponent.full_name,
            "deposition_date": self.case_info.deponent.depo_date.isoformat(),
            "attorneys_present": atts,
            "parties": [party.party_and_name
                        for party in self.case_info.parties]
        }

    @property
    def user_id(self) -> str:
        """Get the user ID."""
        return "wpierce"

    def qaid_max(self) -> int:
        """Transcript maximum qaid."""
        return max([q.qaid for q in self.qas.qas])

    def get_line_range(self, start_qaid: int,
                       end_qaid: int) -> TextGroupPD:
        """Get sorted lines for qaid range."""
        lines = None
        max_qa = self.qaid_max()
        if start_qaid <= max_qa and end_qaid > max_qa:
            end_qaid = max_qa
        elif start_qaid > max_qa:
            print(start_qaid)
            #raise ValueError("Start qaid exceeds provided range.")
            return None

        for qa in sorted(self.qas.qas, key=lambda x: x.qaid):
            # If qa.qaid is within the range, include its lines
            if start_qaid <= qa.qaid <= end_qaid:
                if lines is None:
                    lines = qa.sorted_lines()
                else:
                    lines.extend(qa.sorted_lines())
            # If we've passed the end_qaid, stop looping
            elif qa.qaid > end_qaid:
                break
        if max_qa < start_qaid:
            # raise ValueError(f"start_qaid {start_qaid} exceeds max {max_qa}")
            logger.error(f"start_qaid {start_qaid} exceeds max {max_qa}")

        return lines

    def get_attorney_from_string(self, att_name: str,
                                 thresh: int = 65) -> Optional[AttorneyPD]:
        """Get the exam attorney based on the attorney name.

        In this function, we can implement
        """
        # logger.debug(f"Looking up attorney from string {att_name}.")
        att_options = [att.last_name.lower()
                       for att in self.case_info.attorneys]

        res = extractOne(att_name.lower(), att_options,
                         scorer=fuzz.partial_ratio, score_cutoff=thresh)
        if not res:
            att_options = [att.first_name.lower()
                           for att in self.case_info.attorneys]
            res = extractOne(att_name.lower(), att_options,
                             scorer=fuzz.partial_ratio,
                             score_cutoff=thresh)
            if not res:
                return None

            for att in self.case_info.attorneys:
                if att.first_name.lower() == res[0]:
                    return att
        else:
            for att in self.case_info.attorneys:
                if att.last_name.lower() == res[0]:
                    return att

    def update_exam_attorneys(self):
        """Update the exam attorneys based on the populated case info.

        Also add the attorney salutation to the case info object attorney list,
        if not already added.
        """
        # logger.debug("Updating exam attorneys based on populated case info.")
        for exam in self.exams:
            att_pd = self.get_attorney_from_string(exam.attorney_name)

            if att_pd:
                exam.attorney_id = att_pd
                exam.attorney_last_name = att_pd.last_name
                att_pd.salutation = exam.attorney_salutation
        if len(self.exams) > 0:
            self._request.update_existing_attorneys(self.exams,
                                                    self.case_info.attorneys)

    def check_attorney_summary(self, summ: SummaryItemPD) -> Optional[str]:
        """Check if the attorney name is in the summary."""
        for att in self.exams:
            att.qaid_start <= summ.start_qaid <= att.qaid_end
            att.attorney_name
            summ.attorney_name

    def new_qa(self):
        """Create a new question and answer pair."""
        # Add the current populated question and answer pair to the list.
        self.qas.new_qa()

    def append_summary(self, summary: SummaryPD):
        """Append a summary to the list."""
        self.summaries.append(summary)
        self.summaries.sort(key=lambda x: x.start_qaid)

    def process_summaries(self) -> DetailedSummaryPD:
        """Process the summaries once all summary chunks are collected.

        This is the standalone version that iterates through the AttorneyPD
        objects in the CaseInfoPD object to get the nearest matching AttorneyPD
        object to the given attorney name provided by ChatGPT in the summary.
        """

        def overlaps(new_item: SummaryItemPD,
                     merged_summaries: List[SummaryItemPD]):
            """Check if the new summary item overlaps with any existing."""
            if len(merged_summaries) == 0:
                return False
            for summ in merged_summaries:
                if (new_item.start_qaid <= summ.start_qaid
                        <= new_item.end_qaid):
                    return True
            return False

        ds = DetailedSummaryPD(
            depo_hash=self.intro.depo_hash,
            case_background=self.short_case_summary)
        logger.debug("Creating DetailedSummaryPD")

        # Get non-overlapping summaries.
        merged_summaries = []
        logger.info(f"Number of self.summaries: {len(self.summaries)}")
        # logger.info(f"Number of self.topics: {len(self.topics)}")

        for summary in sorted(self.summaries, key=lambda x: x.start_qaid):
            logger.info(
                f"Number of summary.summaries: {len(summary.summaries)}")
            for summ in sorted(summary.summaries, key=lambda x: x.start_qaid):
                if not overlaps(summ, merged_summaries):
                    merged_summaries.append(summ)

        logger.info(f"Number of merged summaries: {len(merged_summaries)}")
        msums = iter(merged_summaries)
        cur_summary = None

        for id_exam, ex in enumerate(self.exams):
            print(f"EXAM - {ex.attorney_name} {ex.qaid_start} to "
                  f"{ex.qaid_end}"
                  )
            sums = []
            att_id = ex.attorney_name
            while True:
                # If previous summary overlap, set previous summary
                # as the current summary.
                if cur_summary is not None:
                    summary = cur_summary
                    cur_summary = None
                else:
                    try:
                        summary = next(msums)
                    except StopIteration:
                        break
                # assert isinstance(summary, SummaryItemPD)
                if ex.qaid_end < summary.start_qaid:
                    print(f"SUMMARY END QAID: {summary.end_qaid}")
                    print("-" * 100)
                    cur_summary = summary
                    break
                else:
                    sums.append(summary)

            # summary_listing = list(sums)
            summary_listing = sums
            logger.info(f"Processing exam {att_id}.")
            logger.info(f"Summary count: {len(summary_listing)}")

            clients = []

            # Get closest matching AttorneyPD object for the given name
            att_mat = sorted(
                [(att.fuzz_ratio(att_id), att) for att in
                 self.case_info.attorneys], key=lambda x: -x[0])[0][1]

            # if att_mat is not None:
            assert isinstance(att_mat, AttorneyPD)
            for att_client in att_mat.client_representation:
                clients.append(att_client.abbrev_name())

            if att_mat and len(clients) == 0:
                att_name = att_mat.full_name
            elif att_mat and len(clients) > 0:
                att_name = f"{att_mat.full_name} ({', '.join(clients)})"
            exam_summ = ExamSummary(
                attorney_name=att_name,
                exam_id=id_exam,
                summaries=SummaryPD(
                    schema_type="summary",
                    summaries=summary_listing)
            )
            logger.debug(
                f"Adding exam {att_name},"
                f"summary count={len(exam_summ.summaries.summaries)}")
            # logger.debug(f"Exam Summary: {exam_summ}")
            # append the exam summary to the detailed summary object.
            ds.exams.append(exam_summ)
        return ds

    def get_last_full_qa(self) -> Optional[QADataPD]:
        """Get the last full question and answer pair."""
        return self.qas.last_full_qa()

    def find_attorney(self, line: TextLinePD) -> Optional[Dict[str, str]]:
        """Look for the attorney in the line."""
        new_exam_att = None
        if (isinstance(line, TextLinePD)
                and isinstance(self._ts, TranscriptStats)):
            #ln = line.text
            ln = line
            new_exam_att = self._ts.parse_line(line)
        elif isinstance(line, str):
            ln = line

        # if new_exam_att:
        #     mat = ATTORNEY_RE_NO_BY2.finditer(new_exam_att)
        # else:
        #     mat = ATTORNEY_RE_NO_BY2.finditer(ln)
        

        ln
        print(f"LINE: {str(ln)}")
        if mat:
            
            for m in mat:
                print({k: v for k, v in m.groupdict().items() if v is not None})
                if m.group('last_name'):
                    if self._indent_exam_att is None:
                        self._indent_exam_att = len(m.group('line_indent'))
                    else:
                        if not isclose(self._indent_exam_att, len(m.group('line_indent')),
                                        abs_tol=2):
                            return None
                    res = m.groupdict()
                    pf = res.get('prefix') or res.get('first_name')

                    return {'attorney_last_name': res.get('last_name'),
                            'attorney_salutation': pf}

        if len(self._exam_mag_cache) > 1:
            for lni in self._exam_mag_cache:
                #mat = ATTORNEY_RE_NO_BY2.finditer(lni.text)
                patt = re.compile(r"(?P<lined>((?P<line_indent>((?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:(?P<min>[0-5][0-9])(?::(?P<sec>[0-5][0-9])))(?:[\s\·]+))*((?P<page_line>1[0-9]|2[0-5]|[1-9])(?:[\s\·]+|$)))((?P<exam>(?:[^QA]*E[\s\-.]*[Xx][\s\-.]*[Aa][\s\-.]*[Mm][\s\-.]*[Ii][\s\-.]*[Nn][\s\-.]*[Aa][\s\-.]*[Tt][\s\-.]*[Ii][\s\-.]*[Oo][\s\-.]*[Nn]))|(?P<comment>(?P<by>[A-Z\W]+.*)(?:\:[\s\-.]+))*((?P<QA>((?P<Q>Q[\.]?)|(?P<A>A[\.]?)(?:[\s\·]*)))*)*((?:(BY\s+|By\s+))*(?P<name>(?P<prefix>[A-Z][A-Za-z]\.*)(?:\s+)(?P<last_name>[A-Z\W]+.*))\:$)*(?P<text>.*$))))|(^(?P<page>(?:Page\s+)*\d+))")
                mat = patt.finditer(str(lni).strip())

                for m in mat:
                    if m and m.group('last_name'):
                        if not isclose(self._indent_exam_att, len(m.group('line_indent')),
                                       abs_tol=2):
                            return None
                        pf = res.get('prefix') or res.get('first_name')

                        return {'attorney_last_name': m.group('last_name'),
                                'attorney_salutation': pf}
        return None

    def _is_new_qa(self, line: TextLinePD) -> bool:
        """Check if a new question and answer pair has started."""
        #qa_match = QA_RE.match(line.text)

        #if qa_match and qa_match.group('question'):
        if line.patterns.is_new_question:
            self.new_qa()
            self.qas.qas[-1].ques.append(line)
            self._current_qa_type = "q"
            return True, True
        #if qa_match and qa_match.group('answer'):
        if line.patterns.is_new_answer:
            self._current_qa_type = "a"
            return True, False
        return False, False

    def _is_comment(self, line: TextLinePD) -> bool:
        """Check if the line is a comment or witness statement."""
        #comment = COMMENTER.match(line.text)

        if line.patterns.is_witness_comment:
            #if comment.group('witness'):
            return False
        elif line.patterns.is_comment:
            self._current_qa_type = "c"
            return True
        return False

    def _is_new_exam(self, line: TextLinePD) -> bool:
        """Check if a new examination section has started."""

        #print(f"CHECKING MAGIC: {line.page} {line.text} {line.patterns.is_exam_magic}")
        #patt = re.compile(r"(?P<lined>((?P<line_indent>((?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:(?P<min>[0-5][0-9])(?::(?P<sec>[0-5][0-9])))(?:[\s\·]+))*((?P<page_line>1[0-9]|2[0-5]|[1-9])(?:[\s\·]+|$)))((?P<exam>(?:[^QA]*E[\s\-.]*[Xx][\s\-.]*[Aa][\s\-.]*[Mm][\s\-.]*[Ii][\s\-.]*[Nn][\s\-.]*[Aa][\s\-.]*[Tt][\s\-.]*[Ii][\s\-.]*[Oo][\s\-.]*[Nn]))|(?P<comment>(?P<by>[A-Z\W]+.*)(?:\:[\s\-.]+))*((?P<QA>((?P<Q>Q[\.]?)|(?P<A>A[\.]?)(?:[\s\·]*)))*)*((?:(BY\s+|By\s+))*(?P<name>(?P<prefix>[A-Z][A-Za-z]\.*)(?:\s+)(?P<last_name>[A-Z\W]+.*))\:$)*(?P<text>.*$))))|(^(?P<page>(?:Page\s+)*\d+))")
        #mat = patt.match(str(line))
        if line.patterns.is_exam_magic:
        # if mat and mat.group("exam") and "continue" not in line.text.lower():
            # if (any(EXAMINATION.findall(line.text))
            #         and not EXAM_INDEX_RE.match(line.text)
            #         and "continue" not in line.text.lower()):
            logger.debug(f"EXAMINATION match found: {line.page}:"
                         f"{line.line_num}: {line.text}")
            print(f"EXAMINATION match found: {line.page}:"
                         f"{line.line_num}: {line.text}")

            self._exam_magic = True

            # lns = [ln for ln in line.text.split('\n') if len(ln) > 0]
            if line.patterns.contains_attorney(self._indent_exam_att):
                if line.patterns.attorney_last_name != self.exam.attorney_last_name:
                    self.exams[-1].qaid_end = len(self.qas)
                    logger.info(
                        f"End Exam {self.exams[-1].attorney_name} "
                        f"qaid_end={self.qas.qas[-1].qaid} "
                        f"{self.qas.end_line_ref}"
                        )
                    exam = ExamRangePD(
                            **line.patterns.attorney_name,
                            qaid_start=self.qas.qas[-1].qaid + 1)
                    self.exams.append(exam)
                    if isinstance(self._ts, TranscriptStats):
                        err = self._ts.add_exam(line)
                        logger.debug(f"P. {line.page}, qaid_start="
                                     f"{len(self.qas) + 1}, "
                                     "EXAM ATTORNEY FOUND: "
                                     f"{mat['attorney_last_name']}, "
                                     f"{line.text}")

                        if err:
                            return err
                        logger.debug(f"New exam range: {exam}")

                        self.exam.attorney_last_name = (
                            line.patterns.attorney_last_name
                            )
                        self.exam.attorney_salutation = (
                            line.patterns.attorney_last_name
                            )
                        self._exam_magic = False


            #if len(lns) > 1:
                #for ln in lns:
                    #if not ln.patterns.contains_attorney:
                    #    continue


                    #mat = self.find_attorney(ln)

                    # if mat and (mat['attorney_last_name']
                    #             != self.exam.attorney_last_name):

                    #     self.exams[-1].qaid_end = len(self.qas)
                    #     # self._exam_mag_cache.clear()
                    #     logger.info(
                    #         f"End Exam {self.exams[-1].attorney_name} "
                    #         f"qaid_end={self.qas.qas[-1].qaid} "
                    #         f"{self.qas.end_line_ref}"
                    #         )
                    #     exam = ExamRangePD(
                    #         **mat,
                    #         qaid_start=self.qas.qas[-1].qaid + 1)
                    #     self.exams.append(exam)

                    #     if isinstance(self._ts, TranscriptStats):
                    #         err = self._ts.add_exam(line)
                    #         attg = {
                    #             ATTORNEY_RE: "ATTORNEY_RE",
                    #             ATTORNEY_RE_NO_BY2: "ATTORNEY_RE_NO_BY2"}
                    #         logger.debug(f"P. {line.page}, qaid_start="
                    #                      f"{len(self.qas) + 1}, "
                    #                      "EXAM ATTORNEY FOUND: "
                    #                      f"{mat['attorney_last_name']}, "
                    #                      f"{attg[self._ts.att_reg]}, "
                    #                      f"{line.text}")

                    #     if err:
                    #         return err
                    #     logger.debug(f"New exam range: {exam}")

                    #     self.exam.attorney_last_name = (
                    #         mat['attorney_last_name']
                    #         )
                    #     self.exam.attorney_salutation = (
                    #         mat['attorney_salutation']
                    #         )
                    #     self._exam_magic = False
            return True

        return False

    def _add_qa_line(self, line: TextLinePD,
                     ) -> Optional[Coroutine[None, None,
                                             Optional['DDResponse']]]:
        """Add a text line to the exam object.

        If the exam has concluded, return a new Exam object.
        """
        if self._exam_magic:
            # if self._ts.parse_line(line)

            print(f"EXAM MAGIC ACTIVE: {line.page}:{line.line_num}  {line}")
            # if len(self.qas.qas) == 0:
            #     self._exam_magic = False

            #mat = self.find_attorney(line)

            #if not mat:
            #if not line.patterns.attorney_last_name:
            #    self._exam_mag_cache.append(line)

            self._exam_magic = not line.patterns.contains_attorney(self._indent_exam_att)

            if (line.patterns.contains_attorney(self._indent_exam_att)
                    and line.patterns.attorney_last_name
                    != self.exam.attorney_last_name):
                print(f"LINE PATTERN CONTAINS ATTORNEY: {line.patterns.contains_attorney(self._indent_exam_att)}")
                print(f"LINE PATTERN CONTAINS ATTORNEY: {line.patterns.attorney_last_name} vs. {self.exam.attorney_last_name}")
            # if mat and (mat['attorney_last_name']
            #             != self.exam.attorney_last_name):

                logger.debug("New attorney found. "
                             f"{line.patterns.attorney_last_name}.")

                self.exams[-1].qaid_end = len(self.qas)
                prev_exam = self.exams[-1]
                prev_exam.qaid_end = self.qas.qas[-1].qaid
                # self._exam_mag_cache.clear()

                print(f"End Exam {self.exams[-1].attorney_name} "
                      f"qaid_end={prev_exam.qaid_end + 1}"
                      )

                patterns = line.patterns
                attorney_dict = patterns.attorney_name
                print(f"ATTORNEY_DICT: {attorney_dict}")
                exam = ExamRangePD(**attorney_dict,
                                   qaid_start=prev_exam.qaid_end + 1)
                self.exams.append(exam)
                err = self._ts.add_exam(line)
                attg = {
                    ATTORNEY_RE: "ATTORNEY_RE",
                    ATTORNEY_RE_NO_BY2: "ATTORNEY_RE_NO_BY2"}
                print(f"P. {line.page}, qaid_start="
                      f"{self.qas.qas[-1].qaid + 1}, "
                      f"EXAM ATTORNEY FOUND: {line.patterns.attorney_last_name}, "
                      f"{attg[self._ts.att_reg]}, {line.text}"
                      )

                if err:
                    return err
                logger.debug(f"New exam range: {exam}")

                self.exam.attorney_last_name = line.patterns.attorney_last_name
                self.exam.attorney_salutation = line.patterns.attorney_prefix
                self._exam_magic = False
                return

        if self._is_new_exam(line):
            return

        new_qa = self._is_new_qa(line)

        # On new question, the last full QA sequence is added
        # to the request.
        if new_qa[0]:
            if new_qa[1]:
                last_qa = self.get_last_full_qa()
                if last_qa:
                    return self._request.append(deepcopy(last_qa),
                                                self.exam_attorney,
                                                self._no_req)
        # This checks if comment is enabled, if so, sets
        # self._current_qa_type to "c"
        self._is_comment(line)

        # After establishing if line is "q", "a", "c",
        # append the line to the current qa sequence.
        if self._current_qa_type == "q":
            self.qas.qas[-1].ques.append(line)
            return
        elif self._current_qa_type == "a":
            # print(self.qas)
            self.qas.qas[-1].ans.append(line)
            return
        elif self._current_qa_type == "c":
            self.qas.qas[-1].comm.append(line)
            return
        # raise ValueError("QA type is undefined.")

    async def check_case_info_task(self, task: object = None,
                                   ) -> List[asyncio.Task]:
        """Check if the case info is populated."""
        tasks = []

        if task:
            #logger.debug("CASE INFO TASK DONE")
            result = task

            if isinstance(result, DDResponse) and isinstance(
                    result.data, CaseInfoPD):
                self.case_info = result.data

                # Update exam attorney names based on the populated
                # case info. This will also update the attorney names
                # in QARequestPD objects already created.

                self.update_exam_attorneys()
                #logger.debug(
                #    "Updating attorney names based on recieved case info.")

                # Create a case background object that will be attached
                # to all QARequestPD objects, and send all the held
                # QARequestPD objects to Chat-GPT.
                self._request.case_background = (
                    self.short_case_summary)
                if len(self._request._hold) > 0:
                    tasks.extend(self._request.release_hold(self._no_req))
        return tasks

    @classmethod
    async def parse_file(cls,
                         file_object: Union[pathlib.Path, str, io.IOBase],
                         output_path: Optional[str] = None,
                         no_requests: bool = False,
                         return_intro: bool = False
                         ) -> 'TranscriptPD':
        """Parse a deposition file.

        Use no_requests if simply checking formatting.
        """
        Incrementer.reset_all()  # <-- Add this

        depo = cls()

        depo._no_req = no_requests
        # if tracker is not None:
        depo._ts = TranscriptStats(path=str(file_object))
        case_info_task = None
        tasks = []

        depo._intro = True
        cover_page = None

        idl = -1  # Counter - wait 65 lines before looking for attorney

        logger.info(f"Starting file processing... {file_object}")

        async for ln, is_single in cls.iterline(file_object):
            if no_requests and isinstance(ln, ValueError):
                logger.error(
                    "No Exam (No QA Sequences Found - Check QA_RE Regex)")
                return (None, NoExamError("No EXAM, No QA Sequences"))
            idl += 1

            assert isinstance(ln, TextLinePD)
            if cover_page is None:
                cover_page = ln.page
            depo._ts.full = is_single

            new_exam_att = depo._ts.parse_line(ln)

            if not depo._no_req:

                # The will apply the attorney data to existing entries
                task_list = await depo.check_case_info_task(case_info_task)

                if len(task_list) > 0:
                    logger.info("Task awaited case info task.")
                    tasks.extend(task_list)
            if (new_exam_att and not depo._exam_magic
                    and len(depo._ts.exams) > 0):
                logger.warning("Failed to detect an exam magic. enabling.")
                depo._exam_magic = True

            if depo._ts.is_first_exam:
                print("IS FIRST EXAM!")
                logger.info("3 full QA sequences found. Searching for "
                            "attorney name.")
                att_found = None
                for hln in reversed(depo.intro.lines.lines):
                    print(hln)
                    if hln.patterns.contains_attorney():
                        att_found = hln.patterns.attorney_name
                        print(f"ATTORNEY: {hln.patterns.attorney_name}")
                        depo._indent_exam_att = hln.patterns.indent
                        att_line = hln
                        print(depo._indent_exam_att)
                        break

                if not att_found:
                    err = AttorneyReError(
                        "No attorney found before first QA sequence.")
                    return (depo._ts, err)


                print(f"ATTORNEY FOUND: {att_found},"
                      f" {att_line.text}")
                logger.info("QA Sequence confirmed end of intro, "
                            f"{ln.page}")

                if not depo._no_req:
                    print("Extracting case information...")
                    # case_info_task = await depo.intro.get_case_info()
                    case_info_task = await depo.intro.get_case_info()
                    if isinstance(case_info_task, DDResponse):
                        depo.gpt_log.append(case_info_task.gpt)

                depo._intro = False
                logger.debug(
                    f"DEPO INTRO ACCUMULATED: {str(depo.intro)}")

                # Initialize a new ExamRange object.
                current_qaid = Incrementer.get_current(QADataPD)
                exam = ExamRangePD(**att_found,
                                   qaid_start=current_qaid)
                err = depo._ts.add_exam(att_line)

                if err:
                    return err
                depo.exams.append(exam)

                depo._exam_magic = False
                # On start of first examination, initialize QARequestPD
                # object, which serves as a request factory. Only one
                # QARequestPD object is needed per deposition.
                # QARequestPD sends requests to Chat-GPT based on
                # 'lines_per_sequence' and 'sequences_per_request'
                # parameters.
                if depo._request is None:
                    depo._request = QARequestPD(
                        depo_hash=depo.intro.depo_hash)

                # If the current line is a QA, add it.
                while len(depo._ts.pre_exam_qas) > 0:
                    task = depo._add_qa_line(depo._ts.pre_exam_qas.pop(0))
                    if task is not None:
                        tasks.append(task)

                continue

            if depo._intro:
                # Initialized with lines appended to intro.
                depo.intro.lines.append(ln)
                continue
            else:
                #logger.debug(f"Adding qa line {ln}")
                task = depo._add_qa_line(ln)
                if task is not None:
                    tasks.append(task)

        if depo._intro:
            logger.error("No EXAMINATION regex found in the transcript.")
            err = NoExamError("No EXAM, No QA Sequences")

            if depo._no_req:
                return (depo._ts, err)
            else:
                raise err

        # Set the end of the last exam qaid to the last qaid.
        depo.exams[-1].qaid_end = depo.qas.qas[-1].qaid
        print(f"End Exam {depo.exams[-1].attorney_name} "
              f"qaid_end={len(depo.qas)}")
        # errs = depo._ts.check_exam_refs()
        # if errs:
        #    return depo._ts, errs

        # if depo.exams[-1].qaid_end == depo.exams[-1].qaid_start:
        #     popped_exam = depo.exams.pop(-1)
        #     print(f"Removed empty exam. {popped_exam}")
        # assert case_info_task is not False

        # If no requests enabled, check validity of file.
        if depo._no_req and not return_intro:
            print("Skipping requests.")
            return (depo._ts, None)
        elif depo._no_req and return_intro:
            return (depo.intro, depo._ts.full)

        task_list = await depo.check_case_info_task(case_info_task)
        if len(task_list) > 0:
            tasks.extend(task_list)

        # Send final QARequestPD if it is not empty.
        task = depo._request.flush()
        if task is not None:
            tasks.append(task)

        logger.info("Consolidating summaries...")

        futures = await asyncio.gather(*tasks)

        # Gather the case info and summary task futures
        for result in futures:
            # print("RESULT: ", result)
            try:
                if isinstance(result, DDResponse):
                    # print("RESULT IS DDRESPONSE")

                    depo.gpt_log.append(result.gpt)  # Append GPT metadata
                    assert isinstance(result.data, SummaryPD)
                    depo.summaries.append(result.data)
            except Exception as e:
                return (depo._ts, e)

        # After all summaries are collected, process the summaries
        # This will remove overlapping entries and group summaries by
        # sequential examinations, needed for final structure and
        # executive summary.
        detailed_summaries = depo.process_summaries()

        logger.info("Creating executive summary...")
        exec_summ_resp = await detailed_summaries.create_executive_summary()

        if not isinstance(exec_summ_resp, DDResponse):
            raise ValueError("Failed to created executive summary.")
        depo.gpt_log.append(exec_summ_resp)

        # Create the executive summary object.
        assert isinstance(exec_summ_resp.data, ExecSummaryPD)

        # Update the deponent information from the ExecSummaryPD object.
        depo.case_info.deponent.deponent_tag = (
            exec_summ_resp.data.deponent_tag
        )
        depo.case_info.deponent.deponent_overview = (
            exec_summ_resp.data.deponent_overview
            )

        # Lookup the deponent party and ensure that party is consistent with
        # existing.
        party_name = exec_summ_resp.data.deponent_party
        # party_name = party_name.name()
        print(f"Deponent party: {party_name}")

        depo.case_info.deponent.deponent_party = party_name
        depo.case_info.deponent.deponent_association = (
            exec_summ_resp.data.deponent_association
        )

        # Add the topics to the transcript object, which will be used to
        # organize the final document and used to generated a table-of-content
        # like executive summary.
        print("Adding topics...")

        depo.topics = exec_summ_resp.data.topics
        print(f"Number of topics: {len(depo.topics)}")
        if len(depo.topics) == 0:
            raise ValueError("No topics in executive summary data!")
        print("Successfully added case info.")
        print("Saving summary data.")

        # Serialize the deposition specific items to the S3 using the
        # upload_to_s3 method.
        # depo_data = depo.model_dump_json(
        #     include=['depo_id', 'exams', 'intro', 'qas', 'case_info',
        #              'summaries', 'topics', 'date_summarized'])


        if output_path is None:
            if isinstance(file_object, (str, pathlib.Path)):
                fo = pathlib.Path(str(file_object))
                output_path = fo.parent.joinpath(fo.stem + ".pkl")

        # Upload the deposition transcript json data.\
        with open(output_path, 'wb') as ofile:
            pickle.dump(depo, ofile)

        print("Deposition successfully summarized...")
        return depo

    @classmethod
    async def load_pickle(cls, ipath: Union[str, pathlib.Path]
                          ) -> 'TranscriptPD':
        """
        Load an existing model from a user's S3 key.

        This method does not load the UserCases object, as it is not
        needed after the deposition is initially processed.
        """
        try:
            with open(ipath, "rb") as ifile:
                content = pickle.load(ifile)

            logger.info(f"Successfully loaded Transcript from {ipath}.")
            return content

        except Exception as ex:
            logger.error(f"Failed to load {ipath}: {ex}")
            raise ex


if __name__ == "__main__":
    pass
    from pathlib import Path
    pth = Path("/mnt/chromeos/GoogleDrive/MyDrive/CGE/23-1397-Ahl/provided_main/provided_depositions/pdf/Odilio Garcia.pdf")
    
    pth = Path("/mnt/chromeos/GoogleDrive/MyDrive/CGE/24-1507-Langsam/provided_main/provided_depositions/pdf/Max Iezzi/MaxIezzi_COND.pdf")
    assert pth.exists()
    asyncio.run(TranscriptPD.parse_file(pth, no_requests=True))
