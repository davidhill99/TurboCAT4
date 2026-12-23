"""Games › By game: the # A–Z strip beside the list jumps to the first title under a letter."""
import os
import unittest

from PySide6.QtWidgets import QApplication


class IndexStripTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        from turbocat import gui
        cls.gui = gui

    def test_letters_follow_the_lists_order(self):
        L = self.gui.IndexStrip.letter
        self.assertEqual(L("9 Fingers"), "#")
        self.assertEqual(L("The Chaos Engine"), "C")         # filed as the list sorts it
        self.assertEqual(L("agony"), "A")

    def test_a_letter_jumps_to_its_first_title_or_the_next_letter_that_has_one(self):
        strip = self.gui.IndexStrip()
        strip.resize(24, 27 * 20)                            # 20 px a letter
        strip.set_rows(["9 Fingers", "Agony", "Alien Breed", "Mappy"])
        got = []
        strip.jump.connect(got.append)
        strip._go(1 * 20 + 5)                                # A
        strip._go(2 * 20 + 5)                                # B: none, so M
        self.assertEqual(got, [1, 3])


if __name__ == "__main__":
    unittest.main()
