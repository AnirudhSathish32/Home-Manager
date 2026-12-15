"""SL-01 of specs/eval-model-servers: the characterization captures exist and their premises hold, and the shared fixtures work.

The captures (tests/eval_model_servers_data/ch/) were written once, on START_HEAD, by tests/eval_model_servers_baseline.py, before any change to `evals/` or `src/`. They are read here
as files: this module never runs the baseline and never regenerates them (later slices compare changed code with them). The fixtures (tests/eval_server_fixtures.py) are tested on
loopback doubles and synthetic data only.
"""

import json
from pathlib import Path
import re
import urllib.error
import urllib.request

import pytest

import eval_server_fixtures as esf
from model_server import vision_answer

DATA = Path(__file__).parent / "eval_model_servers_data" / "ch"
FILES = ["ch1.json", "ch2.json", "ch3.json", "ch4.json", "ch5.json", "ch6.json", "ch7.json", "ch8.json",
         "ch2_runs/documents/run.json", "ch2_runs/documents/results.jsonl", "ch2_runs/tasks/run.json", "ch2_runs/tasks/results.jsonl"]


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


# --- The captures exist, and what they premise holds ------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", FILES)
def test_each_capture_file_exists_and_parses(name):
    text = (DATA / name).read_text(encoding="utf-8")
    assert text.strip()
    if name.endswith(".json"):
        assert json.loads(text)
    else:
        assert all(json.loads(line) for line in text.splitlines())


def test_ch1_holds_the_four_configs_without_any_new_key():
    ch1 = load("ch1.json")
    assert {"models_toml", "decision_lmstudio", "decision_systemone", "replay_reasoning_only"} <= set(ch1)
    new = {"vision_url", "vision_provider", "reasoning_url", "reasoning_provider", "vision_thinking", "reasoning_thinking", "temperature", "reading_format"}
    for name in ("models_toml", "decision_lmstudio", "decision_systemone", "replay_reasoning_only"):
        assert all(not (new & set(candidate)) for candidate in ch1[name]["candidates"]), name
    assert ch1["decision_systemone"]["candidates"][0]["decision_provider"] == "systemone"
    assert ch1["replay_reasoning_only"]["candidates"][0]["vision"] == ""


def test_ch2_holds_a_documents_run_and_a_task_run_of_two_cases_each_with_no_run_level_roles_or_sampling_key():
    ch2 = load("ch2.json")
    assert len(ch2["documents"]["results"]) == 2 and len(ch2["tasks"]["results"]) == 2
    for suite in ("documents", "tasks"):
        for candidate in ch2[suite]["run"]["candidates"]:
            assert "roles" not in candidate and "sampling" not in candidate  # FR-06 adds exactly these two keys (SC-01.2).
            assert candidate["identity"]["vision"]["fingerprint"] == "<fp>"
        assert {"files", "run", "results", "result_keys", "report"} <= set(ch2[suite])
    assert all(not ({"provider", "url", "thinking", "chat_template_kwargs", "temperature", "sampling"} & set(keys["keys"] + (keys["details"] or [])))
               for suite in ("documents", "tasks") for keys in ch2[suite]["result_keys"])
    kept = (DATA / "ch2_runs" / "documents" / "run.json").read_text(encoding="utf-8")
    assert "20260101T000000000000Z-000000" in kept and not esf.RUN_ID.search(kept.replace("20260101T000000000000Z-000000", ""))


def test_ch3_holds_the_dry_run_echo_lines_of_both_runners_and_three_variants():
    ch3 = load("ch3.json")
    for runner in ("documents", "tasks"):
        assert set(ch3[runner]) == {"plain", "formats", "compare_schema"}
        assert ch3[runner]["plain"][0].startswith("Dry run: ")
    assert ch3["documents"]["plain"][0].startswith("Dry run: 68 test cases x 1 candidates x 1 repeats")
    assert any(line.startswith("  spans: ") for line in ch3["documents"]["formats"])


def test_ch4_holds_the_vision_reasoning_spans_and_rescue_requests_with_every_image_hashed():
    requests = load("ch4.json")["requests"]
    assert set(requests) == {"documents_v7_lines", "tasks_v7_lines", "documents_spans", "documents_rescue"}
    bodies = [item["body"] for items in requests.values() for item in items]
    assert bodies and not any("base64," in body for body in bodies)
    assert any("document_text_spans" in item["body"] for item in requests["documents_spans"])
    assert any("document_text_fallback" in item["body"] for item in requests["documents_rescue"])
    assert any('"image_url"' not in item["body"] for item in requests["documents_v7_lines"])  # a reasoning request
    assert all(item["server"] == "A" and item["path"] == "/v1/chat/completions" for items in requests.values() for item in items)


def test_ch5_premise_both_identity_logs_end_in_the_api_v0_details_request_and_only_a_has_details():
    identity = load("ch5.json")["identity"]
    assert identity["A"]["requests"] == [["GET", "/v1/models"], ["GET", "/api/v0/models/synthetic-vision"]]
    assert identity["B"]["requests"] == [["GET", "/v1/models"], ["GET", "/api/v0/models/paddle-ocr-vl"]]
    assert "details" in identity["A"]["metadata"] and "listing" in identity["A"]["metadata"]
    assert "details" not in identity["B"]["metadata"] and "listing" in identity["B"]["metadata"]
    assert all(re.fullmatch(r"[0-9a-f]{64}", identity[label]["fingerprint"]) for label in ("A", "B"))
    assert identity["A"]["fingerprint"] != identity["B"]["fingerprint"]
    assert identity["A"]["base_url"] == f"http://127.0.0.1:{esf.CH5_PORTS['A']}/v1" and identity["B"]["base_url"] == f"http://127.0.0.1:{esf.CH5_PORTS['B']}/v1"


def test_ch5_the_photo_read_logs_its_identity_lookups_and_the_settings_refuse_an_unknown_thinking_key():
    ch5 = load("ch5.json")
    for label, model in (("A", "synthetic-vision"), ("B", "paddle-ocr-vl")):
        log = [tuple(item) for item in ch5["photo_read"][label]["requests"]]
        assert ("GET", "/v1/models") in log and ("GET", f"/api/v0/models/{model}") in log and log[-1] == ("POST", "/v1/chat/completions")
        assert len(ch5["photo_read"][label]["bodies"]) == 1 and "base64," not in ch5["photo_read"][label]["bodies"][0]
    assert ("POST", "/api/v1/models/unload") in [tuple(item) for item in ch5["photo_read"]["A"]["requests"]]  # A is LM Studio; B is never asked to load or unload.
    assert not any(path.startswith("/api/v1/models/") for _, path in map(tuple, ch5["photo_read"]["B"]["requests"]))
    assert {name: ch5["put"][name]["status"] for name in ("vision", "reasoning")} == {"vision": 200, "reasoning": 200}
    assert all(item["status"] == 422 and item["body"]["detail"][0]["loc"] == ["body", "thinking"] for item in ch5["unknown_key"].values())
    assert set(ch5["models"]) == {"vision_default", "reasoning_default", "vision_all", "reasoning_all"}


def test_ch6_ch7_ch8_hold_the_constants_the_blank_classification_and_the_attempt_keys():
    ch6 = load("ch6.json")
    assert ch6["READING_FORMATS_v7_lines"] == ch6["VISION_VERSION"] == "receipt-vision-v7-indent" and ch6["DEFAULT_FORMAT"] == "v7-lines"
    assert "load_fail" in ch6["FAILURE_KINDS"] and ch6["DEFAULT_TEMPERATURE"] == 0.1 and "created" in ch6["VOLATILE_METADATA"] and "format" in ch6["allowed_keys"]
    ch7 = load("ch7.json")
    assert ch7["documents"]["status"] and ch7["documents"]["failure"] and ch7["tasks"]["status"] and ch7["tasks"]["failure"]
    attempts = load("ch8.json")["attempts"]
    assert set(attempts) == {"documents_v7_lines", "tasks_v7_lines", "documents_spans", "documents_rescue"}
    assert all(item["keys"] == ["max_tokens", "schema_enforced", "seed", "temperature"] for items in attempts.values() for item in items)


# --- C-ORDER ------------------------------------------------------------------------------------------------------------------------------------------------------

def call(server, path, body=None):
    """(status, bytes) of one request to `server`: a POST when `body` is given. An HTTP error is an answer, not an exception."""
    base = server.url[:-len("/v1")]
    request = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), method="GET" if body is None else "POST",
                                     headers={} if body is None else {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def test_c_order_logs_every_request_of_every_server_in_one_sequence_with_the_raw_bytes_get_included():
    with esf.servers(("A", "B")) as s:
        call(s.A, "/v1/models")
        call(s.B, "/v1/models")
        call(s.A, "/v1/chat/completions", {"model": "synthetic-vision", "messages": []})
        call(s.B, "/api/v1/models")
        entries = s.order.since(0)
        assert [(entry[0], entry[1], entry[2], entry[3]) for entry in entries] == [(1, "A", "GET", "/v1/models"), (2, "B", "GET", "/v1/models"),
                                                                                  (3, "A", "POST", "/v1/chat/completions"), (4, "B", "GET", "/api/v1/models")]
        assert entries[2][4] == json.dumps({"model": "synthetic-vision", "messages": []}).encode() and entries[0][4] == b""
        assert [entry[0] for entry in s.order.posts()] == [3] and s.order.method_paths(2, "B") == [("GET", "/api/v1/models")]
        assert s.order.status == {1: 200, 2: 200, 3: 200, 4: 404}  # B has no native API (SC-05-V7's double), A answers the chat.
        assert s.order.mark() == 4


def test_a_started_double_lists_its_models_and_a_is_lm_studio_while_b_is_a_plain_listing_server():
    with esf.servers(("A", "B", "A2", "A3", "N")) as s:
        assert len({server.port for server in s}) == 5
        listed = json.loads(call(s.A, "/api/v1/models")[1])["models"]
        assert {item["key"]: bool(item["loaded_instances"]) for item in listed} == {**{model: False for model in esf.A_MODELS}, "synthetic-reasoner": True, esf.EMBED: True}
        assert [item["type"] for item in listed if item["key"] == esf.EMBED] == ["embedding"]
        assert [item["id"] for item in json.loads(call(s.B, "/v1/models")[1])["data"]] == esf.B_MODELS
        assert json.loads(call(s.B, "/v1/models")[1])["data"][0]["meta"] == esf.B_META
        assert call(s.B, "/api/v1/models")[0] == 404 and call(s.N, "/api/v1/models")[0] == 404 and call(s.N, "/v1/models")[0] == 200
        assert call(s.A, "/api/v0/models/synthetic-vision")[0] == 200 and call(s.B, "/api/v0/models/paddle-ocr-vl")[0] == 404
        assert s.A.native["calls"] == [] and s.A2.native is not None and s.A3.native is not None and s.B.native is None
        assert s.closed.startswith("http://127.0.0.1:") and call_closed(s.closed) is None


def call_closed(url):
    try:
        urllib.request.urlopen(url + "/models", timeout=2)
    except (urllib.error.URLError, OSError):
        return None
    return "answered"


def test_ch5_ports_are_the_fixed_ports_for_a_and_b_only():
    with esf.servers(("A", "B", "A2"), fixed=True) as s:
        assert (s.A.port, s.B.port) == (esf.CH5_PORTS["A"], esf.CH5_PORTS["B"]) and s.A2.port not in esf.CH5_PORTS.values()
        assert s.A.url == f"http://127.0.0.1:{esf.CH5_PORTS['A']}/v1"


def unload(server, model):
    return call(server, "/api/v1/models/unload", {"instance_id": model})


def test_the_fault_knob_fails_one_unload_or_every_unload_with_a_fixed_1000_character_body():
    with esf.servers(("A",)) as s:
        s.A.fail(unload_status=500)  # once
        status, body = unload(s.A, "synthetic-reasoner")
        assert (status, body) == (500, b"E" * 1000) and "synthetic-reasoner" in s.A.native["loaded"]  # nothing was unloaded
        assert unload(s.A, "synthetic-reasoner")[0] == 200 and "synthetic-reasoner" not in s.A.native["loaded"]
        s.A.fail(unload_status=500, once=False)
        assert [unload(s.A, "x")[0] for _ in range(3)] == [500, 500, 500]
        s.A.knob.clear()
        assert unload(s.A, "x")[0] == 200
        assert [s.order.status[entry[0]] for entry in s.order.since(0, "A")] == [500, 200, 500, 500, 500, 200]


def test_the_fault_knob_fails_the_native_listing_but_not_the_plain_one():
    with esf.servers(("A",)) as s:
        s.A.fail(listing_status=500)
        assert call(s.A, "/v1/models")[0] == 200
        assert call(s.A, "/api/v1/models") == (500, b"E" * 1000)
        assert call(s.A, "/api/v1/models")[0] == 200  # once


def test_stop_between_two_cases_leaves_the_server_unreachable_and_a_second_stop_is_harmless():
    with esf.servers(("A", "B")) as s:
        assert call(s.A, "/v1/models")[0] == 200
        s.A.stop()
        with pytest.raises((urllib.error.URLError, OSError)):
            call(s.A, "/v1/models")
        s.A.stop()
        assert call(s.B, "/v1/models")[0] == 200


def test_loaded_over_time_replays_only_the_loads_and_unloads_that_answered_2xx():
    with esf.servers(("A",)) as s:
        s.A.fail(unload_status=500)
        unload(s.A, "synthetic-reasoner")  # fails: still loaded
        call(s.A, "/api/v1/models/load", {"model": "synthetic-vision"})
        unload(s.A, "synthetic-reasoner")
        steps = esf.loaded_over_time(s.order, "A", esf.A_LOADED)
        assert [held for _, held in steps] == [frozenset(esf.A_LOADED), frozenset({*esf.A_LOADED, "synthetic-vision"}), frozenset({"synthetic-vision", esf.EMBED})]
        assert steps[-1][1] == frozenset(s.A.native["loaded"]) and esf.loaded_over_time(s.order, "A", esf.A_LOADED, upto=steps[0][0])[-1][1] == frozenset(esf.A_LOADED)


def test_a_double_serves_the_script_it_is_given():
    with esf.servers(("B",)) as s:
        s.B.state["outputs"] = [vision_answer("hello")]
        status, body = call(s.B, "/v1/chat/completions", {"model": "paddle-ocr-vl", "messages": []})
        assert status == 200 and "hello" in body.decode()


# --- spotting_answer ----------------------------------------------------------------------------------------------------------------------------------------------

LOC = re.compile(r"<\|LOC_(\d+)\|>")
FIRST = esf.TWO_ROWS[0]


def test_the_plain_layout_puts_a_pieces_text_before_its_eight_tokens_and_joins_pieces_with_a_newline():
    reply = esf.spotting_answer(esf.TWO_ROWS)
    lines = reply.split("\n")
    assert len(lines) == 4 and lines[0] == "Bottled Water" + "".join(f"<|LOC_{value}|>" for value in FIRST[1])
    assert [[int(value) for value in LOC.findall(line)] for line in lines] == [box for _, box in esf.TWO_ROWS]
    assert [LOC.sub("", line) for line in lines] == [text for text, _ in esf.TWO_ROWS]
    assert esf.spotting_answer(esf.TWO_ROWS, separator="") == "".join(lines) and "\n" not in esf.spotting_answer(esf.TWO_ROWS, separator="")


def test_the_annotated_layout_pairs_text_and_location_blocks_as_paddlex_writes_them():
    reply = esf.spotting_answer(esf.TWO_ROWS, "annotated")
    assert re.findall(r"<\|TEXT_START\|>(.*?)<\|TEXT_END\|>", reply) == [text for text, _ in esf.TWO_ROWS]
    blocks = re.findall(r"<\|LOC_BEGIN\|>(.*?)<\|LOC_END\|>", reply)
    assert [[int(value) for value in LOC.findall(block)] for block in blocks] == [box for _, box in esf.TWO_ROWS]
    assert reply.count("<|LOC_BEGIN|>") == 4 and not reply.endswith("</s>")


def test_the_markers_layout_is_plain_with_wrapped_token_groups_control_markers_and_a_trailing_end_of_text():
    reply = esf.spotting_answer(esf.TWO_ROWS, "markers")
    assert reply.endswith("</s>") and reply.count("<|LOC_BEGIN|>") == reply.count("<|LOC_END|>") == 4
    assert "<|TEXT_START|>Bottled Water<|TEXT_END|>" in reply and "<|IMAGE_END|>2.50<|IMAGE_END|>" in reply
    assert [[int(value) for value in LOC.findall(group)] for group in re.findall(r"<\|LOC_BEGIN\|>(.*?)<\|LOC_END\|>", reply)] == [box for _, box in esf.TWO_ROWS]


def test_a_piece_may_hold_any_number_of_tokens_or_a_token_that_is_not_an_integer():
    reply = esf.spotting_answer([("Tip", [1, 2, 3, 4, 5, 6, 7]), ("Odd", [1, 2, 3, 4, 5, 6, 7, "x"])])
    assert reply.split("\n")[0].count("<|LOC_") == 7 and reply.split("\n")[1].endswith("<|LOC_x|>")
    with pytest.raises(ValueError):
        esf.spotting_answer(esf.TWO_ROWS, "nope")


# --- FX-SYN, FX-SUB, FX-CFG-TODAY, FX-IMG, FX-MARK and the strip rules ---------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def syn(tmp_path_factory):
    return esf.make_synthetic(tmp_path_factory.mktemp("syn") / "corpus")


def test_fx_sub_is_two_photo_receipts_in_arrival_order_and_optionally_a_text_pdf(syn, tmp_path):
    c1, c2, c3 = esf.sub_cases(syn)
    cases = {case.id: case for case in syn.cases(("admitted",), "all")}
    assert [cases[case].info.source_kind for case in (c1, c2, c3)] == ["scan", "scan", "native_pdf"] and cases[c1].info.document_type == cases[c2].info.document_type == "receipt"
    assert [case.id for case in syn.cases(("admitted",), "all")].index(c1) < [case.id for case in syn.cases(("admitted",), "all")].index(c2)
    two = esf.make_sub(syn.root, tmp_path / "two")
    three = esf.make_sub(syn.root, tmp_path / "three", with_pdf=True)
    assert [case.id for case in two.cases(("admitted",), "all")] == [c1, c2] and {case.id for case in three.cases(("admitted",), "all")} == {c1, c2, c3}
    assert two.synthetic and esf.sub_cases(two)[2] is None


def test_fx_cfg_today_is_todays_models_toml_with_only_the_server_url_changed(tmp_path):
    path = esf.config_today(tmp_path / "models.toml", "http://127.0.0.1:4321/v1")
    today = esf.EVALS_TOML.read_text(encoding="utf-8")
    assert path.read_text(encoding="utf-8") == today.replace('base_url = "http://127.0.0.1:1234/v1"', 'base_url = "http://127.0.0.1:4321/v1"', 1)


def test_fx_img_draws_each_boundary_size_and_is_the_same_bytes_twice(tmp_path):
    from PIL import Image
    first = esf.make_images(tmp_path / "one")
    second = esf.make_images(tmp_path / "two")
    assert list(first) == esf.IMAGE_SIZES and {(600, 1200), (1600, 900), (4000, 3000), (1499, 1499), (1500, 1000), (1499, 1500)} == set(first)
    for size, path in first.items():
        with Image.open(path) as image:
            assert image.size == size
        assert path.read_bytes() == second[size].read_bytes()


def test_the_marker_helpers_find_a_private_marker_in_utf8_or_json_escaped_form():
    mark = esf.marker("c1", "spot", 3)
    assert mark == "PRIVATE-c1-spot-3"
    assert esf.markers_in(f"x {mark} y".encode()) == [mark] and not esf.no_markers(json.dumps({"k": mark}), [mark]) and esf.no_markers("clean", [mark])
    assert esf.MARK_DIRECTORY == "corpus-PRIVATE-PATH-7"


def test_the_strip_rules_drop_ids_times_latencies_and_fingerprints_and_mask_ports():
    value = {"run_id": "20260101T000000000000Z-abcdef", "started_at": "t", "git": "g", "latency_s": 1.5, "wall_seconds": 2, "keep": "http://127.0.0.1:5555/v1 run 20260101T000000000000Z-abcdef",
             "identity": {"fingerprint": "f" * 64, "model": "m"}, "total_ms": 3}
    assert esf.strip(value) == {"keep": "http://127.0.0.1:PORT/v1 run <run>", "identity": {"fingerprint": "<fp>", "model": "m"}}
    kept = esf.keep(value)
    assert kept["run_id"] == "20260101T000000000000Z-000000" and kept["latency_s"] == 0.0 and kept["wall_seconds"] == 0 and kept["identity"]["fingerprint"] == "0" * 64 and kept["git"] == "unknown"
    assert esf.hash_images(b'{"url": "data:image/png;base64,aGk="}') == '{"url": "sha256:8f434346648f6b96df89dda901c5176b10a6d83961dd3c1ac88b59b2dc327aa4"}'
