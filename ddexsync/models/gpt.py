
"""Transcript Base Model.

The transcript base model represents the structure of a transcript.
It includes an intro, a list of qa segments, and indexes of exams.
"""
import asyncio
import datetime
import json
from copy import deepcopy
from enum import Enum
from pathlib import Path
import traceback
from traceback import format_exc
from typing import Any, Coroutine, Dict, List, Literal, Optional, Union

from ddexsync.config import Config, logger
from ddexsync.models.base import (BaseModelPD, Incrementer, compact_schema,
                                  create_hash)
from ddexsync.models.constructors import (AttorneyList, AttorneyPD, CasePD,
                                          DeponentPD, ExamRangePD, PartyList,
                                          PartyPD, SummaryItemPD,
                                          TopicDetailPD)
from ddexsync.models.tactics import get_tactic_json
from ddexsync.models.text import QADataPD, QAGroupPD, TextGroupPD
from openai import AsyncClient
from openai.types.chat import ChatCompletion
from pydantic import (BaseModel, Field, PrivateAttr, ValidationError,
                      computed_field, field_validator, model_validator)

OPENAI_CLIENT = AsyncClient(api_key=Config.OPENAI_API_KEY)


import datetime as _dt
import re as _re
from typing import Any as _Any, Dict as _Dict, List as _List, Optional as _Opt

_WS = _re.compile(r"\s+")
_SUFSPLIT = _re.compile(r"^(?P<base>[^,]+)\s*,\s*(?P<suf>[\w\.]+)\s*$")

_PARTY_TYPE_MAP = {
    "plaintiff": "plaintiff",
    "defendant": "defendant",
    "third party plaintiff": "third-party-plaintiff",
    "third-party plaintiff": "third-party-plaintiff",
    "third party defendant": "third-party-defendant",
    "third-party defendant": "third-party-defendant",
    "counter plaintiff": "counter-plaintiff",
    "counter-plaintiff": "counter-plaintiff",
    "counter defendant": "counter-defendant",
    "counter-defendant": "counter-defendant",
    "cross plaintiff": "cross-plaintiff",
    "cross-plaintiff": "cross-plaintiff",
    "cross defendant": "cross-defendant",
    "cross-defendant": "cross-defendant",
    "amicus curiae": "amicus-curiae",
    "amicus-curiae": "amicus-curiae",
    "intervener": "intervener",
    "non party": "non-party",
    "non-party": "non-party",
    "petitioner": "petitioner",
    "respondent": "respondent",
    "appellant": "appellant",
    "appellee": "appellee",
    "guardian ad litem": "guardian-ad-litem",
    "guardian-ad-litem": "guardian-ad-litem",
}


def _s(x: _Any) -> str:
    """Stringify any value; join iterables with comma-space."""
    if x is None:
        return ""
    if isinstance(x, (list, tuple, set)):
        return ", ".join(_s(i) for i in x if i is not None)
    return str(x)


def _split_suffix(last: str) -> tuple[str, _Opt[str]]:
    """Split 'Pezzes, Jr.' -> ('Pezzes', 'Jr')."""
    m = _SUFSPLIT.match(last.strip())
    if not m:
        return last.strip(), None
    return m.group("base").strip(), m.group("suf").strip().rstrip(".")


def _norm_party_type(t: _Any) -> _Opt[str]:
    if t is None:
        return None
    s = _s(t).strip().lower().replace("/", " ").replace("_", " ")
    s = _WS.sub(" ", s)
    return _PARTY_TYPE_MAP.get(s)


def _parse_date(x: _Any) -> _Opt[str]:
    s = _s(x).strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return _dt.datetime.strptime(s, fmt).date().isoformat()
        except Exception:
            pass
    return None


def _ensure_list(v: _Any) -> _List[_Any]:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _guess_person_org(identity: _Any) -> _Opt[str]:
    if isinstance(identity, dict):
        if "first_name" in identity or "last_name" in identity:
            return "person"
        if "name" in identity:
            return "organization"
    if isinstance(identity, str):
        return "organization" if " " in identity or "," in identity else "person"
    return None


def _norm_person(d: _Dict[str, _Any]) -> _Dict[str, _Any]:
    out = dict(d)
    last = out.get("last_name")
    if isinstance(last, str) and "," in last:
        base, suf = _split_suffix(last)
        out["last_name"] = base
        if suf and not out.get("suffix"):
            out["suffix"] = suf
    for k in ("first_name", "middle_name", "last_name", "suffix", "salutation"):
        if out.get(k) is not None:
            out[k] = _s(out[k]).strip().title()
    return out


def _norm_org(d: _Dict[str, _Any]) -> _Dict[str, _Any]:
    out = dict(d)
    if not out.get("name") and isinstance(d, str):
        out["name"] = d
    if not out.get("abbrev_name"):
        out["abbrev_name"] = out.get("name")
    return out


def _norm_party(p: _Any) -> _Opt[dict]:
    if not isinstance(p, dict):
        return None

    person_org = p.get("person_org")
    identity = p.get("identity")
    ptype = _norm_party_type(p.get("type")) or "defendant"

    if isinstance(identity, str):
        identity = {"name": identity}

    if not person_org:
        person_org = _guess_person_org(identity) or "organization"

    if person_org == "person":
        if isinstance(identity, dict) and "name" in identity and not identity.get(
                "first_name"):
            nm = identity.get("name", "").strip()
            suf = None
            if "," in nm:
                nm, suf = _split_suffix(nm)
            prts = nm.split()
            if len(prts) >= 2:
                identity = {"first_name": prts[0], "last_name": prts[-1]}
                if suf:
                    identity["suffix"] = suf
        identity = _norm_person(identity or {})
    else:
        if isinstance(identity, dict) and (
                identity.get("first_name") or identity.get("last_name")):
            full = " ".join(i for i in [
                identity.get("first_name"),
                identity.get("middle_name"),
                identity.get("last_name")] if i)
            identity = {"name": full}
        identity = _norm_org(identity or {})

    return {"person_org": person_org, "identity": identity, "type": ptype}


def _norm_attorney(a: _Any) -> _Opt[dict]:
    if not isinstance(a, dict):
        return None
    out = _norm_person(a)
    for k in ("firm_name", "address", "email"):
        if k in out:
            out[k] = _s(out[k]).strip() or None
    cr = _ensure_list(out.get("client_representation"))
    out["client_representation"] = [pp for p in cr if (pp := _norm_party(p))]
    return out


def _norm_deponent(d: _Any) -> _Opt[dict]:
    if not isinstance(d, dict):
        return None
    out = _norm_person(d)
    if "depo_date" in out:
        iso = _parse_date(out["depo_date"])
        if iso:
            out["depo_date"] = iso
    return out


def _norm_case(c: _Any) -> _Opt[dict]:
    if not isinstance(c, dict):
        return None
    out = dict(c)
    for k in ("name", "abbrev_name", "state", "court", "case_ref"):
        if k in out:
            out[k] = _s(out[k]).strip() or None
    return out


def preclean_case_info(obj: _Dict[str, _Any]) -> _Dict[str, _Any]:
    """Normalize raw GPT JSON -> CaseInfoPD-like dict."""
    data = dict(obj)
    data["schema_type"] = "case_info"
    data["case"] = _norm_case(data.get("case") or {}) or {}
    parties = _ensure_list(data.get("parties"))
    data["parties"] = [pp for p in parties if (pp := _norm_party(p))]
    data["deponent"] = _norm_deponent(data.get("deponent") or {}) or {}
    atts = _ensure_list(data.get("attorneys"))
    data["attorneys"] = [aa for a in atts if (aa := _norm_attorney(a))]
    return data


class ErrorMessage(BaseModel):
    """Model for detailed error messages."""

    loc: List[str] = Field(
        ...,
        description="Location in the data structure where the error occurred.")
    msg: str = Field(
        ...,
        description="Error message explaining the issue.")
    type: Optional[str] = Field(
        None,
        description="Error type, if applicable.")
    input: Optional[str] = Field(
        None,
        description="The invalid input that caused the error, if applicable.")


# --------------------------------------------------------------------------- #
# CASE INFO
# The introduction of a transcript is used to gather case information.
# The Intro object is then sent to Chat-GPT to gather case information and
# create a CaseInfoPD object.
# --------------------------------------------------------------------------- #
class Intro(BaseModelPD):
    """Represents the introduction of a transcript (before first exam)."""

    lines: TextGroupPD = Field(
        default_factory=TextGroupPD,
        description="Introduction lines."
    )

    def __str__(self):
        """Return the text of the introduction."""
        return str(self.lines)

    def __len__(self):
        """Return the number of lines in the introduction."""
        return len(self.lines)

    @computed_field(return_type=str)
    def intro_text(self) -> str:
        """Return the text of the introduction."""
        return str(self.lines)

    @computed_field(return_type=list)
    def intro_cleaned(self) -> str:
        return [ln.clean_text() for ln in self.lines.lines]

    @property
    def depo_hash(self) -> str:
        """Return the hash of the introduction.

        The depo hash is used to identify if the deposition text is unique
        to the case AND user. Two users can have same deposition and outputs.
        """
        # return create_hash(self.intro_cleaned)
        return create_hash(self.lines.flatten_text())

    def dump_intro(self) -> Dict[str, str]:
        """Dump only the computed fields, `intro_text` and `depo_hash`."""
        return {
            "depo_hash": self.depo_hash,
            "lines": self.lines.text_list}

    @property
    def content(self) -> str:
        """Return the content of the intro."""
        return json.dumps(self.dump_intro(), separators=(',', ':'))

    # async def get_case_info(self) -> asyncio.Future:
    async def get_case_info(self) -> 'DDResponse':
        """Create CaseInfoPD from the introduction."""
        logger.debug("Creating CaseInfoPD from the introduction.")
        request = GPTRequest.create_from_model(self)
        return await request.async_request()


class CaseInfoPD(BaseModelPD):
    """Schema for Case Information."""

    schema_type: Literal["case_info"] = Field(
        ...,
        description="Always 'case_info'. This value is fixed."
    )
    case: CasePD = Field(..., description="Case information.")
    parties: List[PartyPD] = Field(
        ...,
        description="Comprehensive list of case parties.",
        min_length=2)
    deponent: DeponentPD = Field(..., description="Deponent information.")
    attorneys: List[AttorneyPD] = Field(..., description="attorney listing.")

    @classmethod
    def get_instruction(cls) -> str:
        """Return the instruction for the Summary schema."""
        output_schema = compact_schema(cls)
        return (
            "You are tasked with gathering case information from "
            "the introductory pages of a deposition transcript that will be "
            "provided by the user. The expected output is expected to comply "
            "with the following json format schema:\n\n"
            f"{output_schema}\n\n"
            "you must comply with the json schema"
        )
    
    @model_validator(mode="before")
    @classmethod
    def coerce_types(cls, data: Dict[str, Any]) -> Dict[str, Any]:
        # Defensive: GPT sometimes returns wrong types/structures
        if not isinstance(data, dict):
            raise TypeError("Expected dict for case_info")

        # Fix case
        if "case" in data and isinstance(data["case"], dict):
            if "name" in data["case"] and isinstance(data["case"]["name"], list):
                # Sometimes GPT wraps a string in a list
                data["case"]["name"] = " ".join(data["case"]["name"])

        # Fix parties list
        if "parties" in data:
            if not isinstance(data["parties"], list):
                # Sometimes returns single dict or string instead of list
                if isinstance(data["parties"], dict):
                    data["parties"] = [data["parties"]]
                else:
                    data["parties"] = []

            # Remove any parties that are not dicts
            data["parties"] = [
                p for p in data["parties"] if isinstance(p, dict)
            ]

        # Fix attorneys list
        if "attorneys" in data:
            if not isinstance(data["attorneys"], list):
                if isinstance(data["attorneys"], dict):
                    data["attorneys"] = [data["attorneys"]]
                else:
                    data["attorneys"] = []

            # Coerce client_representation
            for att in data["attorneys"]:
                if isinstance(att, dict):
                    cr = att.get("client_representation")
                    if cr is None:
                        att["client_representation"] = []
                    elif not isinstance(cr, list):
                        att["client_representation"] = [cr] if isinstance(cr, dict) else []

        # Fix deponent
        if "deponent" in data and isinstance(data["deponent"], dict):
            for field in ["first_name", "middle_name", "last_name",
                          "suffix", "salutation", "depo_date",
                          "deponent_overview", "deponent_tag",
                          "deponent_party", "deponent_association"]:
                if field in data["deponent"] and isinstance(data["deponent"][field], list):
                    data["deponent"][field] = " ".join(str(x) for x in data["deponent"][field])

        return data

    def get_attorney_short_info(self) -> Dict[str, str]:
        """Return short form attorney info, like id, name, and client(s)."""
        atts = {"attorneys_present": []}
        for att in self.attorneys:
            prty = PartyList(parties=att.client_representation)

            # logger.debug(f"Attorney: {att.full_name}")
            # logger.debug(f"Client(s): {prty.party_names()}")
            att_item = {
                "attorney_name": att.full_name,
                "firm_name": att.firm_name,
                "client(s)": prty.party_names()}
            atts["attorneys_present"].append(att_item)
        return atts

    def closest_party(self, it: Union[str, PartyPD]
                      ) -> Optional[PartyPD]:
        """Find the closest party in the list."""
        best_match = None
        best_score = 0
        if isinstance(it, (PartyPD)):
            it = it.name()
        for nm in self.parties:
            sc = nm.fuzz(it)
            if sc > best_score:
                best_match = nm
                best_score = sc
        if best_score > 85:
            return best_match
        return None

    @model_validator(mode='after')
    def validate_parties(self):
        """Validates and aggregates parties in the case.

        Ensures consistency between parties named in AttorneyPD with parties
        in the parties list. Since there is redundancy with party names, the
        party naming in the parties list is used as the standard name, and
        any optional fields that are missing from the party that are listed in
        the attorney's client representation are added.

        Also ensures that party string listed in DeponentPD is consistent with
        a party listed in the parties list.
        """
        for att in self.attorneys:
            att_parties = att.client_representation

            # Iterate through clients that the attorney represents.
            for party in att_parties:
                existing_party = self.closest_party(party)

                # Append the attorney's client as a party if not found
                # in the parties list.
                if existing_party is None:
                    self.parties.append(party)

                # Otherwise, update the party listed in the attorney's
                # client representation to have consistent fields as the
                # party listed in the parties list.
                else:
                    # Check optional suffix (both person and organization)
                    if (existing_party.identity.suffix is None
                            and party.identity.suffix is not None):
                        existing_party.identity.suffix = (
                            party.identity.suffix)
                    if existing_party.person_org == "person":
                        # Check optional middle name
                        if (existing_party.identity.middle_name is None
                                and party.identity.middle_name is not None):
                            existing_party.identity.middle_name = (
                                party.identity.middle_name)
                        # Check optional salutation
                        if (existing_party.identity.salutation is None
                                and party.identity.salutation is not None):
                            existing_party.identity.salutation = (
                                party.identity.salutation)
                    if existing_party.person_org == "organization":
                        # Check optional abbreviated name
                        if (existing_party.identity.abbrev_name is None
                                and party.identity.abbrev_name is not None):
                            existing_party.identity.abbrev_name = (
                                party.identity.abbrev_name)

                    # Ensure the party listed as attorney's client is
                    # consistent with the party listed in the parties list.
                    party.identity = existing_party.identity
                    party.type = existing_party.type
                    party.person_org = existing_party.person_org

        # After parties are aggregated, and if deponent's party is determined
        # early, ensure that it is consistent with a party on the parties
        # list. If not, add the deponent's party to the parties list.
        if self.deponent.deponent_party is not None:
            existing_party = self.closest_party(self.deponent.deponent_party)
            # if the deponent's party is not found in the parties list, remove
            # the deponent's party from the deponent object.
            if existing_party is None:
                self.deponent.deponent_party = None
                self.deponent.deponent_association = None
            else:
                # Make sure that the deponent's party name is consistent with
                # the known party.
                self.deponent.deponent_party = existing_party.name()

        return self  # Essential to return the instance

    def get_abbrev_case_name(self) -> str:
        """Abbreviate case name to 'Plaint v. Def 1 et al.'."""
        # Filter plaintiffs and defendants
        if len(self.parties) == 0:
            raise ValueError("No parties found in the case.")
        if not all(isinstance(p, PartyPD) for p in self.parties):
            raise ValueError("Invalid party type found in the case.")

        plaintiffs = [p for p in self.parties
                      if p.type.lower() == "plaintiff"]
        defendants = [p for p in self.parties
                      if p.type.lower() == "defendant"]

        if len(plaintiffs) == 0:
            raise ValueError("No plaintiffs found in the case.")
        if len(defendants) == 0:
            raise ValueError("No defendants found in the case.")

        # Get the first plaintiff and defendant
        first_plaintiff = (plaintiffs[0].abbrev_name() if
                           isinstance(plaintiffs[0], PartyPD)
                           else "Plaintiff")
        first_defendant = (defendants[0].abbrev_name() if
                           defendants else "Defendant")

        case_name = f"{first_plaintiff} v. {first_defendant} et al."

        return case_name

    def memo_info(self):
        """Return a memo of the case information."""
        return {
            "case_name": self.get_abbrev_case_name(),
            "state": self.case.state,
            "court": self.case.court.title(),
            "case_ref": self.case.case_ref,
            "deponent": self.deponent.full_name,
            "depo_date": self.deponent.depo_date,
        }

    def attorney_list(self):
        """Return a list of attorneys."""
        return [a.full_name_with_client for a in self.attorneys]

    @property
    def content(self) -> str:
        """Return the content of the case info."""
        return self.model_dump_json()

    # def get_closest_attorney_name(self, val: str) -> AttorneyPD:
    #     """Get closest matching attorney for given name."""


# --------------------------------------------------------------------------- #
# DETAILED SUMMARY
# Question and Answer sequences are packaged together in a QARequestPD object.
# The QARequestPD object is then sent to Chat-GPT for summarization and a
# create a SummaryPD object.
# --------------------------------------------------------------------------- #
class QARequestPD(BaseModelPD):
    """Model for deposition summary data.

    This model handles sending requests as qas are parsed from the transcript.
    For each examination, qas are simply added to this model and this model
    will handle sending requests to Chat-GPT based on the gpt parameters set
    in the environment. When a new examination is detected in main, the new
    examining attorney is added, and this model will send existing partial
    request, and reset the object with the new attorney name.

    A '_hold' is used to hold off sending GPTRequests until the
    'case_background' field is set.
    """

    depo_hash: str = Field(
        ...,
        description="Unique depo hash."
    )
    case_background: dict = Field(default=None)
    sequences: List[QAGroupPD] = Field(
        default_factory=list,
        description="Approx. 1-page sequential slices of question/answer."
    )
    # incr: DdexIncrementer = Field(default_factory=DdexIncrementer)

    _hold: List['QARequestPD'] = PrivateAttr([])
    _chid: int = PrivateAttr(0)

    @computed_field(return_type=int)
    def start_qaid(self) -> int:
        """Return the first QA ID in the first chunk."""
        if len(self.sequences) == 0:
            return 0
        return self.sequences[0].qas[0].qaid

    @computed_field(return_type=int)
    def end_qaid(self) -> int:
        """Return the last QA ID in the last chunk."""
        if len(self.sequences) == 0:
            return 0
        return self.sequences[-1].qas[-1].qaid

    @property
    def attorney_name(self):
        """Get the current attorney name."""
        if len(self.sequences) == 0:
            return "Unknown"
        return self.sequences[-1].attorney_name

    @property
    def content(self) -> Dict[str, str]:
        """Return the content of the case info."""
        res = {"depo_hash": self.depo_hash,
               "case_background": self.case_background,
               "summary_chunks": [s.to_dict() for s in self.sequences]}

        return json.dumps(res, separators=(',', ':'))

    def _update_attorney_name(self, ranges: List[ExamRangePD],
                              attorney_list: AttorneyList):
        """Change the attorney name based on the range."""

        # logger.debug(f"ExamRanges: {ranges}")
        for seq in self.sequences:
            if len(seq.qas) == 0:
                continue
            match = False
            for fr in ranges:
                try:
                    if ((fr.qaid_end is None
                         and seq.qas[0].qaid >= fr.qaid_start)
                        or (seq.qas[0].qaid >= fr.qaid_start
                            and seq.qas[-1].qaid <= fr.qaid_end)):

                        #logger.debug(
                        #    f"Update QARequest attorney: {seq.attorney_name}")

                        match = True
                        break
                except IndexError as e:
                    print(traceback.format_exc())
                    print("Index Error, breaking.")
                    raise e
                except TypeError as e:
                    print(traceback.format_exc())
                    print("Type Error")
                    raise e
            if not match:
                att = sorted(
                    [(att.fuzz_ratio(seq.attorney_name), att)
                     for att in attorney_list], key=lambda x: -x[0])[0][1]
                seq.attorney_name = att.full_name
                print(f"{seq.attorney_name} = {att.full_name}")

        # logger.error("Attorney name")

    def update_existing_attorneys(self, ranges: List[ExamRangePD],
                                  attorney_list: AttorneyList):
        """Update the attorney names in the hold and current object."""
        for req in self._hold:
            req._update_attorney_name(ranges, attorney_list)

        self._update_attorney_name(ranges, attorney_list)

    def flush(self) -> Optional[
            List[Coroutine[None, None, Optional['DDResponse']]]]:
        """Flush the request and reset the object.
        """
        logger.debug("Flushing QARequestPD object.")
        model = deepcopy(self)

        # Set new section to overlap of previous request
        if Config.OVERLAP_CHUNKS > 0:
            self.sequences = self.sequences[-Config.OVERLAP_CHUNKS:]
        else:
            self.sequences.clear()

        # Wait for case background to be set by the 'CaseInfoPD' object
        # populated from the intro.
        if model.case_background is None:
            logger.debug("Case background not set. Holding request.")
            self._hold.append(model)
            return None
        else:
            if len(self._hold) > 0:
                self.release_hold()

            logger.debug("Case background set. Sending request.")
            return asyncio.create_task(model.send_request())

    def release_hold(self, no_request: bool = False
                     ) -> List[Coroutine[None, None,
                                         Optional['DDResponse']]]:
        """Force release the hold on the requests.

        Request objects will be updated to match the current case background
        if current case background is set.
        """
        tasks = []

        while len(self._hold) > 0:
            req = self._hold.pop(0)
            logger.debug("Releasing hold on request.")
            if not no_request:
                logger.info("sending a request.")
                tasks.append(asyncio.create_task(req.send_request()))
        return tasks

    @property
    def sequence(self) -> QAGroupPD:
        """Get current QAGroup object."""
        return self.sequences[-1]

    @property
    def sequence_line_count(self) -> int:
        """Get the line count of active section."""
        if len(self.sequences) == 0:
            return 0
        if isinstance(self.sequence, QAGroupPD):
            return self.sequence.line_count()
        else:
            print("Sequence is not a QAGroupPD object.", self.sequence)
            return 0

    def add_section(self) -> Optional[Coroutine[
            None, None, Optional['DDResponse']]]:
        """Add a new section to the request.

        If the current sequence count is equal to the sequences per request,
        send the request, and start a new request object, keeping the
        designated overlap of sequences (if any).
        """
        if len(self.sequences) == Config.SEQUENCES_PER_REQUEST:
            # input("Sending a new request, number of sequences reached.")
            # Return a coroutine without awaiting as tasks are gathered in main
            return self.flush()
        else:
            self._chid += 1
            self.sequences.append(QAGroupPD(
                qas=[],
                attorney_name=self.sequences[-1].attorney_name,
                summary_chunk_id=self._chid))
            return None

    def append(self, qa: QADataPD,
               att: str = "Uknown",
               no_flush: bool = False) -> Optional[
                   Coroutine[None, None, Optional['DDResponse']]]:
        """Add a QAData object to the request."""
        # Set a new QAGroupPD if the attorney name changes.

        logger.debug(f"Appending QAData object: {qa.qaid}")
        if len(self.sequences) == 0:
            self.sequences.append(
                QAGroupPD(qas=[],
                          attorney_name=att,
                          summary_chunk_id=self._chid))
            logger.debug(f"Added new sequence. Current seq count: "
                         f"{len(self.sequences)}")
        elif att != self.sequence.attorney_name:
            self._chid += 1
            self.sequences.append(
                QAGroupPD(qas=[],
                          attorney_name=att,
                          summary_chunk_id=self._chid))
            logger.debug(f"Current sequence count: {len(self.sequences)}")

        self.sequence.qas.append(qa)
        #logger.debug(f"Added QAData object to sequence. Current seq count: "
        #             f"{len(self.sequences)}")

        if (self.sequence_line_count >= Config.LINES_PER_SEQUENCE
                and not no_flush):
            # Return a coroutine without awaiting as tasks are gathered in main
            logger.debug(f"End of sequence: {self.sequence_line_count}")
            return self.add_section()
        return None

    async def send_request(self) -> 'DDResponse':
        """Send the request to Chat-GPT."""
        logger.debug("Sending request to Chat-GPT.")
        if len(self.sequences) == 0:
            return None
        request = GPTRequest.create_from_model(self)
        return await request.async_request()  # Awaited internally


class SummaryPD(BaseModelPD):
    """Schema for Summary Information."""

    schema_type: Literal["summary"] = Field(
        ...,
        description="Always put 'summary' for this field. This value is fixed."
    )
    summaries: List['SummaryItemPD'] = Field(
        default_factory=list,
        description="List of detailed summaries."
    )

    _attorney_changed: bool = PrivateAttr(False)

    @classmethod
    def get_instruction(cls) -> str:
        """Return the instruction for the Summary schema."""
        output_schema = compact_schema(cls)
        return (
            "You are a paralegal assistant tasked with summarizing a section "
            "of a deposition transcript. The user will provide a sequential "
            "list of chunks from a deposition transcript. Each chunk consists"
            " of a series of question/answer segments you must summarize."
            "Each chunk will be associated with a summary_chunk_id. "
            "You must summarize EVERY chunk and provide a summary_chunk_id. "
            "There may be a comment [c] which may be court reporter comments "
            "or objection from attorney, or comments from the examining "
            "attorney not directed at the deponent. You should ignore these, "
            "EXCEPT when the comment is related to an exhibit, as these should"
            " be included in the summary."
            "You must include exhibits mentioned in each section, if any, "
            "and one to three keywords that best describe the content of each "
            "section. When constructing summaries, maintain sequential order "
            "of qa_ids, and ensure that each start_qaid, end_qaid range is "
            "unique and does not overlap with any other summary."
            "For each summary you will need to identify whether or not it is "
            "more probable than not that the attorney was using a tactic "
            "referenced in the following list of common tactics used by "
            "examining attonreys that can reasonably be inferred from text:"
            f"{get_tactic_json()}"
            "If so, you must specify the topic, or prevailing topic (if more "
            "than one) by category id and subid from the tactics list, and "
            "assign a confidence level from 0-10."
            "response in JSON format complying with the following schema.\n\n"
            f"{output_schema}"
        )

    @field_validator("summaries", mode="after")
    @classmethod
    def sort_summaries(cls, values: List[SummaryItemPD]
                       ) -> List[SummaryItemPD]:
        """Sort the summaries after validation."""
        return sorted(values)

    @property
    def attorney_changed(self) -> bool:
        return set([s.attorney_name for s in self.summaries]) > 1

    @property
    def start_qaid(self) -> int:
        """Return the start_qaid of the first summary."""
        if len(self.summaries) == 0:
            return 0
        return self.summaries[0].start_qaid

    @property
    def end_qaid(self) -> int:
        """Return the end_qaid of the last summary."""
        if len(self.summaries) == 0:
            return 0
        return self.summaries[-1].end_qaid

    @property
    def sequence_count(self):
        return len(self.summaries)

    def append(self, summary: SummaryItemPD):
        """Append a summary to the exam summary."""
        self.summaries.append(summary)

    # def to_template(self):
    #     """Convert the summary to a template."""
    #     for summ in self.summaries:
    #         summ.exhibits = [ex.to_template() for ex in summ.exhibits]

    def __post_init__(self):
        self.summaries.sort()

    def __len__(self):
        return self.end_qaid - self.start_qaid + 1

    def __lt__(self, other: 'SummaryPD'):
        return self.start_qaid < other.start_qaid

    def qaid_range(self) -> range:
        """Return the range of chids."""
        return range(self.start_qaid, self.end_qaid + 1)

    def range_overlap(self, other: 'SummaryPD') -> range:
        """Check if the ranges overlap."""
        return range(max(self.start_qaid, other.start_qaid),
                     min(self.end_qaid, other.end_qaid) + 1)

    def trim(self, rng: range):
        """Trim quaid range from the summary in place."""
        self.summaries = [
            s for s in self.summaries
            if s.start_qaid not in rng and s.end_qaid not in rng
        ]

    def qaids(self) -> List[int]:
        """Return the list of chids from the summary."""
        qas = []
        for summ in self.summaries:
            qas.extend(list(range(summ.start_qaid, summ.end_qaid + 1)))
        return qas


# -------------------------------------------------------------------------- #
# EXECUTIVE SUMMARY
# Once all of the detailed summary tasks are completed, the SummaryPD objects,
# are consolidated with basic case information into a `DetailedSummaryPD` which
# is sent to Chat-GPT to create and ExecSummaryPD object.
# -------------------------------------------------------------------------- #
class ExamSummary(BaseModelPD):
    """Detailed Summaries associated with one examination sequence.

    This is compiled after all detailed summary tasks are completed.
    """

    attorney_name: str = Field(
        ...,
        description="Attorney Name.")
    exam_id: int = Field(
        default_factory=lambda: Incrementer.get(ExamSummary),
        description="Exam sequence ID."
    )
    summaries: SummaryPD = Field(
        default_factory=SummaryPD,
        description="Detailed summary of the examination."
    )

    def append(self, summary: SummaryItemPD):
        """Append a summary to the exam summary."""
        self.summary = self.summaries.append(summary)

    @property
    def start_qaid(self) -> int:
        """Return the start_qaid of the first summary."""
        return self.summaries.start_qaid

    @property
    def end_qaid(self) -> int:
        """Return the end_qaid of the last summary."""
        return self.summaries.end_qaid


class DetailedSummaryPD(BaseModelPD):
    """Sequential listing of detailed summaries for all examinations.

    This is compiled by aggregating all the DDResponse objects associated
    with `CaseInfo` and `SummaryPD` objects.
    """

    depo_hash: str = Field(
        ...,
        description="Unique depo hash.")
    case_background: dict = Field(default=None)
    exams: List[ExamSummary] = Field(
        default_factory=list,
        description="List of examination summaries.")

    @property
    def content(self) -> Dict[str, str]:
        """Return the content of the case info."""
        return self.model_dump_json()

    async def create_executive_summary(self) -> 'DDResponse':
        """Create CaseInfoPD from the introduction."""
        logger.debug("Creating ExecSummaryPD from the introduction.")
        request = GPTRequest.create_from_model(self)

        return await request.async_request()


class ExecSummaryPD(BaseModelPD):
    """Schema for Executive Summary Information."""

    schema_type: Literal["exec_summary"] = Field(
        ...,
        description=(
            "Always put 'exec_summary' for this field. This value is fixed.")
    )
    topics: List[TopicDetailPD] = Field(
        ...,
        description=("List of high-level topics and their summaries."
                     "Try to maintain somewhat uniform topic spacing "
                     "across the entire deposition span. Remember topics "
                     "are used to generate a table of contents ultimately, "
                     "so the topics should be like chapters of a book."
                     "Try to generally keep topic spacing consistent across "
                     "the entire deposition.")

    )
    deponent_overview: str = Field(
        ...,
        description=("A brief overview of who the deponent is and their "
                     "association with the case."))
    deponent_tag: str = Field(
        ...,
        description="A two to four word tag describing the deponent's "
        "relation to the case (examples: Terex Manager, Defense Engineer "
        "Expert, etc.).",
    )
    deponent_party: Optional[str] = Field(
        default=None,
        description="Party the deponent is associated with (if any)."
    )
    deponent_association: Optional[str] = Field(
        default=None,
        description=("If the deponent is associated with a party, describe "
                     "association (examples: 'plaintiff', 'defendant', "
                     " 'expert', etc.).")
    )

    @classmethod
    def get_instruction(cls) -> str:
        """Return the instruction for the Summary schema."""
        input_schema = compact_schema(DetailedSummaryPD)
        output_schema = compact_schema(cls)
        return (
            "You are tasked with creating an executive summary from "
            "summary segments of a transcript. The user will provide "
            "summaries in the following input schema:"
            f"{input_schema}\n\n"
            "The executive summary will "
            "will include a deponent overview, followed by list of high "
            "level topics following the sequence of the transcript."
            "A high-level topic is analogous to the chapter of a book. "
            "Content within a chapter of a book may have topics that are "
            "not explicitly stated in the chapter title, but generall the "
            "chapter title reflects the main idea of the chapter. "
            "The topics must be in sequential order with no overlap, and "
            "cover all the qaids in the transcript, must like a table of "
            "contents would."
            "Provide a summary of each high-level topic, and assign"
            "question/answer segments ids to each topic, to allow for "
            "generation of topic headers for the final document's table of "
            "contents. Ensure smooth transcritions in topics."
            "Provide the reponse in json format that complies with the "
            "following schema."
            f"{output_schema}"
        )


class ExamTopic(BaseModelPD):

    start_qaid: int = Field(
        ...,
        description="Start qaid of the topic."
    )
    end_qaid: int = Field(
        ...,
        description="End qaid of the topic."
    )
    topic: str = Field(
        ...,
        description="Topic of the summary."
    )


class GPTRole(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class ImageRes(str, Enum):
    LOW = "low"
    HIGH = "high"
    AUTO = "auto"


class ContentType(str, Enum):
    TEXT = "text"
    IMAGE_URL = "image_url"


class GPTMessage(BaseModel):
    """Schema for GPT message."""
    role: GPTRole = Field(
        default=GPTRole.USER,
        description="Role of the message sender")
    content: Union[str, dict, List[dict]] = Field(
        ...,
        description="Message content")

    def model_dump_json(self):
        # Remove this method to prevent double serialization
        # Instead, use the built-in .dict() method
        return self.model_dump()


class GPTResponse(BaseModel):
    """Stores flattened metadata from the GPT-Response.

    This strips content from the response and will eventually be
    stored in Cognito database.
    """

    id: str = Field(..., description="GPT response id.")
    created: int = Field(
        ...,
        description="Timestamp of the response in Unix time.")
    model: str = Field(
        ...,
        description="Model used to generate the response.")
    completion_tokens: Optional[int] = Field(
        default=0,
        description="Number of tokens in the completion.")
    prompt_tokens: Optional[int] = Field(
        default=0,
        description="Number of tokens in the prompt.")
    total_tokens: Optional[int] = Field(
        default=0,
        description="Total number of tokens in the response.")
    finish_reason_id: str = Field(
        ...,
        description="Reason the response was finished.")

    @field_validator('created', mode='before')
    def validate_timestamp(cls, value):  # noqa: N805
        """Ensure the timestamp is an integer."""
        if not isinstance(value, int):
            raise ValueError("Timestamp must be an integer representing "
                             "Unix time.")
        return value

    def get_created_datetime(self) -> datetime.datetime:
        """Convert the stored timestamp to a datetime object."""
        return datetime.datetime.fromtimestamp(self.created)

    @classmethod
    def from_completion(cls, completion: ChatCompletion):
        """Create a GPTResponse from a ChatCompletion."""
        return cls(
            id=completion.id,
            created=completion.created,
            model=completion.model,
            completion_tokens=completion.usage.completion_tokens,
            prompt_tokens=completion.usage.prompt_tokens,
            total_tokens=completion.usage.total_tokens,
            finish_reason_id=completion.choices[0].finish_reason
        )


def load_model_data(completion: ChatCompletion
                    ) -> Union[dict, ErrorMessage]:
    """Load a GPTResponse from a dictionary."""
    compl_text = completion.choices[0].message.content
    logger.debug("load_model_data: attemping to load json.")
    if len(compl_text) == 0:
        return None, "Empty completion text."
    try:
        data = json.loads(compl_text)
        logger.debug("load_model_data: JSON loaded successfully.")
        return data
    except json.decoder.JSONDecodeError:
        err_msg = format_exc(limit=1)
        logger.error(f"load_model_data, error decoding JSON:{compl_text}")
        return ErrorMessage(
            loc=["completion"],
            msg=("Error decoding JSON. Please follow schema in the system "
                 "instructions."),
            type="json.decoder.JSONDecodeError",
            input=err_msg
        )


def get_resp_type(data: dict) -> Union[str, ErrorMessage]:
    """Get the response type from the data."""
    if "schema_type" not in data:
        error_msg = ("Schema_type not found in data. Please follow schema in "
                     "the system instructions.")
        return ErrorMessage(
            loc=["schema_type"],
            msg=error_msg,
            type="ValidationError",
            input=f"{json.dumps(data)[0:100]}...")
    return data.get("schema_type")


class DDResponse(BaseModelPD):
    """Depodex Response Metadata."""

    gpt: Optional[GPTResponse] = Field(
        default=None,
        description="GPT Response.")
    resp_type: str = Field(
        default=None,
        description="Type of response.")
    depo_hash: Optional[str] = Field(
        default=None,
        description="unique depo hash")
    errors: List[ErrorMessage] = Field(
        default_factory=list,
        description="Error message if response failed.")
    content: Optional[str] = Field(
        default=None,
        description="Response content."
    )
    data: Optional[Union[CaseInfoPD, SummaryPD, ExecSummaryPD]] = Field(
        default=None,
        description="Response data (CaseInfoPD, SummaryPD, or ExecSummaryPD).")

    @property
    def assistant_message(self) -> GPTMessage:
        """Create a assistant message from the response."""
        return GPTMessage(role="assistant", content=self.content)

    @classmethod
    def from_completion(cls, completion: ChatCompletion) -> 'DDResponse':
        """Create a DDResponse from a ChatCompletion."""
        return cls(gpt=GPTResponse.from_completion(completion))

    # @staticmethod
    # def load_data(completion: ChatCompletion, depo_hash: str) -> 'DDResponse':
    #     """Load the data from the GPTResponse.

    #     This method loads all Depodex related requests and populates the
    #     DDResponse object with the data. The DDResponse will have the validated
    #     CaseInfoPD, ExecSummaryPD, or SummaryPD object as the data attribute.
    #     """
    #     logger.debug("load_data: loading model data.")

    #     inst = DDResponse.from_completion(completion)
    #     inst.content = completion.choices[0].message.content

    #     inst.depo_hash = depo_hash
    #     data = load_model_data(completion)

    #     if isinstance(data, ErrorMessage):
    #         inst.errors.append(data)
    #         return inst

    #     inst.resp_type = get_resp_type(data)

    #     if isinstance(inst.resp_type, ErrorMessage):
    #         logger.error(inst.resp_type.model_dump_json())
    #         inst.errors.append(inst.resp_type)
    #         return inst

    #     mod = {
    #         "case_info": CaseInfoPD,
    #         "summary": SummaryPD,
    #         "exec_summary": ExecSummaryPD}
    #     model = mod.get(inst.resp_type)
    #     if model is None:
    #         error = ErrorMessage(
    #             loc=["schema_type"],
    #             msg=("Unknown schema_type. Please follow schema in the system "
    #                  "instructions."),
    #             type="InvalidSchemaType",
    #             input=f"{inst.content[0:100]}..."
    #         )
    #         inst.errors.append(error)
    #         logger.error(error.model_dump_json())
    #     try:
    #         logger.debug(f"load_data: validating model. {model}")
    #         inst.data = model.model_validate(data)
    #         return inst

    #     except ValidationError as e:
    #         print(data)
    #         for err in e.errors():
    #             error = ErrorMessage(
    #                 loc=err["loc"],
    #                 msg=err["msg"],
    #                 type=err["type"],
    #                 input=data.get(err["loc"][0], None)
    #             )
    #             inst.errors.append(error)
    #             logger.error(error.model_dump_json())

    #         return inst

    @staticmethod
    def load_data(completion: ChatCompletion, depo_hash: str) -> 'DDResponse':
        """Load GPT response data and validate against schema.

        Handles 'case_info', 'summary', and 'exec_summary' schema types.
        Applies pre-cleaning for case_info before validation to fix
        GPT structure issues (compound enums, nested lists, etc.).
        """
        logger.debug("load_data: starting JSON extraction and validation.")

        inst = DDResponse.from_completion(completion)
        inst.content = completion.choices[0].message.content
        inst.depo_hash = depo_hash

        # --- Step 1: Parse JSON from completion ---
        data = load_model_data(completion)
        if isinstance(data, ErrorMessage):
            inst.errors.append(data)
            return inst

        # --- Step 2: Determine schema_type ---
        inst.resp_type = get_resp_type(data)
        if isinstance(inst.resp_type, ErrorMessage):
            logger.error(inst.resp_type.model_dump_json())
            inst.errors.append(inst.resp_type)
            return inst

        # --- Step 3: Map schema_type to model ---
        mod = {
            "case_info": CaseInfoPD,
            "summary": SummaryPD,
            "exec_summary": ExecSummaryPD
        }
        model = mod.get(inst.resp_type)

        if model is None:
            err = ErrorMessage(
                loc=["schema_type"],
                msg=("Unknown schema_type. Please follow schema "
                     "in the system instructions."),
                type="InvalidSchemaType",
                input=f"{inst.content[:100]}..."
            )
            inst.errors.append(err)
            logger.error(err.model_dump_json())
            return inst

        try:
            logger.debug(f"load_data: validating model for {inst.resp_type}")

            # --- Step 4: Apply cleaner for CaseInfoPD before validation ---
            if inst.resp_type == "case_info":
                logger.debug("Applying preclean_case_info() before validation.")
                data = preclean_case_info(data)

            # --- Step 5: Validate data into Pydantic model ---
            inst.data = model.model_validate(data)
            logger.debug("load_data: validation successful.")
            return inst

        except ValidationError as e:
            # --- Step 6: Collect validation errors into ErrorMessage list ---
            logger.warning(f"ValidationError in {inst.resp_type}: {e}")
            print(data)  # Optional debug output, safe to remove
            for err in e.errors():
                # Extract value safely, fallback if missing
                bad_key = err["loc"][0] if err["loc"] else None
                bad_val = data.get(bad_key, None) if isinstance(data, dict) else None
                inst.errors.append(ErrorMessage(
                    loc=err["loc"],
                    msg=err["msg"],
                    type=err["type"],
                    input=bad_val
                ))
                logger.error(inst.errors[-1].model_dump_json())
            return inst

    def save_to_jsonl(self, file_path: Union[str, Path]):
        """Save the DDResponse object to a JSONL file."""
        file_path = Path(file_path)
        with file_path.open('a', encoding='utf-8') as f:
            json_line = self.model_dump_json() + "\n"
            f.write(json_line)
        logger.debug(f"Successfully saved DDResponse to {file_path}")


class GPTRequest(BaseModelPD):
    """Represents a GPT Request."""

    id: int = Field(
        default_factory=lambda: Incrementer.get(GPTRequest),
        description="Request ID",
        exclude=True)
    depo_hash: str = Field(
        ...,
        description="Unique depo hash")
    model: str = Field(
        default_factory=lambda: Config.GPT_MODEL,
        description="GPT model")
    messages: List[GPTMessage] = Field(
        default_factory=list, description="Messages")
    response_format: Dict[str, str] = Field(
        default_factory=lambda: {"type": "json_object"},
        description="Response format")

    @classmethod
    def create_from_model(cls,
                          model: Union[Intro, QARequestPD, DetailedSummaryPD]
                          ) -> 'GPTRequest':
        if isinstance(model, Intro):
            system_instruction = CaseInfoPD.get_instruction()
        elif isinstance(model, QARequestPD):
            system_instruction = SummaryPD.get_instruction()

        elif isinstance(model, DetailedSummaryPD):
            system_instruction = ExecSummaryPD.get_instruction()

        logger.debug("Creating GPTRequest for QARequestPD.")

        return cls(
            depo_hash=model.depo_hash,
            messages=[
                GPTMessage(
                    role=GPTRole.SYSTEM,
                    content=system_instruction),  # Leave as string
                GPTMessage(
                    role=GPTRole.USER,
                    content=model.content)  # content should be structured
            ]
        )

    def gpt_request(self) -> 'GPTRequest':
        """Create GPTMessages for CaseInfoPD."""
        logger.debug("Creating GPTRequest for QARequestPD.")
        return GPTRequest(
            depo_hash=self.depo_hash,
            messages=self.messages,
            response_format=self.response_format
        )

    def get_request_params(self) -> Dict[str, str]:
        """Get Chat-Completion request parameters."""
        return {
            "model": self.model,
            "messages": [m.model_dump_json() for m in self.messages],
            "response_format": self.response_format
        }

    def add_error_message(self, resp: DDResponse):
        """Add error messages to the GPTRequest chain.

        Only the last assistant message will be used in the event of multiple
        failures to avoid context limitations, and keep the original user
        message near the top of the chain. Therefore, the message list will
        consist of:

        1. system: original system instructions.
        2. user: original user message.
        3. assistant message: assistant message with error.
        4. user: detailed overview of validation errors.
        """
        if len(resp.errors) == 0:
            return

        # Re-initialize the message list with system message and user message
        self.messages = self.messages[:2]
        self.messages.append(resp.assistant_message)

        # Dump the error messages to a single string.
        errs = "\n".join([err.model_dump_json() for err in resp.errors])
        user_msg = (
            "An error occurred trying to load your response into a pydantic"
            "model. The following are a list of specific errors that occurred:"
            f"{errs}"
            "Please review the errors and schema in the system instructions,"
            " to ensure the response is formatted correctly.")
        self.messages.append(GPTMessage(
            role="user",
            content=user_msg))

    async def async_request(self) -> DDResponse:
        """Send asynchronous request using OpenAI client."""
        error_count = 0
        logger.debug(f"async_request: sending async request {self.id}")

        while error_count < Config.RETRY_ATTEMPTS:
            try:
                resp = await OPENAI_CLIENT.chat.completions.create(
                    **self.get_request_params())

                # Avoid rate limiting
                await asyncio.sleep(Config.SLEEP_TIME)

                # Validate the response
                dd_resp = DDResponse.load_data(resp, self.depo_hash)

                if len(dd_resp.errors) > 0:
                    print("ERRRRRRRRRRRRRROR")
                    print(dd_resp)

                    error_count += 1
                    self.add_error_message(dd_resp)
                else:
                    return dd_resp
            except Exception as e:
                error_count += 1
                logger.error(f"async_request: error {error_count} {e}")


if __name__ == "__main__":
    spd = SummaryPD(schema_type="summary")
    print(spd.get_instruction())
