
import asyncio
from ddexsync.models.transcript_standalone import TranscriptPD
from ddexsync.config import Config

pdf_path = Config.BASE_PATH().joinpath("provided_main/provided_depositions/pdf")
gpt_ts_files = Config.BASE_PATH().joinpath("provided_main/provided_depositions/gpt/transcript")
assert pdf_path.exists()
assert gpt_ts_files.exists()

fn = "Hinson, Kenneth 10-9-24 _cond_N.pdf"

ipath = pdf_path.joinpath(fn)
print(ipath.exists())

opath = gpt_ts_files.joinpath(f"{ipath.stem}.pkl")
if opath.exists():
    raise ValueError("Transcript already processed!")

tpd = asyncio.run(TranscriptPD.parse_file(ipath, opath))