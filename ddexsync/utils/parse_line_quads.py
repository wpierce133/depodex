""" 
PDF lined table and page quad finder.

This parser identifies all table like structures on a pdf page by
reconstructing tables by line-like geometries on the page.

It does not use heuristic approach like tabulapy. It also can
handle properly converting data types accordingly in a column,
and can better infer headers based on text in top column. It
also can properly detect empty columns this way.
"""


import io
import pathlib
from pathlib import Path

import re
from collections import defaultdict
from statistics import mean
from math import isclose
import math
from typing import (Iterator, List, Literal,
                    Set, Tuple, Union, Optional)

from dataclasses import dataclass, field
from pdfminer.high_level import extract_pages
from pdfminer.layout import (LTChar, LTFigure, LTTextBox, LTRect,
                             LTCurve, LTLine, LTPage, LTAnno)

import logging

logger = logging.getLogger(__name__)  # Create a module-level logger
logger.addHandler(logging.NullHandler())  # Prevents warnings if no logging is set


# @dataclass
# class FontWidthDict:
#     """Font width dictionary for """

@dataclass
class TextLineGen:
    """Line of text, retaining properties of underlying sixminer object.

    This class allows constructing lines from LTChar primatives.
    """
    _obj: Union[LTLine, List[LTChar]] = field(repr=False)
    x0: float = field(init=False)
    y0: float = field(init=False)
    x1: float = field(init=False)
    y1: float = field(init=False)
    text: str = field(init=False)

    def __post_init__(self):
        if isinstance(self._obj, list):
            if not all(isinstance(x, LTChar) for x in self._obj):
                raise ValueError("List must contain all LTChar elements.")
        elif isinstance(self._obj, LTLine):
            # Combine text from all characters.
            line_chars = [
                ch.get_text() for ch in obj if isinstance(ch, LTChar)
            ]
            line_text = "".join(line_chars)  # Join actual characters only

        else:
            raise ValueError("Input must be an LTLine or list of LTChar.")

    def __bool__(self):
        return len(self.text) == 0

    def __len__(self):
        return len(self.text)

    def __lt__(self, other: 'TextLineGen'):
        """Defines reading position on page for sorting."""
        # Add your code here
        if isinstance(other, TextLineGen):
            # Case that self lies on line below other
            if (self.y > other.y and self.y >= other.y + other.h):
                return True
            # Case that self lies on line above other
            if (self.y < other.y and other.y >= self.y + self.h):
                return False
            # Case that line is inline with other
            return self.x < other.x
        raise ValueError("Can only compare with ")

    @classmethod
    def get_lines_from_textbox(cls, textbox: LTTextBox) -> 'TextLineGen':
        for obj in textbox:
            if isinstance(obj, LTTextLine):
                line_chars = [
                    ch.get_text() for ch in obj if isinstance(ch, LTChar)
                ]
                line_text = "".join(line_chars)  # Join actual characters only
                if line_text.strip():  # Avoid empty lines
                    lines.append(line_text)

    @property
    def any_bold(self):
        """Whether any text is bold."""
        pass



def is_same_line2(ltchar1: LTChar,
                  ltchar2: LTChar, tol: float = 2.0) -> bool:
    """
    Determine if two LTChar objects are on the same text line.
    Here we use a tolerance (in points) for the vertical difference.
    """
    return abs(ltchar1.y0 - ltchar2.y0) < tol


# we can make this the classmethod to parse into 
def ltchars_to_textbox(chars: List[LTChar]) -> LTTextBox:
    """
    Given a list of LTChar objects (assumed to be on the same line),
    create a new LTTextBox that contains a single LTTextLine representing
    the line.
    """
    # Sort the characters by x0 (left coordinate)
    sorted_chars = sorted(chars, key=lambda ch: ch.x0)
    # Combine text from all characters.
    line_text = "".join(ch.get_text() for ch in sorted_chars)

    # Determine bounding box for all the characters.
    x0 = min(ch.x0 for ch in sorted_chars)
    y0 = min(ch.y0 for ch in sorted_chars)
    x1 = max(ch.x1 for ch in sorted_chars)
    y1 = max(ch.y1 for ch in sorted_chars)

    # Create a new LTTextLine.
    new_line = LTTextLine()
    new_line.x0 = x0
    new_line.y0 = y0
    new_line.x1 = x1
    new_line.y1 = y1
    new_line._text = line_text

    # Create a new LTTextBox that contains our LTTextLine.
    new_box = LTTextBox()
    new_box.x0 = x0
    new_box.y0 = y0
    new_box.x1 = x1
    new_box.y1 = y1
    new_box._objs = [new_line]

    return new_box





@dataclass(frozen=True)
class LTLineGen:
    """ Custom Line Class """
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def angle(self) -> float:
        """Angle of line in radians, normalized to (-π/2, π/2)."""
        raw_angle = math.atan2(self.y1 - self.y0, self.x1 - self.x0)
        return (raw_angle + math.pi / 2) % math.pi - math.pi / 2

    @property
    def length(self) -> float:
        """Length of line."""
        return math.sqrt((self.x1 - self.x0) ** 2 + (self.y1 - self.y0) ** 2)

    @property
    def orientation(self) -> Literal["horizontal", "vertical"]:
        """Determine if the lines are closer to horizontal or vertical."""
        return "horizontal" if abs(self.angle) < math.pi / 4 else "vertical"

    def rotate_to_nearest_quadrantal(self) -> 'LTLineGen':
        """Rotated to the nearest quadrantal angle (0, pi/2, pi, 3pi/2)."""
        # Quadrantal angles in radians
        quadrantal_angles = [0, math.pi / 2, math.pi,
                             3 * math.pi / 2, 2 * math.pi]

        # Find the nearest quadrantal angle
        current_angle = self.angle
        nearest_angle = min(quadrantal_angles,
                            key=lambda a: abs(a - current_angle))

        # Compute new end points based on the nearest quadrantal angle
        cx, cy = (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2  # center
        half_length = self.length / 2

        # Calculate new end points based on the snapped angle
        dx = half_length * math.cos(nearest_angle)
        dy = half_length * math.sin(nearest_angle)

        x0_new, y0_new = cx - dx, cy - dy
        x1_new, y1_new = cx + dx, cy + dy

        return LTLineGen(x0_new, y0_new, x1_new, y1_new)

    def is_congruent(self, other: 'LTLineGen', tol=1e-3) -> bool:
        """Check if line same length and angle as other line."""
        return (
            abs(self.length - other.length) < tol
            and abs(self.angle - other.angle) < tol
        )

    def is_same_row_col(self, other: 'LTLineGen', tol=1e-3) -> bool:
        """Check if other line is part of the same row or column.

        First checks congruency. If congruent, rotates lines to the nearest
        quadrantal about their center to check if endpoints line up.

        Note: this assumes no skew is present.
        """
        if not self.is_congruent(other, tol=tol):
            print(f"self not congruent with other: {other}")
            return False

        r_s = self.rotate_to_nearest_quadrantal()
        r_o = other.rotate_to_nearest_quadrantal()

        if self.orientation == "horizontal":
            return abs(r_s.x0 - r_o.x0) < tol
        return abs(r_s.y0 - r_o.y0) < tol

    def is_perpendicular(self,
                         line: Optional['LTLineGen'] = None,
                         angle: Optional[float] = 0,
                         tol=1e-3) -> bool:
        """Check for perpendicularity.

        If line provided, then checks if line is perpendicular to self.
        Otherwise checks if angle is perpendicular to angle of self.

        Two lines are perpendicular if the difference between their angles
        is close to π/2 (90 degrees) or 3π/2 (270 degrees).
        """
        if line:
            angle_diff = abs(self.angle - line.angle) % math.pi
        elif angle is not None:
            angle_diff = abs(self.angle - angle) % math.pi
        else:
            raise ValueError("Line or an angle must be provided.")

        return abs(angle_diff - math.pi / 2) < tol

    def __repr__(self):
        return f"<LTLineGen ({self.x0},{self.y0}) -> ({self.x1},{self.y1})>"


@dataclass
class LTRectGen:
    x0: float
    y0: float
    x1: float
    y1: float

    @classmethod
    def from_sixminer(
        cls,
        obj: Union[LTRect, LTCurve, LTTextBox, LTChar]
    ) -> 'LTRectGen':
        """Create rectangle for sixminer shape or text.

        LTCurves are assumed as bounding box corners.
        """
        if isinstance(obj, (LTRect, LTTextBox, LTChar)):
            return cls(obj.x0, obj.y0, obj.x1, obj.y1)
        elif isinstance(obj, LTCurve):
            # Curves can be complex, so we approximate with its bounding box.
            return cls(obj.bbox[0], obj.bbox[1], obj.bbox[2], obj.bbox[3])
        else:
            raise TypeError(f"Unsupported type: {type(obj)}")

    def explode(self) -> Tuple[LTLineGen, LTLineGen, LTLineGen, LTLineGen]:
        """Explode the rectangle into 4 lines."""
        return (
            LTLineGen(self.x0, self.y0, self.x1, self.y0),  # Bottom edge
            LTLineGen(self.x1, self.y0, self.x1, self.y1),  # Right edge
            LTLineGen(self.x0, self.y1, self.x1, self.y1),  # Top edge
            LTLineGen(self.x0, self.y0, self.x0, self.y1),  # Left edge
        )

    def contains(
        self,
        other: Union['LTRectGen', LTRect, LTCurve, LTTextBox, LTChar]
    ) -> bool:
        """Check if geometry contains the other."""
        if isinstance(other, (LTRect, LTCurve, LTTextBox, LTChar)):
            other = LTRectGen.from_sixminer(other)

        return (self.x0 <= other.x0 and self.y0 <= other.y0 and
                self.x1 >= other.x1 and self.y1 >= other.y1)

    def __repr__(self):
        return f"<LTRectGen: ({self.x0}, {self.y0}) -> ({self.x1}, {self.y1})>"


@dataclass
class LTTableLines:
    """A list of congruent lines (same length, angle) """
    rows: List[LTLineGen] = field(default_factory=list)
    columns: List[LTLineGen] = field(default_factory=list)

    @property
    def angle(self) -> float:
        """Normalized table rotation (assumes upright table)."""
        if self.rows:
            return mean(ln.angle for ln in self.rows)
        if self.columns:
            return mean(ln.angle for ln in self.columns) - math.pi / 2
        raise ValueError("Cannot compute angle with no rows or columns.")

    @property
    def is_table_defined(self) -> bool:
        """ Check if table defined.
        Must have two row lines and two col lines to form most
        simple 1 row x 1 column (single cell) table.
        """
        return len(self.rows) >= 2 and len(self.columns) >= 2

    def try_append(self, line: LTLineGen, tol=1e-3) -> Optional[LTLineGen]:
        """ Try to append line to the table.

        If table is empty, line is added to rows or columns.

        Otherwise, line is checked if consistent with row or column,
        and appended consistently to rows list or columns list.

        If no match, the original line is returned.
        """
        # Empty table, attempt to start new table.
        if len(self.rows) == 0 and len(self.columns) == 0:
            if line.orientation == "horizontal":
                self.rows.append(line)
                return
            else:
                self.columns.append(line)
                return

        # Case of pre-existing row and no column
        elif len(self.rows) > 0 and len(self.columns) == 0:
            if line.orientation == "horizontal":
                if self.rows[-1].is_same_row_col(line, tol):
                    self.rows.append(line)
                    return
            elif line.is_perpendicular(angle=-math.pi/2, tol=tol):
                self.columns.append(line)
                return

        # Case of pre-existing column and no row
        elif len(self.rows) == 0 and len(self.columns) > 0:
            if line.orientation == "vertical":
                if self.columns[-1].is_same_row_col(line, tol):
                    self.columns.append(line)
                    return
            elif line.is_perpendicular(angle=-math.pi/2, tol=tol):
                self.rows.append(line)
                return

        else:
            if line.orientation == "horizontal":
                if self.rows[-1].is_same_row_col(line, tol):
                    self.rows.append(line)
                    return
            elif self.columns[-1].is_same_row_col(line, tol):
                self.columns.append(line)
                return

        # return line if no match
        return line


@dataclass
class LTTextLine:
    """Represents one single line of text.

    A single line of text can consist of multiple text segments.
    """
    texts: List[LTTextBox] = field(default_factory=list)

    @property
    def height(self) -> float:
        return mean([txt.height for txt in self.texts])

    @property
    def y0(self) -> float:
        return min([txt.y0 for txt in self.texts])

    def is_same_line(self, other: LTTextBox, rel_tol=0.2) -> bool:
        """Check if the LT object is on the same line as another LT object."""
        return isclose(self.y0, other.y0,
                       abs_tol=min(self.height, other.height) * rel_tol)


@dataclass
class LTCellText:
    """ Cell with text.

    Initialized with a rectangle with no text.
    """
    rect: LTRectGen
    texts: Optional[List[LTTextLine]] = field(default=None)

    def add_text(self, text: LTTextBox):
        """Add text in sequential y, x sorted order."""
        if self.texts is None:
            self.texts = []

        new_text_line = LTTextLine([text])

        # Insert text in correct order
        for i, existing in enumerate(self.texts):
            if new_text_line.y0 > existing.y0:  # Higher on page = earlier
                self.texts.insert(i, new_text_line)
                return

        # If no insert happened, append to end
        self.texts.append(new_text_line)


@dataclass
class LTTable:
    rows: List[LTCellText]
    columns: List[LTCellText]
    bbox: LTRectGen = field(init=False)
    height: float = field(init=False)
    width: float = field(init=False)

    def __post_init__(self):
        """
        Sort the rows and columns and compute the overall bounding box.

        - Sort rows in descending order based on the top (first cell's y0).
        - Sort columns in ascending order based on the left (first cell's x0).
        - Flatten the grid to compute the table's overall bounding box.
        """
        # Sort rows (each row is a list; use first cell's y0 as representative)
        self.rows.sort(key=lambda row: row[0].rect.y0, reverse=True)
        # Sort columns (each column is a list; use the first cell's x0)
        self.columns.sort(key=lambda col: col[0].rect.x0)

        # Flatten the grid of cells to compute the overall bounding box.
        all_cells = [cell for row in self.rows for cell in row]
        x0 = min(cell.rect.x0 for cell in all_cells)
        y0 = min(cell.rect.y0 for cell in all_cells)
        x1 = max(cell.rect.x1 for cell in all_cells)
        y1 = max(cell.rect.y1 for cell in all_cells)

        self.bbox = LTRectGen(x0, y0, x1, y1)
        self.width = x1 - x0
        self.height = y1 - y0

    @classmethod
    def from_table_lines(cls, table_lines: LTTableLines) -> 'LTTable':
        """
        Build a table from LTTableLines.

        Assumes table_lines has been populated with at least 2 horizontal
        (rows) and 2 vertical (columns) lines.

        For each adjacent pair of horizontal lines and each adjacent pair
        of vertical lines, a cell is defined whose boundaries are determined
        by the x-coordinate from the vertical lines
        and the y-coordinate from the horizontal lines.
        """
        if not table_lines.is_table_defined:
            raise ValueError(
                "Table not defined with at least 2 rows and 2 columns.")

        # Sort the rows and columns from table_lines
        rows = sorted(table_lines.rows, key=lambda ln: ln.y0, reverse=True)
        cols = sorted(table_lines.columns, key=lambda ln: ln.x0)

        cells = []
        # Build grid: For each adjacent pair of horiz. lines and vert. lines,
        # create a cell.
        for row_idx in range(len(rows) - 1):
            row_cells = []
            for col_idx in range(len(cols) - 1):
                cell_rect = LTRectGen(
                    x0=cols[col_idx].x0,
                    y0=rows[row_idx + 1].y0,
                    x1=cols[col_idx + 1].x0,
                    y1=rows[row_idx].y0
                )
                row_cells.append(LTCellText(cell_rect))
            cells.append(row_cells)

        # Create columns by transposing the grid.
        columns = list(map(list, zip(*cells)))
        return cls(rows=cells, columns=columns)

    def iter_row(self) -> Iterator[List[LTCellText]]:
        return iter(self.rows)

    def iter_column(self) -> Iterator[List[LTCellText]]:
        return iter(self.columns)

    def contains(
            self,
            other: Union['LTRectGen', LTRect, LTCurve, LTTextBox, LTChar]
            ) -> bool:
        """Check if object contained in table."""
        return self.bbox.contains(other)

    def try_add_text(self, obj: LTTextLine, tol: float = 1e-3):
        """
        Attempt to assign an LTTextBox to the correct table cell.

        The algorithm is as follows:
        1. Iterate over each row in the table.
        2. For each row, use the first cell's vertical boundaries
            (ymin and ymax) to decide if the text box is in that row.
        3. Within the identified row, iterate through the cells (columns) and
            find the cell whose horizontal boundaries (xmin and xmax)
            completely contain
            the text box.
        4. If a matching cell is found, call that cell's add_text method
            and return None.
        5. If no matching cell is found, return the original LTTextBox.
        """
        # For each row in the table (each row is a list of LTCellText)
        for row in self.rows:
            # Skip empty rows (should not happen but just in case)
            if not row:
                continue

            # Assume the row's vertical extent is defined by the first cell in
            # the row.
            # (You might instead compute the union of all cells in the row.)
            row_y0 = row[0].rect.y0
            row_y1 = row[0].rect.y1

            # Check if the text's vertical span is inside the row's boundaries.
            # (We use a tolerance in case of floating-point imprecision.)
            if (obj.y0 + tol >= row_y0) and (obj.y1 - tol <= row_y1):
                # Now iterate through each cell in the row to determine
                # horizontal fit.
                for cell in row:
                    if ((obj.x0 + tol >= cell.rect.x0)
                            and (obj.x1 - tol <= cell.rect.x1)):
                        # Found a matching cell; add the text.
                        cell.add_text(obj)
                        return None  # Signal that text was successfully added.

        # If no cell was found, return the LTTextBox.
        return obj


def process_figure(fig: LTFigure) -> Tuple[List[LTLineGen], List[LTTextBox]]:
    """
    Process an LTFigure, extracting geometry (LTLineGen objects)
    and text objects (LTTextBox) from its children.
    Also groups LTChar objects into lines.
    """
    geom_lines = []
    text_boxes = []
    char_groups = defaultdict(list)  # key: group id, value: list of LTChar
    group_id = 1

    for child in fig:
        if isinstance(child, (LTLine, LTRect, LTCurve)):
            if isinstance(child, LTLine):
                geom_lines.append(
                    LTLineGen(child.x0, child.y0, child.x1, child.y1))
            else:
                try:
                    lines = LTRectGen.from_sixminer(child).explode()
                    geom_lines.extend(lines)
                except Exception as e:
                    logger.error(f"Error exploding shape in LTFigure {child}: {e}")

        elif isinstance(child, LTTextBox):
            text_boxes.append(child)
        elif isinstance(child, LTChar):
            added = False
            for grp in char_groups.values():
                if is_same_line2(child, grp[0]):
                    grp.append(child)
                    added = True
                    break
            if not added:
                char_groups[group_id].append(child)
                group_id += 1
        elif isinstance(child, LTFigure):
            # Recursively process nested figures.
            sub_geom, sub_text = process_figure(child)
            geom_lines.extend(sub_geom)
            text_boxes.extend(sub_text)

    # Convert LTChar groups into LTTextBox objects.
    for grp in char_groups.values():
        if grp:
            tb = ltchars_to_textbox(grp)
            text_boxes.append(tb)

    return geom_lines, text_boxes


@dataclass
class PageTables:
    """Tables of structured text and non-table text on page."""
    tables: List[LTTable] = field(default_factory=list)
    texts: List[LTTextBox] = field(default_factory=list)

    @classmethod
    def page_table_extractor(cls, page: LTPage) -> 'PageTables':
        """
        Extract tables from a PDF page by:
          1. Aggregating all drawn geometries (lines, rectangles, curves)
            as LTLineGen objects.
          2. Exploding composite shapes into individual lines.
          3. Handling LTFigure objects recursively.
          4. Grouping these lines into table groups (using LTTableLines) by
            iteratively trying to add each line.
             - If a line does not fit into an existing group, a new group is
                created.
          5. Converting each valid table group (one with at least two row
            lines and two column lines) into an LTTable.
          6. Aggregating LTTextBox objects (including those converted from
            LTChar groups) from the page.
          7. Iterating over text boxes and trying to assign each to a table
            cell.
        """
        all_lines: List[LTLineGen] = []
        texts: List[LTTextBox] = []

        for obj in page:
            if isinstance(obj, LTLine):
                all_lines.append(LTLineGen(obj.x0, obj.y0, obj.x1, obj.y1))
            elif isinstance(obj, (LTRect, LTCurve)):
                try:
                    lines = LTRectGen.from_sixminer(obj).explode()
                    all_lines.extend(lines)
                except Exception as e:
                    logger.error(f"Error exploding shape {obj}: {e}")
            elif isinstance(obj, LTTextBox):
                for line in obj:
                    txt = line.get_text().strip()
                    if txt:
                        for annot_chr in line:
                            if isinstance(annot_chr, LTAnno):
                                print("ANNO:", annot_chr)
                            elif isinstance(annot_chr, LTChar):
                                char = annot_chr
                                print({
                                        "text": char.get_text(),
                                        "font_name": char.fontname,
                                        "font_size": char.size,
                                        "bbox": (char.x0, char.y0, char.x1, char.y1),
                                        "adv": char.adv,
                                        "writing_mode": "vertical" if char.matrix[1] != 0 else "horizontal",
                                        "color": char.ncs
                                    })
                        exit()

                        texts.append(line)

            elif isinstance(obj, LTFigure):
                # Process figures to get both geometry and text.
                fig_geom, fig_texts = process_figure(obj)
                all_lines.extend(fig_geom)
                texts.extend(fig_texts)
            else:
                logger.debug(f"Unhandled object type: {type(obj)}")

        # Group lines into table groups.
        table_groups: List[LTTableLines] = []
        for line in all_lines:
            added = False
            for group in table_groups:
                if group.try_append(line) is None:
                    added = True
                    break
            if not added:
                new_group = LTTableLines()
                if line.orientation == "horizontal":
                    new_group.rows.append(line)
                else:
                    new_group.columns.append(line)
                table_groups.append(new_group)

        tables: List[LTTable] = []
        for group in table_groups:
            if group.is_table_defined:
                try:
                    table = LTTable.from_table_lines(group)
                    tables.append(table)
                    logger.info(
                        "Formed a table with bounding box: %s", table.bbox)
                except Exception as e:
                    logger.error(
                        "Error forming table from group %s: %s", group, e)

        # Assign text boxes to table cells.
        unassigned_texts: List[LTTextBox] = []
        for text in texts:
            assigned = False
            for table in tables:
                if table.try_add_text(text) is None:
                    assigned = True
                    break
            if not assigned:
                unassigned_texts.append(text)
        logger.info("Text assignment complete; %d text lines remain unassigned.", len(unassigned_texts))

        return cls(tables=tables, texts=unassigned_texts)


@dataclass
class ExtractionTracker:
    """Tracks extraction statistics across all processed pages."""
    total_pages: int = 0
    pages_with_tables: int = 0
    pages_with_unassigned_texts: int = 0

    def update(self, page_tables: 'PageTables') -> None:
        """
        Updates tracking stats based on PageTables content.

        Args:
            page_tables (PageTables): Contains tables and unassigned texts
                                      for a single page.
        """
        self.total_pages += 1
        if page_tables.tables:
            self.pages_with_tables += 1
        if page_tables.texts:
            self.pages_with_unassigned_texts += 1

    def log_progress(self, page_number: int, log_every: int = 10) -> None:
        """
        Logs progress every `log_every` pages to avoid excessive output.

        Args:
            page_number (int): Current page number being processed.
            log_every (int): Interval at which progress logs are printed.
        """
        if page_number % log_every == 0:
            logger.info(
                "Processed %d pages... (%d pages with tables, %d pages with "
                "unassigned text)",
                self.total_pages, self.pages_with_tables,
                self.pages_with_unassigned_texts
            )

    def log_final_summary(self) -> None:
        """Logs a final summary after all pages are processed."""
        logger.info(
            "Extraction complete: %d pages processed, %d pages with tables, "
            "%d pages with unassigned text.",
            self.total_pages, self.pages_with_tables,
            self.pages_with_unassigned_texts
        )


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

    return page_set


def table_extractor(
        file_object: Union[pathlib.Path, str, io.IOBase],
        page_ranges: Optional[Union[str, set, list]] = None 
        ) -> Iterator[PageTables]:
    """ This is a generic table parser. It is simply intended to find all
    geometries on a page to detect
    """
    if isinstance(page_ranges, str):
        page_ranges = parse_page_range(page_ranges)
    elif isinstance(page_ranges, list):
        page_ranges = set(page_ranges)

    for idp, page in enumerate(extract_pages(file_object)):
        logger.info(f"Extracting page {idp + 1}")
        yield PageTables.page_table_extractor(page)


if __name__== "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    fpath = Path("/mnt/chromeos/GoogleDrive/MyDrive/CGE/")
    filename = "22-1285-Waddoups"
    depo = "KarlM_100724_cond_N_ex_COPY (blue).pdf"
    relpath = "provided_main/provided_depositions/pdf"

    test_path = fpath.joinpath(f"{filename}/{relpath}/{depo}")

    print(test_path)
    print(test_path.exists())
    for pg in table_extractor(test_path):
        #continue
        for subpage in pg.tables:
            for row in subpage.rows:
                for cell in row:
                    print("SUBPAGE")
                    print("-" * 80 )
                    for txt in cell.texts:
                        print(txt)
