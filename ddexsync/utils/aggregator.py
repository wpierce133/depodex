
import pickle
from os.path import join
from pathlib import Path
from ddexsync.config import Config
from ddexsync.models.summary import SummaryOutput
from ddexsync.models.transcript_standalone import TranscriptPD
from ddexsync.models.case import CaseDataPD
from glob import glob
from pydantic import BaseModel, Field
from typing import List, Optional
from ddexsync.models.summary import ExamTopic
from ddexsync.models.constructors import AttorneyID, PartyPD, ExhibitPD
from ddexsync.models.text import TextLinePD, QADataPD, TextGroupPD
from ddexsync.models.tactics import Tactic
from fuzzywuzzy import fuzz
import pandas as pd

class QASumm(BaseModel):
    """Summaries consist of several questions."""
    questions: List[str] = Field(\
        default_factory=list)
    summary: str = Field(
        ...,
        description="Summary of QAs")
    tactics: List[Tactic] = Field(
        default_factory=list,
        description="Attorney Tactics")
    deponent: str = Field(
        ...,
        description="Deponent name.")
    deponent_party: Optional[str] = Field(
        None,
        description="Party deponent is associated with.")
    exhibits: List[ExhibitPD] = Field(
        default_factory=list,
        description="Exhibit details, if discussed.")


class TopicOverview(BaseModel):
    topic: str = Field(
        ...,
        description="A topic of the examination."
    )
    overview: str = Field(
        ...,
        description="Overview of the topic."
    )

class CaseFirm(BaseModel):
    """Data specific to a particular firm at case level."""
    firm_name: str
    firm_id: int
    address: str
    parties: List[PartyPD]
    attorneys: List[AttorneyID]
    questions: List[QASumm]
    topics: List[TopicOverview]

DOCS = Config.BASE_PATH().joinpath("docs/memos")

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


if len(transcripts) == 0:
    raise ValueError(f"No saved transcript files in path.")

# BUILD A CASE PROFILE FIRST FROM THE TRANSCRIPTS
cname = None
cdata = CaseDataPD()

for tscript in transcripts:
    with open(tscript, 'rb') as ofile:
        tobj = pickle.load(ofile)
        assert isinstance(tobj, TranscriptPD)
        if cname is None:
            cname = tobj.case_info.case.name
            
        dhash = tobj.intro.depo_hash
        cdata.update(tobj.intro.depo_hash, tobj.case_info)
        # cdata.add_depo(tobj.intro.depo_hash, tobj.case_info)

print("CDATA")
print(cdata.attorneys)
print(len(cdata.attorneys))

firms = {}
for firm in cdata.law_firms:
    print(f"{firm.firm_name}")
    firms[firm.firm_name] = {
        "firm": firm,
        "attorneys": [att for att in cdata.attorneys if att.law_firm_id == firm.firm_id],
        "clients": [cdata.parties.parties[pid] for pid in firm.party_ids]
        }
    
print("FIRM LIST")
for k, v in firms.items():
    
    print(k)
    print("  Clients")
    for cl in v["clients"]:
        assert isinstance(cl, PartyPD)
        print(f"    - {cl.name()}")

    print("  Attorneys:")
    for att in v["attorneys"]:
        assert isinstance(att, AttorneyID)
        print(f"    - {att.full_name}")

    # print(firm.firm_name, [cdata.parties.parties[idd] for idd in firm.party_ids])
#print([c.firm_name for c in cdata.law_firms])
# for depo in cdata.depos:
#     for att in depo.attorneys:
#         print(att)
from pydantic import computed_field
from ddexsync.models.constructors import DeponentPD, ExhibitFeature
from ddexsync.models.text import QAGroupPD
from itertools import groupby
from dataclasses import dataclass, field
import re


@dataclass
class ExhibitNum:
    num: int
    alpha: Optional[str] = None
    alias: str = field(default_factory=lambda x: "")

    EXHIBIT_NUM_RE = re.compile(r"[^0-9]*(?P<num_part>[0-9]+)(?P<letter_part>[a-zA-Z]*)")

    @classmethod
    def from_str(cls, val: str):
        res = cls.EXHIBIT_NUM_RE.match(val).groupdict()
        print(res)
        return cls(num=int(res['num_part']),
                   alpha=res['letter_part'],
                   alias=val)

    def __lt__(self, other: 'ExhibitNum'):
        if self.num < other.num:
            return True
        elif self.num == other.num:
            return self.alpha < other.alpha
    
    def __str__(self):
        st = str(self.num)
        if self.alpha:
            st += self.alpha
        return st


class ExhibitContext(BaseModel):
    context: str = Field(...)
    qas: QAGroupPD = Field(...)
    features: List[ExhibitFeature] = Field(default_factory=list)

    @computed_field(return_type=list)
    def qa_list(self):
        olist = []
        for qagrp in self.qas.qas:
            olist.append(qagrp.sorted_lines())
        return olist


class ExhibitData(BaseModel):
    id: ExhibitNum = Field(
        ...,
        description="Exhibit Number")
    description: str = Field(
        ...,
        description="Exhibit description")
    contexts: List[ExhibitContext] = Field(
        default_factory=list,
        description="List of contexts.")

from itertools import pairwise

class ExhibitListing(BaseModel):
    qas: QAGroupPD = Field(
        ..., description="qa lines")
    exhibits: List[ExhibitPD] = Field(
        default_factory=list, description="Exhibit list")

    def get_qas(self, qa_nums: List[int]):

        dgroup = QAGroupPD(qas=[],
                           summary_chunk_id=0)
        if max(qa_nums) >= max([x.qaid for x in self.qas.qas]):
            print("EXCEEDS", qa_nums, max([x.qaid for x in self.qas.qas]))
            
            for qan in qa_nums:
                for qa_it1, qa_it2 in pairwise(self.qas.qas):
                    lns1 = qa_it1.sorted_lines()
                    lns2 = qa_it2.sorted_lines()
                    mn = min(lns1.lines, key=lambda x: x.id).id
                    mx = min(lns2.lines, key=lambda x: x.id).id
                    #print(mn, mx, qan)
                    if mn <= qan < mx:
                        #print("APPENDING")
                        dgroup.qas.append(qa_it1)

        else:
            for qan in qa_nums:
                found = False
                for qa in self.qas.qas:
                    if qan == qa.qaid:
                        dgroup.qas.append(qa)
                        found = True
                        break
                if not found:
                    raise ValueError(f"QAN {qan} not found")

   
        if len(dgroup.qas) == 0:
            raise ValueError(qan, max([x.qaid for x in self.qas.qas]))
        return dgroup
        #return QAGroupPD(lines=[self.qas.qas[qan] for qan in qa_nums])

    def aggregate(self):
        exhibit_list = []

        if len(self.exhibits) == 0:
            return exhibit_list

        grps = groupby(
            sorted(self.exhibits, key=lambda x: ExhibitNum.from_str(x.id)),
            key=lambda x: str(ExhibitNum.from_str(x.id)))
        
        for _, grp in grps:
            grp = list(grp)
            ctx_list = []
            for it in grp:
                ctx = ExhibitContext(
                    context=it.context,
                    qas=self.get_qas(it.qaids),
                    features=it.features)
                ctx_list.append(ctx)
            
            edata = ExhibitData(
                id=ExhibitNum.from_str(grp[0].id),
                description=grp[0].description,
                contexts=ctx_list)
            exhibit_list.append(edata)
        return exhibit_list

class DepoExhibits(BaseModel):

    deponent: DeponentPD = Field(
        ..., description="deponent")
    exhibits: List[ExhibitData] = Field(
        default_factory=list
    )


sums = []
all_exhibits = []
deponent_fields = ["Deponent", "Depo Date", "Tag", "Overview", "Party", "Association", "Num Pages"]
exhibit_fields = ["Deponent", "Depo Date", "Exhibit ID", "Exhibit Alias", "Exhibit Description", "Exhibit Context", "Exhibit Features", "Line Reference", "Transcript Text"]
exhibit_items = []
deponent_items = []
count = 0

for transcript, summary in tsums:
    with open(summary, 'rb') as ofile:
        sum_obj = pickle.load(ofile)
        assert isinstance(sum_obj, SummaryOutput)
    with open(transcript, 'rb') as ofile:
        tobj = pickle.load(ofile)
        assert isinstance(tobj, TranscriptPD)

    
    elist = ExhibitListing(qas=tobj.qas)
    dexh = DepoExhibits(deponent=sum_obj.deponent)
    dp = sum_obj.deponent

    mx_page = max([max(qa.sorted_lines().lines).page for qa in tobj.qas.qas])
    deponent_items.append([dp.full_name, dp.depo_date, dp.deponent_tag, dp.deponent_overview, dp.deponent_party, dp.deponent_association, mx_page])
    #elist = ExhibitListing(qas=)
    for exam in sum_obj.exams:
        print(exam.attorney, exam.line_ref)
        for topic in exam.topics:
            for summ in topic.summaries:
                elist.exhibits.extend(summ.exhibits)
    
    agg = elist.aggregate()
    dexh.exhibits.extend(elist.aggregate())

    for exh in dexh.exhibits:
        print(f"{exh.id}: {exh.description}")
        for ctx in exh.contexts:
            refs = ",".join([x.line_ref for x in ctx.qa_list])
            txts = "\n-----------------------------------\n".join([str(x) for x in ctx.qa_list])
            features = "\n-----------------------------------\n".join([x.description for x in ctx.features])
            listing = [sum_obj.deponent.full_name, sum_obj.deponent.depo_date, exh.id.num, exh.id.alias, exh.description, ctx.context, features, refs, txts]
            exhibit_items.append(listing)
            # print(listing)
        # print(exh.description)
        #print()
    #dexh.model_dump()

df_exhibits = pd.DataFrame(exhibit_items, columns=exhibit_fields)
df_deponent = pd.DataFrame(deponent_items, columns=deponent_fields)
df_deponent = df_deponent.sort_values(by=["Depo Date", "Deponent"]).reset_index(drop=True)
fp = DOCS.joinpath("exhibit_listing.xlsx")

with pd.ExcelWriter(fp, engine="openpyxl") as writer:
    df_deponent.to_excel(writer, sheet_name="Deponents", index=False)
    df_exhibits.to_excel(writer, sheet_name="Exhibits", index=False)
    
print(df_exhibits)
