"""Заявки с сайта (POST /form): текст уведомления и доставка админам.

Только стандартная библиотека — тестируется без aiogram/FastAPI (tests/test_leads.py).

- Все значения из запроса экранируются html.escape: бот шлёт с parse_mode=HTML, и «<», «>», «&» в имени ломали
  сообщение (Telegram отклонял его целиком — заявка терялась).
- Старые типы заявок (любой type, кроме shop_order/shop_notify) — тот же текст, что раньше, байт в байт для
  обычных значений.
- shop_order / shop_notify — заказы и «Повідомити» магазина parrotschool.com.ua/shop.
- deliver() возвращает, скольким получателям сообщение реально ушло: если никому — сайт получает ошибку,
  а не «ok», и показывает её пользователю, сохраняя введённые данные.
"""
from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterable

TG_LIMIT = 4096
FIELD_MAX = 300
COMMENT_MAX = 1000
LINE = "─" * 20
SLUG_RE = re.compile(r"^[a-z0-9-]{1,80}$")
SHOP_URL = "https://parrotschool.com.ua/shop/"
DELIVERY_KIND = {"warehouse": "відділення", "postomat": "поштомат"}


def esc(value: Any, limit: int = FIELD_MAX) -> str:
    """Значение из запроса → безопасный текст для parse_mode=HTML; limit — длина уже экранированного текста.

    None → «None», как раньше давал f-string в старом формате заявки.
    """
    raw = str(value)
    s = html.escape(raw)
    if len(s) <= limit:
        return s
    out, n = [], 0
    for ch in raw:
        e = html.escape(ch)
        if n + len(e) > limit - 1:
            break
        out.append(e)
        n += len(e)
    return "".join(out) + "…"


def _one_line(value: Any, limit: int = FIELD_MAX) -> str:
    return esc(" ".join(("" if value is None else str(value)).split()), limit)  # None → пусто (новые типы)


def _or_dash(value: Any, limit: int = FIELD_MAX) -> str:
    s = _one_line(value, limit)
    return s if s else "—"


def _phone(value: Any) -> str:
    """+380671234567 без пробелов: так Telegram сам делает номер кликабельным (tel:-ссылки в HTML он не принимает)."""
    raw = "" if value is None else str(value)
    compact = re.sub(r"[\s()\-]", "", raw)
    if re.fullmatch(r"0\d{9}", compact):  # 067 123 45 67 → +380671234567
        return "+38" + compact
    if re.fullmatch(r"380\d{9}", compact):
        return "+" + compact
    if re.fullmatch(r"\+\d{10,15}", compact):
        return compact
    return _or_dash(raw, 40)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return float(value)


def money(value: float) -> str:
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", " ")
    return f"{value:,.2f}".replace(",", " ")


@dataclass(frozen=True)
class Lead:
    text: str
    # для таблицы requests и KeyCRM — как раньше: name, phone, child_age, type
    name: str
    phone: str
    child_age: str
    db_type: str
    dedup_basis: str

    @property
    def dedup_hash(self) -> str:
        return hashlib.md5(self.dedup_basis.encode()).hexdigest()


def _tag(data: dict) -> str:
    t = _one_line(data.get("tag"), 40)
    return f"{t} " if t else ""


def legacy_lead(data: dict) -> Lead:
    """Старый формат заявки сайта — как до изменений, но с экранированием."""
    name = data.get("name", "-")
    phone = data.get("phone", "-")
    child_age = data.get("child_age", "-")
    form_type = data.get("type", "Запис")
    text = (
        f"\U0001f99c <b>НОВА ЗАЯВКА</b> \U0001f99c\n"
        f"{LINE}\n\n"
        f"\U0001f4cb <b>Тип:</b> {esc(form_type)}\n"
        f"\U0001f464 <b>Ім’я:</b> {esc(name)}\n"
        f"\U0001f4de <b>Телефон:</b> <code>{esc(phone, 60)}</code>\n"
        f"\U0001f476 <b>Вік дитини:</b> {esc(child_age)}\n\n"
        f"{LINE}\n"
        f"⏰ <i>Передзвоніть якнайшвидше!</i>"
    )
    # тот же ключ дедупликации, что был: md5(name + phone + type)
    return Lead(text, str(name), str(phone), str(child_age), str(form_type), f"{name}{phone}{form_type}")


def shop_order_lead(data: dict) -> Lead:
    no = _one_line(data.get("order_no"), 40) or "—"
    raw_items = data.get("items")
    valid = [it for it in (raw_items if isinstance(raw_items, list) else []) if isinstance(it, dict)]
    d = data.get("delivery") if isinstance(data.get("delivery"), dict) else {}
    kind = DELIVERY_KIND.get(str(d.get("kind")), "відділення")
    name = data.get("name", "")
    phone = data.get("phone", "")
    head = f"\U0001f6d2 {_tag(data)}<b>НОВЕ ЗАМОВЛЕННЯ №{no}</b>\n{LINE}\n\n\U0001f4e6 <b>Товари:</b>\n"
    tail = (
        f"\U0001f464 <b>ПІБ:</b> {_or_dash(name, 120)}\n"
        f"\U0001f4de <b>Телефон:</b> {_phone(phone)}\n"
        f"\U0001f3d9 <b>Місто:</b> {_or_dash(d.get('city'), 120)}\n"
        f"\U0001f4ee <b>Нова Пошта:</b> {kind} {_or_dash(d.get('warehouse'), 200)}\n"
        f"✉️ <b>Email:</b> {_or_dash(data.get('email'), 120)}\n"
        f"\U0001f4ac <b>Коментар:</b> {_or_dash(data.get('comment'), COMMENT_MAX)}\n\n"
        f"{LINE}\n"
        f"⏰ <i>Зателефонуйте для підтвердження</i>"
    )
    # позиции добавляются, пока весь текст укладывается в лимит Telegram (запас — под строки «Разом» и «ще N поз.»)
    budget = TG_LIMIT - len(head) - len(tail) - 160
    rows: list[str] = []
    computed = 0.0
    used = 0
    hidden = 0
    for it in valid:
        qty = _number(it.get("qty"))
        price = _number(it.get("price"))
        q = int(qty) if qty is not None else 0
        line_sum = (price or 0.0) * q
        computed += line_sum  # сумма — по всем позициям, даже если в сообщение влезли не все
        title = _or_dash(it.get("title"), 160)
        row = f"• {title} × {q}" + (f" — {money(price)} ₴ = {money(line_sum)} ₴" if price is not None else "")
        if hidden or used + len(row) + 1 > budget:
            hidden += 1
            continue
        rows.append(row)
        used += len(row) + 1
    if hidden:
        rows.append(f"… ще {hidden} поз.")
    total = _number(data.get("total"))
    total_text = money(total) if total is not None else money(computed)
    check = ""
    if total is not None and abs(total - computed) > 0.005 and valid:
        check = f"\n⚠️ <i>Сума позицій: {money(computed)} ₴</i>"
    text = (
        head
        + ("\n".join(rows) if rows else "—")
        + f"\n\U0001f4b0 <b>Разом:</b> {total_text} ₴ · накладений платіж{check}\n\n"
        + tail
    )
    raw_no = str(data.get("order_no") or "")
    return Lead(text, str(name), str(phone), "—", f"Замовлення {raw_no}"[:200], f"shop_order:{raw_no}:{phone}")


def shop_notify_lead(data: dict) -> Lead:
    p = data.get("product") if isinstance(data.get("product"), dict) else {}
    title = _or_dash(p.get("title"), 160)
    slug = str(p.get("slug") or "")
    product = f'<a href="{SHOP_URL}{slug}">{title}</a>' if SLUG_RE.fullmatch(slug) else title
    phone = data.get("phone", "")
    text = (
        f"\U0001f514 {_tag(data)}<b>ПОВІДОМИТИ ПРО НАЯВНІСТЬ</b>\n"
        f"{LINE}\n\n"
        f"\U0001f4d8 <b>Товар:</b> {product}\n"
        f"\U0001f4de <b>Телефон:</b> {_phone(phone)}\n\n"
        f"{LINE}\n"
        f"⏰ <i>Повідомте, коли товар з’явиться</i>"
    )
    raw_title = str(p.get("title") or slug)
    return Lead(text, "—", str(phone), "—", f"Повідомити: {raw_title}"[:200], f"shop_notify:{slug}:{phone}")


def build_lead(data: dict) -> Lead:
    kind = data.get("type")
    if kind == "shop_order":
        lead = shop_order_lead(data)
    elif kind == "shop_notify":
        lead = shop_notify_lead(data)
    else:
        lead = legacy_lead(data)
    if len(lead.text) > TG_LIMIT:  # подстраховка: обрезанное уведомление лучше потерянной заявки
        lead = _trim(lead)
    return lead


def _trim(lead: Lead) -> Lead:
    cut = lead.text[: TG_LIMIT - 2]
    # не оставлять разорванную сущность (&amp;) или незакрытый тег: режем по последнему переводу строки
    cut = cut.rsplit("\n", 1)[0] + "\n…"
    return Lead(cut, lead.name, lead.phone, lead.child_age, lead.db_type, lead.dedup_basis)


async def deliver(
    send: Callable[[int], Awaitable[Any]],
    recipients: Iterable[int],
    log: Callable[[str], None],
) -> int:
    """Отправляет каждому получателю; возвращает число успешных отправок (ошибки — в лог, без текста заявки)."""
    ok = 0
    for chat_id in recipients:
        try:
            await send(chat_id)
            ok += 1
        except Exception as e:  # noqa: BLE001 — любая ошибка Telegram = не доставлено этому получателю
            log(f"Failed to send to {chat_id}: {type(e).__name__}: {e}")
    return ok


def requests_list_text(rows: Iterable[Any]) -> str:
    """Текст списка «Останні заявки» в админке: как раньше, но каждое поле экранировано (parse_mode=HTML)."""
    text = "📋 <b>Останні заявки:</b>\n\n"
    for r in rows:
        text += (
            f"📝 <b>{esc(r['type'])}</b>\n"
            f"👤 {esc(r['name'])} | 📞 {esc(r['phone'], 60)} | 👶 {esc(r['child_age'])}\n"
            f"🕐 {r['created_at'].strftime('%d.%m %H:%M')}\n\n"
        )
    return text


def users_list_text(rows: Iterable[Any]) -> str:
    """Текст списка «Користувачі» в админке: как раньше, но имя и username экранированы (parse_mode=HTML) —
    их задаёт сам пользователь в Telegram, и «<», «>», «&» ломали сообщение (Telegram отклонял его целиком)."""
    text = "👥 <b>Користувачі (останні 20):</b>\n\n"
    for u in rows:
        text += f"{'👑' if u['is_admin'] else '👤'} {esc(u['full_name'])} (@{esc(u['username'])}) — <code>{u['id']}</code>\n"
    return text
