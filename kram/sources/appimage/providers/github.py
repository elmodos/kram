"""The releases of a GitHub repository (docs/APPIMAGE_SOURCE.md decision A7, §3 `check`): the REST API with the
user's token (5000 requests an hour instead of 60). Drafts are left out; an asset's `digest` ("sha256:…", given for
assets uploaded since mid-2025) becomes its sha256.

A check of a bound file needs the newest releases only: one page of 30. Binding a file searches older releases too,
page by page, until one has an asset with the file's hash."""
import json
import urllib.error
import urllib.request

from kram.sources.appimage.providers import Asset, Fetch, ProviderError, Release

API = "https://api.github.com"
TIMEOUT = 30
MAX_BODY = 16 << 20
TOKEN_PAGE = "https://github.com/settings/tokens"


def fetch(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read(MAX_BODY)
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read(MAX_BODY) if e.fp else b""
    except (OSError, urllib.error.URLError) as e:
        raise ProviderError("network", str(getattr(e, "reason", None) or e)) from e


def headers(token: str) -> dict[str, str]:
    out = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
           "User-Agent": "kram-source-appimage"}
    if token:
        out["Authorization"] = f"Bearer {token}"
    return out


def page(repo: str, token: str, number: int = 1, per_page: int = 30, get: Fetch = fetch) -> list[Release]:
    """One page of the repository's releases, newest first."""
    return _page(repo, token, number, per_page, get)[0]


def _page(repo: str, token: str, number: int, per_page: int, get: Fetch) -> tuple[list[Release], int]:
    """(the page's releases, how many entries it had, drafts included)."""
    status, answer_headers, body = get(f"{API}/repos/{repo}/releases?per_page={per_page}&page={number}",
                                       headers(token))
    if status == 401:
        raise ProviderError("auth", "GitHub refused the token")
    if status in (403, 429) and (answer_headers.get("x-ratelimit-remaining") == "0" or status == 429):
        raise ProviderError("rate", "GitHub's rate limit is spent")
    if status == 404:
        raise ProviderError("missing", f"{repo}: no such repository")
    if status != 200:
        raise ProviderError("network", f"GitHub answered {status}")
    try:
        raw = json.loads(body)
    except ValueError as e:
        raise ProviderError("network", "GitHub's answer is not JSON") from e
    if not isinstance(raw, list):
        raise ProviderError("network", "GitHub's answer is not a list of releases")
    return [r for r in (release(entry) for entry in raw if isinstance(entry, dict)) if r is not None], len(raw)


def release(entry: dict) -> Release | None:
    if entry.get("draft") or not isinstance(entry.get("tag_name"), str):
        return None
    assets = []
    for a in entry.get("assets") or []:
        if not isinstance(a, dict) or not isinstance(a.get("name"), str):
            continue
        url = a.get("browser_download_url")
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        digest = a.get("digest") if isinstance(a.get("digest"), str) else ""
        hashes = {"sha256": digest.removeprefix("sha256:").lower()} if digest.startswith("sha256:") else {}
        assets.append(Asset(a["name"], url, a.get("size") if isinstance(a.get("size"), int) else 0, hashes))
    url = entry.get("html_url") if isinstance(entry.get("html_url"), str) else ""
    return Release(entry["tag_name"], bool(entry.get("prerelease")), entry.get("published_at") or "",
                   url if url.startswith("https://") else "", tuple(assets))


def newest(repo: str, token: str, get: Fetch = fetch) -> list[Release]:
    """The newest releases (up to 30): enough to see a newer one of a bound file."""
    return page(repo, token, 1, 30, get)


def search(repo: str, token: str, sha256: str, pages: int = 5, get: Fetch = fetch,
           size: int = 0) -> tuple[list[Release], bool]:
    """Releases page by page (100 each) until one has an asset with `sha256`, or one without a hash of `size` (which
    its `.zsync` may tell is the file: pick.bind), at most `pages` pages. (all read, found)."""
    out: list[Release] = []
    for number in range(1, pages + 1):
        found, entries = _page(repo, token, number, 100, get)
        out += found
        hit = any(a.sha256 == sha256 or (size > 0 and not a.sha256 and a.size == size)
                  for r in found for a in r.assets)
        if hit or entries < 100:
            return out, hit
    return out, False
