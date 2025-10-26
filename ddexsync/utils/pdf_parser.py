# Generic PDF Text Parsing

import datetime
import re
import io
from collections import defaultdict, deque
from dataclasses import dataclass, field
from itertools import combinations, islice, repeat
from math import ceil, floor
from pathlib import Path
from statistics import mean
from typing import Dict, Iterator, List, Optional, Tuple, Union

from ddexsync.config import logger
from ddexsync.utils.parser import LT, LTGroup
from ddexsync.parser_exceptions import NoLinesError
from pdfminer.high_level import extract_pages
from pdfminer.layout import LTChar, LTTextBox

from pydantic import BaseModel, Field
from ddexsync.models.constructors import PersonPD, OrgPD


class ExhibitLabel(BaseModel):
    """Description of the sticker placed on the document."""
    id: str = Field(
        ...,
        description=("Exhibit letter/number identification.")
    )
    text: str = Field(
        ...,
        description=("Raw text present on the sticker.")
    )
    party: Optional[str] = Field(
        default=None,
        description=("Party type or deponent identifier on the sticker, if "
                     "present. For example, 'Plaintiff', 'Defendant', "
                     "'Smith'")
    )
    date: Optional[datetime.date] = Field(
        default=None,
        description=("Date on exhibit sticker, if present.")
    )


class ExhibitPage(BaseModel):
    rotation: int = Field(
        ...,
        description=("CCW Rotation required to make page upright. Options: "
                     "[0, 90, 180, 270]")
    )
    date: Optional[datetime.date] = Field(
        default=None,
        description=("Date of document, if date is present.")
    )
    created_by: Optional[Union[PersonPD, OrgPD]] = Field(
        default=None,
        description=("Entity of person or organization that created the "
                     "document, if inferrable.")
    )


def page_extractor(file_object: Union[Path, str, io.IOBase]
                   ):
    """Parse a deposition PDF using the Sixminer method.

    This method extracts pages from a PDF file, and identifies line numbers
    and page numbers associated with OCR PDFs of deposition transcripts.
    It automatically filters out the extraneous text from headers and
    footers, and stops when it reaches and appendix of the end of file.

    This is used in conjunction with the `TranscriptPD` class, which further
    processes the transcript, by identifying the introduction and exam
    sections.
    """

    for idp, page in enumerate(extract_pages(file_object)):
        logger.debug(f"Extracting page {idp + 1}")
        lines = LTGroup([])
        for lt_text_box in page:
            if isinstance(lt_text_box, LTTextBox):
                for line in lt_text_box:
                    lines.append(LT.from_lt_text_box(line))

if __name__ == "__main__":
    from ddexsync.config import Config
    import os
    ROOT_DIR = Config.BASE_PATH()
    PROVIDED_MAIN = ROOT_DIR.joinpath("provided_main")
    
    print(os.listdir(ROOT_DIR))