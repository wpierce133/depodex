
from typing import List, Optional
from pydantic import BaseModel, Field
import datetime
from ddexsync.models.constructors import PersonPD



class Vehicle(BaseModel):
    make: 
    model:
    year:



class Driver(PersonPD):
    vehicle_id: 


class
    StandardVAR
    Purpose: ""
    Prebuttal: "bring up arguing points that will bolter clients case before any reports ever disclosed"
    Rebuttal: 



class ExpertCaseProfile(BaseModel):
    """Represents the expert association with the case."""
    attorney: str = Field(default="Corey Holton")
    client: str = Field(default="Bachus Schanker")
    party_pd: str = Field(default="Plaintiff")
    driver_representing: str = "Vandeerveer"
    scope: str = "To collect and evaluate physical evidence"
    expert_name: str = "Stephen"

class Driver(PersonPD):
    dob: datetime.date = Field(.., description="Date of birth.")
    age: Optional[int] = Field(default=)

class Vehicle(BaseModel):
    driver: PersonPD = Field(default)


class VARReport(BaseModel):


Reconstuction Memo: CGE Memo Format
Background: Your Version of Summary - Executive AR Summary






class RoadwayType(BaseModel):



class HumanFactor(BaseModel):
    vehicle_id: int
    driver: Driver
    prt:
    visibility:


class VehicleSpeeds(BaseModel):
    vehicle_id: int = Field(None, description="Accident Vehicle ID")
    speeds:
    distances: List[]
    acceleration:


class VARSummaryItem(BaseModel):
    """A fact or sentence of one event."""
    qaid:


class VARSummary(BasemodelPD):
    event_id: 
    qaids:


class ARBackground(BasemodelPD):
    timing: Optional[str] = Field(None, description="List of any desctiptions related to perception/reaction")
    vehicle

