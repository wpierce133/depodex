

import exiftool
from pydantic import BaseModel, Field
from enum import Enum
from typing import List, Optional, Union
from pydantic import BaseModel
from dataclasses import dataclass, field
from pathlib import Path
from os.path import join
import glob
import pandas as pd
from ddexsync.models.constructors import PartyPD, AttorneyPD, CasePD



pth = Path("/mnt/chromeos/MyFiles/Downloads/OneDrive_1_1-14-2025")





class LegalComplaint(BaseModel):
    
    



@dataclass
class ProvidedMain:
    """pdfs, images, videos, scans"""
    depositions: List[Path] = field(default_factory=list)
    documents: List[Path] = field(default_factory=list)
    images: List[Path] = field(default_factory=list)
    video: List[Path] = field(default_factory=list)


@dataclass
class Docs:
    """.docx work product and .pdf finalized"""
    memos: List[Path] = field(default_factory=list)
    reports: List[Path] = field(default_factory=list)

@dataclass
class Engineering:
    pc_crash: List[Path] = field(default_factory=list)
    calculations: List[Path] = field(default_factory=list)
    pdfs: List[Path] = field(default_factory=list)

@dataclass
class CGEWork:
    docs: 


@dataclass
class FilePaths:
    pdfs: List[Path] = field(default_factory=list)
    images: List[Path] = field(default_factory=list)


@dataclass
class FileOrganizer:
    files

pdfs = glob.glob(join(str(pth), "**", "*.pdf"), recursive=True)
pdfs.extend(glob.glob(join(str(pth), "**", "*.PDF"), recursive=True))

all_imgs = []
for imgname in ["*.jpg", "*.png", "*.jpeg", "*.bmp"]:
    img_upper = imgname.upper()
    all_imgs.extend(glob.glob(join(str(pth), "**", imgname), recursive=True))
    all_imgs.extend(glob.glob(join(str(pth), "**", img_upper), recursive=True))

print(pdfs)

for nm in all_imgs:
    print(nm)

with exiftool.ExifToolHelper() as et:
    metadata = et.get_metadata(all_imgs)

    meta_set = set([])

    dset = set([meta_set.update(set(list(k.keys()))) for k in metadata])

    dlist = []
    for d in metadata:
        new_row = {k: None for k in dset}
        for k, v in d.items():
            new_row[k] = v
        print(new_row)
        dlist.append(new_row)
        # print("{:20.20} {:20.20}".format(d["SourceFile"],
        #                                 d["EXIF:DateTimeOriginal"]))
    res = pd.DataFrame(dlist)
    for r in res.columns:
        print(r)
    #print(res.columns)

exit()


