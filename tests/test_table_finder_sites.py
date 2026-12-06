"""Only the allowlisted sites read the printed grid (specs/pdf-table-engine-table-finder: FR-209, SC-199; plan P7, G10).

The reader finds printed tables (`pdf_layout.reconstruct`); the Record step no longer reads a value from one (FR-202, FR-204). What may still touch the
grid, deciding no value: the evidence lines a model reads and cites (FR-203), a native cell's id for an engine cell, the old statement reader and PDF
import's display-only "not a transactions table" list, and the viewer's Find. This test scans the source for every way the grid is read and fails on a
hit outside the listed places, on a listed place with no hit (a stale entry), and on a hit in a place no one may read it from.

Nothing here runs the app, and nothing is written to `src/`: `hits(path, text)` is a function of the text it is given.
"""

import ast
import io
from pathlib import Path
import re
import tokenize

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "home_manager"
STATIC = SRC / "app" / "static"

# The reading patterns (plan P7), matched against code with comments (and Python docstrings) removed.
PATTERNS = {
    "layout.tables": re.compile(r"\blayout\w*\??\.tables\b"),
    "layout_context.tables": re.compile(r"\blayout_context\??\.tables"),
    "block kind table": re.compile(r"""\.kind\s*[!=]==?\s*["']table["']|["']table["']\s*[!=]==?\s*[\w.?]*\.kind\b"""),
    "project_page(": re.compile(r"\bproject_page\("),
    "evidence_tables(": re.compile(r"\bevidence_tables\("),
    "reported_tables(": re.compile(r"\breported_tables\("),
    "pdf_text comparison": re.compile(r"""[!=]==?\s*["']pdf_text["']|["']pdf_text["']\s*[!=]==?|\bin\s*\([^)]*["']pdf_text["']"""),
    "-layout-table-": re.compile(r"-layout-table-"),
    "table_grid": re.compile(r"\btable_grid\b"),
    "PDFTable": re.compile(r"\bPDFTable\b"),
    "PDFCell": re.compile(r"\bPDFCell\b"),
    "printed_grids(": re.compile(r"\bprinted_grids\("),  # the one helper that reaches a `pdf_text` grid of a shared page (specs/reading-stages, plan H2)
}

MODULE = "<module>"
JS_FUNCTION = re.compile(r"^\s*(?:async\s+)?function\s*\*?\s*(\w+)\s*\(")
JS_METHOD = re.compile(r"^\s*(?:async\s+)?(\w+)\s*\([^)]*\)\s*\{\s*$")
JS_NOT_A_NAME = {"if", "for", "while", "switch", "catch", "function", "return", "else", "with"}


def python_code(text):
    """The text's lines with `#` comments (by `tokenize`) and docstring line ranges blanked; the same line numbers."""
    lines = text.splitlines()
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            row, column = token.start
            lines[row - 1] = lines[row - 1][:column]
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                for row in range(first.lineno, first.end_lineno + 1):
                    lines[row - 1] = ""
    return lines


def python_scopes(text):
    """(first line, last line, qualified name) of every def, class methods as `Class.method`, nested defs as `outer.inner`."""
    found = []

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                found.append((child.lineno, child.end_lineno, name))
                walk(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                walk(child, f"{prefix}{child.name}.")
            else:
                walk(child, prefix)

    walk(ast.parse(text), "")
    return found


def python_function_at(scopes, row):
    """The innermost def holding line `row` (the one that starts last), or MODULE."""
    holding = [scope for scope in scopes if scope[0] <= row <= scope[1]]
    return max(holding, key=lambda scope: (scope[0], -scope[1]))[2] if holding else MODULE


def javascript_code(text):
    """The text's lines with `//` tails and `/* */` comments dropped, leaving quoted strings alone; the same line numbers."""
    lines, block = [], False
    for line in text.splitlines():
        kept, quote, index = [], None, 0
        while index < len(line):
            two = line[index:index + 2]
            if block:
                if two == "*/":
                    block, index = False, index + 2
                else:
                    index += 1
                continue
            char = line[index]
            if quote:
                kept.append(char)
                if char == "\\" and index + 1 < len(line):
                    kept.append(line[index + 1])
                    index += 1
                elif char == quote:
                    quote = None
            elif two == "//":
                break
            elif two == "/*":
                block, index = True, index + 1
            else:
                if char in "\"'`":
                    quote = char
                kept.append(char)
            index += 1
        lines.append("".join(kept))
    return lines


def javascript_function_at(lines, row):
    """The nearest `function name(` or method `name(...) {` at or above line `row` (1-based), or MODULE."""
    for number in range(row, 0, -1):
        line = lines[number - 1]
        found = JS_FUNCTION.match(line) or JS_METHOD.match(line)
        if found and found.group(1) not in JS_NOT_A_NAME:
            return found.group(1)
    return MODULE


def hits(path, text):
    """[(function, line number, pattern name, the code line)] for every reading pattern in `text`, which is a `.py` or `.js` file's text.
    `function` is the innermost `def` (qualified, `Class.method`) or the nearest preceding JS function or method, `<module>` for module level."""
    if str(path).endswith(".js"):
        code, find = javascript_code(text), lambda row: javascript_function_at(lines_of_code, row)
        lines_of_code = code
    else:
        code = python_code(text)
        scopes = python_scopes(text)
        find = lambda row: python_function_at(scopes, row)
    found = []
    for number, line in enumerate(code, 1):
        for name, pattern in PATTERNS.items():
            if pattern.search(line):
                found.append((find(number), number, name, line.strip()))
    return found


def scanned_files():
    """Every file the scan covers: src/home_manager/**/*.py, the static *.js, scripts/*.py and evals/**/*.py."""
    found = [*SRC.rglob("*.py"), *STATIC.glob("*.js"), *(ROOT / "scripts").glob("*.py"), *(ROOT / "evals").rglob("*.py")]
    return sorted(path for path in found if "__pycache__" not in path.parts and "vendor" not in path.parts)


def relative(path):
    return path.relative_to(ROOT).as_posix()


def scan():
    """{(file, function): [(line number, pattern name)]} over every scanned file."""
    found = {}
    for path in scanned_files():
        for function, number, name, _ in hits(path, path.read_text(encoding="utf-8")):
            found.setdefault((relative(path), function), []).append((number, name))
    return found


# --- The allowlist (plan P7, G10): (file, function) -> category ------------------------------------------------------------------------------------------

WHOLE_FILE = "*"
READER, LINES, IDENTITY, OLD_READER, IMPORT_DISPLAY, FIND = "reader", "lines (FR-203)", "cell identity", "old reader (D4)", "import display (OD-5)", "find"

D = "src/home_manager/documents/"
F = "src/home_manager/finance/"
J = "src/home_manager/app/static/"

ALLOWED = {
    # The reader: the layout model and `reconstruct`, which find the printed tables. (Plan P7 also lists `documents/pdf_reader.py` whole file: it holds no
    # reading pattern at START_HEAD or now, so it has no entry; the stale-entry check below would fail on it. Reported to the orchestrator, not dropped silently.)
    (D + "pdf_layout.py", WHOLE_FILE): READER,
    # The shared page's converter and type build, filter and name the grid (specs/reading-stages, plan H2): `printed_grids` is the only way out.
    (D + "page_converters.py", WHOLE_FILE): READER,
    (D + "shared_page.py", WHOLE_FILE): READER,
    # The evidence lines a model reads and cites keep today's ids and text (FR-203).
    (D + "layout_context.py", "native_page"): LINES,
    (D + "layout_context.py", "project_page"): LINES,
    (D + "layout_context.py", "evidence_lines"): LINES,
    (D + "layout_context.py", "evidence_tables"): LINES,
    (D + "layout_context.py", "viewer_context"): LINES,
    (D + "extraction.py", "units"): LINES,
    # An engine cell takes a native cell's id when its words are exactly that cell (`PageMap.native_cell`); a statement's table id.
    (F + "paystub_tables.py", "PageMap.__init__"): IDENTITY,
    (D + "table_engine.py", "read_page"): IDENTITY,
    (F + "statement_tables.py", "Reader.__init__"): IDENTITY,
    # The old statement reader, until "Remove the old statement path" deletes it.
    (F + "pdf_import.py", MODULE): OLD_READER,
    (F + "pdf_import.py", "native_rows"): OLD_READER,
    (F + "pdf_import.py", "structure"): OLD_READER,
    ("scripts/statement_diagnose.py", MODULE): OLD_READER,
    # PDF import's display-only "not a transactions table" entries for printed tables no row used.
    (F + "pdf_import.py", "as_analysis"): IMPORT_DISPLAY,
    (F + "pdf_import.py", "other_top"): IMPORT_DISPLAY,
    # Find: a cited printed cell or row id resolves through the saved layout; engines label their cell references `pdf_text` (`native_values.reference`).
    (J + "trace.js", "showPage"): FIND,
    (J + "trace.js", "highlight"): FIND,
    (J + "receipt.js", "citedTargets"): FIND,
    (J + "receipt.js", "ledgerRows"): FIND,
    (J + "receipt.js", "paystubBreakdown"): FIND,
    (J + "document_v2.js", "doc2Fields"): FIND,
    (J + "document_v2.js", "doc2RowSources"): FIND,
    (J + "document_v2.js", "doc2Other"): FIND,
}

# Places that decide a value, build a prompt or draw the viewer's tables: none may read the grid, and none may be on the allowlist (G10).
FORBIDDEN_FILES = (D + "native_values.py", D + "reasoning.py", J + "app.js", J + "ui.js", J + "finance.js")
FORBIDDEN_IN_FILES = {D + "extraction.py": {"units"}}  # extraction's only entry is the evidence line builder; its prompt, anchoring and viewer code have none.
FORBIDDEN_FUNCTIONS = {(J + "trace.js", "render")}


def allowed(file, function):
    return ALLOWED.get((file, function)) or ALLOWED.get((file, WHOLE_FILE))


def test_sc199_every_hit_lies_in_an_allowlisted_file_and_function_with_a_category():
    found = scan()
    assert found, "the scan found nothing: the patterns or the file list are broken"
    unlisted = {site: where for site, where in found.items() if not allowed(*site)}
    assert not unlisted, "reads of the printed grid outside the allowlist (file, function): [line, pattern]\n" + "\n".join(f"{site}: {where}" for site, where in sorted(unlisted.items()))
    assert {allowed(*site) for site in found} <= {READER, LINES, IDENTITY, OLD_READER, IMPORT_DISPLAY, FIND}
    assert set(ALLOWED.values()) <= {READER, LINES, IDENTITY, OLD_READER, IMPORT_DISPLAY, FIND}


def test_sc199_no_allowlist_entry_has_gone_stale():
    found = scan()
    stale = [entry for entry in ALLOWED if not any(file == entry[0] and (entry[1] in (WHOLE_FILE, function)) for file, function in found)]
    assert not stale, f"allowlist entries with no hit any more (remove them, or the site moved): {stale}"


def test_sc199_no_entry_is_in_a_place_that_decides_a_value_builds_a_prompt_or_draws_the_tables_and_none_reads_there():
    assert not [entry for entry in ALLOWED if entry[0] in FORBIDDEN_FILES or entry in FORBIDDEN_FUNCTIONS]
    assert {function for (file, function) in ALLOWED if file == D + "extraction.py"} == FORBIDDEN_IN_FILES[D + "extraction.py"]
    for file in FORBIDDEN_FILES:
        assert (ROOT / file).exists(), file
        assert not hits(file, (ROOT / file).read_text(encoding="utf-8")), file
    drawn = {function for function, *_ in hits("trace.js", (ROOT / (J + "trace.js")).read_text(encoding="utf-8"))}
    assert drawn == {"showPage", "highlight"} and not {function for _, function in FORBIDDEN_FUNCTIONS} & drawn  # trace.js `render` draws the tables from the run's data.


def test_sc199_the_scan_covers_the_python_and_javascript_files_it_should():
    names = {relative(path) for path in scanned_files()}
    assert {D + "pdf_layout.py", D + "layout_context.py", F + "pdf_import.py", J + "trace.js", J + "document_v2.js", "scripts/statement_diagnose.py", "evals/run.py"} <= names
    assert not [name for name in names if "/vendor/" in name or name.startswith("tests/")]


SELF_TEST_HIT = """
def somewhere_else(page):
    for t in page.layout.tables:
        amount = t.cells[0].text
    return amount
"""


def test_sc199_step_4_self_test_a_read_in_a_function_not_on_the_list_is_reported():
    """A temporary module text (nothing is written to `src/`): the scanner names the function and the line."""
    found = hits(Path("src/home_manager/finance/elsewhere.py"), SELF_TEST_HIT)
    assert [(function, number, name) for function, number, name, _ in found] == [("somewhere_else", 3, "layout.tables")]
    assert not allowed("src/home_manager/finance/elsewhere.py", "somewhere_else")


@pytest.mark.parametrize("text, expected", [
    ("def f(layout_page):\n    return layout_page.tables\n", [("f", "layout.tables")]),
    ("def f(layout):\n    return layout and layout.tables\n", [("f", "layout.tables")]),
    ("def f(block):\n    return block.kind == \"table\"\n", [("f", "block kind table")]),
    ("def f(block):\n    return \"table\" != block.kind\n", [("f", "block kind table")]),
    ("def f(page):\n    return project_page(page)\n", [("f", "project_page(")]),
    ("def f(page):\n    return evidence_tables(page) + reported_tables(page)\n", [("f", "evidence_tables("), ("f", "reported_tables(")]),
    ("def f(table):\n    return table.source == \"pdf_text\"\n", [("f", "pdf_text comparison")]),
    ("def f(table):\n    return table.source in (\"pdf_text\", \"vision\")\n", [("f", "pdf_text comparison")]),
    ("def f(table):\n    return f\"{page}-layout-table-1\"\n", [("f", "-layout-table-")]),
    ("def f(x):\n    return table_grid(x), PDFTable, PDFCell\n", [("f", "table_grid"), ("f", "PDFTable"), ("f", "PDFCell")]),
    ("class A:\n    def method(self, layout_context):\n        return layout_context.tables\n", [("A.method", "layout.tables"), ("A.method", "layout_context.tables")]),
    ("def outer():\n    def inner(layout):\n        return layout.tables\n    return inner\n", [("outer.inner", "layout.tables")]),
    ("import x\nlayout.tables\n", [(MODULE, "layout.tables")]),
])
def test_sc199_self_test_every_pattern_is_found_in_the_innermost_function(text, expected):
    assert [(function, name) for function, _, name, _ in hits("a.py", text)] == expected


@pytest.mark.parametrize("text", [
    "def f(layout):\n    \"\"\"Reads layout.tables and project_page(x) in prose.\"\"\"\n    return 1\n",
    "def f(layout):\n    return 1  # layout.tables is not read here\n",
    "\"\"\"Module doc: layout.tables, table_grid, PDFTable.\"\"\"\n\nx = 1\n",
    "class A:\n    \"\"\"project_page( in a class docstring\"\"\"\n",
    "def f(rows):\n    return [table for table in rows if table.kind == \"cell\"]\n",
    "def f(table):\n    return table.source == \"engine\"\n",
])
def test_sc199_self_test_docstrings_comments_and_other_values_are_not_reads(text):
    assert hits("a.py", text) == []


def test_sc199_self_test_javascript_functions_methods_and_comments():
    text = (
        "// layout.tables in a comment\n"
        "function showThings(page) {\n"
        "  const t = page.layout?.tables || [];  // not a comment-only line\n"
        "  return t;\n"
        "}\n"
        "const holder = {\n"
        "  highlight(id) {\n"
        "    if (id) {\n"
        "      return cell.source === \"pdf_text\";\n"
        "    }\n"
        "  },\n"
        "};\n"
        "const url = \"http://example/\"; const x = layout.tables; /* table_grid */ const y = 1;\n"
        "/* PDFTable\n   spans lines project_page( */\n"
    )
    assert [(function, number, name) for function, number, name, _ in hits("a.js", text)] == [
        ("showThings", 3, "layout.tables"), ("highlight", 9, "pdf_text comparison"), ("highlight", 13, "layout.tables")]
