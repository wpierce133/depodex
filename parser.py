"""Deposition PDF page and line numbers parser.

Need to identify alignment of individual lines.
"""

import datetime
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from itertools import combinations, islice, repeat, permutations
from math import ceil, floor, isclose
from pathlib import Path
from statistics import mean
from typing import Dict, Iterator, List, Optional, Tuple, Union
from pydantic import BaseModel, Field

from ddexsync.parser_exceptions import NoLinesError
from pdfminer.high_level import extract_pages
from pdfminer.layout import LTTextBox
from pdfminer.layout import LTChar, LTTextBox

from typing import Dict, List, TypeVar


def is_same_line2(first: Union[LTChar, 'GenLT'],
                  other: Union['GenLT', List[LTChar], List['GenLT']]) -> bool:
    """Check if the LT object is on the same line as another LT object."""
    if isinstance(first, LTChar):
        var1 = first.height
        y0 = first.y0
    elif isinstance(first, GenLT):
        var1 = first.h
        y0 = first.y
    if isinstance(other, GenLT):
        var2 = other.h
        oth_y0 = other.y
    elif all(isinstance(o, LTChar) for o in other):
        var2 = mean(o.height for o in other)
        oth_y0 = mean(o.y0 for o in other)
    elif all(isinstance(o, GenLT) for o in other):
        var2 = mean(o.h for o in other)
        oth_y0 = mean(o.y for o in other)
    oht = min(var1, var2)
    return isclose(y0, oth_y0, abs_tol=oht * 0.1)


T = TypeVar('T')  # Generic type for the items being grouped




# Header Name
DEPONENT = re.compile(
    r"(?:(Deposition|DEPOSITION)\s+of\s+)"
    r"([A-Z\']+\s+[A-Z]+\s*[A-Z]+)"
)

PAGE_PREF = re.compile(r"^(?:\s*Page\s+)(?P<pageExact>[0-9]{1,3})")

# Simplified regex patterns for page and line numbers
PAGE_NUM = re.compile(
    r"((?:Page\s+)(?P<pageExact>\d+)$)"
    r"|(?P<pageLikely>^(2[6-9]|[3-9][0-9]|[1-9][0-9][0-9])$)"
    r"|(?P<pageOrLine>^(|2[0-5]|1[0-9]|[1-9])$)", flags=re.MULTILINE
)

APPENDIX = re.compile(
    r"(?<!\d:)(?P<page>\d+):(?P<line>(?:[1-9]|1[0-9]|2[0-5])(?:,(?:[1-9]|"
    r"1[0-9]|2[0-5]))*)(?:[;\s]+(?P<next_page>\d+):(?P<next_line>(?:[1-9]|"
    r"1[0-9]|2[0-5])(?:,(?:[1-9]|1[0-9]|2[0-5]))*))\b"
)
TIME_RE = re.compile(r"(?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:"
                     r"(?P<min>[0-5][0-9])"
                     r"(?::(?P<sec>[0-5][0-9])))")

LINE_ID = re.compile(
    r"^[\s\·]*(?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:(?P<min>[0-5][0-9])"
    r"(?::(?P<sec>[0-5][0-9])))?(?:[\s\·]*)(?:(?P<line>1[0-9]|2[0-5]|[1-9])"
    r"(?:$|\s$|(?P<text>[^0-9].*)))", flags=re.MULTILINE
)

LINE_ID2 = re.compile(
    r"^[\s\·]*(?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:(?P<min>[0-5][0-9])"
    r"(?::(?P<sec>[0-5][0-9])))?(?:[\s\·]*)(?:(?P<line>1[0-9]|2[0-5]|[1-9])"
    r"(?:$|(?P<text>[^0-9].*)))", flags=re.MULTILINE
)


class TextSpaceFixer:
    """Remove extra spacing between characters."""
    _w_spacing = re.compile(r"\s(?:\w)\s", re.MULTILINE)
    _w_space = re.compile(r"(?<=[^\s])\s(?=[^\s])", re.MULTILINE)
    _ext_space = re.compile(r'\s+\.?', re.MULTILINE)
    _end_ter = re.compile(r'(?:\s+)([\W])', re.MULTILINE)

    @classmethod
    def has_extra(cls, txt: str):
        mats = cls._w_spacing.findall(txt)

        return len(mats) / ((len(re.sub(r"\s", "", txt)) / 3)) > 0.5

    @classmethod
    def fix_text(cls, txt: str):

        if cls.has_extra(txt):
            # Step 1: Remove spaces between characters
            new_text = cls._w_space.sub('', txt)

            # Step 2: Remove spaces before punctuation
            new_text = cls._end_ter.sub(r'\1', new_text)

            # Step 3: Replace multiple spaces with a single space
            new_text = cls._ext_space.sub(' ', new_text).strip()

            return new_text

        return txt


def sliding_window(iterable, n):
    """Generate overlapping fixed-length chunks."""
    iterator = iter(iterable)
    window = deque(islice(iterator, n - 1), maxlen=n)
    for x in iterator:
        window.append(x)
        yield tuple(window)


def is_sequential(sequence, start, end):
    """Check if the sequence is a full range from start to end."""
    return list(sequence) == list(range(start, end + 1))


def fix_erroneous_line_num(lines):
    """Add lines that start with in a number to previous line."""

    removed_lines = []
    for idd, dta in enumerate(lines):
        if idd > 0 and dta.lnum != 1 and dta.lnum != lines[idd - 1].lnum + 1:
            lines[idd - 1].txt += "\n" + f"{dta.lnum}" f"{dta.txt}"
            removed_lines.append(dta)
            print(f"Changed lines: {lines[idd -1].txt}")

    for ln in removed_lines:
        lines.remove(ln)
    return lines


def find_sequences(data, ranges):
    """Find indices of sets of sequential numbers in data."""
    results = []
    sidx = 0

    for s, e in ranges:
        rlen = e - s + 1
        found = False
        for i, window in enumerate(sliding_window(data[sidx:], rlen)):
            if is_sequential(window, s, e):
                indices = list(range(sidx + i, sidx + i + rlen))
                results.append(indices)
                sidx += (i + rlen)
                found = True
                break
        if not found:
            sidx += 1
            print(f"NOT FOUND: {sidx}")
    print(f"RESULTS: {results}")
    return results


def get_page_order(n, ll=4):
    """Find the order of pages in a list of page numbers.

        POSSIBLE PAGE NUMS: [58, 59, 16, 888, 60, 61]
        len(nums)= 5, len(quads)= 4
        need to find combination of 4 numbers that are in
        sequence. In this case [29, 31, 30, 32] can be
        arranged as [29, 30, 31, 32] where v[i+1] = v[i] + 1,
        I want to return [29, 31, 30, 32]
    """
    if len(n) < ll:
        return None
    print(f"TESTING: {n} {ll}")
    for comb in combinations(range(len(n)), ll):
        print(f"Testing combination: {comb}")
        for c in permutations(comb, None):
            if all(n[c[i]] + 1 == n[c[i + 1]] for i in range(ll - 1)):
                # print(f"MATCH {c}")
                # print(n, [n[idx] for idx in c])
                return [n[idx] for idx in c]
    return None


TS_FIXER = TextSpaceFixer()


class PDFTextLine(BaseModel):
    t: str = Field(..., description="Line text.")
    x: int = Field(..., description="Approximate x_min")
    y: float = Field(..., description="Approximate y_min")
    w: float = Field(..., description="Approximate width")
    h: float = Field(..., description="Approximate heigth")


class PDFPageText(BaseModel):
    lines: List[PDFTextLine] = Field()



@dataclass
class GenLT:
    """Generic LineText.

    GenLT defines text position, size, and content.
    """
    x: float
    y: float
    txt: str
    w: float
    h: float
    char_wid: Dict[str, float] = field(default_factory={}, repr=False)
    b: bool = field(default=False)

    def mean_char_wid(self):
        if len(self.char_wid) > 0:
            return mean(list(self.char_wid.values()))
        return self.w / len(self.txt.strip())

    def to_pdf_text_line(self) -> PDFTextLine:
        return PDFTextLine(
            t=self.txt,
            x=int(self.x),
            y=int(self.y),
            w=int(self.w),
            h=int(self.h))

    @property
    def xmin(self) -> float:
        """Minimum x-coordinate of the LT object."""
        return self.x

    @property
    def xmax(self) -> float:
        """Maximum x-coordinate of the LT object."""
        return self.x + self.w

    @property
    def ymin(self) -> float:
        """Minimum y-coordinate of the LT object."""
        return self.y

    @property
    def ymax(self) -> float:
        """Maximum y-coordinate of the LT object."""
        return self.y + self.h

    @property
    def mean_x(self) -> float:
        """Mean x-coordinate of the LT object."""
        return self.x + self.w / 2

    @property
    def mean_y(self) -> float:
        """Mean y-coordinate of the LT object."""
        return self.y + self.h / 2

    @property
    def center(self) -> Tuple[float, float]:
        """Center of the LT object."""
        return self.mean_x, self.mean_y

    def indent_spacing(self, minx: float) -> str:
        """Approximate number of spaces from line start x-position."""
        return " " * floor((self.xmin - minx) / self.char_wid.get(' '))

    def is_same_line(self, other: 'LT') -> bool:
        """Check if the LT object is on the same line as another LT object."""
        return isclose(self.y, other.y, abs_tol=min(self.h, other.h) * 0.2)
        # return (not (self.y > other.y and self.y >= other.y + other.h)
        #        and not (self.y < other.y and other.y >= self.y + self.h))


@dataclass
class GenLTPage:

    """Represents a group of LT objects."""

    page_height: float = field(default=792.0)
    lines: List[GenLT] = field(default_factory=list)
    """List of LT objects in the group."""

    char_wid: Dict[str, float] = field(default_factory=dict, repr=False)
    """Average character width of the lines in the group."""

    nl: int = 0
    """Number of lines in the group."""

    dpage: Optional[int] = None

    _cur_ws: float = 2.00
    _ws_cnt: int = 0

    def __post_init__(self):
        """Calculate average character width and number of lines."""
        if len(self.lines) > 0:
            # self.char_wid = mean(ln.char_wid for ln in self.lines)
            for ln in self.lines:
                self.char_wid.update(ln.char_wid)
            if ' ' in self.char_wid:
                vals = (GenLTPage._cur_ws * GenLTPage._ws_cnt
                        + self.char_wid.get(' '))
                GenLTPage._ws_cnt += 1
                GenLTPage._cur_ws = vals / GenLTPage._ws_cnt
            else:
                self.char_wid[' '] = LTGroup._cur_ws
            self.nl = len(self.lines)

    def __iter__(self) -> Iterator[GenLT]:
        """Return an iterator over the lines in the group."""
        return iter(self.lines)

    def to_pdf_text_page(self) -> PDFPageText:
        return PDFPageText(
            lines=[ln.to_pdf_text_line() for ln in self.lines])

    def append(self, line: GenLT) -> float:
        """Append a line to the group."""
        assert isinstance(line, GenLT)
        self.lines.append(line)
        self.char_wid.update(line.char_wid)

        return self.char_wid

    def extend(self, lines: Union[List[GenLT], 'GenLTPage']) -> float:
        """Extend the group with a list of lines or another LTGroup."""
        if isinstance(lines, GenLTPage):
            self.lines.extend(lines.lines)
            self.char_wid.update(lines.char_wid)
        else:
            self.lines.extend(lines)
            for ln in lines:
                self.char_wid.update(ln.char_wid)
        return self.char_wid

    def __len__(self) -> float:
        """Return the number of lines in the group."""
        return len(self.lines)

    def __getitem__(self, idx: int) -> GenLT:
        """Get a line from the group by index."""
        return self.lines[idx]

    def __str__(self) -> float:
        """Return the text of the lines in the group."""
        return "\n".join(ln.txt for ln in self.lines)

    @property
    def mean_x(self) -> float:
        """Mean x-coordinate of the lines in the group."""
        return mean(ln.x for ln in self.lines)

    @property
    def mean_y(self) -> float:
        """Mean y-coordinate of the lines in the group."""
        return mean(ln.y for ln in self.lines)

    @property
    def xmin(self) -> float:
        """Minimum x-coordinate of the lines in the group."""
        if not any(self.lines):
            return None
        if len(self.lines) > 0 and isinstance(self.lines[0], GenLTPage):
            return min(ln.xmin for ln in self.lines)
        return min(ln.x for ln in self.lines)

    @property
    def xmax(self) -> float:
        """Maximum x-coordinate of the lines in the group."""
        if not any(self.lines):
            return None
        if len(self.lines) > 0 and isinstance(self.lines[0], GenLTPage):
            return max(ln.xmax for ln in self.lines)
        return max(ln.x + ln.w for ln in self.lines)

    @property
    def ymin(self):
        """Minimum y-coordinate of the lines in the group."""
        if len(self.lines) > 0 and isinstance(self.lines[0], GenLTPage):
            return max(ln.ymin for ln in self.lines)
        return min(ln.y for ln in self.lines)

    @property
    def ymax(self):
        """Maximum y-coordinate of the lines in the group."""
        if len(self.lines) > 0 and isinstance(self.lines[0], GenLTPage):
            return max(ln.ymax for ln in self.lines)
        return max(ln.y + ln.h for ln in self.lines)

    @property
    def width(self):
        """Width of the group."""
        return self.xmax - self.xmin

    @property
    def height(self):
        """Height of the group."""
        return self.ymax - self.ymin

    def mean_line_height(self):
        return mean([ln.h for ln in self.lines])

    def nearby_y(self, new_line: GenLT, tol: float = 2.0):
        new_min_y = new_line.ymin
        tol = self.mean_line_height() * tol
        for ln in self.lines:
            if isclose(ln.ymin, new_min_y, abs_tol=tol):
                return True
        return False

    def group_lines_by_y(self, tol: float = 4.0) -> Dict[int, List[GenLT]]:
        """
        Group lines by similar y-coordinates.

        Args:
            lines (List[GenLT]): List of GenLT objects to group.
            tol (float): Tolerance for determining if lines are on the same y-coordinate.

        Returns:
            Dict[int, List[GenLT]]: A dictionary where the key is a group ID, and the value is a list of grouped lines.
        """
        groups = defaultdict(GenLTPage) # Store grouped lines
        group_id = 0

        for line in sorted(self.lines, key=lambda l: -l.y):  # Sort by descending y-coordinates
            matched = False
            for key, group in groups.items():
                if any(line.is_same_line(g) for g in group):  # Check against all lines in the group
                    groups[key].append(line)
                    matched = True
                    break
            if not matched:
                groups[group_id].append(line)  # Create a new group
                group_id += 1

        return groups

    def groupby_left_align(self, tol: float = 4,
                           near_line: Optional[float] = 5,
                           ) -> Dict[str, 'GenLTPage']:
        """Group lines by tolerance to mean x-position."""
        grps = defaultdict(GenLTPage)
        prev_line = None
        for ln in sorted(self.lines, key=lambda ln: -ln.ymin):
            matched = False
            for g in grps.values():
                if ((prev_line and is_same_line2(prev_line, ln)) or
                        abs(ln.xmin - g.mean_x) <= tol * ln.mean_char_wid()
                        and isinstance(prev_line, GenLT)
                        and g.nearby_y(ln)):
                    g.append(ln)
                    matched = True
                    break
            if not matched:
                grps[ln.x].append(ln)
            prev_line = ln
        return grps

    def indent_spacing(self, minx: float, line: GenLT) -> str:
        """Approximate number of spaces from line start x-position."""
        if ' ' in line.char_wid:
            ls = line.char_wid.get(' ')
        else:
            ls = GenLTPage._cur_ws
        try:
            return " " * ceil((line.xmin - minx) / ls)
        except Exception as e:
            print(e)
            print(ls, line.xmin, minx)
            raise e

    def merge(self, col_min: float) -> GenLT:
        """Merge lines in the group into a single line.

        Pairwise iterator identies approximate number of spaces between
        segments of text with the same line number.
        """
        if len(self.lines) == 0:
            raise NoLinesError(value=self)

        # if self.lines[0].lnum:
        #     text = " " * min(len(self.indent_spacing(col_min, self.lines[0])),
        #                      1)
        # else:
        text = self.indent_spacing(col_min, self.lines[0])

        text += self.lines[0].txt
        spaces = ""

        for ln1, ln2 in pairwise(self.lines):
            if ln1.is_same_line(ln2):

                if len(ln1.txt.strip()) == len(ln2.txt.strip()) == 0:
                    spaces = 0
                    spaces = self.indent_spacing(ln1.xmax, ln2.txt.strip())
                text = text.strip() + spaces + ln2.txt.strip()
            else:
                if len(ln1.txt) == len(ln2.txt.strip()) == 0:
                    spaces = 0
                else:
                    spaces = self.indent_spacing(col_min, ln2)

                text = text.strip() + spaces + ln2.txt.strip()
                text = TS_FIXER.fix_text(text)

        return GenLT(x=self.xmin, y=self.ymin, txt=text, w=self.width,
                     h=self.height, char_wid=self.char_wid)


@dataclass
class LT(GenLT):
    """ GenLT object with Optional Line Number and Time.

    This is used specifically for deposition testimony.
    """

    lnum: Optional[int] = None
    time: Optional[datetime.datetime] = None

    def __post_init__(self):
        """Initialize the object after it has been created."""
        if len(self.txt.strip()) == 0:
            return
        new_text = TS_FIXER.fix_text(self.txt)

        mdict = self.get_line_regex(new_text)

        if ' ' in self.txt and ' ' not in self.char_wid:
            owid = sum(self.char_wid.get(ch)
                       for ch in self.txt if ch in self.char_wid)
            self.char_wid[' '] = (self.w - owid) / self.txt.count(' ')

        if not mdict:
            return

        cur_wid = sum(self.char_wid.get(ch)
                      for ch in self.txt if ch in self.char_wid)
        if self.lnum is None:
            self.lnum = mdict.get('line')
            if self.lnum:
                self.lnum = int(self.lnum)

        tval = mdict.get('time')

        self.txt = new_text

        if tval:
            self.time = datetime.datetime.strptime(tval, "%H:%M:%S"
                                                   ) if mdict.get(
                'sec') else datetime.datetime.strptime(tval, "%H:%M")

            ntxt = self.txt.replace(tval, '')
            self.txt = ntxt
            new_wid = sum(self.char_wid.get(ch)
                          for ch in self.txt if ch in self.char_wid)
            offset = cur_wid - new_wid
            cur_wid = new_wid
            self.x += offset

        # Adjust the width based on new line length
        new_wid = sum(self.char_wid.get(ch)
                      for ch in self.txt if ch in self.char_wid)
        offset = cur_wid - new_wid
        self.w -= offset

    def get_line_regex(self, txt: str):
        """Get the regular expression pattern for parsing line information."""
        mat = LINE_ID.match(txt)
        if not mat:
            return None
        mdict = mat.groupdict()

        return {
            k: v for k, v in mdict.items() if v is not None and len(v) > 0
        }

    @property
    def ln_or_pg(self):
        """Check if the LT object represents a line number or page number."""
        return self.lnum and len(self.txt) <= 2

    def __lt__(self, other):
        """Less than comparison magic method."""
        # Add your code here
        if isinstance(other, LT):
            # Case that self lies on line below other
            if (self.y > other.y and self.y >= other.y + other.h):
                return True
            # Case that self lies on line above other
            if (self.y < other.y and other.y >= self.y + self.h):
                return False
            # Case that line is inline with other
            return self.x < other.x

    def is_same_line(self, other: 'LT') -> bool:
        """Check if the LT object is on the same line as another LT object."""
        return isclose(self.y, other.y, abs_tol=min(self.h, other.h) * 0.2)
    
    def is_line_after(self, other: 'LT') -> bool:
        """Check if the LT object is on the same line as another LT object."""

        return not (self.is_same_line(other)
                    and mean([self.h, other.h]) * 2
                    > other.y - self.y > mean([self.h, other.h]))

        # return (not (self.y > other.y and self.y >= other.y + other.h)
        #        and not (self.y < other.y and other.y >= self.y + self.h))

    # def indent(self):
    #     if ' ' in self.char_wid:
    #         ls = self.char_wid.get(' ')
    #     else:
    #         las = 

def fill_missing_lines(lines, first_line=1, last_line=25):
    """
    Attempt to fill in truly missing lines from `first_line`..`last_line`.
    We guess their y-coordinates if needed, producing placeholder lines.
    
    Args:
        lines (List[LT]): Already sorted by descending y, each LT has .lnum, .y, etc.
        first_line (int): Minimum line number to expect.
        last_line (int): Maximum line number to expect.

    Returns:
        List[LT]: A new list of lines (including placeholders for missing lines).
    """
    if not lines:
        return lines

    # 1) Sort lines by descending y to ensure we know their physical order
    lines.sort(key=lambda ln: ln.y, reverse=True)

    # 2) Create a dictionary of recognized lines by their line number
    recognized = {ln.lnum: ln for ln in lines if ln.lnum is not None}

    # 3) We will build a new list that includes placeholders
    new_lines = []

    # 4) Iterate from first_line..last_line, checking if recognized
    #    We'll keep track of "previous" line object to guess the new y if missing
    prev_ln = None
    for ln_num in range(first_line, last_line+1):
        if ln_num in recognized:
            # We have a real line
            new_lines.append(recognized[ln_num])
            prev_ln = recognized[ln_num]
        else:
            # Missing line
            # Option: create a blank placeholder or skip
            # If you want placeholders, do something like:
            placeholder_y = None
            placeholder_txt = ""
            
            # Guess y if we have a prev_ln and a next_ln
            # We can look ahead for the next recognized line
            next_ln = None
            for test_num in range(ln_num+1, last_line+1):
                if test_num in recognized:
                    next_ln = recognized[test_num]
                    break

            if prev_ln and next_ln:
                # Let's say the vertical distance from prev to next is "gap"
                # and we are in the middle. If multiple lines are missing in a row,
                # we evenly subdivide the gap.
                gap = prev_ln.y - next_ln.y  # positive because descending
                total_missing = (test_num - prev_ln.lnum)  # total lines missing
                # fraction of the gap for just this line
                step = gap / float(total_missing)
                # offset from prev line's y
                offset = (ln_num - prev_ln.lnum) * step
                placeholder_y = prev_ln.y - offset
            elif prev_ln:
                # No next_ln found (missing lines at the bottom),
                # just guess a slightly smaller y
                placeholder_y = prev_ln.y - (prev_ln.h or 12.0)  # arbitrary
            else:
                # Missing lines at top with no recognized lines at all
                # guess some top coordinate?
                placeholder_y = lines[0].y + 15*(ln_num - first_line)
            
            # Build a minimal placeholder LT with the guessed y
            # NOTE: Modify to match your LT constructor signature
            print(f"x={prev_ln.x}, y={placeholder_y}, w=0, h={prev_ln.h}, b=False, lnum={ln_num}")
            
            placeholder_lt = LT(
                x=prev_ln.x if prev_ln else 50.0,
                y=placeholder_y,
                txt=placeholder_txt,
                w=0,
                char_wid=prev_ln.char_wid,
                h=prev_ln.h if prev_ln else 12.0,
                b=False,
                lnum=ln_num
            )
            placeholder_lt
            new_lines.append(placeholder_lt)

    # 5) Re-sort the final lines by descending y (in case placeholders didn't line up perfectly)
    new_lines.sort(key=lambda ln: ln.y, reverse=True)
    return new_lines


def fix_column_group(column_grp, start=1, end=25):
    """
    1. Merge out-of-sequence lines that got split (fix_erroneous_line_num).
    2. Insert placeholders for lines that are truly missing (fill_missing_lines).
    """
    # Merge incorrectly split lines
    fix_erroneous_line_num(column_grp.lines)
    
    # Actually fill any missing lines from 1..25
    column_grp.lines = fill_missing_lines(column_grp.lines, start, end)
    
    # Re‐compute / re‐sort if needed
    column_grp.lines.sort(key=lambda ln: ln.y, reverse=True)
    return column_grp


def any_page_num(txt: str) -> Optional[int]:
    """Extract page number from text."""

    mat = PAGE_PREF.match(txt.strip())
    if mat:
        return int(mat.group('pageExact'))

    mat = PAGE_NUM.match(txt.strip())

    if not mat:
        return None
    if mat.group('pageExact'):
        return int(mat.group('pageExact'))
    if mat.group('pageLikely'):
        return int(mat.group('pageLikely'))
    if mat.group('pageOrLine'):
        return int(mat.group('pageOrLine'))


def pairwise(
        iterable: Union[LT, GenLT]
        ) -> Union[Iterator[Tuple[LT, LT]], Iterator[Tuple[GenLT, GenLT]]]:
    """Return pairs of items from an iterable."""
    iterator = iter(iterable)
    a = next(iterator, None)
    for b in iterator:
        yield a, b
        a = b


@dataclass
class LTGroup:
    """Represents a group of LT objects."""

    lines: List[LT] = field(default_factory=list)
    """List of LT objects in the group."""

    char_wid: Dict[str, float] = field(default_factory=dict, repr=False)
    """Average character width of the lines in the group."""

    nl: int = 0
    """Number of lines in the group."""

    dpage: Optional[int] = None

    _cur_ws: float = 2.00
    _ws_cnt: int = 0

    def __post_init__(self):
        """Calculate average character width and number of lines."""
        if len(self.lines) > 0:
            # self.char_wid = mean(ln.char_wid for ln in self.lines)
            for ln in self.lines:
                self.char_wid.update(ln.char_wid)
            if ' ' in self.char_wid:
                vals = (LTGroup._cur_ws * LTGroup._ws_cnt
                        + self.char_wid.get(' '))
                LTGroup._ws_cnt += 1
                LTGroup._cur_ws = vals / LTGroup._ws_cnt
            else:
                self.char_wid[' '] = LTGroup._cur_ws
            self.nl = len(self.lines)

    def __iter__(self) -> Iterator[LT]:
        """Return an iterator over the lines in the group."""
        return iter(self.lines)

    def append(self, line: LT) -> float:
        """Append a line to the group."""
        assert isinstance(line, LT)
        self.lines.append(line)
        self.char_wid.update(line.char_wid)

        return self.char_wid

    def extend(self, lines: Union[List[LT], 'LTGroup']) -> float:
        """Extend the group with a list of lines or another LTGroup."""
        if isinstance(lines, LTGroup):
            self.lines.extend(lines.lines)
            self.char_wid.update(lines.char_wid)
        else:
            self.lines.extend(lines)
            for ln in lines:
                self.char_wid.update(ln.char_wid)
        return self.char_wid

    def __len__(self) -> float:
        """Return the number of lines in the group."""
        return len(self.lines)

    def __getitem__(self, idx: int) -> LT:
        """Get a line from the group by index."""
        return self.lines[idx]

    def __str__(self) -> float:
        """Return the text of the lines in the group."""
        return "\n".join(ln.txt for ln in self.lines)

    @property
    def mean_x(self) -> float:
        """Mean x-coordinate of the lines in the group."""
        return mean(ln.x for ln in self.lines)

    @property
    def mean_y(self) -> float:
        """Mean y-coordinate of the lines in the group."""
        return mean(ln.y for ln in self.lines)

    @property
    def xmin(self) -> float:
        """Minimum x-coordinate of the lines in the group."""
        if not any(self.lines):
            return None
        if len(self.lines) > 0 and isinstance(self.lines[0], LTGroup):
            return min(ln.xmin for ln in self.lines)
        return min(ln.x for ln in self.lines)

    @property
    def xmax(self) -> float:
        """Maximum x-coordinate of the lines in the group."""
        if not any(self.lines):
            return None
        if len(self.lines) > 0 and isinstance(self.lines[0], LTGroup):
            return max(ln.xmax for ln in self.lines)
        return max(ln.x + ln.w for ln in self.lines)

    @property
    def ymin(self):
        """Minimum y-coordinate of the lines in the group."""
        if len(self.lines) > 0 and isinstance(self.lines[0], LTGroup):
            return max(ln.ymin for ln in self.lines)
        return min(ln.y for ln in self.lines)

    @property
    def ymax(self):
        """Maximum y-coordinate of the lines in the group."""
        if len(self.lines) > 0 and isinstance(self.lines[0], LTGroup):
            return max(ln.ymax for ln in self.lines)
        return max(ln.y + ln.h for ln in self.lines)

    @property
    def width(self):
        """Width of the group."""
        return self.xmax - self.xmin

    @property
    def height(self):
        """Height of the group."""
        return self.ymax - self.ymin

    @property
    def lined_texts(self) -> List[LT]:
        """Return lines with line numbers."""
        return [ln for ln in self.lines if ln.lnum if ln.lnum is not None]

    @property
    def nlines(self) -> int:
        """Number of lines with line numbers."""
        if len(self.lined_texts) == 0:
            return 0
        if not any(ln.lnum for ln in self.lined_texts):
            return 0
        return max(ln.lnum for ln in self.lined_texts if ln.lnum is not None)

    def groupby_left_align(self, all_text: bool = False, tol: float = 4
                           ) -> Dict[str, 'LTGroup']:
        """Group lines by tolerance to mean x-position."""
        grps = defaultdict(LTGroup)
        if all_text:
            lns = [ln for ln in self.lines if ln is not None]
        else:
            lns = self.lined_texts
        for ln in lns:
            matched = False
            for g in grps.values():
                if abs(ln.xmin - g.mean_x) <= tol * ln.mean_char_wid():
                    g.append(ln)
                    matched = True
                    break
            if not matched:
                grps[ln.x].append(ln)


        # for grp in grps.values():
        #     cur_lnum = 0
        #     cur_line = None
        #     lnset = {}
        #     search_vals = {}
        #     for ln in sorted(grp, key=lambda ln: -ln.ymin):
        #         if ln.lnum and ln.lnum in range(self.nlines):
        #             lnset[ln.lnum] = ln.ymin

        #     # Get the average distance between adjacent lines in line set
        #     # And then identify 
        #     for idx in range(self.nlines):
        #         if idx not in lnset:
        #             search_vals[idx] = 
        #     for ln in sorted(grp, key=lambda ln: -ln.ymin):
        #         if ln.lnum and ln.lnum in range(self.nlines):
        #             lnset.add(ln.lnum)
                
        #         if ln.lnum:
        #             cur_lnum = ln.lnum
        #             cur_line = ln
        #         elif not ln.lnum and cur_line is not None and ln.is_same_line(cur_line):
        #             ln.lnum = cur_lnum
        #         elif (not ln.lnum and cur_line is not None and cur_lnum < self.nlines
        #               and ln.is_line_after(cur_line)):
        #             print(f"SETTING LINE NUMBER FOR LINE {ln} to {cur_line} + 1")
        #             ln.lnum = cur_lnum + 1
        #             cur_line = ln
        #             cur_lnum = ln.lnum
                
        #     grp = [ln for ln in grp if ln.lnum is not None]
        #for grp in grps.values():

        return grps

    def indent_spacing(self, minx: float, line: LT) -> str:
        """Approximate number of spaces from line start x-position."""
        if ' ' in line.char_wid:
            ls = line.char_wid.get(' ')
        else:
            ls = LTGroup._cur_ws
        try:
            return " " * ceil((line.xmin - minx) / ls)
        except Exception as e:
            print(e)
            print(ls, line.xmin, minx)
            raise e

    def group_lines_by_y(self, tol: float = 4.0) -> Dict[int, List['LTGroup']]:
        """
        Group lines by similar y-coordinates.

        Args:
            lines (List[GenLT]): List of GenLT objects to group.
            tol (float): Tolerance for determining if lines are on the same y-coordinate.

        Returns:
            Dict[int, List[GenLT]]: A dictionary where the key is a group ID, and the value is a list of grouped lines.
        """
        groups = defaultdict(LTGroup) # Store grouped lines
        group_id = 0

        for line in sorted(self.lines, key=lambda ln: -ln.y):
            matched = False
            for key, group in groups.items():
                if any(line.is_same_line(g) for g in group):
                    groups[key].append(line)
                    matched = True
                    break
            if not matched:
                groups[group_id].append(line)  # Create a new group
                group_id += 1

        return groups

    def merge(self, col_min: float) -> LT:
        """Merge lines in the group into a single line.

        Pairwise iterator identies approximate number of spaces between
        segments of text with the same line number.
        """
        if len(self.lines) == 0:
            raise NoLinesError(value=self)

        if self.lines[0].lnum:
            text = " " * min(len(self.indent_spacing(col_min, self.lines[0])),
                             1)
        else:
            text = self.indent_spacing(col_min, self.lines[0])

        text += self.lines[0].txt
        spaces = ""

        for ln1, ln2 in pairwise(self.lines):
            if ln1.is_same_line(ln2):

                if len(ln1.txt.strip()) == len(ln2.txt.strip()) == 0:
                    spaces = 0
                    spaces = self.indent_spacing(ln1.xmax, ln2.txt.strip())
                text = text.strip() + spaces + ln2.txt.strip()
            else:
                if len(ln1.txt) == len(ln2.txt.strip()) == 0:
                    spaces = 0
                else:
                    spaces = self.indent_spacing(col_min, ln2)

                text = text.strip() + spaces + ln2.txt.strip()
                text = TS_FIXER.fix_text(text)

        return LT(x=self.xmin, y=self.ymin, txt=text, w=self.width,
                  h=self.height, char_wid=self.char_wid, lnum=self[0].lnum)

    @classmethod
    def assign_quads(cls, grps: List['LTGroup'], w: float, h: float):
        """Get bounding boxes for the quadrants of the page."""
        def get_conds(grp: LTGroup):
            conds = {
                "TL": grp.xmin < abs(grp.xmin - w / 2) and grp.mean_y > h / 2,
                "TR": grp.xmin > abs(grp.xmin - w / 2) and grp.mean_y > h / 2,
                "BL": grp.xmin < abs(grp.xmin - w / 2) and grp.mean_y < h / 2,
                "BR": grp.xmin > abs(grp.xmin - w / 2) and grp.mean_y < h / 2,
            }
            for k, v in conds.items():
                if v:
                    return k
        bb = {}
        for grp in grps:
            bb[get_conds(grp)] = [grp.xmin, grp.ymin, grp.xmax, grp.ymax]

        has_left = "TL" in bb or "BL" in bb
        has_right = "TR" in bb or "BR" in bb
        has_top = "TL" in bb or "TR" in bb
        has_bottom = "BL" in bb or "BR" in bb

        left = min(grps, key=lambda ln: ln.xmin).xmin
        if 'TR' in bb and 'BR' in bb:
            center = min(bb['TR'][0], bb['BR'][0])
        else:
            center = max(grps, key=lambda ln: ln.xmin).xmin
        bottom_min = min(grps, key=lambda ln: ln.ymin).ymin
        bottom_max = min(grps, key=lambda ln: ln.ymax).ymax
        top_max = max(grps, key=lambda ln: ln.ymax).ymax
        top_min = max(grps, key=lambda ln: ln.ymin).ymin

        if not has_left and has_top:
            bb['TL'] = [0, top_max, left, top_min]
        if not has_left and has_bottom:
            bb['BL'] = [0, bottom_min, left, bottom_max]
        if not has_right and has_top:
            bb['TR'] = [center, top_max, w, top_min]
        if not has_right and has_bottom:
            bb['BR'] = [center, bottom_min, w, bottom_max]
        if not has_top and has_bottom:
            bb['TL'] = [0, top_max, left, top_min]
            bb['TR'] = [center, top_max, w, top_min]
        if not has_bottom and has_top:
            bb['BL'] = [0, bottom_min, left, bottom_max]
            bb['BR'] = [center, bottom_min, w, bottom_max]

        if "TL" not in bb:
            bb['TL'] = [bb['BL'][0], bb['TR'][1], bb['BL'][2], bb['TR'][3]]
        if "BL" not in bb:
            bb['BL'] = [bb['TL'][0], bb['BR'][1], bb['TL'][2], bb['BR'][3]]
        if "TR" not in bb:
            bb['TR'] = [bb['TL'][2], bb['BL'][1], bb['TL'][2], bb['BL'][3]]
        if "BR" not in bb:
            bb['BR'] = [bb['BL'][2], bb['TR'][1], bb['BL'][2], bb['TR'][3]]

        bb['TL'][2] = bb['BL'][2] = bb['TR'][0] - 2
        bb['TR'][2] = bb['BR'][2] = w

        return bb

    def process_page(self, w: float = 612.0, h: float = 792.0):
        """Process the lines in the group to extract quads."""
        # Dynamically adjust tolerance -- too low can result
        # in sparser columns.  Too high can capture page numbers
        # which must be prevented!
        for n in range(1, 20, 2):

            aligned_cols = self.groupby_left_align(tol=n)

            # aligned_cols only finds line columns with recognized line numbers
            # the problem is I am getting bad OCR documents that have most
            # but missing a few line numbers.
            # I need to find a set of all line numbers (with ln.lnum) and
            # determine what the xmin boundaries are (there is possibility of
            # quad pages or single page, so i need to know xmin to be able to
            # separate the columns, and do some more preprocessing.
            # Right now assigning quads and then when line numbers are missing
            # I end up merging many lines innappropriately because the line
            # numbers are missing.
            # I need to somehow go through maybe when assigning quads, and
            # find the lines that are missing line numbers and adding those
            # line numbers.  This will also help with finding the outside
            # numbers which i need to parse to look for page numbers.
            # So I need to like find the xmin boundaries and split the page
            # in half vertically, leavaing 2 on left and 2 on right if a quad
            # or if a single page (<30 lines total in all scenarios), simple
            # skip that step.
            # Once split, I can sort by -y, and then group fragramented components
            # that are on_same_line. The left most fragment of each compiled line
            # should have lnum (line number), each page/quad should have 1-24
            # or 1-25 line arrangement.  
            # if quad page, the  numbers should  ascend 1-24 or 1-25, and then
            # once at 24 or 25 repeat another 1-24 or 1-25 (bottom page).
            # I need to find all lines in these ranges that have no line number
            # at all, and assign line number to left most compoenent, and be
            # certain I add spaces before to account for the gap in line number
            # so it will print with correct alignment during the merge operation
            # later.
            # I need to do all of this before chkecing for page numbers and I
            # need to be sure I have 1-24 or 1-25.... Now if no line numbers
            # or lnum < 20, I want to just contine with my logic and let it
            # do its thing, because it is likely a cover or appendixx page.
            # I just want to correct minor page glitches where one to five
            # numbers missing on any given column.


            #if len(aligned_cols) == 1
            # print(self.nlines, [len(x) for x in aligned_cols.values()])
            # for ln, val in aligned_cols.items():
            #    print(f"COLS: {ln} {len(val)}")
            if self.nlines > 10:

                # for n in aligned_cols.values():
                #     if len(n) % self.nlines != 0:
                #         continue
                # print(f"REACHED CONVERGENCE MOD: {n} ")
                # # exit()
                # break
                if all(len(n) % self.nlines == 0 for n in aligned_cols.values()
                       if self.nlines in {24, 25}):
                    good_data = True
                    print(f"REACHED CONVERGENCE MOD: {n} ")
                #     # exit()
                    break

            if len(aligned_cols) > 4 and all(
                    len(x) < 10 for x in aligned_cols.values()):
                print("FINISHED")
                return "FINISHED"

        number_of_aligned = len(aligned_cols)
        print(f"ALIGNED COL COUNT: {number_of_aligned}")
        slist = []
        for v in aligned_cols.values():
            if v.nlines == 0:
                continue

            print(f"LENGTH OF V: {len(v)}, {self.nlines}")
            nsets = ceil(len(v) / self.nlines)
            print(f"NSETS: {nsets}")
            if nsets == 0:
                continue
            print([ln.lnum for ln in v])
            # corrected_v = fix_erroneous_line_num(v)
            # print(v)
            # seqs = find_sequences(v, repeat((1, v.nlines), nsets))
            seqs = find_sequences([ln.lnum for ln in v],
                                  repeat((1, v.nlines), nsets))
            slist.extend([LTGroup([v[idx] for idx in s]) for s in seqs])

        if len(slist) == 0:

            print("SLIST IS NONE!!!!!!!!!!!!!!!!!!")
            return group_lines({"TL": self})
        print(f"Number of slist: {len(slist)}")
        line_quads = self.assign_quads(slist, w, h)
        print(f"LENGTH OF LINE QUADS: {len(line_quads)}")

        quads = defaultdict(LTGroup)

        for lbl, grp in line_quads.items():
            removed = []
            xmin, ymin, xmax, ymax = grp

            for ln in sorted(self.lines, key=lambda ln: -ln.y):
                if PAGE_PREF.findall(ln.txt):
                    continue

                if (ln.xmin >= xmin and ln.xmax < xmax
                        and ln.ymax >= ymin and ln.ymin <= ymax):
                    removed.append(ln)
                    quads[lbl].append(ln)
            for r in removed:
                self.lines.remove(r)

        # If only 3 groups, then need to raise error.
        quads = group_lines(quads)
        print(f"Number of quads: {len(quads)}")
        # Search remaining lines for line numbers
        lgrps = LTGroup([ln for ln in self.lines if any_page_num(ln.txt)])
        # print(lgrps)

        # Group the new page numbers into quads
        res = lgrps.groupby_left_align(all_text=True, tol=4)
        # print(res)
        order = ["TL", "BL", "TR", "BR"]
        quads = dict(sorted(quads.items(), key=lambda x: order.index(x[0])))

        pg_cols = []
        # May need to adjust this to properly detect page
        if len([r for r in res.values() for r in r]) >= 4:
            pg_cols.extend([sorted(r, key=lambda ln: -ln.y)
                            for r in res.values() if len(r) >= 2])
        if len(pg_cols) == 0:
            pg_cols.extend([sorted(r, key=lambda ln: -ln.y)
                            for r in res.values()])

        print(f"PG COLS: {pg_cols}")
        pg_cols = sorted(pg_cols, key=lambda ln: LTGroup(ln).xmin)
        flat = [i for s in pg_cols for i in s]

        nums = [any_page_num(x.txt) for x in flat]
        nums = [v for v in nums if v is not None]
        print(f"NUMS: {nums}")

        if len(quads) == 1:
            quads = {"TL": list(quads.values())[0]}
            if len(nums) == 1:
                quads["TL"].dpage = nums[0]
                # print(quads['TL'].dpage)

            return quads

        print(f"len(nums)= {len(nums)}, len(quads)= {len(quads)}")

        # Assign page numbers
        if len(nums) >= len(quads):
            if len(quads) < 4:
                nquad = {}
                for quad_str, quad in quads.items():
                    if len(quad) < 24:
                        continue
                    nquad[quad_str] = quad
                quads = nquad
                if len(quads) != 1:
                    raise ValueError("Page Quad Error")
            pg_order = get_page_order(nums, len(quads))
            if pg_order is None:
                raise ValueError("Page Order is None")
            pg_order = [p for p in nums if p in pg_order][:len(quads)]
            print(f"page(s) detected={pg_order}")
            # exit()
            if pg_order is None:
                return quads
            for k, o in zip(quads.keys(), pg_order):
                quads[k].dpage = o
                # print(quads[k].dpage)
            return {k: v for k, v in sorted(
                quads.items(), key=lambda item: item[1].dpage)}
        return quads


def group_lines(quads_dict: Dict[str, LTGroup]) -> Dict[str, LTGroup]:
    """Group quad lines based common line number."""
    output = {}
    for k, v in quads_dict.items():
        groups = LTGroup([])
        cg = LTGroup([])
        for item in v:
            if item.lnum:
                if cg:
                    groups.append(cg.merge(v.xmin))
                cg = LTGroup([item])
            else:
                cg.append(item)
        if cg:
            groups.append(cg.merge(v.xmin))
        output[k] = groups
    return output


def sort_pages(qs: List[Dict[str, LTGroup]]) -> List[LTGroup]:
    """Sort and fill quads with missing dpage values."""
    curr_pg = 1
    filled = []

    for q in qs:
        sorted_q = {k: v for k, v in sorted(
            q.items(), key=lambda x: x[1].dpage or float('inf'))}

        for sub in sorted_q.values():
            if sub.dpage is None:
                sub.dpage = curr_pg
            else:
                curr_pg = sub.dpage
            curr_pg += 1
        filled.append(sorted_q)

    flat_subs = [itm for q in filled for itm in q.values()]

    return flat_subs


def sixminer_parser(fp: Union[str, Path]) -> List[LTGroup]:
    """Parse a deposition PDF using the Sixminer method."""
    quad_list = []
    idp = 0
    started = False
    for p in extract_pages(fp):
        lines = LTGroup([])
        for ll in p:
            if isinstance(ll, LTTextBox):
                for line in ll:
                    lines.append(LT.from_lt_text_box(line))

        ref_cnt = sum(len(APPENDIX.findall(ln.txt)) for ln in lines)
        if ref_cnt > 20:
            break
        q = lines.process_page(p.width, p.height)
        if not started and not q:
            continue
        if started and not q:
            break
        if not started and any(v.dpage == v.dpage for v in q.values()):
            started = True

        quad_list.append(q)
        idp += 1

    all_quads = sort_pages(quad_list)
    return all_quads
