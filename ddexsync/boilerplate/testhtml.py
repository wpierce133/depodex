import re
from typing import Dict, List, Set, Optional, Union
from pydantic import BaseModel, Field
from pathlib import Path
import pandas as pd

# -----------------------------------------------------------------------------
# 1) Utility Functions
# -----------------------------------------------------------------------------

def fix_class_name(name: str) -> str:
    """
    Convert an arbitrary name (like 'Crash Overview - Summary') into a valid Python class name.
    Removes non-alphanumeric characters and applies CamelCase.
    Example: "Crash Overview - Summary" -> "CrashOverviewSummary"
    """
    # Remove non-alphanumeric characters
    name = re.sub(r"[^A-Za-z0-9 ]+", "", name)
    # Split by spaces and capitalize each part
    parts = name.split()
    parts = [part.capitalize() for part in parts]
    return "".join(parts)

def fix_field_name(label: str) -> str:
    """
    Convert a string label (e.g. 'Case Number') to a pythonic field name (snake_case).
    Removes unwanted characters and replaces spaces with underscores.
    Example: "Case Number:" -> "case_number"
    """
    label = label.lower()
    # Remove unwanted characters
    label = re.sub(r"[^a-z0-9 ]+", "", label)
    # Replace spaces with underscores
    label = re.sub(r"\s+", "_", label.strip())
    return label

# -----------------------------------------------------------------------------
# 2) Data Structures (ParsedClass / ParsedField)
# -----------------------------------------------------------------------------

class ParsedField(BaseModel):
    """
    Represents one field in a Pydantic model.
    """
    field_name: str
    type_hint: str
    required: bool = True

class ParsedClass(BaseModel):
    """
    Represents a Pydantic BaseModel with its fields and dependencies.
    """
    name: str
    fields: List[ParsedField] = []
    dependencies: Set[str] = set()

    def add_field(self, field_label: str, type_hint: str, required: bool = True):
        """
        Add a field to the class. If the type hint references another class,
        record the dependency.
        """
        field_name = fix_field_name(field_label)
        self.fields.append(ParsedField(field_name=field_name,
                                       type_hint=type_hint,
                                       required=required))
        # Detect dependencies (if type_hint is another class)
        type_clean = re.sub(r"[\[\], ]", "", type_hint)  # Remove generics for simplicity
        if type_clean and not type_clean in {"str", "int", "float", "bool", "List", "Optional"}:
            # Assume it's a custom class
            self.dependencies.add(type_clean)

# -----------------------------------------------------------------------------
# 3) Parser Class
# -----------------------------------------------------------------------------

class SchemaParser:
    """
    Parses a list of groupings and generates Pydantic model schemas.
    """
    def __init__(self):
        self.classes: Dict[str, ParsedClass] = {}
        self.current_class_stack: List[str] = []
        self.ignore_keywords: Set[str] = {"tbd information disclaimer"}

    def parse_groupings(self, groupings: List[List[Dict]]):
        """
        Parses each grouping to build Pydantic classes.
        """
        for grouping in groupings:
            for grouping_dict in grouping:
                tables = grouping_dict.get("table", [])
                for table in tables:
                    trs = table.get("tr", [])
                    for tr in trs:
                        tr_classes = tr.get("_attributes", {}).get("class", [])
                        # Handle 'title'
                        if 'title' in tr_classes:
                            self.handle_title(tr)
                        # Handle 'subtitle'
                        elif 'subtitle' in tr_classes:
                            self.handle_subtitle(tr)
                        # Handle 'chapter'
                        elif 'chapter' in tr_classes:
                            self.handle_chapter(tr)
                        # Handle 'heading'
                        elif 'heading' in tr_classes:
                            self.handle_heading(tr)
                        # Handle 'subtable'
                        elif 'subtable' in tr.get("_attributes", {}).get("class", []):
                            self.handle_subtable(tr)
                        # Handle other cases like images or ignore
                        else:
                            self.handle_other(tr)

    def handle_title(self, tr: Dict):
        """
        Handles a title row by creating a new class.
        """
        td = tr.get("td", [])
        if not td:
            return
        title_value = td[0].get("_value", "")
        if not title_value or title_value.lower() in self.ignore_keywords:
            return
        class_name = fix_class_name(title_value)
        self.create_class(class_name)
        self.current_class_stack.append(class_name)

    def handle_subtitle(self, tr: Dict):
        """
        Handles a subtitle row by adding a field to the current class.
        """
        td = tr.get("td", [])
        if not td:
            return
        subtitle_value = td[0].get("_value", "")
        if not subtitle_value or ":" not in subtitle_value:
            return
        key, value = subtitle_value.split(":", 1)
        key = fix_field_name(key)
        value = value.strip()
        if self.current_class_stack:
            current_class = self.classes[self.current_class_stack[-1]]
            current_class.add_field(key, "str")

    def handle_chapter(self, tr: Dict):
        """
        Handles a chapter row by creating a new class and linking it to the parent.
        """
        th = tr.get("th", [])
        if not th:
            return
        chapter_value = th[0].get("_value", "")
        if not chapter_value or chapter_value.lower() in self.ignore_keywords:
            return
        class_name = fix_class_name(chapter_value)
        self.create_class(class_name)
        # Link to parent if exists
        if len(self.current_class_stack) >= 1:
            parent_class = self.classes[self.current_class_stack[-1]]
            parent_class.add_field(fix_field_name(chapter_value), class_name)
        # Push the new class onto the stack
        self.current_class_stack.append(class_name)

    def handle_heading(self, tr: Dict):
        """
        Handles a heading row by creating a new class.
        """
        th = tr.get("th", [])
        if not th:
            return
        heading_value = th[0].get("_value", "")
        if not heading_value or heading_value.lower() in self.ignore_keywords:
            return
        class_name = fix_class_name(heading_value)
        self.create_class(class_name)
        # Link to parent if exists
        if len(self.current_class_stack) >= 1:
            parent_class = self.classes[self.current_class_stack[-1]]
            parent_class.add_field(fix_field_name(heading_value), class_name)
        # Push the new class onto the stack
        self.current_class_stack.append(class_name)

    def handle_subtable(self, tr: Dict):
        """
        Handles a subtable row by adding fields to the current class based on headers.
        """
        th = tr.get("th", [])
        td = tr.get("td", [])
        if not th or not td:
            return
        headers = [header.get("_value", "") for header in th]
        if not headers:
            return
        # Clean headers
        headers = [fix_field_name(h) for h in headers]
        # Add fields to the current class
        if self.current_class_stack:
            current_class = self.classes[self.current_class_stack[-1]]
            for header in headers:
                current_class.add_field(header, "str")

    def handle_other(self, tr: Dict):
        """
        Handles other types of rows, such as images or ignores them.
        """
        # Example: Handle image rows or other specific logic
        # For simplicity, this example ignores other rows
        pass

    def create_class(self, class_name: str):
        """
        Creates a new ParsedClass if it doesn't exist.
        """
        if class_name not in self.classes:
            self.classes[class_name] = ParsedClass(name=class_name)

    def generate_pydantic_models(self) -> str:
        """
        Generates Python code for all Pydantic models.
        """
        # Resolve dependencies and order classes accordingly
        ordered_classes = self.topological_sort()
        lines = [
            "from pydantic import BaseModel, Field",
            "from typing import List, Optional",
            "",
        ]
        for class_name in ordered_classes:
            parsed_class = self.classes[class_name]
            lines.append(f"class {parsed_class.name}(BaseModel):")
            if not parsed_class.fields:
                lines.append("    pass\n")
                continue
            for field in parsed_class.fields:
                if field.required:
                    lines.append(f"    {field.field_name}: {field.type_hint} = Field(..., description=\"\")")
                else:
                    lines.append(f"    {field.field_name}: Optional[{field.type_hint}] = Field(None, description=\"\")")
            lines.append("")  # Add an empty line after each class
        return "\n".join(lines)

    def topological_sort(self) -> List[str]:
        """
        Performs a topological sort of classes based on dependencies.
        """
        class_dependencies = {cls.name: cls.dependencies for cls in self.classes.values()}
        all_nodes = set(class_dependencies.keys())
        for deps in class_dependencies.values():
            all_nodes.update(deps)

        # Build adjacency list
        adj: Dict[str, Set[str]] = {node: set() for node in all_nodes}
        indegree: Dict[str, int] = {node: 0 for node in all_nodes}

        for cls, deps in class_dependencies.items():
            for dep in deps:
                adj[dep].add(cls)
                indegree[cls] += 1

        # Kahn's algorithm for topological sorting
        queue = [node for node in all_nodes if indegree[node] == 0]
        sorted_order = []

        while queue:
            node = queue.pop(0)
            sorted_order.append(node)
            for neighbor in adj[node]:
                indegree[neighbor] -= 1
                if indegree[neighbor] == 0:
                    queue.append(neighbor)

        # Check for cycles
        # if len(sorted_order) != len(all_nodes):
        #    raise ValueError("Cycle detected in class dependencies")

        # Return only the classes we have parsed
        return [cls for cls in sorted_order if cls in self.classes]


from typing import List, Optional, Dict, Any
from pydantic import BaseModel

class Span(BaseModel):
    _attributes: Optional[Dict[str, Any]] = None
    _value: Optional[str] = None

class TD(BaseModel):
    _attributes: Optional[Dict[str, Any]] = None
    _value: Optional[str] = None
    span: Optional[List[Span]] = None

class Tr(BaseModel):
    td: List[TD]

class Table(BaseModel):
    _attributes: Optional[Dict[str, Any]] = None
    tr: List[Tr]

class TableItem(BaseModel):
    table: List[Table]

#TableItem(**[{'table': [{'_attributes': {'width': '100%'}, 'tr': [{'th': [{'_attributes': {'class': ['chapter']}, '_value': 'General Vehicle 1 - Vehicle'}], 'td': [{'_attributes': {'align': 'right'}, 'a': [{'_attributes': {'class': ['nav'], 'href': 'https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?ViewText&CaseID=785014533&xsl=textonly.xsl&websrc=true#toc'}, '_value': '(top of page)'}]}]}]}]}])

if __name__=="__main__":
    import html_to_json
    from bs4 import BeautifulSoup
    from pathlib import Path
    from collections import OrderedDict

    myfiles = Path("/mnt/chromeos/MyFiles/Downloads")
    cdr = myfiles.joinpath("cdr")
    base_scrape_dir = cdr.joinpath("scrapes")


    cdr.mkdir(parents=True, exist_ok=True)
    base_scrape_dir.mkdir(parents=True, exist_ok=True)

    case_id = "785014533"

    main_url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?xsl=main.xsl&CaseID={case_id}"
    main_url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?xsl=main.xsl&CaseID=785014533"

    html_files = base_scrape_dir.glob(f"**/**/*{case_id}*.html")

    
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
                    output_json = html_to_json.convert(tt, capture_element_attributes=True)
                    #print(output_json)

                except:
                    #print("ERROR", tt)
                    continue
                cluster.append(output_json)
            # print("GROUPING")
            # print(cluster)
            # print("-" * 80)
            all_groups.append(cluster)

            idx += 1
            if idx > 20:
                break

    pth = "/home/wpierce/SimpleDDEX_backup/ddexsync/boilerplate/2011_model.py"

    for grp in all_groups:
        print("GROUP")
        print(grp)
        tbl3 = TableItem(table=grp)
        
        print(tbl3)
        # if "Vehicle 1 -" in str(grp):
        #     if "ID: 730384566" in str(grp):
        #         print("THE ISSSSSSSSSSSSSSSSSSS")
        #         print(grp)
        #         tbl3 = TableItem(table=grp)
        #         print(tbl3)
        #         print("-"* 80)
        #     else:
        #         print("Vehicle")
        #         print(grp)
        #         print("*")


    parser = SchemaParser()
    # Parse the groupings
    parser.parse_groupings(all_groups)
    # Generate the Pydantic models
    pydantic_code = parser.generate_pydantic_models()
    # Print the generated code
    print(pydantic_code)
    # with open(pth, 'w') as ofile:
    #     ofile.write(code_output)
    # Initialize the parser
