"""Regular Expressions for Parsing

Module contains all regular expressions for parsing.

- Inferring data types
- Inferring arguments (page number ranges)
"""
import re
import datetime
from dataclasses import dataclass
from typing import Optional, List, Any, Tuple

from dateutil import parser


@dataclass
class DtypeRE:
    id: str
    regex: re.Pattern
    type: type
    time_pat: Optional[str] = None

    def parse_split(self, value: str):
        mat = list(self.regex.finditer(value))
        output = []
        for idr, r in enumerate(mat):
            if idr == 0 and r.start() > 0:
                val = value[:r.start()]
                output.append(val)

            if not self.time_pat:
                output.append(self.type(value[slice(*r.span())]))
            else:
                dt = datetime.datetime.strptime(
                    value[slice(*r.span())], self.time_pat)
                if self.time_pat == "%H:%M:%S":
                    output.append(dt.time())
                else:
                    output.append(dt)
            if idr == len(mat) - 1:
                output.append(value[r.end():])
        return output

    def parse_split_lines(self, value: List[Any]):
        output = {}
        for idv, val in enumerate(value):
            if isinstance(val, str):
                new_output = self.parse_split(val)
                if len(new_output) > 0:
                    output[idv] = new_output
        return output


# MAYER LLP
# 10 5400 Holly Avenue Northeast
#  Building 3B
# 11 Albuquerque, New Mexico 87112
#  BY: DAVID C. LARSEN, ESQ.
# 12 505-595-1414
#  dlarsen@mayerllp.com

def split_text_by_pattern(text: str, pattern: re.Pattern = re.compile(r"/s{2,}")):
 
    outputs= []
    for text, match in zip(pattern.split(text), pattern.finditer(text)):
        if match.start() == 0:
            outputs.append((text, match.end()))


@dataclass
class DtypeParser:
    """Parsing datatypes.

    Types are parsed from Complex -> Simple.

    For best use, first 
        - Address
        - Date + Time (multi-line)

    Phone Number
    Time Stamp
    Date Util
    Email
    """
    _breaks = DtypeRE(
        "breaks",
        r"^(?P<section_break>([-=_~]\s*){3,})|^(?P<column_divide>[|:()\[\]{}<>\\]+)$",
        str
    )

    # 2 or 3 Lines
    _address = DtypeRE(
        "address",
        r"^(?P<address1>\d{1,5}[\sA-Za-z0-9\.\-#\',&]+)\n?(?P<address2>[A-Za-z0-9\.\-#\',&\s]+)?\n(?P<city>[A-Za-z\s\.'-]+),\s*(?P<state>[A-Z]{2})\s+(?P<zip>\d{5}(?:-\d{4})?)$",
        str
    )

    # Person Name 
    _person_re = DtypeRE(
        "person",
        re.compile(r"^(?P<prefix>(Dr\.?|Mr\.?|Mrs\.?|Ms\.?|Mx\.?|Prof\.?|Hon\.?|Rev\.?|Attorney|Att)\s+)?(?P<first_name>[A-Z][a-z]+)(?:\s+(?P<middle_name>[A-Z][a-z]+|[A-Z]\.))?\s+(?P<last_name>[A-Z][a-z]+)(?:,?\s+(?P<suffix>(Jr\.?|Sr\.?|II|III|IV|Ph\.?D\.?|Esq\.?|Esquire|MD|DDS|P\.?E\.?|CPA|PE|P\.E\.|M.S.|D\.F\.E\.|DFE)))?$", re.IGNORECASE),
        str
    )

    _business_re = DtypeRE(
        "business",
        re.compile(r"^(?P<business_name>.*(?:\b(?:LLC|LLP|PLC|Inc|Corp|Ltd|Co|Group|Tech|Enterprises?|Solutions?|Systems?|Industries?|Partners?|Consulting|Holdings?|Services?|Foundation|Association|Trust|Committee|Council|Network|Institute|Bank|Ventures?|Investments?|Capital|Global|Strategies?|Resources?|Media|Marketing|Advisors?|Management|Law|Finance|Legal|Medical|Dental|Hospital|University|Academy|Labs?|Research|Engineering|Construction|Development)\b\s*)+.*?)(?:\s+(?:d\.b\.a\.|dba|doing business as)\s+(?P<dba>.*))?(?:\s+(?:f\.k\.a\.|fka|formerly known as)\s+(?P<fka>.*))?$", re.IGNORECASE),
        str)

    _phone_re = DtypeRE(
        "phone_number",
        re.compile(r"(?P<phone_number>\(?(?P<area_code>\d{3})\)?(?:[-.\·\s\~]*)(?P<exchange_code>\d{3})[-.\·\s+\~]*(?P<line_number>\d{4}))"),
        str)

    _time_re = DtypeRE(
        "time_stamp",
        re.compile(r"(?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:(?P<min>[0-5][0-9])(?::(?P<sec>[0-5][0-9])))"),
        datetime.datetime, "%H:%M:%S")

    _float_re = DtypeRE(
        "float",
        re.compile(r"(?P<float>[-]*[0-9]+\.[0-9]{1,8})|(?P<na>N/A)"),
        float)
    _int_re = DtypeRE(
        "int",
        re.compile(r"(?P<int>[-]?([0-9]+)+)"),
        int)
    _bool_re = DtypeRE(
        "bool",
        re.compile(r"(?P<true>ON|TRUE)|(?P<false>OFF|FALSE)",
                   re.IGNORECASE),
        bool)

    @classmethod
    def parse_cell(cls, value: str):
        pass

    @classmethod
    def split_line(cls, value: str, incl_tokens: bool = True):
        value = re.sub("a.m.", "AM", value)
        value = re.sub("p.m.", "PM", value)

        outputs = [value]
        for fld in [cls._time_re, cls._float_re, cls._int_re, cls._bool_re]:
            new_output = fld.parse_split_lines(outputs)
            for idx, oput in new_output.items():
                outputs.remove(outputs[idx])
                outputs_bf = outputs[:idx]
                outputs_af = outputs[idx:]
                outputs_bf.extend(oput)
                outputs_bf.extend(outputs_af)
            outputs = outputs_bf
        return outputs

@dataclass
class DepoSectionParser:
    """ Use regular expressions to parse a line for spacing.
    """
    _breaks = DtypeRE(
        "breaks",
        r"^(?P<section_break>([-=_~]\s*){3,})|^(?P<column_divide>[|:()\[\]{}<>\\]+)$",
        str
    )

    # 2 or 3 Lines
    _question = DtypeRE(
        "Q",
        r"Q",
        str
    )

    # Person Name 
    _person_re = DtypeRE(
        "person",
        re.compile(r"^(?P<prefix>(Dr\.?|Mr\.?|Mrs\.?|Ms\.?|Mx\.?|Prof\.?|Hon\.?|Rev\.?|Attorney|Att)\s+)?(?P<first_name>[A-Z][a-z]+)(?:\s+(?P<middle_name>[A-Z][a-z]+|[A-Z]\.))?\s+(?P<last_name>[A-Z][a-z]+)(?:,?\s+(?P<suffix>(Jr\.?|Sr\.?|II|III|IV|Ph\.?D\.?|Esq\.?|Esquire|MD|DDS|P\.?E\.?|CPA|PE|P\.E\.|M.S.|D\.F\.E\.|DFE)))?$", re.IGNORECASE),
        str
    )

    _business_re = DtypeRE(
        "business",
        re.compile(r"^(?P<business_name>.*(?:\b(?:LLC|LLP|PLC|Inc|Corp|Ltd|Co|Group|Tech|Enterprises?|Solutions?|Systems?|Industries?|Partners?|Consulting|Holdings?|Services?|Foundation|Association|Trust|Committee|Council|Network|Institute|Bank|Ventures?|Investments?|Capital|Global|Strategies?|Resources?|Media|Marketing|Advisors?|Management|Law|Finance|Legal|Medical|Dental|Hospital|University|Academy|Labs?|Research|Engineering|Construction|Development)\b\s*)+.*?)(?:\s+(?:d\.b\.a\.|dba|doing business as)\s+(?P<dba>.*))?(?:\s+(?:f\.k\.a\.|fka|formerly known as)\s+(?P<fka>.*))?$", re.IGNORECASE),
        str)

    _exam_re = DtypeRE(
        "exam",
        re.compile(r"(?P<phone_number>\(?(?P<area_code>\d{3})\)?(?:[-.\·\s\~]*)(?P<exchange_code>\d{3})[-.\·\s+\~]*(?P<line_number>\d{4}))"),
        str)

    _qa_re = DtypeRE(
        "phone_number",
        re.compile(r"(?P<phone_number>\(?(?P<area_code>\d{3})\)?(?:[-.\·\s\~]*)(?P<exchange_code>\d{3})[-.\·\s+\~]*(?P<line_number>\d{4}))"),
        str)

    _time_re = DtypeRE(
        "time_stamp",
        re.compile(r"(?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:(?P<min>[0-5][0-9])(?::(?P<sec>[0-5][0-9])))"),
        datetime.datetime, "%H:%M:%S")


    @classmethod
    def parse_cell(cls, value: str):
        pass

    @classmethod
    def split_line(cls, value: str, incl_tokens: bool = True):
        value = re.sub("a.m.", "AM", value)
        value = re.sub("p.m.", "PM", value)

        outputs = [value]
        for fld in [cls._time_re, cls._float_re, cls._int_re, cls._bool_re]:
            new_output = fld.parse_split_lines(outputs)
            for idx, oput in new_output.items():
                outputs.remove(outputs[idx])
                outputs_bf = outputs[:idx]
                outputs_af = outputs[idx:]
                outputs_bf.extend(oput)
                outputs_bf.extend(outputs_af)
            outputs = outputs_bf
        return outputs



# # November 19, 2020
# sentence = """VIDEOTAPED VIDEOCONFERENCE DEPOSITION OF KURTIS WARD
 
#  9:02 am MST"""

# date = parser.parse(sentence, fuzzy_with_tokens=True, ignoretz=True)  # `fuzzy=True` ignores non-date parts
# today = datetime.datetime.now()
# print(date)  # Output: 2024-01-05 10:00:00
# print(today)
# if today.date() == date[0].date():
#     dt = date[0].time()
#     print(dt)
# print(0.2)

# sentence = "09:05:10 10 quite get that. What was that?"


# prs = DtypeParser.split_line(sentence)
# print(prs)

import re
from typing import List, Tuple, Optional


import re
from typing import List, Tuple, Optional


import re
from typing import List, Tuple, Optional


def split_by_pattern(
    text: str,
    pattern: re.Pattern
) -> List[Tuple[Optional[str], str, int]]:
    """
    Split text by a given pattern and return (match, word, start_position).

    This function splits the input text based on a specified regex pattern 
    (e.g., multiple spaces, numbers) and returns a list of tuples where:
        - The first element is the matched separator.
        - The second element is the extracted word after the separator.
        - The third element is the starting index of the word 
          in the original text.

    Empty segments are ignored.

    Args:
        text (str): The input string containing words and separator patterns.
        pattern (re.Pattern): The regex pattern to split the text.

    Returns:
        List[Tuple[Optional[str], str, int]]: A list of 
            (match, word, start_position) tuples.
    """
    outputs = []
    matches = list(pattern.finditer(text))

    if not matches:
        return [(None, text, 0)]  # No matches found, return the whole text

    for i, match in enumerate(matches):
        start_pos = match.end()  # Start position of the word after the match
        if i < len(matches) - 1:
            # Extract text up to the next match
            next_match_start = matches[i + 1].start()
            extracted_text = text[start_pos:next_match_start].strip()
        else:
            # Last match, take everything after it
            extracted_text = text[start_pos:].strip()

        if extracted_text:  # Avoid adding empty text
            outputs.append((match.group(), extracted_text, start_pos))

    return outputs



if __name__ == "__main__":
    import re
    import re
    patt = re.compile(r"(?P<lined>((?P<line_indent>((?P<time>(?P<hr>(?:[0-1]?[0-9]|2[0-3]))\:(?P<min>[0-5][0-9])(?::(?P<sec>[0-5][0-9])))(?:[\s\·]+))*((?P<page_line>1[0-9]|2[0-5]|[1-9])(?:[\s\·]+|$)))((?P<exam>(?:[^QA]*E[\s\-.]*[Xx][\s\-.]*[Aa][\s\-.]*[Mm][\s\-.]*[Ii][\s\-.]*[Nn][\s\-.]*[Aa][\s\-.]*[Tt][\s\-.]*[Ii][\s\-.]*[Oo][\s\-.]*[Nn]))|(?P<comment>(?P<by>[A-Z\W]+.*)(?:\:[\s\-.]+))*((?P<QA>((?P<Q>Q[\.]?)|(?P<A>A[\.]?)(?:[\s\·]*)))*)*((?:(BY\s+|By\s+))*(?P<name>(?P<attorney_salutation>[A-Z][A-Za-z]\.*)(?:\s+)(?P<attorney_last_name>[A-Z\W]+.*))\:$)*(?P<text>.*$))))|(^(?P<page>(?:Page\s+)*\d+))")


    text = "5   BY MR. LANGSAM:"
    #finders = patt.match(text)

    #{'lined': '5   BY MR. LANGSAM:', 'line_indent': '5   ', 'time': None, 'hr': None, 'min': None, 'sec': None, 'page_line': '5', 'exam': None, 'comment': None, 'by': None, 'QA': None, 'Q': None, 'A': None, 'name': 'MR. LANGSAM', 'attorney_salutation': 'MR.', 'attorney_last_name': 'LANGSAM', 'text': '', 'page': None}
   # [('lined', '5   BY MR. LANGSAM', 0), ('line_indent', )
    # print(finders.)
    # print(finders.groupdict())
    # res = split_by_pattern(text, pattern=patt)
    # print(res)
