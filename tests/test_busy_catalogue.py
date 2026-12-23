"""Settings saved while a scan holds the catalogue don't freeze the window or fail."""
import os
import tempfile
import unittest

from turbocat.catalogue import Catalogue


class BusyCatalogueTest(unittest.TestCase):
    def test_a_setting_saved_while_a_scan_holds_the_catalogue(self):
        """A scan writing a big hard disk image holds the catalogue; saving a column width meanwhile
        made the window wait 30 seconds, then fail with 'database is locked'."""
        import sqlite3
        import time
        with tempfile.TemporaryDirectory() as t:
            path = os.path.join(t, "c.db")
            cat = Catalogue(path)
            other = sqlite3.connect(path)
            other.execute("BEGIN IMMEDIATE")              # the scan's write, still going
            started = time.time()
            cat.set_meta("column_widths3", [1, 2, 3, 4])
            self.assertLess(time.time() - started, 2)
            self.assertEqual(cat.get_meta("column_widths3"), [1, 2, 3, 4])
            self.assertFalse(cat.flush_meta())
            other.commit()
            other.close()
            self.assertTrue(cat.flush_meta())
            cat.db.close()
            again = Catalogue(path)
            self.assertEqual(again.get_meta("column_widths3"), [1, 2, 3, 4])
            again.db.close()                              # (Windows can't delete an open file)


if __name__ == "__main__":
    unittest.main()
