# Convert HTML to Pydantic
import asyncio
from pathlib import Path
from pydantic import BaseModel, Field, ValidationError
import json
from typing import Literal
from ddexsync.boilerplate.general_gpt import GenGPTRequest, GenResponse



class HtmlSource(BaseModel):
    schema_type: Literal["HTMLSource"] = Field(default="HTMLSource")
    html_path: str = Field(
        ...,
        description="Local Path")
    content: str = Field(
        ...,
        description="HTML page content.")


class PythonOutput(BaseModel):
    schema_type: Literal["PythonOutput"] = Field(default="PythonOutput")
    html_path: str = Field(
        ...,
        description="Local Path")
    python_page: str = Field(
        ...,
        description="You are tasked with generating a pydantic version 2.0 schema of the respresentive structure of the html.  YOU ARE NOT INCLUDEING DATA. I WANT CODE.")



async def gen_request(path: str):
    with open(path, 'r') as ofile:
        ipath = HtmlSource(html_path=str(path),
                           content=ofile.read())

    req = GenGPTRequest.create_from_model(
        ipath, PythonOutput,
        custom_msg="You are tasked with reconstructing a comprehensive model from the html.")

    resp = await req.async_request(PythonOutput)
    return resp




if __name__ == "__main__":
    import html_to_json
    myfiles = Path("/mnt/chromeos/MyFiles/Downloads")
    cdr = myfiles.joinpath("cdr")
    base_scrape_dir = cdr.joinpath("scrapes")


    cdr.mkdir(parents=True, exist_ok=True)
    base_scrape_dir.mkdir(parents=True, exist_ok=True)

    case_id = "785014533"

    main_url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?xsl=main.xsl&CaseID={case_id}"
    main_url = f"https://crashviewer.nhtsa.dot.gov/nass-cds/CaseForm.aspx?xsl=main.xsl&CaseID=785014533"

    html_files = base_scrape_dir.glob(f"**/**/*{case_id}*.html")

    if Path("oput.json").exists():
        with open("oput.json", "r") as ofile:
            for ln in ofile.readlines():
                res = json.loads(ln)
                print(f"Original data: {res}")
                assert isinstance(res, dict)

                # Pop 'data' if it's empty
                raw_data = res.pop("data", {})

                try:
                    # Convert raw data to PythonOutput instance
                    if raw_data:
                        parsed_data = PythonOutput(**raw_data)
                    else:
                        parsed_data = None

                    # Pass parsed_data to GenResponse
                    rep_n = GenResponse(**res, data=parsed_data)
                    print(f"GenResponse: {rep_n}")
                except ValidationError as e:
                    print(f"Validation error: {e}")
    else:
        for fp in list(html_files)[1:]:
            resp = asyncio.run(gen_request(fp))

            with open("oput.json", 'w') as ofile:
                ofile.write(resp.model_dump_json() + "\n")

            break


