"""Deposition PDF page and line numbers parser."""

import datetime
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from itertools import combinations, islice, repeat
from math import ceil, floor
from pathlib import Path
from statistics import mean
from typing import Dict, Iterator, List, Optional, Tuple, Union

from ddexsync.config import logger
from ddexsync.parser_exceptions import NoLinesError
from pdfminer.high_level import extract_pages
from pdfminer.layout import LTChar, LTTextBox

# Header Name
DEPONENT = re.compile(
    r"(?:(Deposition|DEPOSITION)\s+of\s+)"
    r"([A-Z\']+\s+[A-Z]+\s*[A-Z]+)"
)

PAGE_PREF = re.compile(r"^(?:\s*Page\s+)(?P<pageExact>[0-9]{1,3})")

# Simplified regex patterns for page and line numbers
PAGE_NUM = re.compile(
    r"^(?:\s*Page\s+)*"
    r"(?P<pageExact>([0-9]{1,3})|([0-9]{1,3})(?:\s+\([0-9]{1,3}\)))"
    r"|(?P<pageLikely>(^2[6-9]|[3-9][0-9]|[1-9][0-9][0-9])$)"
    r"|(?P<pageOrLine>^[0-9]{1,3}\s*$)"
)

APPENDIX = re.compile(
    r"(?<!\d:)(?P<page>\d+):(?P<line>(?:[1-9]|1[0-9]|2[0-5])(?:,(?:[1-9]|"
    r"1[0-9]|2[0-5]))*)(?:[;\s]+(?P<next_page>\d+):(?P<next_line>(?:[1-9]|"
    r"1[0-9]|2[0-5])(?:,(?:[1-9]|1[0-9]|2[0-5]))*))\b"
)

LINE_ID = re.compile(
    r"^[\s\·]*(?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:(?P<min>[0-5][0-9])"
    r"(?::(?P<sec>[0-5][0-9])))?(?:[\s\·]*)(?:(?P<line>[1-9]|1[0-9]|2[0-5])"
    r"(?:$|[\s\·]+(?P<text>.*)))"
)

LINE_ONLY = re.compile(r"(?:^[\s·]+)(?P<line>\d+)(?:[\s·]+)$")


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
    return results


def longest_consecutive_seq(nums):
    """Return the longest consecutive sequence in nums (any order)."""
    nums = set(nums)
    best_seq = []
    for n in nums:
        # Only check for starts of sequences
        if n - 1 not in nums:
            seq = [n]
            next_n = n + 1
            while next_n in nums:
                seq.append(next_n)
                next_n += 1
            if len(seq) > len(best_seq):
                best_seq = seq
    return best_seq


def get_page_order(n, ll=4):
    """
    n: list of candidate page numbers
    ll: number of quads to assign
    Returns list of ll sequential page numbers from n, preserving original order
    """
    if len(n) < ll:
        return None
    seq = set(longest_consecutive_seq(n))
    filtered = [x for x in n if x in seq]
    if len(filtered) >= ll:
        return filtered[:ll]
    return None

def get_line_regex(txt: str):
    """Parse either ' 7\\nSome text' or a single '7  Some text' line."""
    litems = txt.split('\n')

    # Case: number on first line, text on following line(s)
    if len(litems) > 1:
        first_num = LINE_ONLY.findall(litems[0])
        if first_num:
            base = int(first_num[0])
            # Treat each following visual line as consecutive logical lines
            out = []
            for idt, it in enumerate(litems[1:]):
                it = it.rstrip('\n')
                if not it:
                    continue
                out.append({"line": base + idt + 0, "text": it})
            return out if out else None

    # Case: single line like ' 7  Some text'
    m = LINE_ID.match(txt)
    if not m:
        return None
    md = m.groupdict()
    return [{k: v for k, v in md.items() if v}]




# def get_line_regex(txt: str):
#     """Get the regular expression pattern for parsing line information."""
#     litems = "\n".join([x for x in str(txt).split('\n') if len(x) > 0])
#     litems = str(txt).split('\n')

#     if len(litems) > 1:
#         line_num = None
#         first_num = LINE_ONLY.findall(litems[0])
#         if len(first_num) > 0:
#             line_num = int(first_num[0])
#             return [{
#                 "line": line_num + idt + 1,
#                 "text": it.replace("\n", "")}
#                 for idt, it in enumerate(litems[1:])]

#     mat = LINE_ID.match(str(litems))
#     if not mat:
#         return None
#     mdict = mat.groupdict()

#     return [{
#         k: v for k, v in mdict.items() if v is not None and len(v) > 0
#     }]


@dataclass
class LT:
    """Represents a text line in a PDF document."""

    x: float
    y: float
    txt: str
    w: float
    h: float
    char_wid: float
    lnum: Optional[int] = None
    time: Optional[datetime.datetime] = None

    @staticmethod
    def from_lt_text_box(tb: LTTextBox) -> List['LT']:
        """Explode a TextBox into line objects; split 'line\\ntext' shapes.

        Returns one LT per logical line. If pdf line is ' 7\\nSome text',
        we emit LT(lnum=7, txt='Some text').
        """
        # derive char width (spaces first, else alnum fallback)
        sw = [ch.width for ch in tb if isinstance(ch, LTChar)
            and ch.get_text() == " "]
        if not sw:
            sw = [ch.width for ch in tb if isinstance(ch, LTChar)
                and re.match(r"[A-Za-z0-9]", ch.get_text())]
        chsize = (tb.width / max(len(tb.get_text()), 1)) if not sw else mean(sw)

        out_lines: List[LT] = []
        raw = tb.get_text()

        # Handle the “number on its own line” case (e.g., ' 7\\nSome text')
        # get_line_regex() already returns a list of dicts with
        # {'line': int, 'text': str} when it sees that pattern.
        mlist = get_line_regex(raw)

        if mlist:
            # Each dict -> one LT
            for it in mlist:
                lnum = int(it.get('line'))
                txt = it.get('text') or ""
                out_lines.append(
                    LT(
                        x=tb.x0, y=tb.y0, txt=txt, w=tb.width,
                        h=tb.height / max(len(mlist), 1),
                        char_wid=chsize, lnum=lnum
                    )
                )
            return out_lines

        # Fallback: a normal text line without an explicit line number
        out_lines.append(
            LT(
                x=tb.x0, y=tb.y0, txt=raw, w=tb.width,
                h=tb.height, char_wid=chsize
            )
        )
        return out_lines

    # @staticmethod
    # def from_lt_text_box(lt: LTTextBox) -> List['LT']:
    #     """Create an LT object from an LTTextBox object."""
    #     chars = [ch.width for ch in lt if
    #              isinstance(ch, LTChar) and ch.get_text() == " "]
    #     if len(chars) == 0:
    #         chars = [ch.width for ch in lt if isinstance(ch, LTChar)
    #                  and re.match(r"[A-Za-z0-9]", ch.get_text())]
    #     if len(chars) == 0:
    #         chsize = lt.width / len(lt.get_text())
    #     else:
    #         chsize = mean(chars)

    #     out_lines = []
    #     all_text = lt.get_text()
    #     print(all_text)
    #     mlist = get_line_regex(all_text)
    #     print(f"MLIST: {mlist}")
    #     if mlist:
    #         for it in mlist:
    #             lnum = int(it.get('line'))
    #             txt = it.get('text')
    #             lt = LT(x=lt.x0, y=lt.y0, txt=txt, w=lt.width,
    #                     h=lt.height / len(mlist), char_wid=chsize, lnum=lnum)
    #             out_lines.append(  # <-- you forgot to append here
    #                 LT(x=lt.x0, y=lt.y0, txt=txt, w=lt.width,
    #                 h=lt.height / len(mlist), char_wid=chsize,
    #                 lnum=lnum)
    #             )
    #     else:
    #         out_lines.append(LT(x=lt.x0, y=lt.y0, txt=all_text, w=lt.width,
    #                          h=lt.height, char_wid=chsize))
    #     print(f"OUTLINES: {out_lines}")
    #     exit()
    #     return out_lines

    def __post_init__(self):
        """Initialize the object after it has been created."""
        mdict = LINE_ID.match(self.txt)
        if mdict:
            mdict_grp = mdict.groupdict()
            self.time = mdict_grp.get('time')
            if self.time:
                self.time = datetime.datetime.strptime(self.time, "%H:%M:%S"
                                                        ) if mdict_grp.get(
                    'sec') else datetime.datetime.strptime(self.time, "%H:%M")
            self.lnum = int(mdict_grp.get('line'))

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
        return (not (self.y > other.y and self.y >= other.y + other.h)
                and not (self.y < other.y and other.y >= self.y + self.h))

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
        return " " * ceil((self.xmin - minx) / self.char_wid)


def any_page_num(txt: str) -> Optional[int]:
    s = txt.strip()

    # quick reject if the token contains punctuation that pages never have
    # (prevents '877-370-3377' and similar)
    if re.search(r"[-/.:]", s):
        return None

    m = PAGE_NUM.match(s)
    if not m:
        return None

    gd = m.groupdict()
    if gd.get('pageExact'):
        return int(re.sub(r"[^\d]", "", gd['pageExact']))  # strip parens/spaces just in case
    if gd.get('pageLikely'):
        return int(gd['pageLikely'])
    if gd.get('pageOrLine'):
        return int(gd['pageOrLine'])
    return None


def pairwise(iterable: LT) -> Iterator[Tuple[LT, LT]]:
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

    char_wid: float = 0.0
    """Average character width of the lines in the group."""

    nl: int = 0
    """Number of lines in the group."""

    dpage: Optional[int] = None

    def __post_init__(self):
        """Calculate average character width and number of lines."""
        if len(self.lines) > 0:
            self.char_wid = mean(ln.char_wid for ln in self.lines)
            self.nl = len(self.lines)

    def __iter__(self) -> Iterator[LT]:
        """Return an iterator over the lines in the group."""
        return iter(self.lines)

    def append(self, line: LT) -> float:
        """Append a line to the group."""
        assert isinstance(line, LT)
        self.lines.append(line)
        self.char_wid = mean(ln.char_wid for ln in self.lines)
        return self.char_wid

    def extend(self, lines: Union[List[LT], 'LTGroup']) -> float:
        """Extend the group with a list of lines or another LTGroup."""
        if isinstance(lines, LTGroup):
            self.lines.extend(lines.lines)
        else:
            self.lines.extend(lines)
        self.char_wid = mean(ln.char_wid for ln in self.lines)
        return self.char_wid

    def __len__(self) -> float:
        """Return the number of lines in the group."""
        return len(self.lines)

    def __getitem__(self, idx: int) -> LT:
        """Get a line from the group by index."""
        return self.lines[idx]

    def __str__(self) -> float:
        """Return the text of the lines in the group."""
        return "".join(ln.txt for ln in self.lines)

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
        if len(self.lines) > 0 and isinstance(self.lines[0], LTGroup):
            return min(ln.xmin for ln in self.lines)
        return min(ln.x for ln in self.lines)

    @property
    def xmax(self) -> float:
        """Maximum x-coordinate of the lines in the group."""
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
            lns = self.lines
        else:
            lns = self.lined_texts
        for ln in lns:
            matched = False
            for g in grps.values():
                if abs(ln.xmin - g.mean_x) <= tol * ln.char_wid:
                    g.append(ln)
                    matched = True
                    break
            if not matched:
                grps[ln.x].append(ln)
        return grps

    def merge(self, col_min: float) -> LT:
        """Merge lines in the group into a single line.

        Pairwise iterator identies approximate number of spaces between
        segments of text with the same line number.
        """
        if len(self.lines) == 0:
            raise NoLinesError(value=self)

        if self.lines[0].lnum:
            text = " " * min(len(self.lines[0].indent_spacing(col_min)), 1)
        else:
            text = self.lines[0].indent_spacing(col_min)

        text += self.lines[0].txt
        for ln1, ln2 in pairwise(self.lines):
            if ln1.is_same_line(ln2):
                spaces = ln2.indent_spacing(ln1.xmax)
                text = text.rstrip() + spaces + ln2.txt
            else:
                spaces = ln2.indent_spacing(col_min)
                text += spaces + ln2.txt
        text = text.rstrip()
        return LT(x=self.xmin, y=self.ymin, txt=text, w=self.width,
                  h=self.height, char_wid=self.char_wid, lnum=self[0].lnum)

    def assign_quads(self, grps: List['LTGroup'], w: float, h: float):
        """Compute TL/BL/TR/BR bounding boxes from grouped content."""
        mid_x, mid_y = w / 2.0, h / 2.0

        # Start with "empty" boxes
        def empty_box():
            return [float('inf'), float('inf'), float('-inf'), float('-inf')]

        bb = {
            'TL': empty_box(),
            'TR': empty_box(),
            'BL': empty_box(),
            'BR': empty_box()
        }
        seen = set()

        def label_for(grp):
            # Use content center, not xmin vs abs(xmin - mid_x)
            cx = (grp.xmin + grp.xmax) / 2.0
            cy = (grp.ymin + grp.ymax) / 2.0
            top = cy > mid_y
            left = cx < mid_x
            return ('T' if top else 'B') + ('L' if left else 'R')

        # Expand boxes per detected quadrant
        for grp in grps:
            lbl = label_for(grp)
            box = bb[lbl]
            box[0] = min(box[0], grp.xmin)
            box[1] = min(box[1], grp.ymin)
            box[2] = max(box[2], grp.xmax)
            box[3] = max(box[3], grp.ymax)
            seen.add(lbl)

        # Defaults for missing quadrants: use half-page rectangles
        defaults = {
            'TL': [0.0,   mid_y, mid_x, h],
            'BL': [0.0,   0.0,   mid_x, mid_y],
            'TR': [mid_x, mid_y, w,     h],
            'BR': [mid_x, 0.0,   w,     mid_y],
        }
        for lbl in ('TL', 'BL', 'TR', 'BR'):
            box = bb[lbl]
            if (lbl not in seen) or (box[0] == float('inf')):
                bb[lbl] = list(defaults[lbl])

        # Snap to halves with a tiny gap to avoid overlaps
        gap = 2.0
        # Left boxes end just before mid_x; right boxes start just after
        bb['TL'][2] = bb['BL'][2] = max(0.0, mid_x - gap)
        bb['TR'][0] = bb['BR'][0] = min(w,  mid_x + gap)
        # Top boxes start at mid_y; bottom boxes end at mid_y
        bb['TL'][1] = bb['TR'][1] = max(bb['TL'][1], mid_y)
        bb['BL'][3] = bb['BR'][3] = min(bb['BL'][3], mid_y)

        # Ensure each box is within page bounds and not inverted
        def clamp_fix(b):
            x0, y0, x1, y1 = b
            x0 = max(0.0, min(x0, w))
            x1 = max(0.0, min(x1, w))
            y0 = max(0.0, min(y0, h))
            y1 = max(0.0, min(y1, h))
            if x1 < x0: x0, x1 = x1, x0
            if y1 < y0: y0, y1 = y1, y0
            return [x0, y0, x1, y1]

        for k in bb:
            bb[k] = clamp_fix(bb[k])

        logger.debug(f"[assign_quads] boxes: { {k: tuple(v) for k,v in bb.items()} }")
        return bb

    def process_page(self, started: bool = False,
                    w: float = 612.0, h: float = 792.0):
        """Process page lines to extract quads (single/4-up, robust fallback)."""

        # ---------- Tunables ----------
        LINE_COL_THRESHOLD = 20   # >20 numeric-only lines => line-number column
        PAGE_COL_MAX = 2          # 1–2 numeric-only lines => page-number column

        # ---------- Helpers ----------
        def numericish(txt: str) -> bool:
            s = txt.strip()
            if len(s) > 12 or any(ch.isalpha() for ch in s):
                return False
            return bool(re.match(r'^\d{1,4}(?:\s*\(\d{1,4}\))?$', s))

        def header_page_num(ln):
            return any_page_num(ln.txt.strip())

        def is_header_line_factory(headerish_ids: set[int]):
            return lambda ln: id(ln) in headerish_ids

        def quad_center(bb):
            x0, y0, x1, y1 = bb
            return ((x0 + x1) / 2.0, (y0 + y1) / 2.0)

        def dist2(ax, ay, bx, by):
            dx, dy = ax - bx, ay - by
            return dx * dx + dy * dy

        def default_quads_from_page_size():
            mid_x, mid_y = w / 2.0, h / 2.0
            return {
                "TL": (0.0,   mid_y, mid_x, h),
                "BL": (0.0,   0.0,   mid_x, mid_y),
                "TR": (mid_x, mid_y, w,     h),
                "BR": (mid_x, 0.0,   w,     mid_y),
            }

        def _no_dup_assign(quads: dict, label: str, num: int) -> bool:
            if num is None:
                return False
            if any(getattr(q, 'dpage', None) == num for q in quads.values()):
                return False
            quads.setdefault(label, LTGroup([]))
            quads[label].dpage = num
            return True

        # merge helper (short)
        def _merged(d: dict) -> dict:
            return merge_within_quads(d)

        # NEW: split headers by side using quad boundary and header.xmin
        def _split_headers_by_side(line_quads: dict, headers: list):
            boundary = w / 2.0
            try:
                lxmax = None
                rxmin = None
                if "TL" in line_quads:
                    lxmax = line_quads["TL"][2]
                if "BL" in line_quads:
                    lxmax = (line_quads["BL"][2] if lxmax is None
                            else max(lxmax, line_quads["BL"][2]))
                if "TR" in line_quads:
                    rxmin = line_quads["TR"][0]
                if "BR" in line_quads:
                    rxmin = (line_quads["BR"][0] if rxmin is None
                            else min(rxmin, line_quads["BR"][0]))
                if lxmax is not None and rxmin is not None:
                    boundary = (lxmax + rxmin) / 2.0
            except Exception:
                pass

            left_hdrs = sorted(
                (h for h in headers
                if getattr(h, "xmin", h.mean_x) <= boundary),
                key=lambda h: -h.mean_y
            )
            right_hdrs = sorted(
                (h for h in headers
                if getattr(h, "xmin", h.mean_x) > boundary),
                key=lambda h: -h.mean_y
            )
            logger.debug(f"Left headers:  {[header_page_num(h) for h in left_hdrs]}")
            logger.debug(f"Right headers: {[header_page_num(h) for h in right_hdrs]}")
            return left_hdrs, right_hdrs

        logger.debug("=== PROCESS PAGE START ===")
        logger.debug(f"Started={started}, total lines={len(self.lines)}")

        # ---------- Group columns ----------
        aligned_cols = self.groupby_left_align(all_text=True)
        logger.debug(f"Aligned columns found: {len(aligned_cols)}")

        header_cols = set()
        header_col_counts = {}
        line_cols = set()
        real_cols = {}
        page_candidates: list[int] = []

        for k, col in aligned_cols.items():
            numish_flags = [numericish(ln.txt) for ln in col.lines]
            numish_count = sum(numish_flags)
            if numish_count > LINE_COL_THRESHOLD:
                line_cols.add(k)
                logger.debug(
                    "Line-number col %s: %d numeric-ish lines (>%d)",
                    k, numish_count, LINE_COL_THRESHOLD
                )
            elif 1 <= numish_count <= PAGE_COL_MAX:
                header_cols.add(k)
                header_col_counts[k] = numish_count
                nums_here = []
                for ln, f in zip(col.lines, numish_flags):
                    if f:
                        pn = header_page_num(ln)
                        nums_here.append(pn)
                        if pn is not None:
                            page_candidates.append(pn)
                logger.debug(
                    "Header col %s: %d numeric-ish lines -> nums=%s",
                    k, numish_count, nums_here
                )
            else:
                real_cols[k] = col

        # Strict header lines from header cols only
        header_lines_precise = []
        for k in header_cols:
            for ln in aligned_cols[k].lines:
                if numericish(ln.txt):
                    n = header_page_num(ln)
                    if n is not None:
                        header_lines_precise.append(ln)

        headerish_ids: set[int] = set(id(ln) for ln in header_lines_precise)
        is_header_line = is_header_line_factory(headerish_ids)

        headers = header_lines_precise[:]
        header_nums = [header_page_num(h) for h in headers]
        header_nums = [n for n in header_nums if n is not None]
        unique_header_nums = sorted(set(header_nums))
        logger.debug(
            "Header lines detected (strict): %d -> nums=%s, unique=%s",
            len(headers), header_nums, unique_header_nums
        )

        # Global sniff only when no header cols
        unique_global_nums = []
        if not header_cols:
            gc = []
            for ln in self.lines:
                if getattr(ln, 'lnum', None) is not None:
                    continue
                n = header_page_num(ln)
                if n is not None:
                    gc.append(n)
            unique_global_nums = sorted(set(gc))

        # ---------- SINGLE-PAGE SHORT-CIRCUITS ----------
        if not header_cols and len(unique_global_nums) == 1:
            n = unique_global_nums[0]
            logger.debug(
                "Global single-page short-circuit (no header cols): %s", n
            )
            group = group_lines({"TL": self})
            group["TL"].dpage = n
            
            return _merged(group)

        if len(unique_header_nums) == 1:
            logger.debug(
                "Single-page short-circuit (one unique header-col number)."
            )
            group = group_lines({"TL": self})
            group["TL"].dpage = unique_header_nums[0]
            print(_merged(group))
            return _merged(group)

        if not started and not unique_header_nums and not unique_global_nums:
            logger.debug(
                "First-page guard: no page numbers; treating as single TL."
            )
            return _merged(group_lines({"TL": self}))

        two_small_headers = (
            sum(1 for k in header_cols
                if 1 <= header_col_counts.get(k, 0) <= PAGE_COL_MAX) >= 2
        )
        if (len(real_cols) <= 1) and (len(header_cols) <= 1) and \
                (not two_small_headers):
            group = group_lines({"TL": self})
            if unique_header_nums:
                group["TL"].dpage = min(unique_header_nums)
                logger.debug(
                    "Single page (<=1 header col) -> header min %s",
                    group["TL"].dpage
                )
            elif unique_global_nums:
                group["TL"].dpage = min(unique_global_nums)
                logger.debug(
                    "Single page (<=1 header col) -> global min %s",
                    group["TL"].dpage
                )
            else:
                logger.debug("Single page (<=1 header col) -> no numbers.")
            return _merged(group)

        if started and (self.nlines == 0 or len(aligned_cols) == 0):
            logger.debug("No lines after started=True; skipping page.")
            return None

        # ---------- Preferred path: per-line sequences ----------
        slist = []
        for v in aligned_cols.values():
            if v.nlines == 0:
                continue
            nsets = floor(len(v) / self.nlines)
            if nsets == 0:
                continue
            seqs = find_sequences([ln.lnum for ln in v],
                                repeat((1, v.nlines), nsets))
            slist.extend([LTGroup([v[idx] for idx in s]) for s in seqs])

        # ---------- Fallback if no structured lines ----------
        if not slist:
            logger.debug(
                "No structured line groups; attempting 4-up header fallback."
            )

            if not headers and not unique_global_nums:
                logger.debug("No header/global numbers; single TL (fallback).")
                return _merged(group_lines({"TL": self}))

            line_quads = default_quads_from_page_size()
            quads = defaultdict(LTGroup)

            # Move non-header lines into quads
            for lbl, (xmin, ymin, xmax, ymax) in line_quads.items():
                removed = []
                for ln in sorted(self.lines, key=lambda ln: -ln.y):
                    cond_x = (ln.xmin >= xmin and ln.xmax < xmax)
                    cond_y = (ln.ymax >= ymin and ln.ymin <= ymax)
                    if cond_x and cond_y and not is_header_line(ln):
                        removed.append(ln)
                        quads[lbl].append(ln)
                for r in removed:
                    self.lines.remove(r)

            quads = group_lines(quads)
            order = ["TL", "BL", "TR", "BR"]
            quads = dict(sorted(quads.items(),
                                key=lambda x: order.index(x[0])))

            # Collapse to single if only one quad has content
            nonempty = {k: v for k, v in quads.items() if len(v) > 0}
            if len(nonempty) == 1:
                only = next(iter(nonempty))
                logger.debug(
                    "[fallback] One quad has content (%s); collapse to TL.", only
                )
                group = group_lines({"TL": nonempty[only]})
                if unique_header_nums:
                    group["TL"].dpage = min(unique_header_nums)
                elif not header_cols and unique_global_nums:
                    group["TL"].dpage = min(unique_global_nums)
                return _merged(group)

            # Split headers by quad boundary + xmin
            left_hdrs, right_hdrs = _split_headers_by_side(line_quads, headers)

            # Top/Bottom by side
            def assign_side(side_hdrs, top_key, bot_key):
                if (len(side_hdrs) >= 1 and top_key in quads and
                        getattr(quads[top_key], 'dpage', None) is None):
                    _no_dup_assign(quads, top_key, header_page_num(side_hdrs[0]))
                if (len(side_hdrs) >= 2 and bot_key in quads and
                        getattr(quads[bot_key], 'dpage', None) is None):
                    _no_dup_assign(quads, bot_key, header_page_num(side_hdrs[1]))

            assign_side(left_hdrs, "TL", "BL")
            assign_side(right_hdrs, "TR", "BR")

            # Proximity fallback (no-dup)
            used = {
                v.dpage for v in quads.values()
                if getattr(v, 'dpage', None) is not None
            }
            for lbl, bb in line_quads.items():
                if getattr(quads.get(lbl, None), 'dpage', None) is not None:
                    continue
                cx, cy = quad_center(bb)
                cand = headers[:] if headers else []
                if not cand and not header_cols:
                    cand = [ln for ln in self.lines
                            if getattr(ln, 'lnum', None) is None
                            and numericish(ln.txt)]
                cand_sorted = sorted(
                    cand, key=lambda ln: dist2(cx, cy, ln.mean_x, ln.mean_y)
                )

                num = None
                for ln in cand_sorted:
                    n = header_page_num(ln)
                    if n is not None and n not in used:
                        num = n
                        break
                if num is None:
                    for ln in cand_sorted:
                        n = header_page_num(ln)
                        if n is not None:
                            num = n
                            break

                if _no_dup_assign(quads, lbl, num):
                    used.add(num)

            # Order fallback
            missing = [k for k, v in quads.items()
                    if getattr(v, 'dpage', None) is None]
            if missing:
                usable = (unique_header_nums or
                        ([] if header_cols else unique_global_nums))
                if usable and len(usable) >= len(quads):
                    pg_order = get_page_order(usable, len(quads))
                    if pg_order:
                        for k, o in zip(quads.keys(), pg_order):
                            if (getattr(quads[k], 'dpage', None) is None and
                                    _no_dup_assign(quads, k, o)):
                                pass

            res = {k: getattr(v, 'dpage', None) for k, v in quads.items()}
            logger.debug(f"[fallback] Final quad pages: {res}")
            if all(getattr(v, 'dpage', None) is not None for v in quads.values()):
                merged = _merged(quads)
                return {
                    k: v for k, v in sorted(
                        merged.items(), key=lambda item: item[1].dpage
                    )
                }
            return _merged(quads)

        # ---------- Preferred path (has slist) ----------
        line_quads = self.assign_quads(slist, w, h)
        logger.debug(
            "Line quads assigned (preferred path): %s",
            list(line_quads.keys())
        )

        quads = defaultdict(LTGroup)
        for lbl, bb in line_quads.items():
            xmin, ymin, xmax, ymax = bb
            removed = []
            for ln in sorted(self.lines, key=lambda ln: -ln.y):
                cond_x = (ln.xmin >= xmin and ln.xmax < xmax)
                cond_y = (ln.ymax >= ymin and ln.ymin <= ymax)
                if cond_x and cond_y and not is_header_line(ln):
                    removed.append(ln)
                    quads[lbl].append(ln)
            for r in removed:
                self.lines.remove(r)

        quads = group_lines(quads)
        order = ["TL", "BL", "TR", "BR"]
        quads = dict(sorted(quads.items(), key=lambda x: order.index(x[0])))

        # Collapse to single if only one quad has content
        nonempty = {k: v for k, v in quads.items() if len(v) > 0}
        if len(nonempty) == 1:
            only = next(iter(nonempty))
            logger.debug(
                "Only one quad has content (%s); collapsing to TL.", only
            )
            group = group_lines({"TL": nonempty[only]})
            if unique_header_nums:
                group["TL"].dpage = min(unique_header_nums)
            elif not header_cols and unique_global_nums:
                group["TL"].dpage = min(unique_global_nums)

            return _merged(group)

        # Split headers by side for preferred path
        left_hdrs, right_hdrs = _split_headers_by_side(line_quads, headers)

        def assign_side(side_hdrs, top_key, bot_key):
            if (len(side_hdrs) >= 1 and
                    getattr(quads.get(top_key, None), 'dpage', None) is None):
                n = header_page_num(side_hdrs[0])
                _no_dup_assign(quads, top_key, n)
            if (len(side_hdrs) >= 2 and
                    getattr(quads.get(bot_key, None), 'dpage', None) is None):
                n = header_page_num(side_hdrs[1])
                _no_dup_assign(quads, bot_key, n)

        assign_side(left_hdrs, "TL", "BL")
        assign_side(right_hdrs, "TR", "BR")

        # Proximity fallback (no-dup)
        used = {
            v.dpage for v in quads.values()
            if getattr(v, 'dpage', None) is not None
        }
        for lbl, bb in line_quads.items():
            if getattr(quads.get(lbl, None), 'dpage', None) is not None:
                continue
            cx, cy = quad_center(bb)

            cand = headers[:] if headers else []
            if not cand and not header_cols:
                cand = [ln for ln in self.lines
                        if getattr(ln, 'lnum', None) is None
                        and numericish(ln.txt)]
            cand_sorted = sorted(
                cand, key=lambda ln: dist2(cx, cy, ln.mean_x, ln.mean_y)
            )

            num = None
            for ln in cand_sorted:
                n = header_page_num(ln)
                if n is not None and n not in used:
                    num = n
                    break
            if num is None:
                for ln in cand_sorted:
                    n = header_page_num(ln)
                    if n is not None:
                        num = n
                        break

            if _no_dup_assign(quads, lbl, num):
                used.add(num)

        # Order fallback
        missing = [k for k, v in quads.items()
                if getattr(v, 'dpage', None) is None]
        if missing:
            usable = (unique_header_nums or
                    ([] if header_cols else unique_global_nums))
            if usable and len(usable) >= len(quads):
                pg_order = get_page_order(usable, len(quads))
                if pg_order:
                    for k, o in zip(quads.keys(), pg_order):
                        if (getattr(quads[k], 'dpage', None) is None and
                                _no_dup_assign(quads, k, o)):
                            pass

        res = {k: getattr(v, 'dpage', None) for k, v in quads.items()}
        logger.debug(f"Final quad pages: {res}")

        if all(getattr(v, 'dpage', None) is not None for v in quads.values()):
            logger.debug("All quads have page numbers.")
            merged = _merged(quads)
            return {
                k: v for k, v in sorted(
                    merged.items(), key=lambda item: item[1].dpage
                )
            }

        logger.debug("=== PROCESS PAGE END (incomplete assignments) ===")
        
        return _merged(quads)


    # def process_page(self, started: bool = False,
    #                  w: float = 612.0, h: float = 792.0):
    #     """Process the lines in the group to extract quads (single/4-up, robust fallback)."""

    #     # ---------- Tunables ----------
    #     LINE_COL_THRESHOLD = 20   # >20 numeric-only lines => line-number column
    #     PAGE_COL_MAX = 2          # 1–2 numeric-only lines => page-number column

    #     # ---------- Helpers ----------
    #     def numericish(txt: str) -> bool:
    #         s = txt.strip()
    #         if len(s) > 12 or any(ch.isalpha() for ch in s):
    #             return False
    #         return bool(re.match(r'^\d{1,4}(?:\s*\(\d{1,4}\))?$', s))

    #     def header_page_num(ln):
    #         return any_page_num(ln.txt.strip())

    #     def is_header_line_factory(headerish_ids: set[int]):
    #         return lambda ln: id(ln) in headerish_ids

    #     def quad_center(bb):
    #         x0, y0, x1, y1 = bb
    #         return ((x0 + x1) / 2.0, (y0 + y1) / 2.0)

    #     def dist2(ax, ay, bx, by):
    #         dx, dy = ax - bx, ay - by
    #         return dx * dx + dy * dy

    #     def default_quads_from_page_size():
    #         mid_x, mid_y = w / 2.0, h / 2.0
    #         return {
    #             "TL": (0.0,   mid_y, mid_x, h),
    #             "BL": (0.0,   0.0,   mid_x, mid_y),
    #             "TR": (mid_x, mid_y, w,     h),
    #             "BR": (mid_x, 0.0,   w,     mid_y),
    #         }

    #     def _no_dup_assign(quads: dict, label: str, num: int) -> bool:
    #         if num is None:
    #             return False
    #         if any(getattr(q, 'dpage', None) == num for q in quads.values()):
    #             return False
    #         quads.setdefault(label, LTGroup([]))
    #         quads[label].dpage = num
    #         return True

    #     # NEW: split headers by side using the quad boundary and header.xmin
    #     def _split_headers_by_side(line_quads: dict, headers: list):
    #         # Compute a robust boundary from current quad boxes; fall back to w/2
    #         # We prefer TR.xmin and TL.xmax if present; otherwise mid_x
    #         boundary = w / 2.0
    #         try:
    #             lxmax = None
    #             rxmin = None
    #             if "TL" in line_quads:
    #                 lxmax = line_quads["TL"][2]
    #             if "BL" in line_quads:
    #                 lxmax = line_quads["BL"][2] if lxmax is None else max(lxmax, line_quads["BL"][2])
    #             if "TR" in line_quads:
    #                 rxmin = line_quads["TR"][0]
    #             if "BR" in line_quads:
    #                 rxmin = line_quads["BR"][0] if rxmin is None else min(rxmin, line_quads["BR"][0])
    #             if lxmax is not None and rxmin is not None:
    #                 boundary = (lxmax + rxmin) / 2.0
    #         except Exception:
    #             pass

    #         # Use xmin (left edge) to classify which side the small number lives in
    #         left_hdrs  = sorted((h for h in headers if getattr(h, "xmin", h.mean_x) <= boundary),
    #                             key=lambda h: -h.mean_y)
    #         right_hdrs = sorted((h for h in headers if getattr(h, "xmin", h.mean_x) >  boundary),
    #                             key=lambda h: -h.mean_y)
    #         logger.debug(f"Left headers:  {[header_page_num(h) for h in left_hdrs]}")
    #         logger.debug(f"Right headers: {[header_page_num(h) for h in right_hdrs]}")
    #         return left_hdrs, right_hdrs

    #     logger.debug("=== PROCESS PAGE START ===")
    #     logger.debug(f"Started={started}, total lines={len(self.lines)}")

    #     # ---------- Group columns ----------
    #     aligned_cols = self.groupby_left_align(all_text=True)
    #     logger.debug(f"Aligned columns found: {len(aligned_cols)}")

    #     header_cols = set()
    #     header_col_counts = {}
    #     line_cols = set()
    #     real_cols = {}
    #     page_candidates: list[int] = []

    #     for k, col in aligned_cols.items():
    #         print([ln.txt for ln in col.lines])
    #         numish_flags = [numericish(ln.txt) for ln in col.lines]
    #         numish_count = sum(numish_flags)
    #         if numish_count > LINE_COL_THRESHOLD:
    #             line_cols.add(k)
    #             logger.debug(f"Line-number col {k}: {numish_count} numeric-ish lines (>{LINE_COL_THRESHOLD})")
    #         elif 1 <= numish_count <= PAGE_COL_MAX:
    #             header_cols.add(k)
    #             header_col_counts[k] = numish_count
    #             nums_here = []
    #             for ln, f in zip(col.lines, numish_flags):
    #                 if f:
    #                     pn = header_page_num(ln)
    #                     nums_here.append(pn)
    #                     if pn is not None:
    #                         page_candidates.append(pn)
    #             logger.debug(f"Header col {k}: {numish_count} numeric-ish lines -> nums={nums_here}")
    #         else:
    #             real_cols[k] = col

    #     # Strict header lines from header cols only
    #     header_lines_precise = []
    #     for k in header_cols:
    #         for ln in aligned_cols[k].lines:
    #             if numericish(ln.txt):
    #                 n = header_page_num(ln)
    #                 if n is not None:
    #                     header_lines_precise.append(ln)

    #     headerish_ids: set[int] = set(id(ln) for ln in header_lines_precise)
    #     is_header_line = is_header_line_factory(headerish_ids)

    #     headers = header_lines_precise[:]
    #     header_nums = [header_page_num(h) for h in headers]
    #     header_nums = [n for n in header_nums if n is not None]
    #     unique_header_nums = sorted(set(header_nums))
    #     logger.debug(f"Header lines detected (strict): {len(headers)} -> nums={header_nums}, unique={unique_header_nums}")

    #     # Global sniff only when no header cols
    #     unique_global_nums = []
    #     if not header_cols:
    #         gc = []
    #         for ln in self.lines:
    #             if getattr(ln, 'lnum', None) is not None:
    #                 continue
    #             n = header_page_num(ln)
    #             if n is not None:
    #                 gc.append(n)
    #         unique_global_nums = sorted(set(gc))

    #     # ---------- SINGLE-PAGE SHORT-CIRCUITS ----------
    #     if not header_cols and len(unique_global_nums) == 1:
    #         n = unique_global_nums[0]
    #         logger.debug(f"Global single-page short-circuit (no header cols): {n}")
    #         group = group_lines({"TL": self})

    #         group["TL"].dpage = n
    #         return group

    #     if len(unique_header_nums) == 1:
    #         logger.debug("Single-page short-circuit (one unique header-col number).")
    #         group = group_lines({"TL": self})
    #         group["TL"].dpage = unique_header_nums[0]
    #         return group

    #     if not started and not unique_header_nums and not unique_global_nums:
    #         logger.debug("First-page guard: no page numbers found; treating as single TL.")
    #         return group_lines({"TL": self})

    #     two_small_headers = sum(1 for k in header_cols if 1 <= header_col_counts.get(k, 0) <= PAGE_COL_MAX) >= 2
    #     if (len(real_cols) <= 1) and (len(header_cols) <= 1) and (not two_small_headers):
    #         group = group_lines({"TL": self})
    #         if unique_header_nums:
    #             group["TL"].dpage = min(unique_header_nums)
    #             logger.debug(f"Single page (<=1 header col) -> assigned header min {group['TL'].dpage}")
    #         elif unique_global_nums:
    #             group["TL"].dpage = min(unique_global_nums)
    #             logger.debug(f"Single page (<=1 header col) -> assigned global min {group['TL'].dpage}")
    #         else:
    #             logger.debug("Single page (<=1 header col) -> no numbers found.")
    #         return group

    #     if started and (self.nlines == 0 or len(aligned_cols) == 0):
    #         logger.debug("No lines found after started=True; skipping page.")
    #         return None

    #     # ---------- Preferred path: per-line sequences ----------
    #     slist = []
    #     for v in aligned_cols.values():
    #         if v.nlines == 0:
    #             continue
    #         nsets = floor(len(v) / self.nlines)
    #         if nsets == 0:
    #             continue
    #         seqs = find_sequences([ln.lnum for ln in v], repeat((1, v.nlines), nsets))
    #         slist.extend([LTGroup([v[idx] for idx in s]) for s in seqs])

    #     # ---------- Fallback if no structured lines ----------
    #     if not slist:
    #         logger.debug("No structured line groups; attempting 4-up header-based fallback.")

    #         if not headers and not unique_global_nums:
    #             logger.debug("No header/global numbers; returning single TL (fallback).")
    #             return group_lines({"TL": self})

    #         line_quads = default_quads_from_page_size()
    #         quads = defaultdict(LTGroup)

    #         # Move non-header lines into quads
    #         for lbl, (xmin, ymin, xmax, ymax) in line_quads.items():
    #             removed = []
    #             for ln in sorted(self.lines, key=lambda ln: -ln.y):
    #                 if (ln.xmin >= xmin and ln.xmax < xmax and
    #                     ln.ymax >= ymin and ln.ymin <= ymax and
    #                     not is_header_line(ln)):
    #                     removed.append(ln)
    #                     quads[lbl].append(ln)
    #             for r in removed:
    #                 self.lines.remove(r)

    #         quads = group_lines(quads)
    #         order = ["TL", "BL", "TR", "BR"]
    #         quads = dict(sorted(quads.items(), key=lambda x: order.index(x[0])))

    #         # Collapse to single if only one quad has content
    #         nonempty = {k: v for k, v in quads.items() if len(v) > 0}
    #         if len(nonempty) == 1:
    #             only = next(iter(nonempty))
    #             logger.debug(f"[fallback] Only one quad has content ({only}); collapsing to single TL.")
    #             group = group_lines({"TL": nonempty[only]})
    #             if unique_header_nums:
    #                 group["TL"].dpage = min(unique_header_nums)
    #             elif not header_cols and unique_global_nums:
    #                 group["TL"].dpage = min(unique_global_nums)
    #             return group

    #         # NEW: split headers by quad boundary + xmin
    #         left_hdrs, right_hdrs = _split_headers_by_side(line_quads, headers)

    #         # Top/Bottom by side
    #         def assign_side(side_hdrs, top_key, bot_key):
    #             if len(side_hdrs) >= 1 and top_key in quads and getattr(quads[top_key], 'dpage', None) is None:
    #                 _no_dup_assign(quads, top_key, header_page_num(side_hdrs[0]))
    #                 if getattr(quads[top_key], 'dpage', None) is not None:
    #                     logger.debug(f"[fallback] Assigned {quads[top_key].dpage} -> {top_key} (top)")
    #             if len(side_hdrs) >= 2 and bot_key in quads and getattr(quads[bot_key], 'dpage', None) is None:
    #                 _no_dup_assign(quads, bot_key, header_page_num(side_hdrs[1]))
    #                 if getattr(quads[bot_key], 'dpage', None) is not None:
    #                     logger.debug(f"[fallback] Assigned {quads[bot_key].dpage} -> {bot_key} (bottom)")

    #         assign_side(left_hdrs,  "TL", "BL")
    #         assign_side(right_hdrs, "TR", "BR")

    #         # Proximity fallback (no-dup) — header-only; global only if no header cols
    #         used = {v.dpage for v in quads.values() if getattr(v, 'dpage', None) is not None}
    #         for lbl, bb in line_quads.items():
    #             if getattr(quads.get(lbl, None), 'dpage', None) is not None:
    #                 continue
    #             cx, cy = quad_center(bb)
    #             cand = headers[:] if headers else []
    #             if not cand and not header_cols:
    #                 cand = [ln for ln in self.lines if getattr(ln, 'lnum', None) is None and numericish(ln.txt)]
    #             cand_sorted = sorted(cand, key=lambda ln: dist2(cx, cy, ln.mean_x, ln.mean_y))

    #             num = None
    #             for ln in cand_sorted:
    #                 n = header_page_num(ln)
    #                 if n is not None and n not in used:
    #                     num = n
    #                     break
    #             if num is None:
    #                 for ln in cand_sorted:
    #                     n = header_page_num(ln)
    #                     if n is not None:
    #                         num = n
    #                         break

    #             if _no_dup_assign(quads, lbl, num):
    #                 used.add(num)
    #                 logger.debug(f"[fallback:prox] Assigned {num} -> {lbl} (no-dup)")

    #         # Order fallback
    #         missing = [k for k, v in quads.items() if getattr(v, 'dpage', None) is None]
    #         if missing:
    #             usable = unique_header_nums or ([] if header_cols else unique_global_nums)
    #             if usable and len(usable) >= len(quads):
    #                 pg_order = get_page_order(usable, len(quads))
    #                 logger.debug(f"[fallback:order] nums={usable}, order={pg_order}")
    #                 if pg_order:
    #                     for k, o in zip(quads.keys(), pg_order):
    #                         if getattr(quads[k], 'dpage', None) is None and _no_dup_assign(quads, k, o):
    #                             logger.debug(f"[fallback:order] Assigned {o} -> {k}")

    #         res = {k: getattr(v, 'dpage', None) for k, v in quads.items()}
    #         logger.debug(f"[fallback] Final quad pages: {res}")
    #         if all(getattr(v, 'dpage', None) is not None for v in quads.values()):
    #             return {k: v for k, v in sorted(quads.items(), key=lambda item: item[1].dpage)}
    #         return quads

    #     # ---------- Preferred path (has slist) ----------
    #     line_quads = self.assign_quads(slist, w, h)
    #     logger.debug(f"Line quads assigned (preferred path): {list(line_quads.keys())}")

    #     quads = defaultdict(LTGroup)
    #     for lbl, bb in line_quads.items():
    #         xmin, ymin, xmax, ymax = bb
    #         removed = []
    #         for ln in sorted(self.lines, key=lambda ln: -ln.y):
    #             if (ln.xmin >= xmin and ln.xmax < xmax and
    #                 ln.ymax >= ymin and ln.ymin <= ymax and
    #                 not is_header_line(ln)):
    #                 removed.append(ln)
    #                 quads[lbl].append(ln)
    #         for r in removed:
    #             self.lines.remove(r)

    #     quads = group_lines(quads)
    #     order = ["TL", "BL", "TR", "BR"]
    #     quads = dict(sorted(quads.items(), key=lambda x: order.index(x[0])))

    #     # Collapse to single if only one quad has content
    #     nonempty = {k: v for k, v in quads.items() if len(v) > 0}
    #     if len(nonempty) == 1:
    #         only = next(iter(nonempty))
    #         logger.debug(f"Only one quad has content ({only}); collapsing to single TL (preferred path).")
    #         group = group_lines({"TL": nonempty[only]})
    #         if unique_header_nums:
    #             group["TL"].dpage = min(unique_header_nums)
    #         elif not header_cols and unique_global_nums:
    #             group["TL"].dpage = min(unique_global_nums)
    #         return group

    #     # NEW: use quad-aware left/right split here too
    #     left_hdrs, right_hdrs = _split_headers_by_side(line_quads, headers)

    #     def assign_side(side_hdrs, top_key, bot_key):
    #         if len(side_hdrs) >= 1 and getattr(quads.get(top_key, None), 'dpage', None) is None:
    #             n = header_page_num(side_hdrs[0])
    #             if _no_dup_assign(quads, top_key, n):
    #                 logger.debug(f"Assigned {n} -> {top_key} (top)")
    #         if len(side_hdrs) >= 2 and getattr(quads.get(bot_key, None), 'dpage', None) is None:
    #             n = header_page_num(side_hdrs[1])
    #             if _no_dup_assign(quads, bot_key, n):
    #                 logger.debug(f"Assigned {n} -> {bot_key} (bottom)")

    #     assign_side(left_hdrs,  "TL", "BL")
    #     assign_side(right_hdrs, "TR", "BR")

    #     # Proximity fallback (no-dup) — header-only; global only if no header cols
    #     used = {v.dpage for v in quads.values() if getattr(v, 'dpage', None) is not None}
    #     for lbl, bb in line_quads.items():
    #         if getattr(quads.get(lbl, None), 'dpage', None) is not None:
    #             continue
    #         cx, cy = quad_center(bb)

    #         cand = headers[:] if headers else []
    #         if not cand and not header_cols:
    #             cand = [ln for ln in self.lines if getattr(ln, 'lnum', None) is None and numericish(ln.txt)]
    #         cand_sorted = sorted(cand, key=lambda ln: dist2(cx, cy, ln.mean_x, ln.mean_y))

    #         num = None
    #         for ln in cand_sorted:
    #             n = header_page_num(ln)
    #             if n is not None and n not in used:
    #                 num = n
    #                 break
    #         if num is None:
    #             for ln in cand_sorted:
    #                 n = header_page_num(ln)
    #                 if n is not None:
    #                     num = n
    #                     break

    #         if _no_dup_assign(quads, lbl, num):
    #             used.add(num)
    #             logger.debug(f"Proximity fallback: assigned {num} -> {lbl} (no-dup)")

    #     # Order fallback
    #     missing = [k for k, v in quads.items() if getattr(v, 'dpage', None) is None]
    #     if missing:
    #         usable = unique_header_nums or ([] if header_cols else unique_global_nums)
    #         if usable and len(usable) >= len(quads):
    #             pg_order = get_page_order(usable, len(quads))
    #             logger.debug(f"Page order fallback: nums={usable}, order={pg_order}")
    #             if pg_order:
    #                 for k, o in zip(quads.keys(), pg_order):
    #                     if getattr(quads[k], 'dpage', None) is None and _no_dup_assign(quads, k, o):
    #                         logger.debug(f"Assigned via order {o} -> {k}")

    #     res = {k: getattr(v, 'dpage', None) for k, v in quads.items()}
    #     logger.debug(f"Final quad pages: {res}")
    #     if all(getattr(v, 'dpage', None) is not None for v in quads.values()):
    #         logger.debug("All quads have page numbers.")
    #         return {k: v for k, v in sorted(quads.items(), key=lambda item: item[1].dpage)}

    #     logger.debug("=== PROCESS PAGE END (incomplete assignments) ===")
    #     return quads
def group_lines(quads_dict: Dict[str, LTGroup]) -> Dict[str, LTGroup]:
    """Group quad lines by common line number, preserving individual LTs."""
    output = {}
    for k, v in quads_dict.items():
        if not isinstance(v, LTGroup):
            continue

        new_grp = LTGroup([])
        buffer = []

        for ln in sorted(v.lines, key=lambda x: (-x.y, x.x)):
            # If this LT has a new line number, flush any buffered lines
            if ln.lnum is not None and buffer:
                new_grp.extend(buffer)
                buffer = [ln]
            else:
                buffer.append(ln)

        # flush remainder
        if buffer:
            new_grp.extend(buffer)

        new_grp.dpage = getattr(v, "dpage", None)
        output[k] = new_grp

    return output

def merge_within_quads(quads: Dict[str, LTGroup]) -> Dict[str, LTGroup]:
    """Merge inline fragments within each quad into one LT per line.

    Uses LTGroup.merge() + LT.is_same_line() and preserves .dpage.
    Adds compact debug on before/after counts and previews.
    """
    def _preview_lines(lines: List[LT], n: int = 3) -> str:
        if not lines:
            return ""
        txts = [ln.txt.strip() for ln in lines[:n] if ln.txt]
        pv = " | ".join(txts)
        return (pv[:120] + "…") if len(pv) > 120 else pv

    out: Dict[str, LTGroup] = {}

    for k, grp in quads.items():
        if not isinstance(grp, LTGroup) or len(grp.lines) == 0:
            out[k] = grp
            continue

        # Sort reading order: top->bottom (y desc), left->right (x asc)
        lines = sorted(grp.lines, key=lambda ln: (-ln.y, ln.x))
        col_min = min(ln.xmin for ln in lines)

        logger.debug(
            "[merge] %s: before n=%d, dpage=%s, preview='%s'",
            k, len(lines), getattr(grp, 'dpage', None),
            _preview_lines(lines)
        )

        merged_lines: List[LT] = []
        buf = LTGroup([])

        for ln in lines:
            if len(buf) == 0:
                buf.append(ln)
                continue

            same_row_num = (
                (buf[0].lnum is not None and ln.lnum == buf[0].lnum)
            )
            same_row_geom = buf[0].is_same_line(ln)

            if same_row_num or same_row_geom:
                buf.append(ln)
            else:
                # Close current row
                merged_lines.append(buf.merge(col_min))
                buf = LTGroup([ln])

        if len(buf) > 0:
            merged_lines.append(buf.merge(col_min))

        new_grp = LTGroup(merged_lines)
        new_grp.dpage = getattr(grp, 'dpage', None)
        out[k] = new_grp

        logger.debug(
            "[merge] %s: after n=%d, dpage=%s, "
            "first='%s'", k, len(new_grp.lines), new_grp.dpage,
            _preview_lines(new_grp.lines)
        )

    # Top-level snapshot
    keys = list(out.keys())
    dpgs = [getattr(out[k], 'dpage', None) for k in keys]
    counts = [len(out[k].lines) for k in keys]
    logger.debug("[merge] result keys=%s", keys)
    logger.debug("[merge] result dpages=%s", dpgs)
    logger.debug("[merge] result counts=%s", counts)

    return out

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


# def sixminer_parser(fp: Union[str, Path]) -> List[LTGroup]:
#     """Parse a deposition PDF using the Sixminer method."""
#     quad_list = []
#     idp = 0
#     started = False
#     for p in extract_pages(fp):
#         lines = LTGroup([])
#         for ll in p:
#             if isinstance(ll, LTTextBox):
#                 for line in ll:
#                     lines.extend(LT.from_lt_text_box(line))

#         ref_cnt = sum(len(APPENDIX.findall(ln.txt)) for ln in lines)
#         if ref_cnt > 20:
#             break
#         q = lines.process_page(p.width, p.height)
#         if not started and not q:
#             continue
#         if started and not q:
#             break
#         if not started and any(v.dpage == v.dpage for v in q.values()):
#             started = True

#         quad_list.append(q)
#         idp += 1

#     all_quads = sort_pages(quad_list)
#     return all_quads
