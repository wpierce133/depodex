from pdfminer.high_level import extract_text, extract_pages
from pdfminer.layout import LAParams, LTTextBox
import pypandoc
from glob import glob
from os.path import join
from ddexsync.config import Config
from pathlib import Path

import re
# 14Deposition transcript of Matthew Elkins, 10/10/23, pp. 52 and 82.

frefb = re.compile(r'^(?P<fnote>\d+)[^\s]*(?P<fnote_txt>[A-Za-z]?\.?\s*(.*))', re.MULTILINE)
# frefb = re.compile(r"(?:(?P<fnote>^[0-9]+)(?:\.\s*))(?P<fnote_txt>[^0-9]+.*)$")
fref = re.compile(r"^(?P<txt>.*)(?<=\.|\"|\”|\,|\))(?:\s*)(?P<footnote_ref>[0-9]+)")

from pydantic import BaseModel, Field
from typing import Optional
from itertools import pairwise
from typing import List, Optional

class ReportSentence(BaseModel):
    para: int = Field(..., description="Paragraph id, starting from index 0.")
    sid: int = Field(..., description="Sentence id. Each paragraph starts at sentence 0.")
    text: str = Field(..., description="Sentence text")
    footnote: Optional[str] = Field(None, decsription="Reference text for footnote") 

class ReportHeader2(BaseModel):
    id: int = Field(..., description="Header level 2 id.")
    title: str = Field(..., description="Header level 2 title.")
    texts: List[ReportSentence] = Field(default_factory=list)

class ReportHeader1(BaseModel):
    id: int = Field(..., description="Header level 1 id.")
    title: str = Field(..., description="Header level 1 title.")
    subheaders: List[ReportHeader2] = Field(default_factory=list)
    texts: List[ReportSentence] = Field(default_factory=list)


class FootNote(BaseModel):
    # ine_id: int = Field(...)
    id: int = Field(...)
    text: str = Field(...)
    body_ln: Optional[str] = Field(None)

class FootNoteRef(BaseModel):
    line_id: int = Field(...)
    id: int = Field(...)
    text: str = Field(...)

class DocLine(BaseModel):
    page_id: int = Field(...)
    line_id: int = Field(...)
    ref: Optional[str] = Field(None)
    footnote: Optional[str] = Field(None)



class ReportPage(BaseModel):
    page_num: int = Field(..., description="Page number.")
    body: str = Field(..., description="Body of report.")
    footnotes: List[FootNote] = Field(
        default_factory=list,
        description="List of footnotes referenced in body.")



def extract_footnotes_with_pdfminer(pdf_path):
    """
    Extracts footnotes from a PDF file using pdfminer.six.
    Assumes footnotes are at the bottom of the page or marked with numbers.
    """
    # Extract the full text from the PDF
    laparams = LAParams()  # Customize layout parameters if needed
    text = extract_text(pdf_path, laparams=laparams)
    
    footnotes = []
    # Split the text into pages and then lines
    # pages = text.split('\f')  # Split by form feed character (page delimiter)
    
    # for idp, page in enumerate(text):
    
    for idp, page in enumerate(extract_pages(pdf_path)):
        lns1 = [ln.get_text() for ln in page if isinstance(ln, LTTextBox)]
        lines = []
        for ln in lns1:
            lines.extend(ln.split('\n'))

        refs = []
        fnotes = []
        is_active = False
        for idl, line in enumerate(lines):
            res = fref.findall(line)
            res2 = frefb.findall(line)

            if len(res2) > 0:
                # print(frefb.match(line).groupdict(), line)
                fnotes.append(FootNote(line_id=idl, id=int(res2[0][0]), text=res2[0][1]))
                is_active = True
            elif len(res) > 0:
                is_active = False
                refs.append([idl, line])
            elif is_active:
                fnotes[-1].text += f" {line}"

        print(f"PAGE: {idp}")
        goodpairs = []
        for idf, (fnote1, fnote2) in enumerate(pairwise(fnotes)):

            if fnote1.id == fnote2.id - 1:
                if fnote1 not in goodpairs:
                    goodpairs.append(fnote1)
                if fnote2 not in goodpairs:
                    goodpairs.append(fnote2)
        for g in goodpairs:
            print(g)



            # Simple heuristic: Look for lines starting with numbers or special markers
            # if line.strip().startswith(tuple(map(str, range(1, 10)))):
            #     footnotes.append(line.strip())
    
    return footnotes

# # Example usage
# pdf_path = "output_footnotes.pdf"
# footnotes = extract_footnotes_with_pdfminer(pdf_path)

# # Print or save the footnotes
# for i, fn in enumerate(footnotes, start=1):
#     print(f"Footnote {i}: {fn}")

if __name__ == "__main__":
    res = Config.BASE_PATH().joinpath("docs/sample_reports")
    draft = Config.BASE_PATH().joinpath("docs/REPORTDRAFT.txt")
    print(res.exists())

    # CONVERT ALL DOCX TO PDFS.
    dxfiles = glob(join(res, "*.docx"))
    for ifile in dxfiles:
        ifile = Path(ifile)
        opath = ifile.parent.joinpath(f"{ifile.stem}.pdf")
        print(ifile, opath)
        if not opath.exists():
            pypandoc.convert_file(
                ifile, 'pdf', outputfile=opath, 
                extra_args=['--pdf-engine=lualatex',
                            '--variable', 'mainfont=DejaVu Serif'])
    pdffiles = glob(join(res, "*.pdf"))
    #print(pdffiles)
    #for f in pdffiles:
    #    res = extract_footnotes_with_pdfminer(f)
        #for r in res:
        #    print(r)
        # print(res)
    with open(draft, 'r') as ofile:
        lns = ofile.readlines()

    page_lines = []
    pages = []
    for ln in lns:
        mat = re.match(r"(?P<page>(^\d+))$", ln.strip())
        if mat:
            pitem = mat.groupdict()
            pitem['text'] = page_lines
            pages.append(pitem)
            page_lines = []
        else:
            page_lines.append(ln)
    for pnum, pg in enumerate(pages):
        fnotes = []
        print(f"PAGE: {pnum + 1}")
        fenabled = False
        fnlist = []
        prev_id = None
        for ln in reversed(pg['text']):
            
            mat = frefb.findall(ln)
            if len(mat) > 0:
                #or ff in range(len(fnlist)):
                if len(fnlist) > 0:
                    resl = "\n".join(fnlist) + mat[0][1]
                else:
                    resl = mat[0][1]

                new_id = int(mat[0][0])
                if prev_id is None:
                    prev_id = new_id

                fnn = FootNote(id=int(mat[0][0]), text=resl)
                fnotes.append(fnn)

        if len(fnotes) > 0:
            for ln in pg['text']:
                mat = fref.finditer(ln)
                for mm in mat:
                    fr = mm.groupdict()['footnote_ref']

                    for f in fnotes:
                        if f.id == int(fr):
                            f.body_ln = ln

                            break

        fnotes = [f for f in fnotes if f.body_ln is not None]
        for f in fnotes:
            print(f)


