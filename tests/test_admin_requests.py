"""Список «Останні заявки» в админке: экранирование полей, прежний текст для обычных значений."""
import datetime
import unittest

import leads

NASTY = 'Ів<b>ан</b> & "Петро" \'О\' 🦜 <script>x</script>'
T = datetime.datetime(2026, 12, 8, 9, 5)


def old_text(rows):
    """Текст до изменения (копия из handlers/admin.py e48adba) — эталон для обычных значений."""
    text = "📋 <b>Останні заявки:</b>\n\n"
    for r in rows:
        text += (
            f"📝 <b>{r['type']}</b>\n"
            f"👤 {r['name']} | 📞 {r['phone']} | 👶 {r['child_age']}\n"
            f"🕐 {r['created_at'].strftime('%d.%m %H:%M')}\n\n"
        )
    return text


class RequestsListTest(unittest.TestCase):
    def test_same_text_for_plain_values(self):
        rows = [
            {"type": "Запис на урок", "name": "Іван", "phone": "+380 67 123 45 67", "child_age": "7", "created_at": T},
            {"type": "Безкоштовний урок", "name": "Олена Коваленко", "phone": "0671234567", "child_age": "12 років", "created_at": T},
        ]
        self.assertEqual(leads.requests_list_text(rows), old_text(rows))
        self.assertEqual(leads.requests_list_text([]), old_text([]))

    def test_every_field_escaped(self):
        rows = [{"type": NASTY, "name": NASTY, "phone": NASTY, "child_age": NASTY, "created_at": T}]
        t = leads.requests_list_text(rows)
        self.assertNotIn("<script>", t)
        self.assertNotIn("<b>ан</b>", t)
        # тип, имя, возраст — целиком; телефон — до 60 экранированных символов (как в уведомлении), поэтому без <script>
        self.assertEqual(t.count("&lt;script&gt;"), 3)
        self.assertIn("📞 Ів&lt;b&gt;ан&lt;/b&gt;", t)
        self.assertIn("&quot;Петро&quot;", t)
        self.assertIn("&#x27;О&#x27;", t)
        self.assertIn("🦜", t)
        # разметка — только своя: два <b> заголовка и типа
        import re
        self.assertEqual(re.findall(r"</?[a-z]+>", t), ["<b>", "</b>", "<b>", "</b>"])

    def test_none_like_before(self):
        rows = [{"type": None, "name": None, "phone": None, "child_age": None, "created_at": T}]
        self.assertEqual(leads.requests_list_text(rows), old_text(rows))


if __name__ == "__main__":
    unittest.main()
