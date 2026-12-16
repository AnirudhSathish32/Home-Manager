"""One generative model resident at a time: eject the others, then load the target.

Every scan runs a vision model and then a reasoning model. With LM Studio's JIT
loading alone, the second model loads while the first is still resident and VRAM
overflows. Before each chat request this asks LM Studio's native REST API (off the
/v1 prefix) what is loaded, unloads every other LLM/VLM and loads the target.
Embedding models are left alone. Only loopback servers are managed: a family GPU
computer owns residency for the requests it relays.
"""

from contextlib import contextmanager
import http.client
import logging
import threading
from types import SimpleNamespace
from urllib.parse import urlsplit

from .model_client import ModelHTTPError, get_json, is_remote, post_json
from .model_stream import IDLE_SECONDS

log = logging.getLogger(__name__)

# The GPU host relay answers its listing with this marker: it manages residency itself.
MANAGED_MARKER = "home-manager-gpu-host"
EMBEDDING_TYPES = {"embedding", "embeddings"}
UNSUPPORTED_HINT = ("This LM Studio cannot load and unload models through its API, so two models may stay loaded at once. "
                    "Update LM Studio, or turn on \"JIT models auto-evict\" in its Developer settings.")

_lock = threading.Lock()  # Process-wide: one residency change at a time, whichever queue asks.
_unsupported = set()  # Loopback servers without the native load/unload API; JIT loading is used as before.
_settings = {"enabled": True}
# Eval runs only (docs/evals.md "Model servers"): process-wide like vision.reading_format. `_scope_lock` is held for a whole `empty_before` block; `_state_lock` only guards
# `_emptying`, the one thing ensure_loaded reads, so a worker never waits on the scope lock (the runner's thread holds it while it waits for the worker).
_state_lock = threading.Lock()
_scope_lock = threading.RLock()
_emptying = None


def configure(enabled):
    _settings["enabled"] = bool(enabled)


def hint():
    """A one-time note for the settings page when a server lacked the load/unload API."""
    return UNSUPPORTED_HINT if _settings["enabled"] and _unsupported else None


def loaded_models(config):
    """[{key, instance_id, type}] for every loaded instance, or None when the native API is missing.

    LM Studio's GET /api/v1/models lists every downloaded model with its loaded instances.
    Parsed defensively: a model's key may be "key" or "id", an instance's id "id" or "instance_id".
    """
    try:
        listing = get_json(config, "/api/v1/models")
    except ModelHTTPError as exc:
        if exc.status in (404, 405, 501):
            return None
        raise
    if not isinstance(listing, dict):
        return None
    if listing.get("managed_by") == MANAGED_MARKER:
        return MANAGED_MARKER
    models = listing.get("models")
    if not isinstance(models, list):
        return None
    loaded = []
    for item in models:
        if not isinstance(item, dict):
            continue
        key = item.get("key") or item.get("id")
        for instance in item.get("loaded_instances") or []:
            if isinstance(instance, dict) and isinstance(key, str):
                loaded.append({"key": key, "instance_id": instance.get("id") or instance.get("instance_id") or key,
                               "type": str(item.get("type") or "llm").lower()})
    return loaded


class Emptying:
    """One eval scope's emptying of LM Studio before requests to `openai` servers. `failure` is the fixed text of the first failure (never a server body), sticky for the scope."""

    def __init__(self, openai_urls, lmstudio_urls):
        self.openai = frozenset(urlsplit(url).netloc for url in openai_urls)
        self.lmstudio = list(lmstudio_urls)
        self.failure = None

    def empty(self, work, openai_url=None):
        """Unload every loaded generative model of each LM Studio server, in order, or raise ValueError(self.failure). Nothing here reads or writes `_unsupported`: a server
        without the native API fails every time."""
        if self.failure is not None:
            raise ValueError(self.failure)
        with _lock:
            for url in self.lmstudio:
                reason = self._empty_one(url, work)
                if reason:
                    target = openai_url or "an openai server"
                    self.failure = f"LM Studio at {url} could not be emptied before a request to {target}: {reason}."
                    raise ValueError(self.failure)

    def _empty_one(self, url, work):
        """None when `url` holds no generative model afterwards, else the reason it could not be emptied."""
        server = SimpleNamespace(base_url=url, model="")
        try:
            loaded = loaded_models(server)
        except ModelHTTPError as exc:
            return f"its model listing failed (HTTP {exc.status})"
        except (OSError, ValueError, http.client.HTTPException):
            return "it did not answer"
        if loaded is None or loaded == MANAGED_MARKER:
            return "it has no load/unload API"
        for item in loaded:
            if item["type"] in EMBEDDING_TYPES:
                continue
            work.check()
            work.report({"stage": "unloading_model", "characters": 0, "elapsed_seconds": 0})
            try:
                post_json(server, "/api/v1/models/unload", {"instance_id": item["instance_id"]})
            except ModelHTTPError as exc:
                return f"it refused to unload a model (HTTP {exc.status})"
            except (OSError, ValueError, http.client.HTTPException):
                return "it did not answer"
        return None


@contextmanager
def empty_before(openai_urls, lmstudio_urls):
    """Eval runs only: inside the block, a request to a server in `openai_urls` first empties every server in `lmstudio_urls`, and nothing is loaded on, unloaded from or
    probed on the `openai` server. Yields the Emptying (`failure`). With no `openai_urls` it changes nothing. Scopes in different threads take turns; threads started
    inside the block see it."""
    global _emptying
    scope = Emptying(openai_urls, lmstudio_urls)
    with _scope_lock:
        with _state_lock:
            previous, _emptying = _emptying, scope
        try:
            yield scope
        finally:
            with _state_lock:
                _emptying = previous


def empty_for(config, work):
    """Eval runs only: inside an `empty_before` scope that names `config`'s server as `openai`, empty the LM Studio servers again (a retry of a request is a request, FR-04).
    Outside such a scope it does nothing and asks no server."""
    with _state_lock:
        scope = _emptying
    if scope is not None and urlsplit(config.base_url).netloc in scope.openai:
        scope.empty(work, config.base_url)


def ensure_loaded(config, work):
    """Make config.model the only loaded generative model on a loopback server."""
    with _state_lock:
        scope = _emptying
    if scope is not None and urlsplit(config.base_url).netloc in scope.openai:
        scope.empty(work, config.base_url)
        return
    if not _settings["enabled"] or not config.model or is_remote(config):
        return
    server = urlsplit(config.base_url).netloc
    with _lock:
        if server in _unsupported:
            return
        try:
            loaded = loaded_models(config)  # One cheap GET per request: the user may change models in LM Studio by hand.
        except (OSError, ValueError, http.client.HTTPException):
            return  # The chat request reports an unreachable server in the usual words.
        if loaded == MANAGED_MARKER:
            return
        if loaded is None:
            log.warning("Model server %s has no load/unload API; relying on JIT loading.", server)
            _unsupported.add(server)
            return
        generative = [item for item in loaded if item["type"] not in EMBEDDING_TYPES]
        if [item["key"] for item in generative] == [config.model]:
            return
        try:
            for item in generative:
                if item["key"] != config.model:
                    work.check()
                    work.report({"stage": "unloading_model", "characters": 0, "elapsed_seconds": 0})
                    post_json(config, "/api/v1/models/unload", {"instance_id": item["instance_id"]})
            if not any(item["key"] == config.model for item in generative):
                work.check()
                work.report({"stage": "loading_model", "characters": 0, "elapsed_seconds": 0})
                post_json(config, "/api/v1/models/load", {"model": config.model}, timeout=IDLE_SECONDS)
        except (OSError, http.client.HTTPException) as exc:
            raise ValueError("The model server stopped responding while switching models. Check LM Studio, then try again.") from exc
