import re
import asyncio
import aiohttp
from datetime import datetime, date
from enum import Enum
from functools import cached_property
from typing import List, Optional, Union, Tuple
from PyPDF2 import PdfReader
import pdfplumber
import requests
from bs4 import BeautifulSoup as soup
from pydantic import BaseModel, Field, computed_field
from pathlib import Path
from ddexsync.config import Config
from pdf2image import convert_from_path
from PyPDF2 import PdfReader, PdfWriter
import pytesseract

from pdfminer.high_level import extract_pages
from pdfminer.layout import LTImage
import pandas as pd
from urllib.parse import urlparse
# ------------------------------------------------------------------------
# ACTAR URL and StateName Enum
# ------------------------------------------------------------------------

# Hyperlink to Report Table Listing
ACTAR_URL = "https://actar.org/resources/reports"
import pytesseract

# Explicitly set the Tesseract executable path
pytesseract.pytesseract.tesseract_cmd = r'/usr/bin/tesseract'  # Adjust if different


class StateName(Enum):
    """Names of the states and territories of the United States and selected Canadian provinces/territories."""
    AL = "Alabama"
    AK = "Alaska"
    AZ = "Arizona"
    AR = "Arkansas"
    CA = "California"
    CO = "Colorado"
    CT = "Connecticut"
    DE = "Delaware"
    FL = "Florida"
    GA = "Georgia"
    HI = "Hawaii"
    ID = "Idaho"
    IL = "Illinois"
    IN = "Indiana"
    IA = "Iowa"
    KS = "Kansas"
    KY = "Kentucky"
    LA = "Louisiana"
    ME = "Maine"
    MD = "Maryland"
    MA = "Massachusetts"
    MI = "Michigan"
    MN = "Minnesota"
    MS = "Mississippi"
    MO = "Missouri"
    MT = "Montana"
    NE = "Nebraska"
    NV = "Nevada"
    NH = "New Hampshire"
    NJ = "New Jersey"
    NM = "New Mexico"
    NY = "New York"
    NC = "North Carolina"
    ND = "North Dakota"
    OH = "Ohio"
    OK = "Oklahoma"
    OR = "Oregon"
    PA = "Pennsylvania"
    RI = "Rhode Island"
    SC = "South Carolina"
    SD = "South Dakota"
    TN = "Tennessee"
    TX = "Texas"
    UT = "Utah"
    VT = "Vermont"
    VA = "Virginia"
    WA = "Washington"
    WV = "West Virginia"
    WI = "Wisconsin"
    WY = "Wyoming"
    DC = "District of Columbia"
    AS = "American Samoa"
    GU = "Guam"
    MP = "Northern Mariana Islands"
    PR = "Puerto Rico"
    VI = "Virgin Islands"
    # Additional US Police Territory
    PANYNJ = "Port Authority NY-NJ"
    # Canadian Provinces
    AB = "Alberta"
    BC = "British Columbia"
    NB = "New Brunswick"
    ON = "Ontario"
    QC = "Quebec"


# ------------------------------------------------------------------------
# Helper Function to Parse Form Strings
# ------------------------------------------------------------------------

def parse_form(text: str) -> Tuple[str, date]:
    """
    Given a string that contains a form identifier and a date (which may be in
    one of several formats), returns a tuple of (form_id, form_date) where
    form_date is a datetime.date.

    Expected formats:
      - "Form AST-27 1/91"     -> form_id "AST-27", date = January 1991.
      - "Form 12-200 9/12/01"  -> form_id "12-200", date = September 12, 2001.
      - "Form 2447 11/05"      -> form_id "2447", date = November 2005.
      - "GDOT-523 (07/17)"     -> form_id "GDOT-523", date = July 2017.
      - "Form 5185-2 10/2000"  -> form_id "5185-2", date = October 2000.
      - "Form 5-2000"    -> form_id "5-2000", date = year 2000 (default Jan 1).
      - "Form DSSSP3105-11"    -> form_id "DSSSP3105", date = year 2011.
      - "SR1050 10/03"         -> form_id "SR1050", date = October 2003.

    Date patterns may be:
      - MM/DD/YY(YY) (month/day/year),
      - MM/YY(YY)    (month/year), or
      - YY(YY)       (year only).

    If only a year is given the default is January 1.
    If a month/year is given the default day is 1.
    """

    pattern = re.compile(
        r'^(?:.*?\bForm\s+)?'       # optional: any characters (non-greedy) until the word boundary "Form " is found.
        r'(?P<form_id>.*?)'         # capture the form_id (non-greedy)
        r'(?:[\s\-]+|\s*\(?)'        # separator: one or more whitespace or hyphen,
                                    # optionally allowing an opening parenthesis.
        r'(?P<date>('
            r'\d{1,2}/\d{1,2}/\d{2,4}'  # match MM/DD/YY(YY)
            r'|\d{1,2}/\d{2,4}'         # or MM/YY(YY)
            r'|\d{2,4}'                 # or just a year (2 or 4 digits)
        r'))'
        r'\)?\s*(?:version)*$', re.IGNORECASE)  # optionally match a closing parenthesis at the end followed by optional whitespace



    m = {}
    if "Code Sheet" in text:
        m['form_id'] = None
        m['date'] = None
        return None, None
    else:
        m = pattern.search(text)
        if not m:
            raise ValueError(f"Unable to parse form text: {text}")

        # Clean the form_id and extract the date string
        form_id = m.group('form_id').strip()
        date_str = m.group('date').strip()

    # Parse date based on the separator
    if '/' in date_str:
        parts = date_str.split('/')
        if len(parts) == 3:
            month, day, yr = parts
            month = month.zfill(2)
            day = day.zfill(2)
            fmt = "%m/%d/%Y" if len(yr) == 4 else "%m/%d/%y"
            try:
                dt = datetime.strptime(f"{month}/{day}/{yr}", fmt).date()
            except ValueError as e:
                raise ValueError(f"Failed to parse date '{date_str}': {e}")
        elif len(parts) == 2:
            month, yr = parts
            month = month.zfill(2)
            fmt = "%m/%Y" if len(yr) == 4 else "%m/%y"
            try:
                dt = datetime.strptime(f"{month}/{yr}", fmt
                                       ).date().replace(day=1)
            except ValueError as e:
                raise ValueError(f"Failed to parse date '{date_str}': {e}")
        else:
            raise ValueError(
                f"Unexpected date format with slashes: {date_str}")
    else:
        # Date string without slashes (lone year)
        if len(date_str) == 2:
            yr_val = int(date_str)
            year = (2000 + yr_val) if (0 <= yr_val <= 68) else (1900 + yr_val)
            dt = date(year, 1, 1)
        elif len(date_str) == 4:
            year = int(date_str)
            dt = date(year, 1, 1)
        else:
            dt = None
            #raise ValueError(f"Unexpected year format: {date_str}")


    # Adjust cases like "DSSSP3105-11" where date part is appended to form id.
    extra_date_pattern = re.compile(r'^(.*?)-\d{1,4}$')
    m2 = extra_date_pattern.match(form_id)
    if m2:
        tail = form_id.split('-')[-1]
        if tail == date_str:
            form_id = m2.group(1)

    return form_id, dt


# ------------------------------------------------------------------------
# Pydantic Models
# ------------------------------------------------------------------------

class ReportUrl(BaseModel):
    """
    Represents a hyperlink from the ACTAR Report page.

    The text is expected to include a form identifier and a date. We want to
    parse that information exactly once and then reference it in two computed
    fields.
    """
    name: str = Field(
        ...,
        description="Link text. Expected to contain form info (ID and date).")
    href: str = Field(
        ...,
        description="Hyperlink URL.")

    class Config:
        # Allow private attributes for storing parsed values.
        underscore_attrs_are_private = True

    @cached_property
    def _parsed_form(self) -> Tuple[str, date]:
        """Call parse_form only once on the report name."""
        try:
            return parse_form(self.name)
        except:
            return None, None

    @computed_field(return_type=date)
    def date_ref(self) -> date:
        """Extract the form date from the parsed form info."""
        # Use the cached parsed result
        return self._parsed_form[1]

    @computed_field(return_type=str)
    def form_id(self) -> str:
        """Extract the form id from the parsed form info."""
        # Use the cached parsed result
        res = self._parsed_form[0]
        if not res and form.overlay:
            res = extract_stem(form.overlay.href)

        return res


class ReportTemplateRef(BaseModel):
    """
    Reference to one Report Template and/or Corresponding Overlay.

    Three scenarios:
        1. The state has a report with no overlay
           (designated by "Codes on report" with no href).
        2. The state has both report and overlay (Hyperlinks for both).
        3. The state provides overlay only.
    """
    state: StateName = Field(..., description="State abbreviation.")
    codes_on_report: Optional[bool] = Field(
        default=None,
        description=("Indicates if the police report has fields provided "
                     "directly (no overlay).")
    )
    crash_report_url: Optional[ReportUrl] = Field(
        default=None,
        description="Hyperlink t(o crash report template."
    )
    overlay: Optional[ReportUrl] = Field(
        ...,
        description="Overlay code sheet or corresponding overlay reference."
    )
    comment: Optional[ReportUrl] = Field(
        ...,
        description=("Link for COMMENTS column if not empty "
                     "and contains both text and hyperlink.")
    )


class StateForms(BaseModel):
    """
    Holds a collection of Report Template Refs for one state or territory.
    """
    state: StateName = Field(
        ...,
        description="State or Territory.")
    forms: List[ReportTemplateRef] = Field(
        ...,
        description="Forms associated with the state.")

    def lookup_state_year(self, ref: date) -> Optional[ReportTemplateRef]:
        """
        For a given state, return the ReportTemplateRef whose form date is
        immediately preceding the reference date.
        For example, given a reference date of 2010 and forms dated 2008,
        2011, and 2012, the first preceding date is 2008.
        """
        # Sort the forms by their computed date_ref
        sorted_forms = sorted(self.forms, key=lambda f: f.comment.date_ref)
        previous = None
        for form in sorted_forms:
            if form.comment.date_ref <= ref:
                previous = form
            else:
                break
        return previous


class TrafficTemplateRefs(BaseModel):
    states: List[StateForms]

    def lookup_state(self, state: Union[StateName, str]
                     ) -> Optional[StateForms]:
        """
        Retrieve a StateForms object for a given state. The parameter can be:
          - A StateName enum,
          - A state abbreviation string (e.g. 'TX'), or
          - A full state name string (e.g. 'Texas').
        """
        # Normalize the input
        state_str = state if isinstance(state, str) else state.value

        for state_forms in self.states:
            # Check against both abbreviation and long name
            if (state_forms.state.name.upper() == state_str.upper()
                    or state_forms.state.value.lower() == state_str.lower()):
                return state_forms
        return None

    def lookup_state_year(self, state: Union[StateName, str], ref: date
                          ) -> Optional[ReportTemplateRef]:
        """
        Given a state and a reference date, first locate the StateForms object
        and then return the ReportTemplateRef with the most recent form date
        preceding the reference date.
        """
        state_obj = self.lookup_state(state)
        if state_obj:
            return state_obj.lookup_state_year(ref)
        return None


# ------------------------------------------------------------------------
# ACTAR Overlay Extractor
# ------------------------------------------------------------------------
def extract_actar_overlay_refs() -> TrafficTemplateRefs:
    """
    Extract the list of Traffic Template References from the ACTAR website.

    This function:
      1. Requests the ACTAR URL.
      2. Parses the page (assumed to contain a table with four columns:
         "STATE", "CRASH REPORT", "OVERLAY CODE SHEET", and "COMMENTS").
      3. Constructs StateForms objects for each state/territory.
    """
    resp = requests.get(ACTAR_URL)
    if not resp.ok:
        raise Exception(f"Error fetching page: {resp.status_code}")

    # Parse content with BeautifulSoup
    page = soup(resp.content, "html.parser")
    table = page.find("table")  # assuming there is one primary table
    state_text = None
    if table is None:
        raise Exception("Could not find the report table on the page")

    # Create a container for StateForms keyed by state
    state_forms_map = {}

    # Assuming the first row is the header, iterate over subsequent rows.
    for row in table.find_all("tr")[1:]:
        
        cols = row.find_all("td")
        if not cols:
            continue  # Skip rows that don't have enough columns
        
        stext = cols[0].get_text(strip=True)
        if stext:
        # Extract values from the columns.
        # Adjust the indices as needed if your table structure differs.
            state_text = cols[0].get_text(strip=True)
        if len(cols) < 4:
            continue
        crash_report_elem = cols[1].find("a")
        overlay_elem = cols[2].find("a")
        comment_elem = cols[3].find("a")

        # Convert state text to StateName if possible.
        try:
            # We assume the state is provided in its long form (e.g., "Texas").
            state_enum = StateName(state_text)
        except ValueError:
            # Placeholder for alternative handling of non-matches
            continue

        # Build the ReportUrl for comment if available.
        comment = None
        if comment_elem:
            comment = (ReportUrl(
                name=comment_elem.get_text(strip=True),
                href=comment_elem.get("href")
            ) if comment_elem and "href" in comment_elem else None)

        # Build the ReportTemplateRef.
        if crash_report_elem:
            print("CRASH", crash_report_elem.get_text(strip=True), crash_report_elem.get("href", None))
        
        
        report_ref = ReportTemplateRef(
            state=state_enum,
            codes_on_report=False,  # You can adjust logic based on specific table details.
            crash_report_url=(ReportUrl(
                name=crash_report_elem.get_text(strip=True),
                href=crash_report_elem.get("href"))
                if crash_report_elem else None),
            overlay=(ReportUrl(
                name=overlay_elem.get_text(strip=True),
                href=overlay_elem.get("href")
            ) if overlay_elem else None),
            comment=comment
        )

        # Append the report_ref under the proper state in the mapping.
        if state_enum not in state_forms_map:
            state_forms_map[state_enum] = StateForms(state=state_enum, forms=[])
        state_forms_map[state_enum].forms.append(report_ref)

    # Return an instance of TrafficTemplateRefs that contains all states.
    return TrafficTemplateRefs(states=list(state_forms_map.values()))


async def download_pdf(url: str, dst_path: str):
    """
    Download a PDF file from the given URL and save it to the destination path.

    :param url: The URL of the PDF file to download.
    :param dst_path: The destination file path where the PDF will be saved.
    """
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as response:
            # Check if the request was successful.
            if response.status != 200:
              #  raise Exception(f"Failed to download file: HTTP {response.status}, URL: {url}")
                print(f"Failed to download file: HTTP {response.status}, URL: {url}")

            # Open the destination file in binary write mode.
            with open(dst_path, "wb") as f:
                # Read the content in chunks.
                while True:
                    chunk = await response.content.read(1024)
                    if not chunk:
                        break
                    f.write(chunk)

    print(f"Downloaded PDF saved to {dst_path}")


async def download_list(listing: List[Tuple[str, Union[str, Path]]]):
    task_list = []
    for url, pth in listing:
        if isinstance(pth, str):
            pth = Path(pth)

        if not pth.exists():
            task_list.append(asyncio.Task(download_pdf(url, pth)))

    await asyncio.gather(*task_list)

# def download_missing_refs(form_directory: Union[str, Path]):
#     """Extract organized references from the current ACTAR website.

#     Download all pdfs with following format:
#         state_abbrev:
#             forms:
#                 form_id

#     """

# Chat-GPT Models for Extracting Codes from All Forms


def extract_stem(url: str) -> str:
    # Parse the URL to get the path
    path = urlparse(url).path
    # Use pathlib to extract the stem (filename without extension)
    return Path(path).stem


from ddexsync.models.transcript_standalone import page_extractor
#class OverlayKey(BaseModel):

def clamp_bbox(bbox, page_bbox):
    x0, y0, x1, y1 = bbox
    px0, py0, px1, py1 = page_bbox
    return (
        max(x0, px0),
        max(y0, py0),
        min(x1, px1),
        min(y1, py1),
    )




# ------------------------------------------------------------------------
# Example Usage
# ------------------------------------------------------------------------

if __name__ == '__main__':
    # Demonstrate parsing a ReportUrl name
    test_urls = [
        ReportUrl(name="Form AST-27 1/91", href="https://example.com/ast27"),
        ReportUrl(name="GDOT-523 (07/17)", href="https://example.com/gdot523"),
        ReportUrl(name="SR1050 10/03", href="https://example.com/sr1050")
    ]

    for ru in test_urls:
        print(f"Original Name: {ru.name}")
        print(f"  Parsed form_id: {ru.form_id}")
        print(f"  Parsed form date: {ru.date_ref}")
        print(f"  Hyperlink: {ru.href}")
        print("-" * 40)

    ACTAR_DIR = Config.WORKING_DIR.joinpath("ACTAR")
    CSV_PATH = ACTAR_DIR.joinpath("OverlayLinks .csv")
    print(CSV_PATH)
    #from os.path import basename
    assert CSV_PATH.exists()
    data = pd.read_csv(CSV_PATH)
    print(data.columns)
    data_filter = data[~data['OVERLAY DATA'].isnull()]
    
    res = data_filter.groupby('STATE')
    for r, df in res:
        olist = []
        pdfs = df.reset_index(drop=True)
        pdfs['PATH'] = pdfs.apply(
            lambda x: ACTAR_DIR.joinpath(r).joinpath(
                extract_stem(x['OVERLAY DATA']) + ".pdf"), axis=1)
        for idx, url, pth in pdfs.loc[:, ['OVERLAY DATA', 'PATH']].itertuples():
            if not pth.parent.exists():
                pth.parent.mkdir()

            olist.append((url, pth))

            for url, pdf_path in olist[3:]:
                if isinstance(pdf_path, str):
                    pdf_path = Path(pdf_path)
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
                images = convert_from_path(pdf_path, dpi=100, use_cropbox=False, userpw=None)  # Try 600 for even higher resolution

                for idx, image in enumerate(images):
                    print(f"IMAGE RES: {image.size}")
                    angle = detect_orientation(image)
                    print(f"THE ANGLE: {angle}")
                    if angle != 0:
                        image = image.rotate(-angle, expand=True)
                    image.save(pdf_path.parent.joinpath(f'image_{idx+1}.png'), 'PNG')
                
                    #print(pdf_path.parent.joinpath(f'image_{idx+1}.png'))
               
                    exit()
    # print(olist)
    # print(len(olist))
    # for fl in olist:

    # with open(olist[1][1], 'rb') as ofile:
    #     for pg in page_extractor(ofile):
    #         print(pg)
    #asyncio.run(download_list(olist))
    exit()

    ACTAR_DIR.mkdir(parents=True, exist_ok=True)
    RES_PATH = ACTAR_DIR.joinpath("data.json")
    # Example: Extract the ACTAR overlay references from the website.
    # traffic_refs = extract_actar_overlay_refs()
    # (Then use traffic_refs.lookup_state or lookup_state_year as needed.)

    if not RES_PATH.exists():
        res = extract_actar_overlay_refs()
        print(f"RESULTS: {res}")
        with open(RES_PATH, 'w') as ofile:
            ofile.write(res.model_dump_json())
    else:
        with open(RES_PATH, 'r') as ofile:
            # data = json.load(ofile)
            res = TrafficTemplateRefs.model_validate_json(ofile.read())


    download_listing = []
    for state in res.states:
        print(f"STATE: {state.state.name}")
        STATE_DIR = ACTAR_DIR.joinpath(state.state.name)
        STATE_DIR.mkdir(parents=True, exist_ok=True)

        for form in state.forms:
            print(f"TYPE: {type(form.crash_report_url)}")

            # If a ReportURL exists use Report FormID
            if isinstance(form.crash_report_url, ReportUrl):
                print(f"ERROR: {form.crash_report_url}")
                form_dir = STATE_DIR.joinpath(form.crash_report_url.form_id)
                form_dir.mkdir(parents=True, exist_ok=True)

                template_save_path = form_dir.joinpath("crash_report.pdf")
                print(f"TEMPLATE SAVE PATH: {template_save_path}")
                download_listing.append((form.crash_report_url.href, template_save_path))

                if isinstance(form.overlay, str):
                    overlay_save_path = form_dir.joinpath("overlays.pdf")
                    download_listing.append((form.overlay.href, overlay_save_path))
                    print(f"OVERLAY SAVE PATH: {overlay_save_path}")


            # If only overlay use OverlayID as FormID
            elif isinstance(form.overlay, ReportUrl):
                print("LAST OVERLAY:", form)
                if not form.overlay.form_id:
                    form_id = extract_stem(form.overlay.href)
                form_dir = STATE_DIR.joinpath(form.overlay.form_id)
                form_dir.mkdir(parents=True, exist_ok=True)
                overlay_save_path = form_dir.joinpath("overlays.pdf")
                print(f"OVERLAY SAVE PATH: {overlay_save_path}")
                download_listing.append((form.overlay.href, overlay_save_path))
                # WANT TO MAKE AN ASYNCRONOUS REQUEST
                # AND SAVE

            if isinstance(form.crash_report_url, ReportUrl) and not form.codes_on_report and not (isinstance(form.overlay, ReportUrl) or isinstance(form.comment, ReportUrl)):
                print(f"NO OVERLAY FOR {form}")
            # print(f"FORM: {form}")

            asyncio.run(download_list(download_listing))