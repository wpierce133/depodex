import asyncio
import aiohttp
import subprocess
import tempfile
import aiofiles
import os
from xsdata.formats.dataclass.parsers import XmlParser
from pathlib import Path
import json
from lxml import html, etree
import xmltodict
from bs4 import BeautifulSoup
from pywebcopy import save_webpage
import pydantic
from pywebcopy import save_website
from pyppeteer import launch
from urllib.parse import urljoin
from typing import Set

# from ddexsync.nhtsa_models.cds2011.site import Case  # Pydantic model
from pyppeteer.browser import Browser


def clean_init_file(output_dir: str, tmp_nm: str):
    """
    Cleans up the __init__.py file to remove temp file references.
    """
    tmp_nm = f".{Path(tmp_nm).stem}"

    init_file_path = os.path.join(output_dir, "__init__.py")
    if not os.path.exists(init_file_path):
        raise ValueError("Path not found")
        return

    with open(init_file_path, "r") as file:
        lines = file.readlines()

    cleaned_lines = []
    for line in lines:
        print(f"TEMP LINE = {tmp_nm}")
        if "import" in line and tmp_nm in line:
            # Replace temp filename with correct package path
            corrected_line = line.replace(tmp_nm, "")
            cleaned_lines.append(corrected_line)
        else:
            cleaned_lines.append(line)

    with open(init_file_path, "w") as file:
        file.writelines(cleaned_lines)

    print(f"[INFO] Cleaned up __init__.py in {output_dir}")


async def fetch_xsd(url: str) -> str:
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as response:
            return await response.text()


def generate_models_from_xsd(xsd_content: str, output_dir: str, package_name: str):
    import tempfile
    import subprocess
    import os
    print("PACKAGE NAME: ", package_name)

    # Write XSD to a temporary file
    with tempfile.NamedTemporaryFile(suffix=".xsd", delete=False) as tmpfile:
        tmp_xsd_path = tmpfile.name
        tmpfile.write(xsd_content.encode("utf-8"))

    try:
        os.makedirs(output_dir, exist_ok=True)

        # Correct xsdata command
        cmd = [
            "xsdata",
            "generate",
            "--output", "pydantic",
            "--package", package_name,
            tmp_xsd_path
        ]

        subprocess.run(cmd, check=True)
        print(f"[INFO] Models generated in {output_dir}")
        pkgm = "/".join(package_name.split(".")[-2:])
        # Clean up __init__.py to remove temp imports
        #clean_init_file(output_dir, tmpfile)
        
        fl = Path(output_dir).joinpath(pkgm).glob("*.py")
        for f in fl:
            print(f"STEM = {f.stem}, pth={Path(tmpfile).stem}")


        # Ensure __init__.py exists for proper imports
        init_path = os.path.join(output_dir, "__init__.py")
        if not os.path.exists(init_path):
            open(init_path, 'a').close()

    except subprocess.CalledProcessError as e:
        print(f"[ERROR] Failed to generate models: {e}")

    finally:
        if os.path.exists(tmp_xsd_path):
            os.remove(tmp_xsd_path)


async def process_years(start_year: int, end_year: int, base_output_dir: str):
    tasks = []

    for year in range(start_year, end_year + 1):
        # URLs for source and site schemas
     
        url_source = (
                    f"https://crashviewer.nhtsa.dot.gov/nass-cds/"
                    f"CaseForm.aspx?GetXSD&schema=cds{year}.xsd&year={year}"
                )
        url_site = (
            f"https://crashviewer.nhtsa.dot.gov/nass-cds/"
            f"CaseForm.aspx?GetXSD&schema=cds{year}.xsd&year={year}"
        )
        # Output directories for source and site
        output_dir_source = os.path.join(base_output_dir, f"cds{year}", "source")
        output_dir_site = os.path.join(base_output_dir, f"cds{year}", "site")

        # Package names for source and site
        package_name_source = f"ddexsync.nhtsa_models.cds{year}.source"
        package_name_site = f"ddexsync.nhtsa_models.cds{year}.site"

        # Add tasks for both source and site schemas
        tasks.append(process_single_year(url_source, output_dir_source, package_name_source, year))
        tasks.append(process_single_year(url_site, output_dir_site, package_name_site, year))

    await asyncio.gather(*tasks)


async def process_single_year(url: str, output_dir: str, package_name: str, year: int):
    try:
        xsd_data = await fetch_xsd(url)
        print(f"[INFO] Downloaded XSD for {year}")
        generate_models_from_xsd(xsd_data, output_dir, package_name)
    except Exception as e:
        print(f"[ERROR] Failed to process {year}: {e}")


async def fetch_and_parse_xml(case_id: str, year: str):
    from ddexsync.nhtsa_models.cds2011.site import Case  # Pydantic model
    #url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?ViewXML&CaseID={case_id}&year={year}"
    #url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?xsl=main.xsl&CaseID={case_id}"
    #url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/GetXml.aspx?CaseID={case_id}&year={year}"
    url = (
            f"https://crashviewer.nhtsa.dot.gov/nass-cds/"
            f"CaseForm.aspx?GetXSD&schema=cds{year}.xsd&year={year}"
        )
    

    print(url)

    #https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?GetXSD&schema=cds2011.xsd&year=2011
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as response:
            if response.status == 200:
                xml_data = await response.text()
                print(xml_data[:500])

                try:
                    # Convert XML to dict
                    xml_dict = xmltodict.parse(xml_data)
                    
                    exit()
                    
                    # Load dict into Pydantic model
                    case_model = Case.model_validate(xml_dict.get("Case", {}))  # Adjust key if needed

                    print(f"[INFO] Successfully parsed Case ID: {case_model.CaseID}")
                    return case_model

                except Exception as e:
                    print(f"[ERROR] Failed to parse XML for Case ID {case_id}: {e}")

            else:
                print(f"[ERROR] Failed to download XML for Case ID {case_id}")

# Import your xsdata-generated Pydantic model.
# (Make sure the import path below is correct for your project.)

import asyncio
import os
import json
from pathlib import Path
from urllib.parse import urljoin

import aiohttp
import aiofiles
import xmltodict
from lxml import etree
from bs4 import BeautifulSoup
from pyppeteer import launch
import pydantic

# Import your xsdata-generated Pydantic model.

from bs4 import BeautifulSoup
from collections import OrderedDict
from pprint import pprint


# --- Image Downloading ---

async def download_file(url: str, session: aiohttp.ClientSession, dest: str):
    """
    Download a file (such as an image) asynchronously and save it to the destination.
    """
    async with session.get(url) as response:
        if response.status == 200:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            async with aiofiles.open(dest, "wb") as f:
                await f.write(await response.read())
            print(f"[INFO] Downloaded image: {dest}")
        else:
            print(f"[ERROR] Failed to download {url}, status: {response.status}")


def scrape_page(scrape_page: int):
    main_url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?ViewText&CaseID={scrape_page}&xsl=textonly.xsl&websrc=true"
    save_webpage(
        url=main_url,
        project_folder=str(base_scrape_dir),
        project_name="NHTSA",
        bypass_robots=True,
        debug=True,
        open_in_browser=False,
        delay=None,
        threaded=False,
        )

# --- Entry Point ---

import re
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field

# ------------------------------------------------------------------------
# 1) Utility Functions
# ------------------------------------------------------------------------

def fix_class_name(name: str) -> str:
    """
    Convert an arbitrary name (like 'Cause(s)OfDeath') into a valid Python class name.
    Removes punctuation/parentheses, then does CamelCase.
    Example: "Cause(s)OfDeath" -> "CausesOfDeath"
    """
    # Remove parentheses
    name = re.sub(r"[()]", "", name)
    # Remove or replace invalid chars (just remove them here)
    name = re.sub(r"[^A-Za-z0-9_]+", "", name)

    # Naive CamelCase: split on underscores, capitalize each part
    parts = name.split("_")
    parts = [p.capitalize() for p in parts if p]
    return "".join(parts)

def fix_field_name(label: str) -> str:
    """
    Convert a string label (e.g. 'Case Number') to a pythonic field name (snake_case).
    Removes parentheses/colons/dashes, etc. Example: "Case Number:" -> "case_number"
    """
    label = label.lower()
    # remove parentheses, colons, dashes, etc.
    label = re.sub(r"[():\-]+", "", label)
    # replace non-alphanumeric with spaces
    label = re.sub(r"[^a-z0-9]+", " ", label)
    # strip and replace spaces with underscores
    label = re.sub(r"\s+", "_", label.strip())
    return label

def is_builtin_type(typ: str) -> bool:
    """
    Naive check if 'typ' is a builtin/standard type 
    (e.g. 'str', 'int', 'List[str]', 'Optional[int]', etc.).
    """
    builtins = {"str", "int", "float", "bool"}
    if typ in builtins:
        return True
    # Handle generics like List[Foo], Optional[Bar], etc.
    if typ.startswith("List[") or typ.startswith("Optional["):
        inner = typ[typ.find("[")+1 : -1]  # content inside brackets
        return is_builtin_type(inner)
    return False

def topological_sort(class_dependencies: Dict[str, Set[str]]) -> List[str]:
    """
    Performs a topological sort on classes given their dependencies.
    Example of dependencies dict:
      {
        "CaseSummary": {"Vehicles"},  # means: CaseSummary depends on Vehicles
        "Vehicles": {"Persons"},
        ...
      }
    Returns a list of class names in an order such that each class
    appears *after* any it depends on (i.e. no forward-reference errors).
    """
    all_nodes = set(class_dependencies.keys())
    for deps in class_dependencies.values():
        all_nodes |= deps

    # Build adjacency (reverse edges).
    edges: Dict[str, Set[str]] = {}
    indegree: Dict[str, int] = {}
    for node in all_nodes:
        edges[node] = set()
        indegree[node] = 0

    # If A depends on B => B -> A in the adjacency
    for a, dep_set in class_dependencies.items():
        for b in dep_set:
            edges[b].add(a)
            indegree[a] += 1

    # Collect nodes with indegree 0
    queue = [n for n in all_nodes if indegree[n] == 0]
    result = []

    while queue:
        node = queue.pop()
        result.append(node)
        for child in edges[node]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)

    return result

# ------------------------------------------------------------------------
# 2) Data Structures (ParsedClass / ParsedField)
# ------------------------------------------------------------------------

class ParsedField(BaseModel):
    """
    Represents one field in a Pydantic model:
      e.g. field_name="case_number", type_hint="str", required=True
    """
    field_name: str
    type_hint: str
    required: bool = True

class ParsedClass(BaseModel):
    """
    Represents a single generated class, with a name, fields, and a set of
    dependencies (i.e. other classes it references).
    """
    name: str
    fields: List[ParsedField] = []
    dependencies: Set[str] = set()

    def add_field(self, field_label: str, type_hint: str, required: bool = True):
        """
        Add a field to this class. If the type hint references another custom class,
        record that dependency.
        """
        field_name = fix_field_name(field_label)
        pf = ParsedField(field_name=field_name, type_hint=type_hint, required=required)
        self.fields.append(pf)

        # Check if type_hint references a custom class
        refs = self._extract_class_refs(type_hint)
        for r in refs:
            if not is_builtin_type(r):
                self.dependencies.add(r)

    @staticmethod
    def _extract_class_refs(type_hint: str) -> List[str]:
        """
        For something like 'List[Vehicle]', returns ['Vehicle'].
        For 'Optional[Belt]', returns ['Belt'].
        For 'str' or 'int', returns [].
        """
        raw = type_hint
        pattern = r"(List|Optional)\[([^\]]+)\]"
        while True:
            m = re.search(pattern, raw)
            if not m:
                break
            raw = m.group(2)  # strip outer generics
        # Now if what's left is capitalized, treat it as a custom class
        if raw and not is_builtin_type(raw):
            return [raw]
        return []

    def to_code(self) -> str:
        """
        Produce Python code for this class in standard Pydantic form.
        """
        lines = [f"class {self.name}(BaseModel):"]
        if not self.fields:
            lines.append("    pass\n")
            return "\n".join(lines)

        for f in self.fields:
            if f.required:
                lines.append(f"    {f.field_name}: {f.type_hint} = Field(...)")
            else:
                lines.append(f"    {f.field_name}: Optional[{f.type_hint}] = Field(None)")
        lines.append("")
        return "\n".join(lines)

# ------------------------------------------------------------------------
# 3) The Parser (SchemaParser)
# ------------------------------------------------------------------------

class SchemaParser:
    """
    Example parser that walks your "all_groups" data structure and
    constructs `ParsedClass` objects. Adapt the logic inside parse_groupings
    to match your real HTML/JSON shape, subtable logic, plural detection, etc.
    """
    def __init__(self):
        # All parsed classes by name
        self.classes_by_name: Dict[str, ParsedClass] = {}
        # A stack to represent "current context" or nesting
        self.class_stack: List[ParsedClass] = []

    def _get_or_create_class(self, raw_name: str) -> ParsedClass:
        """
        Convert raw_name (e.g. "CDS Case Viewer") into a class name ("CdsCaseViewer"),
        create a ParsedClass if not exists, push it onto the stack, and return it.
        """
        cname = fix_class_name(raw_name)
        if cname not in self.classes_by_name:
            pc = ParsedClass(name=cname)
            self.classes_by_name[cname] = pc
        else:
            pc = self.classes_by_name[cname]

        self.class_stack.append(pc)
        return pc

    def _pop_class(self):
        """Pop the most recent class off the stack."""
        if self.class_stack:
            self.class_stack.pop()

    def parse_groupings(self, all_groups: List[List[Dict]]) -> None:
        """
        all_groups is something like:
          [
            [ { "table": [ ... ] } ],
            [ { "table": [ ... ] } ],
            ...
          ]
        Each outer list is one "GROUPING".
        Each grouping might contain multiple dicts, each with { "table": [...] }.

        For demonstration, we do a minimal pass:

          - If a <tr> row has class="title", we start a new top-level class.
          - If a <tr> row has class="subtitle", we parse "Case Number: 123" -> field.
          - If a <tr> row has class="chapter", we create a new class and link from the parent.
          - If a <tr> row has class="heading", we do something similar.

        You'll expand this logic to handle subtable headings, plural logic, etc.
        """
        for grouping in all_groups:
            # grouping is a list of dicts, each probably has "table" key
            for grouping_dict in grouping:
                tables = grouping_dict.get("table", [])
                for tbl in tables:
                    # check table attributes if needed
                    tbl_class_list = tbl.get("_attributes", {}).get("class", [])

                    # Now process the <tr> rows
                    for row in tbl.get("tr", []):
                        row_class_list = row.get("_attributes", {}).get("class", [])

                        # Example detection of "title"
                        if "title" in row_class_list:
                            # create a new top-level class
                            text = ""
                            if "td" in row and row["td"]:
                                text = row["td"][0].get("_value", "")
                            self._get_or_create_class(text)

                        # "subtitle" => parse "Case Number: 2011-82-094" => field
                        elif "subtitle" in row_class_list:
                            if self.class_stack and "td" in row and row["td"]:
                                st_text = row["td"][0].get("_value", "")
                                if ":" in st_text:
                                    key, val = st_text.split(":", 1)
                                    current = self.class_stack[-1]
                                    current.add_field(key, "str", required=True)

                        # "chapter" => new class, link from parent
                        elif "chapter" in row_class_list:
                            # e.g. row['th'][0]['_value'] = "CDS Summary"
                            for th_item in row.get("th", []):
                                chapter_text = th_item.get("_value", "")
                                if chapter_text:
                                    new_cls = self._get_or_create_class(chapter_text)
                                    # link from parent's class
                                    if len(self.class_stack) > 1:
                                        parent = self.class_stack[-2]
                                        parent.add_field(chapter_text, new_cls.name)
                            # see if there's an anchor with "(top of page)"
                            for td_item in row.get("td", []):
                                for a in td_item.get("a", []):
                                    if "(top of page)" in a.get("_value", ""):
                                        # done with this child class
                                        self._pop_class()

                        # "heading" => might mean a new section/class
                        elif "heading" in row_class_list and len(row_class_list) == 1:
                            heading_text = ""
                            if "th" in row and row["th"]:
                                heading_text = row["th"][0].get("_value", "")
                            if heading_text:
                                new_cls = self._get_or_create_class(heading_text)
                                # link from parent's class
                                if len(self.class_stack) > 1:
                                    parent = self.class_stack[-2]
                                    parent.add_field(heading_text, new_cls.name)

                        # You could detect subtable with row_class="label heading", parse columns as fields, etc.
                        # e.g. if "subtable" in tbl_class_list, interpret this differently.
                        # etc. (omitted for brevity).
            
            # done with this grouping
            # if your logic requires popping classes, do so here
            # or keep them open if next grouping is nested, etc.

        # After we've parsed everything, pop any remaining contexts
        while self.class_stack:
            self._pop_class()

    def generate_code(self) -> str:
        """
        1) Gather dependencies
        2) Topological sort
        3) Output Pydantic code in sorted order.
        """
        class_deps = {}
        for cname, pc in self.classes_by_name.items():
            class_deps[cname] = pc.dependencies

        sorted_names = topological_sort(class_deps)

        lines = [
            "from pydantic import BaseModel, Field",
            "from typing import List, Optional",
            "",
        ]
        # Generate each class in sorted order
        for cname in sorted_names:
            pc = self.classes_by_name[cname]
            lines.append(pc.to_code())

        # The final code will have "leaf" classes (with no dependencies) first,
        # and "root" classes (that depend on everything else) last.
        return "\n".join(lines)


if __name__ == "__main__":
    import html_to_json
    myfiles = Path("/mnt/chromeos/MyFiles/Downloads")
    cdr = myfiles.joinpath("cdr")
    base_scrape_dir = cdr.joinpath("scrapes")


    cdr.mkdir(parents=True, exist_ok=True)
    base_scrape_dir.mkdir(parents=True, exist_ok=True)

    case_id = "785014533"

    main_url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?xsl=main.xsl&CaseID={case_id}"
    main_url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?xsl=main.xsl&CaseID=785014533"

    html_files = base_scrape_dir.glob(f"**/**/*{case_id}*.html")

    import pandas as pd

    
    for hh in html_files:
        with hh.open('r') as ofile:
            doc = ofile.read()

        soup = BeautifulSoup(doc, 'lxml')

        d = OrderedDict()
        for th, td in zip(soup.select('th'), soup.select('td')[::2]):
            ff = td.text.strip().splitlines()
            if len(ff) > 0 and len(th.text.strip()) > 0:
                d[th.text.strip()] = ff

        # for i, k in d.items():
        #     print(i)
        # print(doc)
        # output_json = html_to_json.convert(doc)
        # #res = json.dumps(output_json, indent=1)
        # print(output_json)
        
        # def recurse_load(idict: dict)
        #     #res = json.loads(output_json)
        #     results = {}
        #     for k, v in idict.items():
        #         if isinstance(v, dict):
        #             results = [recurse_load(v)]
  
        tables = soup.findAll("table")
        ts = []
        groups = []
        for table in tables:
            if table.findParent("table") is None:
                ts = [str(table)]
                groups.append(ts)

        idx = 0
        finished = False
        all_groups = []


        for grp in groups:
            cluster = []
            for tt in grp:
                try:
                    output_json = html_to_json.convert(tt, capture_element_attributes=False)
                except:
                    print("ERROR", tt)
                    continue
                cluster.append(output_json)
            print("GROUPING")
            print(cluster)
            print("-" * 80)
            all_groups.append(cluster)

            idx += 1

    pth = "/home/wpierce/SimpleDDEX_backup/ddexsync/boilerplate/2011_model.py"

    for grp in all_groups:
        if "Vehicle 1 -" in str(grp):
            if "ID: 730384566" in str(grp):
                print("THE ISSSSSSSSSSSSSSSSSSS")
                print(grp)
                print("-"* 80)
            else:
                print("Vehicle")
                print(grp)
                print("*")

    exit()
    parser = SchemaParser()
    parser.parse_groupings(all_groups)
    code_output = parser.generate_code()
    print(code_output)

    with open(pth, 'w') as ofile:
        ofile.write(code_output)

# async def main():
#     base_scrape_dir = "./scrapes"
#     Path(base_scrape_dir).mkdir(parents=True, exist_ok=True)
    
#     case_id = "785014533"
#     year = "2011"   # Not used directly in this snippet, but available if needed.
    
#     await download_case_data(case_id, year, base_scrape_dir)
    
#     # Example: Load the saved model.
#     saved_file = os.path.join(base_scrape_dir, f"case_{case_id}.json")
#     try:
#         loaded_case = await load_model_from_file(saved_file)
#         print(f"[INFO] Loaded Case Model: {loaded_case}")
#     except Exception as e:
#         print(f"[ERROR] Failed to load saved model: {e}")

# if __name__ == "__main__":



#     asyncio.run(main())
# Step 1: write helper function to pythonic style
# Vehicle -> vehicle
# # DamagePlane -> damage_plane

# [{'table': [{'tr': [{'th': [{'_value': 'Vehicle'}, {'_value': 'Year'}, {'_value': 'Make'}, {'_value': 'Model'}, {'_value': 'Damage Plane'}, {'_value': 'Severity'}]}, {'td': [{'_value': '1'}, {'_value': '2005'}, {'_value': 'VOLKSWAGEN'}, {'_value': "JETTA ('81-'92)"}, {'_value': 'Front'}, {'_value': 'Moderate'}]}, {'td': [{'_value': '2'}, {'_value': '2006'}, {'_value': 'CHEVROLET'}, {'_value': 'G-SERIES VAN'}, {'_value': 'Left Side'}, {'_value': 'Moderate'}]}]}]}]
# [[Vehicle, Year, Make, Model, DamagePlane, Severity], [next set of values....]]
# "vehicle"
# "year"
# "make"
# "model"
# "damage_plane"
# # "severity"