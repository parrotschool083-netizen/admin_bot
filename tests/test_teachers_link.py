"""Кнопка «Всі викладачі на сайті →» веде на сайт школи, а не на старе дзеркало github.io."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TeachersLinkTest(unittest.TestCase):
    def test_button_points_to_school_site(self):
        src = open(os.path.join(ROOT, "handlers", "client.py"), encoding="utf-8").read()
        self.assertIn('"👩‍🏫 Всі викладачі на сайті →", url="https://parrotschool.com.ua/pages/vykladachi"', src)
        self.assertNotIn("github.io", src)


if __name__ == "__main__":
    unittest.main()
