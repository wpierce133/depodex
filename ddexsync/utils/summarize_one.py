# QUICK SUMMARIZATION

import asyncio
import os

from dataclasses import dataclass
from pathlib import Path
import traceback
from docxtpl import DocxTemplate
from os.path import basename
from typing import List, Union
from shutil import copy2
import pickle
from ddexsync.config import Config
from ddexsync.models.transcript_standalone import TranscriptPD
from ddexsync.models.summary import SummaryOutput

from datetime import datetime
from zoneinfo import ZoneInfo
from ddexsync.config import logger
from uuid import uuid4
import json
import csv
from ddexsync.utils.utils import PathLike

fn = r"111424BH_Full Size.pdf"


if not Config.TEMPLATE_PATH.exists():
    raise FileNotFoundError("docx-template not found!")

header = Config.header_data()

HEADER_OVERRIDE = {
            "primary_author": "Ben T. Railsback, M.S., P.E.",
            "secondary_author": "William H. Pierce, P.E., DFE",
            "job_id": "Corrigan"
        }

ENABLE_OVERRIDE = True
if ENABLE_OVERRIDE:
    header = HEADER_OVERRIDE

CGE_PATH = Config.WORKING_DIR
ONE_DEPO = CGE_PATH.joinpath("one_depos")

OUT_DOCS = ONE_DEPO.joinpath("docs")
COMPLETED_PATH = ONE_DEPO.joinpath("completed")
ERROR_DIR = ONE_DEPO.joinpath("error")
LOG_DIR = ONE_DEPO.joinpath("log")

DATA_PATH = OUT_DOCS.joinpath("transcripts")
MEMO_PATH = OUT_DOCS.joinpath("memos")

OUT_DOCS.mkdir(parents=True, exist_ok=True)
COMPLETED_PATH.mkdir(parents=True, exist_ok=True)
DATA_PATH.mkdir(parents=True, exist_ok=True)
MEMO_PATH.mkdir(parents=True, exist_ok=True)
ERROR_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

lpath = LOG_DIR.joinpath(f"{str(uuid4())}.jsonl")

good_path = LOG_DIR.joinpath(f"{str(uuid4())}.csv")
summarized_log_csv = LOG_DIR.joinpath(f"{good_path.stem}.csv")
lpath.touch()
good_path.touch()

houston_timezone = ZoneInfo("America/Chicago")

# I am about to do a bulk test run on many depositions and want
# to log all failures.


def write_summary_row(file_path: PathLike,
                      depo_path: PathLike,
                      errid=None,
                      err_msg=None,
                      prompt_tokens: int = 0,
                      completion_tokens: int = 0,
                      request_count: int = 0,
                      response_count: int = 0):
    """
    Write a summary row to a CSV file.

    Args:
        file_path (str): Path to the output file.
        depo_path (str): Deposition file path.
        errid (str, optional): Error ID. Defaults to None.
        err_msg (Exception, optional): Error message or exception.
            Defaults to None.
        houston_timezone (timezone, optional): Timezone object for timestamp.
            Defaults to None.
    """
    with open(file_path, 'a', newline='', encoding='utf-8') as ofile:
        writer = csv.writer(ofile)
        writer.writerow([
            str(basename(depo_path)),  # Path basename
            errid if errid else "",    # Error ID or empty string
            datetime.now(houston_timezone).strftime('%m/%d/%Y %H:%M:%S'),
            type(err_msg).__name__ if err_msg else "",
            str(err_msg) if err_msg else "",  # Error message or empty string
            prompt_tokens,
            completion_tokens,
            request_count,
            response_count
        ])


@dataclass
class SuccessTrack:
    success_cnt = 0
    failure_cnt = 0
    input_tokens = 0
    output_tokens = 0
    response_count = 0


async def run_file(fn: Union[str, Path],
                   overwrite: bool = False,
                   no_request: bool = False,
                   tracker_suc: SuccessTrack = None):
    """Run single file from the quick_summary directory."""

    if isinstance(fn, str):
        depo_path = Path(fn)
    else:
        depo_path = fn

    # If absolute - we will copy file at end instead of move it.
    is_abs = depo_path.is_absolute()
    print(f"ABS: {is_abs}")

    # Try to locate the file if relative
    if not is_abs:
        depo_path = ONE_DEPO.joinpath(fn)
        if not depo_path.exists():
            depo_path = Path.cwd().joinpath(fn)

    finished_path = COMPLETED_PATH.joinpath(basename(depo_path))
    print(f"DEPO PATH: {depo_path}")
    print(f"DEPO COMPLETE PATH: {finished_path}")

    if not finished_path.exists() and not depo_path.exists():
        print("NOT FOUND")
        raise FileNotFoundError(f"Could not find input pdf: {depo_path}")
    if finished_path.exists() and not overwrite:
        print(f"{depo_path.name} already summarized! Skipping.")
        # return

    # Where the pickled transcript data will be stored
    opath = DATA_PATH.joinpath(f"{depo_path.stem}.pkl")

    errid = "SUCCESS"
    err_msg = None
    tracker = None

    prompt_tokens = 0
    completion_tokens = 0
    job_responses = 0
    job_requests = 0
    print(f"OPATH EXISTS: {opath.exists()}")

    if not opath.exists():
        try:
            tpd = await TranscriptPD.parse_file(depo_path, opath, no_request)
            if not no_request and isinstance(tpd, TranscriptPD):
                tracker = tpd._ts
                gpt_meta = [m.model_dump() for m in tpd.gpt_log]

                err_msg = str(tpd._ts.errors)
                try:
                    job_responses = len([g for g in gpt_meta
                                         if 'completion_tokens' in g])
                    input_tokens = sum(int(g.get('completion_tokens', 0))
                                       for g in gpt_meta)
                    output_tokens = sum(int(g.get('prompt_tokens', 0))
                                        for g in gpt_meta)
                except Exception:
                    print(traceback.print_exc())
                    print(gpt_meta)

                tracker_suc.output_tokens += output_tokens
                tracker_suc.response_count += job_requests

                tracker_suc.input_tokens += input_tokens
                tracker_suc.response_count += job_responses

                tracker_suc.success_cnt += 1
                logger.info(f"{basename(depo_path)} summarized successfully.")
            if no_request:
                tracker = tpd[0]
                err_msg = tpd[1]
                if not err_msg:
                    tracker_suc.success_cnt += 1
                    logger.info(f"{basename(depo_path)} loaded successfully.")
                else:
                    errid = "FAILURE"
                    tracker_suc.failure_cnt += 1
        except Exception as e:
            logger.error(traceback.print_exc())
            # raise e
            tpd = [None, e]
            errid = "FAILURE"
            tracker_suc.failure_cnt += 1
            err_msg = e

        print("-" * 100)
        print(f"filename: {basename(depo_path)}")
        print(f"Success: {tracker_suc.success_cnt}")
        print(f"Failure: {tracker_suc.failure_cnt}")
        print(f"Input Tokens: {tracker_suc.input_tokens}")
        print(f"Output Tokens: {tracker_suc.output_tokens}")
        print(f"Total Responses: {tracker_suc.response_count}")
        print("-" * 100)

        write_summary_row(file_path=good_path,
                          depo_path=depo_path,
                          errid=errid,
                          err_msg=err_msg,
                          prompt_tokens=prompt_tokens,
                          completion_tokens=completion_tokens,
                          request_count=job_requests,
                          response_count=job_responses)

        if no_request:
            if err_msg:
                print(f"ERROR: {type(err_msg).__name__}: {str(err_msg)}")
                print(tracker)
                if tracker:
                    print(tracker.model_dump_json(indent=3))

                if type(err_msg).__name__ == "PDFSyntaxError":
                    return
                err_dir = ERROR_DIR.joinpath(
                    type(err_msg).__name__.replace('.', '_'))
                err_dir.mkdir(parents=True, exist_ok=True)
                err_path = err_dir.joinpath(basename(depo_path))
                if not err_path.exists():
                    copy2(depo_path, err_path)
                # depo_path.rename(err_path)
                log_path = err_dir.joinpath(depo_path.stem + ".md")
                datestamp = datetime.now(houston_timezone).strftime(
                    '%m/%d/%Y %H:%M:%S'
                    )
                with open(log_path, 'w') as ofile:
                    ofile.write("# DEPOSITION PARSING ERROR LOG\n")
                    ofile.write("-" * 79 + "\n")
                    ofile.write(f"- **Filepath**: {err_path}\n")
                    ofile.write(f"- **Timestamp**: {datestamp}")
                    ofile.write("\n" + "-" * 79 + "\n\n")

                    if tracker:
                        ofile.write("- **Transcript Stats**\n\n")

                        data_dict = tracker.model_dump()
                        ofile.write("```json\n")
                        res = json.dumps(data_dict, indent=4, default=str)
                        ofile.write(res + "\n")
                        ofile.write("```\n\n")

                    ofile.write("Processing Exception:\n")
                    ofile.write("-" * 79 + "\n")
                    # Write the exception class name and message
                    ofile.write(f"Exception: {type(err_msg).__name__}: "
                                f"{str(err_msg)}\n")
                    # Write the traceback
                    traceback.print_exc(file=ofile)
            else:
                if tracker:
                    data_dict = tracker.model_dump()
                    # data_dict['filepath'] = depo_path

                with lpath.open('a') as ofile:
                    json.dump(data_dict, ofile, default=str)
                    ofile.write('\n')  # Add a newline after the JSON object

            # with good_path.open('a') as ofile:
            #     ofile.write(f"{str(depo_path)},")

            print("No request called... Skipping summary...")
            return

    else:
        with open(opath, 'rb') as ofile:
            tpd = pickle.load(ofile)

    assert isinstance(tpd, TranscriptPD)
    # Debug: print summary Q/A ranges
    for e in tpd.summaries:
        print(e.start_qaid, e.end_qaid)

    # Create the summary model
    summary = SummaryOutput.create_summary_output(tpd)
    summary_model = summary.model_dump()
    # print(summary_model)

    # Prepare to save .docx
    name_stem = summary.deponent.depo_alias()
    docx_path = MEMO_PATH.joinpath(f"{name_stem}.docx")

    doc = DocxTemplate(Config.TEMPLATE_PATH)
    doc.render({
        "output": summary_model,
        "header_data": header
    })
    doc.save(docx_path)
    print(f"Saved to {docx_path}")

    if depo_path.exists() and not finished_path.exists():
        # Move the original PDF to completed
        depo_path.rename(finished_path)
        print(f"Deposition summarized successfully: {depo_path.name}")


async def run_batch(files: List[Union[str, Path]],
                    overwrite: bool = False):
    """Async batch processing of multiple depositions."""
    tasks = []
    for f in files:
        tasks.append(run_file(f, overwrite=overwrite))

    # Run tasks in parallel
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # You can handle exceptions or successes as needed
    for f, result in zip(files, results):
        if isinstance(result, Exception):
            print(f"Error processing {f}: {result}")
        else:
            print(f"Finished processing {f}")


async def main(files, overwrite=False, no_request=False):
    if isinstance(files, list):
        # Run batch
        await run_batch(files, overwrite)
    else:
        # Run single
        await run_file(files, overwrite, no_request, TRACKER)


if __name__ == "__main__":
    # from random import randint
    test_dir = Config.WORKING_DIR.joinpath("testing/OneDrive_2_7-20-2024")

    # test_dir = Config.WORKING_DIR.joinpath("one_depos/old_errs")
    test_files = os.listdir(test_dir)
    # test_files = os.listdir(COMPLETED_PATH)
    # test_files.extend(os.listdir(COMPLETED_PATH))
    with open(good_path, 'r') as ofile:
        lns = ofile.readlines()

    good_files = [Path(ln.strip()) for ln in lns]
    # opaths = [COMPLETED_PATH.joinpath(basename(pth) for pth in test_files)]

    TRACKER = SuccessTrack()
    # fn = test_files[randint(0, len(test_files) - 1)]
    # test_fp = test_dir.joinpath(fn)
    # print(test_fp)
    # test_fp = "/mnt/chromeos/GoogleDrive/MyDrive/CGE/testing/OneDrive_2_7-20-2024/Hess Walter 033122 Condensed.pdf"
    # with open("test_files.txt", 'r') as ofile:
    #    errs = ofile.readlines()

    # errs = [basename(x.strip()) for x in errs][10:]
    # print(errs)

    # print(Path(errs[0]).exists())
    errs = ["Garcia, Alexandre 11-29-23 _full.pdf"
            "Skrzpek Andrew 033122 Condensed.pdf",
            "Dobson Andrew 033122 Condensed.pdf",
            "103595_LancellaD021623(Condensed).pdf"]

    for fn in list(reversed(test_files)):
        #if fn != "Garcia, Alexandre 11-29-23 _full.pdf":
        #    continue
        # if not "103595_LancellaD021623(Condensed" in fn:
        #    continue
        # if fn not in errs:
        #    continue

        test_fp = test_dir.joinpath(fn)
        print(test_fp)
        print("*" * 100)

        ifile = DATA_PATH.joinpath('103595_LancellaD021623(Condensed).pkl')
        print(f"IFILE EXISTS: {test_fp.exists()}")

        # if test_fp not in good_files:
        # Run the async main function once
        try:
            asyncio.run(main(test_fp, overwrite=False, no_request=True))
        except IndexError as e:
            print(traceback.format_exc())
            raise e
        except FileNotFoundError:
            continue
        # exit()
