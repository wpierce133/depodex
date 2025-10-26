"""Models for the tactics used in a deposition."""

import json
from typing import Iterator, List
from fuzzywuzzy import fuzz

from pydantic import BaseModel, Field, computed_field

tactics = [
    {
        'id': 1,
        'category': 'Information-Gathering Tactics',
        'tactics': [
            {
                'subid': 1,
                'name': 'Open-Ended Questioning',
                'description': ('Asking questions that encourage detailed '
                                'responses.')
            },
            {
                'subid': 2,
                'name': 'Fishing Expedition',
                'description': ('Exploring topics broadly to uncover '
                                'information.')
            },
            {
                'subid': 3,
                'name': 'Exhaustion of Topics',
                'description': ('Asking exhaustive questions to ensure all '
                                'details are disclosed.')
            }
        ]
    },
    {
        'id': 2,
        'category': 'Credibility Assessment Tactics',
        'tactics': [
            {
                'subid': 4,
                'name': 'Inconsistency Highlighting',
                'description': ('Pointing out discrepancies with prior '
                                'statements or evidence.')
            },
            {
                'subid': 5,
                'name': 'Impeachment Preparation',
                'description': ('Gathering statements to challenge credibility'
                                ' at trial.')
            }
        ]
    },
    {
        'id': 3,
        'category': 'Admissions and Commitments',
        'tactics': [
            {
                'subid': 6,
                'name': 'Locking in Testimony',
                'description': ('Getting the deponent to firmly commit to '
                                'statements.')
            },
            {
                'subid': 7,
                'name': 'Leading Questions',
                'description': ('Suggesting answers within the question to'
                                'guide responses.')
            }
        ]
    },
    {
        'id': 4,
        'category': 'Clarification and Precision',
        'tactics': [
            {
                'subid': 8,
                'name': 'Clarifying Ambiguities',
                'description': ('Asking for explanations of vague or unclear '
                                'answers.')
            },
            {
                'subid': 9,
                'name': 'Repetition for Emphasis',
                'description': 'Re-asking questions to ensure consistency.'
            }
        ]
    },
    {
        'id': 5,
        'category': 'Document and Evidence Tactics',
        'tactics': [
            {
                'subid': 10,
                'name': 'Document Confrontation',
                'description': ('Presenting documents to verify or challenge '
                                'testimony.')
            },
            {
                'subid': 11,
                'name': 'Timeline Establishment',
                'description': ('Asking questions to construct a sequence of '
                                'events.')
            }
        ]
    },
    {
        'id': 6,
        'category': 'Strategic Objections',
        'tactics': [
            {
                'subid': 12,
                'name': 'Objection to Form',
                'description': ('Objecting to preserve issues for trial '
                                'without disrupting flow.')
            },
            {
                'subid': 13,
                'name': 'Instruction Not to Answer',
                'description': ('Directing the deponent not to answer certain'
                                ' questions.')
            }
        ]
    },
    {
        'id': 7,
        'category': 'Deposition Management',
        'tactics': [
            {
                'subid': 14,
                'name': 'Scope Limitation',
                'description': ('Focusing on specific topics to avoid '
                                'revealing strategy.')
            }
        ]
    },
    {
        'id': 8,
        'category': 'Cooperation and Concession Tactics',
        'tactics': [
            {
                'subid': 15,
                'name': 'Offering Concessions',
                'description': ('Agreeing on points to gain trust and '
                                'encourage openness.')
            },
            {
                'subid': 16,
                'name': 'Incremental Agreement',
                'description': ('Leading the deponent to agree to small '
                                'points building to larger admissions.')
            }
        ]
    }
]


class Tactic(BaseModel):

    subid: int = Field(..., description="The subid of the tactic.")
    name: str = Field(..., description="The name of the tactic.")

    @computed_field(return_type=str)
    def category(self):
        for tactic in tactics:
            for t in tactic['tactics']:
                if t['subid'] == self.subid:
                    if fuzz.ratio(self.name.lower(), t['name'].lower()) < 90:
                        # print("Improper tactic name")
                        return ""
                    return tactic['category']


class TacticCategory(BaseModel):

    id: int = Field(..., description="The id of the category.")
    category: str = Field(..., description="The name of the category.")
    tactics: List[Tactic] = Field(..., description="Tactic id.")

    def __getitem__(self, key):
        return self.tactics[key]

    def __iter__(self) -> Iterator[Tactic]:
        return iter(self.tactics)


class TacticList(BaseModel):

    tactics: List[TacticCategory]

    @classmethod
    def build(cls):
        return TacticList(tactics=[TacticCategory(**t) for t in tactics])


class PrimaryTactic(BaseModel):
    """Primary tactic employed by the examining attorney."""

    id: int = Field(
        ..., ge=1, le=8,
        description="The 'TacticCategory' id.")
    subid: int = Field(
        ..., ge=1, le=16,
        description="The 'Tactic' subid.")
    conf: int = Field(
        ..., ge=0, le=10,
        description="Confidence that attorney was using tactic (0-10).")
    perc: int = Field(
        ..., ge=0, le=100,
        description="Percentage of time the tactic was employed.")

    @property
    def category(self):
        return tactics[self.id - 1]['category']

    @property
    def description(self):
        return tactics[self.id - 1]['tactics'][self.subid - 1]['description']

    def is_valid(self):
        mapping = [(1, 2, 3), (4, 5), (6, 7), (8, 9), (10, 11), (12, 13),
                   (14,), (15, 16)]
        return self.subid in mapping[self.id - 1]


def get_tactic_json() -> str:
    """Return the tactics as a JSON string."""
    if hasattr(get_tactic_json, 'json'):
        return get_tactic_json.json
    tl = TacticList.build()
    get_tactic_json.json = json.dumps(tl.model_dump(), separators=(',', ':'))
    return get_tactic_json.json


if __name__ == '__main__':
    t = TacticList.build()
    print(t)
    for category in t.tactics:
        print(category.category)
        for tactic in category:
            print(tactic.name)

    t = PrimaryTactic(id=1, subid=3, conf=3)
    print(t, t.category, t.description, t.is_valid())
