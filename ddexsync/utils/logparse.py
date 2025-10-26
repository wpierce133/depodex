

# QUICK SUMMARIZATION

import os
import csv
from glob import glob
from pathlib import Path

import pandas as pd
from typing import List, Optional
from fuzzywuzzy import process

from ddexsync.config import Config
from ddexsync.models.transcript_standalone import (
    TranscriptStats, ATTORNEY_RE_NO_BY2)

from ddexsync.utils.utils import PathLike, HOUSTON_TIMEZONE

from os.path import join, basename
from dataclasses import dataclass, field
from datetime import datetime

from uuid import uuid4
import json

fn = r"111424BH_Full Size.pdf"


if not Config.TEMPLATE_PATH.exists():
    raise FileNotFoundError("docx-template not found!")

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
good_path = LOG_DIR.joinpath("success.csv")


def write_summary_row(file_path: PathLike,
                      depo_path: PathLike = good_path,
                      errid=None,
                      err_msg=None):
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
            str(basename(depo_path)),
            errid if errid else "",
            datetime.now(HOUSTON_TIMEZONE).strftime('%m/%d/%Y %H:%M:%S'),
            type(err_msg).__name__ if err_msg else "",
            str(err_msg) if err_msg else ""
        ])


def get_latest_log_file(pth: str = LOG_DIR, ext: str = "*.jsonl"
                        ) -> Optional[str]:
    """
    """
    log_files = glob(os.path.join(pth, ext))

    if not log_files:
        return None

    latest_log = max(log_files, key=os.path.getctime)
    return latest_log


def load_jsonl_to_models(fp: str,
                         model=TranscriptStats) -> List[TranscriptStats]:
    instances = []

    with open(fp, 'r', encoding='utf-8') as f:
        for line in f:
            if line.strip():  # Skip empty lines
                data = json.loads(line)
                data['att_reg'] = ATTORNEY_RE_NO_BY2
                instances.append(model(**data))
    return instances


def clear_empty_logs(log_path: str):
    # print(os.listdir(log_path))
    for fp in glob(os.path.join(log_path, "**.jsonl")):
        pth = Path(fp)
        pth_stat = pth.stat()
        print(pth)
        if pth_stat.st_size == 0:
            os.remove(pth)
            print(f"Removed: {basename(fp)}")


@dataclass
class LogData:

    models: List[TranscriptStats] = field(default_factory=list)
    paths: List[Path] = field(default_factory=list)

    def __post_init__(self):
        self.clear_empty()
        self.paths.extend(self.glob_jsonl())

    def load_models(self):
        for fp in self.paths:
            if fp.exists():
                files = load_jsonl_to_models(fp)
                print(files)
                self.models.append(files)

    def glob_jsonl(self) -> List[Path]:
        return [Path(x) for x in glob(join(LOG_DIR, "**.jsonl"))]

    def clear_empty(self):
        for fp in self.glob_jsonl():
            pth = Path(fp)
            try:
                pth_stat = pth.stat()
                if pth_stat.st_size == 0:
                    os.remove(pth)
                    print(f"Removed: {basename(fp)}")
            except FileNotFoundError:
                continue


if __name__ == "__main__":

    test_dir = Config.WORKING_DIR.joinpath("testing/OneDrive_2_7-20-2024")

    clear_empty_logs(LOG_DIR)

    ld = LogData()
    ld.load_models()

    res = get_latest_log_file()

    test_files = os.listdir(test_dir)
    fp_csv = ONE_DEPO.joinpath("12-22-24_Test_Log.xlsx")

    fp_csv = ONE_DEPO.joinpath("12-23-24_A.xlsx")
    print(fp_csv)
    print(fp_csv.exists())
    df = pd.read_excel(fp_csv)
    df.columns = ["pdf", "result", "time", "error type", "error desc", "notes"]
    print(df.columns)
    df_fail = df[df['result'] == "FAILURE"]
    df_err_grps = df_fail.sort_values(by="error type").groupby(by="error type")
    df_no_exam = None
    for key, dff in df_err_grps:
        print(key)
        print(dff)
        if key == "NoExamError":
            df_no_exam = dff
            break

    print(df_no_exam)

    with open("test_files.txt", 'w') as ofile:
        for fn in df_fail['pdf'].tolist():
            fn_act = process.extractOne(fn, test_files)[0]
            fpth = test_dir.joinpath(fn_act)
            ofile.write(str(fpth) + '\n')
            print(fn_act)
