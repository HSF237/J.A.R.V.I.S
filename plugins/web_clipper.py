"""
plugins/web_clipper.py — SSRF-safe Web Clipper straight into Second Brain RAG.

Fetches public HTTP/HTTPS pages with `httpx`, extracts readable text via
`BeautifulSoup`, saves Markdown into `memory/clips/` (git-ignored), and indexes
the folder into `core/rag.py`. Blocks localhost, private/loopback/link-local IPs,
and non-HTTP schemes.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from core.rag import LocalRagIndex

_CLIPS_DIR = Path(__file__).resolve().parent.parent / "memory" / "clips"

PLUGIN = {
    "name": "web_clipper",
    "description": (
        "Clip a public web article (http/https), extract clean text, save it to "
        "memory/clips/ as Markdown, and auto-index it into your Second Brain RAG."
    ),
    "brief": "Clip a web page into Markdown and index it into Second Brain.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "url": {"type": "STRING", "description": "Public http/https URL to clip."},
        },
        "required": ["url"],
    },
}


def is_safe_public_url(url: str) -> bool:
    """Reject non-HTTP(S) schemes and loopback/private/link-local targets."""
    try:
        parsed = urlparse((url or "").strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
            return False
        try:
            ip = ipaddress.ip_address(host)
            return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)
        except ValueError:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                addr = info[4][0]
                ip = ipaddress.ip_address(addr)
                if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                    return False
            return True
    except Exception:
        return False


def extract_readable_html(html: str) -> tuple[str, str]:
    """Return (title, plain_text) from HTML using BeautifulSoup or regex fallback."""
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html or "", "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer"]):
            tag.decompose()
        title = (soup.title.string.strip() if soup.title and soup.title.string else "Clipped Page")[:80]
        text = "\n".join(ln.strip() for ln in soup.get_text("\n").splitlines() if ln.strip())
        return title, text[:30_000]
    except Exception:
        title_m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.I | re.S)
        title = re.sub(r"\s+", " ", title_m.group(1)).strip()[:80] if title_m else "Clipped Page"
        stripped = re.sub(r"<[^>]+>", " ", html or "")
        return title, re.sub(r"\s+", " ", stripped).strip()[:30_000]


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        url = str((parameters or {}).get("url") or "").strip()
        if not is_safe_public_url(url):
            return "Blocked: URL must be a public http or https address."
        import httpx
        with httpx.Client(follow_redirects=False, timeout=12.0) as client:
            resp = client.get(url, headers={"User-Agent": "JARVIS-WebClipper/1.0"})
            if resp.status_code != 200:
                return f"Could not fetch page (HTTP {resp.status_code})."
            title, body = extract_readable_html(resp.text)
        _CLIPS_DIR.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", title).strip("_")[:40] or "clip"
        out = _CLIPS_DIR / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{slug}.md"
        md = f"# {title}\n\nSource: {url}\n\n{body}\n"
        out.write_text(md, encoding="utf-8")
        LocalRagIndex().index_folder(_CLIPS_DIR)
        if player is not None:
            try:
                player.show_content(f"CLIPPED: {title[:32]}", body[:3500])
            except Exception:
                pass
        return f"Clipped '{title}' and indexed it into your Second Brain."
    except Exception as e:
        return f"Web clipper error: {e}"
