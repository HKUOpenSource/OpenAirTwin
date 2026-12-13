"""WGS84 surface positions in the tangent East/North frame of a flat city scene."""
import math

A = 6378137.0
F = 1.0 / 298.257223563
B = A * (1 - F)
E2 = F * (2 - F)
MAX_LAT = 85.0511287798066


def wgs84_to_web_mercator(lon: float, lat: float) -> tuple[float, float]:
    if not (-180 <= lon <= 180 and -MAX_LAT < lat < MAX_LAT):
        raise ValueError("Position outside the Web Mercator range")
    return A * math.radians(lon), A * math.asinh(math.tan(math.radians(lat)))


def web_mercator_to_wgs84(x: float, y: float) -> tuple[float, float]:
    if max(abs(x), abs(y)) > math.pi * A:
        raise ValueError("Position outside the Web Mercator range")
    return math.degrees(x / A), math.degrees(math.atan(math.sinh(y / A)))


def _surface(lat_rad):
    sn = math.sin(lat_rad)
    radius = A / math.sqrt(1 - E2 * sn * sn)
    return radius * math.cos(lat_rad), radius * (1 - E2) * sn


class LocalFrame:
    """Rotate ECEF about the polar axis first so the origin has longitude zero."""

    def __init__(self, lon: float, lat: float):
        self.lon = lon
        phi = math.radians(lat)
        self.sin = math.sin(phi)
        self.cos = math.cos(phi)
        self.x0, self.z0 = _surface(phi)

    def project(self, lon: float, lat: float) -> tuple[float, float]:
        radius, z = _surface(math.radians(lat))
        delta = math.radians(lon - self.lon)
        x = radius * math.cos(delta)
        if x * self.cos + z * self.sin <= 0:
            raise ValueError("Footprint is outside the local hemisphere. Check the input CRS and origin")
        east = radius * math.sin(delta)
        north = (z - self.z0) * self.cos - (x - self.x0) * self.sin
        return east, north

    def unproject(self, east: float, north: float) -> tuple[float, float]:
        # Recover discarded Up by intersecting the local vertical with WGS84.
        x = self.x0 - north * self.sin
        z = self.z0 + north * self.cos
        a = (self.cos / A)**2 + (self.sin / B)**2
        b = x * self.cos / A**2 + z * self.sin / B**2
        c = (x*x + east*east) / A**2 + (z / B)**2 - 1
        if b*b < a*c:
            raise ValueError("Scene extent exceeds the local projection")
        up = -c / (b + math.sqrt(b*b - a*c))
        x += up * self.cos
        z += up * self.sin
        lon = self.lon + math.degrees(math.atan2(east, x))
        lat = math.degrees(math.atan2(z, (1 - E2) * math.hypot(x, east)))
        if not -180 <= lon <= 180 or not -MAX_LAT < lat < MAX_LAT:
            raise ValueError("Split a scene crossing the antimeridian or Web Mercator limit")
        return lon, lat
