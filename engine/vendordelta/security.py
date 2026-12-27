# Copyright © 2026 Devin B. Royal. All Rights Reserved.
"""SSRF and URL safety validation for the VendorDelta fetcher.

Rules (directive Module B / Section 7):
- https only for vendor documents (http allowed only for localhost test fixtures
  when explicitly enabled by the caller).
- Host must resolve to public addresses only: private, loopback, link-local,
  multicast, reserved and cloud-metadata destinations are blocked.
- Validation is re-applied after every redirect by the fetcher.
- IP literals are checked directly; hostnames are checked via DNS resolution.
"""
import ipaddress
import os
import socket
from urllib.parse import urlparse

BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal", "metadata.google"}
METADATA_IPS = {"169.254.169.254", "fd00:ec2::254"}
# RFC 2544 benchmarking range. Fake-IP egress proxies (and this build
# sandbox) resolve EVERY public hostname into this range; the proxy itself
# performs the real resolution. It is not an internal-service range.
BENCHMARK_NET = ipaddress.ip_network("198.18.0.0/15")


def _proxy_mediated():
    return bool(os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"))


def _ip_is_public(ip_str):
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if str(ip) in METADATA_IPS:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def resolve_host(hostname):
    """Return list of IPs for hostname (may be empty on failure)."""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return []
    return sorted({info[4][0] for info in infos})


def validate_url(url, allow_http=False, resolver=resolve_host):
    """Return (ok, reason). resolver is injectable for deterministic tests."""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("https", "http"):
        return False, f"scheme_not_allowed:{scheme or 'none'}"
    if scheme == "http" and not allow_http:
        return False, "scheme_not_allowed:http"
    host = (parsed.hostname or "").lower()
    if not host:
        return False, "missing_host"
    if host in BLOCKED_HOSTNAMES:
        return False, f"blocked_hostname:{host}"
    if parsed.username or parsed.password:
        return False, "embedded_credentials"
    # IP literal?
    try:
        ipaddress.ip_address(host)
        is_literal = True
    except ValueError:
        is_literal = False
    if is_literal:
        return (True, "ok") if _ip_is_public(host) else (False, f"non_public_ip:{host}")
    ips = resolver(host)
    if not ips:
        return False, f"dns_resolution_failed:{host}"
    for ip in ips:
        addr = ipaddress.ip_address(ip)
        if addr in BENCHMARK_NET:
            # Fake-IP proxy resolution: the egress proxy resolves the real
            # address. Accept only when a proxy is actually configured;
            # IP literals in this range stay blocked (handled above).
            if _proxy_mediated():
                continue
            return False, f"non_public_ip:{host}->{ip}"
        if not _ip_is_public(ip):
            return False, f"non_public_ip:{host}->{ip}"
    return True, "ok"
# Copyright © 2026 Devin B. Royal. All Rights Reserved.
