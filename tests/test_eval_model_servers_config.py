"""The per-candidate server settings of specs/eval-model-servers, configuration side: SL-03's SC-09 (`--formats` refuses `spotting`), and SL-05's SC-01 (today's config loads and
dry-runs as today), SC-02 (bad keys refused at load), SC-10 (no schema variant for a spotting candidate; known-good ignores own formats), SC-19 and SC-24.8 (dry-run lines).

Synthetic data only: a synthetic corpus in `tmp_path`, a config whose server is a closed loopback port (the refusals, so any contact would fail differently from the refusal under test) or
loopback doubles (the dry runs; each lists every model name, so the guard passes whether it checks the models on one URL or on each role's own).
"""

from contextlib import contextmanager
import json
from pathlib import Path

import pytest

from evals import run as eval_run
from evals.run import check_formats, load_config, run
from evals.tasks import runner as task_runner
from evals.tasks.runner import run_tasks

import eval_model_servers_baseline as base
import eval_server_fixtures as esf
from evals import servers
from evals.run import format_variants, schema_variants

NAMES = "v7-lines, v6-text, layout-text, spans"
PER_CANDIDATE = "set per candidate"


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory):
    """FX-SYN: the 68-case synthetic corpus, made once for the module (the refusals never write to it)."""
    return esf.make_synthetic(tmp_path_factory.mktemp("fx-syn") / "synthetic")


@pytest.fixture
def closed_config(tmp_path):
    """FX-CFG-TODAY with its server URL on a port nothing listens on."""
    url = f"http://127.0.0.1:{esf.closed_port()}/v1"
    return url, esf.config_today(tmp_path / "models.toml", url)


def contacts(monkeypatch):
    """Every way a run could reach a server: the guard's probe and the process-wide network guard. The list stays empty when the refusal comes first."""
    seen = []
    monkeypatch.setattr(eval_run, "check_server", lambda *args, **kwargs: seen.append("check_server"))
    monkeypatch.setattr(eval_run, "install_network_guard", lambda *args, **kwargs: seen.append("install_network_guard"))
    monkeypatch.setattr(task_runner, "check_server", lambda *args, **kwargs: seen.append("check_server"))
    monkeypatch.setattr(task_runner, "install_network_guard", lambda *args, **kwargs: seen.append("install_network_guard"))
    return seen


@pytest.mark.parametrize("formats", [["v7-lines", "spotting"], ["spotting"], ["spotting", "spans"], ["spans", "spotting", "v6-text"]])
def test_sc09_1_2_3_formats_naming_spotting_is_refused_before_the_guard_and_any_server_contact(formats, synthetic, closed_config, monkeypatch, tmp_path):
    url, path = closed_config
    config = load_config(path)
    seen = contacts(monkeypatch)
    before = esf.tree(synthetic.root)
    for call in (lambda: run(synthetic, config, formats=formats, echo=lambda _: None),
                 lambda: run(synthetic, config, formats=formats, echo=lambda _: None, dry_run=True),
                 lambda: run_tasks(config, formats=formats, out=tmp_path / "out", echo=lambda _: None),
                 lambda: run_tasks(config, ["transcription"], formats=formats, out=tmp_path / "out", echo=lambda _: None)):
        with pytest.raises(ValueError) as refused:
            call()
        message = str(refused.value)
        assert PER_CANDIDATE in message and "reading_format" in message and "spotting" in message and "models.toml" in message
        assert f"Choose from: {NAMES}." in message and "connect" not in message.lower() and url not in message  # Not a connection error.
    assert seen == [] and esf.tree(synthetic.root) == before and not (tmp_path / "out").exists()  # C-REFUSE: nothing contacted, nothing written.


@pytest.mark.parametrize("arguments", [["--formats", "v7-lines,spotting"], ["--formats", "spotting"]])
@pytest.mark.parametrize("module", ["evals.run", "evals.tasks"])
def test_sc09_1_2_3_the_cli_refuses_spotting_with_a_nonzero_exit_and_the_message(module, arguments, synthetic, closed_config, tmp_path, capsys):
    url, path = closed_config
    main = eval_run.main if module == "evals.run" else task_runner.main
    extra = ["--corpus", str(synthetic.root)] if module == "evals.run" else ["--out", str(tmp_path / "out")]
    before = esf.tree(synthetic.root)
    code = main([*extra, "--config", str(path), *arguments])
    assert code not in (0, None)
    said = capsys.readouterr()
    text = said.err + said.out
    assert PER_CANDIDATE in text and "reading_format" in text and f"Choose from: {NAMES}." in text and url not in text
    assert esf.tree(synthetic.root) == before and not (tmp_path / "out").exists()


@pytest.mark.parametrize("formats", [["nope"], ["spans", "nope"]])
def test_sc09_4_an_unknown_format_still_lists_exactly_the_four_a_format_accepts(formats, synthetic, closed_config, tmp_path):
    _, path = closed_config
    config = load_config(path)
    with pytest.raises(ValueError, match=r"Unknown reading formats: 'nope'\. Choose from: v7-lines, v6-text, layout-text, spans\.$"):
        run(synthetic, config, formats=formats, echo=lambda _: None)
    with pytest.raises(ValueError, match=r"Unknown reading formats: 'nope'\. Choose from: v7-lines, v6-text, layout-text, spans\.$"):
        run_tasks(config, formats=formats, out=tmp_path / "out", echo=lambda _: None)
    assert check_formats(["v7-lines", "spans"]) == ["v7-lines", "spans"] and check_formats(None) == [] and eval_run.VARIANT_FORMATS == tuple(NAMES.split(", "))


def test_sc09_the_help_of_both_runners_lists_the_four_and_says_spotting_is_set_per_candidate(capsys):
    for main in (eval_run.main, task_runner.main):
        with pytest.raises(SystemExit) as exited:
            main(["--help"])
        assert exited.value.code == 0
        text = "".join(capsys.readouterr().out.split())  # argparse wraps the help anywhere a line is full.
        assert "Known:v7-lines,v6-text,layout-text,spans(spottingissetpercandidate)" in text and "Known:v7-lines,v6-text,layout-text,spans,spotting" not in text


# --- SL-05: the configuration side ---------------------------------------------------------------------------------------------------------------------------------

DATA = Path(__file__).parent / "eval_model_servers_data" / "ch"
EVERY_MODEL = [*esf.A_MODELS, *esf.B_MODELS, "winnow-12b"]  # Listed on every double: these tests read the dry-run lines, not the guard.


def write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def toml(base_url, *candidates, sampling="temperature = 0.1", extra=""):
    """A models.toml text: `[server] base_url`, `[sampling]`, and each candidate given as its lines."""
    return (f'[server]\nbase_url = "{base_url}"\n\n[sampling]\n{sampling}\n\n' + extra
            + "".join("[[candidate]]\n" + "\n".join(lines) + "\n\n" for lines in candidates))


@contextmanager
def fleet(labels=("A", "B")):
    """The doubles `labels` (A, A2, A3: LM Studio with the native API; B: `llama-server`'s stand-in, none), all started before any request, each listing every model name."""
    order, started = esf.Order(), {}
    try:
        for label in labels:
            started[label] = esf.start_labelled(label, order, 0, label != "B", EVERY_MODEL, esf.B_META if label == "B" else None)
        yield started, order
    finally:
        for server in started.values():
            server.stop()


def dry_documents(corpus, config, **options):
    said = []
    assert run(corpus, config, network_guard=False, echo=said.append, dry_run=True, **options) is None
    return said


def dry_tasks(config, tasks=None, **options):
    said = []
    assert run_tasks(config, tasks, network_guard=False, echo=said.append, dry_run=True, **options) is None
    return said


def refused(tmp_path, text, name="refused"):
    with pytest.raises(ValueError) as error:
        load_config(write(tmp_path / f"{name}.toml", text))
    return str(error.value)


URL = "http://127.0.0.1:8081/v1"
OTHER = "http://127.0.0.1:8082/v1"


# SC-01: today's configuration loads, and dry-runs, as today ---------------------------------------------------------------------------------------------------------

def test_sc01_1_todays_configs_load_to_exactly_ch1_with_no_defaulted_key(tmp_path):
    ch1 = json.loads((DATA / "ch1.json").read_text(encoding="utf-8"))
    found = json.loads(base.dump(base.ch1(tmp_path)))
    assert found == ch1  # The same four configs (today's example, a decision model on lmstudio and on systemone, a reasoning replay), key for key.
    new = set(servers.SERVER_KEYS)
    assert all(not (new & set(candidate)) for name in ("models_toml", "decision_lmstudio", "decision_systemone", "replay_reasoning_only")
               for candidate in found[name]["candidates"])


def test_sc01_5_and_sc19_4_todays_example_config_dry_runs_print_exactly_ch3_in_both_runners(synthetic, tmp_path, capsys, monkeypatch):
    # `main` installs the process-wide network guard, an audit hook that cannot be removed and would refuse every later test's name lookup.
    monkeypatch.setattr(eval_run, "install_network_guard", lambda *args, **kwargs: None)
    monkeypatch.setattr(task_runner, "install_network_guard", lambda *args, **kwargs: None)
    ch3 = json.loads((DATA / "ch3.json").read_text(encoding="utf-8"))
    with fleet(("A",)) as (started, order):
        path = esf.config_today(tmp_path / "models.toml", started["A"].url)
        config = load_config(path)
        before = esf.tree(synthetic.root)
        found = base.dry_runs(synthetic, config)
        assert found == ch3  # Plain, `--formats v7-lines,spans` and `--compare-schema`, both runners: line for line, no extra line.
        for module, options in ((eval_run, ["--corpus", str(synthetic.root)]), (task_runner, ["--out", str(tmp_path / "out")])):
            assert module.main([*options, "--config", str(path), "--dry-run"]) == 0
            lines = esf.mask(capsys.readouterr().out).splitlines()
            assert lines == ch3["documents" if module is eval_run else "tasks"]["plain"]
        assert esf.tree(synthetic.root) == before and not (synthetic.root / "results").exists() and not (tmp_path / "out").exists()  # A dry run writes nothing (G-1).
        assert not order.posts(0, None, path="/v1/chat/completions") and not [entry for entry in order.since() if entry[2] == "POST"]


# SC-02: bad keys are refused at load --------------------------------------------------------------------------------------------------------------------------------

def candidate_text(*lines):
    return ['name = "X"', 'vision = "qwen2.5-vl-7b-instruct"', 'reasoning = "qwen3-8b"', *lines]


@pytest.mark.parametrize("key", ["vision_provider", "reasoning_provider"])
@pytest.mark.parametrize("value", ["vllm", "llama-server", "LMStudio"])
def test_sc02_1_an_unknown_provider_is_refused_naming_the_candidate_the_key_and_the_allowed_two(key, value, tmp_path):
    message = refused(tmp_path, toml(URL, candidate_text(f'{key} = "{value}"')))
    assert "Candidate X" in message and key in message and "lmstudio" in message and "openai" in message and repr(value) in message


@pytest.mark.parametrize("key", ["vision_url", "reasoning_url"])
@pytest.mark.parametrize("value", ["http://10.0.0.2:8080/v1", "http://localhost:8080/v1", "http://127.0.0.1:8080", "https://127.0.0.1:8080/v1", "http://127.0.0.1/v1"])
def test_sc02_2_a_url_that_is_not_a_loopback_model_server_is_refused_naming_the_key(key, value, tmp_path):
    message = refused(tmp_path, toml(URL, candidate_text(f'{key} = "{value}"')))
    assert "Candidate X" in message and key in message and "http://127.0.0.1:PORT/v1" in message


def test_sc02_2_a_url_that_is_not_text_is_refused_too(tmp_path):
    assert "vision_url" in refused(tmp_path, toml(URL, candidate_text("vision_url = 8080")))


@pytest.mark.parametrize("key", ["vision_thinking", "reasoning_thinking"])
@pytest.mark.parametrize("value", ['"false"', "0", "1", '"no"'])
def test_sc02_3_a_thinking_that_is_not_a_boolean_is_refused(key, value, tmp_path):
    message = refused(tmp_path, toml(URL, candidate_text(f"{key} = {value}")))
    assert "Candidate X" in message and key in message and "true or false" in message


@pytest.mark.parametrize("key", ["vision_thinking", "reasoning_thinking"])
@pytest.mark.parametrize("value", [True, False])
def test_sc02_3_true_and_false_are_accepted_as_booleans_and_kept(key, value, tmp_path):
    [candidate] = load_config(write(tmp_path / "ok.toml", toml(URL, candidate_text(f"{key} = {str(value).lower()}"))))["candidates"]
    assert candidate[key] is value


@pytest.mark.parametrize("value", ["-0.1", "2.1", '"0"', "true", "false", '"hot"'])
def test_sc02_4_a_temperature_out_of_range_or_not_a_number_is_refused(value, tmp_path):
    message = refused(tmp_path, toml(URL, candidate_text(f"temperature = {value}")))
    assert "Candidate X" in message and "temperature" in message and "0 to 2" in message


@pytest.mark.parametrize("value, kept", [("0", 0), ("2", 2), ("0.7", 0.7), ("2.0", 2.0)])
def test_sc02_4_the_bounds_are_inclusive(value, kept, tmp_path):
    [candidate] = load_config(write(tmp_path / "ok.toml", toml(URL, candidate_text(f"temperature = {value}"))))["candidates"]
    assert candidate["temperature"] == kept and not isinstance(candidate["temperature"], bool)


def test_sc02_5_an_unknown_reading_format_is_refused_listing_all_five_names_spotting_included(tmp_path):
    message = refused(tmp_path, toml(URL, candidate_text('reading_format = "nope"')))
    assert "Candidate X" in message and "reading_format" in message
    assert "v7-lines, v6-text, layout-text, spans, spotting" in message


@pytest.mark.parametrize("name", ["v7-lines", "v6-text", "layout-text", "spans", "spotting"])
def test_sc02_5_each_known_format_is_accepted_as_an_own_format(name, tmp_path):
    [candidate] = load_config(write(tmp_path / "ok.toml", toml(URL, candidate_text(f'reading_format = "{name}"'))))["candidates"]
    assert candidate["reading_format"] == name


@pytest.mark.parametrize("key", ["vision_provider", "reasoning_provider", "vision_url", "reasoning_url", "vision_thinking", "reasoning_thinking", "temperature", "reading_format"])
@pytest.mark.parametrize("value", ['["spotting"]', '{ name = "spotting" }', "[]", "[1, 2]"])
def test_sl12_r3_an_array_or_a_table_for_any_new_key_is_the_usual_refusal_not_a_type_error(key, value, tmp_path):
    """Code review round 1, R-3: valid TOML of the wrong type reached a dict membership test and raised `TypeError: unhashable type` (reading_format) instead of the refusal."""
    message = refused(tmp_path, toml(URL, candidate_text(f"{key} = {value}")))
    assert "Candidate X" in message and key in message


def test_sc02_6_a_candidate_with_only_a_vision_url_loads_with_that_key_alone_and_the_defaults_come_from_role_server(tmp_path):
    config = load_config(write(tmp_path / "one.toml", toml(URL, candidate_text(f'vision_url = "{OTHER}"'))))
    [candidate] = config["candidates"]
    assert candidate == {"name": "X", "vision": "qwen2.5-vl-7b-instruct", "reasoning": "qwen3-8b", "vision_url": OTHER}  # Nothing defaulted into the dict.
    assert servers.role_server(candidate, "vision", config["base_url"]) == (OTHER, "lmstudio")
    assert servers.role_server(candidate, "reasoning", config["base_url"]) == (URL, "lmstudio")  # So vision is not `openai`: no emptying of the [server] URL for it.
    assert servers.openai_servers(config["candidates"]) == []


def test_sc02_6_the_urls_are_kept_in_the_form_endpoint_url_gives(tmp_path):
    [candidate] = load_config(write(tmp_path / "slash.toml", toml(URL, candidate_text(f'vision_url = "{OTHER}/"'), )))["candidates"]
    assert candidate["vision_url"] == OTHER


@pytest.mark.parametrize("formats", [["spans"], ["spans", "v7-lines"]])
@pytest.mark.parametrize("runner", ["documents", "tasks"])
def test_sc02_7_an_own_format_candidate_named_like_a_variant_is_refused_before_the_guard_and_any_write(runner, formats, synthetic, tmp_path, monkeypatch):
    text = toml(URL, candidate_text(), ['name = "X@spans"', 'vision = "qwen2.5-vl-7b-instruct"', 'reasoning = "qwen3-8b"', 'reading_format = "spans"'])
    config = load_config(write(tmp_path / "dup.toml", text))
    seen = contacts(monkeypatch)
    before = esf.tree(synthetic.root)
    with pytest.raises(ValueError, match=r"^Candidate names must be different\.$"):
        run(synthetic, config, formats=formats, echo=lambda _: None) if runner == "documents" else run_tasks(config, formats=formats, out=tmp_path / "out", echo=lambda _: None)
    assert seen == [] and esf.tree(synthetic.root) == before and not (tmp_path / "out").exists()


def test_sc02_8_an_openai_role_on_the_server_base_url_is_refused_naming_the_candidate_the_key_and_the_url(tmp_path):
    message = refused(tmp_path, toml(URL, candidate_text(f'vision_url = "{URL}"', 'vision_provider = "openai"')))
    assert "Candidate X" in message and "vision_url" in message and URL in message
    assert "vision_url" in refused(tmp_path, toml(URL, candidate_text(f'vision_url = "{URL}/"', 'vision_provider = "openai"')), "slash")  # `/v1/` is the same server.


def test_sc02_8_an_openai_role_with_no_url_of_its_own_is_on_base_url_and_refused_too(tmp_path):
    message = refused(tmp_path, toml(URL, candidate_text('reasoning_provider = "openai"')))
    assert "Candidate X" in message and "reasoning_provider" in message and URL in message


def test_sc02_8_an_openai_role_on_the_url_of_an_lmstudio_role_is_refused(tmp_path):
    first = ['name = "first"', 'vision = "v"', 'reasoning = "r"', f'vision_url = "{OTHER}"', 'vision_provider = "openai"']
    second = ['name = "second"', 'vision = "v"', 'reasoning = "r"', f'reasoning_url = "{OTHER}"']  # Defaults to lmstudio.
    message = refused(tmp_path, toml(URL, first, second))
    assert "Candidate first" in message and "vision_url" in message and OTHER in message


def test_sc02_8_an_openai_role_on_a_decision_url_that_is_lmstudio_is_refused_even_when_the_run_would_not_call_it(tmp_path):
    first = ['name = "first"', 'vision = "v"', 'reasoning = "r"', f'reasoning_url = "{OTHER}"', 'reasoning_provider = "openai"']
    second = ['name = "second"', 'vision = "v"', 'decision = "d"', f'decision_url = "{OTHER}"', 'decision_provider = "lmstudio"']
    message = refused(tmp_path, toml(URL, first, second))
    assert "Candidate first" in message and "reasoning_url" in message and OTHER in message


def test_sc02_8_the_same_url_given_openai_by_two_roles_and_two_candidates_is_accepted(tmp_path):
    both = ['name = "both"', 'vision = "v"', 'reasoning = "r"', f'vision_url = "{OTHER}"', 'vision_provider = "openai"', f'reasoning_url = "{OTHER}"',
            'reasoning_provider = "openai"']
    another = ['name = "another"', 'vision = "v"', 'reasoning = "r"', f'vision_url = "{OTHER}"', 'vision_provider = "openai"']
    assert len(load_config(write(tmp_path / "ok.toml", toml(URL, both, another)))["candidates"]) == 2


def test_sc02_8_an_openai_role_on_a_decision_url_that_is_systemone_is_accepted(tmp_path):
    first = ['name = "first"', 'vision = "v"', 'reasoning = "r"', f'vision_url = "{OTHER}"', 'vision_provider = "openai"']
    second = ['name = "second"', 'vision = "v"', 'decision = "d"', f'decision_url = "{OTHER}"', 'decision_provider = "systemone"']
    assert len(load_config(write(tmp_path / "ok.toml", toml(URL, first, second)))["candidates"]) == 2


def test_sc02_a_candidate_naming_no_model_for_a_role_does_not_count_that_role_as_a_server(tmp_path):
    """A reasoning-only replay config (vision empty) with a stray `vision_provider`: the vision role names no model, so it has no server to clash."""
    text = toml(URL, ['name = "replay"', 'reasoning = "r"', f'vision_url = "{URL}"', 'vision_provider = "openai"'])
    [candidate] = load_config(write(tmp_path / "replay.toml", text), reasoning_only=True)["candidates"]
    assert candidate["vision"] == "" and servers.named_roles(candidate) == ["reasoning"]


# The server helpers ----------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_lmstudio_servers_of_a_run_are_base_url_first_then_role_urls_then_called_decision_urls_each_once(tmp_path):
    third = "http://127.0.0.1:8083/v1"
    config = {"base_url": URL}
    candidates = [{"name": "m", "vision": "v", "reasoning": "r", "vision_url": OTHER, "vision_provider": "openai"},
                  {"name": "l", "vision": "v", "reasoning": "r", "reasoning_url": third + "/", "vision_url": URL + "/"},
                  {"name": "d", "vision": "", "reasoning": "", "decision": "x", "decision_provider": "lmstudio", "decision_url": OTHER.replace("8082", "8084")},
                  {"name": "s", "vision": "", "reasoning": "", "decision": "y", "decision_provider": "systemone", "decision_url": "http://127.0.0.1:8009/v1"}]
    assert servers.lmstudio_servers(config, candidates) == [URL, third]
    assert servers.lmstudio_servers(config, candidates, calls_decisions=True) == [URL, third, "http://127.0.0.1:8084/v1"]  # Only a called lmstudio decision URL; never systemone.
    assert servers.openai_servers(candidates) == [OTHER]
    assert servers.lmstudio_servers(config, []) == [URL]  # `[server] base_url` is always one, whether or not a role uses it.


def test_a_role_that_names_no_model_has_no_server():
    candidate = {"name": "k", "vision": "", "reasoning": "r", "vision_url": OTHER, "vision_provider": "openai"}
    assert servers.named_roles(candidate) == ["reasoning"] and servers.openai_servers([candidate]) == []


# FR-09 / FR-10: variants -----------------------------------------------------------------------------------------------------------------------------------------------

CANDIDATES = [{"name": "A", "vision": "v", "reasoning": "r"}, {"name": "P", "vision": "p", "reasoning": "r", "reading_format": "spotting"},
              {"name": "O", "vision": "v", "reasoning": "r", "reading_format": "v7-lines"}]


def test_fr09_formats_expand_only_candidates_with_no_format_of_their_own():
    names = [candidate["name"] for candidate in format_variants(CANDIDATES, ["v7-lines", "spans"])]
    assert names == ["A@v7-lines", "A@spans", "P", "O"]
    variants = format_variants(CANDIDATES, ["v7-lines", "spans"])
    assert [variant.get("reading_format") for variant in variants] == ["v7-lines", "spans", "spotting", "v7-lines"] and variants[2] is CANDIDATES[1]
    assert format_variants(CANDIDATES, []) is CANDIDATES  # No formats: the list as it is.


def test_fr09_today_s_candidates_expand_as_they_always_did():
    plain = [{"name": "baseline", "vision": "v", "reasoning": "r"}]
    assert format_variants(plain, ["v7-lines", "spans"]) == [{**plain[0], "name": "baseline@v7-lines", "reading_format": "v7-lines"},
                                                           {**plain[0], "name": "baseline@spans", "reading_format": "spans"}]


def test_sc10_a_spotting_candidate_has_no_schema_variant_and_the_others_keep_theirs():
    names = [candidate["name"] for candidate in schema_variants(CANDIDATES)]
    assert names == ["A", "A@no-schema", "P", "O", "O@no-schema"]
    assert [candidate for candidate in schema_variants(CANDIDATES) if candidate["name"] == "A@no-schema"][0]["schema_enforced"] is False


# SC-19, SC-10, SC-24.8: the dry-run lines ----------------------------------------------------------------------------------------------------------------------------------

def mixed(a, b, temperature="0.1", extra=()):
    """FX-CFG-MIX: `M` (vision on B `openai`, thinking off, spotting, its own temperature; reasoning on A) and `L` (LM Studio only, no new key)."""
    m = ['name = "M"', 'vision = "paddle-ocr-vl"', f'vision_url = "{b}"', 'vision_provider = "openai"', "vision_thinking = false", 'reading_format = "spotting"',
         f"temperature = {temperature}", 'reasoning = "synthetic-reasoner"']
    lm = ['name = "L"', 'vision = "synthetic-vision"', 'reasoning = "synthetic-reasoner"']
    return toml(a, m, lm, *extra)


def today_lines(count, candidates, sampling="Sampling: temperature 0.1, seed None, schema enforced True.", server=None):
    return [f"Dry run: 68 test cases x {count} candidates x 1 repeats = {68 * count} documents. Server {server}; every model is listed. {sampling}", *candidates]


def test_sc19_1_the_mixed_dry_run_prints_todays_lines_then_one_line_for_m_none_for_l_and_one_emptying_line(synthetic, tmp_path):
    with fleet() as (started, order):
        a, b = started["A"].url, started["B"].url
        config = load_config(write(tmp_path / "mix.toml", mixed(a, b)))  # M's temperature (0.1) is the run's: not shown.
        before = esf.tree(synthetic.root)
        said = dry_documents(synthetic, config)
        assert said == today_lines(2, ["  M: vision paddle-ocr-vl, reasoning synthetic-reasoner", "  L: vision synthetic-vision, reasoning synthetic-reasoner",
                                       f"  M: vision {b} (openai), reasoning {a} (lmstudio); reading format spotting; thinking vision off",
                                       f"  LM Studio at {a} is emptied before every request to {b}."], server=a)
        assert esf.tree(synthetic.root) == before and not [entry for entry in order.since() if entry[2] == "POST"]


def test_sc19_2_a_temperature_that_differs_from_the_runs_is_shown_and_nothing_else_changes(synthetic, tmp_path):
    with fleet() as (started, _):
        a, b = started["A"].url, started["B"].url
        equal = dry_documents(synthetic, load_config(write(tmp_path / "equal.toml", mixed(a, b))))
        zero = dry_documents(synthetic, load_config(write(tmp_path / "zero.toml", mixed(a, b, "0"))))
    [shown] = [line for line in zero if line.startswith("  M: vision http")]
    [hidden] = [line for line in equal if line.startswith("  M: vision http")]
    assert shown == hidden + "; temperature 0" and "temperature" not in hidden
    assert [line for line in zero if line != shown] == [line for line in equal if line != hidden]  # Nothing else changes.


def test_sc19_3_the_task_runner_prints_the_same_extra_lines(tmp_path):
    with fleet() as (started, order):
        a, b = started["A"].url, started["B"].url
        config = load_config(write(tmp_path / "mix.toml", mixed(a, b, "0")))
        said = dry_tasks(config, ["transcription"])
        assert said[0].startswith("Dry run: transcription (48) x 2 candidates x 1 repeats = 96 cases.")
        assert said[1:] == [f"  M: vision {b} (openai), reasoning {a} (lmstudio); reading format spotting; thinking vision off; temperature 0",
                            f"  LM Studio at {a} is emptied before every request to {b}."]
        assert not [entry for entry in order.since() if entry[2] == "POST"]


def test_sc19_a_dry_run_with_an_own_format_counts_formats_only_for_the_candidates_it_expands(synthetic, tmp_path):
    """`--formats v7-lines,spans` expands `L` only: `M` has its own format and runs once, so each format line counts one candidate."""
    with fleet() as (started, _):
        a, b = started["A"].url, started["B"].url
        config = load_config(write(tmp_path / "mix.toml", mixed(a, b)))
        said = dry_documents(synthetic, config, formats=["v7-lines", "spans"])
        names = [line.split(":")[0].strip() for line in said[1:] if line.startswith("  ") and ": vision " in line]
        assert names == ["M", "L@v7-lines", "L@spans", "M"] and said[0].startswith("Dry run: 68 test cases x 3 candidates")  # The last is M's extra line.
        assert [line for line in said if line.startswith("  v7-lines: ") or line.startswith("  spans: ")] == [
            "  v7-lines: 68 documents x 1 candidate x 1 repeat, about 38 vision calls", "  spans: 68 documents x 1 candidate x 1 repeat, about 38 vision calls"]
        assert not any(line.startswith("  L@") and "reading format" in line for line in said)  # A variant's format is not an own key: no extra line for L's variants.


def test_sc19_5_and_sc24_8_every_lmstudio_server_is_named_once_in_an_emptying_line(synthetic, tmp_path):
    with fleet(("A", "A2", "B")) as (started, _):
        a, a2, b = started["A"].url, started["A2"].url, started["B"].url
        text = toml(a, ['name = "M2"', 'vision = "paddle-ocr-vl"', f'vision_url = "{b}"', 'vision_provider = "openai"', 'reasoning = "synthetic-reasoner"',
                        f'reasoning_url = "{a2}"'])
        said = dry_documents(synthetic, load_config(write(tmp_path / "m2.toml", text)))
        assert said[-3:] == [f"  M2: vision {b} (openai), reasoning {a2} (lmstudio); reading format v7-lines",
                             f"  LM Studio at {a} is emptied before every request to {b}.", f"  LM Studio at {a2} is emptied before every request to {b}."]


def test_sc24_8_a_called_lmstudio_decision_url_is_emptied_too_and_an_uncalled_one_is_not(tmp_path):
    with fleet(("A", "A3", "B")) as (started, order):
        a, a3, b = started["A"].url, started["A3"].url, started["B"].url
        text = toml(a, ['name = "D"', 'vision = "paddle-ocr-vl"', f'vision_url = "{b}"', 'vision_provider = "openai"', 'decision = "winnow-12b"',
                        'decision_provider = "lmstudio"', f'decision_url = "{a3}"'])
        config = load_config(write(tmp_path / "d.toml", text))
        called = dry_tasks(config, ["transcription", "decisions"])
        assert [line for line in called if "LM Studio at" in line] == [f"  LM Studio at {a} is emptied before every request to {b}.",
                                                                       f"  LM Studio at {a3} is emptied before every request to {b}."]
        mark = order.mark()
        uncalled = dry_tasks(config, ["transcription"])
        assert [line for line in uncalled if "LM Studio at" in line] == [f"  LM Studio at {a} is emptied before every request to {b}."]
        assert not order.since(mark, "A3")  # The decision server is not even asked (the guard checks it only when a chosen task calls it).


@pytest.mark.parametrize("runner", ["documents", "tasks"])
def test_sc10_1_compare_schema_gives_the_spotting_candidate_no_variant_and_says_so(runner, synthetic, tmp_path):
    with fleet() as (started, order):
        a, b = started["A"].url, started["B"].url
        plain = ['name = "A"', 'vision = "synthetic-vision"', 'reasoning = "synthetic-reasoner"']
        spotting = ['name = "P"', 'vision = "paddle-ocr-vl"', f'vision_url = "{b}"', 'vision_provider = "openai"', 'reading_format = "spotting"', 'reasoning = "synthetic-reasoner"']
        config = load_config(write(tmp_path / "fmt.toml", toml(a, plain, spotting)))
        before = esf.tree(synthetic.root)
        said = dry_documents(synthetic, config, compare_schema=True) if runner == "documents" else dry_tasks(config, ["transcription"], compare_schema=True)
        assert said[0].split(" x ")[1] == "3 candidates"  # A, A@no-schema, P.
        assert "  P: no P@no-schema variant: spotting sends no schema." in said
        assert [line for line in said if "P@no-schema" in line] == ["  P: no P@no-schema variant: spotting sends no schema."]  # Only the line that says there is none.
        if runner == "documents":
            assert [line.split(":")[0].strip() for line in said if ": vision " in line and "(" not in line] == ["A", "A@no-schema", "P"]
        assert esf.tree(synthetic.root) == before and not [entry for entry in order.since() if entry[2] == "POST"]


def test_sc10_3_known_good_drops_an_own_reading_format_with_the_vision_model(synthetic, tmp_path):
    with fleet() as (started, order):
        a, b = started["A"].url, started["B"].url
        spotting = ['name = "P"', 'vision = "paddle-ocr-vl"', f'vision_url = "{b}"', 'vision_provider = "openai"', 'reading_format = "spotting"', 'reasoning = "synthetic-reasoner"']
        config = load_config(write(tmp_path / "kg.toml", toml(a, spotting)))
        said = dry_documents(synthetic, config, known_good=True)
        assert said[1] == "  P@known-good: vision none (known-good input), reasoning synthetic-reasoner"
        assert said[2:] == [f"  P@known-good: reasoning {a} (lmstudio)"]  # No format, no vision server, so B is not named and nothing is emptied for it.
        assert not [entry for entry in order.since() if entry[1] == "B" and entry[2] == "POST"]
