
from pathlib import Path
from typing import List, Union, Optional, Tuple, Set, Iterator
from PIL import Image
import cv2 as cv
import pytesseract
import numpy as np
import math
from dataclasses import dataclass, field
import re
import logging
import pypdfium2
from pydantic import BaseModel, Field, field_validator, model_validator
from ddexsync.utils.parse_line_quads import LTTextLine
from docugrid.font import FontType, DocFonts
from pdfminer.layout import (LTChar, LTFigure, LTTextBox, LTRect,
                             LTCurve, LTLine, LTPage, LTTextLineHorizontal)
from pdfminer.high_level import extract_pages
logger = logging.getLogger(__name__)  # Create a module-level logger
logger.addHandler(logging.NullHandler())  # Prevents warnings if no logging is set


def parse_page_range(input_str: str) -> Set[int]:
    """
    Parse input string for page numbers and ranges.

    Returns a set of valid page numbers.
    - '1-3' -> {0, 1, 2}
    - '1-3, 6-9' -> {0, 1, 2, 5, 6, 7, 8}
    - '1-3, 6, 5-9' -> {0, 1, 2, 5, 4, 6, 7, 8}
    """
    page_set = set()
    pattern = r"(\d+)-(\d+)|(\d+)"

    for match in re.finditer(pattern, input_str):
        if match.group(1) and match.group(2):
            start, end = int(match.group(1)), int(match.group(2))
            page_set.update(range(start - 1, end))
        elif match.group(3):
            page_set.add(int(match.group(3)) - 1)
    if not match:
        logger.error("Could not parse page range.")
        raise ValueError("Could not parse page range.")
    return page_set


def identify_page_ocr():
    """Identify if document needs OCR.
    
    First checks if any text objects on the page.
    """
    pass

def ocr_pdf(pdf_path: Union[str, Path]):
    pass





# class PDFPageParagraph(BaseModel):


# class PDFPage(BaseModel):

#     extracted_text: List[]



# # Create a generic PDFHandler that handles various ops for one PDF.
# @dataclass
# class PDFHandler:
#     _obj: # io base




def iterate_render_page_image(
        pdf_path: Union[str, Path],
        page_ranges: Optional[Union[str, set, list]] = None,
        dpi: int = 150) -> Optional[Iterator[Image.Image]]:
    """
    Renders a specific page of a PDF using PDFium (via pypdfium2).

    Args:
        pdf_path (str or Path): Path to the PDF file.
        page_number (int): The page number to render (1-based index).
        dpi (int): DPI resolution (default: 150, lower to reduce memory use).

    Returns:
        PIL.Image.Image or None: List of images.
    """
    pdf_path = Path(pdf_path)
    if isinstance(page_ranges, str):
        page_ranges = parse_page_range(page_ranges)
    elif isinstance(page_ranges, list):
        page_ranges = set(page_ranges)
    elif not isinstance(page_ranges, set):
        logger.error("Page range must be a str, list or set.")
        ValueError("Invalid page range type.")

    if not pdf_path.exists():
        logger.error(f"PDF file not found: {pdf_path}")
        return None

    try:
        pdf = pypdfium2.PdfDocument(str(pdf_path))  # Open the PDF

        if not isinstance(page_ranges, set):
            page_ranges = set(range(0, len(pdf)))

        # Render the page as a bitmap
        page = pdf[page_number - 1]  # Convert to zero-based index

        # Render the page as a bitmap
        bitmap = page.render(scale=dpi / 72)  # Render at 72 dpi

        # Convert the bitmap to a PIL image (if needed)
        pil_image = bitmap.to_pil()
        # render(np.ndarray, scale=dpi / 72)  # Convert DPI to scale factor

        if pil_image is None or pil_image.size == 0:
            logger.error("Failed to render page bitmap: empty output from PDFium.")
            return None

        # Convert from BGR to RGB (PDFium renders in BGR)
        # img = Image.fromarray(bitmap[..., :3][..., ::-1])  # Discard alpha channel and flip BGR->RGB

        return pil_image

    except Exception as e:
        logger.error(f"Failed to render PDF: {e}")
        return None
    
@dataclass
class TextLine:
    para: int
    text: LTLine
    _font: FontType

    @classmethod
    def from_ltline(cls, line: LTLine)


def extract_text(file_object):

    for idp, page in enumerate(extract_pages(file_object)):
        for obj in page:
            if isinstance(obj, LTLine):
                all_lines.append(LineGeom(obj.x0, obj.y0, obj.x1, obj.y1))

            if isinstance(obj, LTTextBox):
                for idl, line in enumerate(obj):
                    txt = line.get_text().strip()
                    if txt:
                        texts.append(TextLine(line))

