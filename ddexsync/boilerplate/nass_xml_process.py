# Generation of NASS 2000-2015 Data

import asyncio
import importlib
import re
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from subprocess import run
from typing import List, Optional, Union

import aiohttp
import xmltodict
import xsdata
import xsdata.exceptions
from aiohttp import ClientSession
from lxml import etree
from pydantic import BaseModel, Field, computed_field
from xsdata.exceptions import ParserError
from xsdata.formats.dataclass.parsers.config import ParserConfig
from xsdata_pydantic.bindings import XmlParser

from ddexsync.config import Config as ddConfig


def fix_model_init(fp: Union[str, Path]):
    """Allow Fixing of __init__ if needed."""
    with open(fp, 'r') as ofile:

        lnout = [
            re.sub(re.compile(r" [\\\.]+generated"), " .generated", ln)
            #
            for idl, ln in enumerate(ofile)
        ]
        lnout = [
            ln.replace("\.generated", ".generated") if idl == 0 else ln
            for idl, ln in enumerate(lnout)
        ]
        lnout = [
            ln.replace("\..generated", ".generated") if idl == 0 else ln
            for idl, ln in enumerate(lnout)
        ]
        lnout = [
            ln.replace(" generated ", " .generated ") if idl == 0 else ln
            #ln.replace("generated", ".generated") if idl == 0 else ln
            for idl, ln in enumerate(lnout)
        ]
    with open(fp, 'w') as ofile:  # Open in write mode
        ofile.write("".join(lnout))  # Use "".join() to ensure line breaks are preserved


def get_case_class_for_year(year: int):
    """
    Dynamically imports and returns the Case class for the given year.
    This avoids importing every single model up front.
    """
    module_name = f"ddexsync.generated.mod_{year}"
    try:
        module = importlib.import_module(module_name)
        return module.Case
    except ImportError as e:
        raise ValueError(f"Unable to import module for year {year}: {e}")


class FailureRef(BaseModel):
    case_id: int = Field(..., description="Case ID")
    missing_property: str = Field(..., description="Missing property.")
    complexType: str = Field(..., description="Complex Type.")
    element: str = Field(..., description="Element type.")

    @computed_field(return_type=str)
    def url(self):
        return f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?GetXML&caseid={self.case_id}&year=&transform=0&docInfo=0"


class NassXMLError(BaseModel):
    year: int = Field(..., description="XML Year")

    @computed_field(return_type=str)
    def url(self):
        return f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?GetXSD&schema=cds{self.year}.xsd&year={self.year}"


async def fetch_xml(url: str, session: Optional[ClientSession] = None) -> str:
    """Fetch XML data asynchronously."""
    own_session = session is None  # Determine if we're managing the session
    session = session or ClientSession()  # Use provided session or create one

    try:
        async with session.get(url) as response:
            content_type = response.headers.get("Content-Type", "")
            if "xml" not in content_type:
                raise ValueError(f"Expected XML but got Content-Type: {content_type}")

            charset = "utf-8"
            if "charset=" in content_type:
                charset = content_type.split("charset=")[-1]

            return await response.text(encoding=charset)
    finally:
        if own_session:  # Close only if we created the session
            await session.close()


async def get_nass_case_link_by_number(
        session: ClientSession,
        case_num: str,
        case_year: str,
        psu: str) -> dict:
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
    api_url = "https://crashviewer.nhtsa.dot.gov/LegacyCDS/CaseNum"

    if isinstance(case_num, int):
        case_num = str(case_num)
    if isinstance(case_year, int):
        case_year = str(case_year)
    if isinstance(psu, int):
        psu = str(psu)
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
            #print(response)

            if response.status == 200:
                data = await response.json()

                if data and "caseid" in data:
                    # # Construct the viewer URL
                    # url = f"{viewer_root}/CaseForm.aspx?xsl=main.xsl&CaseID={data['caseid']}"
                    return data
                else:
                    return "Case not found!"
            else:
                return f"Error: Server responded with status code {response.status}"

    except aiohttp.ClientError as e:
        return f"Error during request: {e}"


@dataclass
class NassCase:
    case_id: Optional[int] = field(default=None)
    case_num: Optional[str] = field(default=None)
    case_year: Optional[str] = field(default=None)
    psu: Optional[str] = field(default=None)
    url: str = field(init=False, default=None)

    def __post_init__(self):
        if self.case_year not in range(2000, 2016, 1):
            raise ValueError(f"Year {self.case_year} invalid (must be 2000-2015).")

    @classmethod
    async def create(cls,
                     case_id: int = None,
                     case_num: str = None,
                     case_year: str = None,
                     psu: str = None):
        """Asynchronous factory for creating and initializing an instance."""

        if case_year and not any((case_id, case_year, psu)):
            return cls(case_year=case_year)

        self = cls(case_id=case_id,
                   case_num=case_num,
                   case_year=case_year,
                   psu=psu)
        async with ClientSession() as session:
            if self.case_id is None and case_num and case_year:
                result = await get_nass_case_link_by_number(session,
                                                            case_num,
                                                            case_year,
                                                            psu)
                if result and "caseid" in result:
                    self.case_id = result["caseid"]
                    # print(f"Initialized case with ID: {self.case_id}")
        return self

    # async def load_data(self, session):
    #     if session is None:
    #         session = ClientSession()
    #     async with session.get(url) as response:
    #         if response.status == 200:
    #             return await response.json()
    #         else:
    #             print(f"Failed to retrieve data for VIN {vin} with status code {response.status}")
    #             return None

@dataclass
class NassXSD:
    """Class that handles parsing and fixing .xsd files.

    Nass data for any given gase downloaded from the xml file.
    the schemas are loaded locally as these files needed to be modified
    fix the the schema.  datamodelgen is used to populate the pydantic
    models
    """
    nass_case: NassCase = field(hash=True)
    xml: Optional[str] = field(default=None)
    xsd: Optional[str] = field(default=None)
    tree: Optional[ET] = field(default=None)

    COMPLEX_ELE_ERROR = re.compile(r"(?:.*Unknown property\s+)(?P<complexType>([A-Z][a-z]+)+)(?:\:)(?P<element>[A-Za-z\-0-9]+)")

    def __post_init__(self):
        self.tree = etree.parse(str(self.xsd_path))

    @property
    def xml_url(self):
        """Remote NHTSA URL to the XML Data."""
        if not self.nass_case.case_id:
            raise ValueError("NASS CASS_ID NOT SPECIFIED")
        return f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?GetXML&caseid={self.nass_case.case_id}&year=&transform=0&docInfo=0"

    @property
    def year_dir(self) -> Path:
        if not self.nass_case.case_year:
            raise ValueError("NASS CASE YEAR NOT SPECIFIED")
        return ddConfig.NASS_CDS_MODELS / f"mod_{self.nass_case.case_year}"

    @property
    def xsd_path(self) -> Path:
        """XSD schemas local path."""
        return self.year_dir / "schema.xsd"  # Our local file to modify

    async def get_case(self):
        """Fetch the raw XML from NHTSA, parse into a Pydantic Case model."""
        self.xml = await fetch_xml(self.xml_url, None)  # the raw XML string
        parser = XmlParser()

        model_class = get_case_class_for_year(int(self.nass_case.case_year))

        try:
            parser.config = ParserConfig(fail_on_unknown_attributes=False,
                                         fail_on_unknown_properties=False)
            case_obj = parser.from_string(self.xml, model_class)
            return case_obj
        except xsdata.exceptions.ParserError as e:
            res = self.parse_data_errors(e)

            cn = res.get("complexType")
            en = res.get("element")

            print(cn, en, res)

            self.add_missing_elements(
                             complex_type_name=cn,
                             element_name="ImageType",
                             element_type=en)

    def parse_data_errors(self, err: ParserError):
        """Parse the """
        res = self.COMPLEX_ELE_ERROR.match(str(err))
        if res:
            return res.groupdict()

        raise ValueError(f"OTHER ERROR DETECTED: {err}")

    def compare_and_replace_complex_type(
        self,
        complex_type_name: str,
        comprehensive_replacement: str):
        """
        Compare elements in an existing complexType and replace it if all elements 
        match the comprehensive definition.

        Args:
            complex_type_name (str): Name of the complexType to check and 
                potentially replace.
            comprehensive_replacement (str): Comprehensive XML string for the 
                replacement complexType.
        """
        try:
            # Parse the XSD file
            root = self.tree.getroot()
            ns = {"xsd": "http://www.w3.org/2001/XMLSchema"}

            # Debug: Log the XSD root
            print(f"Debug: Parsed XSD root: {root.tag}")

            # Locate the complexType by name
            existing_complex_type = root.xpath(
                f"//xsd:complexType[@name='{complex_type_name}']",
                namespaces=ns
            )
            if not existing_complex_type:
                print(f"Debug: ComplexType '{complex_type_name}' not found. Skipping.")
                return

            existing_sequence = existing_complex_type[0].find(
                "xsd:sequence", namespaces=ns
            )
            if existing_sequence is None:
                print(
                    f"Debug: ComplexType '{complex_type_name}' does not have a "
                    "sequence. Skipping."
                )
                return

            # Extract all element names in the existing complexType
            existing_elements = {
                elem.attrib["ref"]
                for elem in existing_sequence.findall("xsd:element", namespaces=ns)
            }
            print(f"Debug: Existing elements in '{complex_type_name}': "
                f"{existing_elements}")

            # Parse the comprehensive replacement to compare
            replacement_tree = etree.fromstring(
                f"""<xsd:schema xmlns:xsd="http://www.w3.org/2001/XMLSchema">
                {comprehensive_replacement}
                </xsd:schema>"""
            )
            replacement_sequence = replacement_tree.find(
                ".//xsd:sequence", namespaces=ns
            )

            if replacement_sequence is None:
                print(
                    "Debug: Comprehensive replacement does not have a sequence. "
                    "Invalid input."
                )
                return

            replacement_elements = {
                elem.attrib["ref"]
                for elem in replacement_sequence.findall("xsd:element", namespaces=ns)
            }
            print(f"Debug: Comprehensive replacement elements: {replacement_elements}")

            # Check if all existing elements are in the comprehensive replacement
            if existing_elements.issubset(replacement_elements):
                print(
                    f"Debug: All elements in '{complex_type_name}' are covered by "
                    "the replacement. Proceeding with replacement."
                )
                # Replace the complexType
                parent = existing_complex_type[0].getparent()
                parent.remove(existing_complex_type[0])
                parent.append(replacement_tree[0])
                # Save the updated XSD
                self.tree.write(
                    str(self.xsd_path), pretty_print=True, xml_declaration=True,
                    encoding="UTF-8"
                )
                print(
                    f"Debug: ComplexType '{complex_type_name}' successfully "
                    f"replaced in {self.xsd_path}."
                )
            else:
                print(
                    "Debug: Existing elements are not fully covered by the "
                    "replacement. No changes made."
                )

        except Exception as e:
            print(f"Error: {e}")
            raise

    def add_missing_elements(self,
                             complex_type_name: str,
                             element_name: str,
                             element_type: str = "ImageType"):
        """
        Dynamically updates an XSD file to declare and reference a missing element.

        Args:
            xsd_path (Path): Path to the XSD file.
            complex_type_name (str): Name of the complexType to update.
            element_name (str): Name of the missing element.
            element_type (str): Type of the missing element.
        """
        if not self.xsd_path.exists():
            raise FileNotFoundError(f"No schema.xsd found at {self.xsd_path}")

        # Parse the XSD file
        root = self.tree.getroot()
        ns = {"xsd": "http://www.w3.org/2001/XMLSchema"}

        # 1. Ensure the element is globally declared
        existing_element = root.xpath(f"//xsd:element[@name='{element_name}']", namespaces=ns)
        if not existing_element:
            global_declaration = etree.Element(f"{{{ns['xsd']}}}element", attrib={
                "name": element_name,
                "type": element_type,
            })
            # Append global declaration just before the closing </xsd:schema>
            root.insert(len(root) - 1, global_declaration)
            print(f"Declared new element: name='{element_name}', type='{element_type}'")

        # 2. Add reference to the complexType's sequence
        complex_type_nodes = root.xpath(f"//xsd:complexType[@name='{complex_type_name}']", namespaces=ns)
        if not complex_type_nodes:
            raise ValueError(f"ComplexType '{complex_type_name}' not found in the XSD.")

        sequence = complex_type_nodes[0].find("xsd:sequence", namespaces=ns)
        if sequence is None:
            # Create <xsd:sequence> if missing
            sequence = etree.SubElement(complex_type_nodes[0], f"{{{ns['xsd']}}}sequence")

        # Check if the reference already exists
        ref_exists = sequence.xpath(f"xsd:element[@ref='{element_name}']", namespaces=ns)
        if not ref_exists:
            ref_element = etree.Element(f"{{{ns['xsd']}}}element", attrib={
                "ref": element_name,
                "minOccurs": "0",
            })
            sequence.append(ref_element)
            print(f"Referenced element='{element_name}' in complexType='{complex_type_name}'")

        # 3. Write the updated XSD back to the file
        self.tree.write(str(self.xsd_path), pretty_print=True, xml_declaration=True, encoding="UTF-8")
        print(f"Updated XSD saved to: {self.xsd_path}")

        # 6) Finally, regenerate the Pydantic models with the updated XSD
        self.update_schema()

    def add_data(self):
        complex_type = "VehicleType"

        # Create ONE well-formed snippet that:
        # 1) Starts with <xsd:complexType name="VehicleType">
        # 2) Has the <xsd:sequence> with all needed <xsd:element ref="..."/>
        # 3) Closes the complexType
        # 4) Declares any new global xsd:elements afterwards

        replacement_xml = """
<xsd:complexType name="VehicleType">
    <xsd:sequence>
        <!-- Combined snippet 1, plus the new references from snippet 2 -->
        <xsd:element ref="Front" minOccurs="0"/>
        <xsd:element ref="Frontleftoblique" minOccurs="0"/>
        <xsd:element ref="Left" minOccurs="0"/>
        <xsd:element ref="Backleftoblique" minOccurs="0"/>
        <xsd:element ref="Back" minOccurs="0"/>
        <xsd:element ref="Backrightoblique" minOccurs="0"/>
        <xsd:element ref="Right" minOccurs="0"/>
        <xsd:element ref="Frontrightoblique" minOccurs="0"/>
        <xsd:element ref="Top" minOccurs="0"/>
        <xsd:element ref="Undercarriage" minOccurs="0"/>
        <xsd:element ref="Fuelsystem" minOccurs="0"/>
        <xsd:element ref="Interior1strow" minOccurs="0"/>
        <xsd:element ref="Int1strow-driverairbag" minOccurs="0"/>
        <xsd:element ref="Int1strow-driverfrontalairbags" minOccurs="0"/>
        <xsd:element ref="Int1strow-driversideairbags" minOccurs="0"/>
        <xsd:element ref="Int1strow-passengerairbag" minOccurs="0"/>
        <xsd:element ref="Int1strow-passengerfrontalairbags" minOccurs="0"/>
        <xsd:element ref="Int1strow-passengersideairbags" minOccurs="0"/>
        <xsd:element ref="Int1strow-otherairbag" minOccurs="0"/>
        <xsd:element ref="Int1strow-childrestraint" minOccurs="0"/>
        <xsd:element ref="Interior2ndrow" minOccurs="0"/>
        <xsd:element ref="Int2ndrow-airbag" minOccurs="0"/>
        <xsd:element ref="Int2ndrow-childrestraint" minOccurs="0"/>
        <xsd:element ref="Interiorotherrow" minOccurs="0"/>
        <xsd:element ref="Interior-childrestraint" minOccurs="0"/>
        <xsd:element ref="Vehicleidentifiers" minOccurs="0"/>
        <xsd:element ref="Miscellaneous" minOccurs="0"/>
    </xsd:sequence>
</xsd:complexType>

<!-- Now declare any global elements needed -->
<xsd:element name="Int1strow-childrestraint" type="ImageType"/>
<xsd:element name="Int1strow-driverairbag" type="ImageType"/>
<xsd:element name="Int1strow-driverfrontalairbags" type="ImageType"/>
<xsd:element name="Int1strow-driversidealairbags" type="ImageType"/>
<xsd:element name="Int1strow-otherairbag" type="ImageType"/>
<xsd:element name="Int1strow-passengerairbag" type="ImageType"/>
<xsd:element name="Int1strow-passengersideairbags" type="ImageType"/>
<xsd:element name="Int1strow-passengerfrontalairbags" type="ImageType"/>
<xsd:element name="Int2ndrow-airbag" type="ImageType"/>
<xsd:element name="Int2ndrow-childrestraint" type="ImageType"/>
<xsd:element name="Interior-childrestraint" type="ImageType"/>
<xsd:element name="Interior1strow" type="ImageType"/>
<xsd:element name="Interior2ndrow" type="ImageType"/>
<xsd:element name="Interiorotherrow" type="ImageType"/>
<xsd:element name="Intrusion" type="SketchType"/>
<xsd:element name="Intrusion2" type="SketchType"/>
<xsd:element name="Isides" type="SketchType"/>
<xsd:element name="Itop" type="SketchType"/>
<xsd:element name="Jends" type="SketchType"/>
<xsd:element name="Jsides" type="SketchType"/>
<xsd:element name="Jtop" type="SketchType"/>
<xsd:element name="Kends" type="SketchType"/>
<xsd:element name="Ksides" type="SketchType"/>
<xsd:element name="Ktop" type="SketchType"/>
<xsd:element name="Left" type="ImageType"/>
<xsd:element name="Lends" type="SketchType"/>
<xsd:element name="Lsides" type="SketchType"/>
<xsd:element name="Ltop" type="SketchType"/>
<xsd:element name="Mends" type="SketchType"/>
<xsd:element name="Miscellaneous" type="ImageType"/>
<xsd:element name="Msides" type="SketchType"/>
<xsd:element name="Mtop" type="SketchType"/>
<xsd:element name="Nends" type="SketchType"/>
<xsd:element name="Nsides" type="SketchType"/>
<xsd:element name="Ntop" type="SketchType"/>
<xsd:element name="Oends" type="SketchType"/>
"""
        # Only call compare_and_replace_complex_type once:
        self.compare_and_replace_complex_type(complex_type, replacement_xml)

    def update_schema(self):
        """Regenerate the Pydantic Model from updated schema.xsd.

        Some schemas have slight changes that need to carry through to the
        pydantic model.  Most changes will involve the naming conventions
        for diagrams and images that were not in coded dataset.

        Absolute path: "/home/wpierce/SimpleDDEX_backup/ddexsync/generated"

        years: 2000 to 2015

        generated:
            mod_2000:
                > __pycache__
                > .ruff_cache
                __init__.py
                generated.py
                schema.xsd
            mod_2001:
                > __pycache__
                > .ruff_cache
                __init__.py
                generated.py
                schema.xsd
            ...
        """
        self.add_data()
        # Sanity checks
        if not self.year_dir.exists():
            raise FileNotFoundError(f"Folder not found for year {self.nass_case.case_year}: {self.year_dir}")
        if not self.xsd_path.exists():
            raise FileNotFoundError(f"schema.xsd not found for year {self.nass_case.case_year} in {self.year_dir}")

        print(f"\n=== Regenerating schema for year {self.nass_case.case_year} ===")
        print(f"  - Using existing {self.xsd_path}")

        # Remove old auto-generated .py files but keep schema.xsd & init if you prefer
        # If you want to nuke everything, you could do: shutil.rmtree(year_dir)
        # Instead, let's carefully remove all .py except __init__.py:
        for py_file in self.year_dir.glob("*.py"):
            if py_file.name != "__init__.py":
                print(f"Removing old generated file: {py_file}")
                py_file.unlink()

        # Now run xsdata in single-package mode again
        cmd = [
            "xsdata",
            "generate",
            "--output", "pydantic",
            "--structure-style", "single-package",
            str(self.xsd_path),
        ]
        # print(f"  - Running: {' '.join(cmd)} in cwd={year_dir}")
        result = run(cmd, cwd=self.year_dir)
        for py_file in self.year_dir.glob("*.py"):
            if py_file.name == "__init__.py":

                fix_model_init(py_file)


def process_xml(xml_file_path):
    context = etree.iterparse(xml_file_path, events=("end",), tag="Case")
    for _, elem in context:
        # Convert the <Case> element to string
        case_xml = etree.tostring(elem, encoding="unicode")
        data = xmltodict.parse(case_xml)

        # data is now a big dict. Grab what you need:
        case_id = data["Case"].get("@caseID")
        # ... other fields ...

        yield {"case_id": case_id}  # or do something else

        # clear memory
        elem.clear()
        while elem.getprevious() is not None:
            del elem.getparent()[0]


async def get_schema(year: int):
    """
    1) Make a folder ddexsync/generated/mod_{year}
    2) Download XSD into that folder as schema.xsd
    3) Run xsdata generate with --output pydantic --structure-style single-package
       so the code is written right there in mod_{year}/.
    4) Each year is physically isolated in its own folder, no merges at all.
    """

    # Where you want everything: /home/wpierce/SimpleDDEX_backup/ddexsync/generated/
    root_dir = Path("/home/wpierce/SimpleDDEX_backup/ddexsync/generated")
    root_dir.mkdir(parents=True, exist_ok=True)

    # The dedicated folder for this year
    year_dir = root_dir / f"mod_{year}"

    # Remove the folder if it already exists, so we don't get leftover code
    if year_dir.exists():
        #print(f"Removing old folder: {year_dir}")
        shutil.rmtree(year_dir)

    # Re-create an empty folder
    year_dir.mkdir()

    # Download the XSD
    #print(f"\n=== YEAR {year}: Fetching and generating code ===")
    xsd_url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?GetXSD&schema=cds{year}.xsd&year={year}"
    xsd_data = await fetch_xml(xsd_url)

    # Save it inside that folder as schema.xsd
    xsd_path = year_dir / "schema.xsd"
    xsd_path.write_text(xsd_data, encoding="utf-8")
  #  print(f"  - Wrote {xsd_path}")

    # Now run xsdata, telling it to write code in the current directory (year_dir)
    cmd = [
        "xsdata",
        "generate",
        "--output", "pydantic",
        "--structure-style", "single-package",
        str(xsd_path),
    ]
  # @# print(f"  - Running: {' '.join(cmd)} in cwd={year_dir}")

    # Using cwd=year_dir means xsdata will generate code *in that folder*
    result = run(cmd, cwd=year_dir)

    # if result.returncode != 0:
    #     print(f"!!! xsdata failed for year={year}")
    # else:
    #     print(f"  - Done. Check folder: {year_dir} for generated .py files")

def get_unique_years(pdfs: List[Path]):
    year_set = set([])
    for r in sorted(pdfs, key=lambda x: x.stem):
        res = RID.match(Path(r).stem)
        if res.group("year") not in year_set:
            year_set.add(res.group("year"))
            #print(res)
            continue
        continue
    return year_set


async def case_case(case_year=2006,
                    psu='48',
                    case_num='075',
                    session: Optional[ClientSession] = None):

    ncase = await NassCase.create(case_year=case_year,
                                  psu=psu,
                                  case_num=case_num)

    res = NassXSD(nass_case=ncase)
    data = await res.get_case()
    return data
    # except Exception as e:
    #     raise(e)
    #     print(traceback.format_exc())
            
async def get_all_schema_xsd():
    await asyncio.gather(*[asyncio.Task(get_schema(yr)) for yr in range(2006, 2007, 1)])


def update_all_schema():
    for dt in range(2006, 2007, 1):
        print(f"--------- START YEAR {dt} ----------------")
        dta = NassCase(case_year=dt)
        xsd_pth = NassXSD(nass_case=dta)
        xsd_pth.update_schema()
        print(f"--------- END YEAR {dt} ----------------")

    exit()


if __name__ == "__main__":
    # asyncio.run((get_all_schema_xsd()))
    
    # # Schema and data URLs
    # # 2006-48-075-v1.PDF
    # update_all_schema()
    ndata = asyncio.run(case_case(case_year=2006,
                                  psu='48',
                                  case_num='075'))
    
    print(ndata)
    exit()

    schema_url = "https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?GetXSD&schema=cds2011.xsd&year=2011"
    data_url = "https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?GetXML&caseid=785014533&year=&transform=0&docInfo=0"

    # URL of the XML data
    url = "https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?GetXML&caseid=785014533&year=&transform=0&docInfo=0"

    get_case(785014533, 2011)
    exit()
    # res = fetch_xml(url)
    # print(res)

    # exit()
    RID = re.compile(
        r"(?P<year>\d{4})-(?P<region>\d{2})-(?P<case>\d{3})-v(?P<veh>\d+)(?:[-_](?P<module>ROS|ACM))?",
        re.IGNORECASE
    )
