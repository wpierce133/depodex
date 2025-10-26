# Base Forensic Engineer Job Automation for CGE, LLC.
# Author: William H. Pierce, P.E., D.F.E.

import pickle
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from ddexsync.config import Config
from ddexsync.utils.utils import PathLike
from openpyxl import Workbook

TIMESHEET_DIR = Config.WORKING_DIR.joinpath("timesheets")
TIMESHEET_DIR.mkdir(parents=True, exist_ok=True)

houston_timezone = ZoneInfo("America/Chicago")


@dataclass
class Timing:
    file_move = {"file organization": timedelta(seconds=20)}
    summarize_depo_page = {"summarize page": timedelta(minutes=1)}
    ocr_file = {"ocr page": timedelta(seconds=5)}
    extract_images = {"file organization": timedelta(minutes=3)}
    provided_docs_appendix = {"work on report": timedelta(minutes=20)}
    kml_create = {"case background": timedelta(minutes=5)} 
    depo_case_summary = {"case summary": timedelta(minutes=20)}   # 20 minutesper page
    report_page = {"work on report": timedelta(minutes=30)}
    study_exhibit = {"exhibit review": timedelta(minutes=1)}
    extract_zip = {"file organization": timedelta(minutes=1)}


@dataclass
class Task:
    time: timedelta
    event: str
    date: date
    suffix: Optional[str] = field(default=None)

    @classmethod
    def create(cls, type: Dict[str, timedelta]) -> 'Task':
        for k, v in type.items():
            return cls(time=v, event=k, date=datetime.now(houston_timezone).date())


@dataclass
class TimeSheet:
    path: Path = field(init=False)
    wb: Workbook = field(init=False)

    def __post_init__(self):
        suffix = datetime.now(houston_timezone).strftime("%B_%Y")
        fn = f"timesheet_{suffix}.xlsx"
        self.path = TIMESHEET_DIR.joinpath(fn)
        if not self.path.exists():
            self._create_timesheet(self.path)

    def _create_timesheet(self) -> Workbook:
        """Creates a new Excel file with the specified columns."""
        # Create a new workbook
        wb = Workbook()
        
        # Select the active worksheet
        ws = wb.active
        
        # Set the column headers
        columns = ["Date", "Client", "Job Number", "Task", "Time"]
        ws.append(columns)  # Adds the row of column headers to the worksheet
        
        # Save the workbook to the specified file
        wb.save(self.path)
        print(f"Excel file '{self.path}' created successfully.")
        return wb
    
    # def get_last_entry(self)


@dataclass
class TimeLogger:
    client: str = field(default_factory=lambda: Config.CLIENT)
    job_num: str = field(default_factory=lambda: Config.JOB_NUM)
    tasks: List[Task] = field(default_factory=list)
    base_path: PathLike = field(default_factory=lambda: Config.BASE_PATH)

    @property
    def path_suffix(self) -> Path:
        return datetime.now(houston_timezone).strftime("%B_%Y")

    @property
    def log_pkl_path(self) -> Path:
        suffix = datetime.now(houston_timezone).strftime("%B_%Y")
        return TIMESHEET_DIR.joinpath(f"TimeLogger_{suffix}.pkl")

    # @property
    # def timesheet_path(self) -> Path:


    def load(cls, client: str, job_num: str) -> 'TimeLogger':
        lpath = TimeLogger(client, job_num).log_pkl_path
        
        if lpath.exists():
            with open(lpath, 'rb') as ofile:
                return pickle.load(ofile)
            
    def save(self):
        with open(self.log_pkl_path, 'wb') as ofile:
            pickle.dump(self, ofile)
