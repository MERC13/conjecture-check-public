"""The fetcher's guarantees: allowlist, catalog strict mode, secret scrubbing, spacing, retries."""
import ast
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from conjcheck import net

SRC = Path(__file__).resolve().parents[1] / "src" / "conjcheck"


@pytest.mark.parametrize("url", [
    "https://api.anthropic.com/v1/messages",                       # paid API endpoint
    "https://api.anthropic.com/v1/conjectures/1?x=1",              # catalog takes no query string
    "https://api.anthropic.com/v1/conjectures/0",
    "https://api.anthropic.com/v1/conjectures/stars",
    "http://api.anthropic.com/v1/conjectures/1",                   # not https
    "https://conjectures.claude.com/data/index.json",              # D6: never crawl the site
    "https://api.openalex.org/authors",                            # only works are needed
    "https://api.openalex.org/works/W1/ngrams",
    "https://www.ebi.ac.uk/europepmc/webservices/rest/MED/1/../../search",
    "https://www.ebi.ac.uk/europepmc/webservices/rest/profile",
    "https://www.ebi.ac.uk/europepmc/webservices/rest/MED/123/fullTextXML",  # only PMC/PPR full text
    "https://api.crossref.org/members",
    "https://api.semanticscholar.org/graph/v1/author/search",
    "https://api.biorxiv.org/details/biorxiv/2025-01-01/2025-01-31",       # date-range dumps not needed
    "https://www.biorxiv.org/content/10.1101/2020.01.01.000001v1",         # site pages are not the API
    "https://example.com/",
    "https://user:pw@api.anthropic.com/v1/conjectures/1",
    "https://api.anthropic.com:8443/v1/conjectures/1",
])
def test_disallowed(url):
    with pytest.raises(net.NotAllowed):
        net.check_allowed(url)


@pytest.mark.parametrize("url", [
    "https://api.anthropic.com/v1/conjectures/1",
    "https://api.anthropic.com/v1/conjectures/999",
    "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=taxonomy&term=Epistylis",
    "https://www.ebi.ac.uk/ena/portal/api/filereport?accession=SRR1&result=read_run",
    "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=x&format=json",
    "https://www.ebi.ac.uk/europepmc/webservices/rest/MED/26657562/citations?format=json",
    "https://www.ebi.ac.uk/europepmc/webservices/rest/PPR/PPR123456/references/1/25/json",
    "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC4674806/fullTextXML",
    "https://api.openalex.org/works?search=x",
    "https://api.openalex.org/works/W2193955393",
    "https://api.openalex.org/works/doi:10.1038/srep18087",
    "https://api.crossref.org/works?query.bibliographic=x&rows=2",
    "https://api.crossref.org/works/10.1101/2020.01.01.000001",
    "https://api.semanticscholar.org/graph/v1/paper/search?query=x",
    "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1038/srep18087",
    "https://api.biorxiv.org/details/biorxiv/10.1101/2020.01.01.000001",
    "https://api.biorxiv.org/details/biorxiv/10.64898/2026.10.30.763183",
    "https://api.biorxiv.org/pubs/biorxiv/10.1038/srep18087",
])
def test_allowed(url):
    net.check_allowed(url)


def test_catalog_refuses_auth_headers():
    for h in ({"x-api-key": "k"}, {"Authorization": "Bearer k"}, {"Cookie": "a=b"}):
        with pytest.raises(net.NotAllowed):
            net.check_allowed("https://api.anthropic.com/v1/conjectures/1", headers=h)


def test_post_refused():
    with pytest.raises(net.NotAllowed):
        net.check_allowed("https://api.anthropic.com/v1/conjectures/1", method="POST")


def test_scrub_url_redacts_contact_and_keys():
    url = ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=taxonomy&term=x"
           "&email=someone%40example.org&tool=t&api_key=SECRET")
    s = net.scrub_url(url, email="someone@example.org")
    assert "example.org" not in s and "SECRET" not in s and "tool=t" not in s
    assert "term=x" in s and s.count("[redacted]") == 3


def test_no_paid_sdk_imports():
    """No module may import a paid-API SDK."""
    for p in SRC.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert n.split(".")[0] not in {"anthropic", "openai", "boto3", "google"}, (p, n)


NET_MODULES = {"urllib.request", "http.client", "http", "socket", "ssl", "requests", "httpx", "urllib3",
               "aiohttp", "ftplib", "smtplib", "xmlrpc.client", "asyncio"}


def test_only_net_opens_connections():
    """No module but net.py imports a networking module, in any import form."""
    for p in SRC.rglob("*.py"):
        if p.name == "net.py":
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "__import__":
                names = ["__import__"]
            for n in names:
                assert n not in NET_MODULES and n.split(".")[0] not in {"socket", "ssl", "requests", "httpx",
                                                                        "urllib3", "aiohttp"} and n != "__import__", (p, n)


def test_import_check_catches_from_urllib_import_request(tmp_path):
    tree = ast.parse("from urllib import request\n")
    node = tree.body[0]
    assert f"{node.module}.{node.names[0].name}" in NET_MODULES


class _FakeResp(io.BytesIO):
    def __init__(self, status, body, headers):
        super().__init__(body)
        self.status = status
        self.headers = headers


class FakeOpener:
    """Scripted opener: a list of (status, body, headers) or Exception; records request objects."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []

    def open(self, req, timeout=None):
        self.requests.append(req)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        status, body, headers = item
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "err", headers, io.BytesIO(body))
        return _FakeResp(status, body, headers)


def _fetch(tmp_path, opener, url="https://api.anthropic.com/v1/conjectures/7", env=None, **kw):
    return net.fetch(url, purpose="test", log_path=tmp_path / "fetch.jsonl", state_dir=tmp_path / "state",
                     env=env if env is not None else {"CONTACT_EMAIL": "someone@example.org"}, opener=opener, **kw)


def test_catalog_request_carries_no_contact_or_auth(tmp_path):
    op = FakeOpener([(200, b'{"number":"7"}', {"request-id": "req_1"})])
    r = _fetch(tmp_path, op)
    req = op.requests[0]
    assert r.status == 200
    assert req.full_url == "https://api.anthropic.com/v1/conjectures/7"
    hdrs = {k.lower(): v for k, v in req.header_items()}
    assert hdrs["user-agent"] == "generic-research-client/0.1"
    assert not set(hdrs) & net.AUTH_HEADERS
    assert "example.org" not in json.dumps(hdrs)


def test_ncbi_gets_contact_but_log_does_not(tmp_path):
    op = FakeOpener([(200, b"{}", {})])
    _fetch(tmp_path, op, url="https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=taxonomy&term=x")
    assert "email=someone%40example.org" in op.requests[0].full_url
    log = (tmp_path / "fetch.jsonl").read_text(encoding="utf-8")
    assert "example.org" not in log and "someone" not in log
    assert "[redacted]" in log


def test_retry_on_429_then_success_and_every_attempt_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    op = FakeOpener([(429, b"slow down", {"Retry-After": "3"}), (200, b"{}", {})])
    r = _fetch(tmp_path, op)
    assert r.status == 200 and r.attempts == 2
    lines = [json.loads(x) for x in (tmp_path / "fetch.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["status"] for x in lines] == [429, 200]
    assert all(len(x["sha256"]) == 64 for x in lines)


def test_404_is_returned_not_retried(tmp_path):
    op = FakeOpener([(404, b'{"type":"error"}', {})])
    r = _fetch(tmp_path, op)
    assert r.status == 404 and r.attempts == 1


def test_network_error_retried_then_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    op = FakeOpener([OSError("boom")] * 4)
    r = _fetch(tmp_path, op)
    assert r.status == 0 and r.error and r.attempts == 4


def test_spacing_between_requests_same_host(tmp_path):
    op = FakeOpener([(200, b"{}", {}), (200, b"{}", {})])
    t0 = time.monotonic()
    _fetch(tmp_path, op)
    _fetch(tmp_path, op)
    assert time.monotonic() - t0 >= 0.95  # api.anthropic.com: >= 1 s between request starts


def test_spacing_is_shared_across_lock_instances(tmp_path):
    """A second process sees the first one's timestamp file (simulated by a fresh _HostSlot)."""
    with net._HostSlot("h", 1.0, tmp_path):
        pass
    t0 = time.monotonic()
    with net._HostSlot("h", 1.0, tmp_path):
        pass
    assert time.monotonic() - t0 >= 0.9


def test_redirect_off_allowlist_refused_and_logged(tmp_path):
    op = FakeOpener([(302, b"", {"Location": "https://example.com/elsewhere"})])
    with pytest.raises(net.NotAllowed):
        _fetch(tmp_path, op)
    rec = json.loads((tmp_path / "fetch.jsonl").read_text(encoding="utf-8"))
    assert rec["status"] == 302 and rec["error"].startswith("redirect refused")
    assert len(op.requests) == 1


def test_allowed_redirect_is_its_own_spaced_logged_hop(tmp_path):
    op = FakeOpener([(301, b"", {"Location": "/v1/conjectures/8"}), (200, b"{}", {})])
    t0 = time.monotonic()
    r = _fetch(tmp_path, op)
    assert r.status == 200 and r.attempts == 1 and r.url.endswith("/v1/conjectures/8")
    assert time.monotonic() - t0 >= 0.95          # the hop waited its turn for the host
    lines = [json.loads(x) for x in (tmp_path / "fetch.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["status"] for x in lines] == [301, 200]
    assert lines[0]["redirect_to"].endswith("/v1/conjectures/8") and lines[1]["redirect_hop"] == 1
    assert op.requests[1].full_url == "https://api.anthropic.com/v1/conjectures/8"


def test_redirect_loop_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(net, "_HostSlot", _NoWaitSlot)
    op = FakeOpener([(302, b"", {"Location": "/v1/conjectures/7"})] * (net.MAX_REDIRECTS + 1))
    r = _fetch(tmp_path, op)
    assert r.error and "redirects" in r.error and len(op.requests) == net.MAX_REDIRECTS + 1


def test_real_opener_does_not_follow_redirects():
    h = [x for x in net._OPENER.handlers if isinstance(x, urllib.request.HTTPRedirectHandler)]
    assert h and all(isinstance(x, net._NoAutoRedirect) for x in h)
    assert h[0].redirect_request(None, None, 302, "Found", {}, "https://example.com/") is None


class _NoWaitSlot:
    def __init__(self, *a):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *e):
        return False


def _gz(data: bytes) -> bytes:
    import gzip
    return gzip.compress(data)


@pytest.mark.parametrize("raw", [_gz(b'{"a": 1}' * 50)[:-12], b"\x1f\x8b\x08\x00garbage-not-deflate"],
                         ids=["truncated", "corrupt"])
def test_bad_gzip_is_logged_and_retried(tmp_path, monkeypatch, raw):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    monkeypatch.setattr(net, "_HostSlot", _NoWaitSlot)
    op = FakeOpener([(200, raw, {"Content-Encoding": "gzip"}), (200, _gz(b"{}"), {"Content-Encoding": "gzip"})])
    r = _fetch(tmp_path, op)
    assert r.status == 200 and r.error is None and r.body == b"{}" and r.attempts == 2
    first = json.loads((tmp_path / "fetch.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert "gzip" in first["error"]


def test_short_body_against_content_length_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    monkeypatch.setattr(net, "_HostSlot", _NoWaitSlot)
    op = FakeOpener([(200, b'{"number":', {"Content-Length": "40"})] * 4)
    r = _fetch(tmp_path, op)
    assert r.error and "Content-Length" in r.error and r.attempts == 4


def test_oversize_body_is_not_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(net, "MAX_BODY", 10)
    monkeypatch.setattr(net, "_HostSlot", _NoWaitSlot)
    op = FakeOpener([(200, b"x" * 50, {})])
    r = _fetch(tmp_path, op)
    assert r.error == "body larger than limit" and r.attempts == 1 and len(r.body) == 10
    monkeypatch.setattr(net, "MAX_BODY", 200)         # compressed body fits, decompressed does not
    assert len(_gz(b"y" * 5000)) < 200
    op = FakeOpener([(200, _gz(b"y" * 5000), {"Content-Encoding": "gzip"})])
    r = _fetch(tmp_path, op)
    assert r.error.startswith("decompressed body larger") and r.attempts == 1


def test_percent_encoded_email_in_error_is_scrubbed(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    monkeypatch.setattr(net, "_HostSlot", _NoWaitSlot)
    msg = "URL can't contain control characters. '/x?term=a&email=Someone%40Example.org' (found at least ' ')"
    op = FakeOpener([ValueError(msg), ValueError("to SOMEONE@example.org: someone%40example.org")] * 2)
    r = _fetch(tmp_path, op, url="https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=taxonomy&term=x")
    log = (tmp_path / "fetch.jsonl").read_text(encoding="utf-8")
    assert "example.org" not in log.lower() and "example.org" not in r.error.lower()
    assert "[redacted-email]" in log


def test_urls_with_whitespace_or_control_characters_refused():
    for u in ("https://api.anthropic.com/v1/conjectures/1 x", "https://api.anthropic.com/v1/conjectures/1\n"):
        with pytest.raises(net.NotAllowed):
            net.check_allowed(u)


def test_retry_after_http_date():
    from email.utils import format_datetime
    from datetime import datetime, timedelta, timezone
    when = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=30), usegmt=True)
    assert 25 <= net._retry_after({"retry-after": when}, 1) <= 31
    assert net._retry_after({"retry-after": "soon"}, 1) == 4.0


def test_future_stamp_cannot_stall(tmp_path, monkeypatch):
    d = tmp_path / "ratelimit"
    d.mkdir()
    (d / "h.last").write_text(repr(time.time() + 3600), encoding="utf-8")
    waits = []
    monkeypatch.setattr(net.time, "sleep", waits.append)
    with net._HostSlot("h", 1.0, tmp_path):
        pass
    assert waits and max(waits) <= 1.0


def test_interrupt_during_spacing_wait_releases_lock(tmp_path, monkeypatch):
    (tmp_path / "ratelimit").mkdir()
    (tmp_path / "ratelimit" / "h.last").write_text(repr(time.time()), encoding="utf-8")

    def boom(s):
        raise KeyboardInterrupt
    monkeypatch.setattr(net.time, "sleep", boom)
    with pytest.raises(KeyboardInterrupt):
        with net._HostSlot("h", 1.0, tmp_path):
            pass
    monkeypatch.undo()
    lk = net._FileLock(tmp_path / "ratelimit" / "h.lock", timeout=0.5)
    with lk:
        pass


def test_file_lock_excludes_a_second_holder(tmp_path):
    with net._FileLock(tmp_path / "x.lock"):
        with pytest.raises(TimeoutError):
            with net._FileLock(tmp_path / "x.lock", timeout=0.3):
                pass
    with net._FileLock(tmp_path / "x.lock", timeout=0.3):
        pass


def test_lock_of_a_process_that_died_is_free(tmp_path):
    """The OS frees the lock when its holder exits without releasing it: nothing is stale."""
    import subprocess
    import sys
    lock = tmp_path / "x.lock"
    code = ("import os, sys\nfrom pathlib import Path\nfrom conjcheck import net\n"
            "net._FileLock(Path(sys.argv[1])).__enter__()\nprint('held', flush=True)\nos._exit(0)\n")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(lock)], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "held", out.stderr
    with net._FileLock(lock, timeout=2.0):
        pass


def test_env_file_with_bom(tmp_path):
    from conjcheck import config
    p = tmp_path / ".env"
    p.write_bytes("\ufeffCONTACT_EMAIL=a@b.org\n".encode("utf-8"))
    assert config.load_env(p) == {"CONTACT_EMAIL": "a@b.org"}


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

def test_retry_that_cannot_get_the_host_returns_the_last_answer(tmp_path, monkeypatch):
    """tool-13: a retry whose host lock times out returns the answer already received."""
    class SecondTimesOut:
        n = 0

        def __init__(self, *a):
            type(self).n += 1
            self.k = type(self).n

        def __enter__(self):
            if self.k > 1:
                raise TimeoutError("lock")
            return self

        def __exit__(self, *e):
            return False
    monkeypatch.setattr(net, "_HostSlot", SecondTimesOut)
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    op = FakeOpener([(429, b"slow down", {}), (200, b"{}", {})])
    r = _fetch(tmp_path, op)
    assert r.status == 429 and len(op.requests) == 1
    SecondTimesOut.n = 1                       # now even the first attempt cannot get the host: raised
    with pytest.raises(TimeoutError):
        _fetch(tmp_path, FakeOpener([(200, b"{}", {})]))
