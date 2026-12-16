"""The per-role servers of specs/eval-model-servers in the documents suite (SL-06): the guard of every role server (SC-03, SC-24.5, SC-24.6), today's config still running as it does
(SC-01 .2 – .4), the requests going to the server of their role (SC-04.1, .2, .5, .7, .9) and `run.json`'s `roles`, `sampling` and per-role identity.

SL-07 (the second half of this file): emptying LM Studio before an `openai` request, `load_fail`, thinking and per-candidate temperature in the documents runner. The `report.md` half
of SC-07.4 is SL-10's.

SL-08 (the last part of this file): the same in the task suite (`python -m evals.tasks`: the guard of every role server and called decision URL, `run.json`, the judge) and in the reasoning
replay (SC-20, SC-05-V8).

Synthetic data and loopback doubles only (tests/eval_server_fixtures.py): a synthetic corpus in `tmp_path`, every double started before any request. The process-wide network guard is
not installed (`network_guard=False`, as tests/test_evals.py does): it is permanent for the process, and what is under test is the server guard, not the socket hook.
"""

import json
from pathlib import Path
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from evals import servers as eval_servers
from evals.guard import GuardError
from evals.replay import replay
from evals.run import load_config, main, run
from evals.tasks import TASKS
from evals.tasks import runner as task_runner
from evals.tasks.runner import run_tasks
from home_manager.models import model_client
from home_manager.models.gpu_host import PORT as RELAY_PORT
from home_manager.models.residency import MANAGED_MARKER
from home_manager.models.vision import READING_FORMATS

import eval_model_servers_baseline as base
import eval_server_fixtures as esf

SPOTTING = esf.spotting_answer(esf.TWO_ROWS)
IMAGE_HASH = re.compile(r"sha256:[0-9a-f]{64}")
MARK = "PRIVATE-corpus-PATH-7"


def silent(_):
    pass


@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    """FX-SYN, made once for the module (a run only reads it)."""
    return esf.make_synthetic(tmp_path_factory.mktemp("fx-syn") / "synthetic")


@pytest.fixture
def sub(syn, tmp_path):
    """FX-SUB: the photo receipts c1 and c2."""
    return esf.make_sub(syn.root, tmp_path / "sub")


def quoted(value):
    return "true" if value is True else "false" if value is False else json.dumps(value)


def write_config(path, base_url, *candidates, sampling=""):
    """A models.toml at `path`: `[server] base_url`, an optional `[sampling]` body and one `[[candidate]]` per dict."""
    parts = [f'[server]\nbase_url = "{base_url}"\n']
    if sampling:
        parts.append(f"[sampling]\n{sampling}\n")
    for candidate in candidates:
        parts.append("[[candidate]]\n" + "".join(f"{key} = {quoted(value)}\n" for key, value in candidate.items()))
    Path(path).write_text("\n".join(parts), encoding="utf-8", newline="\n")
    return Path(path)


def mixed(url_b, **extra):
    """`M` of FX-CFG-MIX less temperature and vision thinking (SC-04): vision on B `openai` reading in `spotting`, reasoning on the run's LM Studio."""
    return {"name": "M", "vision": "paddle-ocr-vl", "vision_url": url_b, "vision_provider": "openai", "reading_format": "spotting",
            "reasoning": "synthetic-reasoner", **extra}


def script_b(s, count=40):
    """B answers every vision request with the `two-rows` spotting reply (re-sent until the run ends)."""
    s.B.state["raw_outputs"] = [SPOTTING] * count


def photo_pages(corpus):
    """The vision requests a spotting read of `corpus` sends: one per page of each case that is not a text PDF (which is never sent to a vision model)."""
    return sum(case.info.pages for case in corpus.cases(("admitted",), "all") if case.info.source_kind != "native_pdf")


def chats(order, label, after=0):
    """The decoded bodies of the chat completions `label` received since `after`."""
    return [json.loads(entry[4]) for entry in order.posts(after, label)]


def has_image(body):
    return any(part.get("type") == "image_url" for message in body["messages"] for part in (message["content"] if isinstance(message["content"], list) else []))


def lines_of(folder):
    return [json.loads(text) for text in (Path(folder) / "results.jsonl").read_text(encoding="utf-8").splitlines()]


def run_json(folder):
    return json.loads((Path(folder) / "run.json").read_text(encoding="utf-8"))


def roles_of(entry, vision=None, reasoning=None):
    """C-ROLES: `entry["roles"]` has one key per role that names a model, and each value exactly `url`, `provider`, `thinking`."""
    expected = {role: {"url": value[0], "provider": value[1], "thinking": value[2]} for role, value in (("vision", vision), ("reasoning", reasoning)) if value}
    assert entry["roles"] == expected
    assert all(set(value) == {"url", "provider", "thinking"} for value in entry["roles"].values())


def tree_of(*roots):
    return [esf.tree_of(root) for root in roots]


# --- SC-01: today's config runs as it did (documents half) --------------------------------------------------------------------------------------------------------

def sc01_documents(tmp_path, sub):
    """A documents run of FX-CFG-TODAY on A, and what it wrote, compared with CH-2 and CH-4."""
    with esf.servers(("A",)) as s:
        config = load_config(esf.config_today(tmp_path / "models.toml", s.A.url))
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(sub)})
        capture = base.Capture(s.order)
        with capture.around("documents_v7_lines"):
            folder = run(sub, config, network_guard=False, echo=silent)
        return s.A.url, folder, base.folder_capture(folder), capture.bodies["documents_v7_lines"]


@pytest.fixture(scope="module")
def todays(syn, tmp_path_factory):
    work = tmp_path_factory.mktemp("sc01")
    sub = esf.make_sub(syn.root, work / "sub")
    url, folder, found, bodies = sc01_documents(work, sub)
    return {"url": url, "folder": folder, "found": found, "bodies": bodies}


def test_sc01_documents_2_run_json_of_todays_config_equals_ch2_but_for_roles_and_sampling_in_each_candidate(todays):
    ch2 = json.loads((base.DATA / "ch2.json").read_text(encoding="utf-8"))["documents"]
    found = todays["found"]
    added = {"roles", "sampling"}
    for candidate in found["run"]["candidates"]:
        assert added <= set(candidate)
    assert found["run"]["candidates"][0]["sampling"] == found["run"]["sampling"]  # No candidate temperature: the run's own.
    roles_of(found["run"]["candidates"][0], vision=("http://127.0.0.1:PORT/v1", "lmstudio", None), reasoning=("http://127.0.0.1:PORT/v1", "lmstudio", None))
    without = {**found["run"], "candidates": [{key: value for key, value in candidate.items() if key not in added} for candidate in found["run"]["candidates"]]}
    assert without == ch2["run"]  # Every other key, at every level, the same: the identities too (fingerprints by shape).
    assert found["files"] == ch2["files"]
    assert found["summary"] == ch2["summary"] and found["report"] == ch2["report"]
    raw = run_json(todays["folder"])
    assert re.fullmatch(r"[0-9a-f]{64}", raw["candidates"][0]["identity"]["vision"]["fingerprint"])
    assert raw["candidates"][0]["roles"]["vision"]["url"] == todays["url"] == raw["base_url"]


def test_sc01_documents_3_result_lines_of_todays_config_equal_ch2_and_have_no_new_key(todays):
    ch2 = json.loads((base.DATA / "ch2.json").read_text(encoding="utf-8"))["documents"]
    found = todays["found"]
    assert found["results"] == ch2["results"]
    assert found["result_keys"] == ch2["result_keys"]
    new = {"provider", "url", "thinking", "chat_template_kwargs", "temperature", "sampling", "roles"}
    assert all(not (new & set(item["keys"] + (item["details"] or []))) for item in found["result_keys"])


def test_sc01_documents_4_request_bytes_of_todays_config_equal_ch4_and_carry_no_chat_template_kwargs(todays):
    ch4 = json.loads((base.DATA / "ch4.json").read_text(encoding="utf-8"))["requests"]["documents_v7_lines"]

    def same(items):  # The image digest depends on the platform's font (SL-01 note on CH-4): the request around it is what is compared.
        return [{**item, "body": IMAGE_HASH.sub("sha256:<image>", item["body"])} for item in items]

    assert same(todays["bodies"]) == same(ch4)
    assert all("chat_template_kwargs" not in item["body"] for item in todays["bodies"])
    assert all('"temperature": 0.1' in item["body"] for item in todays["bodies"])


# --- SC-03: each role server passes the guard before anything starts -----------------------------------------------------------------------------------------------------

def refused(sub, path, error=GuardError, match=None, dry_run=False):
    """`run` of the config at `path` is refused: the exception, with the corpus and its results folder untouched."""
    before = tree_of(sub.root)
    with pytest.raises(error, match=match) as caught:
        run(sub, load_config(path), network_guard=False, echo=silent, dry_run=dry_run)
    assert tree_of(sub.root) == before and not (sub.root / "results").exists()
    return str(caught.value)


def silent_servers(s):
    """C-REFUSE's C-ORDER clause: no POST (no chat, load or unload) on any started server."""
    assert [entry for entry in s.order.since(0) if entry[2] == "POST"] == []


def test_sc03_documents_1_a_vision_url_on_the_relays_port_is_refused_naming_the_role_server_and_no_case(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        relay = f"http://127.0.0.1:{RELAY_PORT}/v1"
        path = write_config(tmp_path / "m.toml", s.A.url, mixed(relay, vision_provider="lmstudio"))
        message = refused(sub, path, match="relay")
        assert f"vision server {relay}" in message and not (set(esf.sub_cases(sub)[:2]) & set(re.findall(r"\w+", message)))
        silent_servers(s)


def test_sc03_documents_1_the_cli_refuses_the_same_config_with_a_nonzero_exit_and_no_run_folder(sub, tmp_path, capsys, monkeypatch):
    # `main` installs the process-wide network guard, an audit hook that cannot be removed and would refuse every later test's name lookup.
    monkeypatch.setattr("evals.run.install_network_guard", lambda *args, **kwargs: None)
    with esf.servers(("A", "B")) as s:
        relay = f"http://127.0.0.1:{RELAY_PORT}/v1"
        path = write_config(tmp_path / "m.toml", s.A.url, mixed(relay, vision_provider="lmstudio"))
        assert main(["--corpus", str(sub.root), "--config", str(path), "--split", "all"]) == 1
        assert f"vision server {relay}" in capsys.readouterr().err
        assert not (sub.root / "results").exists()
        silent_servers(s)


def test_sc03_documents_2_a_model_missing_from_its_own_role_servers_listing_is_refused_though_another_server_lists_it(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        assert "synthetic-vision" in s.A.state["models"] and "synthetic-vision" not in s.B.state["models"]
        path = write_config(tmp_path / "m.toml", s.A.url, {"name": "X", "vision": "synthetic-vision", "vision_url": s.B.url, "vision_provider": "openai",
                                                           "reasoning": "synthetic-reasoner"})
        message = refused(sub, path, error=ValueError, match="does not list this model ID")
        assert f"vision server {s.B.url}: synthetic-vision" in message
        silent_servers(s)


def test_sc03_documents_3_a_reasoning_url_where_nothing_listens_is_refused_before_the_run_folder_exists(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        closed = s.closed
        path = write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url, reasoning_url=closed))
        message = refused(sub, path, error=ValueError, match="No local model server answered")
        assert closed in message and "reasoning server" in message
        silent_servers(s)


class RelayMarked:
    """A loopback server whose native listing carries the relay's marker (`managed_by`), and whose /v1/models lists one model: the relay by probe."""

    def __init__(self, model):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                body = {"managed_by": MANAGED_MARKER, "models": []} if self.path == "/api/v1/models" else \
                    {"object": "list", "data": [{"id": model, "object": "model", "owned_by": "synthetic", "created": 0, "meta": {}}]}
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                outer.paths.append(self.path)

            def do_POST(self):  # No request but a listing is ever expected.
                outer.paths.append("POST " + self.path)
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

        self.paths = []
        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_sc03_documents_5_a_role_server_whose_native_listing_carries_the_relays_marker_is_refused_by_the_probe(sub, tmp_path):
    with esf.servers(("A", "B")) as s, RelayMarked("paddle-ocr-vl") as relay:
        path = write_config(tmp_path / "m.toml", s.A.url, mixed(relay.url))
        message = refused(sub, path, match="GPU relay")
        assert f"vision server {relay.url}" in message
        assert not [path for path in relay.paths if path.startswith("POST")]
        silent_servers(s)


def test_sc03_documents_7_a_refused_run_leaves_the_corpus_and_every_server_untouched_in_a_dry_run_too(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        relay = f"http://127.0.0.1:{RELAY_PORT}/v1"
        path = write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url, reasoning_url=relay))
        message = refused(sub, path, match="relay", dry_run=True)
        assert f"reasoning server {relay}" in message
        silent_servers(s)


# --- SC-04: a mixed candidate's requests go to the server of their role -------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def routed(syn, tmp_path_factory):
    """One documents run of `M` (vision on B `openai` in spotting, reasoning on A) over c1 and c2 and the text PDF c3, with the order of every request."""
    work = tmp_path_factory.mktemp("sc04")
    corpus = esf.make_sub(syn.root, work / "sub", with_pdf=True)
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        script_b(s)
        config = load_config(write_config(work / "m.toml", s.A.url, mixed(s.B.url), sampling="temperature = 0.1"))
        attempts = []
        with model_client.recording(attempts.append):
            folder = run(corpus, config, split="all", network_guard=False, echo=silent)
        a_chats, b_chats = chats(s.order, "A"), chats(s.order, "B")
        yield {"corpus": corpus, "folder": folder, "attempts": attempts, "a": a_chats, "b": b_chats, "urls": (s.A.url, s.B.url), "order": s.order,
               "native": list(s.A.native["calls"])}


def test_sc04_routing_1_the_run_finishes_with_a_line_per_case_that_is_neither_load_fail_nor_a_lost_connection(routed):
    lines = lines_of(routed["folder"])
    assert [line["case_id"] for line in lines] == [case.id for case in routed["corpus"].cases(("admitted",), "all")]
    assert {line["candidate"] for line in lines} == {"M"}
    assert all(line["status"] != "load_fail" and line["details"].get("failure") not in ("load_fail", "model_connection") for line in lines)
    assert all(line["reading_format"] == "spotting" and line["prompt_version"] == READING_FORMATS["spotting"] for line in lines)


def test_sc04_routing_2_every_image_request_is_a_spotting_request_on_b_and_every_other_chat_is_on_a(routed):
    assert routed["b"] and all(has_image(body) for body in routed["b"])
    assert not any(has_image(body) for body in routed["a"])
    for body in routed["b"]:
        assert body["model"] == "paddle-ocr-vl" and "response_format" not in body
        assert [message["role"] for message in body["messages"]] == ["user"]
        assert [part.get("text") for part in body["messages"][0]["content"] if part["type"] == "text"] == ["Spotting:"]
    assert all(body["model"] == "synthetic-reasoner" for body in routed["a"])
    spotting = [attempt for attempt in routed["attempts"] if attempt["task"] == "transcription"]
    assert len(routed["b"]) == len(spotting) == photo_pages(routed["corpus"])  # Spotting has no rescue (OD-3): one request per photo page.
    reasoning = [attempt for attempt in routed["attempts"] if attempt["task"] != "transcription"]
    assert reasoning and len(routed["a"]) == len(reasoning)


def test_sc04_routing_5_run_json_gives_the_mixed_candidate_its_role_servers_sampling_format_and_per_role_identity(routed):
    a_url, b_url = routed["urls"]
    manifest = run_json(routed["folder"])
    [entry] = manifest["candidates"]
    roles_of(entry, vision=(b_url, "openai", None), reasoning=(a_url, "lmstudio", None))
    assert entry["sampling"] == manifest["sampling"] == {"temperature": 0.1, "seed": None, "schema_enforced": True}
    assert entry["reading_format"] == "spotting" and entry["prompt_version"] == READING_FORMATS["spotting"]
    assert entry["vision_url"] == b_url and entry["vision_provider"] == "openai"  # The candidate's own keys, under their names (FR-06 (d)).
    assert manifest["base_url"] == a_url
    vision, reasoning = entry["identity"]["vision"], entry["identity"]["reasoning"]
    assert vision["model"] == "paddle-ocr-vl" and re.fullmatch(r"[0-9a-f]{64}", vision["fingerprint"])
    assert (vision["quantization"], vision["architecture"], vision["context_length"]) == ("unknown",) * 3
    assert vision["reported"]["owned_by"] == "llamacpp" and vision["reported"]["meta"] == esf.B_META and vision["reported"]["id"] == "paddle-ocr-vl"
    assert not ({"created", "object"} & set(vision["reported"]))  # The volatile fields are dropped (model_client.VOLATILE_METADATA).
    assert reasoning["model"] == "synthetic-reasoner" and re.fullmatch(r"[0-9a-f]{64}", reasoning["fingerprint"])
    assert (reasoning["quantization"], reasoning["architecture"], reasoning["context_length"]) == ("Q4_K_M", "synthetic-arch", 8192)  # A's /api/v0 details.
    assert "reported" not in reasoning  # An LM Studio identity has today's keys.


def test_sc04_routing_5_the_runs_own_identity_step_asks_a_for_details_and_b_for_none(tmp_path):
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        mark = s.order.mark()
        on_b = eval_servers.identity(s.B.url, "openai", "paddle-ocr-vl")
        on_a = eval_servers.identity(s.A.url, "lmstudio", "synthetic-reasoner")
        assert [(entry[2], entry[3]) for entry in s.order.since(mark, "B")] == [("GET", "/v1/models")]
        assert [(entry[2], entry[3]) for entry in s.order.since(mark, "A")] == [("GET", "/v1/models"), ("GET", "/api/v0/models/synthetic-reasoner")]
        assert on_b["quantization"] == "unknown" and on_a["quantization"] == "Q4_K_M" and on_a["architecture"] == "synthetic-arch"


def test_sc04_routing_5_an_openai_listing_that_reports_ftype_and_n_ctx_gives_quantization_and_context_length_nothing_else(tmp_path):
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        s.B.state["model_meta"] = {**esf.B_META, "ftype": "MOSTLY_BF16", "n_ctx": 16384}
        found = eval_servers.identity(s.B.url, "openai", "paddle-ocr-vl")
        assert (found["quantization"], found["architecture"], found["context_length"]) == ("MOSTLY_BF16", "unknown", 16384)
        s.B.state["model_meta"] = {**esf.B_META, "ftype": "", "n_ctx": 0}
        found = eval_servers.identity(s.B.url, "openai", "paddle-ocr-vl")
        assert (found["quantization"], found["context_length"]) == ("unknown", "unknown")
        assert eval_servers.identity(s.B.url, "openai", "not-listed")["fingerprint"] == "unknown"


def test_sc04_routing_7_a_text_pdf_sends_no_request_to_b(routed):
    corpus = routed["corpus"]
    assert any(case.info.source_kind == "native_pdf" for case in corpus.cases(("admitted",), "all"))
    assert len(routed["b"]) == photo_pages(corpus)  # The count of the photo pages alone: the PDF's text page is never sent to a vision model.
    assert all(has_image(body) for body in routed["b"])


def test_sc04_routing_9_the_same_model_id_on_a_and_on_b_has_different_fingerprints_and_the_same_listing_the_same_one():
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        s.B.state["models"] = ["paddle-ocr-vl", "synthetic-reasoner"]
        on_a = eval_servers.identity(s.A.url, "lmstudio", "synthetic-reasoner")["fingerprint"]
        on_b = eval_servers.identity(s.B.url, "openai", "synthetic-reasoner")["fingerprint"]
        assert re.fullmatch(r"[0-9a-f]{64}", on_a) and re.fullmatch(r"[0-9a-f]{64}", on_b) and on_a != on_b
        assert eval_servers.identity(s.B.url, "openai", "synthetic-reasoner")["fingerprint"] == on_b


def test_sc04_routing_stage_index_identity_is_the_run_jsons_per_role_identity_for_a_candidate_on_each_server(syn, tmp_path):
    """The identity the run built reaches every `stages.json` as it is (evals/stages/capture.py takes `identity` from the run's entry): vision on B `openai`, v7-lines, reasoning on A."""
    sub = esf.make_sub(syn.root, tmp_path / "sub")
    with esf.servers(("A", "B")) as s:
        base.script(s.B, by_schema={"document_transcription": base.photo_replies(sub)})
        config = load_config(write_config(tmp_path / "m.toml", s.A.url, {"name": "V", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai",
                                                                         "reasoning": "synthetic-reasoner"}))
        folder = run(sub, config, network_guard=False, echo=silent)
        [entry] = run_json(folder)["candidates"]
        roles_of(entry, vision=(s.B.url, "openai", None), reasoning=(s.A.url, "lmstudio", None))
        indexes = sorted((folder / "stages").rglob("stages.json"))
        assert len(indexes) == len(esf.sub_cases(sub)[:2])
        for path in indexes:
            assert json.loads(path.read_text(encoding="utf-8"))["identity"] == entry["identity"]
        assert chats(s.order, "B") and all(has_image(body) for body in chats(s.order, "B"))  # Vision went to B, as v7-lines (a schema).
        assert all(body["model"] == "paddle-ocr-vl" and "response_format" in body for body in chats(s.order, "B"))


# --- SC-24: `[server] base_url` is guarded though no role uses it; a role may not take its URL as `openai` ---------------------------------------------------------------

def sc24_guard_dry(sub, path):
    said = []
    assert run(sub, load_config(path), network_guard=False, echo=said.append, dry_run=True) is None
    return said


def test_sc24_guard_5_a_vision_url_equal_to_base_url_with_the_openai_provider_is_refused_by_load_config_naming_candidate_key_and_url(tmp_path):
    with esf.servers(("A", "B")) as s:
        path = write_config(tmp_path / "m.toml", s.A.url, {"name": "Same", "vision": "paddle-ocr-vl", "vision_url": s.A.url, "vision_provider": "openai",
                                                           "reasoning": "synthetic-reasoner"})
        with pytest.raises(ValueError) as caught:
            load_config(path)
        assert "Candidate Same" in str(caught.value) and "vision_url" in str(caught.value) and s.A.url in str(caught.value)
        silent_servers(s)


def test_sc24_guard_6_a_base_url_on_the_relays_port_is_refused_though_no_role_uses_it_and_nothing_is_written_or_sent(sub, tmp_path):
    with esf.servers(("A2", "B")) as s:
        relay = f"http://127.0.0.1:{RELAY_PORT}/v1"
        path = write_config(tmp_path / "m.toml", relay, mixed(s.B.url, reasoning_url=s.A2.url))
        message = refused(sub, path, match="relay")
        assert f"[server] base_url server {relay}" in message
        silent_servers(s)


def test_sc24_guard_6_a_base_url_whose_native_listing_carries_the_relays_marker_is_refused_by_the_probe(sub, tmp_path):
    with esf.servers(("A2", "B")) as s, RelayMarked("synthetic-reasoner") as relay:
        path = write_config(tmp_path / "m.toml", relay.url, mixed(s.B.url, reasoning_url=s.A2.url))
        message = refused(sub, path, match="GPU relay")
        assert f"[server] base_url server {relay.url}" in message
        assert not [seen for seen in relay.paths if seen.startswith("POST")]
        silent_servers(s)


def test_sc24_guard_a_base_url_nothing_listens_on_or_without_the_native_api_passes_the_guard_and_no_model_is_asked_of_it(sub, tmp_path):
    """GR-4: the guard checks `[server] base_url` but lists no model on it when no role (and no judge) uses it; its relay probe treats a connection error or a 404 as 'not the relay'."""
    with esf.servers(("A2", "B", "N")) as s:
        for url in (s.closed, s.N.url):
            path = write_config(tmp_path / "m.toml", url, mixed(s.B.url, reasoning_url=s.A2.url))
            said = sc24_guard_dry(sub, path)
            assert said[0].startswith("Dry run: ") and f"Server {url};" in said[0]
        s.N.state["models"] = []  # Not even a listing of its own: no model is asked of a server that no role uses.
        sc24_guard_dry(sub, write_config(tmp_path / "n.toml", s.N.url, mixed(s.B.url, reasoning_url=s.A2.url)))
        assert not [entry for entry in s.order.since(0, "N") if entry[3] == "/v1/models" and entry[2] != "GET"]
        silent_servers(s)
        assert not (sub.root / "results").exists()


def test_sc24_guard_a_role_on_base_url_lists_its_model_there_and_a_role_on_another_server_lists_it_on_that_one(sub, tmp_path):
    with esf.servers(("A", "A2", "B")) as s:
        s.A2.state["models"] = ["synthetic-reasoner"]
        said = sc24_guard_dry(sub, write_config(tmp_path / "ok.toml", s.A.url, mixed(s.B.url, reasoning_url=s.A2.url)))
        assert said[0].startswith("Dry run: ")
        s.A2.state["models"] = []
        refused(sub, write_config(tmp_path / "bad.toml", s.A.url, mixed(s.B.url, reasoning_url=s.A2.url)), error=ValueError, match="does not list this model ID",
                dry_run=True)


# ======================================================================================================================================================================
# SL-07: emptying LM Studio before an `openai` request (FR-04), `load_fail` (FR-05), thinking (FR-07) and temperature (FR-08) in the documents runner
# ======================================================================================================================================================================

REASONER, VISION, EMBED = "synthetic-reasoner", "synthetic-vision", esf.EMBED
MANAGEMENT = {"/api/v1/models/unload": "unload", "/api/v1/models/load": "load", "/v1/chat/completions": "chat"}
B_ALLOWED = {("POST", "/v1/chat/completions"), ("GET", "/v1/models"), ("GET", "/api/v1/models")}  # C-B-ONLY(B)
OFF = {"enable_thinking": False}


def compress(items):
    """`items` with each run of equal neighbours as one."""
    found = []
    for item in items:
        if not found or found[-1] != item:
            found.append(item)
    return found


def sequence(order):
    """The management calls and chats of every server in arrival order, as `kind:label` (a refused unload is `unload!:label`): `unload:A`, `load:A`, `chat:A`, `chat:B`."""
    return [f"{MANAGEMENT[entry[3]]}{'' if order.ok(entry) else '!'}:{entry[1]}" for entry in order.since(0) if entry[2] == "POST" and entry[3] in MANAGEMENT]


def loaded_at(order, label, seq, initial=esf.A_LOADED):
    """What LM Studio double `label` holds after its requests up to `seq` (C-ORDER-EMPTY's replay)."""
    states = esf.loaded_over_time(order, label, initial, upto=seq)
    return set(states[-1][1]) if states else set(initial)


def empty_at_b_chats(order, labels, b="B"):
    """C-ORDER-EMPTY(labels, b): at every chat on `b`, each listed server holds no generative model, and the embedding model stays loaded throughout. Not vacuous: `b` has a chat."""
    chats_on_b = order.posts(0, b)
    assert chats_on_b
    for entry in chats_on_b:
        for label in labels:
            assert loaded_at(order, label, entry[0]) <= {EMBED}, (label, entry[0])
    for label in labels:
        assert all(EMBED in held for _, held in esf.loaded_over_time(order, label, esf.A_LOADED))


def native_calls(order, label):
    """What the double's own `native["calls"]` log must hold, rebuilt from C-ORDER: every 2xx load, unload and chat it received."""
    found = []
    for entry in order.since(0, label):
        if entry[2] == "POST" and entry[3] in MANAGEMENT and order.ok(entry):
            body = json.loads(entry[4])
            found.append((MANAGEMENT[entry[3]], body.get("model") if entry[3] != "/api/v1/models/unload" else body["instance_id"]))
    return found


def doc_run(corpus, s, path, echo=silent, **options):
    return run(corpus, load_config(path), split="all", network_guard=False, echo=echo, **options)


@pytest.fixture(scope="module")
def emptied(syn, tmp_path_factory):
    """One documents run of `M` (vision on B `openai` in spotting, reasoning on A) over c1, c2 and the text PDF c3 with every request of both servers in C-ORDER."""
    work = tmp_path_factory.mktemp("sl07-mixed")
    corpus = esf.make_sub(syn.root, work / "sub", with_pdf=True)
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        script_b(s)
        path = write_config(work / "m.toml", s.A.url, mixed(s.B.url), sampling="temperature = 0.1")
        folder = doc_run(corpus, s, path)
        yield {"corpus": corpus, "folder": folder, "order": s.order, "urls": (s.A.url, s.B.url), "native": list(s.A.native["calls"]), "loaded": set(s.A.native["loaded"])}


# --- SC-04.3: LM Studio is emptied before each B request and reloaded for the next A request -------------------------------------------------------------------------------

def test_sc04_order_3_each_photo_case_is_unload_on_a_then_b_vision_then_load_on_a_then_a_reasoning_and_a_text_pdf_touches_only_a(emptied):
    cases = emptied["corpus"].cases(("admitted",), "all")
    assert any(case.info.source_kind == "native_pdf" for case in cases) and any(case.info.source_kind != "native_pdf" for case in cases)
    expected = [step for case in cases for step in (["chat:A"] if case.info.source_kind == "native_pdf" else ["unload:A", "chat:B", "load:A", "chat:A"])]
    assert compress(sequence(emptied["order"])) == compress(expected)  # OD-7: a reload per case.


def test_sc04_order_3_a_holds_no_generative_model_at_any_b_chat_keeps_the_embedding_model_and_its_own_log_agrees_with_c_order(emptied):
    empty_at_b_chats(emptied["order"], ["A"])
    assert emptied["native"] == native_calls(emptied["order"], "A")
    assert emptied["loaded"] == {REASONER, EMBED}  # The last case's reasoning reloaded the reasoner; B is untouched by any load.


# --- SC-04.4, .5 (run-wide): B gets only chats and plain listings --------------------------------------------------------------------------------------------------------

def test_sc04_b_only_4_b_received_only_chats_and_plain_listings_over_the_whole_run_and_no_api_v0_request(emptied):
    on_b = emptied["order"].method_paths(0, "B")
    assert on_b and set(on_b) <= B_ALLOWED
    assert not [path for _, path in on_b if path.startswith("/api/v0") or path.endswith(("/load", "/unload"))]


def test_sc04_b_only_5_the_pipelines_identity_lookups_skip_api_v0_on_b_while_a_still_gets_its_own(emptied):
    order = emptied["order"]
    first_b_chat = order.posts(0, "B")[0][0]
    # The first case's lookups came before this chat; a later case's pipeline asks B for its listing again, and still not for /api/v0.
    assert [entry for entry in order.since(first_b_chat, "B") if entry[2] == "GET" and entry[3] == "/v1/models"]
    on_a = [entry for entry in order.since(0, "A") if entry[3] == f"/api/v0/models/{REASONER}"]
    assert len(on_a) > 1  # The run's identity step and every lookup the pipelines made on A.


def test_sc04_b_only_6_every_stage_index_of_the_mixed_run_has_the_run_jsons_per_role_identity(emptied):
    [entry] = run_json(emptied["folder"])["candidates"]
    indexes = sorted((emptied["folder"] / "stages").rglob("stages.json"))
    assert len(indexes) == len(emptied["corpus"].cases(("admitted",), "all"))
    assert all(json.loads(path.read_text(encoding="utf-8"))["identity"] == entry["identity"] for path in indexes)
    assert entry["identity"]["vision"]["quantization"] == "unknown" and entry["identity"]["reasoning"]["quantization"] == "Q4_K_M"


# --- SC-21.2 with the real scope: two `case_scope`s from two threads take turns ------------------------------------------------------------------------------------------

def test_sc21_2_case_scope_two_real_scopes_in_two_threads_take_turns_each_sees_its_own_values_and_the_defaults_come_back():
    from concurrent.futures import ThreadPoolExecutor
    from home_manager.core.jobs import Work
    from home_manager.documents.reasoning import ReasoningConfig
    from home_manager.models import residency
    from home_manager.models.vision import VisionConfig, active_format
    with esf.servers(("A", "B")) as s:
        a, b = s.A, s.B
        first_inside, second_trying, first_done = threading.Event(), threading.Event(), threading.Event()
        seen = {}
        p = {"name": "P", "reading_format": "spotting", "vision_thinking": False}
        q = {"name": "Q", "reading_format": "spans", "reasoning_thinking": True}

        def probe(vision_on, reasoning_on):
            """What this thread's scope does: the reading format, the key a vision and a reasoning request carry, which identity lookup skips /api/v0, and whether an `openai` server is emptied for."""
            vision, reasoning = VisionConfig(base_url=vision_on.url, model="m"), ReasoningConfig(base_url=reasoning_on.url, model="m")
            mark = s.order.mark()
            model_client.model_identity(VisionConfig(base_url=a.url, model=VISION))
            model_client.model_identity(VisionConfig(base_url=b.url, model="paddle-ocr-vl"))
            skipped = {label: ("GET", f"/api/v0/models/{model}") not in s.order.method_paths(mark, label) for label, model in (("A", VISION), ("B", "paddle-ocr-vl"))}
            mark = s.order.mark()
            try:
                residency.ensure_loaded(VisionConfig(base_url=b.url if skipped["B"] else a.url, model="paddle-ocr-vl"), Work.detached())
                raised = False
            except ValueError:
                raised = True
            return {"format": active_format(), "vision": model_client.apply_sampling(vision, {}).get("chat_template_kwargs"),
                    "reasoning": model_client.apply_sampling(reasoning, {}).get("chat_template_kwargs"), "skipped": skipped, "raised": raised,
                    "touched": sorted({entry[1] for entry in s.order.since(mark)})}

        def first():
            with eval_servers.case_scope(p, [a.url], [b.url]):
                first_inside.set()
                assert second_trying.wait(5)
                time.sleep(0.3)  # Time for the second thread to enter its block, if it could.
                seen["first"] = probe(a, a)
                with ThreadPoolExecutor(1) as pool:  # A worker started inside the scope sees it too.
                    seen["worker"] = pool.submit(lambda: (active_format(), model_client.apply_sampling(VisionConfig(base_url=a.url, model="m"), {}).get("chat_template_kwargs"))).result(5)
            first_done.set()

        def second():
            assert first_inside.wait(5)
            second_trying.set()
            with eval_servers.case_scope(q, [b.url], [a.url]):
                assert first_done.is_set()  # It could only enter after the first block exited.
                seen["second"] = probe(a, a)

        run_threads(first, second)
        assert seen["first"] == {"format": "spotting", "vision": OFF, "reasoning": None, "skipped": {"A": False, "B": True}, "raised": False, "touched": ["A"]}
        assert seen["worker"] == ("spotting", OFF)
        # The second scope names A as `openai` and B as the LM Studio to empty: B has no native API, so A is never asked and the call fails.
        assert seen["second"]["format"] == "spans" and seen["second"]["vision"] is None and seen["second"]["reasoning"] == {"enable_thinking": True}
        assert seen["second"]["skipped"] == {"A": True, "B": False} and seen["second"]["raised"] and seen["second"]["touched"] == ["B"]
        # Today's defaults are back after both.
        assert active_format() == "v7-lines" and model_client._active_eval() is None and residency._emptying is None
        assert "chat_template_kwargs" not in model_client.apply_sampling(VisionConfig(base_url=a.url, model="m"), {})
        mark = s.order.mark()
        residency.ensure_loaded(VisionConfig(base_url=b.url, model="paddle-ocr-vl"), Work.detached())
        assert s.order.method_paths(mark) == [("GET", "/api/v1/models")] and s.order.since(mark, "A") == []


def test_sl12_r1_a_default_format_case_never_reads_a_spotting_case_format_while_that_one_waits_for_the_request_lock(monkeypatch):
    """Code review round 1, R-1 (FR-20, S-3, SC-21.2): a case on the app's own format enters the format scope too, so a `spotting` case in another thread cannot set its format
    while it waits for the request-settings lock. Before the fix the first case held only that lock, the second set `spotting`, blocked on the lock, and the first read `spotting`."""
    from home_manager.models.vision import active_format
    first_inside, second_reached_requests, first_done = threading.Event(), threading.Event(), threading.Event()
    seen = {}
    real = eval_servers.eval_requests

    def watched(*args, **kwargs):
        """Tells when the second thread asks for the request-settings lock (the first still holds it)."""
        if threading.current_thread().name == "second":
            second_reached_requests.set()
        return real(*args, **kwargs)

    monkeypatch.setattr(eval_servers, "eval_requests", watched)

    def first():
        with eval_servers.case_scope({"name": "D"}):
            first_inside.set()
            second_reached_requests.wait(1)  # Set at once before the fix; never set while the scope holds the format lock, so it times out.
            seen["first"] = active_format()
            first_done.set()  # The last thing the first case does inside its scope: the second can only enter after it, so it always sees this set.

    def second():
        assert first_inside.wait(5)
        with eval_servers.case_scope({"name": "S", "reading_format": "spotting"}):
            seen["second"] = (active_format(), first_done.is_set())

    threads = [threading.Thread(target=first, name="first"), threading.Thread(target=second, name="second")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert seen["first"] == "v7-lines"
    assert seen["second"] == ("spotting", True)  # It entered only after the first case was done.
    assert active_format() == "v7-lines"


def test_sl14_a_case_with_no_format_of_its_own_reads_the_format_its_callers_scope_set(local_model):
    """SL-14 (FR-20): the fix for R-1 holds the format lock for a no-format case without forcing the default, so a case run inside an outer `reading_format("spans")` sends a spans request
    (tests/test_receipt_layout_task.py wraps `run_one` this way), and the format is the outer scope's again after the case."""
    from home_manager.models.vision import active_format, reading_format
    local_model["output"] = {"spans": []}
    case = TASKS["receipt_layout"].cases()[0]
    with reading_format("spans"):
        task_runner.run_one(TASKS["receipt_layout"], case, local_model["config"])
        assert active_format() == "spans"
    sent = [body for body in local_model["requests"] if has_image(body)]
    assert sent and all(body["response_format"]["json_schema"]["name"].startswith("document_text_spans") for body in sent)
    assert active_format() == "v7-lines"


def run_threads(*targets):
    threads = [threading.Thread(target=target) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert not any(thread.is_alive() for thread in threads)


def test_sc21_2_case_scope_with_no_openai_server_and_no_new_key_changes_nothing_a_request_carries():
    from home_manager.models import residency
    from home_manager.models.vision import VisionConfig, active_format
    with eval_servers.case_scope({"name": "plain"}, ["http://127.0.0.1:1/v1"], []) as emptying:
        assert emptying.failure is None and active_format() == "v7-lines"
        assert "chat_template_kwargs" not in model_client.apply_sampling(VisionConfig(model="m"), {})
        assert eval_servers.pick_thinking({"name": "plain"})(VisionConfig(model="m")) is None
    assert residency._emptying is None and model_client._active_eval() is None


# --- SC-04-V2 – V7 --------------------------------------------------------------------------------------------------------------------------------------------------------

def reverse(s, **extra):
    """`R`: vision on A (LM Studio, v7-lines), reasoning on B (`openai`)."""
    s.B.state["models"] = [REASONER]
    return {"name": "R", "vision": VISION, "reasoning": REASONER, "reasoning_url": s.B.url, "reasoning_provider": "openai", **extra}


def test_sc04_v2_reverse_mix_unloads_a_before_each_reasoning_chat_on_b_and_reloads_a_vision_model_for_each_cases_vision_chat(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(sub)})
        folder = doc_run(sub, s, write_config(tmp_path / "m.toml", s.A.url, reverse(s)))
        assert chats(s.order, "B") and not any(has_image(body) for body in chats(s.order, "B")) and all(has_image(body) for body in chats(s.order, "A")[:1])
        empty_at_b_chats(s.order, ["A"])
        cases = len(lines_of(folder))
        steps = "".join({"unload:A": "u", "load:A": "l", "chat:A": "A", "chat:B": "B"}[step] for step in compress(sequence(s.order)))
        assert re.fullmatch(r"(?:u?lAuB)+", steps) and steps.count("l") == cases  # The vision model is loaded for each case, then unloaded before its reasoning chat on B.
        assert all(body["model"] == VISION for body in chats(s.order, "A")) and all(body["model"] == REASONER for body in chats(s.order, "B"))
        assert set(s.order.method_paths(0, "B")) <= B_ALLOWED


@pytest.fixture(scope="module")
def two_lmstudio(syn, tmp_path_factory):
    """SC-04-V3 and SC-24.1, .2: `M2`, vision on B `openai`, reasoning on A2, `[server] base_url` A (loaded, no role on it)."""
    work = tmp_path_factory.mktemp("sl07-two")
    corpus = esf.make_sub(syn.root, work / "sub")
    with esf.servers(("A", "A2", "B"), owned_by={"B": "llamacpp"}) as s:
        script_b(s)
        folder = doc_run(corpus, s, write_config(work / "m.toml", s.A.url, mixed(s.B.url, name="M2", reasoning_url=s.A2.url)))
        yield {"order": s.order, "folder": folder, "urls": (s.A.url, s.A2.url, s.B.url)}


def test_sc04_v3_and_sc24_empty_1_neither_a_nor_a2_holds_a_generative_model_at_any_b_chat_though_no_role_uses_a(two_lmstudio):
    order = two_lmstudio["order"]
    empty_at_b_chats(order, ["A", "A2"])
    assert any(entry[3] == "/api/v1/models/unload" and order.ok(entry) for entry in order.since(0, "A"))  # A's loaded model is unloaded.
    assert set(order.method_paths(0, "B")) <= B_ALLOWED  # C-B-ONLY(B)
    assert all(line["status"] != "load_fail" for line in lines_of(two_lmstudio["folder"]))


def test_sc24_empty_2_a_is_never_asked_to_load_anything_since_no_role_uses_it(two_lmstudio):
    order = two_lmstudio["order"]
    assert [entry for entry in order.since(0, "A") if entry[3] == "/api/v1/models/load"] == []
    assert [entry for entry in order.since(0, "A2") if entry[3] == "/api/v1/models/load"]  # A2 holds the reasoner and reloads it after each emptying.
    assert [entry for entry in order.since(0, "A") if entry[2] == "POST" and entry[3] == "/v1/chat/completions"] == []


def test_sc04_v4_and_v7_an_openai_server_beside_an_lm_studio_only_candidate_is_not_refused_and_l_sends_nothing_to_b_and_reloads_its_own_models(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        script_b(s)
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(sub)})
        folder = doc_run(sub, s, write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url), {"name": "L", "vision": VISION, "reasoning": REASONER}, sampling="temperature = 0.1"))
        lines = lines_of(folder)
        assert {line["candidate"] for line in lines} == {"M", "L"} and all(line["status"] != "load_fail" for line in lines)
        on_a = [entry for entry in s.order.posts(0, "A") if json.loads(entry[4])["model"] == VISION]
        assert on_a  # L's own vision requests.
        first = on_a[0][0]
        assert [entry for entry in s.order.since(0, "B") if entry[0] > first] == []  # SC-04-V7: after L starts, B is not asked anything.
        assert len(chats(s.order, "B")) == photo_pages(sub)  # M's vision requests alone.
        loads = [entry for entry in s.order.since(0, "A") if entry[3] == "/api/v1/models/load" and json.loads(entry[4])["model"] == VISION]
        assert loads and loads[0][0] < first  # SC-04-V4: L's first vision chat is preceded by a load of its model.
        for entry in s.order.posts(0, "A"):  # No chat on A ever happens while A's rebuilt loaded set lacks the target.
            assert json.loads(entry[4])["model"] in loaded_at(s.order, "A", entry[0])


def test_sc04_v5_b_stopping_after_c1_makes_c2s_vision_attempt_a_connection_failure_not_a_load_fail_and_the_run_finishes(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        script_b(s)
        path = write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url))

        def stop_after_first(message):
            if message.startswith("[1/2]"):
                s.B.stop()

        attempts = []
        with model_client.recording(attempts.append):
            folder = doc_run(sub, s, path, echo=stop_after_first)
        first, second = lines_of(folder)
        assert first["status"] != "load_fail" and first["details"].get("failure") != "load_fail"
        assert second["details"]["failure"] == "model_connection" and second["status"] != "load_fail"
        assert [attempt["error_category"] for attempt in attempts if attempt["task"] == "transcription"][-1] == "connection"
        assert run_json(folder)["finished_at"]
        summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        assert summary["candidates"]["M"]["failures"]["model_connection"] == 1


def test_sc04_v6_a_server_that_rejects_chat_template_kwargs_gives_http_422_and_model_http_with_no_second_request_without_the_key(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        s.B.state.update(status=422, error_body="chat_template_kwargs is not supported")
        attempts = []
        with model_client.recording(attempts.append):
            folder = doc_run(sub, s, write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url, vision_thinking=False)))
        vision = [attempt for attempt in attempts if attempt["task"] == "transcription"]
        assert vision and all(attempt["error_category"] == "http_422" for attempt in vision)
        assert all(line["details"]["failure"] == "model_http" for line in lines_of(folder))
        sent = chats(s.order, "B")
        assert len(sent) == len(vision) == photo_pages(sub) and all(body["chat_template_kwargs"] == OFF for body in sent)  # Nothing retries without it.


# --- SC-05: LM Studio can't be emptied: `load_fail` ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def refused_once(syn, tmp_path_factory):
    """SC-05.1 – .4: A's unload answers 500 with a 1000-character body for the first case only."""
    work = tmp_path_factory.mktemp("sl07-once")
    corpus = esf.make_sub(syn.root, work / "sub")
    with esf.servers(("A", "B")) as s:
        script_b(s)
        s.A.fail(unload_status=500)
        folder = doc_run(corpus, s, write_config(work / "m.toml", s.A.url, mixed(s.B.url)))
        yield {"folder": folder, "order": s.order, "urls": (s.A.url, s.B.url), "corpus": corpus}


def test_sc05_documents_1_the_case_whose_unload_was_refused_is_load_fail_with_a_prefix_of_the_error_naming_a_and_no_reply_text(refused_once):
    first, _ = lines_of(refused_once["folder"])
    a_url, b_url = refused_once["urls"]
    assert first["status"] == "load_fail" and first["details"]["failure"] == "load_fail" and set(first["details"]) == {"failure", "error"}
    full = f"LM Studio at {a_url} could not be emptied before a request to {b_url}: it refused to unload a model (HTTP 500)."
    error = first["details"]["error"]
    assert 0 < len(error) <= 300 and full.startswith(error) and a_url in error
    assert "EEE" not in error and first["case_id"] not in error and "paddle" not in error  # No server body, case id or document name.


def test_sc05_documents_2_no_chat_reached_either_server_between_the_refused_unload_and_the_next_successful_one(refused_once):
    order = refused_once["order"]
    failed = [entry for entry in order.since(0, "A") if entry[3] == "/api/v1/models/unload" and not order.ok(entry)]
    assert len(failed) == 1
    later = [entry for entry in order.since(0, "A") if entry[3] == "/api/v1/models/unload" and order.ok(entry) and entry[0] > failed[0][0]]
    assert later
    between = [entry for entry in order.since(failed[0][0]) if entry[0] < later[0][0] and entry[2] == "POST" and entry[3] == "/v1/chat/completions"]
    assert between == []  # B saw no vision chat for c1, and A no reasoning chat for it.


def test_sc05_documents_3_the_next_case_runs_normally_and_empties_before_its_b_chat(refused_once):
    second = lines_of(refused_once["folder"])[1]
    assert second["status"] != "load_fail" and second["details"].get("failure") not in ("load_fail", "model_connection")
    empty_at_b_chats(refused_once["order"], ["A"])
    pages = [case.info.pages for case in refused_once["corpus"].cases(("admitted",), "all")]
    assert len(refused_once["order"].posts(0, "B")) == pages[1]  # Only the second case's pages were sent to B.


def test_sc05_documents_4_summary_and_report_count_one_load_fail_and_the_run_finished(refused_once):
    folder = refused_once["folder"]
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["candidates"]["M"]["failures"]["load_fail"] == 1
    assert "1 load_fail" in (folder / "report.md").read_text(encoding="utf-8") and run_json(folder)["finished_at"]


def faulted(sub, tmp_path, fault, repeat=1, config=None):
    """A documents run of `M` over c1 and c2 with `fault(s)` set before it; returns (folder, order, urls)."""
    with esf.servers(("A", "B")) as s:
        script_b(s)
        fault(s)
        folder = doc_run(sub, s, write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url)), repeat=repeat)
        return folder, s.order, (s.A.url, s.B.url)


def test_sc05_documents_v1_a_stopped_after_c1_makes_c2_load_fail_not_model_connection_and_nothing_is_sent_to_b_for_it(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        script_b(s)
        mark = {}

        def stop_a(message):
            if message.startswith("[1/2]"):
                mark["b"] = len(s.order.posts(0, "B"))
                s.A.stop()

        folder = doc_run(sub, s, write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url)), echo=stop_a)
        first, second = lines_of(folder)
        assert first["status"] != "load_fail" and second["status"] == "load_fail" and second["details"]["failure"] == "load_fail"
        assert "it did not answer" in second["details"]["error"] and s.A.url in second["details"]["error"]
        assert len(s.order.posts(0, "B")) == mark["b"]  # B saw no chat for c2.


def test_sc05_documents_v2_a_native_listing_that_answers_500_at_emptying_time_is_load_fail_and_b_saw_no_chat(sub, tmp_path):
    folder, order, (a_url, _) = faulted(sub, tmp_path, lambda s: s.A.fail(listing_status=500, once=False))
    assert [line["status"] for line in lines_of(folder)] == ["load_fail"] * 2
    assert all("its model listing failed (HTTP 500)" in line["details"]["error"] and a_url in line["details"]["error"] for line in lines_of(folder))
    assert order.posts(0, "B") == []


def test_sc05_documents_v3_an_unload_that_always_fails_makes_every_case_load_fail_and_the_summary_counts_cases_times_repeats(sub, tmp_path):
    folder, order, _ = faulted(sub, tmp_path, lambda s: s.A.fail(unload_status=500, once=False), repeat=2)
    assert [line["status"] for line in lines_of(folder)] == ["load_fail"] * 4
    assert order.posts(0, "B") == [] and run_json(folder)["finished_at"]
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["candidates"]["M"]["failures"]["load_fail"] == 4


def test_sc05_documents_v5_a_refused_unload_before_the_reasoning_chat_on_b_is_load_fail_after_the_vision_chat_on_a_ran(sub, tmp_path):
    with esf.servers(("A", "B")) as s:
        s.A.native["loaded"] = {EMBED}  # Nothing else is loaded, so the first unload is the emptying before the reasoning chat on B.
        s.A.fail(unload_status=500)
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(sub)})
        folder = doc_run(sub, s, write_config(tmp_path / "m.toml", s.A.url, reverse(s)))
        first, second = lines_of(folder)
        assert first["status"] == "load_fail" and first["details"]["failure"] == "load_fail" and second["status"] != "load_fail"
        failed = [entry for entry in s.order.since(0, "A") if entry[3] == "/api/v1/models/unload" and not s.order.ok(entry)][0]
        assert [entry for entry in s.order.posts(0, "A") if entry[0] < failed[0] and has_image(json.loads(entry[4]))]  # The vision chat on A ran (allowed).
        assert [entry for entry in s.order.posts(0, "B") if entry[0] < failed[0]] == []  # B saw no reasoning chat for the case.


@pytest.mark.parametrize("kind", ["closed", "no_native"])
def test_sc05_documents_v6_v7_and_sc24_empty_3_4_a_base_url_nothing_answers_or_without_the_native_api_is_load_fail_for_every_case(sub, tmp_path, kind):
    with esf.servers(("A2", "B", "N")) as s:
        script_b(s)
        base_url = s.closed if kind == "closed" else s.N.url
        folder = doc_run(sub, s, write_config(tmp_path / "m.toml", base_url, mixed(s.B.url, reasoning_url=s.A2.url)))  # Not refused by the guard (GR-4): the run folder exists.
        lines = lines_of(folder)
        assert [line["status"] for line in lines] == ["load_fail"] * 2 and run_json(folder)["finished_at"]
        assert all(base_url in line["details"]["error"] and line["details"]["failure"] == "load_fail" for line in lines)
        assert ("it did not answer" if kind == "closed" else "it has no load/unload API") in lines[0]["details"]["error"]
        assert s.order.posts(0, "B") == []


# --- SC-06 (documents half): thinking off per role ------------------------------------------------------------------------------------------------------------------------

CH8_KEYS = json.loads((base.DATA / "ch8.json").read_text(encoding="utf-8"))["attempts"]["documents_rescue"][0]["keys"]


def thinking_run(sub, tmp_path, name, **extra):
    """A documents run of one candidate on A over c1, with its attempts and the bodies of A's chats; returns (folder, attempts, bodies, config path)."""
    c1 = esf.sub_cases(sub)[0]
    with esf.servers(("A",)) as s:
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(sub, [c1])})
        attempts = []
        with model_client.recording(attempts.append):
            folder = run(sub, load_config(write_config(tmp_path / f"{name}.toml", s.A.url, {"name": name, "vision": VISION, "reasoning": REASONER, **extra})),
                         split="all", case_ids=[c1], network_guard=False, echo=silent)
        return folder, attempts, [entry[4] for entry in s.order.posts(0, "A")]


@pytest.fixture(scope="module")
def thinking(syn, tmp_path_factory):
    work = tmp_path_factory.mktemp("sl07-thinking")
    corpus = esf.make_sub(syn.root, work / "sub")
    off = thinking_run(corpus, work, "R", reasoning_thinking=False)
    plain = thinking_run(corpus, work, "U")
    on = thinking_run(corpus, work, "T", vision_thinking=True)
    return {"off": off, "plain": plain, "on": on, "corpus": corpus}


def vision_bodies(raw):
    return [body for body in raw if has_image(json.loads(body))]


def test_sc06_documents_4_reasoning_thinking_false_sends_the_key_on_reasoning_requests_only_and_unset_bodies_are_todays(thinking):
    _, _, raw = thinking["off"]
    _, _, plain = thinking["plain"]
    reasoning = [body for body in raw if not has_image(json.loads(body))]
    assert reasoning and all(json.loads(body)["chat_template_kwargs"] == OFF for body in reasoning)
    assert vision_bodies(raw) == vision_bodies(plain) and not any(b"chat_template_kwargs" in body for body in vision_bodies(raw))  # Vision unset: today's bytes.
    # The key follows today's keys: dropping it gives, byte for byte, the body the same request has with the setting unset.
    unset = [body for body in plain if not has_image(json.loads(body))]
    assert [body.replace(b', "chat_template_kwargs": {"enable_thinking": false}', b"") for body in reasoning] == unset
    assert not any(b"chat_template_kwargs" in body for body in plain)


def test_sc06_documents_4_vision_thinking_true_sends_the_key_with_true_on_vision_requests_on_lm_studio_too(thinking):
    _, _, raw = thinking["on"]
    vision = vision_bodies(raw)
    assert vision and all(json.loads(body)["chat_template_kwargs"] == {"enable_thinking": True} for body in vision)
    assert not any(b"chat_template_kwargs" in body for body in raw if not has_image(json.loads(body)))


def test_sc06_documents_6_the_setting_is_recorded_in_run_json_the_stage_index_the_attempts_and_the_captured_request_but_not_in_result_lines(thinking):
    folder, attempts, _ = thinking["off"]
    [entry] = run_json(folder)["candidates"]
    roles_of(entry, vision=(entry["roles"]["vision"]["url"], "lmstudio", None), reasoning=(entry["roles"]["reasoning"]["url"], "lmstudio", False))
    [index] = [json.loads(path.read_text(encoding="utf-8")) for path in (folder / "stages").rglob("stages.json")]
    assert index["sampling"] == {"temperature": 0.1, "seed": None, "schema_enforced": True, "thinking": {"vision": None, "reasoning": False}}
    for attempt in attempts:
        if attempt["task"] == "transcription":
            assert sorted(attempt["params"]) == CH8_KEYS  # A role without the setting has exactly CH-8's key set.
        else:
            assert attempt["params"]["chat_template_kwargs"] == OFF and sorted(attempt["params"]) == sorted([*CH8_KEYS, "chat_template_kwargs"])
    captured = sorted((folder / "stages").rglob("reasoning/attempt-*.request.json"))
    assert captured and all(json.loads(path.read_text(encoding="utf-8"))["chat_template_kwargs"] == OFF for path in captured)
    plain_folder, plain_attempts, _ = thinking["plain"]
    assert [sorted(attempt["params"]) for attempt in plain_attempts] == [CH8_KEYS] * len(plain_attempts)
    [plain_entry] = run_json(plain_folder)["candidates"]
    roles_of(plain_entry, vision=(plain_entry["roles"]["vision"]["url"], "lmstudio", None), reasoning=(plain_entry["roles"]["reasoning"]["url"], "lmstudio", None))
    [plain_index] = [json.loads(path.read_text(encoding="utf-8")) for path in (plain_folder / "stages").rglob("stages.json")]
    assert "thinking" not in plain_index["sampling"]  # Byte-identical to an index of today's.
    for found in (folder, plain_folder):
        text = (found / "results.jsonl").read_text(encoding="utf-8")
        assert "thinking" not in text and "chat_template_kwargs" not in text
    assert [sorted(line) for line in lines_of(folder)] == [sorted(line) for line in lines_of(plain_folder)]
    assert [sorted(line["details"]) for line in lines_of(folder)] == [sorted(line["details"]) for line in lines_of(plain_folder)]


# --- SC-07: temperature per candidate -----------------------------------------------------------------------------------------------------------------------------------

def temperature_config(path, url, **p0):
    return write_config(path, url, {"name": "P0", "vision": VISION, "reasoning": REASONER, "temperature": 0, **p0}, {"name": "L", "vision": VISION, "reasoning": REASONER},
                        sampling="temperature = 0.1")


@pytest.fixture(scope="module")
def temperatures(syn, tmp_path_factory):
    """SC-07.1 – .3: candidates P0 (`temperature = 0`) and L over c1 with `[sampling] temperature = 0.1`; what each sent, split at the run's per-case lines."""
    work = tmp_path_factory.mktemp("sl07-temperature")
    corpus = esf.make_sub(syn.root, work / "sub")
    c1 = esf.sub_cases(corpus)[0]
    with esf.servers(("A",)) as s:
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(corpus, [c1]) * 2})
        marks, counts, attempts = [0], [0], []

        def note(message):
            if message.startswith("["):  # A case's line; the closing "Stages captured" line is none.
                marks.append(s.order.mark())
                counts.append(len(attempts))

        with model_client.recording(attempts.append):
            folder = run(corpus, load_config(temperature_config(work / "m.toml", s.A.url)), split="all", case_ids=[c1], network_guard=False, echo=note)
        bodies = [[json.loads(entry[4]) for entry in s.order.posts(low, "A") if entry[0] <= high] for low, high in zip(marks, marks[1:])]
        yield {"folder": folder, "bodies": bodies, "attempts": [attempts[low:high] for low, high in zip(counts, counts[1:])], "work": work, "url": s.A.url, "corpus": corpus}


def test_sc07_1_every_request_of_p0_carries_temperature_0_and_every_request_of_l_carries_the_runs_0_1(temperatures):
    p0, l_bodies = temperatures["bodies"]
    assert any(has_image(body) for body in p0) and any(not has_image(body) for body in p0) and any(has_image(body) for body in l_bodies)  # Vision and reasoning, both.
    assert all(body["temperature"] == 0 for body in p0) and all(body["temperature"] == 0.1 for body in l_bodies)


def test_sc07_2_run_json_keeps_the_run_wide_sampling_and_gives_each_candidate_its_effective_one(temperatures):
    manifest = run_json(temperatures["folder"])
    assert manifest["sampling"] == {"temperature": 0.1, "seed": None, "schema_enforced": True}
    p0, l_entry = manifest["candidates"]
    assert p0["sampling"] == {**manifest["sampling"], "temperature": 0} and l_entry["sampling"] == manifest["sampling"]
    assert p0["temperature"] == 0 and "temperature" not in l_entry  # The candidate's own key, under its name.


def test_sc07_3_result_lines_have_no_sampling_field_and_p0s_and_ls_have_equal_key_sets_and_todays_top_level_keys(temperatures):
    ch2 = json.loads((base.DATA / "ch2.json").read_text(encoding="utf-8"))["documents"]
    p0, l_line = lines_of(temperatures["folder"])
    assert sorted(p0) == sorted(l_line) == ch2["result_keys"][0]["keys"] and sorted(p0["details"]) == sorted(l_line["details"])
    assert not ({"temperature", "sampling", "thinking"} & (set(p0) | set(p0["details"])))


def test_sc07_3_the_stage_index_and_every_recorded_attempts_params_agree_with_the_requests(temperatures):
    indexes = {json.loads(path.read_text(encoding="utf-8"))["variant"]: json.loads(path.read_text(encoding="utf-8")) for path in (temperatures["folder"] / "stages").rglob("stages.json")}
    assert indexes["P0"]["sampling"]["temperature"] == 0 and indexes["L"]["sampling"]["temperature"] == 0.1 and "thinking" not in indexes["P0"]["sampling"]
    p0, l_attempts = temperatures["attempts"]
    assert p0 and l_attempts
    assert all(attempt["params"]["temperature"] == 0 and sorted(attempt["params"]) == CH8_KEYS for attempt in p0)
    assert all(attempt["params"]["temperature"] == 0.1 and sorted(attempt["params"]) == CH8_KEYS for attempt in l_attempts)


def test_sc07_4_the_dry_run_shows_p0s_temperature_and_nothing_for_l(temperatures):
    with esf.servers(("A",)) as s:
        said = sc24_guard_dry(temperatures["corpus"], temperature_config(temperatures["work"] / "dry.toml", s.A.url))
    assert any(line.startswith("  P0: ") and "temperature 0" in line for line in said)
    assert not [line for line in said if line.startswith("  L: ") and "temperature" in line] and not [line for line in said if line.startswith("  L: ") and ";" in line]


def test_sc07_6_a_temperature_of_2_is_sent_as_2(syn, tmp_path):
    corpus = esf.make_sub(syn.root, tmp_path / "sub")
    c1 = esf.sub_cases(corpus)[0]
    with esf.servers(("A",)) as s:
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(corpus, [c1])})
        run(corpus, load_config(write_config(tmp_path / "m.toml", s.A.url, {"name": "Hot", "vision": VISION, "reasoning": REASONER, "temperature": 2})), split="all", case_ids=[c1],
            network_guard=False, echo=silent)
        sent = chats(s.order, "A")
        assert sent and all(body["temperature"] == 2 for body in sent)


# --- SC-24.1 – .4 are above (two_lmstudio, closed or plain `base_url`). `sc24_empty` names the emptying of every LM Studio server of the run. ------------------------------

def test_sc24_empty_the_run_wide_lm_studio_set_has_base_url_first_then_each_role_url_each_once(sub):
    with esf.servers(("A", "A2", "B")) as s:
        candidate = load_config(write_config(Path(sub.root).parent / "x.toml", s.A.url, mixed(s.B.url, reasoning_url=s.A2.url)))["candidates"]
        assert eval_servers.lmstudio_servers({"base_url": s.A.url}, candidate) == [s.A.url, s.A2.url]
        assert eval_servers.openai_servers(candidate) == [s.B.url]


# ======================================================================================================================================================================
# SL-08: the task suite and the reasoning replay
# ======================================================================================================================================================================

DESCRIBE_CASE = TASKS["describe"].cases()[0]
JUDGE_MODEL = "synthetic-judge"
JUDGE_REPLY = {"score": 4, "reason": "Specific.", "cited_span": "Groceries"}
VISION_TASKS = ["transcription", "receipt_layout"]


def describe_reply():
    """A valid `describe` answer for the first case, so its line is `ok` and the judge has an answer to score."""
    return {"description": "Groceries", "category": "groceries", "recurrence": None, "item_categories": ["groceries"] * len(DESCRIBE_CASE["input"]["items"])}


def task_run(path, tasks, out, **options):
    """`run_tasks` of the config at `path`, one case of each task, without the process-wide network guard (see the module doc)."""
    options.setdefault("case_limit", 1)
    return run_tasks(load_config(path), tasks, out=out, network_guard=False, echo=options.pop("echo", silent), **options)


def task_lines(folder):
    return lines_of(folder)


def refused_tasks(path, tasks, out, error=GuardError, match=None, **options):
    """A task run of the config at `path` is refused: the exception, and the output folder is never made."""
    with pytest.raises(error, match=match) as caught:
        task_run(path, tasks, out, **options)
    assert not Path(out).exists()
    return str(caught.value)


def judge_chats(order, label="A", after=0):
    return [body for body in chats(order, label, after) if body["model"] == JUDGE_MODEL]


# --- SC-01 (task half): today's config runs as it did ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def todays_tasks(tmp_path_factory):
    work = tmp_path_factory.mktemp("sl08-today")
    with esf.servers(("A",)) as s:
        config = load_config(esf.config_today(work / "models.toml", s.A.url))
        base.script(s.A, by_schema={"document_transcription": base.task_replies()})
        capture = base.Capture(s.order)
        with capture.around("tasks_v7_lines"):
            folder = run_tasks(config, VISION_TASKS, out=work / "tasks-out", network_guard=False, echo=silent, case_limit=1)
        return {"url": s.A.url, "folder": folder, "found": base.folder_capture(folder), "bodies": capture.bodies["tasks_v7_lines"]}


# What a vision-only task run of today's config asks LM Studio's management API, case_limit 1, as the commit before the feature (112cbbf) sent it (code review round 1, R-5; validation
# F-1): `load_models` loads the candidate's vision model and then its reasoning model, a task that never calls the reasoning model included, and the first chat reloads the vision one.
LIST, UNLOAD_MODEL, LOAD_MODEL = ("GET", "/api/v1/models"), ("POST", "/api/v1/models/unload"), ("POST", "/api/v1/models/load")
TODAYS_TASK_MANAGEMENT = [LIST, LIST, UNLOAD_MODEL, LOAD_MODEL, LIST, UNLOAD_MODEL, LOAD_MODEL, LIST, UNLOAD_MODEL, LOAD_MODEL]


@pytest.mark.parametrize("task", VISION_TASKS)
def test_sl12_r5_a_vision_only_task_run_of_todays_config_loads_both_models_as_before_the_feature(task, tmp_path):
    with esf.servers(("A",)) as s:
        config = load_config(esf.config_today(tmp_path / "models.toml", s.A.url))
        base.script(s.A, by_schema={"document_transcription": base.task_replies()})
        run_tasks(config, [task], out=tmp_path / "out", network_guard=False, echo=silent, case_limit=1)
        management = [entry for entry in s.order.method_paths() if entry[1].startswith("/api/v1/")]
    assert management == TODAYS_TASK_MANAGEMENT


def test_sc01_tasks_2_run_json_of_todays_config_equals_ch2_but_for_roles_and_sampling_in_each_candidate(todays_tasks):
    ch2 = json.loads((base.DATA / "ch2.json").read_text(encoding="utf-8"))["tasks"]
    found = todays_tasks["found"]
    added = {"roles", "sampling"}
    for candidate in found["run"]["candidates"]:
        assert added <= set(candidate)
    assert found["run"]["candidates"][0]["sampling"] == found["run"]["sampling"]
    roles_of(found["run"]["candidates"][0], vision=("http://127.0.0.1:PORT/v1", "lmstudio", None), reasoning=("http://127.0.0.1:PORT/v1", "lmstudio", None))
    without = {**found["run"], "candidates": [{key: value for key, value in candidate.items() if key not in added} for candidate in found["run"]["candidates"]]}
    assert without == ch2["run"]
    assert found["files"] == ch2["files"] and found["report"] == ch2["report"]
    raw = run_json(todays_tasks["folder"])
    assert re.fullmatch(r"[0-9a-f]{64}", raw["candidates"][0]["identity"]["vision"]["fingerprint"]) and set(raw["candidates"][0]["identity"]) == {"vision"}
    assert raw["candidates"][0]["roles"]["vision"]["url"] == todays_tasks["url"] == raw["base_url"]


def test_sc01_tasks_3_result_lines_of_todays_config_equal_ch2_and_have_no_new_key(todays_tasks):
    ch2 = json.loads((base.DATA / "ch2.json").read_text(encoding="utf-8"))["tasks"]
    found = todays_tasks["found"]
    assert found["results"] == ch2["results"] and found["result_keys"] == ch2["result_keys"]
    new = {"provider", "url", "thinking", "chat_template_kwargs", "temperature", "sampling", "roles"}
    assert all(not (new & set(item["keys"] + (item["details"] or []))) for item in found["result_keys"])


def test_sc01_tasks_4_request_bytes_of_todays_config_equal_ch4_and_carry_no_chat_template_kwargs(todays_tasks):
    ch4 = json.loads((base.DATA / "ch4.json").read_text(encoding="utf-8"))["requests"]["tasks_v7_lines"]

    def same(items):
        return [{**item, "body": IMAGE_HASH.sub("sha256:<image>", item["body"])} for item in items]

    assert todays_tasks["bodies"] and same(todays_tasks["bodies"]) == same(ch4)
    assert all("chat_template_kwargs" not in item["body"] for item in todays_tasks["bodies"])
    assert all('"temperature": 0.1' in item["body"] for item in todays_tasks["bodies"])


# --- SC-03 (task half): each role server and each called decision URL passes the guard before anything starts ---------------------------------------------------------------

def decider(url_b, decision_url, **extra):
    """A candidate with vision on B `openai` (v7-lines) and an `lmstudio` decision model on `decision_url`."""
    return {"name": "D", "vision": "paddle-ocr-vl", "vision_url": url_b, "vision_provider": "openai", "decision": REASONER, "decision_provider": "lmstudio",
            "decision_url": decision_url, **extra}


def test_sc03_tasks_6_a_vision_url_on_the_relays_port_and_a_model_unlisted_on_its_own_server_are_refused_with_no_output_folder_and_no_post(tmp_path):
    with esf.servers(("A", "B")) as s:
        relay = f"http://127.0.0.1:{RELAY_PORT}/v1"
        message = refused_tasks(write_config(tmp_path / "relay.toml", s.A.url, mixed(relay, vision_provider="lmstudio")), ["transcription"], tmp_path / "out1", match="relay")
        assert f"vision server {relay}" in message
        s.B.state["models"] = []
        message = refused_tasks(write_config(tmp_path / "unlisted.toml", s.A.url, mixed(s.B.url)), ["transcription"], tmp_path / "out2", error=ValueError,
                                match="does not list this model ID")
        assert f"vision server {s.B.url}: paddle-ocr-vl" in message
        silent_servers(s)


def test_sc03_tasks_6_the_cli_refuses_the_same_config_with_a_nonzero_exit_and_no_output_folder(tmp_path, capsys, monkeypatch):
    # `main` installs the process-wide network guard, an audit hook that cannot be removed and would refuse every later test's name lookup.
    monkeypatch.setattr(task_runner, "install_network_guard", lambda *args, **kwargs: None)
    with esf.servers(("A", "B")) as s:
        relay = f"http://127.0.0.1:{RELAY_PORT}/v1"
        path = write_config(tmp_path / "m.toml", s.A.url, mixed(relay, vision_provider="lmstudio"))
        assert task_runner.main(["--config", str(path), "--tasks", "transcription", "--out", str(tmp_path / "out")]) == 1
        assert f"vision server {relay}" in capsys.readouterr().err and not (tmp_path / "out").exists()
        silent_servers(s)


@pytest.mark.parametrize("reasoning, error, label, match", [("home-manager/reasoning", GuardError, "[server] base_url", "not a model ID"),
                                                          ("unlisted-reasoner", ValueError, "reasoning", "does not list this model ID")])
def test_sl13_r8_a_transcription_only_run_refuses_an_unused_reasoning_model_on_base_url_that_is_an_alias_or_unlisted_before_any_folder_or_post(reasoning, error, label, match, tmp_path):
    """Code review round 2, R-8 (FR-02, SC-03): a role no chosen task uses is still loaded when it is on `[server] base_url`, so the guard and the listing check cover it as well.
    Before the fix it was blanked for the check and restored for `load_models`, which sent a load request for the alias, or an unlisted model, with a run folder already made."""
    with esf.servers(("A",)) as s:
        config = write_config(tmp_path / "m.toml", s.A.url, {"name": "T", "vision": VISION, "reasoning": reasoning})
        message = refused_tasks(config, ["transcription"], tmp_path / "out", error=error, match=match)
        assert message.startswith(f"{label} server {s.A.url}:") and reasoning in message  # The guard names `[server] base_url`, the listing check names the role.
        silent_servers(s)


def test_sl13_r8_an_unused_reasoning_role_on_its_own_server_is_still_never_contacted_nor_checked(tmp_path):
    """The same run with the reasoning model (an alias, and on a second server) not on `[server] base_url`: no task calls it, so nothing is checked or sent there."""
    with esf.servers(("A", "B")) as s:
        config = write_config(tmp_path / "m.toml", s.A.url, {"name": "T", "vision": VISION, "reasoning": "home-manager/reasoning", "reasoning_url": s.B.url,
                                                              "reasoning_provider": "openai"})
        base.script(s.A, by_schema={"document_transcription": base.task_replies()})
        folder = task_run(config, ["transcription"], tmp_path / "out")
        assert folder.is_dir() and s.order.since(0, "B") == []


def test_sc03_tasks_4_a_decision_url_on_the_relays_port_is_refused_beside_valid_role_servers_only_when_the_run_calls_decisions(tmp_path):
    with esf.servers(("A", "B", "A3")) as s:
        relay = f"http://127.0.0.1:{RELAY_PORT}/v1"
        path = write_config(tmp_path / "m.toml", s.A.url, decider(s.B.url, relay))
        message = refused_tasks(path, ["transcription", "decisions"], tmp_path / "out", match="relay")
        assert f"decision server {relay}" in message
        silent_servers(s)
        assert [entry for entry in s.order.since(0) if entry[2] == "GET" and entry[1] in ("A", "B")]  # The role servers were checked together with it.
        # A decision model the run does not call is not checked: the same config running only the vision task is not refused.
        s.B.state["outputs"] = []
        base.script(s.B, by_schema={"document_transcription": base.task_replies()[:1]})
        folder = task_run(path, ["transcription"], tmp_path / "ok")
        assert folder.is_dir() and not [entry for entry in s.order.since(0) if entry[1] == "A3"]


def test_sc03_tasks_5_a_role_server_whose_native_listing_carries_the_relays_marker_is_refused_by_the_probe(tmp_path):
    with esf.servers(("A", "B")) as s, RelayMarked("paddle-ocr-vl") as relay:
        message = refused_tasks(write_config(tmp_path / "m.toml", s.A.url, mixed(relay.url)), ["transcription"], tmp_path / "out", match="GPU relay")
        assert f"vision server {relay.url}" in message and not [seen for seen in relay.paths if seen.startswith("POST")]
        silent_servers(s)


# --- SC-04-V1: a mixed candidate in the task suite, with the judge --------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def task_mixed(tmp_path_factory):
    """One task run of `M` (vision on B `openai` in spotting, reasoning on A) of `transcription,receipt_layout,describe`, 1 case each, judged by `synthetic-judge` on A."""
    work = tmp_path_factory.mktemp("sl08-mixed")
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        script_b(s)
        base.script(s.A, outputs=[describe_reply()], by_schema={"judge_verdict": [JUDGE_REPLY]})
        path = write_config(work / "m.toml", s.A.url, mixed(s.B.url), sampling="temperature = 0.1")
        attempts, said = [], []
        with model_client.recording(attempts.append):
            folder = task_run(path, VISION_TASKS + ["describe"], work / "out", judge=JUDGE_MODEL, echo=said.append)
        yield {"folder": folder, "attempts": attempts, "a": chats(s.order, "A"), "b": chats(s.order, "B"), "order": s.order, "urls": (s.A.url, s.B.url), "said": said}


def test_sc04_tasks_1_the_run_finishes_with_a_line_per_task_that_is_neither_load_fail_nor_a_lost_connection_and_describe_is_ok(task_mixed):
    lines = task_lines(task_mixed["folder"])
    assert [line["task"] for line in lines] == [*VISION_TASKS, "describe"]
    assert all(line["status"] != "load_fail" and line["failure"] not in ("load_fail", "model_connection") for line in lines)
    assert [line["status"] for line in lines if line["task"] == "describe"] == ["ok"] and run_json(task_mixed["folder"])["finished_at"]
    assert all(line["reading_format"] == "spotting" and line["prompt_version"] == READING_FORMATS["spotting"] for line in lines if line["task"] in VISION_TASKS)


def test_sc04_tasks_2_every_image_request_is_a_spotting_request_on_b_and_every_other_chat_but_the_judges_is_on_a_with_the_attempt_counts(task_mixed):
    b, a = task_mixed["b"], task_mixed["a"]
    assert b and all(has_image(body) for body in b) and not any(has_image(body) for body in a)
    for body in b:
        assert body["model"] == "paddle-ocr-vl" and "response_format" not in body and [message["role"] for message in body["messages"]] == ["user"]
        assert [part.get("text") for part in body["messages"][0]["content"] if part["type"] == "text"] == ["Spotting:"]
    vision = [attempt for attempt in task_mixed["attempts"] if attempt["task"] in VISION_TASKS]
    reasoning = [attempt for attempt in task_mixed["attempts"] if attempt["task"] == "describe"]  # The judge's attempt is `unattributed`: not among them.
    assert len(b) == len(vision) and reasoning
    assert [body["model"] for body in a if body["model"] != JUDGE_MODEL] == [REASONER] * len(reasoning)  # describe's chats count as reasoning attempts; the judge's do not.


def test_sc04_tasks_3_a_holds_no_generative_model_at_any_b_chat_and_keeps_the_embedding_model(task_mixed):
    empty_at_b_chats(task_mixed["order"], ["A"])


def test_sc04_tasks_4_b_received_only_chats_and_plain_listings_and_a_still_gets_its_own_api_v0_lookups(task_mixed):
    order = task_mixed["order"]
    on_b = order.method_paths(0, "B")
    assert on_b and set(on_b) <= B_ALLOWED and not [path for _, path in on_b if path.startswith("/api/v0") or path.endswith(("/load", "/unload"))]
    assert [entry for entry in order.since(0, "B") if entry[2] == "GET" and entry[3] == "/v1/models"]  # The run's own identity step asked B for its listing, and nothing more.
    assert [entry for entry in order.since(0, "A") if entry[3] == f"/api/v0/models/{REASONER}"]  # The skip is per server: A still gets its own.


def test_sc04_tasks_5_run_json_gives_the_mixed_candidate_its_role_servers_sampling_and_per_role_identity(task_mixed):
    a_url, b_url = task_mixed["urls"]
    manifest = run_json(task_mixed["folder"])
    [entry] = manifest["candidates"]
    roles_of(entry, vision=(b_url, "openai", None), reasoning=(a_url, "lmstudio", None))
    assert entry["sampling"] == manifest["sampling"] == {"temperature": 0.1, "seed": None, "schema_enforced": True} and manifest["base_url"] == a_url
    assert entry["reading_format"] == "spotting" and entry["vision_url"] == b_url and entry["vision_provider"] == "openai"
    vision, reasoning = entry["identity"]["vision"], entry["identity"]["reasoning"]
    assert vision["model"] == "paddle-ocr-vl" and re.fullmatch(r"[0-9a-f]{64}", vision["fingerprint"]) and (vision["quantization"], vision["architecture"], vision["context_length"]) == ("unknown",) * 3
    assert vision["reported"]["owned_by"] == "llamacpp" and vision["reported"]["meta"] == esf.B_META
    assert reasoning["model"] == REASONER and (reasoning["quantization"], reasoning["architecture"], reasoning["context_length"]) == ("Q4_K_M", "synthetic-arch", 8192)
    assert "reported" not in reasoning


def test_sc04_judge_tasks_8_the_judge_chats_are_on_a_never_on_b_and_carry_the_run_wide_temperature(task_mixed):
    judged = judge_chats(task_mixed["order"])
    assert judged  # At least one, asserted first, so an empty set can't pass the checks below.
    lines = [json.loads(text) for text in (task_mixed["folder"] / "judge" / f"{JUDGE_MODEL}.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(line["task"], line["candidate"], isinstance(line["score"], int)) for line in lines] == [("describe", "M", True)]
    assert judge_chats(task_mixed["order"], "B") == [] and all(body["model"] == "paddle-ocr-vl" for body in task_mixed["b"])
    assert all(body["temperature"] == 0.1 for body in judged)
    assert any(line.startswith("[judge 1/1]") for line in task_mixed["said"])


# --- SC-07.5: the judge keeps the run-wide temperature, whatever the candidates' --------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def judged_temperatures(tmp_path_factory):
    """`P0` (`temperature = 0`) and `L` of `transcription,describe`, 1 case each, `[sampling] temperature = 0.1`, judged by `synthetic-judge` on A."""
    work = tmp_path_factory.mktemp("sl08-judged")
    with esf.servers(("A",)) as s:
        reply = base.task_replies()[0]
        base.script(s.A, outputs=[describe_reply(), describe_reply()], by_schema={"document_transcription": [reply, reply], "judge_verdict": [JUDGE_REPLY, JUDGE_REPLY]})
        marks, attempts = [0], []

        def note(message):
            if message.startswith("[") and not message.startswith("[judge"):
                marks.append(s.order.mark())

        with model_client.recording(attempts.append):
            folder = task_run(temperature_config(work / "m.toml", s.A.url), ["transcription", "describe"], work / "out", judge=JUDGE_MODEL, echo=note)
        bodies = [[json.loads(entry[4]) for entry in s.order.posts(low, "A") if entry[0] <= high] for low, high in zip(marks, marks[1:])]
        rest = [json.loads(entry[4]) for entry in s.order.posts(marks[-1], "A")]
        yield {"folder": folder, "bodies": bodies, "judge": rest, "attempts": attempts, "order": s.order}


def test_sc07_judge_tasks_5_the_judge_chats_carry_the_run_wide_temperature_and_each_candidates_task_requests_their_own(judged_temperatures):
    judged = judge_chats(judged_temperatures["order"])
    assert judged  # Asserted first.
    lines = [json.loads(text) for text in (judged_temperatures["folder"] / "judge" / f"{JUDGE_MODEL}.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(line["candidate"], line["task"]) for line in lines] == [("P0", "describe"), ("L", "describe")] and all(isinstance(line["score"], (int, float)) for line in lines)
    assert [line["status"] for line in task_lines(judged_temperatures["folder"]) if line["task"] == "describe"] == ["ok", "ok"]
    assert all(body["temperature"] == 0.1 for body in judged) and all(body["model"] == JUDGE_MODEL for body in judged_temperatures["judge"])
    p0_transcription, p0_describe, l_transcription, l_describe = judged_temperatures["bodies"]
    assert any(has_image(body) for body in p0_transcription) and p0_describe and any(has_image(body) for body in l_transcription) and l_describe
    assert all(body["temperature"] == 0 for body in p0_transcription + p0_describe)  # `describe` included.
    assert all(body["temperature"] == 0.1 for body in l_transcription + l_describe)


def test_sc07_judge_tasks_the_run_json_and_the_attempts_agree_with_the_requests(judged_temperatures):
    manifest = run_json(judged_temperatures["folder"])
    p0, l_entry = manifest["candidates"]
    assert manifest["sampling"]["temperature"] == 0.1 and p0["sampling"] == {**manifest["sampling"], "temperature": 0} and l_entry["sampling"] == manifest["sampling"]
    tasks = [attempt for attempt in judged_temperatures["attempts"] if attempt["task"] in ("transcription", "describe")]
    assert [attempt["params"]["temperature"] for attempt in tasks] == [0, 0, 0.1, 0.1]
    assert [attempt["params"]["temperature"] for attempt in judged_temperatures["attempts"] if attempt["task"] == "unattributed"] == [0.1, 0.1]  # The judge's.


# --- SC-05-V4: LM Studio can't be emptied, in the task suite ------------------------------------------------------------------------------------------------------------------

def test_sc05_tasks_v4_an_unload_that_always_fails_makes_every_vision_task_line_load_fail_naming_a_and_b_saw_no_chat(tmp_path):
    with esf.servers(("A", "B")) as s:
        script_b(s)
        s.A.fail(unload_status=500, once=False)
        folder = task_run(write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url)), ["transcription"], tmp_path / "out", case_limit=2, repeat=2)
        lines = task_lines(folder)
        assert len(lines) == 4 and all(line["status"] == "load_fail" and line["failure"] == "load_fail" for line in lines)
        for line in lines:
            assert 0 < len(line["error"]) <= 300 and s.A.url in line["error"] and "EEE" not in line["error"] and line["case_id"] not in line["error"]
            assert line["output"] is None and line["grades"] == {"passed": False, "score": 0.0, "checks": {}} and line["latency_s"] == 0.0
        assert s.order.posts(0, "B") == [] and run_json(folder)["finished_at"]
        report = (folder / "report.md").read_text(encoding="utf-8")
        assert "load_fail" in report


def test_sc05_tasks_1_a_refused_unload_makes_one_case_load_fail_and_the_next_cases_run_normally(tmp_path):
    with esf.servers(("A", "B")) as s:
        script_b(s)
        s.A.fail(unload_status=500)
        folder = task_run(write_config(tmp_path / "m.toml", s.A.url, mixed(s.B.url)), ["transcription"], tmp_path / "out", case_limit=2)
        first, second = task_lines(folder)
        assert first["status"] == "load_fail" and second["status"] != "load_fail" and second["failure"] not in ("load_fail", "model_connection")
        assert len(s.order.posts(0, "B")) >= 1 and run_json(folder)["finished_at"]
        empty_at_b_chats(s.order, ["A"])


@pytest.mark.parametrize("kind", ["closed", "no_native"])
def test_sc05_tasks_a_base_url_nothing_answers_or_without_the_native_api_is_load_fail_for_every_vision_task_case(tmp_path, kind):
    with esf.servers(("A2", "B", "N")) as s:
        script_b(s)
        base_url = s.closed if kind == "closed" else s.N.url
        folder = task_run(write_config(tmp_path / "m.toml", base_url, mixed(s.B.url, reasoning_url=s.A2.url)), ["transcription"], tmp_path / "out", case_limit=2)
        lines = task_lines(folder)
        assert [line["status"] for line in lines] == ["load_fail"] * 2 and run_json(folder)["finished_at"]
        assert all(base_url in line["error"] for line in lines) and s.order.posts(0, "B") == []


# --- SC-06 (task half): thinking off per role ----------------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def task_thinking(tmp_path_factory):
    """`T` (vision on B `openai`, `vision_thinking = false`) and `U` (the same, no keys) over `transcription`, 1 case; then `V` (vision on A, `vision_thinking = true`) and `R`
    (`reasoning_thinking = false`, `describe`)."""
    work = tmp_path_factory.mktemp("sl08-thinking")
    out = {}
    with esf.servers(("A", "B")) as s:
        reply = base.task_replies()[0]
        base.script(s.B, by_schema={"document_transcription": [reply, reply]})
        marks, attempts = [0], []

        def note(message):
            if message.startswith("["):
                marks.append(s.order.mark())

        def one(name, **extra):
            return {"name": name, "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reasoning": REASONER, **extra}

        with model_client.recording(attempts.append):
            out["folder"] = task_run(write_config(work / "m.toml", s.A.url, one("T", vision_thinking=False), one("U"), sampling="temperature = 0.1"), ["transcription"], work / "out",
                                     echo=note)
        out["bodies"] = [[entry[4] for entry in s.order.posts(low, "B") if entry[0] <= high] for low, high in zip(marks, marks[1:])]
        out["attempts"] = attempts
        # The same setting sent to LM Studio, and the reasoning setting.
        base.script(s.A, by_schema={"document_transcription": [reply]}, outputs=[describe_reply()])
        mark = s.order.mark()
        v_folder = task_run(write_config(work / "v.toml", s.A.url, {"name": "V", "vision": VISION, "reasoning": REASONER, "vision_thinking": True}), ["transcription"], work / "out-v")
        out["on"] = [entry[4] for entry in s.order.posts(mark, "A")]
        mark = s.order.mark()
        r_folder = task_run(write_config(work / "r.toml", s.A.url, {"name": "R", "vision": VISION, "reasoning": REASONER, "reasoning_thinking": False}), ["describe"], work / "out-r")
        out["off"] = [entry[4] for entry in s.order.posts(mark, "A")]
        out.update(v=v_folder, r=r_folder)
        yield out


def test_sc06_tasks_1_every_vision_request_of_t_is_u_s_request_plus_exactly_the_chat_template_kwargs_key_and_u_s_carries_none(task_thinking):
    t, u = task_thinking["bodies"]
    assert t and len(t) == len(u)
    assert all(json.loads(body)["chat_template_kwargs"] == OFF for body in t) and not any(b"chat_template_kwargs" in body for body in u)
    assert [{key: value for key, value in json.loads(body).items() if key != "chat_template_kwargs"} for body in t] == [json.loads(body) for body in u]
    assert [body.replace(b', "chat_template_kwargs": {"enable_thinking": false}', b"") for body in t] == u  # The key follows today's keys, byte for byte.


def test_sc06_tasks_3_u_s_request_equals_ch4s_transcription_request_but_for_the_model(task_thinking):
    ch4 = json.loads((base.DATA / "ch4.json").read_text(encoding="utf-8"))["requests"]["tasks_v7_lines"]
    [wanted] = [json.loads(IMAGE_HASH.sub("sha256:<image>", item["body"])) for item in ch4[:1]]
    [sent] = [json.loads(IMAGE_HASH.sub("sha256:<image>", esf.mask(esf.hash_images(body)))) for body in task_thinking["bodies"][1]]
    assert {**sent, "model": wanted["model"]} == wanted


def test_sc06_tasks_4_5_the_key_goes_on_the_roles_that_set_it_on_lm_studio_too_and_only_there(task_thinking):
    on, off = task_thinking["on"], task_thinking["off"]
    vision = [body for body in on if has_image(json.loads(body))]
    assert vision and all(json.loads(body)["chat_template_kwargs"] == {"enable_thinking": True} for body in vision)
    reasoning = [body for body in off if not has_image(json.loads(body))]
    assert reasoning and all(json.loads(body)["chat_template_kwargs"] == OFF for body in reasoning)
    assert not any(b"chat_template_kwargs" in body for body in off if has_image(json.loads(body)))


def test_sc06_tasks_6_the_setting_is_recorded_in_run_json_and_the_attempts_but_not_in_result_lines(task_thinking):
    t_entry, u_entry = run_json(task_thinking["folder"])["candidates"]
    t_url, u_url = t_entry["roles"]["vision"]["url"], u_entry["roles"]["vision"]["url"]
    roles_of(t_entry, vision=(t_url, "openai", False), reasoning=(t_entry["roles"]["reasoning"]["url"], "lmstudio", None))
    roles_of(u_entry, vision=(u_url, "openai", None), reasoning=(u_entry["roles"]["reasoning"]["url"], "lmstudio", None))
    first, second = task_thinking["attempts"][:2]
    assert first["params"]["chat_template_kwargs"] == OFF and sorted(first["params"]) == sorted([*CH8_KEYS, "chat_template_kwargs"])
    assert sorted(second["params"]) == CH8_KEYS  # A role without the setting has exactly CH-8's key set.
    t_line, u_line = task_lines(task_thinking["folder"])
    assert sorted(t_line) == sorted(u_line)
    text = (task_thinking["folder"] / "results.jsonl").read_text(encoding="utf-8")
    assert "thinking" not in text and "chat_template_kwargs" not in text
    [r_entry] = run_json(task_thinking["r"])["candidates"]
    assert r_entry["roles"]["reasoning"]["thinking"] is False and r_entry["roles"]["vision"]["thinking"] is None


# --- SC-24.7: a called `lmstudio` decision URL is emptied before a request to an `openai` server --------------------------------------------------------------------------------

def test_sc24_decision_7_a_called_decision_url_is_emptied_before_each_b_chat_and_an_uncalled_one_is_never_touched(tmp_path):
    with esf.servers(("A", "A3", "B")) as s:
        script_b(s)
        path = write_config(tmp_path / "m.toml", s.A.url, decider(s.B.url, s.A3.url, reading_format="spotting"))
        folder = task_run(path, ["transcription", "decisions"], tmp_path / "out-called")
        assert [line["task"] for line in task_lines(folder)] == ["transcription", "decisions"]
        assert all(line["status"] != "load_fail" for line in task_lines(folder))
        empty_at_b_chats(s.order, ["A", "A3"])  # C-ORDER-EMPTY(A, A3, B)
        assert [entry for entry in s.order.since(0, "A3") if entry[3] == "/api/v1/models/unload" and s.order.ok(entry)]
        assert set(s.order.method_paths(0, "B")) <= B_ALLOWED
    with esf.servers(("A", "A3", "B")) as s:
        script_b(s)
        task_run(write_config(tmp_path / "n.toml", s.A.url, decider(s.B.url, s.A3.url, reading_format="spotting")), ["transcription"], tmp_path / "out-uncalled")
        assert s.order.since(0, "A3") == []  # Not guarded, not emptied, not loaded.
        empty_at_b_chats(s.order, ["A"])


# --- SC-20: a reasoning replay on another server ---------------------------------------------------------------------------------------------------------------------------

REASONER_B = "synthetic-reasoner-b"


def replay_config(path, base_url, **extra):
    """`replay.toml` of SC-20: candidate `R`, reasoning `synthetic-reasoner-b` on B `openai`, thinking off, temperature 0."""
    return write_config(path, base_url, {"name": "R", "reasoning": REASONER_B, **extra})


def captured_with_a(syn, work, s):
    """FX-SUB captured once on A alone with `L` (a documents run of a synthetic corpus always saves its stages): returns (corpus, the capture's run folder)."""
    corpus = esf.make_sub(syn.root, work / "sub")
    base.script(s.A, by_schema={"document_transcription": base.photo_replies(corpus)})
    folder = run(corpus, load_config(write_config(work / "capture.toml", s.A.url, {"name": "L", "vision": VISION, "reasoning": REASONER}, sampling="temperature = 0.1")), split="all",
                 network_guard=False, echo=silent)
    return corpus, folder


def replay_on_b(corpus, folder, path, **options):
    return replay(corpus, folder.name, "reasoning", load_config(path, reasoning_only=True), network_guard=False, echo=silent, **options)


def replay_candidate(s, work, **extra):
    s.B.state["models"] = [REASONER_B]
    return replay_config(work / "replay.toml", s.A.url, reasoning_url=s.B.url, reasoning_provider="openai", reasoning_thinking=False, temperature=0, **extra)


@pytest.fixture(scope="module")
def replayed(syn, tmp_path_factory):
    work = tmp_path_factory.mktemp("sl08-replay")
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        corpus, baseline = captured_with_a(syn, work, s)
        mark = s.order.mark()
        folder = replay_on_b(corpus, baseline, replay_candidate(s, work))
        yield {"corpus": corpus, "baseline": baseline, "folder": folder, "order": s.order, "mark": mark, "urls": (s.A.url, s.B.url)}


def test_sc20_1_every_reasoning_chat_of_the_replay_is_on_b_a_is_emptied_first_and_b_gets_only_chats_and_plain_listings(replayed):
    order, mark = replayed["order"], replayed["mark"]
    assert chats(order, "B") and chats(order, "A", mark) == []
    assert all(body["model"] == REASONER_B and not has_image(body) for body in chats(order, "B"))
    empty_at_b_chats(order, ["A"])
    assert set(order.method_paths(0, "B")) <= B_ALLOWED
    lines = lines_of(replayed["folder"])
    assert len(lines) == len(replayed["corpus"].cases(("admitted",), "all")) and all(line["status"] != "load_fail" for line in lines)


def test_sc20_2_every_b_request_carries_thinking_off_and_the_replays_temperature_0(replayed):
    sent = chats(replayed["order"], "B")
    assert sent and all(body["chat_template_kwargs"] == OFF and body["temperature"] == 0 for body in sent)


def test_sc20_3_the_replays_run_json_entry_records_what_it_sent_and_the_identity_of_b_with_no_api_v0_request(replayed):
    a_url, b_url = replayed["urls"]
    manifest = run_json(replayed["folder"])
    [entry] = manifest["candidates"]
    assert entry["name"] == "L+R" and entry["baseline_variant"] == "L" and entry["reasoning"] == REASONER_B
    roles_of(entry, vision=(a_url, "lmstudio", None), reasoning=(b_url, "openai", False))
    assert entry["sampling"] == {"temperature": 0, "seed": None, "schema_enforced": True} and manifest["sampling"]["temperature"] == 0.1
    assert (entry["reasoning_url"], entry["reasoning_provider"], entry["reasoning_thinking"], entry["temperature"]) == (b_url, "openai", False, 0)
    assert entry["vision"] == VISION and entry["identity"]["vision"]["model"] == VISION  # The baseline's vision role: what made the saved reading.
    identity = entry["identity"]["reasoning"]
    assert identity["model"] == REASONER_B and identity["quantization"] == "unknown" and re.fullmatch(r"[0-9a-f]{64}", identity["fingerprint"]) and "reported" in identity
    assert not [path for _, path in replayed["order"].method_paths(0, "B") if path.startswith("/api/v0")]


def test_sc20_3_the_replays_stage_index_records_the_candidates_temperature_and_thinking_setting(replayed):
    indexes = [json.loads(path.read_text(encoding="utf-8")) for path in (replayed["folder"] / "stages").rglob("stages.json")]
    assert len(indexes) == len(lines_of(replayed["folder"]))
    assert all(index["sampling"] == {"temperature": 0, "seed": None, "schema_enforced": True, "thinking": {"vision": None, "reasoning": False}} for index in indexes)


def test_sc20_a_replay_candidate_without_the_new_keys_runs_as_it_did_and_records_the_run_wide_sampling(syn, tmp_path):
    with esf.servers(("A",)) as s:
        corpus, baseline = captured_with_a(syn, tmp_path, s)
        mark = s.order.mark()
        path = write_config(tmp_path / "plain.toml", s.A.url, {"name": "P", "reasoning": REASONER}, sampling="temperature = 0.1")
        folder = replay_on_b(corpus, baseline, path)
        sent = chats(s.order, "A", mark)
        assert sent and all(body["temperature"] == 0.1 and "chat_template_kwargs" not in body for body in sent)
        [entry] = run_json(folder)["candidates"]
        assert entry["sampling"] == run_json(folder)["sampling"] and "temperature" not in entry
        roles_of(entry, vision=(s.A.url, "lmstudio", None), reasoning=(s.A.url, "lmstudio", None))
        assert [json.loads(p.read_text(encoding="utf-8"))["sampling"] for p in (folder / "stages").rglob("stages.json")] == [{"temperature": 0.1, "seed": None, "schema_enforced": True}] * len(lines_of(folder))


def test_sc20_v2_a_reasoning_url_on_the_relays_port_is_refused_before_the_replay_folder_exists(syn, tmp_path):
    with esf.servers(("A", "B")) as s:
        corpus, baseline = captured_with_a(syn, tmp_path, s)
        relay = f"http://127.0.0.1:{RELAY_PORT}/v1"
        path = replay_config(tmp_path / "relay.toml", s.A.url, reasoning_url=relay)
        before, mark = sorted(p.name for p in (corpus.root / "results").iterdir()), s.order.mark()
        with pytest.raises(GuardError, match="relay") as caught:
            replay_on_b(corpus, baseline, path)
        assert f"reasoning server {relay}" in str(caught.value)
        assert sorted(p.name for p in (corpus.root / "results").iterdir()) == before
        assert [entry for entry in s.order.since(mark) if entry[2] == "POST"] == []


@pytest.mark.parametrize("persistent", [True, False])
def test_sc05_replay_v8_and_sc20_v1_an_unload_that_fails_makes_the_cases_load_fail_b_saw_no_chat_for_them_and_later_cases_run(syn, tmp_path, persistent):
    with esf.servers(("A", "B")) as s:
        corpus, baseline = captured_with_a(syn, tmp_path, s)
        s.A.fail(unload_status=500, once=not persistent)
        folder = replay_on_b(corpus, baseline, replay_candidate(s, tmp_path))
        lines = lines_of(folder)
        assert len(lines) == len(corpus.cases(("admitted",), "all")) == 2
        first = lines[0]
        assert first["status"] == "load_fail" and first["details"]["failure"] == "load_fail" and s.A.url in first["details"]["error"] and len(first["details"]["error"]) <= 300
        assert "EEE" not in first["details"]["error"] and first["case_id"] not in first["details"]["error"]
        assert run_json(folder)["finished_at"]
        if persistent:
            assert [line["status"] for line in lines] == ["load_fail"] * 2 and chats(s.order, "B") == []
        else:  # Later cases run: the second case reaches B.
            assert lines[1]["status"] != "load_fail" and chats(s.order, "B") and empty_at_b_chats(s.order, ["A"]) is None


# ======================================================================================================================================================================
# SL-09: an own `reading_format` beside `--formats` variants in the task suite (SC-08.1 - .3), and a candidate whose receipt_layout lines are all ungraded
# ======================================================================================================================================================================

def layout_replies():
    """What each format answers for the first `receipt_layout` case: the case, and the replies of `v7-lines`, `spans` (on A) and `spotting` (on B, built from the drawn boxes)."""
    from evals import receipt_layouts
    from model_server import spans_answer, vision_answer
    case = TASKS["receipt_layout"].cases()[0]
    rows = case["expected"]["rows"]
    receipt = receipt_layouts.make(case["input"]["family"], case["input"]["condition"], case["input"]["index"])
    image, boxes = receipt_layouts.draw(receipt)
    cells = [(cell["text"], cell["box"], cell["handwritten"]) for row in rows for cell in row["cells"]]
    pieces = []
    for text, (left, top, right, bottom), _ in cells:
        xs, ys = [round(value * 1000 / image.width) for value in (left, right)], [round(value * 1000 / image.height) for value in (top, bottom)]
        pieces.append((text, [xs[0], ys[0], xs[1], ys[0], xs[1], ys[1], xs[0], ys[1]]))
    return {"v7-lines": vision_answer([" ".join(cell["text"] for cell in row["cells"]) for row in rows], [row["indent"] for row in rows]),
            "spans": spans_answer(cells), "spotting": esf.spotting_answer(pieces)}


def format_candidates(url_b):
    """FX-CFG-FMT's `A` (no format, vision on the run's server) and `P` (`reading_format = "spotting"`, vision on B `openai`)."""
    return [{"name": "A", "vision": VISION, "reasoning": REASONER},
            {"name": "P", "vision": "paddle-ocr-vl", "vision_url": url_b, "vision_provider": "openai", "reading_format": "spotting", "reasoning": REASONER}]


@pytest.fixture(scope="module")
def own_format(tmp_path_factory):
    """`A` and `P` in one `receipt_layout` task run with `--formats v7-lines,spans`, and the same without `--formats`; one case each."""
    work = tmp_path_factory.mktemp("sl09-formats")
    found = {}
    replies = layout_replies()
    for name, formats in (("variants", ["v7-lines", "spans"]), ("plain", None)):
        with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
            s.B.state["raw_outputs"] = [replies["spotting"]] * 4
            base.script(s.A, by_schema={"document_transcription": [replies["v7-lines"]] * 2, "document_text_spans": [replies["spans"]] * 2})
            path = write_config(work / f"{name}.toml", s.A.url, *format_candidates(s.B.url), sampling="temperature = 0.1")
            folder = task_run(path, ["receipt_layout"], work / f"out-{name}", formats=formats)
            found[name] = {"folder": folder, "a": chats(s.order, "A"), "b": chats(s.order, "B"), "urls": (s.A.url, s.B.url)}
    return found


def schema_of(body):
    return (body.get("response_format") or {}).get("json_schema", {}).get("name")


def test_sc08_run_1_the_variants_are_the_formats_of_a_in_config_order_and_p_once_under_its_own_name(own_format):
    names = [entry["name"] for entry in run_json(own_format["variants"]["folder"])["candidates"]]
    assert names == ["A@v7-lines", "A@spans", "P"]
    assert [line["candidate"] for line in task_lines(own_format["variants"]["folder"])] == names


def test_sc08_run_2_p_sends_spotting_requests_on_b_and_each_variant_of_a_its_own_formats_request_on_a(own_format):
    found = own_format["variants"]
    assert len(found["b"]) == 1 and has_image(found["b"][0]) and "response_format" not in found["b"][0]
    assert [part.get("text") for part in found["b"][0]["messages"][0]["content"] if part["type"] == "text"] == ["Spotting:"]
    assert [schema_of(body) for body in found["a"] if has_image(body)] == ["document_transcription", "document_text_spans"]
    assert all(body["model"] == VISION for body in found["a"] if has_image(body))


def test_sc08_run_3_every_line_and_run_json_entry_of_p_carry_spotting_and_its_prompt_version_and_the_variants_carry_theirs(own_format):
    folder = own_format["variants"]["folder"]
    lines = {line["candidate"]: line for line in task_lines(folder)}
    for name, fmt in (("A@v7-lines", "v7-lines"), ("A@spans", "spans"), ("P", "spotting")):
        assert lines[name]["reading_format"] == fmt and lines[name]["prompt_version"] == READING_FORMATS[fmt], name
        assert lines[name]["status"] == "ok" and lines[name]["failure"] is None, name
    entries = {entry["name"]: entry for entry in run_json(folder)["candidates"]}
    assert [(name, entry["reading_format"], entry["prompt_version"]) for name, entry in entries.items()] == [
        ("A@v7-lines", "v7-lines", READING_FORMATS["v7-lines"]), ("A@spans", "spans", READING_FORMATS["spans"]), ("P", "spotting", READING_FORMATS["spotting"])]
    assert lines["P"]["output"]["format"] == "spotting" and lines["P"]["grades"]["checks"]["position_reported"] is True


def test_sc08_run_5_without_formats_the_candidates_are_a_and_p_and_a_sends_the_apps_own_request(own_format):
    found = own_format["plain"]
    assert [entry["name"] for entry in run_json(found["folder"])["candidates"]] == ["A", "P"]
    lines = {line["candidate"]: line for line in task_lines(found["folder"])}
    assert lines["A"]["status"] == "ok" and lines["P"]["status"] == "ok"
    assert lines["P"]["reading_format"] == "spotting" and len(found["b"]) == 1 and [schema_of(body) for body in found["a"] if has_image(body)] == ["document_transcription"]


def test_sc08_run_an_all_ungraded_candidate_reports_0_passed_without_crashing_and_graded_counts_stay_as_they_were():
    from evals.tasks import receipt_layout as layout
    ungraded = [{"status": "load_fail", "grades": {"passed": False, "score": 0.0, "checks": {}}, "output": None, "tags": ["grocery"], "failure": "load_fail"}] * 2
    total = layout.sums(ungraded)
    assert total["passed"] == total["pieces"] == total["unusable"] == total["graded"] == 0 and total["cases"] == total["failed"] == 2
    assert all(total[key] == 0 for key in ("indent_reported", "cells_reported", "position_reported"))
    table = "\n".join(layout.report_lines({"X": ungraded}))
    assert "| X | 0 of 2 |" in table and "not reported" in table


# ======================================================================================================================================================================
# SL-10: ranking (SC-08.4, .5, SC-25), and a candidate's temperature in `report.md` (SC-07.4's report half)
# ======================================================================================================================================================================

def section_of(report, title):
    """The text of the `## <title>` section of a report.md (up to the next `## ` heading), or None."""
    for part in report.split("\n## ")[1:]:
        if part.split("\n", 1)[0] == title:
            return part
    return None


def test_sc07_report_4_report_md_shows_p0s_temperature_and_nothing_for_l(temperatures):
    report = (temperatures["folder"] / "report.md").read_text(encoding="utf-8")
    assert "Temperature: 0 (this candidate's own; the run's is 0.1)." in section_of(report, "P0")
    assert "emperature" not in section_of(report, "L")
    assert "Sampling: temperature 0.1," in report  # The run-wide value stays where it was.


def test_sc08_report_4_the_task_report_ranks_none_of_the_three_variants_and_names_no_winner(own_format):
    report = (own_format["variants"]["folder"] / "report.md").read_text(encoding="utf-8")
    for name in ("A@v7-lines", "A@spans", "P"):
        assert f"| {name} | not ranked |" in report
    assert "**Format comparison: no model is ranked.**" in report and "| Rank |" not in report and "passes the gate" not in report and "Compared, not ranked" not in report


RANKED_TASKS = ["transcription", "receipt_layout"]  # `receipt_layout` alone is MEASURED_ONLY (evals/tasks/receipt_layout.py): it gives no candidate a weighted accuracy, so `transcription` joins it.


def ranked_task_run(work, name, candidates, formats=None, tasks=RANKED_TASKS):
    """A task run of `tasks` (one case each) for `candidates` (a function of B's URL) on A and B, `A`'s requests answered in v7-lines and `P`'s in spotting."""
    replies = layout_replies()
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        s.B.state["raw_outputs"] = [SPOTTING, replies["spotting"]] * 2
        base.script(s.A, by_schema={"document_transcription": base.task_replies() * 4})
        path = write_config(work / f"{name}.toml", s.A.url, *candidates(s.B.url), sampling="temperature = 0.1")
        return task_run(path, tasks, work / f"out-{name}", formats=formats)


@pytest.fixture(scope="module")
def ranked_plain(tmp_path_factory):
    return ranked_task_run(tmp_path_factory.mktemp("sl10-sc08-report"), "plain", format_candidates)


def leaderboard_cells(report):
    """{candidate: its "Weighted accuracy" cell} from a task report's leaderboard."""
    return {line.split("|")[1].strip(): line.split("|")[2].strip() for line in section_of(report, "Leaderboard").splitlines() if line.startswith("| ") and "---" not in line}


def test_sc08_report_5_without_formats_a_has_a_weighted_accuracy_p_is_not_ranked_and_the_decision_is_not_the_format_block(ranked_plain):
    report = (ranked_plain / "report.md").read_text(encoding="utf-8")
    cells = leaderboard_cells(report)
    assert re.fullmatch(r"\d+\.\d%", cells["A"]) and cells["P"] == "not ranked"
    assert "Format comparison" not in report and "Compared, not ranked: P (" in report


def sc25_candidates(url_b):
    """FX-CFG-FMT's `O` (own `v7-lines`, vision on the run's server), `A` (no format) and `P` (spotting on B)."""
    return [{"name": "O", "vision": VISION, "reasoning": REASONER, "reading_format": "v7-lines"}, *format_candidates(url_b)]


@pytest.fixture(scope="module")
def own_v7(syn, tmp_path_factory):
    """SC-25: `O`, `A` and `P` in a documents run over FX-SUB, then in a task run (`transcription` and `receipt_layout`, one case each) with `--formats v7-lines`."""
    work = tmp_path_factory.mktemp("sl10-sc25")
    corpus = esf.make_sub(syn.root, work / "sub")
    found = {"corpus": corpus}
    with esf.servers(("A", "B"), owned_by={"B": "llamacpp"}) as s:
        script_b(s)
        base.script(s.A, by_schema={"document_transcription": base.photo_replies(corpus) * 2})
        path = write_config(work / "docs.toml", s.A.url, *sc25_candidates(s.B.url), sampling="temperature = 0.1")
        found["documents"] = run(corpus, load_config(path), network_guard=False, echo=silent)
        found["documents_a"], found["documents_b"] = chats(s.order, "A"), chats(s.order, "B")
    found["tasks"] = ranked_task_run(work, "tasks", sc25_candidates, formats=["v7-lines"])
    return found


def test_sc25_1_the_documents_decision_ranks_o_and_a_and_lists_p_as_compared_not_ranked_and_o_runs_once_in_v7_lines(own_v7):
    from evals import report as eval_report
    folder = own_v7["documents"]
    manifest = run_json(folder)
    assert [entry["name"] for entry in manifest["candidates"]] == ["O", "A", "P"]
    lines = lines_of(folder)
    results = {name: eval_report.aggregate([line for line in lines if line["candidate"] == name]) for name in ("O", "A", "P")}
    assert [row["name"] for row in eval_report.decision_rows(manifest, results)] == ["O", "A"]
    report = (folder / "report.md").read_text(encoding="utf-8")
    assert "Format comparison" not in report and "Compared, not ranked: P (a reading format other than v7-lines, or a --formats variant)." in report
    assert "Compared, not ranked: O" not in report and "Compared, not ranked: P, " not in report
    assert all(has_image(body) and schema_of(body) == "document_transcription" for body in own_v7["documents_a"] if has_image(body))
    assert len([body for body in own_v7["documents_a"] if has_image(body)]) == 2 * photo_pages(own_v7["corpus"])  # O and A, one read per page each.
    assert len([body for body in own_v7["documents_b"] if has_image(body)]) == photo_pages(own_v7["corpus"])  # P alone, on B.


def test_sc25_2_o_carries_v7_lines_and_its_prompt_version_in_every_line_and_in_run_json(own_v7):
    folder = own_v7["documents"]
    mine = [line for line in lines_of(folder) if line["candidate"] == "O"]
    assert mine and all(line["reading_format"] == "v7-lines" and line["prompt_version"] == READING_FORMATS["v7-lines"] for line in mine)
    entry = run_json(folder)["candidates"][0]
    assert entry["reading_format"] == "v7-lines" and entry["prompt_version"] == READING_FORMATS["v7-lines"] and entry["name"] == "O"


def test_sc25_3_the_task_run_has_o_a_at_v7_lines_and_p_and_ranks_only_o(own_v7):
    folder = own_v7["tasks"]
    assert [entry["name"] for entry in run_json(folder)["candidates"]] == ["O", "A@v7-lines", "P"]
    assert [name for name in dict.fromkeys(line["candidate"] for line in task_lines(folder))] == ["O", "A@v7-lines", "P"]
    report = (folder / "report.md").read_text(encoding="utf-8")
    leaderboard = leaderboard_cells(report)
    assert re.fullmatch(r"\d+\.\d%", leaderboard["O"]) and leaderboard["A@v7-lines"] == "not ranked" and leaderboard["P"] == "not ranked"
    assert "Format comparison" not in report and "Compared, not ranked: A@v7-lines, P (" in report
