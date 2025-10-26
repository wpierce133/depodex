"""User/Case level data models.

These are the outermost data models that store information about the user's
cases and high-level metadata about the cases. It also contains indexing of
depositions associated with the cases. The data associated with cases is
stored in a separate table.
"""

import datetime
import uuid
from typing import Dict, List, Optional

from ddexsync.config import logger
from ddexsync.models.base import BaseModelPD
from ddexsync.models.constructors import (AttorneyID, AttorneyList, AttorneyPD,
                                          DeponentPD, LawFirmID, LawFirms,
                                          PartyList, PartyPD)
from ddexsync.models.gpt import CaseInfoPD
from pydantic import Field


class DepoID(DeponentPD):
    """Model for deposition ID data.

    It is initialized with many blank fields. The fields are filled in as
    the deposition is processed.

    Once a DepoID is created, it is used to store the deposition qa data,
    summary data, and executive summary data.
    """

    depo_hash: str = Field(
        default=None,
        description="Deposition ID.")
    created: datetime.datetime = Field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc),
        description="Creation timestamp.")
    modified: datetime.datetime = Field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc),
        description="Modification timestamp.")
    attorneys: List[int] = Field(
        default_factory=list,
        description="Attorney ID of those present at the deposition.")

    class Config:
        """Pydantic configuration for DeponentPD."""
        json_encoders = {
            datetime.datetime: lambda v: v.isoformat(),
        }

    @property
    def deponent(self) -> DeponentPD:
        """Return the deponent object."""
        return DeponentPD(
            first_name=self.first_name,
            middle_name=self.middle_name,
            last_name=self.last_name,
            suffix=self.suffix,
            salutation=self.salutation,
            depo_date=self.depo_date,
            deponent_party=self.deponent_party,
            deponent_overview=self.deponent_overview,
            deponent_tag=self.deponent_tag,
            deponent_association=self.deponent_association)

    def is_same_depo(self, other: 'DeponentPD') -> bool:
        """Check if two depositions are similar."""
        return self.matches(other)

    def get_depo_fn(self) -> str:
        """Return the deposition docx filename."""
        return f"{self.last_name}_{self.depo_date.strftime('%m-%d-%Y')}.docx"


class CaseDataPD(BaseModelPD):
    """Store Aggregate Case Information.

    The CaseDataPD is stored as an attribute in the `UserCaseAssociations`
    DynamoDB table. It provides a high-level overview of the case and
    references to the depositions associated with the case.

    When a user uploads a deposition, the case information is extracted from
    the intro section of the deposition. All of the user cases are loaded from
    dynamo DB to form the UserCases pydantic model. If it does, only
    new items are appended to the case data.
    """
    case_name: str = Field(
        default="Default Case",
        description="Full case name. John Doe v. Jane Doe")
    modified: datetime.datetime = Field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc),
        description="Modification timestamp.")
    abbrev_name: Optional[str] = Field(
        default=None,
        description="Abbreviated case name")
    state: Optional[str] = Field(
        default=None,
        description="State where case is filed")
    court: Optional[str] = Field(
        default=None,
        description="Name of the court")
    case_ref: Optional[str] = Field(
        default=None,
        description="Docket/case number (examples: No. 220401767, "
                    "D-101-CV-2019-00063)")
    parties: PartyList = Field(
        default_factory=PartyList,
        description="List of parties in the case.")
    law_firms: LawFirms = Field(
        default_factory=LawFirms,
        description="List of law firms in the case.")
    attorneys: AttorneyList = Field(
        default_factory=AttorneyList,
        description="List of attorneys present at the deposition.")
    depos: List[DepoID] = Field(
        default_factory=list,
        description="List of depositions.")
    case_id: uuid.UUID = Field(
        default_factory=lambda: uuid.uuid4(),
        description="Unique case ID."
    )

    class Config:
        """Pydantic configuration for CaseDataPD."""
        json_encoders = {
            uuid.UUID: lambda v: v.hex,
            datetime.datetime: lambda v: v.isoformat(),
        }

    def attorney_pds(self, depo_hash: str) -> List[AttorneyPD]:
        """Return list of attorney objects.

        This reconstructs the full attorney object, including
        the law firm and client representation, which are stored
        as indices in the AttorneyID object.
        """
        if len(self.depos) == 0:
            return None
        att_list = []
        for depo in self.depos:
            if depo.depo_hash == depo_hash:
                att_list.extend([x for x in self.attorneys
                                 if x.attorney_id in depo.attorneys])
                break

        attpd_list = []
        for att in att_list:
            assert isinstance(att, AttorneyID)
            att_clients = self.get_attorneys_client(att.attorney_id)
            att_firm = self.get_attorneys_firm(att.attorney_id)
            attpd = AttorneyPD(
                first_name=att.first_name,
                middle_name=att.middle_name,
                last_name=att.last_name,
                suffix=att.suffix,
                salutation=att.salutation,
                client_representation=att_clients.parties,
                email=att.email,
                firm_name=att_firm.firm_name,
                address=att_firm.address)
            attpd_list.append(attpd)
        return attpd_list

    def is_empty(self) -> bool:
        """Check if the case is empty."""
        return not any([
            isinstance(self.abbrev_name, str) and self.abbrev_name.strip(),
            isinstance(self.state, str) and self.state.strip(),
            isinstance(self.court, str) and self.court.strip(),
            isinstance(self.case_ref, str) and self.case_ref.strip(),
            bool(self.parties),
            bool(self.law_firms),
            bool(self.attorneys),
            bool(self.depos)
        ])

    def __eq__(self, other: 'CaseDataPD') -> bool:
        """Check if two cases are the same."""
        return self.case_id == other.case_id

    def get_attorneys_at_depo(self, depo: DepoID) -> AttorneyList:
        """Return the list of attorneys present at the deposition.

        Lookup the attorney ID from the attorney list in the case data.
        """
        return AttorneyList(attorneys=[
            att for att in self.attorneys
            if att.attorney_id in depo.attorneys])

    def get_attorneys_firm(self, att_id: int) -> Optional[LawFirmID]:
        """Return the law firm associated with the attorney."""
        for att in self.attorneys:
            if att.attorney_id == att_id:
                for firm in self.law_firms:
                    if att.law_firm_id == firm.firm_id:
                        return firm
        raise ValueError(
            f"Attorney {att_id} not found in firm list {self.law_firms}.")

    def get_attorneys_client(self, att_id: int) -> Optional[PartyList]:
        """Return the law firm associated with the attorney."""
        # att = self.law_firms[self.attorneys[att_id].law_firm_id].party_ids

        for att in self.attorneys:
            if att.attorney_id == att_id:
                for firm in self.law_firms:
                    if att.law_firm_id == firm.firm_id:
                        parties = PartyList(
                            parties=[x for x in self.parties
                                     if x.party_id in firm.party_ids])
                        if len(parties.parties) == 0:
                            raise ValueError(
                                f"No parties found for firm {firm}. "
                                f"Self parties={self.parties}")
                        return parties
        raise ValueError(
            f"Attorney {att_id} not found in firm list "
            f"{self.law_firms}.")

    def get_attorney_short_info(self, depo: DepoID) -> Dict[str, str]:
        """Return short form attorney info, like id, name, and client(s)."""
        atts = {"attorneys_present": []}
        for att in self.get_attorneys_at_depo(depo).attorneys:
            if not isinstance(att, AttorneyID):
                raise ValueError("Attorney list contains non-attorney data.")
            prty = self.get_attorneys_client(att.attorney_id)

            # logger.debug(f"Attorney: {att.full_name}")
            # logger.debug(f"Client(s): {prty.party_names()}")
            att_item = {
                "attorney_name": att.full_name,
                "attorney_id": att.attorney_id,
                "client(s)": prty.party_names()}
            atts["attorneys_present"].append(att_item)
        return atts

    def lookup_party(self, party: str) -> Optional[PartyPD]:
        """Return the party object by name."""
        return self.parties.closest_match(party)

    @classmethod
    def from_depo_hash(cls, depo_hash: str) -> Optional['CaseDataPD']:
        """Return the case object for the deposition."""
        for case in cls.parse_models():
            if not isinstance(case, CaseDataPD):
                raise ValueError("Case list contains non-case data.")
            for depo in case.depos:
                if depo.depo_hash == depo_hash:
                    return case
        return None

    def update_abbr_name(self, other: CaseInfoPD):
        """Update the abbreviated case name only if case name is shorter."""
        if not self.abbrev_name:
            logger.debug(f"Updating case name: {other.case.abbrev_name}")
            self.abbrev_name = other.case.abbrev_name
        elif other.case.abbrev_name:
            if len(other.case.abbrev_name) < len(self.abbrev_name):
                logger.debug(f"Updating case name: {other.case.abbrev_name}")
                self.abbrev_name = other.case.abbrev_name

    def update_state(self, other: CaseInfoPD):
        """Update the state only if not already present."""
        if not self.state:
            logger.debug(f"Updating state info: {other.case.state}")
            self.state = other.case.state

    def update_court(self, other: CaseInfoPD):
        """Update the court only if not already present."""
        if not self.court:
            logger.debug(f"Updating court info: {other.case.court}")
            self.court = other.case.court

    def update_case_ref(self, other: CaseInfoPD):
        """Update the case reference only if not already present."""
        if not self.case_ref:
            logger.debug(f"Updating case ref info: {other.case.case_ref}")
            self.case_ref = other.case.case_ref

    def add_depo(self, depo_hash: str,
                 other: CaseInfoPD) -> DepoID:
        """Add deposition to the case list.

        Make sure to only add depo after updating the case info with
        new data (attorneys, law firms, parties, etc.).
        """
        for depo in self.depos:
            if depo.depo_hash == depo_hash:
                return depo  # Return depo if already exists
        depo = DepoID(
            first_name=other.deponent.first_name,
            middle_name=other.deponent.middle_name,
            last_name=other.deponent.last_name,
            suffix=other.deponent.suffix,
            salutation=other.deponent.salutation,
            depo_date=other.deponent.depo_date,
            deponent_party=other.deponent.deponent_party,
            deponent_overview=other.deponent.deponent_overview,
            deponent_tag=other.deponent.deponent_tag,
            deponent_association=other.deponent.deponent_association,
            depo_hash=depo_hash,
            created=datetime.datetime.now(datetime.timezone.utc),
            modified=datetime.datetime.now(datetime.timezone.utc))

        # Find the index of the attorneys present at the new deposition.
        # Be sure to first update the case info with new attorney data
        # with 'update' method.
        new_depo_atts = []
        for att in other.attorneys:
            if not att.firm_name:
                continue
            att_id = self.attorneys.closest_match(att)
            if not att_id:
                att_id = AttorneyID(
                    first_name=att.first_name,
                    middle_name=att.middle_name,
                    last_name=att.last_name,
                    suffix=att.suffix,
                    salutation=att.salutation,
                    created=datetime.datetime.now(datetime.timezone.utc),
                    modified=datetime.datetime.now(datetime.timezone.utc),
                    law_firm_id=self.get_attorneys_firm(att).firm_id)
                self.attorneys.attorneys.append(att_id)

            new_depo_atts.append(att_id.attorney_id)

        # Get/Create case object associated with the deposition.
        # Add the attorney indicies to the DepoID object.
        depo.attorneys = new_depo_atts

        # Add the deposition to the current case list.
        self.depos.append(depo)
        return depo

    def upsert_law_firm(self, attorney: AttorneyPD) -> int:
        """Check if law firm that attorney is associated with
        is already in the case list. If not, add the attorney,
        and return the index of the law firm.

        This needs to be run before upserting attorney, to
        ensure that the AttorneyID is properly associated with
        and indexed law firm.
        """
        return self.law_firms.upsert(attorney, parties=self.parties)

    def upsert_attorney(self, attorney: AttorneyPD) -> int:
        """Check if attorney is in case list.

        If attorney exists, return in the index of the attorney.
        Otherwise, add the attorney to the case and return the index.
        """
        self.attorneys.upsert(attorney, self.law_firms)

    def upsert_party(self, party: PartyPD) -> int:
        """Upsert party to the PartyList object. This should be
        performed before upserting law firm and attorneys, so the
        party index can be properly associated with the law firm
        and attorney.
        """
        self.parties.upsert(party)

    def update(self, depo_hash: str,
               other: CaseInfoPD) -> DepoID:
        """Update the case information with new data.

        Returns True is case is the same.
        """
        self.update_abbr_name(other)
        self.update_state(other)
        self.update_court(other)
        self.update_case_ref(other)

        # Update the parties. Required before upserting law firms.
        for party in other.parties:
            self.upsert_party(party)

        for att in other.attorneys:
            if att.firm_name:
                print(f"FIRM NAME {att.firm_name}, {att.full_name}")
                self.upsert_law_firm(att)
                self.upsert_attorney(att)

        # Must add depo after updating the attorney index.
        new_depo = self.add_depo(depo_hash, other)
        self.modified = datetime.datetime.now(datetime.timezone.utc)
        return new_depo

    def lookup_attorney(self, attorney_name: str) -> Optional[AttorneyID]:
        """Lookup attorney by name or partial name."""
        return self.attorneys.closest_match(attorney_name)
