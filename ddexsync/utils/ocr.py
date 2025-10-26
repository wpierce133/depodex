import logging
import multiprocessing
import subprocess
from pathlib import Path
from typing import List, Optional, Union

from ddexsync.config import Config  # Adjust as needed

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


class OCRMyPDFProcessor:
    def __init__(
        self,
        input_pdf: Union[str, Path],
        output_pdf: Optional[Union[str, Path]] = None,
        force_ocr: bool = False,
    ):
        """
        Initialize OCRMyPDFProcessor.

        Args:
            input_pdf (Union[str, Path]): Input PDF or image file.
            output_pdf (Optional[Union[str, Path]]): Output file.
                If None, appends _ocr to the input filename.
            force_ocr (bool): Whether to force OCR even if text is detected.
        """
        self.input_pdf = Path(input_pdf).resolve()

        if output_pdf is None:
            self.output_pdf = self.input_pdf.with_stem(
                f"{self.input_pdf.stem}_ocr"
            )
        else:
            self.output_pdf = Path(output_pdf).resolve()

        self.force_ocr = force_ocr

    def is_pdf(self) -> bool:
        """Determines if the input file is a PDF."""
        return self.input_pdf.suffix.lower() == ".pdf"

    def create_user_words_file(self) -> Path:
        """
        Creates a user words dictionary file if it doesn't exist.
        Ensures numbers 1-25 are always recognized.
        """
        wordlist_path = self.input_pdf.parent / "user_words.txt"

        if not wordlist_path.exists():
            logger.info("Creating user_words.txt: %s", wordlist_path)
            with open(wordlist_path, "w") as f:
                for i in range(1, 26):  # Write numbers 1-25
                    f.write(f"{i}\n")

        return wordlist_path

    def create_user_patterns_file(self) -> Path:
        """
        Creates a Tesseract user patterns file that forces recognition of
        single-digit and double-digit numbers using Tesseract's native patterns.
        """
        patterns_path = self.input_pdf.parent / "user_patterns.txt"

        if not patterns_path.exists():
            logger.info("Creating user_patterns.txt: %s", patterns_path)
            with open(patterns_path, "w") as f:
                # Use Tesseract's native pattern format for numbers:
                f.write(r"\d" + "\n")
                f.write(r"\d\d" + "\n")
        return patterns_path

    def create_tesseract_config(self) -> Path:
        """
        Creates a custom Tesseract configuration file if it doesn't exist.
        This configuration disables dictionary correction and DAWG lookups,
        forces numeric mode, lowers the minimum x-height, and disables rejection
        heuristics that might otherwise filter out your left-column numbers.
        Note: Format options as key=value pairs.
        """
        config_path = self.input_pdf.parent / "tesseract_config.txt"

        if not config_path.exists():
            logger.info("Creating Tesseract config: %s", config_path)
            with open(config_path, "w") as f:
                # Whitelist digits, letters, and basic punctuation.
                f.write("tessedit_char_whitelist=0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz.-,:\n")
                # Disable dictionary correction so numbers are not altered/removed.
                f.write("tessedit_enable_dict_correction=0\n")
                f.write("load_system_dawg=0\n")
                f.write("load_freq_dawg=0\n")
                f.write("load_unambig_dawg=0\n")
                # Create hOCR output for debugging (optional)
                f.write("tessedit_create_hocr=1\n")
                # Invert the image if necessary (adjust if needed)
                f.write("tessedit_do_invert=1\n")
                # Lower the minimum x-height so smaller text is detected
                f.write("textord_min_xheight=5\n")
                f.write("numeric_punctuation=T\n")
                # Force numeric mode so Tesseract better recognizes numbers
                f.write("classify_bln_numeric_mode=1\n")
                # Use a page segmentation mode that may help include marginal numbers.
                f.write("tessedit_pageseg_mode=11\n")
                # Disable rejection heuristics
                f.write("textord_no_rejects=1\n")
                f.write("textord_noise_rejwords=0\n")
                # Preserve inter-word spaces (may help with left margin numbers)
                f.write("preserve_interword_spaces=1\n")
        return config_path

    def run_ocr(
        self,
        deskew: bool = True,         # pdfsandwich does its own deskewing
        remove_background: bool = True,  # pdfsandwich ignores this option
        optimize_pdf: bool = True,     # pdfsandwich handles PDF optimization internally
        rotate_pages: bool = True,     # pdfsandwich auto-rotates pages
        rotate_threshold: float = 2.0, # not used by pdfsandwich
        upsample_dpi: int = 300,       # used as OCR resolution via -resolution
        pdf_output_type: str = "pdfa", # not applicable with pdfsandwich
        pdf_renderer: str = "sandwich",# not applicable with pdfsandwich
        jobs: Optional[int] = None,    # pdfsandwich doesn't support parallel jobs option
        skip_text: bool = False,       # pdfsandwich forces OCR if needed
        test_page: Optional[int] = None,  # pdfsandwich processes the entire document
        use_tesseract_config: bool = False,  # Option to pass custom Tesseract options
    ) -> None:
        """
        Perform OCR on a PDF using pdfsandwich.
        This creates a searchable "sandwich" PDF by overlaying OCR text on the original.
        """
        if not self.input_pdf.exists():
            logger.error("Input file not found: %s", self.input_pdf)
            raise FileNotFoundError(f"File not found: {self.input_pdf}")

        logger.info("Starting pdfsandwich OCR: %s → %s", self.input_pdf, self.output_pdf)

        pdfsandwich_cmd = ["pdfsandwich"]

        # If force OCR is requested, add the force flag.
        if self.force_ocr:
            pdfsandwich_cmd.append("-f")

        # Set the resolution (dpi) for OCR using pdfsandwich's -resolution option.
        pdfsandwich_cmd.extend(["-resolution", str(upsample_dpi)])
        # Set the language.
        pdfsandwich_cmd.extend(["-lang", "eng"])

        # If using custom Tesseract config, read the config file and
        # combine its options (plus user words/patterns) into a single string.
        if use_tesseract_config:
            config_path = self.create_tesseract_config()
            wordlist_path = self.create_user_words_file()
            patterns_path = self.create_user_patterns_file()
            try:
                with open(config_path, "r") as f:
                    tess_options = f.read().strip().replace("\n", " ")
            except Exception as e:
                logger.error("Failed to read Tesseract config: %s", e)
                raise

            # Append user words and patterns file parameters.
            tess_options += " tessedit_user_words_file=" + str(wordlist_path)
            tess_options += " tessedit_user_patterns_file=" + str(patterns_path)
            # Pass the options via pdfsandwich's -tesso option.
            pdfsandwich_cmd.extend(["-tesso", tess_options])

        # Set the output file.
        pdfsandwich_cmd.extend(["-o", str(self.output_pdf)])
        # Finally, add the input file.
        pdfsandwich_cmd.append(str(self.input_pdf))

        try:
            logger.info("Executing: %s", " ".join(pdfsandwich_cmd))
            subprocess.run(pdfsandwich_cmd, check=True)
            logger.info("pdfsandwich OCR completed: %s", self.output_pdf)
        except subprocess.CalledProcessError as e:
            logger.error("pdfsandwich OCR failed: %s", e)
            raise RuntimeError(f"pdfsandwich OCR failed: {e}") from e


def process_multiple_pdfs(
    pdf_list: List[Union[str, Path]],
    deskew: bool = True,
    optimize_pdf: bool = True,
    rotate_pages: bool = True,
    rotate_threshold: float = 2.0,
    upsample_dpi: int = 150,
    pdf_output_type: str = "pdfa",
    pdf_renderer: str = "sandwich",
    jobs: Optional[int] = None,
    skip_text: bool = False,
    test_page: Optional[int] = None,
    use_tesseract_config: bool = False,
) -> None:
    """
    Process a list of PDFs sequentially while each OCR job fully utilizes available CPU cores.
    """
    for pdf in pdf_list:
        processor = OCRMyPDFProcessor(pdf)
        processor.run_ocr(
            deskew=deskew,
            optimize_pdf=optimize_pdf,
            rotate_pages=rotate_pages,
            rotate_threshold=rotate_threshold,
            upsample_dpi=upsample_dpi,
            pdf_output_type=pdf_output_type,
            pdf_renderer=pdf_renderer,
            jobs=jobs,
            skip_text=skip_text,
            test_page=test_page,
            use_tesseract_config=use_tesseract_config,
        )


# Example Usage
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s"
    )

    bpath = Config.BASE_PATH()
    ocr_path = bpath.joinpath("needs_ocr")

    if not ocr_path.exists():
        logger.error("OCR directory does not exist: %s", ocr_path)
        raise FileNotFoundError("OCR directory not found.")

    pdf_files = list(ocr_path.glob("*.pdf"))

    # Process PDFs (for testing, only page 4 is processed)
    process_multiple_pdfs(pdf_files, test_page=4, use_tesseract_config=True)
