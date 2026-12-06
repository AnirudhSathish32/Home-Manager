"""Two readings at the same time (specs/reading-stages: SC-20, SC-20-V1, FR-23, FR-10; OD-6, OD-7).

Two runs read on two threads against one model double. Each writes raw replies and its stage record only inside its own run folder, and neither sees, overwrites or removes the other's
files. The model's `response_gate` holds both vision requests until both have arrived (`Gate`), then gives the replies in arrival order, one at a time, so which run gets which stub is
known; every wait has a 10 s timeout and nothing synchronises with a sleep.
"""

import collections
import contextlib
import hashlib
import json
from pathlib import Path

import pytest

from home_manager.core.jobs import Work
from home_manager.documents import reading_stages
from home_manager.documents.receipt_service import ReceiptService
from reading_format_fixtures import INPUT_FILES
import reading_stages_fixtures as rsf
from reading_stages_fixtures import Gate, Served, Thread
from test_reading_stages import CH3, RECORD, REPLIES, REPLY, check_photo_entry, check_record, gone

BAD_BAD = "Model output did not contain valid full text after a text-only retry."


@pytest.fixture
def base():
    return rsf.baseline()


def snapshot(folder):
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(Path(folder).rglob("*")) if path.is_file()}


def observe_removals(monkeypatch):
    """Every removal of a reply or record that is tried (the file is not kept from being removed), by path."""
    real, calls = Path.unlink, collections.Counter()

    def unlink(self, missing_ok=False):
        if reading_stages.OWN_FILE.fullmatch(self.name):
            calls[self] += 1
        return real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    return calls


@contextlib.contextmanager
def two_readings(base, model, replies):
    """PH-1 (run 1) and PH-2 (run 2) read on two threads, run 1's request first, both held at the model until the test admits them.
    `replies`: the model's replies in arrival order. Yields (store, service, [run 1, run 2], [thread 1, thread 2], gate); the gate is opened and both threads joined however the block ends."""
    with base.library() as (store, root):
        first = base.add_document(store, "ph1.png", INPUT_FILES["receipt.png"])
        texts, indents = rsf.write_ph2(root / "ph2.png")
        second = base.add_document(store, "ph2.png", root / "ph2.png")
        service = ReceiptService(store)
        base.reset(model)
        gate = Gate()
        model["raw_outputs"], model["response_gate"] = Served(gate, replies(texts, indents)), gate
        runs = [service.enqueue(document["id"], vision=model["config"])[0] for document in (first, second)]
        threads = [Thread(f"reading-{number}", lambda run_id=run_id: service.run(run_id, Work.detached())) for number, run_id in enumerate(runs, 1)]
        try:
            threads[0].start()
            gate.wait_arrived(1)
            threads[1].start()
            gate.wait_arrived(2)
            assert reading_stages.ACTIVE.snapshot() == frozenset(runs), "both readings are active in this process while they are held at the model"
            yield store, service, runs, threads, gate
        finally:
            gate.admit(10**6)
            for thread in threads:
                thread.join(rsf.WAIT)
        assert not [thread for thread in threads if thread.is_alive()]
        assert reading_stages.ACTIVE.snapshot() == frozenset()


def stripped_capture(base, model, service, run_id):
    got = json.loads(json.dumps(base.plain(base.capture_reading(service.store, service, run_id, model))))
    return got, got.pop("folder"), got.pop("vision_requests")


def same_as_ch3_but_requests(base, model, service, run_id, case, new):
    """C-SAME and C-FOLDER for one of two concurrent readings: everything of the characterization except the request list (the model saw both readings' requests)."""
    got, folder, _ = stripped_capture(base, model, service, run_id)
    want = json.loads(json.dumps(CH3[case]))
    expected = want.pop("folder")
    want.pop("vision_requests"), want.pop("requests_made", None), want.pop("record", None)
    assert {name: size for name, size in folder.items() if name not in new} == expected and sorted(set(folder) - set(expected)) == sorted(new)
    assert got == want


def requests_equal(base, model, service, run_id, cases):
    """The model got exactly the requests the characterization has for these cases (in any order: the two readings ask together)."""
    _, _, requests = stripped_capture(base, model, service, run_id)
    want = [request for case in cases for request in CH3[case]["vision_requests"]]
    assert sorted(json.dumps(item, sort_keys=True) for item in requests) == sorted(json.dumps(item, sort_keys=True) for item in want)


def first_line(service, run_id):
    return service.get(run_id)["result"]["lines"][0]["text"]


def test_sc20_two_readings_at_the_same_time_each_keep_their_own_reply_and_record(base, local_model, monkeypatch):
    removals = observe_removals(monkeypatch)
    ph2_stub = {}

    def replies(texts, indents):
        ph2_stub["reply"] = rsf.ph2_reply(texts, indents)
        return [REPLIES["R-MAIN"], ph2_stub["reply"]]  # run 1's request is the first to arrive, run 2's the second

    with two_readings(base, local_model, replies) as (store, service, runs, threads, gate):
        gate.admit(1)
        gate.wait_served(1)
        gate.admit(2)
        gate.wait_served(2)
        assert [thread.finish() for thread in threads] == [None, None]
        one, two = runs
        assert [service.get(run_id)["status"] for run_id in runs] == ["succeeded", "succeeded"]
        for run_id in runs:
            assert sorted(path.name for path in service.folder(run_id).iterdir() if path.is_file()) == sorted(["prepared.json", "preview.png", "result.json", REPLY, RECORD])
        # Each folder holds one reply, one of the two stubs, and the two folders hold different ones; the reply carries the marker its own result_json line 1 carries.
        bodies = {run_id: (service.folder(run_id) / REPLY).read_bytes() for run_id in runs}
        assert bodies[one] == REPLIES["R-MAIN"].encode("utf-8") and bodies[two] == ph2_stub["reply"].encode("utf-8") and bodies[one] != bodies[two]
        for run_id in runs:
            assert first_line(service, run_id).encode("utf-8") in bodies[run_id]
            [item] = reading_stages.raw_replies(store, run_id)
            assert (item["page"], item["region"], item["attempt"], item["bytes"]) == (1, None, "main", bodies[run_id])
            found = reading_stages.record(store, run_id)
            check_record(found, run_id, ["photo"])
            check_photo_entry(found["pages"][0], "main")
        assert first_line(service, one) == rsf.line_marker("PH1") and first_line(service, two) == rsf.line_marker("PH2")
        # Both result_json equal their goldens; neither folder holds the other's markers.
        same_as_ch3_but_requests(base, local_model, service, one, "PH-1/R-MAIN", new=(REPLY, RECORD))
        same_as_ch3_but_requests(base, local_model, service, two, "PH-2", new=(REPLY, RECORD))
        requests_equal(base, local_model, service, one, ["PH-1/R-MAIN", "PH-2"])
        for run_id, other in ((one, "PH2"), (two, "PH1")):
            for path in service.folder(run_id).iterdir():
                assert f"ZQX-RAW-{other}".encode() not in path.read_bytes() and f"ZQX-LINE-{other}".encode() not in path.read_bytes(), path.name
        assert not removals, "neither reading removed a file of its own or the other's"


def test_sc20_v1_a_reading_that_fails_removes_its_own_files_and_never_touches_the_others(base, local_model, monkeypatch):
    removals = observe_removals(monkeypatch)
    ph2_stub = {}

    def replies(texts, indents):
        ph2_stub["reply"] = rsf.ph2_reply(texts, indents)
        # Arrival order: run 1's main request (R-BAD), run 2's request (valid), run 1's rescue request (R-BAD again).
        return [REPLIES["R-BAD"], ph2_stub["reply"], REPLIES["R-BAD"]]

    with two_readings(base, local_model, replies) as (store, service, runs, threads, gate):
        one, two = runs
        gate.admit(1)
        gate.wait_served(1)
        gate.admit(2)
        gate.wait_served(2)
        assert threads[1].finish() is None and service.get(two)["status"] == "succeeded"
        kept = snapshot(service.folder(two))
        assert {REPLY, RECORD} <= set(kept)
        gate.admit(3)  # run 1's rescue request: it fails and its own handler removes its files
        gate.wait_served(3)
        assert threads[0].finish() is None
        row = service.get(one)
        assert (row["status"], row["error"]) == ("failed", BAD_BAD)
        gone(service, one, store, "PH-1/R-BAD+R-BAD", base, local_model)
        assert snapshot(service.folder(two)) == kept, "run 2's files are never touched"
        assert [item["bytes"] for item in reading_stages.raw_replies(store, two)] == [ph2_stub["reply"].encode("utf-8")]
        check_record(reading_stages.record(store, two), two, ["photo"])
        same_as_ch3_but_requests(base, local_model, service, two, "PH-2", new=(REPLY, RECORD))
        assert {path.parent for path in removals} <= {service.folder(one)}, "only run 1's handler removed anything, and only in run 1's folder"


def test_active_run_registers_a_run_for_the_block_and_removes_it_however_the_block_ends():
    assert reading_stages.ACTIVE.snapshot() == frozenset()
    with reading_stages.active_run("a" * 32):
        assert reading_stages.ACTIVE.snapshot() == frozenset({"a" * 32})
        with reading_stages.active_run("b" * 32):
            assert reading_stages.ACTIVE.snapshot() == frozenset({"a" * 32, "b" * 32})
        assert reading_stages.ACTIVE.snapshot() == frozenset({"a" * 32})
    assert reading_stages.ACTIVE.snapshot() == frozenset()
    with pytest.raises(rsf.Crash):
        with reading_stages.active_run("c" * 32):
            raise rsf.Crash("a crash that no handler catches")
    assert reading_stages.ACTIVE.snapshot() == frozenset()


def test_the_active_set_is_seen_from_every_thread():
    seen = []
    with reading_stages.active_run("d" * 32):
        thread = Thread("looker", lambda: seen.append(reading_stages.ACTIVE.snapshot()))
        thread.start()
        assert thread.finish() is None
    assert seen == [frozenset({"d" * 32})] and reading_stages.ACTIVE.snapshot() == frozenset()
