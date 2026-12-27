from pathlib import Path

import pymupdf
from IPython.display import Image, display

PAPER = Path(__file__).resolve().parent
DATA = PAPER / "data"
FIGURES = PAPER / "figures"
TABLES = PAPER / "tables"
FIGURES.mkdir(exist_ok=True)
TABLES.mkdir(exist_ok=True)
# Keep the PDF bytes stable between runs: matplotlib otherwise stamps the current time.
NO_DATES = {"CreationDate": None, "ModDate": None}


def preview_pdf(path):
    """Embed the final manuscript panel so readers can open the notebook offline."""
    with pymupdf.open(path) as document:
        image = document[0].get_pixmap(dpi=144)
    display(Image(data=image.tobytes("png")))


def write_table(name, text):
    """Write a LaTeX table with LF line endings, as stored in the Overleaf project."""
    (TABLES / name).write_text(text, encoding="utf-8", newline="\n")
