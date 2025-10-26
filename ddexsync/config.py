
import logging
import os
from glob import glob
from pathlib import Path
from os.path import join
from typing import Dict, List, Optional, Union
from pkg_resources import resource_filename

from dotenv import load_dotenv


# Load environment variables from .env file
load_dotenv()


class Config:
    """App configuration."""

    # Logging Configuration
    LOG_LEVEL: str = os.getenv('LOG_LEVEL', 'DEBUG')

    # OpenAI API Settings
    OPENAI_API_KEY: str = os.getenv('OPENAI_API_KEY')
    GPT_ENCODING: str = os.getenv('GPT_ENCODING', 'cl100k_base')
    MAX_RPM: int = int(os.getenv('MAX_RPM', 300))
    GPT_MODEL: str = os.getenv('GPT_MODEL', 'gpt-4o-mini')
    RETRY_ATTEMPTS: int = int(os.getenv('RETRY_ATTEMPTS', 3))
    SLEEP_TIME: float = 60 / MAX_RPM

    # Depodex Parameters
    LINES_PER_SEQUENCE: int = int(os.getenv('LINES_PER_SEQUENCE', 25))
    SEQUENCES_PER_REQUEST: int = int(os.getenv('SEQUENCES_PER_REQUEST', 10))
    OVERLAP_CHUNKS: int = int(os.getenv('OVERLAP_CHUNKS', 2))

    ENVIRONMENT = os.getenv('ENVIRONMENT', 'development')
    WORKING_DIR: Path = Path(os.getenv('WORKING_DIR', '.'))
    PRIMARY_AUTHOR: str = os.getenv('PRIMARY_AUTHOR')
    SECONDARY_AUTHOR: str = os.getenv('SECONDARY_AUTHOR')
    JOB_NUM: str = os.getenv('JOB_NUM', '00-0000')
    CLIENT: str = os.getenv('CLIENT', 'Default')
    ORGANIZE_FILES: bool = eval(os.getenv('ORGANIZE_FILES', 'False'))
    OVERWRITE_SUM: bool = eval(os.getenv('OVERWRITE_SUM', 'False'))
    OVERWRITE_DOC: bool = eval(os.getenv('OVERWRITE_DOC', 'False'))
    OVERWRITE_GPT: bool = eval(os.getenv('OVERWRITE_GPT', 'False'))
    USE_CONDENSED: bool = eval(os.getenv('USE_CONDENSED', 'True'))
    TEMPLATE_PATH: Path = Path(resource_filename("ddexsync.templates", "DepoSummaryTemplate.docx"))
    NASS_CDS_MODELS: Path = Path(os.getenv('NASS_CDS_MODELS', 'False'))


    @classmethod
    def JOB_ID(cls) -> str:
        return f"{cls.JOB_NUM}-{cls.CLIENT}"

    @classmethod
    def BASE_PATH(cls) -> Path:
        bpath = cls.WORKING_DIR.joinpath(cls.JOB_ID())
        if not bpath.exists():
            bpath.mkdir(parents=True, exist_ok=True)
        return bpath

    @classmethod
    def PROVIDED_MAIN(cls) -> Path:
        pm = cls.BASE_PATH().joinpath("provided_main")
        if not pm.exists():
            pm.mkdir(parents=True, exist_ok=True)
        return pm

    @classmethod
    def provided_files(cls) -> List[Path]:
        pths = glob(join(cls.PROVIDED_MAIN(), "**", "**"), recursive=True)
        return [Path(pth) for pth in pths if Path(pth).is_file()]

    @classmethod
    def LOG_PATH(cls) -> Path:
        lpath = cls.BASE_PATH().joinpath('logs')
        if not lpath.exists():
            lpath.mkdir(parents=True, exist_ok=True)
        return lpath

    @classmethod
    def header_data(cls) -> Dict[str, str]:
        return {
            "primary_author": cls.PRIMARY_AUTHOR,
            "secondary_author": cls.SECONDARY_AUTHOR,
            "job_id": cls.JOB_ID()
        }


class Logger:
    """A class to create a logger object."""

    def __init__(self, name: Union[str, Path], level: Optional[int] = None):
        """Initialize the logger object."""
        if isinstance(name, str):
            pth = Path(name)
        elif isinstance(name, Path):
            pth = name
        log_path = Config.LOG_PATH().joinpath(f"{pth.stem}.log")
        self.logger = logging.getLogger(name.stem)

        # Set the default level for the root logger
        if level is None:
            level = Config.LOG_LEVEL
        logging.basicConfig(level=level)
        self.logger.setLevel(level)

        # Set specific log level for pdfminer to suppress debug output
        logging.getLogger('pdfminer').setLevel(logging.WARNING)

        # File handler for writing logs to a file
        fh = logging.FileHandler(log_path)
        fh.setLevel(level)

        # Console handler for outputting logs to console
        ch = logging.StreamHandler()
        ch.setLevel(logging.ERROR)

        # Define log format
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        fh.setFormatter(formatter)
        ch.setFormatter(formatter)

        # Add handlers to the logger if they are not already added
        if not self.logger.hasHandlers():
            self.logger.addHandler(fh)
            self.logger.addHandler(ch)

    def get_logger(self) -> logging.Logger:
        """Return the logger object."""
        return self.logger


logger = Logger(Config.LOG_PATH()).get_logger()

if __name__ == "__main__":
    print(Config.TEMPLATE_PATH)
    print(Config.TEMPLATE_PATH.exists())
    print(Config.OPENAI_API_KEY)
