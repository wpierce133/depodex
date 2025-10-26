
from pathlib import Path

import asyncio
import os
import pickle
import re
from collections import defaultdict
from typing import List

from ddexsync.config import Config

from ddexsync.models.transcript_standalone import (
    TranscriptPD, SummaryItemPD, ExamRangePD, TopicDetailPD)
from ddexsync.utils.cge_project import TimeLogger


PROVIDED_MAIN = Config.BASE_PATH().joinpath("provided_main")
print(PROVIDED_MAIN)

assert PROVIDED_MAIN.exists()  # Provided main is where we recursively search
TLOG = TimeLogger()
EXHIBIT_NAME_RE = re.compile(r"(?i)EX.{,6}$|EXBT|EXHIBIT")

# Create a 'pdf' directory to store pdf files if not exists
PROVIDED_DEPOS = PROVIDED_MAIN.joinpath("provided_depositions")
PROVIDED_DOCS = PROVIDED_MAIN.joinpath("provided_documents")
NEW_DOCS = PROVIDED_MAIN.joinpath("new_docs")

exhibits = PROVIDED_DEPOS.joinpath("exhibit_temp")
pdf_files = PROVIDED_DEPOS.joinpath("pdf")
ptx_files = PROVIDED_DEPOS.joinpath("ptx")
txt_files = PROVIDED_DEPOS.joinpath("txt")
gpt_files = PROVIDED_DEPOS.joinpath("gpt")
gpt_ts_files = gpt_files.joinpath("transcript")
gpt_sum_files = gpt_files.joinpath("summary")

osum_path = gpt_sum_files.joinpath("Vasami, Ralph 9-19-24 _cond_N_summary.pkl")
test_path = "/mnt/chromeos/GoogleDrive/MyDrive/CGE/23-1381-Fellmeth/provided_main/provided_depositions/gpt/transcript/James Shoup-CT.pkl"

test_pdf = "/mnt/chromeos/GoogleDrive/MyDrive/CGE/24-1507-Langsam/provided_main/provided_depositions/pdf/Tom Foley/tf111523-CT.pdf"
res = asyncio.run(TranscriptPD.parse_file(test_pdf, test_path, no_requests=True))
print(res)
exit()
with open(test_path, "rb") as ofile:
    tscript = pickle.load(ofile)
assert isinstance(tscript, TranscriptPD)

tpic_iter = iter(sorted(tscript.topics, key=lambda x: x.start_qaid))
cur_tpic = next(tpic_iter)
all_summaries = []

sorted_topics = sorted(tscript.topics,
                       key=lambda x: x.start_qaid)


def get_topic(summ: SummaryItemPD, topics: List[TopicDetailPD]):
    """Assign topic for a summary item."""
    all_topics = sorted(topics, key=lambda x: x.start_qaid)
    for idt, tpic in enumerate(all_topics):
        if summ.start_qaid < tpic.start_qaid:
            if idt < len(all_topics):
                return all_topics[idt - 1]

    return topics[-1]


def get_exam(summ: SummaryItemPD, exams: List[ExamRangePD]):
    # print(f"Getting exam for {summ.start_qaid}-{summ.end_qaid}")
    exams = sorted(exams, key=lambda x: x.qaid_start)
    for idex, ex in enumerate(exams):
        ex.exam_seq = idex
        if summ.start_qaid >= ex.qaid_start and summ.start_qaid <= ex.qaid_end:
            return ex
        if summ.start_qaid < ex.qaid_start:
            return exams[idex - 1]
    print(f"No exam detected for:{summ.start_qaid}-{summ.end_qaid}")
    return exams[-1]


all_summaries = []
for summ in sorted(tscript.summaries, key=lambda x: x.start_qaid):
    for s in summ.summaries:
        all_summaries.append(s)

sorted_summaries = sorted(all_summaries, key=lambda x: x.start_qaid)
removed_dups = []
sumset = set()


for idsumm, summ in enumerate(sorted_summaries):
    if summ.start_qaid in sumset or summ.end_qaid in sumset:
        continue
    if summ.start_qaid == summ.end_qaid:
        continue

    sumset.add(summ.start_qaid)
    sumset.add(summ.end_qaid)
    removed_dups.append(summ)

removed_dup2 = []
for idsum, summ in enumerate(removed_dups):
    if idsum < len(removed_dups) - 1 and summ.end_qaid > removed_dups[idsum + 1].start_qaid:
        summ.end_qaid = removed_dups[idsum + 1].start_qaid - 1
    lines = tscript.get_line_range(summ.start_qaid, summ.end_qaid)

    print(f"Adding summary: {summ.start_qaid}-{summ.end_qaid} ({lines.line_ref})")
    removed_dup2.append(summ)

last_qaid = None

exam_dict = defaultdict(list)
for s in removed_dup2:
    exam = get_exam(s, tscript.exams)
    exam_dict[exam.exam_seq].append(s)
    print(f"Exam {exam.attorney_name}, summ: {s.start_qaid}-{s.end_qaid}")

exams = []
exam_topics = defaultdict(list)
for k, v in exam_dict.items():
    exams = sorted(tscript.exams, key=lambda x: x.qaid_start)
    exam = exams[k]
    print(f"Exam By: {exam.attorney_name}")
    for s in v:
        tpic = get_topic(s, sorted_topics)
        tpic_id = (tpic.start_qaid, tpic.end_qaid)
        exam_topics[tpic_id].append(s)
    exams.append(exam_topics)

for ide, exam in enumerate(exams):

    exam = tscript.exams[k]
    print(f"-" * 80)
    print(f"Exam by: {exam.attorney_id}")
    print(f"-" * 80)
    for tpic, tpic_summs in exam_topics.items():
        for t in sorted_topics:
            if (t.start_qaid, t.end_qaid) == tpic:
                print(f"  **Topic: {t.topic}**")
                for s in tpic_summs:

                    lnrange = tscript.get_line_range(s.start_qaid, s.end_qaid)
                    print(f"  {lnrange.line_ref} ({s.start_qaid}-{s.end_qaid}): {s.summary}")
exit()
summaries = iter(sorted(all_summaries))
#exams = iter(tscript.exams)
summ = None

for exam in tscript.exams:

    print(f"EXAM BY: {exam.attorney_name}")
    print(f"QAID START: {exam.qaid_start}")
    exam_sums = []
    if summ is not None:
        assert isinstance(summ, SummaryItemPD)
        transcript_text = tscript.get_line_range(summ.start_qaid,
                                                 summ.end_qaid)
        #print(len(transcript_text))
        tref = transcript_text.line_ref
        print(f"Summary: {tref}")
        exam_sums.append(summ)
    while True:
        summ = next(summaries)
        assert isinstance(summ, SummaryItemPD)
        print(summ.start_qaid, summ.end_qaid)
        if summ.start_qaid >= exam.qaid_start > summ.end_qaid:
            exam_sums.append(summ)
            transcript_text = tscript.get_line_range(summ.start_qaid,
                                                     summ.end_qaid)
            tref = transcript_text.line_ref
            print(f"Summary: {tref}")
            summ = None
        else:
            break
exit()
for summ in tscript.summaries:
    for s in summ.summaries:

        transcript_text=tscript.get_line_range(s.start_qaid,
                                            s.end_qaid),
        print(s.start_qaid, s.end_qaid, transcript_text[-1].line_ref)