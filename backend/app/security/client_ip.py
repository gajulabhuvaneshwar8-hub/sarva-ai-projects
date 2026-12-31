"""Shared trusted-proxy client IP extraction with strict CIDR and IP validation."""

import ipaddress

from fastapi import Request

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_trusted_proxy_cidrs(raw: str) -> tuple[IPNetwork, ...]:
    """Parse comma-separated IPv4/IPv6 CIDR entries into immutable network objects."""
    if not raw or not raw.strip():
        return ()
    networks: list[IPNetwork] = []
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        networks.append(ipaddress.ip_network(token, strict=False))
    return tuple(networks)


def _parse_ip(raw: str | None) -> IPAddress | None:
    if not raw:
        return None
    token = raw.strip()
    if not token:
        return None
    try:
        return ipaddress.ip_address(token)
    except ValueError:
        return None


def _is_trusted_proxy(ip: IPAddress, trusted_networks: tuple[IPNetwork, ...]) -> bool:
    return any(ip in net for net in trusted_networks)


def extract_client_ip(
    request: Request,
    *,
    trust_proxy_headers: bool = False,
    trusted_proxy_cidrs: str = "",
) -> str:
    """Resolve the client IP without trusting spoofed forwarding headers.

    Only consults `X-Forwarded-For` when ALL hold:
    - `trust_proxy_headers` is True
    - `trusted_proxy_cidrs` specifies at least one valid CIDR/host network
    - the immediate peer (`request.client.host`) is a valid IP inside those networks

    Parses `X-Forwarded-For` strictly right-to-left, skipping only valid trusted proxy
    hops and stopping immediately at any malformed entry. Returns `"unknown"` when no
    client host is available.
    """
    peer_raw = request.client.host if request.client and request.client.host else None
    if not peer_raw:
        return "unknown"

    peer_ip = _parse_ip(peer_raw)
    if not trust_proxy_headers or peer_ip is None:
        return str(peer_ip) if peer_ip is not None else peer_raw[:64]

    try:
        trusted_networks = parse_trusted_proxy_cidrs(trusted_proxy_cidrs)
    except ValueError:
        return str(peer_ip)

    if not trusted_networks or not _is_trusted_proxy(peer_ip, trusted_networks):
        return str(peer_ip)

    forwarded = request.headers.get("X-Forwarded-For")
    if not forwarded:
        return str(peer_ip)

    last_valid_ip: IPAddress = peer_ip
    for raw_hop in reversed(forwarded.split(",")):
        candidate = _parse_ip(raw_hop)
        if candidate is None:
            # Stop immediately on malformed hop so attackers cannot bypass proxy validation.
            return str(last_valid_ip)
        last_valid_ip = candidate
        if not _is_trusted_proxy(candidate, trusted_networks):
            return str(candidate)

    return str(last_valid_ip)
