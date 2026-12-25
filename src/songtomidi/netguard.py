"""Outbound requests to addresses that the user gave (a pasted link): only to public internet hosts, and with a limit.

A pasted link can point to this computer (127.0.0.1), to the home network (a router at 192.168.1.1) or to a cloud
metadata address (169.254.169.254). SongToMIDI does not open such addresses: a web page that the user copied a link
from must not make SongToMIDI read or change devices on the user's own network. Each redirect is checked too.

The fixed services (YouTube, SoundCloud, Spotify, Apple, Deezer) are not checked: their host names are in the code,
and a VPN in "fake IP" mode gives them addresses that are not public. That mode uses 198.18.0.0/15, so those addresses
count as public here too. When the computer cannot find a host itself but uses a proxy, the proxy finds it: then
there is no address to check.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

MAX_PAGE = 4 * 1024 * 1024        # a music page is at most a few hundred KB: read no more than 4 MB
MAX_REDIRECTS = 5
KNOWN_HOSTS = ("youtube.com", "youtu.be", "googlevideo.com", "soundcloud.com", "sndcdn.com", "spotify.com",
               "spotify.link", "spoti.fi", "apple.com", "apple.co", "deezer.com", "deezer.page.link")
_FAKE_IP = ipaddress.ip_network("198.18.0.0/15")


class SongError(ValueError):
    """A link or a file that SongToMIDI cannot use. The text is for the user."""


class Blocked(SongError):
    """The address is not a public internet host (or not http/https)."""


def _public_ip(text: str) -> bool:
    ip = ipaddress.ip_address(text.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (ip.is_global or ip in _FAKE_IP) and not ip.is_multicast


def _known(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == h or host.endswith("." + h) for h in KNOWN_HOSTS)


def _proxied(url: str) -> bool:
    try:
        from urllib.request import getproxies, proxy_bypass

        host = urlsplit(url).hostname or ""
        return bool(getproxies().get(urlsplit(url).scheme)) and not proxy_bypass(host)
    except Exception:  # noqa: BLE001
        return False


def check_url(url: str, resolve=socket.getaddrinfo) -> str:
    """url when it is http(s) to a host whose every address is public; raises Blocked otherwise."""
    parts = urlsplit(url or "")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Blocked("SongToMIDI opens only http and https links.")
    host = parts.hostname
    if _known(host):
        return url
    try:
        addresses = {a[4][0] for a in resolve(host, parts.port or (443 if parts.scheme == "https" else 80),
                                               type=socket.SOCK_STREAM)}
    except (socket.gaierror, UnicodeError) as e:
        if _proxied(url):
            return url                                     # the proxy finds the host
        raise ConnectionError(f"cannot find the host {host}") from e     # a network problem, not a blocked address
    if not addresses or not all(_public_ip(a) for a in addresses):
        raise Blocked("That link goes to this computer or to a device on the local network. SongToMIDI opens only "
                      "links to the internet.")
    return url


class Page:
    def __init__(self, url: str, content: bytes, encoding: str | None):
        self.url, self.content = url, content
        try:
            self.text = content.decode(encoding or "utf-8", "replace")
        except LookupError:                                 # a character set name that Python does not know
            self.text = content.decode("utf-8", "replace")

    def json(self):
        import json

        return json.loads(self.content)


def get_page(url: str, headers: dict, timeout, session=None, resolve=socket.getaddrinfo) -> Page:
    """GET a page from a public host: every redirect checked, at most MAX_PAGE bytes read. Raises Blocked, or
    requests.HTTPError for an error status."""
    import requests

    get = (session or requests).get
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url, resolve)
        r = get(url, headers=headers, timeout=timeout, stream=True, allow_redirects=False)
        try:
            if r.is_redirect and r.headers.get("Location"):
                url = urljoin(url, r.headers["Location"])
                continue
            r.raise_for_status()
            data = bytearray()
            for chunk in r.iter_content(64 * 1024):
                data += chunk
                if len(data) > MAX_PAGE:
                    raise Blocked("That page is too large to be a music page.")
            return Page(url, bytes(data), r.encoding)
        finally:
            r.close()
    raise Blocked("That link has too many redirects.")
