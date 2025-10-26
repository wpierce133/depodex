"""Summary model output for DDEX API."""

import datetime
import dateutil
import dateutil.parser
from collections import defaultdict
from typing import List, Optional

from pydantic import Field, computed_field


from ddexsync.models.base import BaseModelPD
from ddexsync.models.constructors import (ExhibitPD, SummaryItemPD,
                                          TopicDetailPD)
from ddexsync.models.gpt import (AttorneyPD, CasePD, DeponentPD,
                                 PartyPD, SummaryPD, ExamRangePD)
from ddexsync.models.tactics import Tactic
from ddexsync.models.text import TextGroupPD
from ddexsync.models.transcript_standalone import TranscriptPD


class DetailedSummaryItem(BaseModelPD):
    """Contains a detailed summary item for a deposition.

    A detailed summary item includes both the original text, and
    reference to original text page/line numbers and the summary
    text.
    """

    summary: str = Field(
        ...,
        description="Summary of the chunk or subchunk.")
    transcript_text: TextGroupPD = Field(
        ...,
        description="Original text of the chunk or subchunk.")
    exhibits: Optional[List[ExhibitPD]] = Field(
        default=None,
        description="Exhibits mentioned."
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
    qaid_start: Optional[int] = Field(
        default=None
    )
    qaid_end: Optional[int] = Field(
        default=None
    )

    @computed_field(return_type=int)
    def num_exhibits(self) -> int:
        """Number of exhibits, for jinja2 templating."""
        if self.exhibits is None:
            return 0
        elif isinstance(self.exhibits, list):
            return len(self.exhibits)

    @computed_field(return_type=str)
    def line_start_ref(self) -> str:
        """Get the reference string for the topic."""
        return self.transcript_text.line_start_ref

    @computed_field(return_type=str)
    def line_ref(self) -> str:
        """Get the reference string for the topic."""
        return self.transcript_text.line_ref


class ExamTopic(BaseModelPD):
    """Contains topical summaries for a deposition.

    Each exam consists of a list of topic summary objects.
    """
    topic: str = Field(
        ...,
        description="A topic of the examination."
    )
    qaid_start: int = Field(
        ...,
        description="The starting QA ID for the topic."
    )
    qaid_end: int = Field(
        ...,
        description="The ending QA ID for the topic."
    )
    overview: str = Field(
        ...,
        description="Overview of the topic."
    )
    keywords: List[str] = Field(
        default_factory=list,
        description="List of keywords for the topic."
    )
    summaries: List[DetailedSummaryItem] = Field(
        default_factory=list,
        description="List of summary items for the topic."
    )

    def all_text(self) -> TextGroupPD:
        """Get the reference string for the topic."""
        all_text = TextGroupPD()

        for ids, summ in enumerate(self.summaries):
            if ids == 0 and isinstance(summ.transcript_text, TextGroupPD):
                all_text = summ.transcript_text
            elif isinstance(summ.transcript_text, TextGroupPD):
                all_text.extend(summ.transcript_text)
        return all_text

    @computed_field(return_type=str)
    def line_start_ref(self) -> str:
        """Get the reference string for the topic."""
        if self.all_text():
            return self.all_text().line_start_ref
        return ""

    @computed_field(return_type=str)
    def line_ref(self) -> str:
        """Get the reference string for the topic."""
        if self.all_text():
            return self.all_text().line_ref

    @computed_field(return_type=list)
    def exhibits(self) -> List[ExhibitPD]:
        """Get the exhibits for the topic."""
        all_exhibits = []
        for summ in self.summaries:
            if summ.exhibits is not None:
                for ex in summ.exhibits:
                    all_exhibits.append(ex)
        return all_exhibits

    @computed_field(return_type=int)
    def num_exhibits(self) -> int:
        return len(self.exhibits)

    def append(self, summary: SummaryItemPD,
               transcript: TranscriptPD):
        """Create a DetailedSummaryItem object and append to summaries.

        A DetailedSummaryItem object is created from the SummaryItemPD
        using the transcript object to get the original text.
        """
        try:
            # print(f"SUMMARY ITEM PD: {type(summary)}")
            # print("-" * 100)
            transcript_text = transcript.get_line_range(
                summary.start_qaid, summary.end_qaid)
            if not transcript_text:
                return

            detailed_summary = DetailedSummaryItem(
                summary=summary.summary,
                transcript_text=transcript_text,
                exhibits=summary.exhibits,
                keywords=summary.keywords,
                tactic=summary.tactic,
                qaid_start=summary.start_qaid,
                qaid_end=summary.end_qaid)

            self.summaries.append(detailed_summary)
        except ValueError:
            return


class DepoExamSummary(BaseModelPD):
    """Contains a summary of a sequential examination."""

    exam_id: int = Field(
        ...,
        description="The examination ID.")
    attorney: AttorneyPD = Field(
        ...,
        description="The attorney object."
    )
    topics: List[ExamTopic] = Field(
        default_factory=list,
        description="List of examination topics.")

    def all_text(self) -> TextGroupPD:
        """Get the reference string for the examination."""
        all_text = None

        for topic in self.topics:
            if all_text is None:
                all_text = topic.all_text()
            else:
                all_text.extend(topic.all_text())
        return all_text

    @computed_field(return_type=str)
    def line_ref(self) -> Optional[str]:
        """Get the reference string for the examination."""
        if self.all_text() is None:
            return None
        return self.all_text().line_ref


def get_topic(summ: DetailedSummaryItem, topics: List[TopicDetailPD]):
    """Assign topic for a summary item."""
    all_topics = sorted(topics, key=lambda x: x.start_qaid)
    for idt, tpic in enumerate(all_topics):
        if summ.qaid_start < tpic.start_qaid:
            if idt < len(all_topics):
                return all_topics[idt - 1]

    return topics[-1]


def get_exam(summ: SummaryItemPD, transcript: TranscriptPD):
    exams = sorted(transcript.exams, key=lambda x: x.qaid_start)
    for ex in exams:
        # If summary *overlaps* this exam's range
        if ex.qaid_start <= summ.start_qaid <= ex.qaid_end:
            return ex
    # If none found, print diagnostic and return None
    print(f"No exam detected for:{summ.start_qaid}-{summ.end_qaid}")
    return None


def aggregate_sort_summary_items(transcript: TranscriptPD):
    """Aggregate ordered list of summary items from Transcript."""
    all_summaries: List[SummaryPD] = []
    for summ in sorted(transcript.summaries, key=lambda x: x.start_qaid):
        for s in summ.summaries:
            all_summaries.append(s)
    return sorted(all_summaries, key=lambda x: x.start_qaid)


# def remove_duplicate_summary_items(
#         sorted_summaries: List[SummaryItemPD]
#         ) -> List[SummaryItemPD]:
#     """Remove duplicate SummaryItemPD items.

#     This also removes improperly assigned end_qaids, ensuring that the
#     end_qaid is always less than the next qaid - 1.
#     """
#     removed_dups: List[SummaryPD] = []
#     sumset = set()
#     for summ in sorted_summaries:
#         if summ.start_qaid in sumset or summ.end_qaid in sumset:
#             continue
#         if summ.start_qaid == summ.end_qaid:
#             continue
#         sumset.add(summ.start_qaid)
#         sumset.add(summ.end_qaid)
#         removed_dups.append(summ)
#         print(f"SUMMARY: {summ.start_qaid}-{summ.end_qaid}")
#     removed_dup2 = []
#     for idsum, summ in enumerate(removed_dups):
#         if (idsum < len(removed_dups) - 1
#                 and summ.end_qaid > removed_dups[idsum + 1].start_qaid):
#             summ.end_qaid = removed_dups[idsum + 1].start_qaid - 1
#         removed_dup2.append(summ)
#     return removed_dup2
def remove_duplicate_summary_items(sorted_summaries: List[SummaryItemPD]) -> List[SummaryItemPD]:
    """
    Prefer more granular summary items: remove any summary whose
    range fully contains another, unless it is the only summary in the area.
    """
    result = []
    sorted_items = sorted(sorted_summaries, key=lambda x: (x.start_qaid, x.end_qaid))
    n = len(sorted_items)
    skip_indices = set()

    for i, summ in enumerate(sorted_items):
        for j in range(n):
            if i == j or j in skip_indices:
                continue
            inner = sorted_items[j]
            # If 'summ' completely contains 'inner' and is not identical
            if (summ.start_qaid < inner.start_qaid and
                summ.end_qaid > inner.end_qaid):
                skip_indices.add(i)
                break
    for i, summ in enumerate(sorted_items):
        if i not in skip_indices:
            # Also skip zero-length and reversed ranges
            if summ.start_qaid == summ.end_qaid or summ.start_qaid > summ.end_qaid:
                continue
            result.append(summ)
    return result


class SummaryOutput(BaseModelPD):
    """Output schema for the summary endpoint."""

    case_info: CasePD = Field(
        ...,
        description="Case information."
    )
    deponent: DeponentPD = Field(
        ...,
        description="Deponent information."
    )
    deponent_party: Optional[PartyPD] = Field(
        default=None,
        description="Deponent party information."
    )
    attorneys: List[AttorneyPD] = Field(
        default_factory=list,
        description="List of attorney indices.")
    summary_date: datetime.datetime = Field(
        default=datetime.datetime.now(datetime.timezone.utc
                                      ),
        description="Summary date long format."
    )
    exams: List[DepoExamSummary] = Field(
        default_factory=list,
        description="List of examination summaries.")

    @computed_field(return_type=str)
    def deponent_name_tag(self) -> str:
        """Get the deponent name tag."""
        return self.deponent.name_tag

    @computed_field(return_type=str)
    def deponent_party_association(self) -> Optional[str]:
        """Get the deponent name tag."""
        if (isinstance(self.deponent_party, PartyPD)
                and self.deponent.deponent_association):
            party_nm = self.deponent_party.party_and_name
            party_assoc = self.deponent.deponent_association
            return f"{party_nm} - {party_assoc}"
        return None

    def lookup_attorney(self, name: str) -> AttorneyPD:
        """Lookup an attorney by name."""
        best_match = None
        best_score = 0
        for attorney in self.attorneys:
            new_score = attorney.fuzz_ratio(name)
            if new_score > best_score:
                best_score = new_score
                best_match = attorney
        return best_match

    @classmethod
    def create_summary_output(
            cls, transcript: TranscriptPD) -> 'SummaryOutput':
        """Create a SummaryOutput object from a TranscriptPD object.
        """
        case_info = transcript.case_info.case

        # Deponent information is extracted from the deponent object
        # of the transcript.
        deponent = transcript.case_info.deponent

        # Get deponent PartyPD object (DeponentPD only uses string)
        # This value is optional to ChatGPT, as some deponents may
        # not be associated with a party.
        prty_str = transcript.case_info.deponent.deponent_party

        # If the party is not None, then find the corresponding
        # PartyPD object best matching the party name provided by ChatGPT.
        if isinstance(prty_str, str):
            dep_prty = sorted([(p.fuzz_partial(prty_str), p)
                               for p in transcript.case_info.parties],
                              key=lambda x: -x[0])[0][1]
        else:
            dep_prty = None

        # Get the attorney indices from the depo_id and the
        # objects from the case_info object.
        attorneys = transcript.case_info.attorneys

        if isinstance(transcript.date_summarized, str):
            transcript.date_summarized = dateutil.parser.parse(
                transcript.date_summarized)

        # Initialize SummaryOutput object.
        summary_output = cls(
            case_info=case_info,
            deponent=deponent,
            deponent_party=dep_prty,
            attorneys=attorneys,
            summary_date=transcript.date_summarized.strftime("%Y-%m-%d"),
            exams=[])

        # Aggregate all transcript summary items.
        sorted_summaries = aggregate_sort_summary_items(transcript)

        # Sort the aggregated summary items
        sorted_summaries = remove_duplicate_summary_items(sorted_summaries)
        sorted_topics = sorted(transcript.topics,
                               key=lambda x: x.start_qaid)

        exam_dict = defaultdict(list)
        for s in sorted_summaries:
            exam = get_exam(s, transcript)
            if exam is None:
                print(f"UNASSIGNED SUMMARY: {s.start_qaid}-{s.end_qaid}")
                continue  # Or decide what to do

            transcript_text = transcript.get_line_range(
                s.start_qaid, s.end_qaid)

            if not transcript_text:
                continue

            detailed_summary = DetailedSummaryItem(
                summary=s.summary,
                transcript_text=transcript_text,
                exhibits=s.exhibits,
                keywords=s.keywords,
                tactic=s.tactic,
                qaid_start=s.start_qaid,
                qaid_end=s.end_qaid)
            exam_dict[exam.exam_seq].append(detailed_summary)
            print(
                f"Summary QIDs: {s.start_qaid}-{s.end_qaid} | "
                f"Assigned Exam: {getattr(exam, 'attorney_name', 'NONE')} "
                f"[{getattr(exam, 'qaid_start', '')}-{getattr(exam, 'qaid_end', '')}]"
            )
        exams = {}

        for k, v in exam_dict.items():
            exam_topics = defaultdict(list)
            print(f"KEY: {k}, {len(v)}")
            for s in v:
                tpic = get_topic(s, sorted_topics)
                tpic_id = (tpic.start_qaid, tpic.end_qaid)
                exam_topics[tpic_id].append(s)
            exams[k] = exam_topics

        for k, exam_tpics in exams.items():
            tscript_exam = transcript.exams[k]
            assert isinstance(tscript_exam, ExamRangePD)

            depo_exam = DepoExamSummary(
                exam_id=k,
                attorney=summary_output.lookup_attorney(
                    tscript_exam.attorney_name),
                topics=[])

            for tpic_id, tpic_summs in exam_tpics.items():
                for t in sorted_topics:
                    if (t.start_qaid, t.end_qaid) == tpic_id:
                        cur_exam_topic = ExamTopic(
                                    topic=t.topic,
                                    qaid_start=t.start_qaid,
                                    qaid_end=t.end_qaid,
                                    overview=t.summary,
                                    keywords=t.keywords,
                                    summaries=tpic_summs
                                )
                        depo_exam.topics.append(cur_exam_topic)
                        break

            if len(depo_exam.topics) > 0:
                summary_output.exams.append(depo_exam)

        for exam in summary_output.exams:
            print(f"EXAM BY: {exam.attorney.full_name}")
            for tpic in exam.topics:
                print(f" TOPIC: {tpic.topic}")
                for s in tpic.summaries:
                    print(f"{s.line_ref} {s.summary}")

        return summary_output


if __name__ == "__main__":
    print(SummaryOutput.model_json_schema())
