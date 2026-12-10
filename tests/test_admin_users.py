"""Список «Користувачі» в админке: экранирование имени и username, прежний текст для обычных значений."""
import re
import unittest

import leads

NASTY = 'Ів<b>ан</b> & "Петро" \'О\' 🦜 <script>x</script>'


def old_text(users):
    """Текст до изменения (копия из handlers/admin.py 9708678) — эталон для обычных значений."""
    text = "👥 <b>Користувачі (останні 20):</b>\n\n"
    for u in users:
        text += f"{'👑' if u['is_admin'] else '👤'} {u['full_name']} (@{u['username']}) — <code>{u['id']}</code>\n"
    return text


class UsersListTest(unittest.TestCase):
    def test_same_text_for_plain_values(self):
        users = [
            {"id": 111, "is_admin": True, "full_name": "Олена Коваленко", "username": "olena_k"},
            {"id": 222, "is_admin": False, "full_name": "Іван", "username": None},
            {"id": 333, "is_admin": False, "full_name": None, "username": "x"},
        ]
        self.assertEqual(leads.users_list_text(users), old_text(users))
        self.assertEqual(leads.users_list_text([]), old_text([]))

    def test_name_and_username_escaped(self):
        t = leads.users_list_text([{"id": 5, "is_admin": False, "full_name": NASTY, "username": "a<b>&c"}])
        self.assertNotIn("<script>", t)
        self.assertIn("Ів&lt;b&gt;ан&lt;/b&gt; &amp; &quot;Петро&quot; &#x27;О&#x27; 🦜", t)
        self.assertIn("(@a&lt;b&gt;&amp;c)", t)
        # разметка — только своя: заголовок <b> и <code> с id
        self.assertEqual(re.findall(r"</?[a-z]+>", t), ["<b>", "</b>", "<code>", "</code>"])

    def test_handler_uses_escaped_text(self):
        src = open(__file__.replace("tests/test_admin_users.py", "handlers/admin.py"), encoding="utf-8").read()
        self.assertIn("leads.users_list_text(users)", src)
        self.assertNotIn("{u['full_name']}", src)


if __name__ == "__main__":
    unittest.main()
