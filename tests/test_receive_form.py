"""Обработчик POST /form целиком: зависимости (aiogram, FastAPI, Redis, Postgres) — заглушки, сеть не нужна."""
import asyncio
import importlib
import os
import sys
import types
import unittest
from unittest import mock


def _stub_modules():
    class FastAPI:
        def __init__(self, **kw):
            pass

        def add_middleware(self, *a, **kw):
            pass

        def post(self, path):
            return lambda f: f

        def get(self, path):
            return lambda f: f

    fastapi = types.ModuleType("fastapi")
    fastapi.FastAPI = FastAPI
    fastapi.Request = object
    cors = types.ModuleType("fastapi.middleware.cors")
    cors.CORSMiddleware = object
    mods = {
        "fastapi": fastapi,
        "fastapi.middleware": types.ModuleType("fastapi.middleware"),
        "fastapi.middleware.cors": cors,
        "uvicorn": mock.MagicMock(),
        "aiohttp": mock.MagicMock(),
        "aiogram": mock.MagicMock(),
        "aiogram.enums": mock.MagicMock(),
        "aiogram.client": mock.MagicMock(),
        "aiogram.client.default": mock.MagicMock(),
        "aiogram.fsm": mock.MagicMock(),
        "aiogram.fsm.storage": mock.MagicMock(),
        "aiogram.fsm.storage.redis": mock.MagicMock(),
        "handlers": mock.MagicMock(),
        "db": mock.MagicMock(),
    }
    return mods


class FakeRedis:
    def __init__(self):
        self.kv = {}

    async def incr(self, k):
        self.kv[k] = int(self.kv.get(k, 0)) + 1
        return self.kv[k]

    async def expire(self, k, s):
        return True

    async def set(self, k, v, ex=None, nx=False):
        if nx and k in self.kv:
            return None
        self.kv[k] = v
        return True

    async def delete(self, k):
        self.kv.pop(k, None)


class FakeConn:
    def __init__(self, admins, fail_fetch=False):
        self.admins, self.fail_fetch, self.inserted = admins, fail_fetch, []

    async def execute(self, sql, *args):
        self.inserted.append(args)

    async def fetch(self, sql):
        if self.fail_fetch:
            raise RuntimeError("db down")
        return [{"id": a} for a in self.admins]


class FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class Ctx:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *a):
                return False

        return Ctx()


class FakeRequest:
    def __init__(self, body, ip="203.0.113.7"):
        self.body = body
        self.headers = {"X-Forwarded-For": ip}
        self.client = types.SimpleNamespace(host="10.0.0.1")

    async def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class ReceiveFormTest(unittest.TestCase):
    def setUp(self):
        self.patch = mock.patch.dict(sys.modules, _stub_modules())
        self.patch.start()
        self.env = mock.patch.dict(os.environ, {"BOT_TOKEN": "test", "ADMIN_CHAT_ID": "100", "KEYCRM_API_KEY": ""})
        self.env.start()
        sys.modules.pop("main", None)
        self.main = importlib.import_module("main")
        self.redis = FakeRedis()
        self.main.storage = types.SimpleNamespace(redis=self.redis)
        self.conn = FakeConn([100, 200])
        self.main.db = types.SimpleNamespace(pool=FakePool(self.conn))
        self.sent = []
        self.fail = set()

        async def send_message(chat_id, text):
            if chat_id in self.fail or "*" in self.fail:
                raise RuntimeError("Telegram: Bad Gateway")
            self.sent.append((chat_id, text))

        self.main.bot = types.SimpleNamespace(send_message=send_message)

    def tearDown(self):
        sys.modules.pop("main", None)
        self.env.stop()
        self.patch.stop()

    def call(self, body, ip="203.0.113.7"):
        return asyncio.run(self.main.receive_form(FakeRequest(body, ip)))

    def test_legacy_ok_to_all_admins_without_duplicates(self):
        r = self.call({"type": "Запис на урок", "name": "Іван <b>", "phone": "+380671234567", "child_age": "7"})
        self.assertEqual(r, {"ok": True})
        self.assertEqual(sorted(c for c, _ in self.sent), [100, 200])
        self.assertIn("Іван &lt;b&gt;", self.sent[0][1])
        self.assertEqual(self.conn.inserted[0], ("Іван <b>", "+380671234567", "7", "Запис на урок"))

    def test_telegram_down_site_gets_error_and_retry_is_not_deduped(self):
        self.fail = {"*"}
        body = {"type": "Запис", "name": "А", "phone": "1", "child_age": "5"}
        self.assertEqual(self.call(body), {"ok": False, "error": "Telegram send failed"})
        self.fail = set()
        # повтор той же заявки сразу после сбоя — уходит, а не склеивается дедупликацией
        self.assertEqual(self.call(body), {"ok": True})
        self.assertEqual(len(self.sent), 2)
        # а повтор после успешной отправки — склеивается, как раньше
        self.assertEqual(self.call(body), {"ok": True, "dedup": True})

    def test_partial_delivery_is_ok(self):
        self.fail = {200}
        self.assertEqual(self.call({"name": "А", "phone": "1"}), {"ok": True})
        self.assertEqual([c for c, _ in self.sent], [100])

    def test_db_down_main_admin_still_notified(self):
        self.conn.fail_fetch = True
        self.assertEqual(self.call({"name": "А", "phone": "2"}), {"ok": True})
        self.assertEqual([c for c, _ in self.sent], [100])

    def test_shop_order_and_notify(self):
        order = {"type": "shop_order", "order_no": "PS-1", "items": [{"title": "Book", "qty": 1, "price": 100}], "total": 100,
                 "name": "Петренко Іван", "phone": "+380671234567", "delivery": {"city": "Київ", "kind": "postomat", "warehouse": "№5"}}
        self.assertEqual(self.call(order), {"ok": True})
        self.assertIn("НОВЕ ЗАМОВЛЕННЯ №PS-1", self.sent[0][1])
        self.assertIn("поштомат №5", self.sent[0][1])
        self.assertEqual(self.conn.inserted[0][3], "Замовлення PS-1")
        self.sent.clear()
        r = self.call({"type": "shop_notify", "phone": "+380671234567", "product": {"title": "Book", "slug": "book"}}, ip="203.0.113.8")
        self.assertEqual(r, {"ok": True})
        self.assertIn("ПОВІДОМИТИ ПРО НАЯВНІСТЬ", self.sent[0][1])

    def test_rate_limit_and_bad_json_unchanged(self):
        for i in range(5):
            self.assertEqual(self.call({"name": f"N{i}", "phone": "1"}, ip="198.51.100.1"), {"ok": True})
        self.assertEqual(self.call({"name": "N6", "phone": "1"}, ip="198.51.100.1"), {"ok": False, "error": "Too many requests"})
        self.assertEqual(self.call(ValueError("bad")), {"ok": False, "error": "Invalid JSON"})
        self.assertEqual(self.call(["not", "a", "dict"]), {"ok": False, "error": "Invalid JSON"})


if __name__ == "__main__":
    unittest.main()
