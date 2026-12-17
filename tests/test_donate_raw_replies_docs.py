"""specs/donate-raw-replies SC-08 (FR-08, FR-09): the consent form says the donation file holds the model's reading of the text,
and no longer has a placeholder retention date. Reads only `docs/donation-consent.md` from the checkout.

The test is in the default suite on purpose: no mark, no skip, no xfail (FR-09, SC-08.4)."""

import ast
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CONSENT = ROOT / "docs" / "donation-consent.md"
LEAD = "The file contains:"
RETENTION = "until **two years after the date you sign below**, then I delete them unless you agree to keep them longer."
BULLET = ("- **The model's reading of the text:** what Home Manager's local model wrote down, word for word, when it read each "
          "photo or scanned page. It's left out of any document you black anything out on.")


def list_under(text, lead):
    """The bullet lines of the list that follows the line `lead`, up to the first line that is neither a bullet nor blank."""
    lines = text.splitlines()
    if lead not in lines:
        return []
    found = []
    for line in lines[lines.index(lead) + 1:]:
        if line.startswith("- "):
            found.append(line)
        elif line.strip():
            break
    return found


def consent_problems(text):
    """What is wrong with a consent form's text, one entry per problem (empty when it is fine)."""
    problems = []
    if BULLET not in list_under(text, LEAD):
        problems.append(f'no bullet under "{LEAD}" reading: {BULLET}')
    if "[date" in text:
        problems.append("the form still has a placeholder date ([date)")
    elif RETENTION not in text:
        problems.append(f"the retention line is not: {RETENTION}")
    return problems


def real_text():
    return CONSENT.read_text(encoding="utf-8")


def test_sc08_the_real_consent_form_has_the_bullet_and_the_date():
    assert consent_problems(real_text()) == []


def test_sc08_the_bullet_is_in_the_file_contains_list_and_the_date_is_set():
    text = real_text()
    assert list_under(text, LEAD).count(BULLET) == 1
    assert "[date" not in text
    assert text.count(RETENTION) == 1


def test_sc08_3_a_form_without_the_bullet_has_one_problem():
    text = real_text().replace(BULLET + "\n", "")
    assert BULLET not in text
    assert len(consent_problems(text)) == 1


def test_sc08_3_a_form_with_the_placeholder_date_has_one_problem():
    text = real_text().replace("**two years after the date you sign below**", "**[date, e.g. two years from today]**")
    assert "[date" in text
    assert len(consent_problems(text)) == 1
    assert "[date" in consent_problems(text)[0]


def test_sc08_3_a_bullet_moved_outside_the_section_has_one_problem():
    text = real_text().replace(BULLET + "\n", "")
    text = text.replace("## What it's used for\n", "## What it's used for\n\n" + BULLET + "\n")
    assert BULLET in text
    assert len(consent_problems(text)) == 1


def test_sc08_4_the_consent_test_is_collected_by_default_with_no_mark_skip_or_xfail():
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    used = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    used |= {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    assert not used & {"mark", "skip", "skipif", "xfail", "importorskip", "lmstudio"}
    done = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", str(Path(__file__))], cwd=ROOT,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "test_sc08_the_real_consent_form_has_the_bullet_and_the_date" in done.stdout


# --- CK-DOCS (FR-16, SC-08.5): the docs say what was built; no heading is renamed -------------------------------------------------------------------------------

DOCS = ROOT / "docs"
BASE_COMMIT = "790743e"  # the commit the spec was written against; every heading of a touched doc is still there
TERMS = ("raw-replies/", "raw_replies", "--donated-readings", "left out when redacted")
CITATION = re.compile(r'docs/([a-z-]+)\.md "([^"]+)"')


def read(path):
    return Path(path).read_text(encoding="utf-8")


def headings(markdown):
    """[(level, title)] of a markdown text, outside fenced code."""
    found, fenced = [], False
    for line in markdown.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and (match := re.match(r"^(#{1,6}) (.+?)\s*$", line)):
            found.append((len(match.group(1)), match.group(2)))
    return found


def section(markdown, title):
    """The body of the heading `title`, up to the next heading of the same or a higher level."""
    body, level = [], None
    for line in markdown.splitlines():
        match = re.match(r"^(#{1,6}) (.+?)\s*$", line)
        if match and level is None and match.group(2) == title:
            level = len(match.group(1))
        elif match and level is not None and len(match.group(1)) <= level:
            break
        elif level is not None:
            body.append(line)
    return "\n".join(body)


def bullet(markdown, lead):
    """The list item that starts with `lead`, up to the next item at the same indent or the first unindented line."""
    lines, found = markdown.splitlines(), []
    for index, line in enumerate(lines):
        if line.strip().startswith(lead):
            indent = len(line) - len(line.lstrip())
            found = [line]
            for rest in lines[index + 1:]:
                if rest.strip() and (len(rest) - len(rest.lstrip()) <= indent):
                    break
                found.append(rest)
            break
    return "\n".join(found)


def doc_problems(files):
    """One entry per (name, term) a doc part lacks. `files` maps a name to (text, terms it must hold)."""
    return [(name, term) for name, (body, terms) in files.items() for term in terms if not body or term not in " ".join(body.split())]


def four_parts():
    evals, documents = read(DOCS / "evals.md"), read(DOCS / "documents.md")
    return {"evals.md Donating documents": (section(evals, "Donating documents"), TERMS),
            "evals.md Stage capture and replay": (section(evals, "Stage capture and replay"), TERMS),
            "documents.md Never copied": (bullet(section(documents, "Reading documents"), "- **Never copied.**"), TERMS),
            "evals/README.md": (read(ROOT / "evals" / "README.md"), ("--donated-readings",))}


def test_ck_docs_the_four_parts_name_the_folder_the_key_the_flag_and_the_rule():
    assert doc_problems(four_parts()) == []


def test_ck_docs_the_readme_lists_the_flag_in_the_usage_line_and_an_example():
    body = read(ROOT / "evals" / "README.md")
    usage = [line for line in body.splitlines() if line.startswith("python -m evals.run") and "[--split" in line]
    assert len(usage) == 1 and "[--donated-readings]" in usage[0]
    assert any(line.startswith("python -m evals.run") and "--donated-readings" in line and "--capture-stages" in line for line in body.splitlines())


def test_ck_docs_a_part_missing_a_term_is_reported_once_per_term():
    parts = four_parts()
    parts["evals.md Stage capture and replay"] = (parts["evals.md Stage capture and replay"][0].replace("--donated-readings", "--x"), TERMS)
    parts["documents.md Never copied"] = ("", TERMS)
    problems = doc_problems(parts)
    assert ("evals.md Stage capture and replay", "--donated-readings") in problems
    assert [name for name, _ in problems].count("documents.md Never copied") == len(TERMS)
    assert len(problems) == len(TERMS) + 1


# Citations whose heading was already missing at 790743e, from features before this one. They are listed so that a new broken citation fails and these do not.
STALE_BEFORE_THIS_FEATURE = {
    ("src/home_manager/app/static/document_v2.js", "docs/ui.md", "Source viewer"),
    ("src/home_manager/app/static/trace.js", "docs/ui.md", "Source viewer"),
    ("src/home_manager/documents/pay_tables.py", "docs/documents.md", "Known limits"),
    ("tests/test_backend_dependencies.py", "docs/open-work.md", "UI redesign"),
    ("tests/test_paystub_forms.py", "docs/bugs.md", "Gross pay and Net pay read as earnings lines"),
    ("tests/test_pdf_layout.py", "docs/documents.md", "Native PDF layout"),
    ("tests/test_tax_return.py", "docs/open-work.md", "UI redesign"),
    ("tests/test_tax_tags.py", "docs/open-work.md", "UI redesign"),
    ("tests/test_traces.py", "docs/open-work.md", "UI redesign"),
}


def unresolved_citations():
    """{(source, doc, heading)} for every `docs/<doc>.md "Heading"` in src, evals and tests whose heading the doc lacks (a heading wrapped over two comment lines, `#` or `//`, is joined)."""
    missing = set()
    for top in ("src", "evals", "tests"):
        for source in sorted((ROOT / top).rglob("*")):
            if source.suffix not in {".py", ".js", ".html", ".md", ".toml"} or "__pycache__" in source.parts or not source.is_file():
                continue
            for doc, heading in CITATION.findall(read(source)):
                heading = re.sub(r"\s*\n\s*(?:#|//)?\s*", " ", heading)
                path = DOCS / f"{doc}.md"
                if "{" not in heading and (not path.is_file() or heading not in {title for _, title in headings(read(path))}):
                    missing.add((source.relative_to(ROOT).as_posix(), f"docs/{doc}.md", heading))
    return missing


def test_ck_docs_every_cited_heading_resolves_in_src_evals_and_tests():
    """No citation of this feature's docs, or of any doc it touched, is broken, and no citation breaks that held at 790743e."""
    assert unresolved_citations() - STALE_BEFORE_THIS_FEATURE == set()


def test_ck_docs_the_stale_citation_list_is_still_stale():
    """A listed citation that now resolves leaves the list, so the list only shrinks."""
    assert STALE_BEFORE_THIS_FEATURE - unresolved_citations() == set()


def at_base(name):
    done = subprocess.run(["git", "show", f"{BASE_COMMIT}:docs/{name}"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return done.stdout if done.returncode == 0 else None


def test_ck_docs_no_heading_of_a_touched_doc_is_renamed_or_removed():
    """Every heading of the four docs at 790743e is still a heading of that doc (no `mark`/`skip` here: SC-08.4; in a checkout without that commit there is nothing to compare)."""
    lost = []
    for name in ("evals.md", "documents.md", "open-work.md", "donation-consent.md"):
        old = at_base(name)
        lost += [(name, heading) for heading in headings(old or "") if heading not in headings(read(DOCS / name))]
    assert lost == []


def test_sc08_5_open_work_has_neither_the_donation_consent_item_nor_item_4_and_says_items_3_and_4_are_built():
    body = read(DOCS / "open-work.md")
    assert "Donation consent" not in body
    assert "4. **`donate-raw-replies`.**" not in body and "`donate-raw-replies`" in body
    intro = body[:body.index("2. **`stage-replay-evals`")].rsplit("\n\n", 1)[-1]
    assert "Items 3 and 4 are built" in intro and "item 4 is not" not in intro
