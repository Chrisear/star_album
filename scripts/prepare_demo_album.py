"""Create an editable local sample album from the included vector illustrations."""

from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import sqlite3
from tempfile import TemporaryDirectory

from album_catalog import CATALOG, create_catalog_schema, publish_catalog

ASSETS = Path(__file__).resolve().parents[1] / "apps/web/public/demo"
EVENTS = (
    ("2024-07-18", 1, "宝宝出生", (1, 2)),
    ("2024-08-18", 1, "满月纪念", (3, 4)),
    ("2024-11-20", 1, "第一次翻身", (5, 6)),
    ("2025-01-25", 1, "第一次吃辅食", (7, 8)),
    ("2025-03-22", 1, "慢慢坐稳了", (2,)),
    ("2025-05-20", 1, "开始爬行", (3, 5)),
    ("2025-08-18", 1, "扶着站起来", (4,)),
    ("2025-10-04", 2, "走出第一步", (6, 7, 8)),
    ("2026-04-19", 2, "积木玩具时间", (1, 3, 5)),
    ("2026-07-18", 1, "两岁生日", (1, 2, 3, 4, 5, 6)),
)


def create_demo_archive(output):
    target = output / CATALOG
    if target.is_file():
        return
    media = output / "media"
    media.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        database = Path(temporary) / CATALOG
        with closing(sqlite3.connect(database)) as catalog:
            create_catalog_schema(catalog)
            catalog.executemany("INSERT INTO places VALUES (?, ?, NULL, NULL)", ((1, "家中"), (2, "公园")))
            catalog.execute("INSERT INTO info VALUES ('built-in-demo-1', 'builtin-vector-demo', 1, NULL)")
            keys = {}
            for artwork in range(1, 9):
                source = ASSETS / f"photo-{artwork}.svg"
                key = sha256(source.read_bytes()).hexdigest()
                keys[artwork] = key
                copyfile(source, media / f"{key}.svg")

            for day, place, title, illustrations in EVENTS:
                event_id = f"built-in-{day}"
                catalog.execute("INSERT INTO event_drafts VALUES (?, ?, ?)", (event_id, day, title))
                for position, artwork in enumerate(illustrations):
                    photo_id = sha256(f"{event_id}:{position}".encode()).hexdigest()[:24]
                    taken_at = f"{day}T10:{position:02d}:00"
                    caption = f"{title} · {position + 1:02d}"
                    catalog.execute("INSERT INTO photos VALUES (?, ?, ?, ?, ?, ?, ?)",
                                    (photo_id, caption, taken_at, day[:7], place, (artwork - 1) // 2 + 1, keys[artwork]))
                    catalog.execute("INSERT INTO event_draft_photos VALUES (?, ?, ?, ?, ?)",
                                    (event_id, photo_id, position, caption, taken_at))
            catalog.commit()
        publish_catalog(database, target)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    create_demo_archive(parser.parse_args().output.resolve())
