"""This module contains the configuration for the depodx package."""
import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

# Path to save the deposition outputs
# DEPO_SAVE_DIR = Path(os.getenv('DEPO_SAVE_DIR', 'depo_outputs'))

# Logging configuration
LOG_PATH = Path(os.getenv('LOG_PATH', 'logs'))
LOG_LEVEL = eval(f"logging.{os.getenv('LOG_LEVEL', 'DEBUG')}")
LOG_LEVEL = logging.DEBUG  # Ensure this is set to DEBUG or the desired level


class Logger:
    """A class to create a logger object."""

    def __init__(self, name: str, level: Optional[int] = None):
        """Initialize the logger object."""
        pth = Path(name)
        log_path = LOG_PATH.joinpath(f"{pth.stem}.log")
        print(log_path)

        # Get logger for the specific module
        self.logger = logging.getLogger(name)

        # Set the default level for the root logger
        if level is None:
            level = LOG_LEVEL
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


