"""Секрет вебхука не публикуется (README, код), пустой секрет не пропускает апдейты; наблюдение за источником."""
import hashlib
import os
import re
import unittest

import tgsource

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# sha256 опубликованного раньше значения — само значение в репозиторий больше не пишем
PUBLISHED = "%s" % hashlib.sha256(b"parrot" + b"2026").hexdigest()


def tracked_texts():
    for d, _, files in os.walk(ROOT):
        if "/.git" in d or "__pycache__" in d:
            continue
        for f in files:
            if f.endswith((".py", ".md", ".txt", ".toml", ".json", "Dockerfile")) and f != "test_webhook_secret.py":
                yield os.path.join(d, f), open(os.path.join(d, f), encoding="utf-8", errors="ignore").read()


class SecretNotPublishedTest(unittest.TestCase):
    def test_old_value_nowhere_in_repo(self):
        for path, text in tracked_texts():
            for word in set(re.findall(r"[A-Za-z0-9_]{6,40}", text)):
                self.assertNotEqual(hashlib.sha256(word.encode()).hexdigest(), PUBLISHED, path)

    def test_empty_secret_rejects_everything(self):
        src = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
        self.assertIn('os.environ.get("WEBHOOK_SECRET", "")', src)
        self.assertIn("if not WEBHOOK_SECRET or token != WEBHOOK_SECRET:", src)


class TelegramSourceTest(unittest.TestCase):
    def test_networks(self):
        for ip in ("149.154.160.1", "149.154.167.220", "149.154.175.255", "91.108.4.1", "91.108.7.254"):
            self.assertTrue(tgsource.is_telegram(ip), ip)
        for ip in ("149.154.176.1", "91.108.8.1", "8.8.8.8", "", "bad", "::1"):
            self.assertFalse(tgsource.is_telegram(ip), ip)

    def test_source_ips_and_decision(self):
        ips = tgsource.source_ips("1.2.3.4, 149.154.167.220", "149.154.167.220", "10.0.0.5")
        self.assertEqual(ips, ["1.2.3.4", "149.154.167.220", "10.0.0.5"])
        self.assertTrue(tgsource.from_telegram(ips))
        self.assertFalse(tgsource.from_telegram(tgsource.source_ips("1.2.3.4", None, "10.0.0.5")))
        self.assertEqual(tgsource.source_ips(None, None, None), [])

    def test_observe_only_never_blocks(self):
        src = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
        handler = src[src.index('@app.post("/telegram-webhook")'):]
        block = handler[handler.index("if not tgsource.from_telegram(ips):"):handler.index("if not WEBHOOK_SECRET")]
        self.assertIn("logger.warning", block)
        self.assertNotIn("return", block)


if __name__ == "__main__":
    unittest.main()
