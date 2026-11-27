"""Build the private, read-only NAS album catalog on a workstation."""

import argparse
from contextlib import closing
import csv
from datetime import datetime, timezone
from hashlib import file_digest, sha256
from math import acos, cos, degrees, radians, sin, atan2, hypot
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
import onnxruntime as ort
from PIL import ExifTags, Image, ImageOps
from pillow_heif import register_heif_opener

if __package__:
    from .album_catalog import CATALOG, create_catalog_schema, publish_catalog
else:
    from album_catalog import CATALOG, create_catalog_schema, publish_catalog


SUPPORTED = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif", ".gif"}
PIPELINE_VERSION = 1


class VisualFeatures:
    def __init__(self, model_path):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(str(model_path), sess_options=options, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        self.version = sha256(model_path.read_bytes()).hexdigest()

    def encode(self, image):
        rgb = ImageOps.fit(image, (224, 224), Image.Resampling.LANCZOS)
        pixels = np.asarray(rgb, dtype=np.float32) / 255
        pixels = (pixels - np.float32([.485, .456, .406])) / np.float32([.229, .224, .225])
        scores = np.asarray(self.session.run(None, {self.input: pixels.transpose(2, 0, 1)[None]})[0], dtype=np.float32).ravel()
        if scores.size != 1000 or not np.isfinite(scores).all():
            raise ValueError("Expected a MobileNetV2 model with 1,000 finite scores")
        scores -= scores.mean()
        return unit(scores)


def unit(vector):
    norm = np.linalg.norm(vector)
    return vector / norm if norm else vector


def coordinate(gps, value, ref, positive, negative, limit):
    try:
        direction = gps[ref]
        if isinstance(direction, bytes):
            direction = direction.decode("ascii")
        if direction not in (positive, negative):
            return None
        d, m, s = map(float, gps[value])
        angle = d + m / 60 + s / 3600
        return angle * (-1 if direction == negative else 1) if 0 <= angle <= limit else None
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        return None


def metadata(image):
    exif = image.getexif()
    dates = exif.get_ifd(ExifTags.IFD.Exif)
    taken_at = None
    for raw in (dates.get(36867), dates.get(36868), exif.get(306)):
        if not raw:
            continue
        try:
            taken_at = datetime.strptime(str(raw)[:19], "%Y:%m:%d %H:%M:%S").isoformat()
            break
        except ValueError:
            continue
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    lat = coordinate(gps, 2, 1, "N", "S", 90)
    lon = coordinate(gps, 4, 3, "E", "W", 180)
    return taken_at, (lat, lon) if lat is not None and lon is not None else None


def write_preview(image, path, size):
    copy = ImageOps.contain(image, (size, size), Image.Resampling.LANCZOS)
    copy.info.clear()
    temporary = path.with_suffix(".tmp")
    copy.save(temporary, "WEBP", quality=83)
    temporary.replace(path)


def scan(source, media, cache, encoder):
    seen = set()
    for path in sorted(source.rglob("*")):
        if path.suffix.lower() not in SUPPORTED or not path.is_file() or not path.resolve().is_relative_to(source):
            continue
        try:
            stat = path.stat()
            key = sha256(f"{path}|{stat.st_size}|{stat.st_mtime_ns}|{PIPELINE_VERSION}".encode()).hexdigest()
            known = cache.execute("SELECT id FROM assets WHERE key = ?", (key,)).fetchone()
            if known:
                photo_id = known[0]
            else:
                with path.open("rb") as stream:
                    photo_id = file_digest(stream, "sha256").hexdigest()[:24]
            if photo_id in seen:
                continue
            thumb, preview = (media / f"{key}-{size}.webp" for size in (360, 1440))
            cached = cache.execute("SELECT features FROM features WHERE key = ? AND model = ?", (key, encoder.version)).fetchone()
            with Image.open(path) as original:
                taken_at, gps = metadata(original)
                if not cached or not thumb.is_file() or not preview.is_file():
                    image = ImageOps.exif_transpose(original).convert("RGB")
                    if not thumb.is_file():
                        write_preview(image, thumb, 360)
                    if not preview.is_file():
                        write_preview(image, preview, 1440)
                if cached:
                    features = np.frombuffer(cached[0], dtype=np.float32)
                else:
                    features = encoder.encode(image)
                    cache.execute("INSERT OR REPLACE INTO features VALUES (?, ?, ?)", (key, encoder.version, features.tobytes()))
                if not known:
                    cache.execute("INSERT OR REPLACE INTO assets VALUES (?, ?)", (key, photo_id))
                cache.commit()
            seen.add(photo_id)
            yield photo_id, path.stem, taken_at, gps, key, features
        except OSError as error:
            print(f"Skipped {path.relative_to(source)}: {error}")


class Groups:
    def __init__(self, minimum_similarity):
        self.minimum_similarity = minimum_similarity
        self.centers = []
        self.totals = []

    def assign(self, vector):
        if self.centers:
            scores = self.centers @ vector
            best = int(np.argmax(scores))
            if scores[best] >= self.minimum_similarity:
                self.totals[best] += vector
                self.centers[best] = unit(self.totals[best])
                return best + 1
        self.centers.append(vector)
        self.totals.append(vector.copy())
        return len(self.centers)


def gps_vector(lat, lon):
    lat, lon = radians(lat), radians(lon)
    return np.array([cos(lat) * cos(lon), cos(lat) * sin(lon), sin(lat)])


def load_names(path):
    if not path:
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [(row["name"], gps_vector(float(row["latitude"]), float(row["longitude"])))
                for row in csv.DictReader(stream)]


def place_names(centers, names, radius):
    result = []
    for index, (x, y, z) in enumerate(centers, 1):
        lat, lon = degrees(atan2(z, hypot(x, y))), degrees(atan2(y, x))
        label = f"地点 {index:02d} · {lat:.3f}, {lon:.3f}"
        if names:
            name, vector = max(names, key=lambda item: np.dot(item[1], (x, y, z)))
            if acos(np.clip(np.dot(vector, (x, y, z)), -1, 1)) * 6371 <= radius:
                label = name
        result.append((index, label, lat, lon))
    return result


def write_event_drafts(catalog):
    rows = catalog.execute("""
        SELECT id, taken_at, place, theme, title
        FROM photos WHERE taken_at IS NOT NULL AND id NOT IN (SELECT photo_id FROM event_draft_photos)
        ORDER BY taken_at, id
    """).fetchall()
    group = []

    def store(photos):
        if not photos:
            return
        first = photos[0]
        event_id = f"draft-{first[0]}"
        place = next((item[2] for item in photos if item[2]), 0)
        label = catalog.execute("SELECT label FROM places WHERE id = ?", (place,)).fetchone()
        catalog.execute("INSERT INTO event_drafts VALUES (?, ?, ?)", (event_id, first[1][:10], label[0] if label else None))
        catalog.executemany(
            "INSERT INTO event_draft_photos VALUES (?, ?, ?, ?, ?)",
            ((event_id, row[0], index, row[4], row[1]) for index, row in enumerate(photos)),
        )

    for row in rows:
        if group:
            first, previous = group[0], group[-1]
            elapsed = (datetime.fromisoformat(row[1]) - datetime.fromisoformat(previous[1])).total_seconds() / 60
            span = (datetime.fromisoformat(row[1]) - datetime.fromisoformat(first[1])).total_seconds() / 60
            known_places = {item[2] for item in group if item[2]}
            same_place = row[2] in known_places
            conflicting_place = bool(row[2] and known_places and not same_place)
            similar = row[3] in {item[3] for item in group}
            nearby = elapsed <= 15 or (same_place and elapsed <= 150) or (similar and elapsed <= 90)
            if len(group) >= 100 or row[1][:10] != first[1][:10] or span > 240 or conflicting_place or not nearby:
                store(group)
                group = []
        group.append(row)
    store(group)


def restore_event_plan(catalog, previous, rebuild):
    if rebuild:
        return uuid4().hex
    if not previous.is_file():
        return None
    with closing(sqlite3.connect(previous.as_uri() + "?mode=ro", uri=True)) as database:
        if "event_rebuild_id" not in {row[1] for row in database.execute("PRAGMA table_info(info)")}:
            return None
        catalog.executemany("INSERT INTO event_drafts VALUES (?, ?, ?)", database.execute("SELECT * FROM event_drafts"))
        catalog.executemany(
            "INSERT INTO event_draft_photos VALUES (?, ?, ?, ?, ?)",
            database.execute("SELECT * FROM event_draft_photos"),
        )
        return database.execute("SELECT event_rebuild_id FROM info").fetchone()[0]


def build(args):
    source, output = args.source.resolve(), args.output.resolve()
    if not source.is_dir() or output.is_relative_to(source) or source.is_relative_to(output):
        raise SystemExit("Choose separate input photo and output directories.")
    register_heif_opener()
    encoder = VisualFeatures(args.model)
    names = load_names(args.places)
    media = output / "media"
    media.mkdir(parents=True, exist_ok=True)
    cache_path = args.cache.resolve() if args.cache else output.parent / ".album-features.sqlite3"
    if cache_path.is_relative_to(output) or cache_path.is_relative_to(source):
        raise SystemExit("The private feature cache must be outside the source and deployment folders.")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    visual, places = Groups(args.similarity), Groups(cos(args.place_radius / 6371))

    with TemporaryDirectory(dir=output) as directory:
        database = Path(directory) / CATALOG
        with closing(sqlite3.connect(cache_path)) as cache, closing(sqlite3.connect(database)) as catalog:
            cache.execute("CREATE TABLE IF NOT EXISTS features (key TEXT, model TEXT, features BLOB, PRIMARY KEY(key, model))")
            cache.execute("CREATE TABLE IF NOT EXISTS assets (key TEXT PRIMARY KEY, id TEXT NOT NULL)")
            create_catalog_schema(catalog)
            count = 0
            for photo_id, title, taken_at, gps, key, features in scan(source, media, cache, encoder):
                place = places.assign(gps_vector(*gps)) if gps else 0
                catalog.execute("INSERT INTO photos VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (photo_id, title, taken_at, taken_at[:7] if taken_at else "", place, visual.assign(features), key))
                count += 1
            if not count:
                raise SystemExit("No readable photos. The previous catalog was preserved.")
            catalog.executemany("INSERT INTO places VALUES (?, ?, ?, ?)", place_names(places.centers, names, args.place_radius))
            rebuild_id = restore_event_plan(catalog, output / CATALOG, args.rebuild_events)
            write_event_drafts(catalog)
            catalog.execute("INSERT INTO info VALUES (?, ?, ?, ?)",
                            (datetime.now(timezone.utc).isoformat(), "MobileNetV2", args.demo, rebuild_id))
            catalog.commit()
        publish_catalog(database, output / CATALOG)
    print(f"Indexed {count} photos, {len(places.centers)} places, {len(visual.centers)} visual groups.")
    print(output / CATALOG)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Original photos, read-only")
    parser.add_argument("--output", type=Path, required=True, help="Private deployment data directory")
    parser.add_argument("--model", type=Path, required=True, help="ONNX Model Zoo mobilenetv2-12-qdq.onnx")
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--places", type=Path, help="Optional local CSV with name,latitude,longitude columns")
    parser.add_argument("--demo", action="store_true", help="Label a catalog made with sample photos")
    parser.add_argument("--rebuild-events", action="store_true", help="Explicitly regroup AI drafts; preserve saved edits")
    parser.add_argument("--place-radius", type=float, default=1.0, help="Location grouping radius in km")
    parser.add_argument("--similarity", type=float, default=.55, help="Minimum cosine similarity for a visual group")
    args = parser.parse_args()
    if not 0 < args.place_radius <= 100 or not 0 < args.similarity <= 1:
        parser.error("Use a positive place radius up to 100 km and similarity between 0 and 1.")
    build(args)


if __name__ == "__main__":
    main()
