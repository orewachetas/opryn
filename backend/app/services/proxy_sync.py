from __future__ import annotations

import httpx

from app.core.config import get_settings


def build_caddy_route_payload(hostname: str, upstream_host: str, upstream_port: int) -> dict:
    """Build a Caddy JSON route configuration for a single *.opryn.dev host."""
    return {
        "@id": f"opryn-{hostname}",
        "match": [{"host": [hostname]}],
        "handle": [
            {
                "handler": "reverse_proxy",
                "upstreams": [{"dial": f"{upstream_host}:{upstream_port}"}],
            }
        ],
        "terminal": True,
    }


def sync_proxy_route(hostname: str, upstream_host: str, upstream_port: int) -> bool:
    """
    Push or update a dynamic host route in Caddy's Admin API.
    Returns True if synced, False if CADDY_ADMIN_URL is not configured.
    """
    admin_url = getattr(get_settings(), "caddy_admin_url", "")
    if not admin_url:
        return False

    payload = build_caddy_route_payload(hostname, upstream_host, upstream_port)
    route_id = payload["@id"]
    base = admin_url.rstrip("/")

    with httpx.Client(timeout=5.0, trust_env=False) as client:
        # Remove existing route if present, then insert at top of routes
        client.delete(f"{base}/id/{route_id}")
        resp = client.post(f"{base}/config/apps/http/servers/opryn_apps/routes", json=payload)
        resp.raise_for_status()
    return True


def remove_proxy_route(hostname: str) -> bool:
    """Remove a dynamic host route from Caddy's Admin API when stopped/suspended."""
    admin_url = getattr(get_settings(), "caddy_admin_url", "")
    if not admin_url:
        return False

    base = admin_url.rstrip("/")
    with httpx.Client(timeout=5.0, trust_env=False) as client:
        client.delete(f"{base}/id/opryn-{hostname}")
    return True
