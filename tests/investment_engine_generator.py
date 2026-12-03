"""The investment layout generator's cases as PDFs (specs/pdf-table-engine-investments/test-contract.md SC-187).

`evals/investment_pdf_layouts.py` draws each file (positions, texts and the expected holdings, ending values and split); this module only turns a layout into a PDF with
`tests/test_pdf.py make_pdf`, so tests can read it with the real reader. The seed is fixed: the same cases come out every run.
"""

from evals import investment_pdf_layouts
from test_pdf import make_pdf

SEED = 20261201
CASES = 120


def layout(index, seed=SEED, **choices):
    return investment_pdf_layouts.make(seed, index, **choices)


def build(path, case):
    """Write the case's PDF to `path` and return the path."""
    make_pdf(path, case.pages)
    return path
