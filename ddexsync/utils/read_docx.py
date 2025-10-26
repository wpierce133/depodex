from docx import Document
from collections import deque
import re
from pydantic import BaseModel, Field
from typing import Optional, List

frefb = re.compile(r'^(?P<fnote>\d+)(?P<fnote_txt>[A-Za-z]?\.?\s*(.*))', re.MULTILINE)
fref = re.compile(r"^(?P<txt>.*)(?<=\.|\"|\')(?:\s*)(?P<footnote_ref>[0-9]+)\b")

def parse_document(doc_path):
    document = Document(doc_path)
    headers = []
    current_stack = deque()

    for para in document.paragraphs:
        style = para.style.name
        if style.startswith('Heading'):
            level = int(style.split(' ')[1])
            header = {
                'id': len(headers) + 1,  # Assigning a simple incremental ID
                f'header_{level}': para.text.strip(),
                'subheaders': [],
                'paras': []
            }

            # Adjust the current stack based on header level
            while current_stack and current_stack[-1]['level'] >= level:
                current_stack.pop()

            if current_stack:
                parent = current_stack[-1]['header']
                parent['subheaders'].append(header)
            else:
                headers.append(header)

            current_stack.append({'level': level, 'header': header})
        else:
            # It's a regular paragraph; associate it with the current header
            if current_stack:
                current_header = current_stack[-1]['header']

                sentence = {
                    'para': len(current_header['paras']) // 1,  # Assuming each para is a sentence
                    'text': para.text.strip(),
                    'footnotes': []  # Placeholder, implement footnote extraction if needed
                }
                current_header['paras'].append(sentence)
            else:
                # Paragraphs before any header can be handled here if necessary
                pass

    return headers


class FootNote(BaseModel):
    id: int = Field(...)
    text: str = Field(...)
    body_ln: Optional[str] = Field(None)


class ReportParagraph(BaseModel):
    para: int = Field(
        ...,
        description="Paragraph id, starting from index 0.")
    text: str = Field(
        ...,
        description="Sentence text")
    footnotes: List[FootNote] = Field(
        default_factory=list,
        decsription="Reference text for footnote") 


class ReportHeader2(BaseModel):
    id: int = Field(
        ..., description="Header level 2 id.")
    header_2: str = Field(
        ..., description="Header level 2 title.")
    paras: List[ReportParagraph] = Field(
        default_factory=list,
        description="List of report text group.")


class ReportHeader1(BaseModel):
    id: int = Field(..., description="Header level 1 id.")
    header_1: str = Field(..., description="Header level 1 title.")
    subheaders: List[ReportHeader2] = Field(default_factory=list)
    paras: List[ReportParagraph] = Field(default_factory=list)


class ReportDraft(BaseModel):
    headers: List[ReportHeader1]


class ReportMod(BaseModel):
    header_1: str = Field(
        ...,
        description="Header 1 id for change.")
    header_2: str = Field(
        ...,
        description="Header 2 id for change.")
    modification: ReportParagraph = Field(
        ...,
        description="")
    value_added: str = Field(
        ...,
        description="Describe the value added with proposed change to strengthen the report.")


if __name__ == "__main__":
    from ddexsync.config import Config
    from os.path import join
    from glob import glob
    import pypandoc
    from pathlib import Path
    from fuzzywuzzy import fuzz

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

    doc_path = Config.BASE_PATH().joinpath("docs/sample_reports/23-1376 Corrigan Report DRAFT.docx")
    headers = parse_document(doc_path)

    rh = ReportDraft(headers=[ReportHeader1(**h) for h in headers])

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

        for h in rh.headers:
            for txt in h.paras:
                for f in fnotes:
                    if fuzz.partial_ratio(f.body_ln.strip(), txt.text) > 90:
                        txt.footnotes.append(f)
                        # print(txt)
    print([r.header_1 for r in rh.headers])
    for h in rh.headers:
        print(h.header_1)
        for h2 in h.subheaders:
            print(f"  - {h2.header_2}")


    # import json
    # with open('output_model.json', 'w', encoding='utf-8') as f:
    #     json.dump(model, f, ensure_ascii=False, indent=2)
