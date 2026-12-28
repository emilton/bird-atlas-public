"""Compute the end of an evening replay offline, using the station's local day."""
from datetime import datetime, time, timedelta, timezone
import json
from math import acos, asin, atan2, cos, degrees, radians, sin
import os
from pathlib import Path


# Display-only fallback. Never change the recorder's location or species filter.
# https://www.timeanddate.com/worldclock/usa/chicago
CHICAGO = (41.8833, -87.6333)
J2000 = datetime(2000, 1, 1, 12, tzinfo=timezone.utc).timestamp()


def _recorder_location():
    """Read the Pi's own recorder configuration without changing any settings."""
    path = Path.home() / ".config/bird-atlas/recorder/field.yaml"
    try:
        text = path.read_text()
        try:
            settings = json.loads(text)  # Initial config written by codec_zero.py.
        except json.JSONDecodeError:
            # The installed Pi recorder already uses PyYAML for managed updates.
            import yaml
            try:
                settings = yaml.safe_load(text)
            except yaml.YAMLError:
                return {}
    except (OSError, ValueError, ImportError, RecursionError):
        return {}
    birdnet = settings.get("birdnet") if isinstance(settings, dict) else None
    return birdnet if isinstance(birdnet, dict) else {}


def _coordinates(lat, lon):
    if isinstance(lat, bool) or isinstance(lon, bool):
        return None
    try:
        lat, lon = float(lat), float(lon)
    except (ValueError, TypeError, OverflowError):
        return None
    if not (-90 < lat < 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _location():
    # A partial override must never combine coordinates from two locations.
    override = _coordinates(os.getenv("BIRD_ATLAS_LATITUDE"), os.getenv("BIRD_ATLAS_LONGITUDE"))
    if override:
        return override
    settings = _recorder_location()
    location = _coordinates(settings.get("latitude"), settings.get("longitude"))
    configured = settings.get("locationconfigured", settings.get("locationConfigured"))
    # Older recorder files omit the flag. Their default 0, 0 means unset.
    if location and (configured is True or (configured is None and location != (0, 0))):
        return location
    return CHICAGO


def _sunrise(midnight_utc, latitude, longitude):
    """Approximate sunrise at a level horizon. East longitude is positive."""
    latitude = radians(latitude)
    # Start at 06:00 mean solar time, then refine at the estimated sunrise.
    stamp = midnight_utc + 60 * (360 - 4 * longitude)
    for _ in range(3):
        # US Naval Observatory, https://aa.usno.navy.mil/faq/sun_approx
        days = (stamp - J2000) / 86400
        anomaly = radians(357.529 + 0.98560028 * days)
        mean = 280.459 + 0.98564736 * days
        ecliptic = radians(mean + 1.915 * sin(anomaly) + 0.020 * sin(2 * anomaly))
        tilt = radians(23.439 - 0.00000036 * days)
        declination = asin(sin(tilt) * sin(ecliptic))
        ascension = degrees(atan2(cos(tilt) * sin(ecliptic), cos(ecliptic)))
        equation_minutes = 4 * ((mean - ascension + 180) % 360 - 180)

        # NOAA, https://gml.noaa.gov/grad/solcalc/solareqns.PDF
        # 90.833 degrees accounts for refraction and the Sun's apparent radius.
        cosine = ((cos(radians(90.833)) - sin(latitude) * sin(declination))
                  / (cos(latitude) * cos(declination)))
        if not -1 <= cosine <= 1:
            return None  # Polar day or night.
        hour_angle = degrees(acos(cosine))
        stamp = midnight_utc + 60 * (720 - 4 * (longitude + hour_angle) - equation_minutes)
    return stamp


def cutoff_epoch(day):
    """POSIX seconds 30 minutes before sunrise on the next local date, or None."""
    location = _location()
    morning = day + timedelta(days=1)
    midnight = datetime.combine(morning, time.min, tzinfo=timezone.utc).timestamp()
    # Choose by the Pi's local calendar at sunrise. The previous evening's
    # UTC offset may be wrong across a clock change or the international date line.
    for shift in (0, -86400, 86400):
        sunrise = _sunrise(midnight + shift, *location)
        if sunrise is not None and datetime.fromtimestamp(sunrise).date() == morning:
            return sunrise - 30 * 60
    return None
