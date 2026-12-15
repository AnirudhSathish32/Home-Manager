"""The model servers of an eval run: which server each role of each candidate is called on, and the dry-run lines that say so (docs/evals.md "Model servers").

A candidate's vision and reasoning models each have a role server, a (URL, provider) pair: the URL defaults to the run's `[server] base_url` and the provider to
`lmstudio`; `openai` is any other OpenAI-compatible loopback server. Pure functions over the candidate dicts `evals.run.load_config` returns. This module reads no
server and sends nothing; evals/run.py imports it, so it never imports evals/run.py.
"""

from urllib.parse import urlsplit

from home_manager.models.model_client import DEFAULT_TEMPERATURE
from home_manager.models.vision import DEFAULT_FORMAT, endpoint_url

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
