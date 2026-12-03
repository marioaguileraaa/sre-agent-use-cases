"""Validate code citations from a single approved native checkout. No network, Git client or source execution."""
import json
import re
from datetime import datetime

CODE_CONTEXT_MAX_BYTES = 128 * 1024

CODE_CONTEXT_MAX_LINE = 524288

AGENT_CODE_MAX_BYTES = 16 * 1024

AGENT_CODE_HANDLING = ("calls_http", "propagates_failure", "handles_timeout", "bounded_retry",
                       "returns_partial", "records_result", "no_handling_verified")

_CC_LANGUAGES = {
    "py": "python", "cs": "csharp", "js": "javascript", "mjs": "javascript",
    "cjs": "javascript", "ts": "typescript", "ps1": "powershell", "java": "java",
}

_CC_DEVICE = r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])"

_CC_PRIVATE_IDENTIFIER = re.compile(
    r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|(?:github_pat_|gh[pousr]_)[a-z0-9_]{12,}",
    re.ASCII | re.IGNORECASE,
)

_CC_PRIVATE_CODE_TERM = {
    "key", "keys", "apikey", "accesskey", "privatekey", "keypair", "keypairs", "keystore", "jks",
    "secret", "secrets", "password", "passwords", "passwd", "credential", "credentials", "creds", "token", "tokens",
    "env", "dotenv", "netrc", "kubeconfig", "pem", "pfx", "p12", "p8", "pkcs12", "ppk",
    "cert", "certs", "certificate", "certificates", "crt", "ssh",
    "rsa", "dsa", "ecdsa", "ed25519",
}

_CC_PRIVATE_CODE_VALUE = re.compile(
    r"[a-f0-9]{24,}|\d{7,}|\d{3}[-.]\d{3}[-.]\d{4}|\d{1,3}(?:\.\d{1,3}){3}"
    r"|(?:gh[pousr]_|github_pat_|AKIA|ASIA|AIza|xox[baprs]-|eyJ)[a-z0-9_-]{8,}",
    re.ASCII | re.IGNORECASE,
)

class _CodeContextError(ValueError):
    """Finite error codes only: never copy incoming text into a report or diagnostic."""

def _cc_need(condition, reason="invalid_document"):
    if not condition:
        raise _CodeContextError(reason)

def _cc_match(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII) is not None

def _cc_oid(value, width=None):
    return (
        _cc_match(value, r"(?:[a-f0-9]{40}|[a-f0-9]{64})")
        and (width is None or len(value) == width)
        and value != "0" * len(value)
    )

def _cc_time(value):
    _cc_need(_cc_match(value, r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"), "invalid_time")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise _CodeContextError("invalid_time") from None

def _cc_path(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 240:
        return False
    parts = value.split("/")
    return len(parts) <= 16 and all(
        _cc_match(p, r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,62}") and ".." not in p
        and not p.endswith(".") and not _cc_match(p.split(".", 1)[0].upper(), _CC_DEVICE)
        for p in parts
    )

def _cc_language(path):
    return _CC_LANGUAGES.get(path.rpartition(".")[2]) if "." in path.rsplit("/", 1)[-1] else None

def _cc_symbol(path, value):
    pattern = (r"[a-zA-Z_]\w{0,39}(?:-[a-zA-Z_]\w{0,39})?" if _cc_language(path) == "powershell"
               else r"[a-zA-Z_]\w{0,63}(?:\.[a-zA-Z_]\w{0,63}){0,3}")
    return _cc_match(value, pattern)

def _cc_json(raw):
    def unique(pairs):
        obj = dict(pairs)
        _cc_need(len(obj) == len(pairs))
        return obj

    def integer(digits):
        _cc_need(len(digits) <= 6)
        return int(digits)

    def reject(_):
        raise _CodeContextError("invalid_document")

    _cc_need(isinstance(raw, bytes))
    _cc_need(len(raw) <= CODE_CONTEXT_MAX_BYTES, "too_large")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique, parse_int=integer,
                          parse_float=reject, parse_constant=reject)
    except (ValueError, RecursionError):
        raise _CodeContextError("invalid_document") from None

def _cc_repo_fields(r):
    _cc_need(
        isinstance(r, dict) and set(r) == {"host", "owner", "name"}
        and _cc_match(r["host"], r"github\.com|[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.ghe\.com")
        and _cc_match(r["owner"], r"[a-zA-Z0-9](?:[a-zA-Z0-9_-]{0,37}[a-zA-Z0-9])?")
        and _cc_match(r["name"], r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}")
        and ".." not in r["name"] and not r["name"].lower().endswith((".", ".git"))
        and not any(_CC_PRIVATE_IDENTIFIER.search(v) for v in r.values()), "invalid_repository",
    )

def _cc_repo_base(r):
    return f"https://{r['host']}/{r['owner']}/{r['name']}"

def _cc_public_code_name(value):
    if _CC_PRIVATE_IDENTIFIER.search(value) or _CC_PRIVATE_CODE_VALUE.search(value):
        return False
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value).lower()
    return _CC_PRIVATE_CODE_TERM.isdisjoint(re.findall(r"[a-z0-9]+", words))

def _cc_access_path(path):
    return (_cc_path(path) and _cc_public_code_name(path)
            and not {"node_modules", "vendor", "__pycache__"}.intersection(path.lower().split("/")))

def validate_repository_access(cfg):
    """Validate the optional repository_access policy section, not an incoming receipt. No I/O."""
    if cfg is None:
        return None
    _cc_need(isinstance(cfg, dict) and set(cfg) == {"host", "owner", "name", "roots"}, "invalid_repository_access")
    _cc_repo_fields({k: cfg[k] for k in ("host", "owner", "name")})
    roots = cfg["roots"]
    _cc_need(isinstance(roots, list) and 1 <= len(roots) <= 8 and all(
        p == "." or (_cc_access_path(p) and _cc_language(p) is None) for p in roots
    ) and ("." not in roots or len(roots) == 1) and len({p.lower() for p in roots}) == len(roots), "invalid_code_roots")
    return cfg

def agent_code_receipt(raw, policy, candidates, *, synthetic=False):
    """Validate a second-pass agent statement, not proof of connector use or deployment. No I/O."""
    _cc_need(validate_repository_access(policy) is not None, "repository_access_not_configured")
    _cc_need(isinstance(candidates, (list, tuple, set, frozenset)) and all(
        _cc_match(alias, r"[a-z][a-z0-9-]{0,30}") for alias in candidates
    ), "invalid_candidates")
    allowed = set(candidates)
    _cc_need(type(raw) is str, "agent_receipt_json_text_required")
    _cc_need(len(raw) <= AGENT_CODE_MAX_BYTES, "agent_receipt_too_large")
    try:
        data = raw.encode("utf-8")
    except UnicodeError:
        raise _CodeContextError("invalid_agent_receipt") from None
    _cc_need(len(data) <= AGENT_CODE_MAX_BYTES, "agent_receipt_too_large")
    doc = _cc_json(data)
    _cc_need(isinstance(doc, dict) and set(doc) == {"key", "revision", "items"}, "invalid_agent_receipt")
    key, base_revision, items = doc["key"], doc["revision"], doc["items"]
    key_pattern = r"(?:weekly|preview)-v2-live-\d{4}-\d\d-\d\d-[a-f0-9]{12}"
    if synthetic:
        key_pattern = r"weekly-v2-synthetic-\d{4}-\d\d-\d\d-seed-insights"
    _cc_need(_cc_match(key, key_pattern), "invalid_base_key")
    try:
        datetime.fromisoformat(key.split("-synthetic-" if synthetic else "-live-", 1)[1][:10])
    except ValueError:
        raise _CodeContextError("invalid_base_key") from None
    _cc_need(_cc_match(base_revision, r"[a-f0-9]{16}"), "invalid_base_revision")
    _cc_need(isinstance(items, list) and 1 <= len(items) <= 12, "invalid_citation_count")
    base = _cc_repo_base(policy)
    revision, functions, change_times = None, {}, {}
    for item in items:
        _cc_need(isinstance(item, dict) and set(item) - {"file_url", "path_change"} == {
            "alias", "path", "symbol", "line", "commit", "handling",
        }, "invalid_agent_citation")
        alias, path, symbol = item["alias"], item["path"], item["symbol"]
        line, commit, handling = item["line"], item["commit"], item["handling"]
        _cc_need(isinstance(alias, str) and alias in allowed, "not_incident_candidate")
        _cc_need(_cc_access_path(path) and _cc_language(path) is not None and any(
            root == "." or path.startswith(root + "/") for root in policy["roots"]
        ), "unapproved_code_path")
        _cc_need(_cc_symbol(path, symbol) and _cc_public_code_name(symbol), "invalid_citation_symbol")
        _cc_need(type(line) is int and 1 <= line <= CODE_CONTEXT_MAX_LINE, "invalid_line")
        _cc_need(_cc_oid(commit) and (revision is None or revision == commit), "invalid_batch_commit")
        _cc_need(handling in AGENT_CODE_HANDLING, "invalid_handling")
        revision = commit
        url = f"{base}/blob/{commit}/{path}#L{line}"
        _cc_need("file_url" not in item or item["file_url"] == url, "citation_url_mismatch")
        citations = functions.setdefault(alias, {"citations": []})["citations"]
        if citations:
            roles = {citations[0]["handling"], handling}
            _cc_need(len(citations) == 1 and path.lower() != citations[0]["path"].lower()
                     and len(roles) == 2 and "calls_http" in roles and "no_handling_verified" not in roles,
                     "invalid_citation_pair")
        citation = {"path": path, "symbol": symbol, "line": line, "file_url": url,
                    "revision_url": f"{base}/commit/{commit}", "handling": handling}
        if "path_change" in item:
            change = item["path_change"]
            _cc_need(isinstance(change, dict) and set(change) == {"commit", "at"}
                     and _cc_oid(change["commit"], len(commit)), "invalid_path_change")
            changed, at = change["commit"], change["at"]
            _cc_time(at)
            _cc_need(change_times.setdefault(changed, at) == at, "conflicting_change_time")
            citation["path_change"] = {"commit": changed, "at": at, "revision_url": f"{base}/commit/{changed}",
                                       "scope": "path_only"}
        citations.append(citation)
    for group in functions.values():
        group["citations"].sort(key=lambda c: c["handling"] != "calls_http")
    return key, base_revision, {
        "source": "example_code_review" if synthetic else "agent_code_access",
        "source_attestation": "offline_example_not_native_read" if synthetic else "agent_reported_not_tool_authenticated",
        "revision": revision, "functions": dict(sorted(functions.items())),
    }
