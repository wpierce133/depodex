# General PDF Models

from dataclasses import dataclass
from datetime import timedelta


@dataclass
class Timing:
    file_move = timedelta(seconds=20)
    summarize_depo_page = timedelta(minutes=1)
    ocr_file = timedelta(minutes=1)
    extract_images = timedelta(minutes=3)
    provided_docs_appendix = timedelta(minutes=20)
    kml_create = timedelta(minutes=5) 
    depo_case_summary = timedelta(minutes=20)   # 20 minutesper page
    report_page = timedelta(minutes=30)
    study_exhibit = timedelta(minutes=1)


# class PDFPage(BaseModel):



# class GeneralPDF(BaseModel):
