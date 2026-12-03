"""Distance and geocoding.

Distance is computed in PostgreSQL with the haversine formula (no PostGIS
needed). Geocoding uses Google's Geocoding API when GOOGLE_MAPS_API_KEY is set,
otherwise the built-in NZ place list.
"""
import json
import logging
import math
import urllib.parse
import urllib.request

from django.conf import settings
from django.db.models import F, FloatField, Value
from django.db.models.functions import ASin, Cos, Least, Radians, Sin, Sqrt

from . import nz_places

log = logging.getLogger(__name__)
EARTH_KM = 6371.0
NZ_BOUNDS = (-47.6, -34.0, 165.8, 178.9)  # lat min/max, lng min/max


def haversine_km(lat1, lng1, lat2, lng2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def distance_expression(lat, lng, lat_field="latitude", lng_field="longitude"):
    """SQL expression: km from (lat, lng) to each row."""
    lat_r, lng_r = math.radians(lat), math.radians(lng)
    dlat = Radians(F(lat_field)) - Value(lat_r)
    dlng = Radians(F(lng_field)) - Value(lng_r)
    a = (Sin(dlat / 2) * Sin(dlat / 2)
         + Value(math.cos(lat_r)) * Cos(Radians(F(lat_field))) * Sin(dlng / 2) * Sin(dlng / 2))
    return Value(2 * EARTH_KM) * ASin(Least(Value(1.0), Sqrt(a)), output_field=FloatField())


def in_nz(lat, lng):
    return lat is not None and lng is not None and NZ_BOUNDS[0] <= lat <= NZ_BOUNDS[1] and NZ_BOUNDS[2] <= lng <= NZ_BOUNDS[3]


def geocode(query):
    """Return {'name','region','lat','lng','source'} or None. Never raises."""
    if not query or not query.strip():
        return None
    local = nz_places.lookup(query) or nz_places.find_in_text(query)
    if settings.GOOGLE_MAPS_API_KEY:
        try:
            params = urllib.parse.urlencode({"address": query, "components": "country:NZ", "key": settings.GOOGLE_MAPS_API_KEY})
            with urllib.request.urlopen(f"https://maps.googleapis.com/maps/api/geocode/json?{params}", timeout=5) as r:
                data = json.load(r)
            if data.get("results"):
                res = data["results"][0]
                loc = res["geometry"]["location"]
                if in_nz(loc["lat"], loc["lng"]):
                    return {"name": res.get("formatted_address", query), "region": "", "lat": loc["lat"], "lng": loc["lng"], "source": "google"}
        except Exception as e:  # network, quota: fall back quietly
            log.warning("Geocoding failed, using built-in places: %s", e)
    if local:
        return local | {"source": "builtin"}
    return None
