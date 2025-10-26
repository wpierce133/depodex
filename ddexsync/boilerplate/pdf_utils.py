

import base64
import hashlib
import io
import re
import json
import aiofiles
from collections import defaultdict
from dataclasses import dataclass, field
import asyncio
from pathlib import Path
from statistics import mean

from typing import Dict, Iterator, List, Union, Optional
from urllib.parse import urlparse
from ddexsync.models.transcript_standalone import TranscriptPD

import cv2
import numpy as np

import pytesseract
# --- OCR Quality Assessment Function ---
from nltk.corpus import words as nltk_words
from pdf2image import convert_from_path
from pdfminer.high_level import extract_pages
from pdfminer.layout import LTChar, LTFigure, LTTextBox
from PIL import Image

from ddexsync.parser_exceptions import NoExamError
from ddexsync.utils.parser import GenLT, GenLTPage, is_same_line2
from ddexsync.boilerplate.general_gpt import GPTImage, GenGPTRequest, ImageRes, GenResponse, GPTResponse
from ddexsync.boilerplate.pdf_models import InputPDFPage, PDFPage
from pydantic import BaseModel



# Optional lock to prevent concurrent writes
file_write_lock = asyncio.Lock()


ENGLISH_WORDS = set(nltk_words.words())


# Hyperlink to Report Table Listing
ACTAR_URL = "https://actar.org/resources/reports"
import pytesseract

# Explicitly set the Tesseract executable path
pytesseract.pytesseract.tesseract_cmd = r'/usr/bin/tesseract'  # Adjust if different


def extract_stem(url: str) -> str:
    # Parse the URL to get the path
    path = urlparse(url).path
    # Use pathlib to extract the stem (filename without extension)
    return Path(path).stem


# --- Encode Image Function ---
def encode_image(image: Union[str, Path, Image.Image]) -> str:
    """
    Encodes an image to a base64 string.

    Args:
        image (str | Path | PIL.Image.Image): Path to the image or PIL Image object.

    Returns:
        str: Base64 encoded image string.
    """
    if isinstance(image, str) and Path(image).exists():
        image = Path(image)

    if isinstance(image, Path):
        with open(image, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode("utf-8")

    if isinstance(image, Image.Image):
        buffered = io.BytesIO()
        image.save(buffered, format="PNG")
        return base64.b64encode(buffered.getvalue()).decode("utf-8")

    raise ValueError("Invalid image input. Must be a file path, Path object, or PIL.Image.Image.")


def detect_orientation(image):
    """Detect page orientation using pytesseract."""
    osd = pytesseract.image_to_osd(image)
    rotation_angle = int(osd.split("Rotate:")[1].split("\n")[0])
    return rotation_angle


def is_text_likely(
    image_or_path,
    edge_thresh=100,
    min_contour_area=10,
    text_density_threshold=0.05
):
    """
    Determine whether an image is likely to contain text based on edge and contour analysis.

    Args:
        image_or_path (str or PIL.Image.Image):
            - If str, this is the file path to the image (e.g., "/path/to/img.jpg").
            - If PIL.Image.Image, it is an in-memory PIL image.
        edge_thresh (int): Canny edge detection threshold.
        min_contour_area (int): Minimum area for a contour to be considered a text candidate.
        text_density_threshold (float): Fraction of the image area that must be covered by
            small contours to be considered text.

    Returns:
        bool: True if text is likely present; False otherwise.
    """
    # 1. Convert input to a NumPy array suitable for OpenCV
    if isinstance(image_or_path, str):
        # Load the image from disk
        image = cv2.imread(image_or_path)
        if image is None:
            raise ValueError(f"Cannot read image from path: {image_or_path}")
    elif isinstance(image_or_path, Image.Image):
        # Convert PIL to OpenCV (BGR) array
        # PIL images are typically in RGB; OpenCV uses BGR
        image = cv2.cvtColor(np.array(image_or_path), cv2.COLOR_RGB2BGR)
    else:
        raise TypeError("image_or_path must be a file path (str) or a PIL.Image.Image object.")

    # 2. Basic error check
    if image is None:
        raise ValueError("Image data is empty or invalid.")

    # 3. Convert to grayscale and (optionally) resize for speed
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    scale = 0.5  # Adjust as needed for performance/accuracy trade-off
    gray = cv2.resize(gray, None, fx=scale, fy=scale,
                      interpolation=cv2.INTER_LINEAR)

    # 4. Preprocess: blur, then edge detection
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, edge_thresh, edge_thresh * 2)

    # 5. Find external contours
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)

    # 6. Filter contours by area
    text_contours = [cnt for cnt in contours
                     if cv2.contourArea(cnt) > min_contour_area]

    # 7. Calculate text density
    text_area = sum(cv2.contourArea(cnt) for cnt in text_contours)
    total_area = gray.shape[0] * gray.shape[1]
    text_density = text_area / total_area if total_area > 0 else 0.0

    print(f"Text density: {text_density:.4f}")

    # 8. Decide if text is likely present
    return text_density > text_density_threshold


def get_char_width_dict(lt: LTTextBox) -> Dict[str, float]:
    if isinstance(lt, LTChar):
        return {lt.get_text(): lt.width}
    return {ch.get_text(): ch.width for ch in lt if isinstance(ch, LTChar)}


def convert_to_genlt(line: LTTextBox) -> Iterator[GenLT]:
    """ Converts pdfminer.six into ddexsync `GenLT` objects.

    `GenLT` objects are line primitives that can be grouped into `LTGroup`
    objects. Both of these objects have methods specifically for
    accurately identifying line and page numbers, which is important,
    in condensed (four-to-page) formats.

    This function further splits all lines by `\n`, and interpolates new
    bounding boxes by interpolating number of lines by height.
    """
    ltext = line.get_text()

    if not ltext.strip():  # Handle empty or whitespace-only text
        return

    if isinstance(ltext, LTChar):
        ncnt = 1
    else:
        ncnt = ltext.count('\n') + (1 if ltext and ltext[-1] != '\n' else 0)

    char_width_dict = {}
    is_bold = all("bold" in str(ch.fontname).lower()
                  for ch in line if isinstance(ch, LTChar))

    # Case of a single line
    if ncnt <= 1:
        yield GenLT(
            x=line.x0,
            y=line.y0,
            txt=ltext,
            char_wid=char_width_dict,
            w=line.width,
            h=line.height,
            b=is_bold)
        return  # Ends the generator.

    # Split lines by `\n`
    new_lines = ltext.split('\n')
    lht = (line.y1 - line.y0) / ncnt

    # Interpolate new y-coordinates based on overall height and number of lines
    for idl, ln_txt in enumerate(new_lines):

        if not ln_txt.strip():  # Skip empty lines from splitting
            continue
        yield GenLT(
            x=line.x0,               # Same left-align.
            y=line.y0 + lht * idl,   # Interpolated y0.
            txt=ln_txt,              # Original text.
            char_wid=char_width_dict,
            w=line.width,            # Same line width.
            h=lht,                  # Same line height.
            b=is_bold)              # Bold     


def image_to_genltpage(image: Union[str, Image.Image]) -> GenLTPage:
    """
    Convert an image into a GenLTPage using OCR.

    Args:
        image (str or PIL.Image.Image): Path to the image or a PIL image.

    Returns:
        GenLTPage: A page of text lines detected by OCR.
    """
    # 1. Load the image
    if isinstance(image, str):
        pil_image = Image.open(image)
    elif isinstance(image, Image.Image):
        pil_image = image
    else:
        raise TypeError("Input must be a file path or PIL.Image.Image")

    # 2. Use pytesseract to extract text data with position and size
    ocr_data = pytesseract.image_to_data(
        pil_image, output_type=pytesseract.Output.DICT)

    # 3. Extract relevant OCR data into GenLT objects
    lines = []
    n_boxes = len(ocr_data['level'])
    for i in range(n_boxes):
        text = ocr_data['text'][i].strip()
        if text:  # Skip empty text entries
            x, y, w, h = (ocr_data['left'][i],
                          ocr_data['top'][i],
                          ocr_data['width'][i],
                          ocr_data['height'][i])

            # Optional: Character width estimation
            char_widths = {ch: w / len(text) for ch in text if ch != ' '}

            # Create GenLT object for each detected text block
            # Assume not bold
            line = GenLT(
                x=float(x),
                y=float(y),
                w=float(w),
                h=float(h),
                txt=text,
                char_wid=char_widths
            )
            lines.append(line)

    # 4. Aggregate all lines into a GenLTPage
    return GenLTPage(lines=lines)


@dataclass
class PDFUtil:
    path: Union[str, Path]
    clone_base: Optional[Union[str, Path]] = field(default=None)

    def __post_init__(self):
        if isinstance(self.path, str):
            self.path = Path(self.path)
        if isinstance(self.clone_base, str):
            self.clone_base = Path(self.clone_base)
        else:
            self.clone_bath = Path(self.path).parent.joinpath("clone_base")
            self.clone_bath.mkdir(exist_ok=True, parents=True)

    async def check_if_depo(self) -> bool:
        """Check DepoDex Exam found."""
        res = await TranscriptPD.parse_file(self.path, no_requests=True)
        if isinstance(res, tuple):
            print(f"RES1: {res[1]}, {type(res[1])}")
            return not isinstance(res[1], NoExamError)
        else:
            print(f"RES IS NOT A TUPLE {res}")
        return True

    def get_page_image(self, idx: int) -> Image.Image:
        images = convert_from_path(self.path, dpi=100)
        for idm, im in enumerate(images):
            if idm == idx:
                return im

    def process_page_images(self,
                            dpi: int = 100):
        """Processes and scales images based on text size for OCR."""
        images = convert_from_path(self.path, dpi=dpi)

        for idx, image in enumerate(images):

            angle = detect_orientation(image)
            if angle != 0:
                image = image.rotate(-angle, expand=True)

            odir = self.clone_base.joinpath("pdf_images")
            odir.mkdir(exist_ok=True, parents=True)
            opth = odir.joinpath(self.path.stem)
            opth.mkdir(exist_ok=True, parents=True)
            image.save(opth / f'image_{idx+1}.png', 'PNG')

    def text_image_extraction(self,
                              force_text_mode: bool = False,
                              force_image_mode: bool = False,
                              force_small_image: bool = False
                            ) -> Iterator[GenGPTRequest]:
        """ High level function for processing 

        If both force_text_mode and force_image_mode, both text and image
        data used to populate request.

        Args:
            path (Path, str): path of pdf
            force_text_mode (bool): Always extract text, empty pages skipped.
                                    (defaults to False)
            force_image_mode (bool): Always extract images, each time.
                                     (defaults to False)
            no_ocr (bool): If no text, don't check for ocr.
        """

        hsh = None
        with open(self.path, 'rb') as ofile:
            hsh = hashlib.md5(ofile.read()).hexdigest()

        cur_input = None
        cur_image = None
        cur_page = None
        im_md = None

        if force_small_image:
            im_md = ImageRes.LOW
        else:
            im_md = ImageRes.HIGH

        for idp, pg_lines in enumerate(self.extract_pages()):
            if len(pg_lines.lines) == 0:
                pg_img = self.get_page_image(idp)

                if is_text_likely(pg_img) or force_text_mode:
                    print("Generating OCR")
                    cur_page = image_to_genltpage(pg_img)
                    if force_text_mode:
                        cur_input = InputPDFPage(doc_hash=hsh,
                                                 page_id=idp,
                                                 doc_name=str(self.path),
                                                 text=cur_page)
                        cur_image = GPTImage(mode=im_md,
                                             image=pg_img,
                                             keep_aspect=True)
                        yield GenGPTRequest.create_from_model(
                            input_data=cur_input,
                            output_model=PDFPage,
                            images=cur_image)
                        continue

                else:
                    cur_image = GPTImage(mode=im_md,
                                         image=pg_img,
                                         keep_aspect=True)
                    cur_input = InputPDFPage(doc_hash=hsh,
                                             page_id=idp,
                                             doc_name=str(self.path),
                                             text=cur_page)
                    yield GenGPTRequest.create_from_model(
                            input_data=cur_input,
                            output_model=PDFPage,
                            images=cur_image)

                    continue
            else:
                pg = pg_lines.groupby_left_align(4)

            if len(pg) > 0:
                pg_img = self.get_page_image(idp)
                avg_lines_per_group = mean(len(v) for v in pg.values())
                print(f"PAGE RATIO: {avg_lines_per_group}")

                # Case there is text clusters everywhere
                if avg_lines_per_group < 25 and sum(len(v) for v in pg.values()) > 75:
                    cur_image = GPTImage(mode=im_md,
                                         image=pg_img,
                                         keep_aspect=True)
                    if force_text_mode:
                        cur_input = InputPDFPage(doc_hash=hsh,
                                                 page_id=idp,
                                                 doc_name=str(self.path),
                                                 text=pg_lines.to_pdf_text_page())
                    yield GenGPTRequest.create_from_model(
                            input_data=cur_input,
                            output_model=PDFPage,
                            images=cur_image)
                    continue
                else:
                    if force_image_mode:
                        cur_image = GPTImage(mode=im_md,
                                             image=pg_img,
                                             keep_aspect=True)
                    cur_input = InputPDFPage(doc_hash=hsh,
                                             page_id=idp,
                                             doc_name=str(self.path),
                                             text=pg_lines.to_pdf_text_page())
                    yield GenGPTRequest.create_from_model(
                            input_data=cur_input,
                            output_model=PDFPage,
                            images=cur_image)
                    continue
            else:
                continue

    def extract_pages(self) -> Iterator[GenLTPage]:

        for idp, page in enumerate(extract_pages(self.path)):

            lines = GenLTPage(page.height, [])

            for ltb in page:
                # Supports both LTTextBox and LTFigure now.
                if isinstance(ltb, LTTextBox):
                    for line in ltb:
                        ltext = line.get_text()
                        if len(ltext.strip()) == 0:
                            continue

                        for sub_line in convert_to_genlt(line):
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

                    for ln, chars in grps.items():
                        ls = sorted(chars, key=lambda x: x.x0)
                        char_wids = {ch.get_text(): ch.width for ch in chars}
                        line_str = "".join([ln.get_text() for ln in ls])
                        is_bold = all("bold" in str(ch.fontname).lower()
                                      for ch in chars if isinstance(ch, LTChar))
                        x0, y0, x1, y1 = (
                            min(ch.x0 for ch in chars),
                            min(ch.y0 for ch in chars),
                            max(ch.x1 for ch in chars),
                            max(ch.y1 for ch in chars))

                        sub_line = GenLT(
                            x=x0,
                            y=y0,
                            txt=line_str,
                            w=x1 - x0,
                            h=y1 - y0,
                            char_wid=char_wids,
                            b=is_bold)
                        lines.append(sub_line)
                    # print(lines)
            yield lines


    # def text_image_all_pages(self,
    #                         force_text_mode: bool = False,
    #                         force_image_mode: bool = False,
    #                         force_small_image: bool = False
    #                         ):
    #     """Extract all Pages"""
    #     pass


def assess_ocr_quality(text: str,
                       min_percentage_english: float = 50.0,
                       max_non_alphanum_ratio: float = 0.3,
                       max_repeated_pattern_ratio: float = 0.05
                       ) -> float:
    """
    Assess OCR quality based on multiple heuristics.

    Parameters:
    - text (str): OCR'd text from a PDF page.
    - min_percentage_english (float): Minimum acceptable percentage of English words.
    - max_non_alphanum_ratio (float): Maximum acceptable ratio of non-alphanumeric characters.
    - max_repeated_pattern_ratio (float): Maximum acceptable ratio of repeated non-alphanum patterns.

    Returns:
    - score (float): OCR quality score between 0 and 100.
    """

    score = 100.0  # Start with perfect score

    # 1. Percentage of English Words
    words_in_text = re.findall(r'\b\w+\b', text)
    if not words_in_text:
        return 0.0  # No words found, worst quality

    english_word_count = sum(1 for word in words_in_text if word.lower() in ENGLISH_WORDS)
    english_percentage = (english_word_count / len(words_in_text)) * 100
    if english_percentage < min_percentage_english:
        penalty = (min_percentage_english - english_percentage) * 2  # Adjust penalty factor as needed
        score -= penalty
        score = max(score, 0.0)

    # 2. Non-Alphanumeric Character Ratio
    total_chars = len(text)
    if total_chars == 0:
        return 0.0
    non_alphanum_chars = sum(1 for c in text if not c.isalnum() and not c.isspace())
    non_alphanum_ratio = non_alphanum_chars / total_chars
    if non_alphanum_ratio > max_non_alphanum_ratio:
        penalty = (non_alphanum_ratio - max_non_alphanum_ratio) * 100  # Scale penalty
        score -= penalty
        score = max(score, 0.0)

    # 3. Repeated Non-Alphanumeric Patterns
    # Example: sequences like '###', '@@@@', '***'
    repeated_patterns = re.findall(r'([^A-Za-z0-9\s])\1{2,}', text)
    repeated_pattern_count = len(repeated_patterns)
    repeated_pattern_ratio = repeated_pattern_count / len(words_in_text)
    if repeated_pattern_ratio > max_repeated_pattern_ratio:
        penalty = (repeated_pattern_ratio - max_repeated_pattern_ratio) * 100
        score -= penalty
        score = max(score, 0.0)

    # Optionally, add more heuristics here

    return score


async def parse_pdf(
    in_pdf: Union[str, Path],
    opth: Path,
    force_text_mode=False,
    force_image_mode=False,
    force_small_image=False
):
    """Parses a single PDF, dispatches async tasks, and saves each GenResponse to JSONL."""
    pdf_util = PDFUtil(path=in_pdf, clone_base=opth)
    jsonl_output = pdf_util.clone_base.joinpath("stage_1_pdf_pages.jsonl")

    # Example: If depositions are not needed, return early
    is_dep = await pdf_util.check_if_depo()
    if is_dep:
        return

    task_list = []
    # text_image_extraction() presumably yields objects that have .async_request()
    for req in pdf_util.text_image_extraction(
        force_text_mode,
        force_image_mode,
        force_small_image
    ):
        if not req:
            continue
        print(req)
        task_list.append(asyncio.create_task(process_request(req, jsonl_output)))

    # Wait for all requests to complete
    await asyncio.gather(*task_list)


async def process_request(req: GenGPTRequest,
                          jsonl_output: Union[str, Path]):
    """
    Helper coroutine: 
    - Awaits the async_request (returning GenResponse)
    - Immediately saves it to JSONL
    """
    # The async_request call should return a GenResponse (or similar)
    response: GenResponse = await req.async_request(PDFPage)

    # Optional: Use a lock if multiple coroutines write to the same file
    # concurrently
    if response:
        async with file_write_lock:
            response.save_to_jsonl(jsonl_output)


async def load_existing_responses(jsonl_output: Path) -> set[str]:
    """Asynchronously load existing GenResponse hashes to avoid duplicates."""
    existing_hashes = set()

    if not jsonl_output.exists():
        return existing_hashes

    async with aiofiles.open(jsonl_output, 'r', encoding='utf-8') as ofile:
        async for line in ofile:
            try:
                data = json.loads(line)
                response = GenResponse(**data)
                # Assuming each response has a unique hash or ID
                if response.gpt:
                    existing_hashes.add(response.gpt.id)
            except json.JSONDecodeError:
                continue  # Skip corrupted lines
    return existing_hashes


async def load_existing_response_data(jsonl_output: Path,
                                      output_model: BaseModel):
    """Load existing data from JSONL and correctly parse nested models."""
    res = []

    if not jsonl_output.exists():
        return res

    async with aiofiles.open(jsonl_output, 'r', encoding='utf-8') as ofile:
        async for line in ofile:
            try:
                data = json.loads(line)

                # Manually parse 'gpt' if it exists
                gpt_data = data.get("gpt")
                if gpt_data:
                    data["gpt"] = GPTResponse(**gpt_data)  # Deserialize into GPTResponse

                # Manually parse 'data' if it exists and isn't empty

                data["data"] = output_model.model_validate_json(data['content'])  # Adjust if a more specific model applies

                # Initialize GenResponse with properly deserialized fields
                response = GenResponse(**data)

                res.append(response)

            except (json.JSONDecodeError, TypeError, AttributeError) as e:
                print(f"Error parsing line: {e}")
                continue  # Skip corrupted or malformed lines

    return res


async def parse_pdf_list(
    pdf_files: list[Union[str, Path]],
    opth: Path,
    force_text_mode=False,
    force_image_mode=False,
    force_small_image=False,
):
    """Process PDFs, skipping already parsed files in JSONL."""
    jsonl_output = opth / "stage_1_pdf_pages.jsonl"

    # Load existing responses to skip duplicates
    existing_hashes = await load_existing_responses(jsonl_output)
    print(f"Found {len(existing_hashes)} existing responses.")

    task_list = []
    for pdf in pdf_files:
        # Example hash check: Skip if already processed
        pdf_hash = hashlib.md5(str(pdf).encode()).hexdigest()
        if pdf_hash in existing_hashes:
            print(f"Skipping already processed file: {pdf}")
            continue

        print(f"PARSING: {pdf}")
        task_list.append(asyncio.create_task(
            parse_pdf(pdf, opth, force_text_mode, force_image_mode,
                      force_small_image)
        ))

    await asyncio.gather(*task_list)



if __name__ == "__main__":

    # from pathlib import Path
    from os.path import join
    import glob
    # import pandas as pd

    pth = Path("/mnt/chromeos/MyFiles/Downloads/OneDrive_1_1-14-2025")
    opth = pth.joinpath("cloned_dir")
    jsonl_output = opth / "stage_1_pdf_pages.jsonl"

    pdfs = glob.glob(join(str(pth), "**", "*.pdf"), recursive=True)
    pdfs.extend(glob.glob(join(str(pth), "**", "*.PDF"), recursive=True))

    #first_pdf = pdfs[0]
    pdf_util = PDFUtil(path=pdfs, clone_base=opth)

    # data = asyncio.run((load_existing_response_data(jsonl_output, PDFPage)))
    # for r in data:
    #     print(r.data)
    asyncio.run((parse_pdf_list(pdfs,
                                opth,
                                force_image_mode=False,
                                force_text_mode=False,
                                force_small_image=False)))

    # res = asyncio.run(pdf_util.check_if_depo())

    # if res:
    #     print(f"IS A DEPO: {res}")
    # else:
    #     for req in pdf_util.text_image_extraction(force_text_mode=False,
    #                                               force_image_mode=False,
    #                                               force_small_image=False):
    #         print(req)
    # ACTAR_DIR = Config.WORKING_DIR.joinpath("ACTAR")
    # CSV_PATH = ACTAR_DIR.joinpath("OverlayLinks .csv")
    # print(CSV_PATH)
    # #from os.path import basename
    # assert CSV_PATH.exists()
    # data = pd.read_csv(CSV_PATH)
    # print(data.columns)
    # data_filter = data[~data['OVERLAY DATA'].isnull()]

    # res = data_filter.groupby('STATE')
    # for r, df in res:
    #     olist = []
    #     pdfs = df.reset_index(drop=True)
    #     pdfs['PATH'] = pdfs.apply(
    #         lambda x: ACTAR_DIR.joinpath(r).joinpath(
    #             extract_stem(x['OVERLAY DATA']) + ".pdf"), axis=1)
    #     for idx, url, pth in pdfs.loc[:, ['OVERLAY DATA', 'PATH']].itertuples():
    #         assert isinstance(pth, Path)
    #         if not pth.parent.exists():
    #             pth.parent.mkdir()

    #         olist.append((url, pth))

    #         for url, pdf_path in olist[3:]:
    #             if isinstance(pdf_path, str):
    #                 pdf_path = Path(pdf_path)

    #             pdf_util = PDFUtil()
    #             pdf_util.manual_text_images(pdf_path)
    #             for pg in pdf_util.extract_pages(pdf_path):
    #                 print(str(pg))
                    #for k, v in pg.items():
                #         lns = sorted(v, key=lambda ln: -ln.ymax)
                #         res = GenLTPage(lns)
                #         print(res)
                        #print(f"KEY: {k}, {len(v)}")
                # reader = PdfReader(pdf_path)
                # writer = PdfWriter()

                # # for page in reader.pages:

                # #     # Check page rotation and correct it
                # #     rotation = page.get('/Rotate') or 0
                # #     if rotation != 0:
                # #         page.rotate(-rotation)  # Rotate back to 0
                # #     page.rotate(90)
                # #     writer.add_page(page)

                # with open(pdf_path, "wb") as f:
                #     writer.write(f)
                # images = convert_from_path(pdf_path, dpi=100, use_cropbox=False, userpw=None)  # Try 600 for even higher resolution

                # for idx, image in enumerate(images):
                #     print(f"IMAGE RES: {image.size}")
                #     angle = detect_orientation(image)
                #     print(f"THE ANGLE: {angle}")
                #     if angle != 0:
                #         image = image.rotate(-angle, expand=True)
                #     image.save(pdf_path.parent.joinpath(f'image_{idx+1}.png'), 'PNG')
                
                    #print(pdf_path.parent.joinpath(f'image_{idx+1}.png'))

if __name__ == "__main__":
    import glob
    from os.path import join
    from pathlib import Path

    pth = Path("/mnt/chromeos/MyFiles/Downloads/OneDrive_1_1-14-2025")

    pdfs = glob.glob(join(str(pth), "**", "*.pdf"), recursive=True)
    print(pdfs)