
import pickle
from glob import glob

from os.path import join
from pathlib import Path
from typing import List, Optional

from fuzzywuzzy import fuzz
import pandas as pd
from pydantic import BaseModel, Field

from ddexsync.config import Config
from ddexsync.models.summary import SummaryOutput
from ddexsync.models.transcript_standalone import TranscriptPD
from ddexsync.models.constructors import DeponentPD


MEMOS = Config.BASE_PATH().joinpath("docs/memos")
PROVIDED_MAIN = Config.BASE_PATH().joinpath("provided_main")
PROVIDED_DEPOS = PROVIDED_MAIN.joinpath("provided_depositions")
gpt_files = PROVIDED_DEPOS.joinpath("gpt")
gpt_ts_files = gpt_files.joinpath("transcript")
gpt_sum_files = gpt_files.joinpath("summary")
docs_path = Path(Config.BASE_PATH()).joinpath("docs/memos")

transcripts = glob(join(gpt_ts_files, "*.pkl"))
summaries = glob(join(gpt_sum_files, "*.pkl"))

tsums = []
for t in transcripts:
    msum = [x for x in summaries if fuzz.partial_ratio(Path(t).stem, x) > 90][0]
    tsums.append([t, msum])
    print(t, msum)

deps_xlsx = MEMOS.joinpath("OrganizedDepos.xlsx")

deps = pd.read_excel(deps_xlsx, sheet_name="Deponents")
deps_liability = (
    deps[deps['Report Section'] == "Liability"].reset_index(drop=True)
)
print(deps_liability)
print(deps_liability['Num Pages'].sum())
# print(deps_liability.to_dict(orient='index'))

# Create a Report Class
# Generate a Report Object from Raw Text

# Provide the Report Object Context with DepoCaseContext

# Create a Report Additions Class
# Ask ChatGPT to add or modify certain sections to incorporate
# deposition testimony.
# Summary Schema


class ExhibitContext(BaseModel):
    """Exhibit Information."""

    id: str
    description: str = Field(
        ...,
        description="Brief description of the exhibit."
    )
    context: str = Field(
        ...,
        description=("Summary of how the exhibit is used in deposition, and "
                     "any context/significance to the case.")
    )


class DepoSummaryContext(BaseModel):
    summary: str = Field(
        ...,
        description="Summary of the chunk or subchunk.")
    line_ref: str = Field(
        ...,
        description="Referenced start_page:start_line - end_page:end_line"
    )
    exhibits: Optional[List[ExhibitContext]] = Field(
        default=None,
        description="Exhibits mentioned."
    )


class DepoTopicContext(BaseModel):
    topic: str = Field(..., description="topic")
    summaries: List[DepoSummaryContext]


class DepoCaseContext(BaseModel):
    deponent: DeponentPD
    topics: List[DepoTopicContext]


class DepoGroupContext(BaseModel):
    report_draft: str
    depositions: List[DepoCaseContext]


class ReportAdditions(BaseModel):
    pass


for transcript, summary in tsums:
    with open(summary, 'rb') as ofile:
        sum_obj = pickle.load(ofile)
        assert isinstance(sum_obj, SummaryOutput)
    with open(transcript, 'rb') as ofile:
        tobj = pickle.load(ofile)
        assert isinstance(tobj, TranscriptPD)

    dps = deps_liability['Deponent'].tolist()
    dp = sum_obj.deponent
    if dp.full_name not in dps:
        continue

    for exam in sum_obj.exams:
        for tpic in exam.topics:
            for sm in tpic.summaries:
                pass

    # print(sum_obj.exams)
