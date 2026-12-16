"""specs/donate-raw-replies SC-08 (FR-08, FR-09): the consent form says the donation file holds the model's reading of the text,
and no longer has a placeholder retention date. Reads only `docs/donation-consent.md` from the checkout.

The test is in the default suite on purpose: no mark, no skip, no xfail (FR-09, SC-08.4)."""

import ast
from pathlib import Path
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
