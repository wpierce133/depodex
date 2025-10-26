# ddexsync

ChatGPT-powered deposition/case summarization and file organization.

## Quick Start

On Linux systems, run the condabash.sh script.

This will setup a conda environment with required dependencies, and will install a development ddexsync project.

```bash
bash condabash.sh
```

## Environment Variables

Setup a .env file within the SimpleDDX directory, and be sure to specify `OPENAI_API_KEY` within the environment.
Other environment variables can be added and will be loaded by the `config.Config` class.

```bash
OPENAI_API_KEY=#SPECIFY YOUR INPUT KEY#
LOG_LEVEL=INFO
GPT_ENCODING=cl100k_base
MAX_RPM=300
GPT_MODEL=gpt-4o-mini
RETRY_ATTEMPTS=3
LINES_PER_SEQUENCE=25
SEQUENCES_PER_REQUEST=10
OVERLAP_CHUNKS=2
WORKING_DIR=/mnt/chromeos/GoogleDrive/MyDrive/CGE
PRIMARY_AUTHOR="Ben T. Railsback, M.S., P.E."
SECONDARY_AUTHOR="William H. Pierce, P.E., DFE"
CLIENT="O'Leary"
JOB_NUM="23-1434"
ORGANIZE_FILES=False    # Enable recurse search provided for unique depos
OVERWRITE_SUM=False     # Overwrite summary
OVERWRITE_DOC=False     # Overwrite .docx Summary
OVERWRITE_GPT=False     # Overwrite existing GPT files
```

## Summarizing

Make a local copy of the `provided_main` folder of the project

WORKING_DIR\JOB_NUM-CLIENT\<provided_main> folder

It is recommended to select the `ORGANIZE_FILES` flag. This will locate unique .pdf transcripts 

Use the `summarizer.py` script to load files from a provided main file.


## Notes

When Switching Environment Variables, be sure to restart the terminal.
# ddexlite
