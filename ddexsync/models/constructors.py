"""Case data management for the Depodex system.

Every deposition must be associated with a case. This module provides
the data management for keeping case information up-to-date and consistent
with depositions as they are added to the case.

When updates are made to the case info, updates to attorney names stored
in the deposition folder are also made. This ensures that when the
deposition is viewed in the future, the attorney names are consistent.

When deposition exam attorney names are looked up by last name, the salutation
data is updated in both DepoID and CaseData objects if not previously defined.
"""
import datetime
import re
from typing import Dict, Iterable, List, Literal, Optional, Union

from ddexsync.config import logger
from ddexsync.models.base import BaseModelPD, Incrementer, StateName
from ddexsync.models.tactics import Tactic
from ddexsync.models.text import QAGroupPD
from fuzzywuzzy import fuzz, process
from pydantic import (BaseModel, EmailStr, Field, ValidationError,
                      ValidationInfo, computed_field, field_validator,
                      model_validator)

REMOVE_EXTRA_REFS = re.compile(r"\s*\([A-Z0-9\.\s]+\)\s*")


class OrgPD(BaseModelPD):
    """Organization Information."""

    name: str = Field(..., min_length=1)
    suffix: Optional[str] = Field(
        ..., description="Name suffix, such as Inc., LLC, etc."
    )
    abbrev_name: Optional[str] = Field(
        ..., description="An abbreviated name for the entity."
    )

    @model_validator(mode="after")
    def add_abbrev_name(self):
        if not self.abbrev_name:
            self.abbrev_name = self.name
        return self

    def update(self, other: 'OrgPD'):
        """Update missing fields or if shorted abbreviated name."""
        logger.debug(f"Updating OrgPD: {self.name}")
        if not self.suffix and other.suffix:
            logger.debug(f"Updating suffix from {self.suffix} to "
                         f"{other.suffix}")
            self.suffix = other.suffix
        if not self.abbrev_name and other.abbrev_name:
            logger.debug(f"Updating abbrev_name from {self.abbrev_name} to "
                         f"{other.abbrev_name}")
            self.abbrev_name = other.abbrev_name
        if len(self.abbrev_name) > len(other.abbrev_name):
            logger.debug(f"Updating abbrev_name from {self.abbrev_name} to "
                         f"{other.abbrev_name}")
            self.abbrev_name = other.abbrev_name
        return self


NAME_PARTS = re.compile(
    r"(?:(?P<salutation>M[Rr]|M[Ss]|D[Rr]\b)\.?\s*)?"
    r"(?:(?P<first_name>[A-Za-z\']+)\s*)"
    r"?(?:(?P<middle_partial>[A-Za-z]\.)\s*"
    r"|(?P<middle_full>[A-Za-z\']{2,})\s*)"
    r"?(?P<last_name>\b[A-Za-z\']{2,}\b)"
    r"(?:\,\s+(?P<suffix>[A-Za-z\.]{2,})*)?")


class PersonPD(BaseModelPD):
    """Person Information."""

    first_name: str = Field(..., min_length=2)
    middle_name: Optional[str] = Field(None)
    last_name: str = Field(..., min_length=2)
    suffix: Optional[str] = Field(
        None, description=("Name suffix, such as Jr., Sr., III, Ph.D., "
                           "Esq., etc.")
    )
    salutation: Optional[str] = Field(
        None, description=(
            "Salutation, such as Mr., Ms., Dr., etc. First evaluate name for "
            "suffix associated with Dr. or any obvious hint in the name., "
            "otherwise infer Mr. or Ms. in the case of non-gender neutral "
            "names. For example it if obvious Mark is more likely than not "
            "'Mr.' and in cases of gender neutral names, read the text to "
            "see if you can infer... For example, `Good Morning Mr. Smith`. "
            "Only leave blank if there is no way to infer more probable than"
            " not."))

    @field_validator("salutation", "first_name", "middle_name", "last_name",
                     "suffix", mode="before")
    def to_title_case(cls, value: str):  # noqa: N805
        """Convert the name parts to title case."""
        if value:
            return value.title()
        return value

    @field_validator("last_name", mode="before")
    def validate_last_name(cls, value, info: 'ValidationInfo'):  # noqa: N805
        """Validate and correct last name, middle name, and suffix."""
        logger.debug(f"Validating last name: {value}")
        middle_name = info.data.get("middle_name")
        if "," in value:
            parts = value.split(",", 1)
            last_name = parts[0].strip()
            suffix = parts[1].strip()
            if middle_name and suffix:
                logger.debug(
                    f"Middle name and suffix provided with a comma. "
                    f"Middle name: {middle_name}, Suffix: {suffix}")
                raise ValidationError(
                    "Middle name and suffix are both provided with a comma "
                    "in the last name. Please check the name fields."
                )
            if not middle_name and suffix:
                logger.debug(f"Setting suffix: {suffix}")
                info.data["suffix"] = suffix
            return last_name
        return value

    @computed_field(return_type=str)
    def formal_name(self):
        """Return the full name with salutation and name suffix."""
        if isinstance(self.salutation, str):
            self.salutation = self.salutation.title()
        return (
            f"{self.salutation or ''} {self.last_name} "
            f"{self.suffix or ''}".strip()
        )

    @computed_field(return_type=str)
    def full_name(self) -> str:
        """Return the full name of the person."""
        first_name = self.first_name or ""
        middle_name = f" {self.middle_name}" if self.middle_name else ""
        last_name = self.last_name or ""
        suffix = f", {self.suffix}" if self.suffix else ""
        salutation = ""
        if isinstance(self.salutation, str):
            salutation = self.salutation.title()
        return (
            f"{salutation or ''} {first_name}{middle_name} "
            f"{last_name}{suffix}".strip()
        )

    @computed_field(return_type=str)
    def full_name_no_salutation(self) -> str:
        """Return the full name of the person without salutation."""
        first_name = self.first_name or ""
        middle_name = f" {self.middle_name}" if self.middle_name else ""
        last_name = self.last_name or ""
        suffix = f", {self.suffix}" if self.suffix else ""
        return (
            f"{first_name}{middle_name} "
            f"{last_name}{suffix}".strip()
        )

    def custom_name(self, salutation: bool = False, first: bool = True,
                    middle: bool = False, last: bool = True,
                    suffix: bool = True) -> str:
        """Create name based on flags."""
        salutation = f"{self.salutation.title()} " if salutation else ""
        first_name = self.first_name if first else ""
        middle_name = f" {self.middle_name}" if middle else ""
        last_name = self.last_name if last else ""
        suffix = f", {self.suffix}" if suffix else ""

        return (f"{salutation}{first_name}{middle_name} "
                f"{last_name}{suffix}".strip())

    def find_closest_person(self, people: List['PersonPD'],
                            thresh: int = 80) -> 'PersonPD':
        """Find the closest person in the list.

        If no match found, return the person.
        """
        prsns = [p.full_name for p in people]
        mat = process.extractOne(self.full_name, prsns, score_cutoff=thresh)
        if mat:
            return people[prsns.index(mat[0])]
        return None

    def name_parts(self):
        return NAME_PARTS.match(self.full_name)

    def first_last_fuzz(self,
                        name: Union[str, 'AttorneyPD', 'PersonPD']) -> int:
        if isinstance(name, str):
            mat = NAME_PARTS.match(name).groupdict()

            first_name = mat['first_name']
            last_name = mat['last_name']
        elif isinstance(name, (AttorneyID, AttorneyPD)):
            first_name = name.first_name
            last_name = name.last_name
        if not self.first_name[0] == first_name[0]:
            return 0
        return fuzz.ratio(self.last_name, last_name)

    def fuzz_ratio(self, name: str) -> int:
        """Fuzz ratio for given string name and person name.

        Attempts to match the format of the name to the given string name.
        """
        my_comps = {k: v for k, v in self.name_parts().groupdict().items()
                    if v}
        nm_comps = {k: v for k, v in NAME_PARTS.match(name).groupdict().items()
                    if v and k in my_comps}
        my_comps2 = {k: v for k, v in my_comps.items() if k in nm_comps}

        nm1 = " ".join(list(my_comps2.values())).lower()
        nm2 = " ".join(list(nm_comps.values())).lower()
        logger.debug(f"Comparing {nm1} to {nm2}")

        return fuzz.ratio(nm1, nm2)

    def __str__(self):
        """Return the full name of the person."""
        return self.full_name

    def update(self, other: Union['AttorneyPD', 'PersonPD']):
        """Update only fields that are missing incomplete middle name."""
        if not self.middle_name and other.middle_name:
            self.middle_name = other.middle_name
        if not self.suffix and other.suffix:
            self.suffix = other.suffix
        if not self.salutation and other.salutation:
            self.salutation = other.salutation
        if not self.middle_name and isinstance(other.middle_name, str):
            self.middle_name = other.middle_name
        if (isinstance(self.middle_name, str)
                and isinstance(other.middle_name, str)
                and len(self.middle_name) < len(other.middle_name)):
            self.middle_name = other.middle_name
        return self

    @classmethod
    def group_people(cls, people: List['PersonPD'],
                     thresh: int = 80) -> 'PersonPD':
        """Create PersonPD instance with most consistent values from list."""
        def func(a: 'PersonPD', b: 'PersonPD') -> bool:
            return (fuzz.ratio(a.full_name.lower(),
                               b.full_name.lower()) > 80)
        return cls.find_best_values(people, func, thresh)


# Attorney Info Schema
class PartyPD(BaseModelPD):
    """Party Information."""

    person_org: Literal['person', 'organization'] = Field(
        ..., description="Entity type (person or organization)")
    identity: Union[PersonPD, OrgPD] = Field(
        ..., description="Name of the party or organization")
    type: Literal[
        'plaintiff', 'defendant', 'third-party-plaintiff',
        'third-party-defendant', 'counter-plaintiff', 'counter-defendant',
        'cross-plaintiff', 'cross-defendant', 'amicus-curiae', 'intervener',
        'non-party', 'petitioner', 'respondent', 'appellant', 'appellee',
        'guardian-ad-litem'] = Field(
        ..., description="Type of party in the case")

    @field_validator('person_org', mode='before')
    def validate_person_org(cls, v):  # noqa: N805
        """Fuzz match person_org to 'person' or 'organization'."""
        allowed_entities = ["person", "organization"]
        match, score = process.extractOne(v, allowed_entities)
        if score >= 90:
            logger.debug(f"Matched person_org to {match}")
            return match
        return "organization"  # Default to 'organization' if not clear

    @field_validator('identity', mode='before')
    def validate_identity(cls, v, info: ValidationInfo):  # noqa: N805
        """Validate that identity matches person_org type."""
        person_org = info.data.get("person_org")
        identity = v

        if person_org == "person" and isinstance(identity, OrgPD):
            # Attempt to parse OrgPD into PersonPD
            name_parts = identity.name.split()
            if len(name_parts) >= 2:
                parsed_identity = PersonPD(
                    first_name=name_parts[0], last_name=name_parts[-1]
                )
                return parsed_identity
            raise ValidationError("Invalid entity type for person.")

        if person_org == "organization" and isinstance(identity, PersonPD):
            # Convert PersonPD into OrgPD
            combined_name = identity.full_name
            parsed_identity = OrgPD(name=combined_name)
            return parsed_identity
        return v

    @computed_field(return_type=str)
    def type_abbrev(self) -> str:
        """Return the abbreviated form of party type."""
        return {
            "plaintiff": "Pltf",
            "defendant": "Def",
            "third-party-plaintiff": "TPP",
            "third-party-defendant": "TPD",
            "counter-plaintiff": "CP",
            "counter-defendant": "CD",
            "cross-plaintiff": "XP",
            "cross-defendant": "XD",
            "amicus-curiae": "AC",
            "intervener": "Int",
            "non-party": "NP",
            "petitioner": "Pet",
            "respondent": "Resp",
            "appellant": "App",
            "appellee": "Apl",
            "guardian-ad-litem": "GAL"
        }[self.type]

    @computed_field(return_type=str)
    def party_and_name(self) -> str:
        """Return `party`, `name`.

        This is used for client representation in the attorney object.

        If party is a person, then first and last name, suffix used.
        (Plaintiff John Doe, Jr.)
        If party is an organization, then abbreviated name is used.
        (Defendant, Acme Corp.) instead of (Defendant, Acme Corporation)
        """
        if self.person_org == "person":
            client_name = self.identity.custom_name(
                salutation=False, first=True, middle=False, last=True,
                suffix=True)
            return f"{self.type_abbrev.title()}, {client_name.title()}"
        return (f"{self.type_abbrev.title()}, "
                f"{self.identity.abbrev_name.title()}")

    @classmethod
    def group_parties(cls, prtys: Iterable[List['PartyPD']],
                      thresh: int = 80) -> 'PartyPD':
        """Aggregate and group similar parties across sets."""
        def func(a: 'PartyPD', b: 'PartyPD') -> bool:
            return fuzz.ratio(a.name().lower(), b.name().lower()) > thresh
        return cls.find_best_values(prtys, func)

    def name(self) -> str:
        """Return the name of the party.

        If the party is a person, return the full name.
        If the party is an organization, return the name.
        """
        if self.person_org == "person":
            return self.identity.full_name
        return self.identity.name

    def abbrev_name(self) -> str:
        """Return the abbreviated name of the party."""
        if self.person_org == "person":
            return self.identity.last_name
        return self.identity.abbrev_name or self.identity.name

    def fuzz(self, other: str) -> int:
        """Fuzz ratio for given string name and party name."""
        return fuzz.ratio(self.name().lower(), other.lower())

    def fuzz_partial(self, other: str) -> int:
        """Fuzz ratio for given string name and party name."""
        return fuzz.partial_ratio(self.name().lower(), other.lower())

    def is_similar(self, other: 'PartyPD') -> bool:
        """Check if two parties are similar."""
        similarity = self.fuzz(other.name())
        logger.debug(f"Checking similarity: {self.name()} vs {other.name()}, "
                     f"Ratio: {similarity}")
        return similarity > 80

    def short_form(self) -> Dict[str, str]:
        """Return party 'name' and 'party'"""
        return {"name": self.name(), "party": self.type}


class AttorneyPD(PersonPD):
    """Attorney Information."""

    client_representation: List[PartyPD] = Field(
        ...,
        description=(
            "Client(s) attorney  representing (plaintiff, defendant, etc.)"))
    email: Optional[EmailStr] = Field(
        default=None,
        description="Email address of the attorney (if provided)."
    )
    firm_name: Optional[str] = Field(
        default=None,
        description="Name of the law firm (if provided)."
    )
    address: Optional[str] = Field(
        default=None,
        description="Law firm address (if provided).")

    @computed_field(return_type=str)
    def full_name_with_client(self) -> str:
        """Full name; append client rep only if present."""
        name_str = self.formal_name
        cr = self.client_representation or []
        first = next((c for c in cr if c is not None), None)
        if not first:
            return name_str
        ptys = ', '.join(
            c.abbrev_name() for c in cr if c is not None
        )
        return f"{name_str} ({first.type_abbrev}, {ptys})"

    def find_closest_party(self, party_list: List[PartyPD],
                           cutoff: int = 80) -> PartyPD:
        """Find the closest party in the list.

        If no match found, party is set to the client representation.
        """
        mat = process.extractOne(
            query=self.full_name,
            choices=party_list,
            score_cutoff=cutoff)
        if mat:
            return mat[0]
        return self.client_representation

    def short_form(self) -> Dict[str, str]:
        """Return attorney's 'name' (full name) and 'client' (client name)."""
        return {
            "name": self.full_name,
            "clients": [c.short_form()
                        for c in self.client_representation]}


class DeponentPD(PersonPD):
    """Deponent Information."""

    depo_date: datetime.date = Field(..., description="Date of deposition.")
    deponent_overview: Optional[str] = Field(
        default=None,
        description=("A brief overview of who the deponent is and their "
                     "association with the case (if known)."))
    deponent_tag: Optional[str] = Field(
        default=None,
        description="A two to four word tag describing the deponent's "
        "relation to the case (examples: Terex Manager, Defense Engineer "
        "Expert, etc.).",
    )
    deponent_party: Optional[str] = Field(
        default=None,
        description=("Party associated with the deponent. If an expert "
                     "witness, list as the party they were retained by "
                     "(if known)..")
    )
    deponent_association: Optional[str] = Field(
        default=None,
        description=("Association with the deponent party. (e.g. Plaintiff's "
                     "Medical Expert, Manager of XYZ Corp.)")
    )

    class Config:
        """Pydantic configuration for DeponentPD."""
        json_encoders = {
            datetime.date: lambda v: v.isoformat(),
        }

    @computed_field(return_type=str)
    def name_tag(self) -> str:
        """Get the deponent name with tag."""
        if self.deponent_tag is not None:
            test_tag = f"{self.full_name} ({self.deponent_tag})"
            if isinstance(self.deponent_party, str):
                longer_tag = (f"{self.full_name} ({self.deponent_tag} "
                              f"- {self.deponent_party})")
                if len(longer_tag) > 100:
                    return test_tag
                else:
                    return longer_tag
            else:
                return test_tag

        return f"{self.full_name}".strip()

    @field_validator('deponent_tag', mode='before')
    def validate_deponent_tag(cls, value: Union[str, List[str]]):
        """Convert deponent_tag to list if string."""
        if isinstance(value, list):
            return " ".join(value)
        return value

    def depo_alias(self) -> str:
        """Return the folder name for the deponent."""
        return (f"{self.last_name}_{self.first_name}_"
                f"({self.depo_date.strftime('%m-%d-%Y')})")

    def matches(self, other: 'DeponentPD') -> bool:
        """Check if two deponent-deposition are the same."""
        if other.depo_date == self.depo_date:
            if self.fuzz_ratio(other.full_name) > 80:
                return True
        return False

    def short_form(self) -> Dict[str, str]:
        """Return just 'deponent' (full name) and 'depo_date'."""
        return {"deponent": self.full_name,
                "depo_date": self.depo_date.strftime('%m-%d-%Y')}


class CasePD(BaseModelPD):
    """Case Information."""

    name: str = Field(
        ...,
        description="<Plaintiffs> v. <Defendants>"
    )
    abbrev_name: Optional[str] = Field(
        default=None,
        description=(
            "Abbreviated case name, first plaintiff v. first "
            "defendant, [et. al if multiple defendants] (example: "
            "Smith v. Jones, et. al.)")
    )
    state: Optional[str] = Field(
        default=None,
        description="State where case is filed")
    court: Optional[str] = Field(
        default=None,
        description="Name of the court")
    case_ref: Optional[str] = Field(
        default=None,
        description="Docket/case number (examples: No. 220401767, "
        "D-101-CV-2019-00063)",
    )

    @field_validator('state', mode='before')
    def validate_and_convert_state(cls,  # noqa: N805
                                   value: Union[str, List[str]]
                                   ) -> Optional[str]:
        """Validate and convert state to StateName enum or None."""
        if value is None:
            return None

        # If value is a list, we should process each element
        if isinstance(value, list):
            # Assume first element is the target value
            value = value[0]

        value = value.strip().lower()
        for state in StateName:
            if value == state.value.lower():
                return state.name
        try:
            state_abbr = StateName[value.upper()]
            return state_abbr.name
        except KeyError:
            return None

    class Config:
        """Ensure enum values are used in serialization."""

        use_enum_values = True

    def short_form(self) -> Dict[str, str]:
        """Return the 'case_name' (abbreviated)."""
        return {"case_name": self.abbrev_name}


class PartyID(PartyPD):
    """Case Info PartyID Object.

    This object is assigned a party_id that can be referenced
    by other objects.
    """

    party_id: Optional[int] = Field(
        default_factory=lambda: Incrementer.get(PartyID),
        description="Index of the party."
    )


class PartyList(BaseModel):
    """Model for a list of parties."""

    parties: List[PartyPD] = Field(
        default_factory=list,
        description="List of parties.")

    def __iter__(self):
        """Iterate over the parties."""
        return iter(self.parties)

    def __len__(self) -> int:
        """Return the length of the list."""
        return len(self.parties)

    def __getitem__(self, ind: Union[slice, int, PartyID]
                    ) -> Union[PartyID, 'PartyList']:
        """Get a party by index."""
        if isinstance(ind, PartyID):
            return ind
        if isinstance(ind, int):
            for party in self.parties:
                if party.party_id == ind:
                    return party
        elif isinstance(ind, slice):
            return PartyList(self.parties[ind])

    def append(self, party: PartyPD):
        """Append a party to the list."""
        self.parties.append(party)

    def closest_match(self, it: Union[str, PartyPD, PartyID]
                      ) -> Optional[PartyID]:
        """Find the closest party in the list."""
        best_match = None
        best_score = 0
        if isinstance(it, (PartyPD, PartyID)):
            it = it.name()
        for nm in self.parties:
            sc_1 = nm.fuzz(it)
            sc_2 = fuzz.ratio(nm.abbrev_name(), it)
            sc_3 = fuzz.ratio(nm.party_and_name, it)
            sc = max(sc_1, sc_2, sc_3)
            if sc > best_score:
                best_match = nm
                best_score = sc
        if best_score > 80:
            return best_match
        return None

    def upsert(self, new: PartyPD) -> bool:
        """Update or append a party to the list.

        Returns True if party exists, False if party is new.
        """
        existing = self.closest_match(new)
        if isinstance(existing, PartyID):
            return existing

        logger.debug(f"Adding new party {new.name()} to case.")
        party_id = PartyID(
            person_org=new.person_org,
            identity=new.identity,
            type=new.type,
            party_id=len(self.parties)
        )
        self.parties.append(party_id)

    def party_names(self):
        """Return the list of party names."""
        return [p.name() for p in self.parties]

    def lookup_party(self,
                     party: Union[str, PartyPD]) -> Optional[PartyID]:
        """Find a party in the list.

        After lookup of attorney's, if new attorney, lookup party.
        """
        pnames = [pname.lower() for pname in self.party_names()]

        if isinstance(party, PartyPD):
            party = party.name().lower()
        mat = process.extractOne(party, pnames,
                                 score_cutoff=80)
        if mat:
            for p in self.parties:
                if p.name().lower() == mat[0]:
                    logger.debug(
                        f"Found matching party {p} for PartyPD {party}.")
                    return p
        return None


class LawFirmID(BaseModelPD):
    """Law Firm Identification."""

    firm_id: int = Field(
        default_factory=lambda: Incrementer.get(LawFirmID),
        description="Law Firm ID."
    )
    firm_name: str = Field(
        ...,
        description="Name of the law firm.")
    address: Optional[str] = Field(
        None,
        description="Address of the law firm.")
    party_ids: List[int] = Field(
        default_factory=list,
        description="Party ID.")

    def update(self, attorney: AttorneyPD, parties: 'PartyList'):
        """Update the law firm with attorney information."""

        if not self.address and attorney.address:
            logger.debug(
                f"Adding previously missing law firm address from {attorney}.")
            self.address = attorney.address

        if not self.party_ids:
            for att_client in attorney.client_representation:
                party = parties.lookup_party(att_client)
                if party:
                    logger.debug(f"Assigning party {party} to law firm.")
                    self.party_ids.append(party.party_id)


class LawFirms(BaseModelPD):
    """Law firms."""

    firms: List[LawFirmID] = Field(
        default_factory=list,
        description="List of law firms.")

    def __iter__(self):
        """Iterate over the law firms."""
        return iter(self.firms)

    def __len__(self):
        """Return the length of the list."""
        return len(self.firms)

    def __getitem__(self, ind: Union[slice, int, LawFirmID]
                    ) -> Union[LawFirmID, 'LawFirms']:
        """Get a law firm by index."""
        if isinstance(ind, LawFirmID):
            return ind
        if isinstance(ind, int):
            for firm in self.firms:
                if firm.firm_id == ind:
                    return firm
        elif isinstance(ind, slice):
            return LawFirms([firm for firm in self.firms
                             if firm.firm_id in ind])

    def append(self, firm: LawFirmID):
        """Append a law firm to the list."""
        firm.firm_id = len(self.firms)
        self.firms.append(firm)

    def firm_names(self) -> List[str]:
        """Return the list of law firm names."""
        return [f.firm_name for f in self.firms]

    def lookup_id(self, attorney: AttorneyPD) -> Optional[LawFirmID]:
        """Find a law firm in the list.

        After lookup of attorney's, if new attorney, lookup law firm.
        """
        # logger.debug(f"Looking up law firm for attorney {attorney}.")
        fnames = self.firm_names()
        print(f"{attorney.firm_name}")

        try:
            mat = process.extractOne(attorney.firm_name, fnames,
                                     scorer=fuzz.partial_ratio,
                                     score_cutoff=90)
        except Exception as e:
            logger.error("Error matching attorney firm name with firm list.")
            print(f"Attorney Firm {attorney.firm_name}, Firm names: {fnames}")
            raise e

        if mat:
            for firm in self.firms:
                if firm.firm_name == mat[0]:
                    # If firm name abbreviated, apply full name (if provided).
                    if len(firm.firm_name) < len(attorney.firm_name):
                        firm.firm_name = attorney.firm_name
                    logger.debug(
                        f"Found matching law firm {firm} for attorney "
                        f"{attorney}.")
                    return firm
        logger.debug(f"No matching law firm found for attorney {attorney}.")
        return None

    def upsert(self, attorney: AttorneyPD, parties: 'PartyList'):
        """Find the best matching law firm for the attorney."""
        fnames = self.firm_names()

        if len(fnames) > 0:
            existing_firm = self.lookup_id(attorney)
            if existing_firm:
                # print(f"Updating existing law firm {existing_firm}.")
                logger.debug(
                    f"Updating existing law firm {existing_firm}.")
                existing_firm.update(attorney, parties)
                return

        party_ids = []
        for att_client in attorney.client_representation:
            party = parties.lookup_party(att_client)
            if party:
                party_ids.append(party.party_id)

        firm = LawFirmID(
            firm_id=len(self.firms),
            firm_name=attorney.firm_name,
            address=attorney.address,
            party_ids=party_ids)
        logger.debug(f"Added new law firm {firm}.")
        self.append(firm)


class AttorneyID(PersonPD):
    """List of attorneys present at the deposition."""

    attorney_id: int = Field(
        default_factory=lambda: Incrementer.get(AttorneyID),
        description="Attorney ID.")
    law_firm_id: int = Field(
        ...,
        description="Law Firm ID.")
    email: Optional[str] = Field(
        None,
        description="Email address of the attorney.")

    def is_similar(self, other: Union['AttorneyID', AttorneyPD]) -> bool:
        """Check if two attorneys are similar."""
        return fuzz.ratio(
            self.full_name.lower(), other.full_name.lower()) > 80

    def fill_in(self, other: Union['AttorneyID', AttorneyPD]):
        """Aggregate two attorneys.

        Add missing fields if other has them.
        """
        if self.is_similar(other):
            if not self.email and other.email:
                self.email = other.email
            if not self.firm_name and other.firm_name:
                self.firm_name = other.firm_name
            if not self.address and other.address:
                self.address = other.address


class AttorneyList(BaseModelPD):
    """Model for a list of attorneys."""

    attorneys: List[AttorneyID] = Field(
        default_factory=list,
        description="List of attorneys.")

    def __iter__(self):
        """Iterate over the attorneys."""
        return iter(self.attorneys)

    def __len__(self) -> int:
        """Return the number of attorneys."""
        return len(self.attorneys)

    def __getitem__(self, ind: Union[slice, int, AttorneyID]
                    ) -> Union[AttorneyID, List[AttorneyID]]:
        """Get an attorney by index."""
        if isinstance(ind, AttorneyID):
            for att in self.attorneys:
                if att.attorney_id == ind.attorney_id:
                    return att
        if isinstance(ind, int):
            for att in self.attorneys:
                if att.attorney_id == ind:
                    return att
        elif isinstance(ind, slice):
            return [att for att in self.attorneys if att.attorney_id in ind]

    def closest_match(self, it: Union[str, AttorneyPD, 'AttorneyID'],
                      thresh: int = 65
                      ) -> Optional['AttorneyID']:
        """Find the closest attorney in the list.

        If match found, return the matching AttorneyID.
        If no match found, return None.
        """
        if not isinstance(it, (str, AttorneyPD, AttorneyID)):
            raise ValueError(
                f"closest_match requires a string, AttorneyPD, or AttorneyID"
                f" input, (value: {it} type: {type(it)})")
        best_match = None
        best_score = 0
        if isinstance(it, (AttorneyPD, AttorneyID)):
            it = it.full_name
        for att in self.attorneys:
            if isinstance(att, int):
                logger.error(
                    f"AttorneyID is an int. att={att} "
                    f"self.attorneys={self.attorneys}")
                self.attorneys[att] = self[att]
            logger.debug(f"Comparing: {att} with {it}")
            sc = att.fuzz_ratio(it)
            # sc = att.first_last_fuzz(it)
            if sc > best_score:
                best_match = att
                best_score = sc
        if best_score > thresh:
            return best_match
        return None

    def upsert(self, attorney: AttorneyPD,
               law_firms: LawFirms):
        """Update or append an attorney to the list."""
        res = self.closest_match(attorney)
        if isinstance(res, AttorneyID):
            logger.debug(f"Updating existing attorney {res}.")
            self[res].update(attorney)
        else:
            new_att = AttorneyID(
                first_name=attorney.first_name,
                middle_name=attorney.middle_name,
                last_name=attorney.last_name,
                suffix=attorney.suffix,
                salutation=attorney.salutation,
                attorney_id=len(self.attorneys),
                law_firm_id=law_firms.lookup_id(attorney).firm_id,
                email=attorney.email)
            self.attorneys.append(new_att)


class ExamRangePD(BaseModelPD):
    """Represents the range of qaids for a depo exam.

    When depo is paresed, the attorney last name and saluation are
    used to create an ExamRangePD object. When case info is populated,
    and attorney's are identified in the case, the attorney_id is
    then populated.
    """

    exam_seq: int = Field(
        default_factory=lambda: Incrementer.get(ExamRangePD),
        description="Exam Sequence ID"
    )
    attorney_last_name: str = Field(
        default="",
        description="Attorney Name"
    )
    attorney_salutation: str = Field(
        default="Attorney",
        description="Attorney Salutation"
    )
    qaid_start: int = Field(
        default=None,
        description="Start Question ID"
    )
    qaid_end: int = Field(
        default=None,
        description="End Question ID"
    )
    attorney_id: Optional[AttorneyPD] = Field(
        default=None,
        description="Attorney ID"
    )

    @property
    def attorney_name(self) -> str:
        """Return the attorney name."""
        if self.attorney_id:
            return self.attorney_id.full_name
        return f"{self.attorney_salutation} {self.attorney_last_name}"

    def slice_qas(self, all_qas: QAGroupPD) -> QAGroupPD:
        """Return the slice of qas for the exam range."""
        return all_qas[self.qaid_start:self.qaid_end]

    def contains(self, qaid: int) -> bool:
        """Return True if the qaid is in the exam range."""
        return self.qaid_start <= qaid <= self.qaid_end


class ExhibitMarkup(BaseModelPD):

    markup_type: str = Field(
        ...,
        description="Type of markup, 'Highlight', 'Circle', 'Square', etc."
    )
    markup_meaning: str = Field(
        ...,
        description="Briefly describe what the deponent is marking."
    )
    markup_color: Optional[str] = Field(
        None,
        description="Color of marking, if provided."
    )


class ExhibitFeature(BaseModelPD):
    """Represents a single quote, figure, or part of a document."""

    description: str = Field(
        ...,
        description=("Description of the feature of discussion, such as a "
                     "single quote, a line item, figure, chart, that is "
                     "subject of discussion")
    )
    page_ref: Optional[str] = Field(
        None,
        description=("Page/Marking/Title identifier that directs deponent to "
                     "a specific page in a multipage document, if applicable."
                     )
    )
    markup: Optional[ExhibitMarkup] = Field(
        None,
        description=("Describe any markups made by deponent that describe "
                     "the subject feature")
    )


# Summary Schema
class ExhibitPD(BaseModelPD):
    """Exhibit Information."""

    id: str
    description: str = Field(
        ...,
        description="Brief description of the exhibit."
    )
    qaids: List[int] = Field(
        ...,
        description="List of qaid where there is dicussion of exhibit."
    )
    context: str = Field(
        ...,
        description=("Summary of how the exhibit is used in deposition, and "
                     "any context/significance to the case.")
    )
    features: List[ExhibitFeature] = Field(
        default_factory=list,
        description=("A list of specific features, such as quotes, figures, "
                     "markings, etc. on the exhibit that are discussed, "
                     "if any.")
    )
    source: Optional[str] = Field(
        None,
        description=("Source of the exhibit, if provided by the attorney.")
    )


class TimelineReference(BaseModelPD):
    """Reference to dates or times."""

    description: str = Field(
        ...,
        description="Significance of the date and/or time."
    )
    day_of_accident: bool = Field(
        False,
        description="If time is provided related to day of accident.")
    date_ref: Optional[datetime.date] = Field(
        ..., description="Specific date referenced, if not day of accident.")
    time_ref: Optional[datetime.time] = Field(
        ..., description="Specific time that is referenced, if any."
    )


class SummaryItemPD(BaseModelPD):
    """QA Chunk Summary."""

    attorney_name: str = Field(
        ...,
        description="Attorney Name."
    )
    summary_chunk_id: int = Field(
        ...,
        description="Provided summary chunk ID."
    )
    summary: str = Field(
        ...,
        description="Summary of the chunk or subchunk.")
    start_qaid: int = Field(
        ...,
        description="Reference to first qaid summary based on.",)
    end_qaid: int = Field(
        ...,
        description="Reference to last qaid summary based on.",
    )
    exhibits: List[ExhibitPD] = Field(
        default_factory=list,
        description="Exhibits mentioned, if any."
    )
    timeline_refs: List[TimelineReference] = Field(
        default_factory=list,
        description="Date and/or time references provided by deponent."
    )
    keywords: Optional[List[str]] = Field(
        default=None,
        description="One to three keywords"
    )
    tactic: Optional[Tactic] = Field(
        default=None,
        description=("Primary tactic used by the attorney, if it was more "
                     "probable (>=5/10 confidence) than not being used.")
    )
    background_info: Optional[str] = Field(
        default=None,
        derscription=("If deposition qas contain anything related to accident background, accident sequence.")
    )

    def __len__(self):
        return self.end_qaid - self.start_qaid + 1

    def __lt__(self, other: 'SummaryItemPD'):
        return self.start_qaid < other.start_qaid

    def get_qaid_range(self, all_qas: QAGroupPD) -> QAGroupPD:
        """Get original QAGroupPD from start_qaid and end_qaid."""
        return all_qas[self.start_qaid:self.end_qaid + 1]

    def get_overlap(self, other: 'SummaryItemPD'
                    ) -> Optional[range]:
        """Get the overlap between two SummaryItemPD."""
        if (self.start_qaid > other.end_qaid
                or self.end_qaid < other.start_qaid):
            return None
        return range(
            max(self.start_qaid, other.start_qaid),
            min(self.end_qaid, other.end_qaid) + 1)

    @field_validator("summary", mode="before")
    def validate_summary(cls, value: str) -> str:
        """Ensure the summary is not empty."""
        value = REMOVE_EXTRA_REFS.sub("", value)
        return value

    @model_validator(mode="after")
    def check_order(self):
        """Check if start_qaid is valid."""
        end_qaid = self.end_qaid
        start_qaid = self.start_qaid

        if start_qaid > end_qaid:
            self.start_qaid = end_qaid
            self.end_qaid = start_qaid
        return self


class TopicDetailPD(BaseModelPD):
    """Topic Detail Information."""

    topic: str = Field(
        ...,
        description=(
            "Meaningful document topic. Attorneys will jump around at times"
            "and you are not expected to capture every minute disparity. "
            "Simply aim to organize the topics the best captures the essense "
            "of a particular section of the deposition. Chosen topics should "
            "provide insight to how the attorney structured the examination."
            "Aim to reproduce the outline the attorney had written on their "
            "legal pad. The topics will be used to structure examinations and "
            "build a table of contents for the deposition. Therefore, it is "
            "important to choose topics that are not overly broad or overly "
            "specific (think of a chapter, not a paragraph)."))
    summary: str = Field(
        ...,
        description="Summary of the topic")
    start_qaid: int = Field(
        ...,
        description="Start of qaids for the topic.")
    end_qaid: int = Field(
        ...,
        description="End of qaids for the topic.")
    keywords: List[str] = Field(
        ...,
        description="Keywords for the topic")

    def contains(self, qaid: int) -> bool:
        """Return True if the qaid is in the topic range."""
        return self.start_qaid <= qaid <= self.end_qaid
