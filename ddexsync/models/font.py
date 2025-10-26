
import re
from typing import List, Dict, Tuple, Optional, Union
import bisect
from dataclasses import dataclass, field
from ddexsync.models.re_parsing import split_by_pattern
from pdfminer.layout import LTChar



@dataclass
class FontType:
    fontname: str
    font_size: float
    adv: float
    writing_mode: str  # "horizontal" or "vertical"
    color: Optional[Tuple[float, float, float]] = None
    widths: dict = field(default_factory=dict, compare=False)

    @classmethod
    def from_ltchar(cls, char: LTChar) -> "FontType":
        return cls(
            fontname=char.fontname,
            font_size=char.size,
            adv=char.adv,
            writing_mode="vertical" if char.matrix[1] != 0 else "horizontal",
            color=None,
        )

    def is_bold(self) -> bool:
        return "bold" in self.fontname.lower()

    def is_italic(self) -> bool:
        return ("italic" in self.fontname.lower()
                or "oblique" in self.fontname.lower())

    def sort_key(self):
        """
        Define a tuple that captures your desired sort order:
        - Larger fonts first (so we use a negative value).
        - Bold and italic flags.
        - Optionally, consider the widths dictionary if needed.
        """
        return (
            -self.font_size,
            self.is_bold(),
            self.is_italic(),
            -(self.adv)
        )

    def __lt__(self, other: 'FontType') -> bool:
        return self.sort_key() < other.sort_key()

    def comparable_fonts(self):
        pass

    def get_width(self, text: str):
        """Calculate width of input text from font widths."""
        pass

    def get_indents(
            self,
            text: str,
            pattern: re.Pattern = re.compile(r"\s{2,}")):
        """Split text by pattern into tuples of (str, xmin).

        Uses pattern.finditer to find start and end locations where pattern
        found. The
        """
        outputs = [(match.group(), match.start()) for match in pattern.finditer(text)]

        return outputs if outputs else [(text, 0)]



@dataclass
class DocFonts:
    """Unique fonts and allows fast lookup by font properties."""

    fonts: List[FontType] = field(default_factory=list)
    _font_map: Dict[Tuple[str, float, str], FontType] = field(
        default_factory=dict, init=False)

    def _make_key(self, char: LTChar) -> Tuple[str, float, str]:
        return (char.fontname, char.size, "vertical"
                if char.matrix[1] != 0 else "horizontal")

    def add_char(self, char: LTChar):
        """Add an LTChar to the collection.
        Update widths if font exists, otherwise add new.
        """
        key = self._make_key(char)
        if key in self._font_map:
            font = self._font_map[key]
            text = char.get_text()
            if text not in font.widths:
                font.widths[text] = char.adv
        else:
            new_font = FontType.from_ltchar(char)
            self._font_map[key] = new_font

            # Keep fonts sorted on insertion using bisect
            bisect.insort(self.fonts, new_font)

    def get_level(self, font_or_char: Union[FontType, LTChar]) -> int:
        """Finds the sorted position (level) of the font in our collection."""
        if isinstance(font_or_char, LTChar):
            key = self._make_key(font_or_char)
            font = self._font_map.get(key)
        elif isinstance(font_or_char, FontType):
            font = font_or_char
        else:
            return -1  # Invalid type

        if font is None or font not in self.fonts:
            return -1  # Not found

        return bisect.bisect_left(self.fonts, font)
