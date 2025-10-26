
from enum import Enum
from typing import List, Optional
import datetime
from pydantic import BaseModel, Field, field_validator
import re


vin_re = re.compile(r"^[A-HJ-NPR-Za-hj-npr-z\d]{8}[\dX][A-HJ-NPR-Za-hj-npr-z\d]{2}\d{6}$")


class DeltaVDirection(str, Enum):
    LATERAL = "lateral"
    LONGITUDINAL = "longitudinal"


class CDRInfo(BaseModel):
    UserEnteredVIN: Optional[str] = Field(
        default=None,
        le=17,
        pattern=vin_re,
        description="VIN provided by user, if provided."
    )
    User: Optional[str] = Field(
        default=None,
        description="User name, if provided."
    )
    CaseNumber: Optional[str] = Field(
        default=None,
        description="Case ID (string format), if provided."
    )
    ImageDate: Optional[datetime.date] = Field(
        default=None,
        description="EDR data imaging date, if provided."
    )
    CrashDate: Optional[datetime.date] = Field(
        default=None,
        description="Crash date, if provided."
    )
    Filename: Optional[str] = Field(
        default=None,
        description="Filename of the CDR report."
    )
    SavedOn: Optional[datetime.datetime] = Field(
        default=None,
        description="Datetime when the report was saved."
    )
    ImagedWithCDRVersion: Optional[str] = Field(
        default=None,
        description="CDR version used for imaging."
    )
    ImagedWithSoftwareLicensedTo: Optional[str] = Field(
        default=None,
        description="Company to which the imaging software is licensed."
    )
    ReportedWithCDRVersion: Optional[str] = Field(
        default=None,
        description="CDR version used for generating the report."
    )
    ReportedWithSoftwareLicensedTo: Optional[str] = Field(
        default=None,
        description="Company to which the reporting software is licensed."
    )
    EDRDeviceType: Optional[str] = Field(
        default=None,
        description="Type of the EDR device."
    )
    EventsRecovered: Optional[int] = Field(
        default=None,
        lt=10,
        description="Number of events recovered."
    )


class SignNotation(BaseModel):
    """Generic Sign Notation.

    TODO: Eventually create enumerations of direction.
    """
    LongitudinalAcceleration: Optional[str] = Field(
        default=None,
        description="Direction for longitudinal acceleration (e.g., Forward)."
    )
    DeltaVLongitudinal: Optional[str] = Field(
        default=None,
        description="Direction for longitudinal Delta-V (e.g., Forward)."
    )
    MaximumDeltaVLongitudinal: Optional[str] = Field(
        default=None,
        description="Direction for maximum longitudinal Delta-V (e.g., Forward)."
    )
    LateralAcceleration: Optional[str] = Field(
        default=None,
        description="Direction for lateral acceleration (e.g., Left to Right)."
    )
    DeltaVLateral: Optional[str] = Field(
        default=None,
        description="Direction for lateral Delta-V (e.g., Left to Right)."
    )
    MaximumDeltaVLateral: Optional[str] = Field(
        default=None,
        description="Direction for maximum lateral Delta-V (e.g., Left to Right)."
    )
    VehicleRollAngle: Optional[str] = Field(
        default=None,
        description="Direction of vehicle roll angle (e.g., Left to Right Rotation)."
    )
    SteeringInput: Optional[str] = Field(
        default=None,
        description="Direction for steering input (e.g., Left Turn)."
    )


class DeltaVEventRecord(BaseModel):
    """Generic delta-v event record."""
    Time: int = Field(
        ...,
        description="Time (msec).")
    DeltaV: float = Field(
        ...,
        description="Delta-V (MPH).")

    @field_validator("DeltaV", mode="before")
    def round_delta_v(cls, value):
        """Round Delta-V to one decimal place."""
        return round(float(value), 1)


class DeltaVEventTable(BaseModel):
    """Generic delta-v event table."""
    RecordID: int = Field(
        ...,
        description="Record ID.")
    Direction: DeltaVDirection = Field(
        ...,
        description="Delta V direction."
    )
    Events: List[DeltaVEventRecord] = Field(
        ...,
        description="List of Delta-V records"
    )

class AccelerationEventRecord(BaseModel):
    """Generic event acceleration record."""
    Time: int = Field(
        ...,
        description="Time (msec).")
    Accel: float = Field(
        ...,
        description="Acceleration (g)")

    @field_validator("Accel", mode="before")
    def round_delta_v(cls, value):
        """Round acceleration to one decimal place."""
        return round(float(value), 1)


class DeltaVEventTable(BaseModel):
    """Generic delta-v event table."""
    RecordID: int = Field(
        ...,
        description="Record ID.")
    Direction: DeltaVDirection = Field(
        ...,
        description="Delta V direction."
    )
    Events: List[AccelerationEventRecord] = Field(
        ...,
        description="List of Delta-V records"
    )


class VehicleRollAngleRecord(BaseModel):
    """Vehicle roll angle table record."""
    Time: int = Field(
        ...,
        description="Time (msec)."
    )
    VehicleRollAngle: Optional[float] = Field(
        default=None,
        description="Roll angle (deg), if provided."
    )

class VehicleRollAngleTable(BaseModel):
    pass

