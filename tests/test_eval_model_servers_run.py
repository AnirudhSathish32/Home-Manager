"""The per-role servers of specs/eval-model-servers in the documents suite (SL-06): the guard of every role server (SC-03, SC-24.5, SC-24.6), today's config still running as it does
(SC-01 .2 – .4), the requests going to the server of their role (SC-04.1, .2, .5, .7, .9) and `run.json`'s `roles`, `sampling` and per-role identity.

Not here: emptying LM Studio before an `openai` request, thinking, per-candidate temperature on the wire and `load_fail` (SL-07), and the task suite and the replay (SL-08). So no test
asserts that the `openai` server saw no `/api/v0` request from the pipelines' own identity lookups, or that LM Studio was emptied.

Synthetic data and loopback doubles only (tests/eval_server_fixtures.py): a synthetic corpus in `tmp_path`, every double started before any request. The process-wide network guard is
not installed (`network_guard=False`, as tests/test_evals.py does): it is permanent for the process, and what is under test is the server guard, not the socket hook.
"""

import json
from pathlib import Path
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from evals import servers as eval_servers
from evals.guard import GuardError
from evals.run import load_config, main, run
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


def test_sc03_documents_1_the_cli_refuses_the_same_config_with_a_nonzero_exit_and_no_run_folder(sub, tmp_path, capsys):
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
