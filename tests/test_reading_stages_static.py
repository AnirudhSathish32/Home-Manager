"""Only the allowed code reads a `PDFLayout`; everything else reads the shared page (specs/reading-stages: FR-04, CK-STATIC.1 - .5).

An AST scan of `src/home_manager`: every reference to the name `PDFLayout` (and the layout's own part types) and every `.layout` attribute read is either in an allowed reader
(`pdf_reader`, `pdf_layout`, the converters, and the three preview-size expressions inside `ReceiptService.publish`) or in a listed exemption (an attribute called `layout` that
holds the engine's column layout, not a `PDFLayout`). A stale exemption fails the test, like the allowlist of tests/test_table_finder_sites.py. `PageView` is built only from a shared
page: every call passes an expression the scan traces to one, and a `PDFLayout` is refused at run time.

The cleanup scan (CK-STATIC.6) belongs to the slice that adds it; this file holds the scans of the move itself and, from SL-05, the shadow engine's (SC-11.4, `-k shadow`).
"""

import ast
from pathlib import Path
import re
import subprocess

import pytest

from home_manager.documents.pdf_layout import PDFLayout
from home_manager.documents.table_engine import PageView

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "home_manager"
STATIC = SRC / "app" / "static"
LAYOUT_TYPES = {"PDFLayout", "PDFTable", "PDFCell", "PDFWord", "PDFCharacter", "PDFLayoutLine", "PDFLayoutBlock"}

# CK-STATIC.1: the allowed readers (FR-04) ...
ALLOWED_FILES = {"documents/pdf_reader.py", "documents/pdf_layout.py", "documents/page_converters.py"}
# ... and, inside `ReceiptService.publish`, the preview-size check: exactly these three expressions.
PUBLISH_FILE, PUBLISH_FUNCTION = "documents/receipt_service.py", "ReceiptService.publish"
PUBLISH_EXPRESSIONS = {"page.layout is None", "page.layout.preview_width", "page.layout.preview_height"}
# ... and the exemptions: (file, function or None for anywhere, expression) -> why that `layout` is not a `PDFLayout`. A stale entry fails.
EXEMPT = {
    ("documents/table_engine.py", None, "opened.layout"): "an open table's column `Layout` (the engine's own type), not a `PDFLayout`",
    ("documents/table_engine.py", "Open.relabel", "self.layout"): "the same column `Layout`, on the open table itself",
}
# CK-STATIC.4: the engines, the handoff, search, extraction and the seven finance modules (OD-4).
READERS_OF_SHARED_PAGES = [
    "documents/table_engine.py", "documents/charge_tables.py", "documents/pay_tables.py", "documents/item_tables.py", "documents/holding_tables.py",
    "documents/layout_context.py", "documents/extraction.py",
    "finance/pdf_import.py", "finance/statement_rows.py", "finance/statement_tables.py", "finance/receipt_tables.py", "finance/bill_tables.py",
    "finance/paystub_tables.py", "finance/investment_tables.py",
]
NOT_READERS_OF_LAYOUTS = [*READERS_OF_SHARED_PAGES, "library/text_index.py"]
SHARED_MODULES = {"shared_page", "page_converters"}
# `pay_tables` imports exactly the modules tests/test_paystub_engine.py pins, so it takes `pages_of` from the engine that re-exports it.
BY_THE_ENGINE = {"documents/pay_tables.py"}


def source_files():
    return sorted(path for path in SRC.rglob("*.py") if "__pycache__" not in path.parts)


def relative(path):
    return path.relative_to(SRC).as_posix()


def parse(path):
    return ast.parse(path.read_text(encoding="utf-8"))


def scopes_of(tree):
    """{node: qualified name of the def or class holding it} for every node of `tree` ("" at module level)."""
    found = {}

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                found[child] = name
                walk(child, f"{name}.")
            else:
                found[child] = prefix.rstrip(".")
                walk(child, prefix)

    walk(tree, "")
    return found


def layout_reads(path):
    """[(line, function, expression, whole)] of every `.layout` attribute read in a file: `expression` is the attribute itself (`page.layout`), `whole` the read it is part of
    (`page.layout.preview_width`, `page.layout is None`)."""
    tree = parse(path)
    scopes = scopes_of(tree)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "layout":
            parent = parents.get(node)
            whole = node
            if isinstance(parent, ast.Attribute) and parent.value is node:
                whole = parent
            elif isinstance(parent, ast.Compare) and parent.left is node and len(parent.ops) == 1 and isinstance(parent.ops[0], ast.Is) \
                    and isinstance(parent.comparators[0], ast.Constant) and parent.comparators[0].value is None:
                whole = parent
            found.append((node.lineno, scopes.get(node, ""), ast.unparse(node), ast.unparse(whole)))
    return found


def layout_names(path):
    """[(line, name)] of every reference to a layout type: a name, an attribute, an import."""
    found = []
    for node in ast.walk(parse(path)):
        if isinstance(node, ast.Name) and node.id in LAYOUT_TYPES:
            found.append((node.lineno, node.id))
        elif isinstance(node, ast.Attribute) and node.attr in LAYOUT_TYPES:
            found.append((node.lineno, node.attr))
        elif isinstance(node, ast.ImportFrom):
            found += [(node.lineno, alias.name) for alias in node.names if alias.name in LAYOUT_TYPES]
    return found


# --- CK-STATIC.1 -------------------------------------------------------------------------------------------------------------------------------------------

def test_ck_static_1_only_the_allowed_code_reads_a_pdf_layout():
    unlisted, used = [], set()
    for path in source_files():
        name = relative(path)
        if name in ALLOWED_FILES:
            continue
        for line, name_found in layout_names(path):
            unlisted.append(f"{name}:{line}: the name {name_found}")
        for line, function, expression, whole in layout_reads(path):
            if name == PUBLISH_FILE and function == PUBLISH_FUNCTION and whole in PUBLISH_EXPRESSIONS:
                used.add(("publish", whole))
                continue
            exemption = next((key for key in EXEMPT if key[0] == name and key[2] == expression and key[1] in (None, function)), None)
            if exemption:
                used.add(exemption)
                continue
            unlisted.append(f"{name}:{line}: {expression} (in {function or 'module level'})")
    assert not unlisted, "reads of a PDFLayout outside the allowed readers:\n" + "\n".join(unlisted)
    stale = [key for key in EXEMPT if key not in used] + [("publish", expression) for expression in PUBLISH_EXPRESSIONS if ("publish", expression) not in used]
    assert not stale, f"allowlist or exemption entries with no hit any more: {stale}"


def test_ck_static_1_the_scan_sees_what_it_should():
    """The scan finds the readers it allows and flags a read of a layout through any expression: it is not blind."""
    assert {relative(path) for path in source_files()} >= {*ALLOWED_FILES, *READERS_OF_SHARED_PAGES, PUBLISH_FILE}
    assert any(layout_names(SRC / "documents" / "pdf_reader.py")) and any(layout_reads(SRC / "documents" / "pdf_reader.py"))
    assert layout_reads(SRC / PUBLISH_FILE)
    probe = ast.parse("def f(page):\n    return page.layout.words, item.layout, view.layout\n")
    assert sorted(ast.unparse(node) for node in ast.walk(probe) if isinstance(node, ast.Attribute) and node.attr == "layout") == ["item.layout", "page.layout", "view.layout"]


# --- CK-STATIC.1a ------------------------------------------------------------------------------------------------------------------------------------------

SHARED_MAKERS = {"shared_of", "pages_of", "convert_layout", "convert_saved_image", "convert_saved_image_page"}
SHARED_ANNOTATIONS = {"SharedPage", "list[SharedPage]"}
# A `PageView(` call the scan cannot trace to a shared page, with the reason: none today.
UNTRACED = {}


class Trace(ast.NodeVisitor):
    """Walks a file, keeping for each function the names that hold a shared page (a parameter annotated `SharedPage`, a name assigned from `shared_of`/`pages_of`/a
    converter, a loop or comprehension variable over such a thing), and records every `PageView(...)` call with whether its argument is traceable to one."""

    def __init__(self):
        self.env = [set()]
        self.calls = []

    def traced(self, node):
        env = self.env[-1]
        if isinstance(node, ast.Call):
            func = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else None
            if func in SHARED_MAKERS:
                return True
            return func == "next" and bool(node.args) and self.traced(node.args[0])
        if isinstance(node, ast.Name):
            return node.id in env
        if isinstance(node, ast.Subscript):
            return self.traced(node.value)
        if isinstance(node, (ast.GeneratorExp, ast.ListComp)):
            return self.comprehension(node, lambda: self.traced(node.elt))
        if isinstance(node, ast.DictComp):
            return self.comprehension(node, lambda: self.traced(node.value))
        return False

    def comprehension(self, node, check):
        self.env.append(set(self.env[-1]))
        try:
            for generator in node.generators:
                if self.traced(generator.iter) and isinstance(generator.target, ast.Name):
                    self.env[-1].add(generator.target.id)
            return check()
        finally:
            self.env.pop()

    def visit_FunctionDef(self, node):
        self.env.append(set(self.env[-1]))
        for argument in [*node.args.args, *node.args.kwonlyargs]:
            if argument.annotation is not None and ast.unparse(argument.annotation) in SHARED_ANNOTATIONS:
                self.env[-1].add(argument.arg)
        for statement in node.body:
            self.visit(statement)
        self.env.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Assign(self, node):
        self.generic_visit(node)
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and self.traced(node.value):
            self.env[-1].add(node.targets[0].id)

    def visit_For(self, node):
        if self.traced(node.iter) and isinstance(node.target, ast.Name):
            self.env[-1].add(node.target.id)
        self.generic_visit(node)

    def visit_comprehension_node(self, node):
        self.env.append(set(self.env[-1]))
        for generator in node.generators:
            self.visit(generator.iter)
            if self.traced(generator.iter) and isinstance(generator.target, ast.Name):
                self.env[-1].add(generator.target.id)
        for part in ([node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]):
            self.visit(part)
        self.env.pop()

    visit_ListComp = visit_SetComp = visit_GeneratorExp = visit_DictComp = visit_comprehension_node

    def visit_Call(self, node):
        func = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else None
        if func == "PageView":
            self.calls.append((node.lineno, bool(node.args) and self.traced(node.args[0]), ast.unparse(node)))
        self.generic_visit(node)


def test_ck_static_1a_i_page_view_is_built_only_from_a_shared_page():
    untraced, files = [], set()
    for path in source_files():
        trace = Trace()
        trace.visit(parse(path))
        for line, traced, expression in trace.calls:
            files.add(relative(path))
            if not traced and (relative(path), expression) not in UNTRACED:
                untraced.append(f"{relative(path)}:{line}: {expression}")
    assert files == {"documents/table_engine.py", "documents/charge_tables.py", "documents/pay_tables.py", "documents/item_tables.py", "documents/holding_tables.py",
                     "finance/pdf_import.py", "finance/statement_rows.py", "finance/statement_tables.py"}, f"the scan is not looking where the PageView(...) calls are: {files}"
    assert not untraced, "PageView(...) built from something the scan cannot trace to a shared page:\n" + "\n".join(untraced)
    stale = [key for key in UNTRACED if not any(relative(path) == key[0] and key[1] in path.read_text(encoding="utf-8") for path in source_files())]
    assert not stale, stale


def test_ck_static_1a_i_the_trace_refuses_a_layout_and_an_unannotated_parameter():
    """The tracing is not a rubber stamp: a layout, a `.layout` read and a bare parameter are untraced; a `shared_of(...)` result and an annotated parameter are traced."""
    def calls(text):
        trace = Trace()
        trace.visit(ast.parse(text))
        return [traced for _, traced, _ in trace.calls]

    assert calls("def f(page):\n    PageView(page.layout)\n") == [False]
    assert calls("def f(layout):\n    PageView(layout)\n") == [False]
    assert calls("def f(page):\n    PageView(shared_of(page))\n") == [True]
    assert calls("def f(page: SharedPage):\n    PageView(page)\n") == [True]
    assert calls("def f(result):\n    return {p.number: PageView(p) for p in pages_of(result)}\n") == [True]
    assert calls("def f(result):\n    for p in pages_of(result):\n        PageView(p)\n") == [True]
    assert calls("def f(result):\n    return PageView(next(p for p in pages_of(result) if p.number == 1))\n") == [True]


def test_ck_static_1a_i_the_constructor_is_annotated_with_the_shared_page():
    tree = parse(SRC / "documents" / "table_engine.py")
    constructor = next(item for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == "PageView"
                       for item in node.body if isinstance(item, ast.FunctionDef) and item.name == "__init__")
    annotations = {argument.arg: ast.unparse(argument.annotation) for argument in constructor.args.args if argument.annotation is not None}
    assert annotations == {"page": "SharedPage"}


def test_ck_static_1a_ii_a_page_view_of_a_pdf_layout_is_refused():
    """Constructing the view from a `PDFLayout` (or anything that is not a shared page) raises `TypeError`."""
    import reading_stages_fixtures as rsf
    page = rsf.generator_reading("statement", 0).pages[0]
    with pytest.raises(TypeError):
        PageView(page.layout)
    with pytest.raises(TypeError):
        PageView(page)
    assert isinstance(page.layout, PDFLayout)


# --- CK-STATIC.2, .3 ---------------------------------------------------------------------------------------------------------------------------------------

def test_ck_static_2_pass_through_code_has_no_layout_access():
    """`ReceiptService.get` (and `load`, `view`) serialise the saved result and `documents/donations.py` copies it: neither reads `.layout`."""
    assert not layout_reads(SRC / "documents" / "donations.py") and not layout_names(SRC / "documents" / "donations.py")
    found = {function for _, function, _, _ in layout_reads(SRC / PUBLISH_FILE)}
    assert found == {PUBLISH_FUNCTION}, f"a read of `.layout` in the service outside publish: {found}"  # so not in `get`, `load` or `view`


def test_ck_static_3_the_browser_reads_a_layout_only_in_the_trace_viewer():
    """`.layout` (not `.layout_context`, not `-layout-`) appears in `app/static/**/*.js|html` only in `trace.js` (a follow-up moves it, docs/open-work.md)."""
    pattern = re.compile(r"\.layout\b")
    found = {path.relative_to(STATIC).as_posix() for path in [*STATIC.rglob("*.js"), *STATIC.rglob("*.html")]
             if "vendor" not in path.parts and pattern.search(path.read_text(encoding="utf-8"))}
    assert found == {"trace.js"}, found


# --- CK-STATIC.4 -------------------------------------------------------------------------------------------------------------------------------------------

def imports_of(path):
    return [node for node in ast.walk(parse(path)) if isinstance(node, (ast.Import, ast.ImportFrom))]


def test_ck_static_4_the_engines_handoff_search_extraction_and_finance_layers_do_not_import_a_layout():
    for name in NOT_READERS_OF_LAYOUTS:
        path = SRC / name
        assert not layout_names(path), f"{name} names a PDF layout type: {layout_names(path)}"
    # The engines' one use of the layout module is its two geometry helpers, functions and not the type.
    helpers = [alias.name for node in imports_of(SRC / "documents" / "table_engine.py") if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("pdf_layout")
               for alias in node.names]
    assert helpers == ["point", "visual_box"]


def test_ck_static_4_each_reader_of_pages_imports_the_shared_page():
    missing = []
    for name in READERS_OF_SHARED_PAGES:
        if name in BY_THE_ENGINE:
            names = {alias.name for node in imports_of(SRC / name) if isinstance(node, ast.ImportFrom) and (node.module or "") == "table_engine" for alias in node.names}
            if not names & {"pages_of", "SharedPage"}:
                missing.append(name)
            continue
        modules = {(node.module or "").split(".")[-1] for node in imports_of(SRC / name) if isinstance(node, ast.ImportFrom)}
        if not modules & SHARED_MODULES:
            missing.append(name)
    assert not missing, f"no import of the shared page or its converters: {missing}"


# --- CK-STATIC.5 / SC-14.3 ---------------------------------------------------------------------------------------------------------------------------------

# The existing test files this feature edits, with the reason (plan P12; H1, H2). Every other file under tests/ that exists at b98b017 is untouched.
EDITED_TESTS = {
    "tests/test_bill_engine.py": "H1: PageView(<PDFLayout>) -> PageView(shared_of(<page>))",
    "tests/test_bill_engine_record.py": "H1: the fake page with a fake layout becomes a minimal shared page",
    "tests/test_statement_rebuild.py": "H1: PageView(<PDFLayout>) -> PageView(shared_of(<page>))",
    "tests/test_paystub_engine.py": "H1: PageView(<PDFLayout>) -> PageView(shared_of(<page>))",
    "tests/test_receipt_engine.py": "H1: PageView(<PDFLayout>) -> PageView(shared_of(<page>))",
    "tests/test_table_engine.py": "H1: PageView(<PDFLayout>) -> PageView(shared_of(<page>)); view.layout.words -> view.page.pieces",
    "tests/test_pdf_imports.py": "H1: PageView(<PDFLayout>) -> PageView(shared_of(<page>))",
    "tests/test_investment_engine.py": "H1: PageView(<PDFLayout>) -> PageView(shared_of(<page>))",
    "tests/test_table_finder_sites.py": "H2: PATTERNS and ALLOWED only",
}
BASE_COMMIT = "b98b017"


def git(*arguments):
    return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=False)


def without_view_argument(line):
    """`line` with the argument of every `PageView(...)` call blanked (balanced parentheses) and a view's `layout.words` read as its `page.pieces`: what an H1 edit may change."""
    out, index = [], 0
    line = line.replace("view.layout.words", "view.page.pieces")  # H1: the words of a view's layout are its page's pieces
    while index < len(line):
        start = line.find("PageView(", index)
        if start < 0:
            out.append(line[index:])
            break
        out.append(line[index:start] + "PageView(")
        depth, cursor = 1, start + len("PageView(")
        while cursor < len(line) and depth:
            depth += {"(": 1, ")": -1}.get(line[cursor], 0)
            cursor += 1
        out.append(")")
        index = cursor
    return "".join(out)


def test_ck_static_5_existing_tests_differ_from_the_base_only_where_the_plan_lists_them():
    """SC-14.3: no existing test file differs from `b98b017` except the plan's H1 and H2 lists, and in those no assertion changed: a changed line holding an `assert` differs only
    inside a `PageView(...)` argument (skipped without the base commit, e.g. in a shallow clone)."""
    if git("cat-file", "-t", BASE_COMMIT).stdout.strip() != "commit":
        pytest.skip(f"{BASE_COMMIT} is not in this checkout")
    changed = git("diff", "--name-only", "--diff-filter=M", BASE_COMMIT, "--", "tests").stdout.split()
    assert sorted(set(changed) - set(EDITED_TESTS)) == [], "existing test files changed outside the plan's list"
    for name in changed:
        old = git("show", f"{BASE_COMMIT}:{name}").stdout.splitlines()
        new = (ROOT / name).read_text(encoding="utf-8").splitlines()
        removed = [line for line in old if line not in new]
        added = [line for line in new if line not in old]
        if name == "tests/test_table_finder_sites.py":
            assert not [line for line in [*removed, *added] if re.match(r"\s*(def |assert |with |for )", line)], "H2: only PATTERNS and ALLOWED change, no test function"
            continue
        assert [without_view_argument(line) for line in removed if "assert" in line] == [without_view_argument(line) for line in added if "assert" in line], name


# --- SC-11.4: nothing in the app calls the shadow engine (FR-07, D6) ------------------------------------------------------------------------------------------

SHADOW_MODULE, SHADOW_ENTRY = "documents/shadow_engine.py", "shadow_engine_rows"


def shadow_references(source):
    """[(line, what)] of every reference in a source text to the shadow entry point or to its module: a name, an attribute, an import of either, a string that names either."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and node.id == SHADOW_ENTRY:
            found.append((node.lineno, node.id))
        elif isinstance(node, ast.Attribute) and node.attr in (SHADOW_ENTRY, "shadow_engine"):
            found.append((node.lineno, node.attr))
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[-1] == "shadow_engine" or any(alias.name in (SHADOW_ENTRY, "shadow_engine") for alias in node.names):
                found.append((node.lineno, node.module or ""))
        elif isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names if alias.name.split(".")[-1] == "shadow_engine"]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and ("shadow_engine" in node.value):
            found.append((node.lineno, "a string naming the module"))
    return found


def test_shadow_no_module_under_src_refers_to_the_shadow_engine_but_its_own():
    assert (SRC / SHADOW_MODULE).is_file()
    callers = {relative(path): shadow_references(path.read_text(encoding="utf-8")) for path in source_files() if relative(path) != SHADOW_MODULE}
    assert {name: found for name, found in callers.items() if found} == {}
    own = shadow_references((SRC / SHADOW_MODULE).read_text(encoding="utf-8"))
    assert own == [], "the module's own definition is a def, not a reference"


def test_shadow_the_scan_sees_each_way_to_refer_to_the_entry_point():
    for source in ("from home_manager.documents.shadow_engine import shadow_engine_rows", "from .shadow_engine import shadow_engine_rows", "from . import shadow_engine",
                   "import home_manager.documents.shadow_engine as engine", "x = module.shadow_engine_rows(page)", "shadow_engine_rows(page)",
                   "importlib.import_module('home_manager.documents.shadow_engine')"):
        assert shadow_references(source), source
    assert shadow_references("def shadow_engine_rows(page):\n    return []\n") == []


def test_shadow_the_eval_suite_is_not_part_of_the_app_and_no_static_file_names_it():
    assert not [path for path in STATIC.rglob("*") if path.is_file() and SHADOW_ENTRY in path.read_text(encoding="utf-8", errors="ignore")]
