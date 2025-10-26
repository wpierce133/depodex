"""Base Model with custom methods for serialization and deserialization.

It includes methods for compacting the schema and data for use with Chat-GPT.
It also includes methods for loading/saving/updating models to jsonl files.
"""
import hashlib
import json
from dataclasses import dataclass
from enum import Enum, IntEnum
from pathlib import Path
from typing import Any, List, Optional, Type, TypeVar, Union

from pydantic import BaseModel, Field

from ddexsync.config import logger

T = TypeVar('T', bound='BaseModelPD')


class BaseModelPD(BaseModel):
    """Custom base model with standard serialization."""

    @classmethod
    def create_with_defaults(cls: Type[T], **data: Any) -> T:
        """Create an instance and set fields that are init=False."""
        # Initialize the model using model_construct
        instance = cls.model_construct(
            **{k: v for k, v in data.items() if k in cls.model_fields
               and cls.model_fields[k].field_info.extra.get('init', True)})
        # Set the init=False fields
        init_false_fields = {
            k: v for k, v in data.items() if k in cls.model_fields
            and cls.model_fields[k].field_info.extra.get('init', True)
            is False}
        for key, value in init_false_fields.items():
            setattr(instance, key, value)
        return instance

    @classmethod
    def load_model(cls, path: Union[str, Path],
                   key: Optional[str] = None,
                   value: Optional[str] = None) -> Optional['BaseModelPD']:
        """Load the model from the given path."""

        with path.open('r') as f:
            for ln in f:
                data = json.loads(ln)
                if isinstance(key, str) and data.get(key) == value:
                    return cls.model_validate(**data)
        return None

    @classmethod
    def parse_models(cls, path: Union[str, Path]) -> 'BaseModelPD':
        """Parse the models from the given path."""
        with path.open('r') as f:
            data = json.load(f)
            return cls.model_validate(data)

    def save_model(self, path: Union[str, Path]):
        """Save the model to the given path."""
        logger.debug(f"Attempting to save model to {path}")
        path = Path(path)
        logger.debug(f"Resolved path: {path}")

        # Ensure the parent directory exists
        path.parent.mkdir(parents=True, exist_ok=True)
        logger.debug(f"Ensured parent directory exists: {path.parent}")
        new_data = self.model_dump_json(indent=2)
        logger.debug(f"Model JSON data: {new_data}")

        # Write to the file
        with path.open('w', encoding='utf-8') as f:
            f.write(new_data)
        logger.debug(f"Successfully saved model to {path}")


class PartyType(IntEnum):
    """Enumeration of party types in a case."""

    PLAINTIFF = 1
    DEFENDANT = 2
    THIRD_PARTY = 3
    OTHER = 4

    def __str__(self):
        """Return the string representation of the enumeration."""
        return self.name.replace("_", "-").title()


class StateName(Enum):
    """Names of the states and territories of the United States."""

    AL = "Alabama"
    AK = "Alaska"
    AZ = "Arizona"
    AR = "Arkansas"
    CA = "California"
    CO = "Colorado"
    CT = "Connecticut"
    DE = "Delaware"
    FL = "Florida"
    GA = "Georgia"
    HI = "Hawaii"
    ID = "Idaho"
    IL = "Illinois"
    IN = "Indiana"
    IA = "Iowa"
    KS = "Kansas"
    KY = "Kentucky"
    LA = "Louisiana"
    ME = "Maine"
    MD = "Maryland"
    MA = "Massachusetts"
    MI = "Michigan"
    MN = "Minnesota"
    MS = "Mississippi"
    MO = "Missouri"
    MT = "Montana"
    NE = "Nebraska"
    NV = "Nevada"
    NH = "New Hampshire"
    NJ = "New Jersey"
    NM = "New Mexico"
    NY = "New York"
    NC = "North Carolina"
    ND = "North Dakota"
    OH = "Ohio"
    OK = "Oklahoma"
    OR = "Oregon"
    PA = "Pennsylvania"
    RI = "Rhode Island"
    SC = "South Carolina"
    SD = "South Dakota"
    TN = "Tennessee"
    TX = "Texas"
    UT = "Utah"
    VT = "Vermont"
    VA = "Virginia"
    WA = "Washington"
    WV = "West Virginia"
    WI = "Wisconsin"
    WY = "Wyoming"
    DC = "District of Columbia"
    AS = "American Samoa"
    GU = "Guam"
    MP = "Northern Mariana Islands"
    PR = "Puerto Rico"
    VI = "Virgin Islands"


@dataclass
class DdexIncrementer(BaseModel):
    textline_id: int = Field(default=0)
    qaid: int = Field(default=0)
    party_id: int = Field(default=0)
    lawfirm_id: int = Field(default=0)
    attorney_id: int = Field(default=0)
    exam_seq_id: int = Field(default=0)
    exam_summary_id: int = Field(default=0)
    gpt_request_id: int = Field(default=0)


class Incrementer:
    """Generic incrementer for models."""

    _values = {}

    @classmethod
    def get(cls, ctype: type) -> int:
        """Get the current id of a model."""
        if ctype.__name__ in cls._values:
            cls._values[ctype.__name__] += 1

        else:
            cls._values[ctype.__name__] = 0
        return cls._values[ctype.__name__]

    @classmethod
    def get_current(cls, ctype: type) -> int:
        """Get the current value without incrementing."""
        if ctype.__name__ in cls._values:
            return cls._values[ctype.__name__]
        return 0

    @classmethod
    def reset_all(cls):
        """Reset all the values."""
        cls._values = {}


def compact_schema(schema: BaseModel) -> str:
    """Return the compact JSON schema for the given schema."""
    return json.dumps(schema.model_json_schema(), separators=(',', ':'))


def compact_data(data: BaseModel, *args, **kwargs) -> str:
    """Return the compact JSON data for the given data.

    This runs model_dump and compacts the json data by stripping whitespace.
    it accepts the same arguments as model_dump.
    """
    return json.dumps(data.model_dump(*args, **kwargs), separators=(',', ':'))


def create_hash(content: str):
    """Create a hash of the alphanumeric content."""
    hash_obj = hashlib.sha256()
    hash_obj.update(content.encode('utf-8'))
    return hash_obj.hexdigest()


def group_seq(nums: List[int],
              start: Optional[int] = None,
              end: Optional[int] = None) -> List[List[int]]:
    """Group a sequence of numbers into consecutive sublists.

    Args:
        nums (List[int]): The sequence of numbers to group.
        start (Optional[int]): The minimum number to consider.
        end (Optional[int]): The maximum number to consider.
    """
    filtered_nums = [n for n in nums if (start is None or n >= start)
                     and (end is None or n <= end)]

    if not filtered_nums:
        return []

    res, grp = [], [filtered_nums[0]]

    for a, b in zip(filtered_nums, filtered_nums[1:]):
        if b == a + 1:
            grp.append(b)
        else:
            res.append(grp)
            grp = [b]

    res.append(grp)
    return res
