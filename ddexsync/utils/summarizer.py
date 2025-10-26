# Standalone summarizer tool
# Copy the provided depositions to a local directory.
# This script will organize the depositions and pick out
# unique depositions based on user preference `USE_CONDENSED`.
# Point to the deposition folder, and this script will.

import asyncio
import os
import pickle
import re
from collections import defaultdict
from glob import glob
from os.path import basename
from pathlib import Path

from ddexsync.config import Config
from ddexsync.models.summary import SummaryOutput
from ddexsync.models.transcript_standalone import TranscriptPD
from ddexsync.utils.cge_project import Task, TimeLogger, Timing
from ddexsync.utils.utils import remove_empty_dirs, unzip_and_delete
from docxtpl import DocxTemplate
from fuzzywuzzy import fuzz


PROVIDED_MAIN = Config.BASE_PATH().joinpath("provided_main")
PROVIDED_DEPOS = PROVIDED_MAIN.joinpath("provided_depositions")
pdf_files = PROVIDED_DEPOS.joinpath("pdf")

# Set to True to use GPT
USE_GPT=True

if Config.ORGANIZE_FILES:
    print(PROVIDED_MAIN)
    if not PROVIDED_MAIN.exists():
        print("Creating provided_main and provided_depos folder.")
        print("Grouping all pdf files from base directory.")
        move_files = list(Config.BASE_PATH().glob("*.pdf"))
        if len(move_files) == 0:
            raise ValueError("No pdfs exist in the directory.")
        PROVIDED_MAIN.mkdir(parents=True)
        PROVIDED_DEPOS.mkdir(parents=True)
        pdf_files.mkdir(parents=True, exist_ok=True)
        for fp in move_files:
            new_path = pdf_files.joinpath(basename(fp))
            print(f"Moving {fp} to {new_path}")
            fp.rename(new_path)

TLOG = TimeLogger()
EXHIBIT_NAME_RE = re.compile(r"(?i)EX.{,6}$|EXBT|EXHIBIT")

# Create a 'pdf' directory to store pdf files if not exists
PROVIDED_DOCS = PROVIDED_MAIN.joinpath("provided_documents")
NEW_DOCS = PROVIDED_MAIN.joinpath("new_docs")

exhibits = PROVIDED_DEPOS.joinpath("exhibit_temp")

ptx_files = PROVIDED_DEPOS.joinpath("ptx")
txt_files = PROVIDED_DEPOS.joinpath("txt")
gpt_files = PROVIDED_DEPOS.joinpath("gpt")
img_files = PROVIDED_DEPOS.joinpath("img")
gpt_ts_files = gpt_files.joinpath("transcript")
gpt_sum_files = gpt_files.joinpath("summary")

duplicate_pdfs = PROVIDED_DEPOS.joinpath("duplicate_pdf")
docs_path = Path(Config.BASE_PATH()).joinpath("docs/memos")

PROVIDED_DEPOS.mkdir(parents=True, exist_ok=True)
PROVIDED_DOCS.mkdir(parents=True, exist_ok=True)
pdf_files.mkdir(parents=True, exist_ok=True)
gpt_files.mkdir(parents=True, exist_ok=True)
gpt_ts_files.mkdir(parents=True, exist_ok=True)
gpt_sum_files.mkdir(parents=True, exist_ok=True)
exhibits.mkdir(parents=True, exist_ok=True)
ptx_files.mkdir(parents=True, exist_ok=True)
txt_files.mkdir(parents=True, exist_ok=True)
docs_path.mkdir(parents=True, exist_ok=True)
duplicate_pdfs.mkdir(parents=True, exist_ok=True)
img_files.mkdir(parents=True, exist_ok=True)

# non_depo_path.mkdir(parents=True, exist_ok=True)
# non_pdfs_path.mkdir(parents=True, exist_ok=True)

# Glob all .zip files in BASE_PATH and recursively unzip_and_delete.
# After all .zip files are extracted, glob all pdf files recursively under
# the base path.
print("Globbing all .zip files...")
while True:
    zip_files = glob(os.path.join(Config.BASE_PATH(), '**', '*.zip'),
                     recursive=True)
    if len(zip_files) == 0:
        print("Finished unzipping .zip files.")
        break
    for zip_file in zip_files:
        # Move entire zip file to the exhibits folder in provided docs
        if len(EXHIBIT_NAME_RE.findall(Path(zip_file).stem)) > 0:
            zp = Path(zip_file)
            if zp.parent != exhibits:
                zp.rename(exhibits.joinpath(basename(zp)))
                TLOG.tasks.append(Task.create(Timing.file_move))

        extract_dir = os.path.dirname(zip_file)
        unzip_and_delete(zip_file, extract_dir)
        TLOG.tasks.append(Task.create(Timing.extract_zip))


# After all .zip files are extracted, glob all pdf files recursively
# under the base path.
pdfs = [f for f in glob(os.path.join(PROVIDED_MAIN, '**', '*.pdf'),
                        recursive=True)]

ptxs = [f for f in glob(os.path.join(PROVIDED_MAIN, '**', '*.ptx'),
                        recursive=True) if "ptx" not in Path(f).stem]
txts = [f for f in glob(os.path.join(PROVIDED_MAIN, '**', '*.txt'),
                        recursive=True) if "txt" not in Path(f).stem]
all_files = [f for f in glob(os.path.join(PROVIDED_MAIN, '**', '*'),
                             recursive=True)]
img_exts = [".jpg", '.jpeg', '.png']
imgs = [f for f in all_files if Path(f).suffix.lower() in img_exts]

# all_files = [f for f in glob(os.path.join(BASE_PATH, '**', '*'),
#                              recursive=True) if "non_pdf" not in f]

# Move all .ptx and .txt files to corresponding depositions folders
for ptx_path in ptxs:
    ptxp = Path(ptx_path)
    if ptxp.parent != ptx_files:
        ptxp.rename(ptx_files.joinpath(basename(ptxp)))
        TLOG.tasks.append(Task.create(Timing.file_move))

for txt_path in txts:
    txtp = Path(txt_path)
    if txtp.parent != txt_files:
        txtp.rename(txt_files.joinpath(basename(txtp)))
        TLOG.tasks.append(Task.create(Timing.file_move))

# Organize PDFs - Move exhibits, and locate unique transcripts.
if Config.ORGANIZE_FILES:
    intros = defaultdict(list)
    is_single = True

    for f in imgs:
        if len(EXHIBIT_NAME_RE.findall(Path(f).stem)) > 0:
            f = Path(f)
            if f.parent != exhibits:
                f.rename(exhibits.joinpath(basename(f)))
                TLOG.tasks.append(Timing.file_move)
                continue
    for f in pdfs:
        if len(EXHIBIT_NAME_RE.findall(Path(f).stem)) > 0:
            f = Path(f)
            if f.parent != exhibits:
                f.rename(exhibits.joinpath(basename(f)))
                TLOG.tasks.append(Timing.file_move)
                continue

        f = Path(f)
        # First test if the .pdf has an depo intro, if so, we will move it.

        intro_text, is_single = asyncio.run(
            TranscriptPD.parse_file(f,
                                    no_requests=False,
                                    return_intro=True))

        if intro_text is not None:
            if f.parent != pdf_files:
                new_path = f.rename(pdf_files.joinpath(basename(f)))
                TLOG.tasks.append(Task.create(Timing.file_move))
                f = new_path
        elif f.parent == pdf_files:
            new_path = f.rename(PROVIDED_DOCS.joinpath(basename(f)))
            continue

        is_duplicate = False
        for existing_intro, files in intros.items():
            if fuzz.partial_ratio(str(intro_text), existing_intro) > 99:
                files.append((f, is_single))
                is_duplicate = True
                print("IS A DUPLICATE!")
                break
        if not is_duplicate:
            intros[str(intro_text)] = [(f, is_single)]

    # For duplicate item, keep the first full or condensed
    # (based on USE_CONDENSED)
    dup = 0
    to_discard = []
    keepers = []
    for h, v in intros.items():
        if len(v) > 1:
            keepers = [f[0] for f in v if f[1] != Config.USE_CONDENSED]
            if len(keepers) == 0:
                keeper = v[0][0]
                to_discard = v[1:]
            else:
                keeper = keepers[0]
                to_discard = [f[0] for f in v if f[0] != keeper]
        else:
            keeper = v[0][0]

        print(f"UNIQUE DEPO: {keeper}")
        for rem_it in to_discard:
            if Path(rem_it).exists():
                move_path = duplicate_pdfs.joinpath(basename(rem_it))
                new_dup_path = Path(rem_it).rename(move_path)
                TLOG.tasks.append(Task.create(Timing.file_move))
                print(f"Moving duplicate depo to {new_dup_path}")

            #    print(f"{iv}. {basename(vf[0])} {vf[1]}")
    print(f"NUMBER OF UNIQUE: {len(intros)}")
    print(f"NUMBER OF DUPLICATES: {dup}")


keepers = glob(os.path.join(pdf_files, '**', '*.pdf'), recursive=True)
keepers2 = glob(os.path.join(pdf_files, '**', '*.PDF'), recursive=True)
keepers.extend(keepers2)
print(keepers)
template_path = Config.TEMPLATE_PATH

if not template_path.exists():
    raise FileNotFoundError("docx-template not found!")

print(keepers)


async def parse_depo(ipath, opath):
    if isinstance(ipath, str):
        ipath = Path(ipath)
    if isinstance(opath, str):
        opath = Path(opath)
    if not opath.exists():
        tpd = await TranscriptPD.parse_file(ipath, opath)
    else:
        tpd = await TranscriptPD.load_pickle(opath)
    return tpd


for input_path in keepers:
    ipath = Path(input_path)
    opath = gpt_ts_files.joinpath(f"{ipath.stem}.pkl")
    osum = gpt_sum_files.joinpath(f"{ipath.stem}_summary.pkl")
    print(ipath)
    print(opath)

    if opath.exists() and osum.exists():
        print(f"Transcript and Summary Pickle Exist, loading Summary {osum}")
        with open(osum, 'rb') as ofile:
            summary = pickle.load(ofile)

        print(summary)
        if not isinstance(summary, SummaryOutput):
            tpd = asyncio.run(TranscriptPD.load_pickle(opath))
            summary = SummaryOutput.create_summary_output(tpd)
        name_stem = summary.deponent.depo_alias()
        docx_path = docs_path.joinpath(f"{name_stem}.docx")

        if docx_path.exists() and not Config.OVERWRITE_DOC:
            print(f"SKIPPING {docx_path} {docx_path.exists()} "
                  f"{Config.OVERWRITE_DOC}"
                  )
            continue

    print(f"opath exists: {opath.exists()}")
    print(f"Config.OVERWRITE_GPT: {Config.OVERWRITE_GPT}")
    print(f"USE_GPT: {USE_GPT}")

    if not opath.exists() or Config.OVERWRITE_GPT:
        tpd = asyncio.run(TranscriptPD.parse_file(ipath, opath))
    else:
        tpd = asyncio.run(TranscriptPD.load_pickle(opath))

    print(f"Transcript loaded from {opath}...")

    print("\n==== EXAM RANGES (qaid_start, qaid_end) ====")
    for ex in tpd.exams:
        print(f"{ex.attorney_name}: {ex.qaid_start} to {ex.qaid_end}")


    # Extract template if the summary file does not exist
    if not osum.exists() or Config.OVERWRITE_SUM:
        print(tpd)
        print(f"TYPE tpd: {type(tpd)}")

        assert isinstance(tpd, TranscriptPD)
        drop_list = []

        # This process organizes and consolidates parallel request
        # reponses from ChatGPT into a summary-friendly format, that
        # can be referenced by the Python docx template.
        summary = SummaryOutput.create_summary_output(tpd)

        with open(osum, 'wb') as ofile:
            pickle.dump(summary, ofile)

    else:
        with open(osum, 'rb') as ofile:
            summary = pickle.load(ofile)
    summary_model = summary.model_dump()

    print("Loaded summary model...")

    atts = summary.attorneys
    for att in atts:
        for client in att.client_representation:
            print(att, client.party_and_name)

    for exam in summary.exams:
        print(f"Examination by {exam.attorney.formal_name }")

    name_stem = summary.deponent.depo_alias()
    docx_path = docs_path.joinpath(f"{name_stem}.docx")

    for exam in summary.exams:
        for topic in exam.topics:
            print("*" * 80)
            print(topic.topic)
            print("*" * 80)
            for summary in topic.summaries:
                print(summary.line_ref, summary.summary)

    if not docx_path.exists() or Config.OVERWRITE_DOC:
        print(template_path)
        doc = DocxTemplate(template_path)

        print(f"Saved to {docx_path}")
        doc.render({"output": summary_model,
                    "header_data": Config.header_data()})
        doc.save(docx_path)
        # TLOG.save()

# Remove files in provided depos.
remove_empty_dirs(PROVIDED_DEPOS)
