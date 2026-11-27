"""Local live readers must observe WAL commits without immutable snapshots."""
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app.services.legacy_catalog import LegacyLibrary, open_library


class LiveLibraryTests(unittest.TestCase):
    def test_live_reader_observes_worker_commits_and_stays_readonly(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict('os.environ', {'PHOTO_LIBRARY_LIVE': '1'}):
            root = Path(temp)
            library = LegacyLibrary(root, 'test')
            with closing(sqlite3.connect(library.database)) as writer:
                writer.execute('PRAGMA journal_mode=WAL')
                writer.execute('CREATE TABLE sample (value INTEGER)')
                writer.execute('INSERT INTO sample VALUES (1)')
                writer.commit()
                with open_library(library) as reader:
                    self.assertEqual(reader.execute('SELECT count(*) FROM sample').fetchone()[0], 1)
                    with self.assertRaises(sqlite3.OperationalError):
                        reader.execute('INSERT INTO sample VALUES (999)')
                writer.execute('INSERT INTO sample VALUES (2)')
                writer.commit()
                before = hashlib.sha256(library.database.read_bytes()).digest()
                with open_library(library) as reader:
                    self.assertEqual(reader.execute('SELECT count(*) FROM sample').fetchone()[0], 2)
                self.assertEqual(before, hashlib.sha256(library.database.read_bytes()).digest())


if __name__ == '__main__':
    unittest.main()
