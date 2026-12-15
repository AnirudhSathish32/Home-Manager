"""The docs half of specs/eval-model-servers (SL-11, SC-22): `docs/evals.md` "Model servers" says what FR-21 lists and the order to run it (FR-22), `evals/models.toml` shows the new
keys commented out and loads as it did, every `docs/<doc>.md "Heading"` citation in the code resolves, and the commands of "The order to run it" run as dry runs on loopback doubles.

Synthetic data only: the synthetic corpus the doc's own command makes in `tmp_path`, and the doubles of tests/eval_server_fixtures.py. The donated corpus (step 3 of the order) is
never run, read or named by any test here: the doc's third step is only checked to be a command for the user's own terminal, which this file never executes.
"""

import json
from pathlib import Path
import re
import subprocess

import pytest

import eval_model_servers_baseline as base
from evals import run as eval_run
from evals import servers
from evals.run import load_config
from evals.synthetic import main as synthetic_main
from evals.tasks import runner as task_runner
from test_eval_model_servers_config import fleet

ROOT = Path(__file__).resolve().parents[1]
BASE = "6605121"  # The commit the feature started from (plans/eval-model-servers/plan.md).
DOCS = ROOT / "docs"
EVALS_MD = (DOCS / "evals.md").read_text(encoding="utf-8")
CITATION = re.compile(r'docs/([a-z-]+)\.md "([^"]+)"')


def section(text, heading, level="##"):
    """The body of `heading` (at `level`) up to the next heading of that level or a higher one."""
    mark = f"{level} {heading}\n"
    assert text.count(mark) == 1, f"{heading!r} must be one heading"
    body = text.split(mark, 1)[1]
    stop = re.search(rf"^#{{1,{len(level)}}} ", body, re.MULTILINE)
    return body[:stop.start()] if stop else body


SERVERS = section(EVALS_MD, "Model servers", "###")
ORDER_BLOCK = SERVERS.split("**The order to run it.**", 1)[1]


def collapsed(text):
    """Text with every run of whitespace one space, so a phrase is found wherever the doc wraps its line."""
    return " ".join(text.split())


# SC-22.1: the section and every item of FR-21 --------------------------------------------------------------------------------------------------------------------------------

def test_sc22_1_model_servers_is_a_section_under_architecture_before_the_table_readers():
    architecture = section(EVALS_MD, "Architecture")
    assert "### Model servers\n" in architecture
    assert EVALS_MD.index("## Architecture\n") < EVALS_MD.index("### Model servers\n") < EVALS_MD.index("## The two table readers\n")


@pytest.mark.parametrize("key", ["vision_url", "vision_provider", "reasoning_url", "reasoning_provider", "vision_thinking", "reasoning_thinking", "temperature", "reading_format"])
def test_sc22_1_every_candidate_key_is_named(key):
    assert f"`{key}`" in SERVERS


def test_sc22_1_the_keys_the_doc_names_are_the_keys_the_code_accepts():
    assert set(servers.SERVER_KEYS) == {"vision_url", "vision_provider", "vision_thinking", "reasoning_url", "reasoning_provider", "reasoning_thinking", "temperature", "reading_format"}
    assert all(f"`{key}`" in SERVERS for key in servers.SERVER_KEYS)
    assert set(servers.PROVIDERS) == {"lmstudio", "openai"} and all(f"`{provider}`" in SERVERS for provider in servers.PROVIDERS)


def test_sc22_1_lm_studio_is_emptied_before_another_server_and_must_run_at_base_url():
    text = collapsed(SERVERS)
    assert "LM Studio is emptied before another server is called" in text
    assert "LM Studio must be running at `[server] base_url` for any run with an `openai` role" in text
    assert "`load_fail`" in text and "the request to the `openai` server is not sent" in text  # FR-05, G-13: every such case is load_fail.
    assert "documents suite, the task suite and a reasoning replay" in text


def test_sc22_1_llama_server_keeps_its_model_loaded_until_stopped():
    text = collapsed(SERVERS)
    assert "`llama-server` keeps its model loaded until you stop it" in text
    assert "stop `llama-server` before a run that uses LM Studio only" in text  # OD-4.


def test_sc22_1_the_llama_server_setup():
    text = collapsed(SERVERS)
    for needed in ("PaddlePaddle/PaddleOCR-VL-1.8-GGUF", "BF16", "936 MB", "882 MB", "--mmproj", "--alias paddle-ocr-vl", "--ctx-size 16384", "--special", "--host 127.0.0.1 --port 8081",
                   "clip.vision.image_max_pixels", "1,003,520", "1,605,632", "1605632"):
        assert needed in text, needed
    [command] = re.findall(r"^llama-server .*$", SERVERS, re.MULTILINE)
    assert command.split() == ["llama-server", "--model", "<model>.gguf", "--mmproj", "<mmproj>.gguf", "--alias", "paddle-ocr-vl", "--ctx-size", "16384", "--special", "--host", "127.0.0.1",
                               "--port", "8081"]
    assert "`<|LOC_n|>` location tokens as empty text" in text  # U-3: why --special.


def test_sc22_1_the_reply_layouts_the_parser_reads():
    text = collapsed(SERVERS)
    assert "*Plain*" in text and "*Annotated*" in text  # U-1: both forms.
    assert "<|TEXT_START|>text<|TEXT_END|>" in text and "<|LOC_BEGIN|>" in text and "<|LOC_END|>" in text
    assert "followed by its eight `<|LOC_n|>` tokens" in text and "a newline or none" in text
    assert "`parse_fail`" in text and "dropped the location tokens" in text


def test_sc22_1_an_example_candidate_and_the_order_to_run_it():
    assert "**An example.**" in SERVERS and "[[candidate]]" in SERVERS and "**The order to run it.**" in SERVERS


# SC-22.2: the three notes (R-2, R-5, OD-7) -------------------------------------------------------------------------------------------------------------------------------------

def test_sc22_2_context_size_note():
    text = collapsed(SERVERS)
    assert "**Context size.**" in text
    note = text.split("**Context size.**", 1)[1].split("**Thinking on LM Studio.**", 1)[0]
    assert "2,048 image tokens" in note and "`--ctx-size 16384`" in note and "`truncated`" in note and "signal" in note


def test_sc22_2_thinking_on_lm_studio_note():
    note = collapsed(SERVERS).split("**Thinking on LM Studio.**", 1)[1].split("**Timing.**", 1)[0]
    assert "is what was requested" in note and "ignore `chat_template_kwargs`" in note and "its own setting for that model governs" in note


def test_sc22_2_timing_note_says_a_mixed_candidate_reloads_a_model_per_case_and_its_report_says_so():
    note = collapsed(SERVERS).split("**Timing.**", 1)[1].split("**Identity.**", 1)[0]
    assert "reloads a model on every case" in note and "wall time includes those reloads" in note and "documents report says so" in note


# SC-22.3: "Reading formats" and the "LM Studio only" sentences ------------------------------------------------------------------------------------------------------------------

def test_sc22_3_reading_formats_has_a_spotting_row_and_says_it_is_set_per_candidate():
    formats = section(EVALS_MD, "Reading formats")
    [row] = [line for line in formats.splitlines() if line.startswith("| `spotting` |")]
    assert "`receipt-vision-spotting-1`" in row and "set per candidate" in row
    text = collapsed(formats)
    assert "is set **per candidate** with `reading_format = \"spotting\"`" in text and "never by `--formats`" in text


def test_sc22_3_no_sentence_still_says_lm_studio_only():
    for phrase in ("LM Studio on this computer only", "loopback LM Studio server", "LM Studio on this computer"):
        assert phrase not in EVALS_MD, phrase
    assert "never the GPU relay" in section(EVALS_MD, "Reading formats")
    private = section(EVALS_MD, "The private corpus")
    guard = private.split("**Local-only guard**", 1)[1].split("- **Enforcing", 1)[0]
    assert "loopback model server" in guard and "(#model-servers)" in guard and "GPU relay" in guard
    one_model = [line for line in section(EVALS_MD, "Architecture").splitlines() if line.startswith("- **One model at a time.**")]
    assert one_model and "[Model servers](#model-servers)" in collapsed(section(EVALS_MD, "Architecture").split("- **One model at a time.**", 1)[1].split("- **Throwaway", 1)[0])


# SC-22.4: evals/models.toml ----------------------------------------------------------------------------------------------------------------------------------------------------

def test_sc22_4_models_toml_shows_the_new_keys_commented_out_and_loads_as_ch1(tmp_path):
    path = ROOT / "evals" / "models.toml"
    text = path.read_text(encoding="utf-8")
    comments = "\n".join(line for line in text.splitlines() if line.lstrip().startswith("#"))
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    for key in servers.SERVER_KEYS:
        assert key in comments, key
        assert not re.search(rf"^\s*{key}\s*=", code, re.MULTILINE), key  # Commented out: none is set.
    assert 'reading_format = "spotting"' in comments and 'vision_provider = "openai"' in comments and "--special" in comments
    ch1 = json.loads((base.DATA / "ch1.json").read_text(encoding="utf-8"))
    assert json.loads(base.dump(load_config(path))) == ch1["models_toml"]  # The comments change nothing.
    assert set(load_config(path)["candidates"][0]) == {"name", "vision", "reasoning"}


# SC-22.5: every citation resolves --------------------------------------------------------------------------------------------------------------------------------------------

def headings(doc):
    """The heading texts of docs/<doc>.md."""
    text = (DOCS / f"{doc}.md").read_text(encoding="utf-8")
    return {match.group(1).strip() for match in re.finditer(r"^#{1,6} (.+)$", text, re.MULTILINE)}


def citations():
    found = []
    for folder in ("evals", "src"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            for match in CITATION.finditer(path.read_text(encoding="utf-8")):
                found.append((path.relative_to(ROOT).as_posix(), match.group(1), re.sub(r"\s*\n\s*(#\s*)?", " ", match.group(2))))  # A citation may wrap, and a comment wraps with `#`.
    return found


def changed_code():
    """The `evals/` and `src/` files this feature changed since BASE (a checkout without that commit has none to name, and the evals citations are scanned whole)."""
    done = subprocess.run(["git", "diff", "--name-only", BASE, "--", "evals", "src"], cwd=ROOT, capture_output=True, text=True, check=False)
    return set(done.stdout.split()) if done.returncode == 0 else set()


def test_sc22_5_every_docs_citation_in_the_changed_code_and_in_evals_names_an_existing_heading():
    found = citations()
    assert any(doc == "evals" and heading == "Model servers" for _, doc, heading in found)  # The earlier slices cite it.
    changed = changed_code()
    scanned = [(path, doc, heading) for path, doc, heading in found if path in changed or path.startswith("evals/") or doc == "evals"]
    assert not changed or any(path.startswith("src/") and path in changed for path, _, _ in scanned)  # The scan reaches the changed `src` files, not `evals` alone.
    missing = [(path, doc, heading) for path, doc, heading in scanned if not (DOCS / f"{doc}.md").exists() or heading not in headings(doc)]
    assert missing == []


def test_sc22_5_the_citation_scan_catches_a_missing_heading():
    assert "No such heading" not in headings("evals") and "Model servers" in headings("evals")


# SC-22.6: the order to run it, as dry runs on doubles ------------------------------------------------------------------------------------------------------------------------

def doc_commands():
    """The `python -m evals.…` lines of the order's code block, in order, and the example config of the section."""
    [block] = re.findall(r"```powershell\n(.*?)```", ORDER_BLOCK, re.DOTALL)
    lines = [line.strip() for line in block.splitlines() if line.strip()]
    [config] = re.findall(r"```toml\n(.*?)```", SERVERS, re.DOTALL)
    return lines, config


def test_sc22_6_the_order_has_the_two_commands_a_test_may_run_and_names_the_third_as_the_users():
    lines, _ = doc_commands()
    assert [line.split()[2] for line in lines] == ["evals.tasks", "evals.synthetic", "evals.run"]
    assert all(line.startswith("python -m evals.") for line in lines)
    assert "--tasks receipt_layout" in lines[0] and "--formats v7-lines,spans" in lines[0] and lines[0].endswith("--dry-run") and lines[2].endswith("--dry-run")
    steps = collapsed(ORDER_BLOCK)
    assert "in your own terminal and never in an AI session" in steps and "sharing only `summary.json`" in steps
    assert "EvalCorpus" not in steps and "P:" not in ORDER_BLOCK  # No step names the donated corpus's location, so no command here can be pointed at it.


def test_sc22_6_the_docs_commands_dry_run_on_fakes_with_the_example_candidates_on_a_and_b(tmp_path, monkeypatch, capsys):
    lines, config = doc_commands()
    synthetic_out = tmp_path / "synthetic"
    with fleet(("A", "B")) as (started, order):
        a, b = started["A"].url, started["B"].url
        assert "http://127.0.0.1:1234/v1" in config and "http://127.0.0.1:8081/v1" in config
        mine = tmp_path / "my-models.toml"
        mine.write_text(config.replace("http://127.0.0.1:1234/v1", a).replace("http://127.0.0.1:8081/v1", b), encoding="utf-8", newline="\n")
        loaded = load_config(mine)
        assert [candidate["name"] for candidate in loaded["candidates"]] == ["baseline", "paddle-spotting", "paddle"]
        assert loaded["candidates"][1]["reading_format"] == "spotting" and loaded["candidates"][1]["vision_provider"] == "openai"
        for module in (eval_run, task_runner):  # The network guard is a process-wide audit hook: a test never installs it.
            monkeypatch.setattr(module, "install_network_guard", lambda *args, **kwargs: None)
        mains = {"evals.tasks": task_runner.main, "evals.synthetic": synthetic_main, "evals.run": eval_run.main}
        replaced = {"my-models.toml": str(mine), "synthetic": str(synthetic_out)}  # The doc's relative names, made absolute in tmp_path.
        outputs = {}
        for line in lines:
            module, argv = line.split()[2], [replaced.get(word, word) for word in line.split()[3:]]
            assert mains[module](argv) == 0, line
            outputs[module] = capsys.readouterr().out
        assert not [entry for entry in order.since() if entry[2] == "POST"]  # A dry run sends no chat, load or unload.
        tasks_out, run_out = outputs["evals.tasks"], outputs["evals.run"]
        assert "Dry run: receipt_layout" in tasks_out
        for said in (tasks_out, run_out):
            assert f"  paddle-spotting: vision {b} (openai), reasoning {a} (lmstudio); reading format spotting; thinking vision off; temperature 0" in said
            assert f"  LM Studio at {a} is emptied before every request to {b}." in said
        assert "  v7-lines: 24 receipt_layout cases x 2 candidates x 1 repeat = 48 cases, at least 48 vision calls" in tasks_out  # baseline and paddle, in each format.
        assert "  spans: 24 receipt_layout cases x 2 candidates x 1 repeat = 48 cases, at least 48 vision calls" in tasks_out
        for variant, format_name in (("paddle@v7-lines", "v7-lines"), ("paddle@spans", "spans")):
            assert f"  {variant}: vision {b} (openai), reasoning {a} (lmstudio); reading format {format_name}; thinking vision off; temperature 0" in tasks_out
        assert not [line for line in tasks_out.splitlines() if line.startswith("  paddle-spotting@")]  # A candidate with its own format runs once, under its own name.
        assert "Synthetic corpus with 68 cases" in outputs["evals.synthetic"]
        assert "68 test cases x 3 candidates" in run_out
        assert not (synthetic_out / "results").exists()  # A dry run writes no run folder.
