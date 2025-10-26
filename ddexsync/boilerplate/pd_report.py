"""Police Report Generic Template"""


from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import date, time, datetime

# ------------------------------------------------------------------------------
# 1. CORE MODELS FOR BASIC REPORT METADATA
# ------------------------------------------------------------------------------
class AgencyInfo(BaseModel):
    agency_ori: Optional[str] = Field(..., description="Agency ORI identifier")
    agency_name: Optional[str] = Field(..., description="Agency Name, e.g. Colorado State Patrol")
    officer_name: Optional[str] = Field(None, description="Name of reporting officer")
    officer_number: Optional[str] = Field(None, description="Badge/ID number of reporting officer")
    date_report: Optional[date] = Field(None, description="Date of the report (MM/DD/YYYY)")
    date_crash: Optional[date] = Field(None, description="Date of the crash (MM/DD/YYYY)")
    time_crash: Optional[str] = Field(None, description="Time of crash (24-hour format)")
    case_number: Optional[str] = Field(None, description="Case #")

class RoadLocation(BaseModel):
    on_road_street: Optional[str] = Field(None, description="Road/Street name")
    reference_road: Optional[str] = Field(None, description="Intersecting or reference road")
    milepoint: Optional[float] = Field(None, description="Milepost location if relevant")
    city: Optional[str] = Field(None, description="City name")
    county: Optional[str] = Field(None, description="County name")
    latitude: Optional[float] = Field(None, description="Approx. lat in decimal degrees")
    longitude: Optional[float] = Field(None, description="Approx. lon in decimal degrees")

class CrashConditions(BaseModel):
    road_contour: Optional[str] = Field(None, description="E.g., Straight, Curve Left, Curve Right")
    road_grade: Optional[str] = Field(None, description="E.g., Level, Uphill, Downhill")
    lighting_condition: Optional[str] = Field(None, description="E.g., Daylight, Dark-Lighted")
    road_description: Optional[str] = Field(None, description="E.g., At Intersection, Non-Intersection")
    road_condition: Optional[str] = Field(None, description="E.g., Dry, Wet, Snowy")
    weather_condition_1: Optional[str] = Field(None, description="Primary weather condition")
    weather_condition_2: Optional[str] = Field(None, description="Secondary weather condition")

class CrashNarrative(BaseModel):
    description: Optional[str] = Field(None, description="Officer’s narrative/description of the crash")
    diagram_page_ref: Optional[str] = Field(None, description="Page reference for diagram if separate")

# ------------------------------------------------------------------------------
# 2. DRIVER AND OCCUPANT DETAILS
# ------------------------------------------------------------------------------

class OccupantDetails(BaseModel):
    name: Optional[str] = Field(None, description="Full name of occupant (Passenger, etc.)")
    address: Optional[str] = Field(None, description="Occupant’s street address, city, state, ZIP")
    sex: Optional[str] = Field(None, description="M or F")
    age: Optional[int] = Field(None, description="Occupant’s age")
    injuries_reported: Optional[bool] = Field(False, description="Whether occupant was reported injured")
    # Additional occupant codes from columns (A, B, C...) can be stored if needed:
    occupant_code_fields: Optional[dict] = Field(
        default_factory=dict,
        description="Any occupant code fields (like A, B, C, etc.) that appear on the form"
    )

class DriverDetails(BaseModel):
    last_name: Optional[str]
    first_name: Optional[str]
    middle_initial: Optional[str]
    dob: Optional[str]
    sex: Optional[str] = Field(None, description="M or F")
    address: Optional[str] = Field(None, description="Street address, city, state, ZIP")
    phone: Optional[str]
    driver_license_number: Optional[str]
    driver_license_state: Optional[str]
    email: Optional[str]
    citation_number: Optional[str] = Field(None, description="Citation number if applicable")
    violation_code: Optional[str] = Field(None, description="Statute or code section (e.g., 42-4-1402 (2)(b))")
    primary_violation: Optional[str] = Field(None, description="Short description (e.g., Careless Driving)")

# ------------------------------------------------------------------------------
# 3. VEHICLE/TRAFFIC UNIT DETAILS
# ------------------------------------------------------------------------------

class TowedInfo(BaseModel):
    towed_code: Optional[str] = Field(None, description="00, 01, 02 from the form")
    towed_by: Optional[str]
    towed_to: Optional[str]

class InsuranceInfo(BaseModel):
    company_name: Optional[str]
    policy_number: Optional[str]
    expiration_date: Optional[str]

class VehicleDamage(BaseModel):
    damage_severity: Optional[str] = Field(None, description="Slight, Moderate, Severe, etc.")
    damage_area: Optional[str] = Field(None, description="Undercarriage, front bumper, etc.")
    # Potentially a list of impacted areas if needed

class VehicleInfo(BaseModel):
    unit_number: Optional[int] = Field(None, description="Traffic unit # (1, 2, etc.)")
    make: Optional[str]
    model: Optional[str]
    year: Optional[int]
    color: Optional[str]
    plate_number: Optional[str]
    plate_state: Optional[str]
    vin: Optional[str]
    body_type: Optional[str]
    vehicle_type_code: Optional[str] = Field(None, description="E.g., 09 = SUV, 05 = Passenger Car, etc.")
    vehicle_special_function: Optional[str] = Field(None, description="E.g. No Special Function, Towing, Police, etc.")
    direction_of_travel: Optional[str] = Field(None, description="E.g., North, South, East, West")
    vehicle_movement: Optional[str] = Field(None, description="E.g., Going Straight, Making U-Turn, etc.")
    roadway_speed_limit: Optional[int] = Field(None, description="Posted Speed Limit")
    estimated_vehicle_speed: Optional[int] = Field(None, description="Estimated speed at time of crash")
    driver_stated_speed: Optional[int] = Field(None, description="Driver-reported speed")
    driver_actions: Optional[List[str]] = Field(default_factory=list, description="List of driver contributing actions")
    driver_human_factors: Optional[List[str]] = Field(default_factory=list, description="List of driver human factors")
    damage: Optional[VehicleDamage] = None
    towed_info: Optional[TowedInfo] = None
    insurance: Optional[InsuranceInfo] = None
    # Additional fields for CMV (Commercial Motor Vehicle) details could be added here:
    #   cmv_carrier_name, dot_number, cargo_body_type, hazmat_info, etc.

class TrafficUnit(BaseModel):
    driver: Optional[DriverDetails]
    owner_name: Optional[str] = Field(None, description="If different from driver")
    insurance: Optional[InsuranceInfo]
    vehicle_info: VehicleInfo
    occupants: Optional[List[OccupantDetails]] = Field(default_factory=list)

# ------------------------------------------------------------------------------
# 4. MAIN POLICE REPORT MODEL
# ------------------------------------------------------------------------------
class ColoradoCrashReport(BaseModel):
    # High-level fields
    form_version: str = Field("DR 3447 (11/09/18)", description="Version from the form")
    agency_info: AgencyInfo
    road_location: RoadLocation
    crash_conditions: CrashConditions
    narrative: CrashNarrative
    # Basic stats
    number_killed: Optional[int] = 0
    number_injured: Optional[int] = 0
    total_vehicles: Optional[int] = 0
    # Possibly more from top page (e.g. Dist. #, time arrived, etc.)
    
    # If you have multiple “Traffic Unit” pages, store them in a list:
    traffic_units: List[TrafficUnit] = Field(default_factory=list)
    
    # Additional fields from the form
    case_status: Optional[str] = Field(None, description="E.g. AMENDED/SUPPL., if relevant")
    investigating_officer_signature: Optional[str] = Field(None, description="Officer’s signature detail")
    approved_by: Optional[str] = Field(None, description="Supervisor approval name")
    approved_id_number: Optional[str] = Field(None, description="Supervisor ID number")
    approved_date: Optional[date] = Field(None, description="Date approved")

