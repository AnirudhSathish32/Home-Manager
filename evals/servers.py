"""The model servers of an eval run: which server each role of each candidate is called on, and the dry-run lines that say so (docs/evals.md "Model servers").

A candidate's vision and reasoning models each have a role server, a (URL, provider) pair: the URL defaults to the run's `[server] base_url` and the provider to
`lmstudio`; `openai` is any other OpenAI-compatible loopback server. Pure functions over the candidate dicts `evals.run.load_config` returns. This module reads no
server and sends nothing; evals/run.py imports it, so it never imports evals/run.py.
"""

from contextlib import contextmanager
from urllib.parse import urlsplit

from home_manager.documents.reasoning import ReasoningConfig
from home_manager.models.model_client import DEFAULT_TEMPERATURE, check_connection, eval_requests, model_identity
from home_manager.models.residency import empty_before
from home_manager.models.vision import DEFAULT_FORMAT, VisionConfig, _scope_lock, endpoint_url, reading_format

from .guard import GuardError, check_server

ROLES = ("vision", "reasoning")
PROVIDERS = ("lmstudio", "openai")
# The candidate keys a config may set beyond today's ones (specs/eval-model-servers FR-01, FR-07, FR-08, FR-09).
SERVER_KEYS = tuple(f"{role}_{key}" for role in ROLES for key in ("url", "provider", "thinking")) + ("temperature", "reading_format")
NO_SCHEMA = "@no-schema"


def netloc(url):
    """`host:port` of an eval server URL, the key the residency code and the one-URL-one-provider check use (so `…/v1/` and `…/v1` are one server); None when
    `endpoint_url` refuses the value, which the guard then reports as it does today."""
    if not isinstance(url, str):
        return None
    try:
        return urlsplit(endpoint_url(url)).netloc
    except ValueError:
        return None


def tidy(url):
    """The URL `endpoint_url` accepts, else the value as it is."""
    try:
        return endpoint_url(url)
    except (ValueError, AttributeError):
        return url


def role_url(candidate, role, base_url):
    """The URL the candidate's `role` model is called on: its own `<role>_url`, else the run's `[server] base_url`."""
    return candidate.get(f"{role}_url", base_url)


def role_server(candidate, role, base_url):
    """(URL, provider) the candidate's `role` model is called on."""
    return role_url(candidate, role, base_url), candidate.get(f"{role}_provider", "lmstudio")


def named_roles(candidate):
    """The roles that name a model: the others call nothing, so they have no server."""
    return [role for role in ROLES if candidate.get(role)]


def lmstudio_servers(config, candidates, calls_decisions=False):
    """The LM Studio servers of a run, as URLs in a fixed order, each server once (specs/eval-model-servers "Terms"): `[server] base_url` (always LM Studio,
    whether or not a role uses it), then each distinct `lmstudio` role URL, then each `lmstudio` decision URL when the run calls its decision models."""
    found = {}

    def add(url):
        found.setdefault(netloc(url) or url, tidy(url))

    add(config["base_url"])
    for candidate in candidates:
        for role in named_roles(candidate):
            url, provider = role_server(candidate, role, config["base_url"])
            if provider == "lmstudio":
                add(url)
    if calls_decisions:
        for candidate in candidates:
            if candidate.get("decision") and candidate.get("decision_provider", "lmstudio") == "lmstudio":
                add(candidate.get("decision_url", config["base_url"]))
    return list(found.values())


def openai_servers(candidates):
    """The URLs of the `openai` role servers of a run, each once, in candidate order (vision then reasoning)."""
    found = {}
    for candidate in candidates:
        for role in named_roles(candidate):
            if candidate.get(f"{role}_provider") == "openai" and f"{role}_url" in candidate:
                found.setdefault(netloc(candidate[f"{role}_url"]) or candidate[f"{role}_url"], tidy(candidate[f"{role}_url"]))
    return list(found.values())


# --- The scope of one case (specs/eval-model-servers FR-04, FR-05, FR-07) ------------------------------------------------------------------------------------------------

def pick_thinking(candidate):
    """The `template_kwargs` callable of `model_client.eval_requests` for `candidate`: a vision config gets `{"enable_thinking": <vision_thinking>}`, a reasoning config (and so a
    reviewer, a subclass of it) `{"enable_thinking": <reasoning_thinking>}`, each None when the candidate does not set it, so an unset request body is today's (FR-07)."""
    def pick(config):
        key = "vision_thinking" if isinstance(config, VisionConfig) else "reasoning_thinking" if isinstance(config, ReasoningConfig) else None
        value = candidate.get(key) if key else None
        return {"enable_thinking": value} if isinstance(value, bool) else None
    return pick


@contextmanager
def case_scope(candidate, lmstudio=(), openai=()):
    """What one case of `candidate` runs inside (docs/evals.md "Model servers"), entered in this fixed order so two threads never hold them crosswise: the candidate's reading
    format (when it has none, the format lock is still held and the format stays as the caller's scope set it, so a case never reads under another thread's format while it waits), the request settings (thinking, and `openai` servers that must see no LM Studio request), then the emptying of `lmstudio` before any request to an
    `openai` server. Yields the `Emptying`: its `failure` is set when LM Studio could not be emptied, and the case is then `load_fail`. With no `openai` server the last is a no-op."""
    own = candidate.get("reading_format")
    # A case with no format of its own still holds the format lock, but leaves the format as its thread's enclosing scope (or the default) set it, so a test or caller
    # that wraps `run_one` in its own `reading_format` is respected and no other thread's `reading_format` block can change the format under the case (docs/evals.md "Model servers").
    with reading_format(own) if own else _scope_lock:
        with eval_requests(pick_thinking(candidate), plain_servers=list(openai)), empty_before(list(openai), list(lmstudio)) as emptying:
            yield emptying


# --- The guard, identity and run.json entries (specs/eval-model-servers FR-02, FR-06) ------------------------------------------------------------------------------

BASE_URL_LABEL = "[server] base_url"


def check_servers(config, candidates, judge="", decision_urls=(), probe=True, check=check_server):
    """The guard of a run, before any run folder or model request (specs/eval-model-servers FR-02; docs/evals.md "Model servers"): every distinct role server, `[server] base_url`
    (whether or not a role uses it, with the judge's model when there is one) and each called decision URL goes through `check_server` (loopback, not the relay's port, not the
    relay by probe), then each model is checked listed on its own role server. Returns the checked `[server] base_url`.

    A refusal is a GuardError or ValueError whose message starts `<role> server <url>:` (role `vision`, `reasoning`, `decision` or `[server] base_url`) and holds no case or
    document. Listings are asked only of role servers, so a `[server] base_url` no role uses is not asked for a model. `check` is the guard (evals.guard.check_server)."""
    found = {}  # netloc -> {"url", "label", "models": {model: role}}

    def server(url, label):
        return found.setdefault(netloc(url) or url, {"url": tidy(url), "label": label, "models": {}})

    server(config["base_url"], BASE_URL_LABEL)["models"].update({judge: "judge"} if judge else {})
    for candidate in candidates:
        for role in named_roles(candidate):
            server(role_url(candidate, role, config["base_url"]), role)["models"].setdefault(candidate[role], role)
    for url in decision_urls:
        server(url, "decision")
    for entry in found.values():
        try:
            entry["url"] = check(entry["url"], list(entry["models"]), probe=probe)
        except GuardError as exc:
            raise GuardError(f"{entry['label']} server {entry['url']}: {exc}") from None
    for entry in found.values():
        for model, role in entry["models"].items():
            state = check_connection(VisionConfig(base_url=entry["url"], model=model))
            if not state["model_listed"]:
                raise ValueError(f"{role} server {entry['url']}: {model}: {state['problem']}")
    return found[netloc(config["base_url"]) or config["base_url"]]["url"]


def identity(url, provider, model):
    """The model's server-reported identity, with the metadata worth reporting; unknown when the server does not say (run.json `identity.<role>`, docs/evals.md "Model servers").

    `lmstudio`: the listing's fingerprint, and quantization, architecture and context length from LM Studio's own details. `openai`: the fingerprint of the listing entry, whose
    reported fields are kept as `reported`; `quantization` and `context_length` are the entry's `meta.ftype` and `meta.n_ctx` when it has them, `architecture` is always
    `unknown` (llama-server's is a modality list), and LM Studio's `/api/v0` is never asked of the server (FR-04, FR-06)."""
    if provider == "openai":
        with eval_requests(plain_servers=[url]):
            fingerprint, metadata = model_identity(VisionConfig(base_url=url, model=model))
        reported = metadata.get("listing") or {}
        meta = reported.get("meta") if isinstance(reported.get("meta"), dict) else {}
        quantization, context = meta.get("ftype"), meta.get("n_ctx")
        return {"model": model, "fingerprint": fingerprint or "unknown", "quantization": quantization if isinstance(quantization, str) and quantization else "unknown",
                "architecture": "unknown",
                "context_length": context if isinstance(context, int) and not isinstance(context, bool) and context > 0 else "unknown", "reported": reported}
    fingerprint, metadata = model_identity(VisionConfig(base_url=url, model=model))
    details = metadata.get("details") or {}
    return {"model": model, "fingerprint": fingerprint or "unknown", "quantization": str(details.get("quantization") or "unknown"),
            "architecture": str(details.get("arch") or "unknown"), "context_length": details.get("max_context_length") or "unknown"}


def roles_entry(candidate, base_url):
    """run.json `roles` of a candidate: for each role that names a model, its server `url` and `provider` and its `thinking` setting (true, false, or None when unset)."""
    return {role: {"url": tidy(url), "provider": provider, "thinking": candidate.get(f"{role}_thinking")}
            for role in named_roles(candidate) for url, provider in [role_server(candidate, role, base_url)]}


# --- Dry-run lines (specs/eval-model-servers FR-18, FR-10) --------------------------------------------------------------------------------------------------------

def own_format(candidate, own_formats):
    """True when the candidate's `reading_format` came from the config, not from `--formats`: its name (less a schema variant's suffix) is one of the configured
    candidates that set one. `own_formats` holds those names."""
    name = candidate["name"]
    return bool(candidate.get("reading_format")) and (name.removesuffix(NO_SCHEMA) in own_formats)


def sets_server_keys(candidate, own_formats):
    """True when the candidate sets any key of FR-01, FR-07, FR-08 or FR-09 itself (a `--formats` variant's format is not one)."""
    keys = [key for key in SERVER_KEYS if key in candidate and (key != "reading_format" or own_format(candidate, own_formats))]
    return bool(keys)


def candidate_line(candidate, config, base_url, own_formats):
    """`  <name>: vision <url> (<provider>), reasoning <url> (<provider>); reading format <fmt>[; thinking vision off, reasoning on][; temperature <t>]`, or None
    for a candidate that sets none of the new keys (so a config without them prints today's lines and no more). Each part is for the roles that name a model; the
    format is for a candidate that reads images; the temperature only when it differs from the run's."""
    if not sets_server_keys(candidate, own_formats):
        return None
    roles = named_roles(candidate)
    servers = ", ".join(f"{role} {url} ({provider})" for role in roles for url, provider in [role_server(candidate, role, base_url)])
    parts = [servers] if servers else []
    if "vision" in roles:
        parts.append(f"reading format {candidate.get('reading_format', DEFAULT_FORMAT)}")
    thinking = [f"{role} {'on' if candidate[f'{role}_thinking'] else 'off'}" for role in roles if candidate.get(f"{role}_thinking") is not None]
    if thinking:
        parts.append("thinking " + ", ".join(thinking))
    if "temperature" in candidate and candidate["temperature"] != (config.get("sampling") or {}).get("temperature", DEFAULT_TEMPERATURE):
        parts.append(f"temperature {candidate['temperature']}")
    return f"  {candidate['name']}: " + "; ".join(parts)


def server_lines(config, candidates, base_url, own_formats, calls_decisions=False, compare_schema=False):
    """The lines a dry run prints after every other line: one for each candidate that sets a new key, one for each LM Studio server that is emptied before a request
    to an `openai` server, and, with `--compare-schema`, one for each spotting candidate saying it has no schema variant."""
    lines = [line for candidate in candidates if (line := candidate_line(candidate, config, base_url, own_formats))]
    openai = openai_servers(candidates)
    if openai:
        lines += [f"  LM Studio at {url} is emptied before every request to {', '.join(openai)}."
                  for url in lmstudio_servers({**config, "base_url": base_url}, candidates, calls_decisions)]
    if compare_schema:
        lines += [f"  {candidate['name']}: no {candidate['name']}{NO_SCHEMA} variant: spotting sends no schema."
                  for candidate in candidates if candidate.get("reading_format") == "spotting"]
    return lines
