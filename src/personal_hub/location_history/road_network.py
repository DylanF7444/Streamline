"""Explicit, area-only OSM road downloads; no recorded coordinates or timestamps."""

import json
import math
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

import certifi

from personal_hub.feeds.security import validate_host_addresses
from personal_hub.location_history.road_matching import HIGHWAYS, RoadGraph, RoadMatchError

ROAD_HOST = "overpass-api.de"
MAX_ROAD_BYTES = 8_000_000


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download_roads(bounds, *, allowed, opener=None, resolver=None):
    """One bounded request, no retries, disk cache, redirects or provider error bodies."""

    def check():
        if not allowed():
            raise RoadMatchError("Road download stopped. Network refresh may be paused.")

    check()  # Before query construction, DNS, TLS or transport.
    south, west, north, east = bounds
    if not (-85 <= south < north <= 85 and -180 <= west < east <= 180):
        raise RoadMatchError("Road download area is invalid.")
    width = (east - west) * 111_320 * math.cos(math.radians((north + south) / 2))
    height = (north - south) * 111_320
    if width > 20_000 or height > 20_000 or width * height > 100_000_000:
        raise RoadMatchError("Road download area exceeds 100 km². Choose a smaller range.")
    box = ",".join(f"{value:.2f}" for value in bounds)
    highways = "|".join(sorted(HIGHWAYS))
    query = (
        "[out:json][timeout:20][maxsize:16000000];"
        f'way["highway"~"^({highways})$"]({box});out body geom;'
    )
    deadline = time.monotonic() + 30
    try:
        validate_host_addresses(ROAD_HOST, 443, resolver=resolver)
        check()
        if opener is None:
            context = ssl.create_default_context(cafile=certifi.where())
            check()
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                _NoRedirects(),
                urllib.request.HTTPSHandler(context=context),
            ).open
        request = urllib.request.Request(
            f"https://{ROAD_HOST}/api/interpreter",
            data=urllib.parse.urlencode({"data": query}).encode("ascii"),
            headers={
                "User-Agent": "PersonalHub/0.1.0 (local travel road matching)",
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "Accept-Encoding": "identity",
            },
        )
        check()
        with opener(request, timeout=20) as response:
            if getattr(response, "status", 200) != 200:
                raise RoadMatchError("Road provider is unavailable. Try again later.")
            length = response.headers.get("Content-Length")
            if length and int(length) > MAX_ROAD_BYTES:
                raise RoadMatchError("Road data exceeds its size limit. Choose a smaller range.")
            body = bytearray()
            while True:
                check()
                if time.monotonic() > deadline:
                    raise RoadMatchError("Road download timed out. Try again later.")
                chunk = response.read(min(65_536, MAX_ROAD_BYTES + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > MAX_ROAD_BYTES:
                    raise RoadMatchError(
                        "Road data exceeds its size limit. Choose a smaller range."
                    )
        check()
        payload = json.loads(body)
        check()
        return RoadGraph(payload, bounds)
    except RoadMatchError:
        raise
    except (OSError, ValueError, RuntimeError, RecursionError, urllib.error.URLError) as error:
        raise RoadMatchError("Road provider is unavailable or returned invalid data.") from error
