#!/usr/bin/env python3
"""Stage Tier 4 pages and transcripts into db/temp/tier4_staged/.

A URL that classifies as beyond_vault_scope is rejected before any socket
is opened. Web pages are fetched only after robots.txt allows the Tier 4
user agent. YouTube transcripts require --channel-handle, and that handle
must already be on tier4_trusted_channels.tsv. The watch URL itself is not
an allowlist hit.

Usage, from the monorepo root:
  python3 db/scripts/stage_tier4_cache.py --url https://creation.com/en/articles/age-of-the-earth
  python3 db/scripts/stage_tier4_cache.py --urls-file urls.txt --channel-handle @icrscience
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.tier4 import classify_external_source  # noqa: E402
from query.tier4_cache import (  # noqa: E402
    MIN_INTERVAL_SECONDS,
    STAGED_DIR,
    USER_AGENT,
    CaptionQuality,
    clean_title,
    dump_json,
    is_youtube_host,
    normalize_text,
    slug_from_web_url,
    slug_from_youtube,
    summary_from_text,
    text_sha256,
    utc_now_text,
    youtube_cache_url,
    youtube_video_id,
)

_MAX_BYTES = 2_000_000
_ROBOTS_BYTES = 200_000
NetworkHook = Callable[[str], None]


class BeyondVaultScope(Exception):
    """The URL is outside the Tier 4 allowlist. No request was made."""

    def __init__(self, url: str) -> None:
        self.url = url
        super().__init__(f"rejected beyond_vault_scope: {url}")


class _TextExtractor(HTMLParser):
    """Drop script, style, and noscript. Keep the first title and the visible text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._in_title = False
        self._saw_title = False
        self.title_parts: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        if name in {"script", "style", "noscript", "template", "svg"}:
            self._skip += 1
        if name == "title" and self._skip == 0 and not self._saw_title:
            self._in_title = True
        if name in {"p", "div", "br", "li", "h1", "h2", "h3", "tr", "section", "article"} and self._skip == 0:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name in {"script", "style", "noscript", "template", "svg"} and self._skip:
            self._skip -= 1
        if name == "title" and self._in_title:
            self._in_title = False
            self._saw_title = True
        if name in {"p", "div", "li", "h1", "h2", "h3", "tr", "section", "article"} and self._skip == 0:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        self.parts.append(data)


def select_english_caption(transcripts: Sequence[object]) -> tuple[object, CaptionQuality]:
    """Prefer a manual English track. Tag a generated track as auto_captions.

    ``transcript.is_generated is True`` is auto_captions. A false value is
    manual_captions. This function does not fetch caption text.
    """
    english: list[object] = []
    for item in transcripts:
        code = getattr(item, "language_code", None)
        generated = getattr(item, "is_generated", None)
        if not isinstance(code, str) or generated not in (True, False):
            raise RuntimeError("transcript is missing language_code or is_generated")
        folded = code.lower()
        if folded == "en" or folded.startswith("en-"):
            english.append(item)
    if not english:
        raise RuntimeError("no English transcript is available")
    manual = [item for item in english if getattr(item, "is_generated", None) is False]
    chosen = manual[0] if manual else english[0]
    generated = getattr(chosen, "is_generated", None)
    if generated is True:
        return chosen, "auto_captions"
    if generated is False:
        return chosen, "manual_captions"
    raise RuntimeError("transcript.is_generated is missing")


def stage_urls(
    urls: Sequence[str],
    *,
    channel_handle: str | None = None,
    staged_dir: Path | None = None,
    on_network: NetworkHook | None = None,
) -> int:
    """Stage each URL. Return 0 only when every URL was staged.

    Any beyond_vault_scope URL rejects the whole batch before ``on_network``.
    """
    if not urls:
        print("at least one --url or --urls-file entry is required", file=sys.stderr)
        return 2
    plans: list[dict[str, str]] = []
    rejections: list[BeyondVaultScope] = []
    for url in urls:
        try:
            plans.append(prepare_target(url, channel_handle))
        except BeyondVaultScope as exc:
            rejections.append(exc)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    if rejections:
        for exc in rejections:
            print(str(exc), file=sys.stderr)
        return 1
    destination = staged_dir or STAGED_DIR
    destination.mkdir(parents=True, exist_ok=True)
    failed = False
    for plan in plans:
        try:
            if plan["kind"] == "web_page":
                _stage_web(plan, destination, on_network)
            else:
                _stage_youtube(plan, destination, on_network)
        except Exception as exc:
            failed = True
            print(str(exc), file=sys.stderr)
    return 1 if failed else 0


def prepare_target(url: str, channel_handle: str | None) -> dict[str, str]:
    """Classify one URL. This reads the local allowlists and does not open a socket."""
    classified = classify_external_source(url)
    if is_youtube_host(classified.host):
        return _prepare_youtube(url, channel_handle)
    if classified.tier != 4 or classified.matched_domain is None or classified.org_name is None:
        raise BeyondVaultScope(url)
    parts = urlsplit(classified.url)
    if parts.scheme != "https":
        raise ValueError("https is required")
    return {
        "kind": "web_page",
        "url": classified.url,
        "canonical_source": classified.matched_domain,
        "source_org": classified.org_name,
    }


def _prepare_youtube(url: str, channel_handle: str | None) -> dict[str, str]:
    video_id = youtube_video_id(url)
    if channel_handle is None or video_id is None:
        raise BeyondVaultScope(url)
    handle = channel_handle.strip()
    channel = classify_external_source(f"https://www.youtube.com/{handle}")
    if channel.tier != 4 or channel.matched_channel is None or channel.org_name is None:
        raise BeyondVaultScope(url)
    page = classify_external_source(url)
    embedded = page.matched_channel
    if embedded not in (None, "") and embedded != channel.matched_channel:
        raise BeyondVaultScope(url)
    canonical = youtube_cache_url(channel.matched_channel, video_id)
    locked = classify_external_source(canonical)
    if locked.tier != 4 or locked.matched_channel != channel.matched_channel:
        raise BeyondVaultScope(url)
    return {
        "kind": "youtube_transcript",
        "url": canonical,
        "video_id": video_id,
        "canonical_source": channel.matched_channel,
        "source_org": channel.org_name,
    }


def _stage_web(plan: dict[str, str], destination: Path, on_network: NetworkHook | None) -> None:
    final_url, html = _fetch_html(plan["url"], on_network)
    final = classify_external_source(final_url)
    if final.tier != 4 or final.matched_domain is None or final.org_name is None:
        raise BeyondVaultScope(final_url)
    if urlsplit(final_url).scheme != "https":
        raise RuntimeError("redirect did not stay on https")
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    title = clean_title("".join(parser.title_parts))
    if title.lower().startswith("just a moment"):
        raise RuntimeError("host returned a bot check instead of the page")
    body = normalize_text("".join(parser.parts))
    _write_staged(
        destination,
        kind="web_page",
        url=final.url,
        title=title,
        body=body,
        canonical_source=final.matched_domain,
        source_org=final.org_name,
        caption_quality="n/a",
        slug=slug_from_web_url(final.url),
    )


def _stage_youtube(plan: dict[str, str], destination: Path, on_network: NetworkHook | None) -> None:
    try:
        body, caption_quality = _fetch_transcript(plan["video_id"], on_network, plan["url"])
    except RuntimeError as exc:
        raise RuntimeError(str(exc)) from exc
    title = clean_title(f"{plan['source_org']} video {plan['video_id']}")
    _write_staged(
        destination,
        kind="youtube_transcript",
        url=plan["url"],
        title=title,
        body=body,
        canonical_source=plan["canonical_source"],
        source_org=plan["source_org"],
        caption_quality=caption_quality,
        slug=slug_from_youtube(plan["canonical_source"], plan["video_id"]),
    )


def _write_staged(
    destination: Path,
    *,
    kind: str,
    url: str,
    title: str,
    body: str,
    canonical_source: str,
    source_org: str,
    caption_quality: str,
    slug: str,
) -> None:
    doc: dict[str, object] = {
        "canonical_source": canonical_source,
        "caption_quality": caption_quality,
        "content_sha256": text_sha256(body),
        "fetched_at": utc_now_text(),
        "normalized_text": body,
        "referenced_verses": [],
        "slug": slug,
        "source_org": source_org,
        "source_type": kind,
        "summary_meta": summary_from_text(body),
        "title": title,
        "url": url,
    }
    path = destination / f"{slug}.json"
    path.write_bytes(dump_json(doc))
    print(f"staged {slug} sha256={doc['content_sha256']}")


def _fetch_transcript(video_id: str, on_network: NetworkHook | None, page_url: str) -> tuple[str, CaptionQuality]:
    """Fetch one English transcript with the youtube-transcript-api 1.x instance API."""
    import importlib

    try:
        module = importlib.import_module("youtube_transcript_api")
    except ImportError as exc:
        raise RuntimeError(
            "youtube_transcript_api is not installed. Install it with: pip install youtube-transcript-api"
        ) from exc
    api_cls = getattr(module, "YouTubeTranscriptApi", None)
    if api_cls is None:
        raise RuntimeError(
            "youtube_transcript_api is installed but YouTubeTranscriptApi is missing. "
            "Install a current 1.x release: pip install youtube-transcript-api"
        )
    if on_network is not None:
        on_network(page_url)
    ytt_api = api_cls()
    time.sleep(MIN_INTERVAL_SECONDS)
    transcript_list = ytt_api.list(video_id)
    chosen, quality = select_english_caption(list(transcript_list))
    fetch = getattr(chosen, "fetch", None)
    if not callable(fetch):
        raise RuntimeError("transcript has no fetch method")
    time.sleep(MIN_INTERVAL_SECONDS)
    fetched: Any = fetch()
    if not isinstance(fetched, Sequence) or isinstance(fetched, (str, bytes)):
        raise RuntimeError("transcript fetch did not return snippets")
    parts: list[str] = []
    for snippet in fetched:
        text = getattr(snippet, "text", None)
        if not isinstance(text, str) or text == "":
            raise RuntimeError("transcript snippet has no text")
        parts.append(text)
    return normalize_text("\n".join(parts)), quality


class _Throttle:
    def __init__(self, hook: NetworkHook | None) -> None:
        self.hook = hook
        self._last = 0.0
        self._robots: dict[str, RobotFileParser | Literal["missing"] | Literal["denied"]] = {}

    def finished(self) -> None:
        self._last = time.monotonic()

    def wait(self, url: str) -> None:
        if self.hook is not None:
            self.hook(url)
        if self._last:
            delay = MIN_INTERVAL_SECONDS - (time.monotonic() - self._last)
            if delay > 0:
                time.sleep(delay)

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        key = parts.netloc.lower()
        cached = self._robots.get(key)
        if cached == "denied":
            return False
        if cached == "missing":
            return True
        if isinstance(cached, RobotFileParser):
            return cached.can_fetch(USER_AGENT, url)
        robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
        self.wait(robots_url)
        parser, state = _read_robots(robots_url)
        self.finished()
        if parser is None:
            if state == "denied":
                self._robots[key] = "denied"
                return False
            self._robots[key] = "missing"
            return True
        self._robots[key] = parser
        return parser.can_fetch(USER_AGENT, url)


def _fetch_html(url: str, on_network: NetworkHook | None) -> tuple[str, str]:
    gate = _Throttle(on_network)
    if not gate.allowed(url):
        raise RuntimeError(f"robots.txt disallows {url}")

    class _Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(
            self,
            req: urllib.request.Request,
            fp: Any,
            code: int,
            msg: str,
            headers: Any,
            newurl: str,
        ) -> urllib.request.Request | None:
            classified = classify_external_source(newurl)
            if classified.tier != 4 or classified.matched_domain is None:
                raise BeyondVaultScope(newurl)
            gate.finished()
            if not gate.allowed(newurl):
                raise RuntimeError(f"robots.txt disallows {newurl}")
            gate.wait(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(_Redirect)
    gate.wait(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
    with opener.open(request, timeout=30) as response:
        content_type = response.headers.get_content_type()
        if content_type not in {"text/html", "application/xhtml+xml"}:
            raise RuntimeError(f"unsupported content type {content_type}")
        raw = _read_limited(response, _MAX_BYTES)
        final_url = str(response.geturl())
        charset = response.headers.get_content_charset()
    gate.finished()
    return final_url, _decode_html(raw, charset)


def _read_robots(robots_url: str) -> tuple[RobotFileParser | None, Literal["missing", "denied", "ok"]]:
    request = urllib.request.Request(robots_url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = _read_limited(response, _ROBOTS_BYTES)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, "missing"
        if exc.code in {401, 403}:
            return None, "denied"
        raise
    parser = RobotFileParser()
    parser.parse(raw.decode("utf-8", "replace").splitlines())
    return parser, "ok"


def _read_limited(response: Any, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = response.read(65536)
        if not isinstance(block, bytes):
            raise RuntimeError("response body is not bytes")
        if block == b"":
            break
        total += len(block)
        if total > limit:
            raise RuntimeError(f"response exceeds {limit} bytes")
        chunks.append(block)
    return b"".join(chunks)


def _decode_html(raw: bytes, charset: str | None) -> str:
    encoding = charset or "utf-8"
    try:
        return raw.decode(encoding, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _urls_from_file(path: Path) -> list[str]:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError(f"{path} is not LF-only")
    urls: list[str] = []
    for line in raw.decode("utf-8").split("\n"):
        text = line.strip()
        if text == "" or text.startswith("#"):
            continue
        urls.append(text)
    return urls


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage Tier 4 pages into db/temp/tier4_staged/")
    parser.add_argument("--url", action="append", default=[], help="Allowlisted https URL. Repeatable.")
    parser.add_argument("--urls-file", help="LF-only file with one URL per line")
    parser.add_argument("--channel-handle", help="Allowlisted @handle for a YouTube video URL")
    args = parser.parse_args(argv)
    urls = list(args.url)
    if args.urls_file:
        urls.extend(_urls_from_file(Path(args.urls_file)))
    return stage_urls(urls, channel_handle=args.channel_handle)


if __name__ == "__main__":
    sys.exit(main())
