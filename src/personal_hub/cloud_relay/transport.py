"""Public-address-only HTTPS requests with DNS validation at socket connection time."""

from __future__ import annotations

import ipaddress
import json
import ssl

import certifi

from personal_hub.cloud_relay.protocol import MAX_RESPONSE, relay_origin


class RelayError(ValueError):
    """Fixed safe error text, never containing network response content or secrets."""


async def request(origin, method, path, token, payload=None, *, blocked=lambda: False):
    if blocked():
        raise RelayError("Cloud relay paused. Queued records are preserved.")
    origin = relay_origin(origin)
    if not path.startswith("/v1/") or "?" in path or "#" in path or ".." in path:
        raise RelayError("Invalid relay request.")
    from aiohttp import ClientSession, ClientTimeout, DummyCookieJar, TCPConnector
    from aiohttp.resolver import ThreadedResolver

    class PublicResolver(ThreadedResolver):
        async def resolve(self, host, port=0, family=0):
            if blocked():
                raise RelayError("Cloud relay paused.")
            addresses = await super().resolve(host, port, family)
            if not addresses or any(
                not ipaddress.ip_address(item["host"]).is_global
                or ipaddress.ip_address(item["host"]).is_multicast
                for item in addresses
            ):
                raise RelayError("Relay must resolve only to public internet addresses.")
            return addresses

    try:
        connector = TCPConnector(
            resolver=PublicResolver(), ssl=ssl.create_default_context(cafile=certifi.where())
        )
        async with ClientSession(
            connector=connector,
            timeout=ClientTimeout(total=20, connect=10),
            trust_env=False,
            auto_decompress=False,
            cookie_jar=DummyCookieJar(),
        ) as client:
            if blocked():
                raise RelayError("Cloud relay paused.")
            async with client.request(
                method,
                origin + path,
                json=payload,
                headers={"Authorization": "Bearer " + token, "Accept-Encoding": "identity"},
                allow_redirects=False,
            ) as response:
                if response.status == 404:
                    raise RelayError("Relay connection was removed or is unavailable. Pair again.")
                if response.status in {401, 403}:
                    raise RelayError("Relay credential rejected. Check setup or pair again.")
                if response.status == 429:
                    raise RelayError("Relay is busy or full. Records stay queued; retry later.")
                if response.status not in {200, 201}:
                    raise RelayError("Relay request failed. Records stay queued; retry later.")
                data = bytearray()
                async for part in response.content.iter_chunked(65536):
                    data.extend(part)
                    if len(data) > MAX_RESPONSE:
                        raise RelayError("Relay response exceeded its size limit.")
                if blocked():
                    raise RelayError("Cloud relay paused.")
                result = json.loads(data)
                if not isinstance(result, dict):
                    raise RelayError("Invalid relay response.")
                return result
    except RelayError:
        raise
    except Exception:
        raise RelayError(
            "Cannot securely reach the relay. Records stay queued; retry later."
        ) from None
