"""The details panel must not chase its own scroll bar (it crashed), at any height."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import qt_cleanup  # noqa: F401,E402

from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget      # noqa: E402

from turbocat import gui      # noqa: E402

app = QApplication.instance() or QApplication([])


class Scroll(unittest.TestCase):
    def test_width_stays_the_same_whether_or_not_it_scrolls(self):
        area = gui.SteadyScrollArea()
        area.setWidgetResizable(True)
        page = QWidget()
        v = QVBoxLayout(page)
        label = gui.WrapLabel("In Amiga: Another World (1992)(Team 17).adf " * 12)
        label.setWordWrap(True)
        v.addWidget(label)
        v.addStretch(1)
        area.setWidget(page)
        area.show()
        widths, scrolls = set(), set()
        for h in range(60, 500, 3):
            area.resize(300, h)
            app.processEvents()
            widths.add(page.width())
            scrolls.add(area.verticalScrollBar().isEnabled())
        area.close()
        self.assertEqual(len(widths), 1)
        self.assertEqual(scrolls, {True, False})


if __name__ == "__main__":
    unittest.main()
