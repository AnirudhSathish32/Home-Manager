"""Code review round 1 of specs/eval-model-servers (SL-12), R-2: a retry of a completion is a request, so FR-04's emptying runs before it too.

Synthetic data and loopback doubles only (tests/eval_server_fixtures.py); nothing installs the process-wide network guard.
"""

import json

import eval_server_fixtures as esf
from home_manager.core.jobs import Work
from home_manager.models import model_client, residency
from home_manager.models.vision import VisionConfig

UNLOAD, CHAT = "/api/v1/models/unload", "/v1/chat/completions"


def truncated_then_valid(b):
    """B's first reply ends on the output budget (`length`), its second is a complete answer."""
    b.state["raw_outputs"] = ['{"partial', '{"ok": true}']
    b.state["finish_reasons"] = ["length", "stop"]


def payload():
    return {"model": "paddle-ocr-vl", "messages": [{"role": "user", "content": "read"}], "max_tokens": 100}


def test_sl12_r2_a_budget_retry_to_an_openai_server_empties_lm_studio_again_before_the_second_chat(monkeypatch):
    with esf.servers(("A", "B")) as s:
        truncated_then_valid(s.B)
        real = model_client._exchange
        calls = []

        def loading_between(*args, **kwargs):
            """A model gets loaded on A (as a user or a JIT load would) right after B's first exchange ends."""
            try:
                return real(*args, **kwargs)
            finally:
                calls.append(1)
                if len(calls) == 1:
                    s.A.state["native"]["loaded"].add("synthetic-vision")

        monkeypatch.setattr(model_client, "_exchange", loading_between)
        config = VisionConfig(base_url=s.B.url, model="paddle-ocr-vl")
        with residency.empty_before([s.B.url], [s.A.url]):
            model_client.request_completion(config, payload(), Work.detached())
        chats = s.order.posts(0, "B")
        assert len(chats) == 2 and len(calls) == 2  # The budget retry happened.
        unloads = [(entry[0], json.loads(entry[4])["instance_id"]) for entry in s.order.since(0, "A") if entry[3] == UNLOAD]
        assert [model for _, model in unloads] == ["synthetic-reasoner", "synthetic-vision"]
        assert unloads[0][0] < chats[0][0] < unloads[1][0] < chats[1][0]  # The model loaded after the first chat is unloaded before the second.
        assert s.order.method_paths(0, "B") == [("POST", CHAT), ("POST", CHAT)]  # Nothing LM Studio-ish is ever asked of B.


def test_sl12_r2_outside_a_scope_the_same_retry_asks_the_server_once_as_it_always_did(monkeypatch):
    with esf.servers(("A",)) as s:
        s.A.state["raw_outputs"] = ['{"partial', '{"ok": true}']
        s.A.state["finish_reasons"] = ["length", "stop"]
        config = VisionConfig(base_url=s.A.url, model="synthetic-reasoner")
        model_client.request_completion(config, payload() | {"model": "synthetic-reasoner"}, Work.detached())
        # `ensure_loaded` asked once (the model was already the only generative one): one listing, then the two chats, and no unload.
        assert s.order.method_paths() == [("GET", "/api/v1/models"), ("POST", CHAT), ("POST", CHAT)]
        residency.empty_for(config, Work.detached())  # No scope: it does nothing.
        assert len(s.order.since()) == 3
