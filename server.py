"""Запуск обох ботів на одному сервері через вебхуки (для Render та подібних хостингів).

Змінні оточення:
  BOOKING_BOT_TOKEN  — токен бота запису (можна не вказувати, тоді він не запуститься)
  CATALOG_BOT_TOKEN  — токен бота-каталогу
  ADMIN_IDS          — Telegram ID адмінів через кому
  WEBHOOK_SECRET     — будь-який випадковий рядок (Render генерує сам)
  RENDER_EXTERNAL_URL / BASE_URL — публічна адреса сервісу (Render задає сам)
  PORT               — порт (Render задає сам)
"""
import asyncio
import hashlib
import logging
import os

from aiohttp import ClientSession, web
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.webhook.aiohttp_server import SimpleRequestHandler

from booking_bot import bot as booking
from booking_bot import db as booking_db
from catalog_bot import bot as catalog
from catalog_bot import db as catalog_db

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("server")

BASE_URL = (os.getenv("BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").rstrip("/")
# Telegram дозволяє в секреті лише A-Z, a-z, 0-9, _ і -, тому перетворюємо будь-який рядок на hex
SECRET = hashlib.sha256(os.getenv("WEBHOOK_SECRET", "change-me").encode()).hexdigest()
PORT = int(os.getenv("PORT", "8080"))
KEEPALIVE_MINUTES = 10

BOTS = [
    # (шлях, змінна з токеном, модуль бота, модуль бази)
    ("booking", "BOOKING_BOT_TOKEN", booking, booking_db),
    ("catalog", "CATALOG_BOT_TOKEN", catalog, catalog_db),
]


async def health(_request):
    return web.Response(text="ok")


async def keepalive(app: web.Application):
    """Безкоштовний Render засинає без вхідних запитів, тому раз на 10 хв стукаємо самі в себе."""
    if not BASE_URL:
        return
    async with ClientSession() as s:
        while True:
            await asyncio.sleep(KEEPALIVE_MINUTES * 60)
            try:
                async with s.get(f"{BASE_URL}/health") as r:
                    log.info("keepalive %s", r.status)
            except Exception as e:
                log.warning("keepalive failed: %s", e)


def build_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    active: list[tuple[str, Bot]] = []

    for path, env_name, module, db in BOTS:
        token = os.getenv(env_name, "").strip()
        if not token:
            log.warning("%s не задано, бот '%s' пропущено", env_name, path)
            continue
        db.init()
        bot = Bot(token, default=DefaultBotProperties(parse_mode="HTML"))
        SimpleRequestHandler(dispatcher=module.dp, bot=bot, secret_token=SECRET).register(app, path=f"/tg/{path}")
        active.append((path, bot))

    async def on_startup(app: web.Application):
        if not BASE_URL:
            log.error("Немає BASE_URL / RENDER_EXTERNAL_URL — вебхуки не встановлено")
        for path, bot in active:
            try:
                if BASE_URL:
                    await bot.set_webhook(f"{BASE_URL}/tg/{path}", secret_token=SECRET, drop_pending_updates=False)
                me = await bot.get_me()
                log.info("Бот @%s працює на /tg/%s", me.username, path)
            except Exception as e:
                # Один зламаний бот (напр. неправильний токен) не повинен валити весь сервер
                log.error("Бот '%s' не запустився: %s", path, e)
        app["keepalive"] = asyncio.create_task(keepalive(app))

    async def on_cleanup(app: web.Application):
        task = app.get("keepalive")
        if task:
            task.cancel()
        for _, bot in active:
            await bot.session.close()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


if __name__ == "__main__":
    web.run_app(build_app(), host="0.0.0.0", port=PORT)
