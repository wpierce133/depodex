from pydantic import BaseModel, Field, model_validator
from typing import List, Optional
from datetime import date


##############################################################################
# Complaint Model
##############################################################################
class Plaintiff(BaseModel):
    """Represents the plaintiff(s) in the complaint."""
    
    name: str = Field(..., description="Full name of the plaintiff.")
    address: Optional[str] = Field(
        None, description="Plaintiff's address."
    )
    attorney: Optional[str] = Field(
        None, description="Attorney representing the plaintiff."
    )


class Defendant(BaseModel):
    """Represents the defendant(s) in the complaint."""
    
    name: str = Field(..., description="Full name of the defendant.")
    address: Optional[str] = Field(
        None, description="Defendant's address."
    )


class Jurisdiction(BaseModel):
    """Captures details about the court and jurisdiction."""
    
    court_name: str = Field(
        ..., description="Name of the court where the complaint is filed."
    )
    court_address: Optional[str] = Field(
        None, description="Court's physical address."
    )
    case_number: Optional[str] = Field(
        None, description="Case number assigned by the court."
    )
    filing_date: Optional[date] = Field(
        None, description="Date the complaint was filed."
    )


class Claim(BaseModel):
    """Represents legal claims in the complaint."""
    
    title: str = Field(
        ..., description="Title of the claim (e.g., Breach of Contract)."
    )
    description: str = Field(
        ..., description="Detailed description of the claim."
    )
    damages_requested: Optional[str] = Field(
        None, description="Monetary damages or relief sought."
    )


class FactualAllegation(BaseModel):
    """Captures key factual allegations in the complaint."""
    
    paragraph_number: Optional[int] = Field(
        None, description="Paragraph number in the complaint."
    )
    text: str = Field(..., description="Text of the factual allegation.")


class ComplaintData(BaseModel):
    """Main model capturing all extracted data from a legal complaint."""
    
    plaintiffs: List[Plaintiff] = Field(
        ..., description="List of plaintiffs in the case."
    )
    defendants: List[Defendant] = Field(
        ..., description="List of defendants in the case."
    )
    jurisdiction: Jurisdiction = Field(
        ..., description="Court and jurisdiction details."
    )
    claims: List[Claim] = Field(
        ..., description="List of legal claims in the complaint."
    )
    factual_allegations: List[FactualAllegation] = Field(
        ..., description="Key factual allegations mentioned in the complaint."
    )

    @model_validator(mode="before")
    @classmethod
    def check_valid_parties(cls, values):
        """Ensure at least one plaintiff and one defendant are present."""
        
        if not values.get("plaintiffs"):
            raise ValueError("At least one plaintiff must be specified.")
        if not values.get("defendants"):
            raise ValueError("At least one defendant must be specified.")
        
        return values


##############################################################################
# Motion to Produce Documents
##############################################################################
class Movant(BaseModel):
    """Represents the party requesting document production."""
    
    name: str = Field(..., description="Full name of the movant.")
    role: str = Field(
        ..., description="Role of the movant (e.g., Plaintiff, Defendant)."
    )
    attorney: Optional[str] = Field(
        None, description="Attorney representing the movant."
    )


class Respondent(BaseModel):
    """Represents the party from whom documents are requested."""
    
    name: str = Field(..., description="Full name of the respondent.")
    role: str = Field(
        ..., description="Role of the respondent (e.g., Plaintiff, Defendant)."
    )
    attorney: Optional[str] = Field(
        None, description="Attorney representing the respondent."
    )


class Jurisdiction(BaseModel):
    """Captures details about the court and jurisdiction."""
    
    court_name: str = Field(
        ..., description="Name of the court where the motion is filed."
    )
    court_address: Optional[str] = Field(
        None, description="Court's physical address."
    )
    case_number: Optional[str] = Field(
        None, description="Case number assigned by the court."
    )
    filing_date: Optional[date] = Field(
        None, description="Date the motion was filed."
    )
    judge: Optional[str] = Field(
        None, description="Presiding judge handling the motion."
    )


class DocumentRequest(BaseModel):
    """Represents a specific document request in the motion."""
    
    request_number: Optional[int] = Field(
        None, description="Request number for tracking."
    )
    description: str = Field(
        ..., description="Description of the requested document(s)."
    )
    relevance: Optional[str] = Field(
        None, description="Explanation of why the document is relevant."
    )


class LegalBasis(BaseModel):
    """Captures the legal basis for the motion."""
    
    statute_or_rule: str = Field(
        ..., description="Legal rule or statute justifying the request."
    )
    explanation: Optional[str] = Field(
        None, description="Explanation of how the rule applies."
    )


class SupportingArgument(BaseModel):
    """Represents arguments supporting the motion."""
    
    argument_number: Optional[int] = Field(
        None, description="Numbering of the argument."
    )
    text: str = Field(..., description="Text of the supporting argument.")


class MotionToProduceDocuments(BaseModel):
    """Main model capturing all extracted data from a motion to produce documents."""
    
    movant: Movant = Field(
        ..., description="Party requesting the production of documents."
    )
    respondent: Respondent = Field(
        ..., description="Party from whom the documents are requested."
    )
    jurisdiction: Jurisdiction = Field(
        ..., description="Court and jurisdiction details."
    )
    legal_basis: List[LegalBasis] = Field(
        ..., description="Legal basis for the motion."
    )
    document_requests: List[DocumentRequest] = Field(
        ..., description="List of requested documents."
    )
    supporting_arguments: List[SupportingArgument] = Field(
        ..., description="List of arguments supporting the motion."
    )

    @model_validator(mode="before")
    @classmethod
    def check_valid_parties(cls, values):
        """Ensure both movant and respondent are present."""
        
        if not values.get("movant"):
            raise ValueError("A movant must be specified.")
        if not values.get("respondent"):
            raise ValueError("A respondent must be specified.")
        
        return values

##############################################################################
# Response to Motion to Produce Documents
##############################################################################
from pydantic import BaseModel, Field, model_validator
from typing import List, Optional
from datetime import date


class RespondingParty(BaseModel):
    """Represents the party responding to the motion."""
    
    name: str = Field(..., description="Full name of the responding party.")
    role: str = Field(
        ..., description="Role of the responding party (e.g., Defendant)."
    )
    attorney: Optional[str] = Field(
        None, description="Attorney representing the responding party."
    )


class Movant(BaseModel):
    """Represents the party who filed the motion."""
    
    name: str = Field(..., description="Full name of the movant.")
    role: str = Field(
        ..., description="Role of the movant (e.g., Plaintiff)."
    )
    attorney: Optional[str] = Field(
        None, description="Attorney representing the movant."
    )


class Jurisdiction(BaseModel):
    """Captures details about the court and jurisdiction."""
    
    court_name: str = Field(
        ..., description="Name of the court handling the motion."
    )
    court_address: Optional[str] = Field(
        None, description="Court's physical address."
    )
    case_number: Optional[str] = Field(
        None, description="Case number assigned by the court."
    )
    response_filing_date: Optional[date] = Field(
        None, description="Date the response was filed."
    )
    judge: Optional[str] = Field(
        None, description="Presiding judge handling the motion."
    )


class DocumentResponse(BaseModel):
    """Represents a response to a specific document request."""
    
    request_number: Optional[int] = Field(
        None, description="Request number for tracking."
    )
    response_text: str = Field(
        ..., description="Text of the response to the document request."
    )
    objection: Optional[str] = Field(
        None, description="Legal objection, if applicable."
    )
    condition_for_production: Optional[str] = Field(
        None, description="Condition under which documents may be produced."
    )


class ProducedDocument(BaseModel):
    """Captures metadata for documents produced in response to a request."""
    
    request_number: Optional[int] = Field(
        None, description="The corresponding request number."
    )
    file_name: str = Field(
        ..., description="Name of the produced document file."
    )
    file_type: str = Field(
        ..., description="Type of file (e.g., PDF, JPEG, MP4, CSV, DOCX)."
    )
    file_size_kb: Optional[int] = Field(
        None, description="Size of the file in kilobytes."
    )
    hash_value: Optional[str] = Field(
        None, description="Cryptographic hash (e.g., SHA-256) for integrity."
    )
    storage_location: Optional[str] = Field(
        None, description="Path or location where the file is stored."
    )
    produced_date: Optional[date] = Field(
        None, description="Date the document was produced."
    )
    source: Optional[str] = Field(
        None, description="Source of the document (e.g., internal records, emails)."
    )


class LegalArgument(BaseModel):
    """Captures legal arguments supporting the response."""
    
    argument_number: Optional[int] = Field(
        None, description="Numbering of the argument."
    )
    text: str = Field(..., description="Text of the legal argument.")


class CounterMotion(BaseModel):
    """Represents any counter-motion filed in response."""
    
    title: str = Field(
        ..., description="Title of the counter-motion (if applicable)."
    )
    description: str = Field(
        ..., description="Detailed explanation of the counter-motion."
    )


class ResponseToMotionToProduceDocuments(BaseModel):
    """Main model capturing all extracted data from a response to a motion."""
    
    responding_party: RespondingParty = Field(
        ..., description="Party responding to the motion."
    )
    movant: Movant = Field(
        ..., description="Party who filed the original motion."
    )
    jurisdiction: Jurisdiction = Field(
        ..., description="Court and jurisdiction details."
    )
    document_responses: List[DocumentResponse] = Field(
        ..., description="List of responses to each document request."
    )
    produced_documents: Optional[List[ProducedDocument]] = Field(
        None, description="List of documents produced in response."
    )
    legal_arguments: List[LegalArgument] = Field(
        ..., description="Legal arguments supporting the response."
    )
    counter_motions: Optional[List[CounterMotion]] = Field(
        None, description="List of counter-motions filed in response."
    )

    @model_validator(mode="before")
    @classmethod
    def check_valid_parties(cls, values):
        """Ensure both the responding party and movant are present."""
        
        if not values.get("responding_party"):
            raise ValueError("A responding party must be specified.")
        if not values.get("movant"):
            raise ValueError("A movant must be specified.")
        
        return values

##############################################################################
# Traffic Accident Report
##############################################################################

class LocationDetails(BaseModel):
    """Captures accident location and jurisdiction details."""
    
    address: Optional[str] = Field(
        None, description="Accident location address (if applicable)."
    )
    city: Optional[str] = Field(
        None, description="City where the accident occurred."
    )
    state: Optional[str] = Field(
        None, description="State where the accident occurred."
    )
    zip_code: Optional[str] = Field(
        None, description="ZIP code of the accident location."
    )
    intersection: Optional[str] = Field(
        None, description="Nearest intersection (if applicable)."
    )
    mile_marker: Optional[str] = Field(
        None, description="Mile marker if accident occurred on a highway."
    )
    reference_point: Optional[str] = Field(
        None, description=(
            "Reference point used for distance (e.g., mile marker, intersection)."
        )
    )
    distance_from_reference: Optional[float] = Field(
        None, description="Distance from the reference point in miles or feet."
    )
    direction_from_reference: Optional[str] = Field(
        None, description="Direction from the reference (e.g., N, S, E, W)."
    )
    latitude: Optional[float] = Field(
        None, description="Latitude coordinate of the accident location."
    )
    longitude: Optional[float] = Field(
        None, description="Longitude coordinate of the accident location."
    )