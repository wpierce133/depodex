"""Generic Models for Classifying Pages of a PDF

These models are generic and intended to be used during
initial file organization.

This is a representative workflow of a generic accident reconstruction.

# The First Phases Can be Replicated for Both Product and VAR Cases

# A method could be to decend a hierarchy of precidence, building a comprehensive
# model utilizing more important context up front.

assign background order of precidence
- Formal government (police/osha) investigations
- Employer investigations

rebuttal
- if expert report, then summarize each page.


Need to Establish Overlap

ACCIDENT RECONSTRUCTION
---
docs
    - memos
        - deposition_summaries
        - case_overview
            - background
                - consistencies/inconsistencies between witness statements and testimony.
            - case direction memo
                - summary of where each side stands based on totality of summaries, legal
                - documents.

        - event timeline
            - in a vehicle crash, chronological sequence of events through the crash
                - detailed decription of driver inputs, adverse environmental issues, human factor
                  related events.
            - if there are inspection photographs related to physical evidence that can be tied to
              a particular statement, crush related to an impact, or skid marks associated with a
              braking manuer, or evidence of rest position.
            - if there is an electronic data recorder, organize data, and stitch data together (if multiple
              events).  Corroborate driver inputs with statements and testimony.

        - surviellance video footage
            - use input image of product or vehicle with background information.
            - feed chronological secquences as input.  Based on knowns of the case, establish if the
              accident is seen or if the accident has already occurred.
                - if accident is identified, rewind 2 minutes, and capture at 1 frame per second (120 low res images).
            - use case overview summary when analyzing.  Start at 1 frame per minute, indentify 

- provided_main
    - provided_docs
        - legal
            - interogatories
            - complaint
            - motions
        - expert
            - reports
            - reference literature
        - production
            - party_name_date_of_production
                - topic
                    - related documents
        - investigation
            - shortcuts to all related documents (if produced)
            - police reports
            - OSHA reports, etc.
    - provided images
        - pdf_extract
            - bates_stamp (if available)
            - otherwise filename with underscore
        - original
            - organize photographs by group
    - provided depositions
        - party_name
            - person_date_tag

- engineering
    - create a model with every single input, and guestimates.
    - vehicles
        - VIN Decoder
        - Canadian Vehicle Specs
        - Reference best close up wheels on each axle
        - Sisters/Clones
        - NHTSA Crash Test Data
        - Inertial Parameter Spreadsheets
            - For semis
docs
    - memos
        - deposition_summaries
        - case_overview
            - background
                - consistencies/inconsistencies between witness statements and testimony.
            - case direction memo
                - summary of where each side stands based on totality of summaries, legal
                - documents.

        - event timeline
            - in a vehicle crash, chronological sequence of events through the crash
                - detailed decription of driver inputs, adverse environmental issues, human factor
                  related events.
            - in a product case, chronological sequence of key events that can span several years.
                - for example, product changes, manufacturing date, when a party first became involved,
                  pertinent maintenance timelines, occurances of things happening, becoming aware of
                  a particular issue.
            - if there are inspection photographs related to physical evidence that can be tied to
              a particular statement, crush related to an impact, or skid marks associated with a
              braking manuer, or evidence of rest position.
            - if there is an electronic data recorder, organize data, and stitch data together (if multiple
              events).  Corroborate driver inputs with statements and testimony.

        - surviellance video footage
            - use input image of product or vehicle with background information.
            - feed chronological secquences as input.  Based on knowns of the case, establish if the
              accident is seen or if the accident has already occurred.
                - if accident is identified, rewind 2 minutes, and capture at 1 frame per second (120 low res images).
            - use case overview summary when analyzing.  Start at 1 frame per minute, indentify 
provided_main
    - provided_docs
        - legal
            - interogatories
            - complaint
            - motions
        - expert
            - reports
            - reference literature
        - production
            - party_name_date_of_production
                - topic
                    - related documents
        - investigation
            - shortcuts to all related documents (if produced)
            - police reports
            - OSHA reports, etc.
    - provided images
        - pdf_extract
            - bates_stamp (if available)
            - otherwise filename with underscore
        - original
            - organize photographs by group
    - provided depositions
        - party_name
            - person_date_tag


Phase 1: Involves assigning simple labels to individual pages of pdf documents.
Phase 2: Group pages of a document with consistent text content, subject matter.
         This splits up large pdfs into digesible units.
Phase 3: Assign human friendly names with date, if applicable.
         Isolate investigative reports (employer, osha, police, emt., etc.).
         Use the investigative reports to create rich context that will be fed
         to analysis of depositions, witness statements, and iterogatories,
         etc.

 
Phase 4: If there is an investigative background, find image groups if available.
         Investigative report model, and scene diagrams will be fed into image
         analysis model.
         - Find representative photographs of each vehicle in police report,
           one photograph per damaged side of the vehicle.
         - Find scene inspection photographs.
         - If EDR data is provided, create EDR models, aggregate data associated
           with seprate events by aligning event timestamps.  
         Generate thumbnails of all images and assign a number
         to each image.
"""

from enum import Enum
from pydantic import BaseModel, Field
from typing import Literal, List, Optional, Union
import datetime
from ddexsync.utils.parser import PDFPageText


from typing import Optional
from pydantic import BaseModel


class TimelineEntry(BaseModel):
    """
    Describes a single event in the sequence with optional numerical data
    for time, distance, and speed.
    """
    date: Optional[datetime.date] = Field(
        None,
        description="Date of statement, if known."
    )
    vehicle: Optional[str] = Field(
        None,
        description="vehicle described in event."
    )
    description: str = Field(
        None,
        description="Event or observation.")
    reference: str = Field(
        None,
        description="Statement/Testimony Author")
    page_ref: str = Field(
        None,
        description="If timeline entry from deposition, provide page:line range")
    edr_time: Optional[float] = Field(
        None,
        description="If EDR/CDR data is provided for the vehicle, and the event dynamics correspond to something observable in the event (such as brake application, steer application, acceleration, etc., include best matching time.)"
    )
    time_from_impact_seconds: Optional[float] = Field(
        None,
        description=("Time in seconds before or after the impact."
                     " If the event occurs before impact, you can store a "
                     "negative number (e.g., -2.5)."
                     "If after impact, store a positive number (e.g., +3.0)."))

    distance_from_impact_feet: Optional[float] = Field(
        None,
        description=("Approximate distance from the point of impact in."
                     "  feet (can be negative if approaching"
                     "the impact site, or positive if moving away)."))

    speed_mph: Optional[float] = Field(
        None,
        description=("Estimated vehicle speed at this point in mph."))


class EventTimeline(BaseModel):
    """
    Describes events before, during, and after an incident, as well as the legal process.
    """
    pre_accident_events: Optional[List[TimelineEntry]] = Field(
        None,
        description="List of pre-accident events.")
    accident_sequence: Optional[List[TimelineEntry]] = None
    post_accident_events: Optional[List[TimelineEntry]] = None
    legal_process: Optional[List[str]] = None


class KeyEvent(BaseModel):
    timing: datetime.timedelta = Field(
        ...,
        description="rough estimate of elapsed time before or after the primary accident.")
    pre_incident: bool = Field(
        ...,
        description="True if event occured before primary incident event.")
    distance: Optional[float] = Field(
        ...,
        description="if distance provided of ")
    who: str = Field(
        ...,
        description="party experiencing the event.")
    event: Optional[EventTimeline] = Field(
                     default=None,
                     description="Event details.  If event does not match any of the provided, write summary of the event in other field.")
    other: Optional[str] = Field(
        default=None,
        description="Event summary, if not otherwise listed")


class WitnessStatement(BaseModel):
    name: str = Field(
        ...,
        descripton="Full name of witness, as provided.")
    date: datetime.date = Field(
        ...,
        description="Date statement was made.")
    direct_witness: bool = Field(
        ...,
        description="Did the witness actually see accident event occur.")
    transcription: Optional[str] = Field(
        None,
        description="Provide a full transcription of statement, if handwritten.")
    key_events: List[KeyEvent]
    sworn_testimony: bool = Field(
        ...,
        description="True if the statement is sworn testimony.")


class PageType(str, Enum):
    POLICE_REPORT = "police_report"
    OSHA_REPORT = "osha_report"
    EMPLOYER_REPORT = "employer_report"
    INTEROGATORIES = "interogatories"
    COMPLAINT = "complaint"
    EMPLOYEE_RECORD = "employee_record"
    TRAINING_RECORD = "training_record"
    CELL_RECORD = "cell_record"
    MAINTENANCE_RECORD = "maintenance_record"
    MISC_SPECS = "misc_specs"
    DRIVER_LOG = "driver_log"
    OPERATOR_MANUAL = "operator_manual"
    REPAIR_MANUAL = "repair_manual"
    EMPLOYEE_MANUAL = "employee_manual"
    RFP = "request_for_production"
    WRITTEN_STATEMENT = "written_statement"
    EDR = "event_data_recorder_data"
    SCENE_PHOTOGRAPH = "scene_photograph"
    VEHICLE_PHOTOGRAPH = "vehicle_photograph"
    INSPECTION_PHOTO = "inspection_photograph"
    EMAIL_CHAIN = "email_chain"
    EXPERT_REPORT = "expert_report"
    CORRESPONDANCE_LETTER = "correspondance_letter"
    SCIENTIFIC_REFERENCE = "scientific_reference"
    MARKETING_REFERENCE = "marketing_reference"
    WARNING_LABEL = "warning_label"
    MEDIA_ARTICLE = "media_article"
    MAP = "map"
    CANADIAN_VEHICLE_SPEC = "canadian_vehicle_spec"
    AUTOSTATS = "autostats"
    NHTSA_CRASH_TEST = "nhtsa_crash_test"
    EDR_AUTHORIZATION = "edr_authorization"
    OTHER = "other"


class PDFPage(BaseModel):
    schema_type: Literal["PDFPage"] = Field(
        ...,
        description="Always put 'PDFPage' for this field. This value is fixed."
    )
    doc_hash: str = Field(
        ...,
        description="Original document hash"
    )
    orig_doc_name: str = Field(
        ...,
        description="Original document filename.")
    page_id: int = Field(
        ...,
        description="Zero-indexed page number relative to original document")
    doc_type: PageType = Field(
        ...,
        description="The type of document the page is associated with.")
    other: Optional[str] = Field(
        ...,
        description="If other doc_type, specify document type.")
    author: Optional[str] = Field(
        default=None,
        descripton="Reference to author (person), if provided.")
    recipients: Optional[List[str]] = Field(
        default=None,
        description="Primary recipient, if provided.")
    org: Optional[str] = Field(
        default=None,
        description="Associated entity/organization, if provided.")
    date: Optional[datetime.date] = Field(
        default=None,
        description="Date of document, if provided.")
    summary: str = Field(
        default=None,
        description="Brief description of what the page depicts.")
    bate_stamp: Optional[str] = Field(
        default=None,
        description="Bate stamp label, if provided.")
    record_entity: Optional[str] = Field(
        default=None,
        description="If a record, who or what is record of (person, machine, etc.)")


# THIS IS THE FIRST REQUESTED CHAT-GPT OUTPUT USED TO ORGANIZE FILE.
class PDFDoc(BaseModel):
    """Provided PDF in its original form."""
    pages: List[PDFPage] = Field(
        ...,
        description="List of pages associated with document."
    )


# print(PDFPage.model_json_schema())
class InputPDFPage(BaseModel):
    doc_hash: str = Field(
        ...,
        description="Original document hash"
    )
    page_id: int = Field(
        ...,
        description="Zero indexed page number."
    )
    doc_name: str = Field(
        ...,
        description="FileName"
    )
    text: Optional[PDFPageText] = Field(default=None,
                                        description="Extracted page text.")
