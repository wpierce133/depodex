# 12/19/24

1. Fixed summary indexing to prevent duplicate summaries at end of topic and start of new topic.
2. Added templates folder to ddexsync directory.
3. Template fixes:
    - Removed empty table row on header and footer first page.
    - Added carriage return for 'Exhibit' label.
4. If QA is detected before line 65, added logic to review lines between the exam and the first QA for attorney name. This fixed an occurance where deposition started on line 61.
5. When exam detected and intro is enabled, now add the line to the intro.
6. Added a warning message when QA sequence is found and attorney never detected. This raises an error to prevent processing of QAs without an attorney name, and points out that regular expression for attorney detection is the cause of the issue.
7. Added a module `test_summarizer.py` that allows for testing of single transcript within a job folder.
8. Fixed bug with aggregator updating CaseDataPD - AttorneyPD firm_name is Optional, when not provided, do not include with CaseDataPD.

# 12/20/24 - 12/24/24

# Mission to Successfully Parse All Depositions in the Database

*TODO* - Build a more robust error handling and monitoring system. I noticed it was substantially easier to understand high-level conceptual issues with the entire system.

## New Processes Implemented

### Decoupling the Extraction and Summarization Processes

This allows to exlusively focus on extraction efforts without running the summarization task.

### PARSING IMPROVEMENTS

# --- CREATION OF LTextGroups

#### Extra S P A C E S

- Depositions will occasionally include additional spaces between characters to spread text apart, which will almost always result in issues with regular expression matching.  Extra spaces are removed BEFORE constructing the lines.  Correcting these extra spaces seemed to substuntially improve errors I was getting with regular expressions.

#### Improved Spacing of Text

- Each line has a dictionary containing the character widths.  As regular expression substitutions are made, the line widths are automatically updated.  This resulted in much improvement in merging LTGroup objects together.

### Poor OCR Check

Simple check using nltk to assess how readable the text is. A simpler, and maybe more efficient way would simply be to look at the character types and encoding for anomolies.  Depositions follow basic ASCII format with basically only the center unicode dot ever used, anything outside this can be flagged.

# --- LTTextGroup Creation

### Addition of LTStat Class

A class that keeps better track of critical variables needed to drive successful logic for data streaming and processing.  It is efficient to be able to go ahead and send out requests during the stream process, and by the time the deposition is finished parsing, the summaries are near complete.  However, it is challenging to create a consistent data structure through streaming inconsistent data.  This class helps implement many redundant checks to ensure examination sections are succesfully segmented. 


### Support for Figures embedded with single characters.

 These PDFs failed to parse with the standard pdfminer.six LTText classes. However, iterating through root object produces LTFigures, which contain LTChars.  Groupby operation is used to group similar lines together. This format is actually more structured as it takes guess work out of page ordering.  I still need to see if this format consistently is structured in order -- for now, doing redundant structuring following the LT and LTGroup classes.

#### Cross-Referencing Exam Index

    Attempts are made to parse examination numbers listed in an INDEX like system.  When the parser reaches a page that was detected in the index, it performs fuzzy partial matching with each line with the indexed attorney's name as a fallback to relying exclusively on regular expressions.



### NoExamError

    This error occurs when no Question/Answer pairs are registered, indicating either that the document is not a deposition, or errors relating to the parsing system (like LTFigure instead of LTText).

