"""SL-04 of specs/eval-model-servers: the shared hooks are inert outside an eval scope (FR-20, SC-21) and do what an eval asks inside one (FR-04, FR-05, FR-07, S-1, S-3).

The oracle is SL-01's characterization (tests/eval_model_servers_data/ch/, read here as files, never regenerated). The app's photo read, the identity lookups and the settings routes
are driven by the baseline script's own capture functions (tests/eval_model_servers_baseline.py, imported, not run), so a changed byte shows against the capture made before any
change. CH-5's doubles A and B run on its fixed ports, because `model_identity` hashes `base_url`. Synthetic data and loopback doubles only.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient
import pytest

import eval_model_servers_baseline as base
import eval_server_fixtures as esf
from evals import graders
from home_manager.app.api import create_app
from home_manager.core.jobs import Work
from home_manager.documents.format_parsers import FORMAT_PARSERS
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.library.scanner import ScanLimits
from home_manager.models import model_client, residency
from home_manager.models.vision import DEFAULT_FORMAT, READING_FORMATS, VISION_VERSION, VisionConfig, active_format

DATA = Path(__file__).parent / "eval_model_servers_data" / "ch"
VISION, REASONING = "synthetic-vision", "synthetic-reasoner"
OFF, ON = {"enable_thinking": False}, {"enable_thinking": True}


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def same(found):
    """`found` as the captures keep it (sorted-key JSON, tuples as lists), so it compares with a capture file's value."""
    return json.loads(base.dump(found))


def vision(server, model=VISION):
    return VisionConfig(base_url=server.url, model=model)


def chat(config, work=None):
    return model_client.request_completion(config, {"messages": [{"role": "user", "content": "hi"}]}, work)


def chat_body(order, label, mark):
    return order.posts(mark, label)[-1][4]


@pytest.fixture(autouse=True)
def residency_on():
    residency.configure(True)
    yield
    residency.configure(True)


def run_threads(*targets):
    errors = []

    def guarded(target):
        def call():
            try:
                target()
            except BaseException as exc:  # Reported by the test below, not lost in the thread.
                errors.append(exc)
        return call

    threads = [threading.Thread(target=guarded(target)) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not any(thread.is_alive() for thread in threads)
    assert not errors, errors


# --- SC-21.1: the app's photo read ---------------------------------------------------------------------------------------------------------------------------------

def test_sc21_1_the_app_photo_read_equals_ch5_on_a_and_on_b(tmp_path):
    ch5 = load("ch5.json")
    assert ch5["ports"] == esf.CH5_PORTS
    with esf.servers(("A", "B"), fixed=True) as s:
        for label, model in (("A", VISION), ("B", "paddle-ocr-vl")):
            found = base.app_read(s[label], model, s.order, tmp_path, label)
            assert same(found) == ch5["photo_read"][label]  # Request bytes, result.json, stage record, raw replies, the run row and the request log.
            [body] = found["bodies"]
            assert "chat_template_kwargs" not in body and "Spotting:" not in body and '"document_transcription"' in body


# --- SC-21.2: the process-wide scope (S-3) ---------------------------------------------------------------------------------------------------------------------------

def test_sc21_2_scopes_in_two_threads_take_turns_each_sees_its_own_values_and_the_defaults_come_back(tmp_path):
    ch5 = load("ch5.json")
    with esf.servers(("A", "B")) as s:
        a, b = s.A, s.B
        first_inside, second_trying, first_done = threading.Event(), threading.Event(), threading.Event()
        seen = {}

        def probe():
            """What this thread's scope does: the key a request would carry, which identity lookups skip /api/v0, and which servers `ensure_loaded` for B's model touches."""
            kwargs = model_client.apply_sampling(vision(a, "m"), {}).get("chat_template_kwargs")
            mark = s.order.mark()
            model_client.model_identity(vision(a))
            model_client.model_identity(vision(b, "paddle-ocr-vl"))
            skipped = {label: ("GET", "/api/v0/models/" + model) not in s.order.method_paths(mark, label) for label, model in (("A", VISION), ("B", "paddle-ocr-vl"))}
            mark = s.order.mark()
            try:
                residency.ensure_loaded(vision(b, "paddle-ocr-vl") if skipped["B"] else vision(a), Work.detached())
                raised = False
            except ValueError:
                raised = True
            return {"kwargs": kwargs, "skipped": skipped, "touched": sorted({entry[1] for entry in s.order.since(mark)}), "raised": raised}

        def first():
            with model_client.eval_requests(lambda config: OFF, plain_servers=[b.url]), residency.empty_before([b.url], [a.url]):
                first_inside.set()
                assert second_trying.wait(5)
                time.sleep(0.3)  # Time for the second thread to enter its block, if it could.
                seen["first"] = probe()
                with ThreadPoolExecutor(1) as pool:  # A worker started inside the scope sees it too.
                    seen["worker"] = pool.submit(model_client.apply_sampling, vision(a, "m"), {}).result(5).get("chat_template_kwargs")
            first_done.set()

        def second():
            assert first_inside.wait(5)
            second_trying.set()
            with model_client.eval_requests(lambda config: ON, plain_servers=[a.url]), residency.empty_before([a.url], [b.url]):
                assert first_done.is_set()  # It could only enter after the first block exited.
                seen["second"] = probe()

        run_threads(first, second)
        assert seen["first"] == {"kwargs": OFF, "skipped": {"A": False, "B": True}, "touched": ["A"], "raised": False}
        assert seen["worker"] == OFF
        # The second scope names A as `openai` and B as the LM Studio to empty: B has no native API, so A is never asked and the call fails.
        assert seen["second"]["kwargs"] == ON and seen["second"]["skipped"] == {"A": True, "B": False}
        assert seen["second"]["raised"] and seen["second"]["touched"] == ["B"]
        # Defaults are back after both: no key, today's identity requests, today's residency (B is probed for its native API, A is not touched).
        assert "chat_template_kwargs" not in model_client.apply_sampling(vision(a, "m"), {})
        mark = s.order.mark()
        residency.ensure_loaded(vision(b, "paddle-ocr-vl"), Work.detached())
        assert s.order.method_paths(mark) == [("GET", "/api/v1/models")] and s.order.since(mark, "A") == []
    # The app read, in the same process after those scopes, and from a thread that never entered one, equals CH-5.
    with esf.servers(("A", "B"), fixed=True) as s:
        for label, model in (("A", VISION), ("B", "paddle-ocr-vl")):
            assert same(base.app_read(s[label], model, s.order, tmp_path, label)) == ch5["photo_read"][label]
    with esf.servers(("A", "B"), fixed=True) as s:
        found = {}

        def read_without_a_scope():
            for label, model in (("A", VISION), ("B", "paddle-ocr-vl")):
                found[label] = same(base.app_read(s[label], model, s.order, tmp_path, label + "-thread"))

        run_threads(read_without_a_scope)
        assert found == ch5["photo_read"]


# --- SC-21.3 – .5 ----------------------------------------------------------------------------------------------------------------------------------------------------

def test_sc21_3_the_model_configs_have_no_eval_field_and_dump_as_ch5_did():
    ch5 = load("ch5.json")["models"]
    every = dict(base_url="http://127.0.0.1:1234/v1", model="m", temperature=0.5, seed=7, schema_enforced=False)
    found = {"vision_default": VisionConfig().model_dump(), "reasoning_default": ReasoningConfig().model_dump(),
             "vision_all": VisionConfig(**every, organize_after_scan=False).model_dump(), "reasoning_all": ReasoningConfig(**every).model_dump()}
    assert same(found) == ch5
    for model in (VisionConfig, ReasoningConfig):
        assert not ({"thinking", "provider", "chat_template_kwargs", "url", "reading_format"} & set(model.model_fields))


def put_settings(client, route, body):
    return client.put(route, json=body, headers=base.AUTH)


def test_sc21_4_the_settings_routes_answer_as_ch5_and_refuse_the_new_keys_with_the_same_shape(tmp_path):
    ch5 = load("ch5.json")
    # The whole of CH-5, captured again by the baseline's own function in its own order (the settings' `loading_hint` depends on the reads before it), equals the file.
    assert same(base.ch5(tmp_path / "ch5")) == ch5
    with esf.servers(("A",), fixed=True) as s:
        bodies = {"vision": dict(base_url=s.A.url, model=VISION, temperature=0.2, seed=3, schema_enforced=True, organize_after_scan=False),
                  "reasoning": dict(base_url=s.A.url, model=REASONING, temperature=0.4)}
        root = tmp_path / "extra"
        app = create_app(root / "control", "test-session-token", limits=ScanLimits(stability_seconds=0))
        with TestClient(app, base_url=base.URL) as client:
            manager = app.state.manager
            manager.configure(str(root / "managed"))
            for name, body in bodies.items():
                assert put_settings(client, f"/api/{name}-settings", body).status_code == 200
            files = {path.name: path.read_bytes() for path in sorted(manager.control.glob("*.json"))}
            settings = client.get("/api/settings", headers=base.AUTH).text
            for name, body in bodies.items():
                for extra in ({"thinking": False}, {"provider": "openai"}, {"chat_template_kwargs": {"enable_thinking": False}}):
                    [key] = extra
                    response = put_settings(client, f"/api/{name}-settings", {**body, **extra})
                    expected = json.loads(json.dumps(ch5["unknown_key"][name]["body"]).replace('"thinking"', json.dumps(key)))
                    assert (response.status_code, response.json()) == (422, expected), (name, key)
            assert {path.name: path.read_bytes() for path in sorted(manager.control.glob("*.json"))} == files  # Saved settings are byte-identical.
            assert client.get("/api/settings", headers=base.AUTH).text == settings


def test_sc21_5_the_constants_are_ch6s():
    ch6 = load("ch6.json")
    assert READING_FORMATS["v7-lines"] == ch6["READING_FORMATS_v7_lines"] and FORMAT_PARSERS["v7-lines"].VERSION == ch6["FORMAT_PARSERS_v7_lines_VERSION"]
    assert VISION_VERSION == ch6["VISION_VERSION"] and DEFAULT_FORMAT == ch6["DEFAULT_FORMAT"] == "v7-lines" and active_format() == "v7-lines"
    assert model_client.DEFAULT_TEMPERATURE == ch6["DEFAULT_TEMPERATURE"]
    assert sorted(model_client.VOLATILE_METADATA) == ch6["VOLATILE_METADATA"]
    assert list(graders.FAILURE_KINDS) == ch6["FAILURE_KINDS"]  # SC-13.9: nothing added.


# --- SC-21.6: the app's residency ----------------------------------------------------------------------------------------------------------------------------------

def test_sc21_6_the_app_keeps_its_jit_fallback_on_a_server_without_the_native_api_and_never_touches_another(caplog):
    with esf.servers(("A", "B"), fixed=True) as s:
        mark = s.order.mark()
        with caplog.at_level(logging.WARNING, logger="home_manager.models.residency"):
            residency.ensure_loaded(vision(s.B, "paddle-ocr-vl"), Work.detached())
        assert "relying on JIT loading" in caplog.text
        assert s.order.method_paths(mark, "B") == [("GET", "/api/v1/models")] and s.order.since(mark, "A") == []
        assert s.B.netloc in residency._unsupported  # Today's bookkeeping, kept.


def test_residency_with_no_openai_server_is_todays_even_inside_a_scope():
    with esf.servers(("A",)) as s:
        with residency.empty_before([], [s.A.url]):
            chat(vision(s.A))
        assert s.A.state["native"]["calls"] == [("unload", REASONING), ("load", VISION), ("chat", VISION)]


# --- SC-21.9 and SC-21.10: identity (S-1) ----------------------------------------------------------------------------------------------------------------------------

def identities(s):
    return {"A": base.identity_of(s.A, VISION, s.order), "B": base.identity_of(s.B, "paddle-ocr-vl", s.order)}


def test_sc21_9_identity_outside_a_scope_and_after_one_exits_is_ch5s(tmp_path):
    ch5 = load("ch5.json")
    with esf.servers(("A", "B"), fixed=True) as s:
        assert same(identities(s)) == ch5["identity"]
        with model_client.eval_requests(plain_servers=[s.B.url]), residency.empty_before([s.B.url], [s.A.url]):
            pass
        assert same(identities(s)) == ch5["identity"]  # Both still ask GET /api/v0/models/<id>, and the results (A with details, B without) are unchanged.
        assert sorted(model_client.VOLATILE_METADATA) == load("ch6.json")["VOLATILE_METADATA"]
    with esf.servers(("A", "B"), fixed=True) as s:
        with model_client.eval_requests(plain_servers=[s.B.url]), residency.empty_before([s.B.url], [s.A.url]):
            pass
        for label, model in (("A", VISION), ("B", "paddle-ocr-vl")):  # The app's read after a scope naming B `openai` exited: CH-5's bytes and request log, identity lookups included.
            assert same(base.app_read(s[label], model, s.order, tmp_path, label)) == ch5["photo_read"][label]


def test_sc21_10_identity_inside_a_scope_skips_the_details_request_for_the_openai_server_only(tmp_path):
    ch5 = load("ch5.json")["identity"]
    with esf.servers(("A", "B"), fixed=True) as s:
        def inside():
            found = identities(s)
            assert [list(item) for item in found["B"]["requests"]] == [["GET", "/v1/models"]]
            assert (found["B"]["fingerprint"], found["B"]["metadata"]) == (ch5["B"]["fingerprint"], ch5["B"]["metadata"])
            assert same(found["A"]) == ch5["A"]  # A, an LM Studio server of the same scope, still gets its details request.
            return found

        with model_client.eval_requests(plain_servers=[s.B.url]):
            inside()
            with ThreadPoolExecutor(1) as pool:  # A worker started inside the scope sees it.
                pool.submit(inside).result(10)
        assert same(identities(s)) == ch5  # And nothing is skipped once the scope has exited.


# --- The hooks: request bodies and attempt params (FR-07, SC-06.1 at the unit level) -----------------------------------------------------------------------------------

def test_the_body_is_todays_without_the_key_and_gains_exactly_it_after_todays_keys_with_it():
    with esf.servers(("A",)) as s:
        mark = s.order.mark()
        chat(vision(s.A))
        today = chat_body(s.order, "A", mark)
        for scope in (model_client.eval_requests(), model_client.eval_requests(lambda config: None), model_client.eval_requests(lambda config: "off"),
                      model_client.eval_requests(plain_servers=[s.A.url])):
            with scope:
                mark = s.order.mark()
                chat(vision(s.A))
                assert chat_body(s.order, "A", mark) == today
        for kwargs, text in ((OFF, b'"chat_template_kwargs": {"enable_thinking": false}}'), (ON, b'"chat_template_kwargs": {"enable_thinking": true}}')):
            with model_client.eval_requests(lambda config, kwargs=kwargs: kwargs):
                mark = s.order.mark()
                chat(vision(s.A))
                body = chat_body(s.order, "A", mark)
            assert body == today[:-1] + b", " + text  # After today's keys, and nothing else moved.
            assert {key: value for key, value in json.loads(body).items() if key != "chat_template_kwargs"} == json.loads(today)
        mark = s.order.mark()
        chat(vision(s.A))
        assert chat_body(s.order, "A", mark) == today  # Back to today's once the scope exited.


def test_the_key_follows_the_callable_so_one_role_can_carry_it_and_another_not():
    def pick(config):
        return OFF if config.model == VISION else None

    with esf.servers(("A",)) as s, model_client.eval_requests(pick):
        sent = {}
        for model in (VISION, REASONING):
            mark = s.order.mark()
            chat(vision(s.A, model))
            sent[model] = json.loads(chat_body(s.order, "A", mark))
        assert sent[VISION]["chat_template_kwargs"] == OFF and "chat_template_kwargs" not in sent[REASONING]


def attempt_keys(scope=None):
    attempts = []
    with esf.servers(("A",)) as s, model_client.recording(attempts.append):
        if scope is None:
            chat(vision(s.A))
        else:
            with scope:
                chat(vision(s.A))
    return [set(item["params"]) for item in attempts], [item["params"] for item in attempts]


def test_the_attempt_params_have_ch8s_key_set_and_gain_the_key_only_when_it_was_sent():
    ch8 = {tuple(attempt["keys"]) for attempts in load("ch8.json")["attempts"].values() for attempt in attempts}
    assert len(ch8) == 1
    [today] = [set(keys) for keys in ch8]
    keys, _ = attempt_keys()
    assert keys == [today]
    for scope in (model_client.eval_requests(), model_client.eval_requests(lambda config: None)):
        assert attempt_keys(scope)[0] == [today]
    keys, params = attempt_keys(model_client.eval_requests(lambda config: OFF))
    assert keys == [today | {"chat_template_kwargs"}] and params[0]["chat_template_kwargs"] == OFF


# --- The hooks: emptying (FR-04, FR-05; SC-05-V1, SC-05-V2 at the unit level) -----------------------------------------------------------------------------------------

def test_an_openai_request_empties_every_lmstudio_server_in_order_keeps_embeddings_and_sends_the_openai_server_only_its_chat():
    with esf.servers(("A", "A2", "B")) as s:
        with model_client.eval_requests(plain_servers=[s.B.url]), residency.empty_before([s.B.url], [s.A.url, s.A2.url]) as scope:
            chat(vision(s.B, "paddle-ocr-vl"))
            assert scope.failure is None
            [a_listing, a_unload] = s.order.since(0, "A")
            [a2_listing, a2_unload] = s.order.since(0, "A2")
            [b_chat] = s.order.since(0, "B")
            assert [entry[2:4] for entry in (a_listing, a_unload)] == [("GET", "/api/v1/models"), ("POST", "/api/v1/models/unload")]
            assert json.loads(a_unload[4]) == {"instance_id": REASONING}
            assert a_listing[0] < a_unload[0] < a2_listing[0] < a2_unload[0] < b_chat[0]  # Every LM Studio server is emptied before the openai request.
            assert b_chat[2:4] == ("POST", "/v1/chat/completions")
            assert s.A.state["native"]["loaded"] == s.A2.state["native"]["loaded"] == {esf.EMBED}
            mark = s.order.mark()
            with ThreadPoolExecutor(1) as pool:  # Each request empties again; a worker started inside the scope sees the scope.
                pool.submit(chat, vision(s.B, "paddle-ocr-vl")).result(10)
            assert [entry[2:4] for entry in s.order.since(mark)] == [("GET", "/api/v1/models"), ("GET", "/api/v1/models"), ("POST", "/v1/chat/completions")]


def test_an_lmstudio_role_server_keeps_todays_ensure_loaded_inside_the_scope():
    with esf.servers(("A", "B")) as s, residency.empty_before([s.B.url], [s.A.url]):
        chat(vision(s.A))
        assert s.A.state["native"]["calls"] == [("unload", REASONING), ("load", VISION), ("chat", VISION)]
        assert s.order.since(0, "B") == []


def failing(s, how):
    """Make A unable to be emptied: the knob answers 500, or A is stopped, or it is the server without the native API."""
    if how == "unload500":
        s.A.fail(unload_status=500)
    elif how == "listing500":
        s.A.fail(listing_status=500)
    elif how == "stopped":
        s.A.stop()
    return s.N if how == "no_native_api" else s.A


@pytest.mark.parametrize("how, reason", [("unload500", "it refused to unload a model (HTTP 500)"), ("listing500", "its model listing failed (HTTP 500)"),
                                         ("stopped", "it did not answer"), ("no_native_api", "it has no load/unload API")])
def test_a_server_that_cannot_be_emptied_fails_with_a_fixed_text_sticks_and_the_openai_server_sees_nothing(how, reason):
    with esf.servers(("A", "B", "N")) as s:
        unsupported = set(residency._unsupported)
        lmstudio = failing(s, how)
        attempts = []
        with model_client.recording(attempts.append), residency.empty_before([s.B.url], [lmstudio.url]) as scope:
            with pytest.raises(ValueError) as error:
                chat(vision(s.B, "paddle-ocr-vl"))
            expected = f"LM Studio at {lmstudio.url} could not be emptied before a request to {s.B.url}: {reason}."
            assert str(error.value) == scope.failure == expected and len(expected) <= 300
            assert "E" * 10 not in expected  # No server body is ever included.
            assert attempts == [] and s.order.since(0, "B") == []  # The openai chat was never sent, so no attempt exists.
            mark = s.order.mark()
            with pytest.raises(ValueError, match="could not be emptied"):  # Sticky: the same text at once, without asking any server.
                chat(vision(s.B, "paddle-ocr-vl"))
            assert scope.failure == expected and s.order.since(mark) == []
        assert residency._unsupported == unsupported  # Emptying never writes `_unsupported`.
        assert s.order.since(0, "B") == []


def test_the_failure_names_the_server_that_failed_and_the_ones_before_it_were_emptied():
    with esf.servers(("A", "A2", "B")) as s:
        s.A2.stop()
        with residency.empty_before([s.B.url], [s.A.url, s.A2.url]) as scope:
            with pytest.raises(ValueError):
                residency.ensure_loaded(vision(s.B, "paddle-ocr-vl"), Work.detached())
        assert s.A2.url in scope.failure and s.A.url not in scope.failure and s.A.state["native"]["loaded"] == {esf.EMBED}


def test_a_cancelled_work_is_not_a_failure_of_the_emptying():
    from home_manager.core.jobs import Cancelled
    work = Work.detached()
    work.cancel()
    with esf.servers(("A", "B")) as s, residency.empty_before([s.B.url], [s.A.url]) as scope:
        with pytest.raises(Cancelled):
            residency.ensure_loaded(vision(s.B, "paddle-ocr-vl"), work)
        assert scope.failure is None and s.order.since(0, "B") == []


def test_after_a_scope_exits_an_openai_url_is_an_ordinary_server_again():
    with esf.servers(("A", "B")) as s:
        with residency.empty_before([s.B.url], [s.A.url]):
            pass
        mark = s.order.mark()
        residency.ensure_loaded(vision(s.B, "paddle-ocr-vl"), Work.detached())
        assert s.order.method_paths(mark) == [("GET", "/api/v1/models")]
