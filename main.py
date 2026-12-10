import os
import logging
import asyncio
import hashlib
import time
import aiohttp
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.redis import RedisStorage
from contextlib import asynccontextmanager
import uvicorn
import db
import leads
import tgsource
from handlers import client, admin

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_CHAT_ID = int(os.environ["ADMIN_CHAT_ID"])
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")   # лише зі змінних Railway; значення в коді немає
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379")
KEYCRM_API_KEY = os.environ.get("KEYCRM_API_KEY", "")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
storage = RedisStorage.from_url(REDIS_URL)
dp = Dispatcher(storage=storage)

@asynccontextmanager
async def lifespan(app: FastAPI):
    dp.include_router(client.router)
    dp.include_router(admin.router)
    await db.init_db()
    await bot.set_my_commands([
        types.BotCommand(command="start", description="Головне меню"),
        types.BotCommand(command="admin", description="Адмін панель"),
    ])
    await bot.set_webhook(
        url="https://adminbot-production-dabe.up.railway.app/telegram-webhook",
        drop_pending_updates=True,
        secret_token=WEBHOOK_SECRET
    )
    logger.info("Webhook set")
    yield
    await bot.session.close()
    await db.close_db()
    logger.info("Bot stopped")

app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=False,
)

@app.get("/")
async def root():
    return {"status": "Parrot School Admin Bot is running"}

@app.post("/form")
async def receive_form(request: Request):
    import time as _time
    _rid = f"{id(request)}-{_time.time()}"
    logger.info(f"[FORM] request_id={_rid}")
    try:
        data = await request.json()
    except Exception:
        return {"ok": False, "error": "Invalid JSON"}
    if not isinstance(data, dict):
        return {"ok": False, "error": "Invalid JSON"}

    # Rate limiting по IP — не більше 5 заявок за 10 хвилин
    client_ip = request.headers.get("X-Forwarded-For", request.client.host or "unknown").split(",")[0].strip()
    rate_key = f"rate:{client_ip}"
    try:
        count = await storage.redis.incr(rate_key)
        if count == 1:
            await storage.redis.expire(rate_key, 600)
        if count > 5:
            logger.warning(f"[RATE LIMIT] IP {client_ip} blocked")
            return {"ok": False, "error": "Too many requests"}
    except Exception:
        pass

    # Текст і поля заявки: старі типи — як раніше, shop_order / shop_notify — магазин; усе екранується (leads.py)
    lead = leads.build_lead(data)
    name, phone, child_age, form_type = lead.name, lead.phone, lead.child_age, lead.db_type

    # Дедублікація — перевіряємо чи є такий самий запит за останні 60 секунд
    dedup_key = f"form:{lead.dedup_hash}"
    try:
        already = await storage.redis.set(dedup_key, "1", ex=60, nx=True)
        if not already:
            return {"ok": True, "dedup": True}
    except Exception:
        pass

    try:
        async with db.pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO requests (name, phone, child_age, type)
                VALUES ($1, $2, $3, $4)
            """, name, phone, child_age, form_type)
    except Exception:
        pass

    text = lead.text

    # Відправляємо в KeyCRM
    if KEYCRM_API_KEY:
        try:
            async with aiohttp.ClientSession() as session:
                payload = {
                    "pipeline_id": 1,
                    "status_id": 1,
                    "name": f"{form_type} - {name}",
                    "comment": f"Вік дитини: {child_age}",
                    "contact": {
                        "full_name": name,
                        "phone": phone,
                    }
                }
                async with session.post(
                    "https://openapi.keycrm.app/v1/leads",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {KEYCRM_API_KEY}",
                        "Content-Type": "application/json"
                    }
                ) as resp:
                    result = await resp.json()
                    logger.info(f"KeyCRM lead created: {result}")
        except Exception as e:
            logger.error(f"KeyCRM error: {e}")

    # Збираємо всіх адмінів без дублів; якщо база недоступна — головному адміну все одно надсилаємо
    recipients = set([ADMIN_CHAT_ID])
    try:
        async with db.pool.acquire() as conn:
            db_admins = await conn.fetch("SELECT id FROM users WHERE is_admin=TRUE")
        for a in db_admins:
            recipients.add(a["id"])
    except Exception as e:
        logger.error(f"Admins fetch error: {e}")

    logger.info(f"[NOTIFY] Sending to {len(recipients)} recipients: {recipients}")
    delivered = await leads.deliver(lambda chat_id: bot.send_message(chat_id=chat_id, text=text), recipients, logger.error)
    logger.info(f"[NOTIFY] request_id={_rid} delivered={delivered}/{len(recipients)}")
    if delivered == 0:
        # Нікому не дійшло: сайт має отримати помилку (і показати її, зберігши дані форми), а повтор не має
        # впертися в дедублікацію
        try:
            await storage.redis.delete(dedup_key)
        except Exception:
            pass
        return {"ok": False, "error": "Telegram send failed"}
    return {"ok": True}

@app.post("/telegram-webhook")
async def telegram_webhook(request: Request):
    token = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    ips = tgsource.source_ips(request.headers.get("X-Forwarded-For"), request.headers.get("X-Real-IP"),
                              request.client.host if request.client else None)
    if not tgsource.from_telegram(ips):
        # наблюдение: не из сетей Telegram (секрет опубликован — см. tgsource.py); не блокируем
        logger.warning("telegram-webhook: request not from Telegram networks, ips=%s, secret_ok=%s",
                       ips[:4], token == WEBHOOK_SECRET)
    if not WEBHOOK_SECRET or token != WEBHOOK_SECRET:
        return {"ok": False}
    data = await request.json()
    update = types.Update(**data)
    await dp.feed_update(bot=bot, update=update)
    return {"ok": True}

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run("main:app", host="0.0.0.0", port=port)
