"""The per-candidate server settings of specs/eval-model-servers, configuration side (SC-01, SC-02, SC-09, SC-10, SC-19). Today this file holds SL-03's SC-09.

Synthetic data only: a synthetic corpus in `tmp_path` and a config whose server is a closed loopback port, so any contact would fail differently from the refusal under test.
"""

import pytest

from evals import run as eval_run
from evals.run import check_formats, load_config, run
from evals.tasks import runner as task_runner
from evals.tasks.runner import run_tasks

import eval_server_fixtures as esf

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
