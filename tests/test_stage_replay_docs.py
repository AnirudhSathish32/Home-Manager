"""specs/stage-replay-evals documentation checks (test-contract.md CK-DOCS.1 - .3, and the part of CK-DOCS.4 a unit test can see; FR-29).

Reads only the repository's docs and `evals/` sources. No corpus, no model."""

from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SECTION = "Stage capture and replay"
SUBSECTIONS = ("Capture", "Replay", "Per-stage scorecard", "Where to look", "Summary keys for stages", "The synthetic marker", "Private runs",
               "One run at a time per corpus")
CITATION = re.compile(r'docs/([a-z-]+)\.md "([^"]+)"')


def text(path):
    return Path(path).read_text(encoding="utf-8")


def headings(path):
    """[(level, title)] of a markdown file, outside fenced code."""
    found, fenced = [], False
    for line in text(path).splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and (match := re.match(r"^(#{1,6}) (.+?)\s*$", line)):
            found.append((len(match.group(1)), match.group(2)))
    return found


def slug(title):
    """A GitHub anchor: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", title.lower()))


def section_text(path, title):
    """The body of the `## title` section, up to the next `## `."""
    body, inside = [], False
    for line in text(path).splitlines():
        if line.startswith("## "):
            inside = line[3:].strip() == title
        elif inside:
            body.append(line)
    return "\n".join(body)


@pytest.fixture(scope="module")
def evals_doc():
    return DOCS / "evals.md"


def test_ck_docs_1_the_section_and_its_subsections_exist_in_order(evals_doc):
    found = headings(evals_doc)
    assert found.count((2, SECTION)) == 1
    at = found.index((2, SECTION))
    following = []
    for level, title in found[at + 1:]:
        if level <= 2:
            break
        following.append(title)
    assert following == list(SUBSECTIONS)


@pytest.mark.parametrize("title,words", [
    ("Capture", ["--capture-stages", "stages.json", "--vision-only", "--known-good", "16 MiB", "--dry-run", "pruned"]),
    ("Replay", ["evals.replay", "parser", "shared_page", "engine", "handoff", "reasoning", "`pdf`", "incompatible", "not_applicable", "replay_of",
                "N test cases included", "--private", "one-stage A/B", "no model is ranked"]),
    ("Per-stage scorecard", ["not_checked", "unsupported", "not_applicable", "Shadow engine", "known-good", "denominator"]),
    ("Where to look", ["Where to look", "case"]),
    ("Summary keys for stages", ["summary.json", "stages", "scorecard", "replay_of", "stage_versions", "unlabelled", "suppressed"]),
    ("The synthetic marker", ["corpus.json", "evals.synthetic", ".runtime", "FR-36", "donor id `synthetic`"]),
    ("Private runs", ["--private", "--capture-stages", "own terminal", "withdraw", "an hour"]),
    ("One run at a time per corpus", ["one capture, replay or withdrawal at a time per corpus"]),
])
def test_ck_docs_1_each_subsection_says_what_it_is_for(evals_doc, title, words):
    body = section_text(evals_doc, SECTION)
    start = body.index(f"### {title}\n")
    rest = body[start + len(title) + 5:]
    end = re.search(r"^### ", rest, re.M)
    part = rest[:end.start()] if end else rest
    assert part.strip(), title
    missing = [word for word in words if word.lower() not in part.lower()]
    assert not missing, (title, missing)


def test_ck_docs_1_the_section_uses_no_causal_wording_about_measures(evals_doc):
    body = section_text(evals_doc, SECTION)
    found = re.findall(r"\b(caus\w*|root cause|because of|due to|attributable|attributed)\b", body, re.I)
    assert found == []


def test_ck_docs_1_in_page_links_resolve():
    """Every `file.md#anchor` link in the two docs this feature wrote resolves to a heading of that file."""
    problems = []
    for source in (DOCS / "evals.md", ROOT / "evals" / "README.md"):
        for target, anchor in re.findall(r"\]\(([^)#\s]*)#([^)\s]+)\)", text(source)):
            path = source if target == "" else (source.parent / target).resolve()
            if not path.is_file() or path.suffix != ".md":
                continue
            if anchor not in {slug(title) for _, title in headings(path)}:
                problems.append((source.name, target, anchor))
    assert problems == []


def test_ck_docs_2_the_readme_lists_the_capture_flag_and_the_replay_command():
    readme = ROOT / "evals" / "README.md"
    body = text(readme)
    assert (2, "Capture and replay") in headings(readme)
    part = section_text(readme, "Capture and replay")
    for needed in ("--capture-stages", "--vision-only", "--known-good", "python -m evals.replay", "--run", "--stage", "--private", "--dry-run",
                   "--config", "docs/evals.md"):
        assert needed in part, needed
    # Its examples keep the documented synthetic corpus location, and the usage line of `Running` names the flags.
    assert r"python -m evals.run --corpus .runtime\synthetic-corpus --config evals\models.toml --dry-run" in body
    assert "[--capture-stages] [--vision-only] [--known-good]" in body
    assert 'docs/evals.md "Stage capture and replay"' in body


def test_ck_docs_2_the_synthetic_examples_keep_their_location_and_say_why_it_is_allowed():
    for body in (section_text(ROOT / "evals" / "README.md", "Try it on synthetic documents first"), section_text(DOCS / "evals.md", SECTION)):
        assert r".runtime\synthetic-corpus" in body
        assert "FR-36" in body
        assert "git-ignored" in body
        assert "refused" in body


def test_ck_docs_2_the_dry_run_estimate_needs_the_flag():
    part = section_text(ROOT / "evals" / "README.md", "Capture and replay")
    assert "--dry-run --capture-stages" in part
    assert "disk estimate" in part
    assert "--dry-run" in section_text(DOCS / "evals.md", SECTION)


def test_ck_docs_3_every_cited_heading_exists():
    """Every `docs/<doc>.md "Heading"` citation in `evals/` names a heading of that doc."""
    missing = set()
    for source in sorted((ROOT / "evals").rglob("*")):
        if source.suffix not in {".py", ".md", ".toml"} or "__pycache__" in source.parts:
            continue
        for doc, heading in CITATION.findall(text(source)):
            path = DOCS / f"{doc}.md"
            if not path.is_file() or heading not in {title for _, title in headings(path)}:
                missing.add((f"docs/{doc}.md", heading))
    assert missing == set()


def test_ck_docs_3_the_new_code_cites_the_new_section():
    cited = {path for path in (ROOT / "evals").rglob("*.py") if f'docs/evals.md "{SECTION}"' in text(path)}
    assert cited, "no code comment cites the section"
    assert any(path.name == "run.py" for path in cited)


def test_ck_docs_4_the_built_stage_replay_item_is_no_longer_open_work():
    """The old item 2 is gone; what is not built stays. (The file's full diff is read at validation.)"""
    body = text(DOCS / "open-work.md")
    assert "Today each candidate runs the whole pipeline" not in body
    assert "- **Capture and replay.** Per case and repeat, keep the raw reader answer" not in body
    assert "- **Privacy and lifecycle.** Synthetic fixtures and results may be inspected by an agent" not in body
    item = body[body.index("`stage-replay-evals`"):]
    item = item[:item.index("`eval-model-servers`")]
    assert "evals.md#stage-capture-and-replay" in item
    for left in ("replayed", "registry", "pruned", "locking"):
        assert left in item, left
    # The other numbered items of the list are untouched in place.
    assert "3. **`eval-model-servers`" in body
    assert "4. **`donate-raw-replies`.**" not in body


def test_sl14_r1_11_the_open_work_introduction_does_not_count_the_built_item_as_remaining():
    body = text(DOCS / "open-work.md")
    intro = body[:body.index("2. **`stage-replay-evals`")].rsplit("\n\n", 1)[-1]
    assert "Three features remain" not in body and "item 2 is built" in intro and "Items 3 and 4" in intro
