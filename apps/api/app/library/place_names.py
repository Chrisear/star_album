"""Offline place labels: turn EXIF coordinates into readable names.

The gazetteer below ships with the project, so the NAS never geocodes over the
network and photo coordinates never leave the device. Coordinates are matched to
the nearest entry within its radius; anything unmatched keeps a coordinate label,
which is honest rather than inventing a place.
"""
import json
import math
from pathlib import Path

GAZETTEER = Path(__file__).with_name('place_names.json')
EARTH_KM = 6371.0088


def load_entries(path=None):
    """Read the bundled gazetteer; a missing/corrupt file yields no names."""
    source = Path(path or GAZETTEER)
    try:
        payload = json.loads(source.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    entries = []
    for item in payload.get('entries', []):
        try:
            latitude = float(item['lat'])
            longitude = float(item['lng'])
            radius = float(item.get('radius_km', 15))
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180) or not 0 < radius <= 500:
            continue
        province = str(item.get('province') or '').strip()
        city = str(item.get('city') or '').strip()
        district = str(item.get('district') or '').strip()
        label = _compose(province, city, district)
        if not label:
            continue
        entries.append({'label': label, 'province': province, 'city': city,
                        'district': district, 'lat': latitude, 'lng': longitude,
                        'radius_km': radius})
    return entries


def _compose(province, city, district):
    """Drop duplicated segments: 上海市/上海市/市区 -> 上海市·市区."""
    parts = []
    for value in (province, city, district):
        if value and (not parts or parts[-1] != value):
            parts.append(value)
    return '·'.join(parts)


def distance_km(lat1, lng1, lat2, lng2):
    """Great-circle distance; used only for local nearest-match scoring."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def label_for(latitude, longitude, entries=None):
    """Return a readable place label, or None when nothing matches closely."""
    if not (isinstance(latitude, (int, float)) and isinstance(longitude, (int, float))):
        return None
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        return None
    entries = load_entries() if entries is None else entries
    best = None
    for entry in entries:
        km = distance_km(latitude, longitude, entry['lat'], entry['lng'])
        if km > entry['radius_km']:
            continue
        # Normalise so a tiny radius does not always beat a large one unfairly.
        score = km / entry['radius_km']
        if best is None or score < best[0]:
            best = (score, km, entry)
    if best is None:
        return None
    return best[2]['label']
