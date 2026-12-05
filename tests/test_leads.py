"""Тесты текста заявок (python3 -m unittest discover -s tests). Только стандартная библиотека."""
import asyncio
import html
import re
import unittest

import leads

NASTY = 'Ів<b>ан</b> & "Петро" \'О\'Коннор\' 🦜 <script>x</script>'
LINE = "─" * 20


def old_text(form_type, name, phone, child_age):
    """Текст до изменений (копия из main.py 511b5dc) — эталон обратной совместимости."""
    return (
        f"\U0001f99c <b>НОВА ЗАЯВКА</b> \U0001f99c\n"
        f"{LINE}\n\n"
        f"\U0001f4cb <b>Тип:</b> {form_type}\n"
        f"\U0001f464 <b>Ім’я:</b> {name}\n"
        f"\U0001f4de <b>Телефон:</b> <code>{phone}</code>\n"
        f"\U0001f476 <b>Вік дитини:</b> {child_age}\n\n"
        f"{LINE}\n"
        f"⏰ <i>Передзвоніть якнайшвидше!</i>"
    )


def tags(text):
    """Теги разметки без текста — пользовательский ввод не должен добавлять ни одного."""
    return re.findall(r"</?[a-z]+(?: [^>]*)?>", text)


class LegacyTest(unittest.TestCase):
    def test_same_text_as_before_for_plain_values(self):
        for d in [
            {"type": "Запис на урок", "name": "Іван Петренко", "phone": "+380 67 123 45 67", "child_age": "7"},
            {"type": "[STAGING] Пробний урок", "name": "Олена", "phone": "0671234567", "child_age": "12 років"},
            {},
        ]:
            lead = leads.build_lead(d)
            self.assertEqual(
                lead.text,
                old_text(d.get("type", "Запис"), d.get("name", "-"), d.get("phone", "-"), d.get("child_age", "-")),
            )

    def test_every_field_escaped(self):
        d = {"type": NASTY, "name": NASTY, "phone": NASTY, "child_age": NASTY}
        lead = leads.build_lead(d)
        self.assertEqual(tags(lead.text), tags(old_text("x", "x", "x", "x")))
        self.assertIn(html.escape(NASTY), lead.text)
        self.assertIn("&lt;script&gt;", lead.text)
        self.assertIn("&amp;", lead.text)
        self.assertIn("&quot;Петро&quot;", lead.text)
        self.assertIn("&#x27;", lead.text)
        self.assertIn("🦜", lead.text)

    def test_db_fields_and_dedup_key_unchanged(self):
        d = {"type": "Запис", "name": "А<б", "phone": "1", "child_age": "5"}
        lead = leads.build_lead(d)
        # в базу и KeyCRM — исходные значения (не HTML), ключ дедупликации — прежняя формула
        self.assertEqual((lead.name, lead.phone, lead.child_age, lead.db_type), ("А<б", "1", "5", "Запис"))
        import hashlib

        self.assertEqual(lead.dedup_hash, hashlib.md5("А<б1Запис".encode()).hexdigest())

    def test_non_string_values_like_before(self):
        lead = leads.build_lead({"name": None, "phone": 380671234567, "child_age": 7})
        self.assertEqual(lead.text, old_text("Запис", "None", "380671234567", "7"))


ORDER = {
    "type": "shop_order",
    "order_no": "PS-0612-7K3Q",
    "items": [
        {"title": "Fun for Starters 4e — Student's Book", "qty": 2, "price": 650},
        {"title": "Movers <Workbook> & CD", "qty": 1, "price": 1250},
    ],
    "total": 2550,
    "name": "Петренко Іван",
    "phone": "+380 67 123 45 67",
    "delivery": {"city": "Харків", "kind": "warehouse", "warehouse": "№12 (до 30 кг): вул. Сумська, 1"},
    "email": "ivan@example.com",
    "comment": "Подзвоніть після 18:00",
}


class ShopOrderTest(unittest.TestCase):
    def test_format(self):
        t = leads.build_lead(ORDER).text
        self.assertIn("<b>НОВЕ ЗАМОВЛЕННЯ №PS-0612-7K3Q</b>", t)
        self.assertIn("• Fun for Starters 4e — Student&#x27;s Book × 2 — 650 ₴ = 1 300 ₴", t)
        self.assertIn("• Movers &lt;Workbook&gt; &amp; CD × 1 — 1 250 ₴ = 1 250 ₴", t)
        self.assertIn("<b>Разом:</b> 2 550 ₴ · накладений платіж", t)
        self.assertNotIn("Сума позицій", t)
        self.assertIn("<b>ПІБ:</b> Петренко Іван", t)
        # без пробелов и без <code>: Telegram сам делает номер кликабельным
        self.assertIn("<b>Телефон:</b> +380671234567\n", t)
        self.assertIn("<b>Місто:</b> Харків", t)
        self.assertIn("<b>Нова Пошта:</b> відділення №12 (до 30 кг): вул. Сумська, 1", t)
        self.assertIn("<b>Email:</b> ivan@example.com", t)
        self.assertIn("<b>Коментар:</b> Подзвоніть після 18:00", t)

    def test_all_fields_escaped(self):
        d = dict(ORDER, order_no=NASTY, name=NASTY, phone=NASTY, email=NASTY, comment=NASTY, tag=NASTY,
                 delivery={"city": NASTY, "kind": NASTY, "warehouse": NASTY},
                 items=[{"title": NASTY, "qty": 1, "price": 1}], total=1)
        t = leads.build_lead(d).text
        self.assertEqual(tags(t), tags(leads.build_lead(ORDER).text))
        self.assertNotIn("<script>", t)
        # 6 полей целиком (ПІБ, місто, відділення, email, коментар, назва); order_no, tag и phone — до 40 символов,
        # обрезаются раньше «<script>»; kind не выводится как есть (только «відділення»/«поштомат»)
        self.assertEqual(t.count("&lt;script&gt;"), 6)
        self.assertIn("відділення", t)

    def test_optional_and_broken_fields(self):
        d = {"type": "shop_order", "order_no": "PS-1", "items": [{"title": "A", "qty": 1, "price": 100}, "junk", {"qty": "2"}],
             "total": 100, "name": "А Б", "phone": "067 123 45 67"}
        t = leads.build_lead(d).text
        self.assertIn("<b>Email:</b> —", t)
        self.assertIn("<b>Коментар:</b> —", t)
        self.assertIn("<b>Місто:</b> —", t)
        self.assertIn("<b>Телефон:</b> +380671234567\n", t)
        for raw, shown in [("380671234567", "+380671234567"), ("+48 600 123 456", "+48600123456"), ("12345", "12345"), ("", "—")]:
            self.assertIn(f"<b>Телефон:</b> {shown}\n", leads.build_lead(dict(d, phone=raw)).text)

    def test_total_mismatch_flagged(self):
        t = leads.build_lead(dict(ORDER, total=999)).text
        self.assertIn("<b>Разом:</b> 999 ₴", t)
        self.assertIn("Сума позицій: 2 550 ₴", t)

    def test_multiline_comment_collapsed_and_long_order_fits_telegram(self):
        items = [{"title": "Книга " + "Я" * 150, "qty": 9, "price": 99999} for _ in range(60)]
        d = dict(ORDER, items=items, total=60 * 9 * 99999, comment="рядок\nдругий\n" + "&" * 3000)
        lead = leads.build_lead(d)
        self.assertLessEqual(len(lead.text), leads.TG_LIMIT)
        self.assertIn("… ще", lead.text)
        self.assertIn("рядок другий", lead.text)
        self.assertNotIn("Сума позицій", lead.text)  # сумма по всем 60 позициям, а не по показанным
        self.assertEqual(len(re.findall(r"<b>", lead.text)), len(re.findall(r"</b>", lead.text)))

    def test_db_fields_and_dedup(self):
        lead = leads.build_lead(ORDER)
        self.assertEqual(lead.db_type, "Замовлення PS-0612-7K3Q")
        self.assertEqual(lead.name, "Петренко Іван")
        self.assertNotEqual(lead.dedup_hash, leads.build_lead(dict(ORDER, order_no="PS-2")).dedup_hash)

    def test_tag(self):
        self.assertIn("🛒 [TEST] <b>НОВЕ ЗАМОВЛЕННЯ", leads.build_lead(dict(ORDER, tag="[TEST]")).text)


class ShopNotifyTest(unittest.TestCase):
    def test_format(self):
        t = leads.build_lead({"type": "shop_notify", "phone": "+380671234567", "product": {"title": "Fun for Flyers 4e", "slug": "fun-for-flyers"}}).text
        self.assertIn("<b>ПОВІДОМИТИ ПРО НАЯВНІСТЬ</b>", t)
        self.assertIn('<b>Товар:</b> <a href="https://parrotschool.com.ua/shop/fun-for-flyers">Fun for Flyers 4e</a>', t)
        self.assertIn("<b>Телефон:</b> +380671234567", t)

    def test_bad_slug_no_link_and_escaped(self):
        t = leads.build_lead({"type": "shop_notify", "phone": NASTY, "product": {"title": NASTY, "slug": '"><script>'}}).text
        self.assertNotIn("<a ", t)
        self.assertNotIn("<script>", t)
        self.assertIn(html.escape(" ".join(NASTY.split())), t)


class DeliverTest(unittest.TestCase):
    def run_deliver(self, fail):
        sent, logs = [], []

        async def send(cid):
            if cid in fail:
                raise RuntimeError("Bad Request: can't parse entities")
            sent.append(cid)

        n = asyncio.run(leads.deliver(send, [1, 2, 3], logs.append))
        return n, sent, logs

    def test_counts(self):
        self.assertEqual(self.run_deliver(set())[0], 3)
        n, sent, logs = self.run_deliver({2})
        self.assertEqual((n, sent), (2, [1, 3]))
        self.assertEqual(len(logs), 1)
        self.assertEqual(self.run_deliver({1, 2, 3})[0], 0)


if __name__ == "__main__":
    unittest.main()
