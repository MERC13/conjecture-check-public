"""The only module in this project that opens network connections.

Rules enforced here (tests: tests/test_net.py):
- Host + path + method allowlist. Anything else raises NotAllowed before a socket opens. Redirects
  are not followed automatically: fetch() follows each hop itself, so every hop is checked against
  the allowlist, waits its turn for its own host and gets its own log line. Only free,
  keyless-or-free-key endpoints are listed; nothing billed per call.
- api.anthropic.com: only GET /v1/conjectures/<N>, with no query string, no auth or API-key header,
  and no contact details.
- The contact email from .env is added only to hosts that ask for one (NCBI, Crossref, OpenAlex).
- One request at a time per host, across processes, with a minimum gap between request starts
  (an operating-system file lock, released by the OS if the process dies, plus a timestamp in
  state/ratelimit/).
- Retries with backoff on 429, 5xx, network errors and incomplete bodies; Retry-After is honoured
  in both its forms (seconds or HTTP date), capped at 120 s. An oversized body is not retried.
- A body shorter than its Content-Length, or a gzip stream that is corrupt or cut off, is an error.
- Every attempt is appended to logs/fetch.jsonl with the email (plain or URL-encoded), keys and
  tool names scrubbed, from URLs and from error messages alike.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import config


class NotAllowed(Exception):
    """A request outside the allowlist was attempted."""


@dataclass(frozen=True)
class HostRule:
    paths: tuple[str, ...]            # each must re.fullmatch the URL path
    min_interval: float = 1.0         # seconds between request starts, across processes
    contact_param: str | None = None  # query parameter that carries the contact email
    tool_param: str | None = None     # NCBI asks for a tool name too
    catalog: bool = False             # strict mode: no query string, no auth headers, no contact


ALLOWLIST: dict[str, HostRule] = {
    # The catalog. Owner confirmed permission to download (DECISIONS.md D11).
    "api.anthropic.com": HostRule(paths=(r"/v1/conjectures/[1-9][0-9]{0,4}",), min_interval=1.0, catalog=True),
    # NCBI E-utilities: free; 3 req/s without a key, so 0.4 s spacing.
    "eutils.ncbi.nlm.nih.gov": HostRule(
        paths=(r"/entrez/eutils/(?:esearch|esummary|efetch)\.fcgi",),
        min_interval=0.4, contact_param="email", tool_param="tool"),
    # EMBL-EBI (free, no key): ENA portal file reports (M4) and Europe PMC (M2 prior-art search: search,
    # citations and references of a record, open-access full text). No numeric limit is published;
    # 1.0 s spacing (D3: one request per second where a host publishes no limit), shared by every
    # process on this host.
    "www.ebi.ac.uk": HostRule(paths=(
        r"/ena/portal/api/filereport",
        r"/europepmc/webservices/rest/search",
        r"/europepmc/webservices/rest/(?:MED|PMC|PPR|AGR|CBA|CTX|ETH|HIR|PAT|NBK)/[A-Za-z0-9._-]{1,40}"
        r"/(?:citations|references)(?:/\d{1,4}/\d{1,4}/json)?",
        r"/europepmc/webservices/rest/(?:PMC\d{1,10}|PPR\d{1,10})/fullTextXML",
    ), min_interval=1.0),
    # OpenAlex (CC0 data). Keyless: 10 req/s and a shared $0.10/day budget per network; a search costs
    # $0.001, a filtered list $0.0001, a single work by ID or DOI nothing (M2 route budget in search.py).
    "api.openalex.org": HostRule(paths=(
        r"/works",
        r"/works/(?:W\d{1,12}|pmid:\d{1,10}|doi:10\.\d{4,9}/[^\s?#]{1,300}|https://doi\.org/10\.\d{4,9}/[^\s?#]{1,300})",
    ), min_interval=0.5, contact_param="mailto"),
    # Crossref REST (free; the email puts us in the polite pool): resolve references and DOIs.
    "api.crossref.org": HostRule(paths=(r"/works", r"/works/10\.\d{4,9}/[^\s?#]{1,300}"),
                                 min_interval=1.0, contact_param="mailto"),
    # Semantic Scholar Graph API, keyless shared pool: best effort only (it often answers 429), and its
    # abstracts are never used for verbatim quote checks (it drops punctuation).
    "api.semanticscholar.org": HostRule(paths=(
        r"/graph/v1/paper/search", r"/graph/v1/paper/search/match",
        r"/graph/v1/paper/(?:DOI:10\.\d{4,9}/[^\s?#]{1,300}?|(?:PMID:|PMCID:|CorpusId:)?[^/\s?#]{1,300})"
        r"(?:/(?:citations|references))?",
    ), min_interval=3.0),
    # bioRxiv/medRxiv API (free): preprint versions, posting dates and published-article links.
    "api.biorxiv.org": HostRule(paths=(
        r"/details/(?:biorxiv|medrxiv)/10\.\d{4,9}/[^\s?#]{1,200}",   # 2026 preprints use 10.64898, not only 10.1101
        r"/pubs/(?:biorxiv|medrxiv)/10\.\d{4,9}/[^\s?#]{1,300}",
    ), min_interval=1.0),
    # Biosafety list sources (public government pages), fetched once.
    "www.selectagents.gov": HostRule(paths=(r"/sat/list\.htm",), min_interval=1.0),
    # eCFR (US government, public domain): 15 CFR 774 Supp. 1, ECCNs 1C351/1C353/1C354 implement the
    # Australia Group pathogen and toxin lists. Used because dfat.gov.au answers scripts with a bot check.
    "www.ecfr.gov": HostRule(
        paths=(r"/api/versioner/v1/titles\.json", r"/api/versioner/v1/full/\d{4}-\d{2}-\d{2}/title-15\.xml"),
        min_interval=1.0),
    "www.dfat.gov.au": HostRule(
        paths=(r"/publications/minisite/theaustraliagroupnet/site/en/[a-z_]+\.html",), min_interval=1.0),
}

SECRET_PARAMS = {"mailto", "email", "tool", "api_key", "apikey", "key", "token", "access_token"}
AUTH_HEADERS = {"authorization", "x-api-key", "cookie", "proxy-authorization", "anthropic-api-key"}
KEEP_RESPONSE_HEADERS = ("content-type", "content-length", "x-conjecture-version", "retry-after",
                         "content-disposition", "request-id", "x-request-id", "cf-ray")
RETRY_STATUSES = {429, 500, 502, 503, 504}
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 5
MAX_BODY = 64 * 1024 * 1024


@dataclass
class Response:
    url: str                 # scrubbed
    status: int
    headers: dict[str, str]  # lower-cased names
    body: bytes
    sha256: str
    attempts: int
    error: str | None = None
    extra: dict = field(default_factory=dict)


def check_allowed(url: str, method: str = "GET", headers: dict[str, str] | None = None) -> HostRule:
    """Raise NotAllowed unless this exact request is on the allowlist."""
    if re.search(r"[\x00-\x20\x7f]", url):
        raise NotAllowed("whitespace or control character in URL")
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https":
        raise NotAllowed(f"scheme {u.scheme!r} not allowed: {scrub_url(url)}")
    if u.username or u.password or u.port not in (None, 443):
        raise NotAllowed(f"credentials or port in URL not allowed: {scrub_url(url)}")
    host = (u.hostname or "").lower()
    rule = ALLOWLIST.get(host)
    if rule is None:
        raise NotAllowed(f"host {host!r} not on allowlist")
    if method.upper() != "GET":
        raise NotAllowed(f"method {method} not allowed")
    if not any(re.fullmatch(p, u.path) for p in rule.paths):
        raise NotAllowed(f"path {u.path!r} not allowed on {host}")
    hdrs = {k.lower() for k in (headers or {})}
    if rule.catalog:
        if u.query or u.fragment:
            raise NotAllowed("catalog requests take no query string")
        if hdrs & AUTH_HEADERS:
            raise NotAllowed("catalog requests must carry no auth or API-key header")
    return rule


def scrub_url(url: str, email: str | None = None) -> str:
    """Redact contact and key parameters (and the email anywhere) before a URL is logged."""
    u = urllib.parse.urlsplit(url)
    q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    q2 = [(k, "[redacted]" if k.lower() in SECRET_PARAMS else v) for k, v in q]
    out = urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, urllib.parse.urlencode(q2, safe="[]:/,"), ""))
    return scrub_text(out, email)


def scrub_text(text: str | None, email: str | None) -> str | None:
    """Replace the email in any of the forms a URL or an error message can carry it, any case."""
    if not text or not email:
        return text
    forms = {email, urllib.parse.quote(email, safe=""), urllib.parse.quote_plus(email), urllib.parse.quote(email)}
    for f in sorted(forms, key=len, reverse=True):
        text = re.sub(re.escape(f), "[redacted-email]", text, flags=re.I)
    return text


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


if os.name == "nt":
    import msvcrt

    def _try_lock(fd: int) -> bool:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class _FileLock:
    """Cross-process mutex held by the operating system on a lock file that is never deleted
    (msvcrt.locking on Windows, flock elsewhere). The OS releases it when the holding process exits,
    however it exits, so no lock is ever stale and none is ever broken by another process."""

    def __init__(self, path: Path, timeout: float = 900.0):
        self.path, self.timeout = path, timeout
        self._fd: int | None = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR)
        try:
            deadline = time.monotonic() + self.timeout
            while not _try_lock(fd):
                if time.monotonic() > deadline:
                    raise TimeoutError(f"could not acquire {self.path}")
                time.sleep(0.05)
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        return self

    def __exit__(self, *exc):
        fd, self._fd = self._fd, None
        if fd is not None:
            try:
                _unlock(fd)
            finally:
                os.close(fd)
        return False


class _HostSlot:
    """Hold the per-host lock for one request and space request starts by min_interval."""

    def __init__(self, host: str, min_interval: float, state_dir: Path, lock_wait: float = 900.0):
        d = state_dir / "ratelimit"
        self.lock = _FileLock(d / f"{host}.lock", timeout=lock_wait)
        self.stamp = d / f"{host}.last"
        self.min_interval = min_interval

    def __enter__(self):
        self.lock.__enter__()
        try:
            try:
                last = float(self.stamp.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                last = 0.0
            # never more than one interval: a stamp in the future (clock stepped back) cannot stall us
            wait = min(max(0.0, last + self.min_interval - time.time()), self.min_interval)
            if wait > 0:
                time.sleep(wait)
            self.stamp.write_text(repr(time.time()), encoding="utf-8")
        except BaseException:
            self.lock.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *exc):
        return self.lock.__exit__(*exc)


def _append_log(record: dict, log_path: Path, state_dir: Path, email: str | None) -> None:
    line = scrub_text(json.dumps(record, ensure_ascii=False, sort_keys=True), email)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with _FileLock(state_dir / "locks" / (log_path.name + ".lock")):
        with open(log_path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")


class _NoAutoRedirect(urllib.request.HTTPRedirectHandler):
    """Hand every 3xx back to fetch() as an HTTPError; fetch() follows it as its own logged hop."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoAutoRedirect())


def _retry_after(headers: dict[str, str], attempt: int) -> float:
    ra = (headers.get("retry-after") or "").strip()
    if ra:
        secs = None
        try:
            secs = float(ra)
        except ValueError:
            try:
                when = parsedate_to_datetime(ra)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                secs = (when - datetime.now(timezone.utc)).total_seconds()
            except (TypeError, ValueError, IndexError):
                secs = None
        if secs is not None:
            return min(120.0, max(1.0, secs))
    return min(120.0, 2.0 * (2 ** attempt))


def _decode_body(raw: bytes, rh: dict[str, str]) -> tuple[bytes, str | None, bool]:
    """(body, error, retryable). Checks the received length against Content-Length, and gunzips
    with the size cap applied during decompression."""
    if len(raw) > MAX_BODY:
        return raw[:MAX_BODY], "body larger than limit", False
    cl = (rh.get("content-length") or "").strip()
    if cl.isdigit() and "chunked" not in rh.get("transfer-encoding", "").lower() and int(cl) != len(raw):
        return raw, f"received {len(raw)} bytes but Content-Length is {int(cl)}", True
    if raw and rh.get("content-encoding", "").strip().lower() == "gzip":
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            out = d.decompress(raw, MAX_BODY + 1)
        except zlib.error as e:
            return b"", f"gzip decode failed: {e}", True
        if len(out) > MAX_BODY or d.unconsumed_tail:
            return out[:MAX_BODY], "decompressed body larger than limit", False
        if not d.eof:
            return out, "gzip stream incomplete", True
        return out, None, False
    return raw, None, False


def fetch(url: str, *, purpose: str, headers: dict[str, str] | None = None, max_attempts: int = 4,
          timeout: float = 60.0, log_path: Path | None = None, state_dir: Path | None = None,
          env: dict[str, str] | None = None, opener=None, compressed: bool = False,
          lock_wait: float = 900.0) -> Response:
    """GET an allowlisted URL. Returns the final Response for any HTTP status (404 included).

    Network errors and incomplete bodies that persist after retries return with `error` set
    (status 0 when no response arrived). Callers must treat a set `error` as a failed fetch.
    `lock_wait` bounds the wait for the per-host lock; past it, TimeoutError is raised before any
    request is sent.
    """
    log_path = log_path or config.LOGS / "fetch.jsonl"
    state_dir = state_dir or config.STATE
    env = config.load_env() if env is None else env
    email = env.get("CONTACT_EMAIL") or None
    headers = dict(headers or {})
    rule = check_allowed(url, "GET", headers)

    full_url = url
    if rule.contact_param and email:
        sep = "&" if urllib.parse.urlsplit(url).query else "?"
        extra = {rule.contact_param: email}
        if rule.tool_param:
            extra[rule.tool_param] = "generic-research-client"
        full_url = url + sep + urllib.parse.urlencode(extra)
    check_allowed(full_url, "GET", headers)  # unchanged host/path; re-check after adding params

    send_headers = {"User-Agent": config.USER_AGENT, "Accept": "application/json, text/html;q=0.8, */*;q=0.5"}
    if compressed:  # some servers (eCFR) refuse uncompressed responses; body is stored decompressed
        send_headers["Accept-Encoding"] = "gzip"
    send_headers.update(headers)
    opener = opener or _OPENER

    resp: Response | None = None
    cur_url, cur_rule, hops, attempt = full_url, rule, 0, 0
    while attempt < max_attempts:
        attempt += 1
        host = urllib.parse.urlsplit(cur_url).hostname
        logged_url = scrub_url(cur_url, email)
        status, rh, raw, err, retryable = 0, {}, b"", None, True
        t_queue = time.monotonic()
        slot = contextlib.ExitStack()
        try:
            slot.enter_context(_HostSlot(host, cur_rule.min_interval, state_dir, lock_wait))
        except TimeoutError:
            if resp is not None:           # a retry could not get the host: the last answer stands
                return resp
            raise
        with slot:
            t0 = time.monotonic()          # the request is sent now: after the lock and the spacing wait
            started = _now()
            wait_ms = round((t0 - t_queue) * 1000)
            req = urllib.request.Request(cur_url, headers=send_headers, method="GET")
            try:
                with opener.open(req, timeout=timeout) as r:
                    status = r.status
                    rh = {k.lower(): v for k, v in r.headers.items()}
                    raw = r.read(MAX_BODY + 1)
            except urllib.error.HTTPError as e:
                status = e.code
                rh = {k.lower(): v for k, v in (e.headers or {}).items()}
                try:
                    raw = e.read(MAX_BODY + 1)
                except Exception:  # noqa: BLE001 - body of an error page is best-effort
                    raw = b""
            except NotAllowed:
                raise
            except Exception as e:  # noqa: BLE001 - network errors are logged and retried
                err = scrub_text(f"{type(e).__name__}: {e}", email)
        body = raw
        if err is None:
            body, err, retryable = _decode_body(raw, rh)
        sha = hashlib.sha256(body).hexdigest()
        record = {
            "ts": started, "purpose": purpose, "method": "GET", "url": logged_url, "host": host,
            "attempt": attempt, "status": status, "bytes": len(body), "sha256": sha,
            "elapsed_ms": round((time.monotonic() - t0) * 1000), "waited_ms": wait_ms, "ts_meaning": "sent",
            "headers": {k: rh[k] for k in KEEP_RESPONSE_HEADERS if k in rh}
            | {k: v for k, v in rh.items() if k.startswith("x-ratelimit")},
        }
        if hops:
            record["redirect_hop"] = hops
        next_url = next_rule = None
        if err is None and status in REDIRECT_STATUSES and rh.get("location"):
            next_url = urllib.parse.urljoin(cur_url, rh["location"].strip())
            record["redirect_to"] = scrub_url(next_url, email)
            try:
                next_rule = check_allowed(next_url, "GET", headers)
            except NotAllowed as e:
                record["error"] = f"redirect refused: {e}"
                _append_log(record, log_path, state_dir, email)
                raise
            if hops >= MAX_REDIRECTS:
                err, retryable, next_url = f"more than {MAX_REDIRECTS} redirects", False, None
        if err:
            record["error"] = err
        _append_log(record, log_path, state_dir, email)
        resp = Response(url=logged_url, status=status, headers=rh, body=body, sha256=sha, attempts=attempt, error=err)
        if next_url:                       # a hop is not a failed attempt
            hops, attempt, cur_url, cur_rule = hops + 1, attempt - 1, next_url, next_rule
            continue
        if err is None and status not in RETRY_STATUSES:
            return resp
        if err is not None and not retryable:
            return resp
        if attempt < max_attempts:
            time.sleep(_retry_after(rh, attempt))
    assert resp is not None
    return resp
