"""Report place labels that still fall back to raw coordinates.

Run after `project.bat process` when the map shows numbers instead of place
names. Prints the coordinates and how many photos sit there, so a new gazetteer
entry can be added to place_names.json without another full processing run.

Usage:
  python scripts/check_place_names.py --config <library.config.json>
  python scripts/check_place_names.py --config ... --write-suggestions
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'apps' / 'api'))

from app.library.place_names import distance_km, label_for, load_entries  # noqa: E402
from app.library.config import load_config  # noqa: E402

SIDECAR = 'photo-places.sqlite3'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--write-suggestions', action='store_true',
                        help='Append unresolved coordinates as commented JSON entries')
    args = parser.parse_args()
    config = load_config(args.config)
    sidecar = Path(config.data_dir) / SIDECAR
    if not sidecar.is_file():
        print('No place sidecar at', sidecar)
        return 3
    entries = load_entries()
    database = sqlite3.connect(sidecar)
    database.row_factory = sqlite3.Row
    try:
        rows = database.execute("""
            SELECT p.label, p.latitude, p.longitude, count(*) AS photos
            FROM photo_locations l JOIN places p ON p.id=l.place_id
            WHERE l.place_id > 0 AND p.coordinate_source = 'exif'
            GROUP BY l.place_id ORDER BY photos DESC
        """).fetchall()
    finally:
        database.close()
    unresolved = [row for row in rows if label_for(row['latitude'], row['longitude'], entries) is None]
    named = len(rows) - len(unresolved)
    print(f'地点组: {len(rows)}  已命名: {named}  未命名: {len(unresolved)}')
    if not unresolved:
        print('所有地点都有中文名。')
        return 0
    print()
    print(f"{'照片':>5}  {'纬度':>10} {'经度':>11}  最近已知地名(km)")
    suggestions = []
    for row in sorted(unresolved, key=lambda item: item['photos'], reverse=True):
        nearest = min(entries, key=lambda e: distance_km(row['latitude'], row['longitude'], e['lat'], e['lng']))
        km = distance_km(row['latitude'], row['longitude'], nearest['lat'], nearest['lng'])
        print(f"{row['photos']:>5}  {row['latitude']:>10.4f} {row['longitude']:>11.4f}  "
              f"{nearest['province']}·{nearest['city']}·{nearest['district']} ({km:.0f}km)")
        suggestions.append({'label': row['label'], 'photos': row['photos'],
                            'lat': round(row['latitude'], 4), 'lng': round(row['longitude'], 4),
                            'nearest': f"{nearest['province']}·{nearest['city']}·{nearest['district']}",
                            'nearest_km': round(km, 1)})
    if args.write_suggestions:
        target = Path(args.config).parent / 'place-name-suggestions.json'
        target.write_text(json.dumps(suggestions, ensure_ascii=False, indent=2), encoding='utf-8')
        print('\n已写入', target)
    print('\n补充方法：把上述坐标对应的区县加入 apps/api/app/library/place_names.json，'
          '然后重跑 project.bat process（只重算地名，很快）。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
