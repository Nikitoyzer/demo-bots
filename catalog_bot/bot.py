import asyncio
import json
import logging
import os
import re
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton as IB,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from . import config, db

BTN_CATALOG = "🛍 Каталог"
BTN_CART = "🛒 Кошик"
BTN_ORDERS = "📦 Мої замовлення"
BTN_ABOUT = "ℹ️ Про нас"


def load_env():
    env = Path(__file__).with_name(".env")
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()
TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x}

dp = Dispatcher()


class Checkout(StatesGroup):
    name = State()
    phone = State()
    delivery = State()
    address = State()
    payment = State()
    comment = State()
    confirm = State()


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_CATALOG), KeyboardButton(text=BTN_CART)],
            [KeyboardButton(text=BTN_ORDERS), KeyboardButton(text=BTN_ABOUT)],
        ],
        resize_keyboard=True,
    )


async def safe_edit(message: Message, text: str, markup=None):
    """Редагує текст або підпис до фото; якщо не виходить, надсилає нове повідомлення."""
    try:
        if message.photo:
            await message.edit_caption(caption=text, reply_markup=markup)
        else:
            await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            await message.answer(text, reply_markup=markup)


# ---------- кошик: підрахунки ----------

def cart_items(user_id: int) -> dict[str, int]:
    return {p: q for p, q in db.cart_get(user_id).items() if p in config.PRODUCTS}


def items_total(items: dict[str, int]) -> int:
    return sum(config.PRODUCTS[p]["price"] * q for p, q in items.items() if p in config.PRODUCTS)


def items_text(items: dict[str, int]) -> str:
    lines = []
    for p, q in items.items():
        prod = config.PRODUCTS.get(p)
        if prod:
            lines.append(f"• {prod['name']} × {q} = <b>{prod['price'] * q} грн</b>")
        else:
            lines.append(f"• {p} × {q}")
    return "\n".join(lines)


def delivery_note(total: int) -> str:
    if config.FREE_DELIVERY_FROM and total >= config.FREE_DELIVERY_FROM:
        return "🎉 Доставка Новою Поштою безкоштовна!"
    if config.FREE_DELIVERY_FROM:
        return f"🚚 До безкоштовної доставки ще {config.FREE_DELIVERY_FROM - total} грн"
    return ""


# ---------- старт / інфо ----------

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        f"Вітаємо в <b>{config.SHOP_NAME}</b>!\n{config.SHOP_DESCRIPTION}\n\n"
        "Обирайте товари в каталозі, складайте кошик і оформлюйте замовлення прямо тут 👇",
        reply_markup=main_menu(),
    )


@dp.message(F.text == BTN_ABOUT)
async def about(message: Message):
    await message.answer(
        f"<b>{config.SHOP_NAME}</b>\n{config.SHOP_DESCRIPTION}\n\n"
        f"📞 {config.PHONE}\n"
        f"📸 <a href=\"{config.INSTAGRAM}\">Instagram</a>\n\n"
        "Доставка: " + ", ".join(v.split(" ", 1)[1] for v in config.DELIVERY_METHODS.values()) + "\n"
        "Оплата: " + ", ".join(v.split(" ", 1)[1] for v in config.PAYMENT_METHODS.values()),
        disable_web_page_preview=True,
    )


# ---------- каталог ----------

def categories_kb() -> InlineKeyboardMarkup:
    return kb(*[[IB(text=name, callback_data=f"cat:{code}")] for code, name in config.CATEGORIES.items()])


@dp.message(F.text == BTN_CATALOG)
async def catalog(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Оберіть категорію:", reply_markup=categories_kb())


@dp.callback_query(F.data == "catalog")
async def catalog_cb(call: CallbackQuery):
    if call.message.photo:
        await call.message.answer("Оберіть категорію:", reply_markup=categories_kb())
    else:
        await safe_edit(call.message, "Оберіть категорію:", categories_kb())
    await call.answer()


@dp.callback_query(F.data.startswith("cat:"))
async def category(call: CallbackQuery):
    cat = call.data.split(":", 1)[1]
    rows = [
        [IB(text=f"{p['name']} — {p['price']} грн", callback_data=f"p:{code}")]
        for code, p in config.PRODUCTS.items() if p["cat"] == cat
    ]
    rows.append([IB(text="⬅️ Категорії", callback_data="catalog")])
    text = f"<b>{config.CATEGORIES.get(cat, 'Товари')}</b>"
    if call.message.photo:
        await call.message.answer(text, reply_markup=kb(*rows))
    else:
        await safe_edit(call.message, text, kb(*rows))
    await call.answer()


def product_view(code: str, qty: int) -> tuple[str, InlineKeyboardMarkup]:
    p = config.PRODUCTS[code]
    text = f"<b>{p['name']}</b>\n\n{p['desc']}\n\n💰 <b>{p['price']} грн</b>"
    if qty:
        text += f"\n🛒 У кошику: {qty} шт."
    markup = kb(
        [IB(text="➖", callback_data=f"pm:{code}"),
         IB(text=f"{qty} шт." if qty else "Додати 👉", callback_data=f"pp:{code}"),
         IB(text="➕", callback_data=f"pp:{code}")],
        [IB(text="🛒 Перейти в кошик", callback_data="cart")],
        [IB(text="⬅️ Назад до категорії", callback_data=f"cat:{p['cat']}")],
    )
    return text, markup


@dp.callback_query(F.data.startswith("p:"))
async def product(call: CallbackQuery):
    code = call.data.split(":", 1)[1]
    if code not in config.PRODUCTS:
        await call.answer("Товар більше недоступний", show_alert=True)
        return
    qty = db.cart_get(call.from_user.id).get(code, 0)
    text, markup = product_view(code, qty)
    photo = config.PRODUCTS[code].get("photo")
    if photo:
        await call.message.answer_photo(photo, caption=text, reply_markup=markup)
    else:
        await safe_edit(call.message, text, markup)
    await call.answer()


@dp.callback_query(F.data.startswith(("pp:", "pm:")))
async def product_qty(call: CallbackQuery):
    action, code = call.data.split(":", 1)
    if code not in config.PRODUCTS:
        await call.answer("Товар більше недоступний", show_alert=True)
        return
    qty = db.cart_change(call.from_user.id, code, 1 if action == "pp" else -1)
    text, markup = product_view(code, qty)
    await safe_edit(call.message, text, markup)
    await call.answer("Додано в кошик" if action == "pp" else "Оновлено")


# ---------- кошик ----------

def cart_view(user_id: int) -> tuple[str, InlineKeyboardMarkup | None]:
    items = cart_items(user_id)
    if not items:
        return "🛒 Кошик порожній.", kb([IB(text="🛍 До каталогу", callback_data="catalog")])
    total = items_total(items)
    text = f"<b>Ваш кошик:</b>\n\n{items_text(items)}\n\n<b>Разом: {total} грн</b>\n{delivery_note(total)}"
    rows = []
    for code, q in items.items():
        name = config.PRODUCTS[code]["name"]
        rows.append([IB(text="➖", callback_data=f"cm:{code}"),
                     IB(text=f"{name[:22]} ×{q}", callback_data=f"p:{code}"),
                     IB(text="➕", callback_data=f"cp:{code}")])
    rows.append([IB(text="✅ Оформити замовлення", callback_data="checkout")])
    rows.append([IB(text="🗑 Очистити", callback_data="cart_clear"),
                 IB(text="🛍 Каталог", callback_data="catalog")])
    return text, kb(*rows)


@dp.message(F.text == BTN_CART)
async def cart(message: Message, state: FSMContext):
    await state.clear()
    text, markup = cart_view(message.from_user.id)
    await message.answer(text, reply_markup=markup)


@dp.callback_query(F.data == "cart")
async def cart_cb(call: CallbackQuery):
    text, markup = cart_view(call.from_user.id)
    if call.message.photo:
        await call.message.answer(text, reply_markup=markup)
    else:
        await safe_edit(call.message, text, markup)
    await call.answer()


@dp.callback_query(F.data.startswith(("cp:", "cm:")))
async def cart_qty(call: CallbackQuery):
    action, code = call.data.split(":", 1)
    db.cart_change(call.from_user.id, code, 1 if action == "cp" else -1)
    text, markup = cart_view(call.from_user.id)
    await safe_edit(call.message, text, markup)
    await call.answer()


@dp.callback_query(F.data == "cart_clear")
async def cart_clear(call: CallbackQuery):
    db.cart_clear(call.from_user.id)
    text, markup = cart_view(call.from_user.id)
    await safe_edit(call.message, text, markup)
    await call.answer("Кошик очищено")


# ---------- оформлення ----------

@dp.callback_query(F.data == "checkout")
async def checkout(call: CallbackQuery, state: FSMContext):
    if not cart_items(call.from_user.id):
        await call.answer("Кошик порожній", show_alert=True)
        return
    await state.clear()
    await state.set_state(Checkout.name)
    await call.message.answer("Оформлюємо замовлення 📝\n\nВаше ім'я та прізвище (як у паспорті, для Нової Пошти):",
                              reply_markup=kb([IB(text="✖️ Скасувати", callback_data="co_cancel")]))
    await call.answer()


@dp.callback_query(F.data == "co_cancel")
async def checkout_cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit(call.message, "Оформлення скасовано. Товари залишилися в кошику.")
    await call.message.answer("Головне меню", reply_markup=main_menu())
    await call.answer()


@dp.message(Checkout.name, F.text)
async def co_name(message: Message, state: FSMContext):
    name = message.text.strip()[:80]
    if len(name.split()) < 2:
        await message.answer("Вкажіть, будь ласка, ім'я та прізвище (два слова).")
        return
    await state.update_data(name=name)
    await state.set_state(Checkout.phone)
    await message.answer(
        "Номер телефону (надішліть кнопкою нижче або напишіть):",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="📱 Надіслати номер", request_contact=True)]],
            resize_keyboard=True, one_time_keyboard=True,
        ),
    )


@dp.message(Checkout.phone)
async def co_phone(message: Message, state: FSMContext):
    if message.contact:
        phone = message.contact.phone_number
    else:
        phone = re.sub(r"[^\d+]", "", message.text or "")
        if len(re.sub(r"\D", "", phone)) < 10:
            await message.answer("Схоже, номер неправильний. Наприклад: +380671234567")
            return
    await state.update_data(phone=phone)
    await state.set_state(Checkout.delivery)
    await message.answer("Дякуємо!", reply_markup=ReplyKeyboardRemove())
    await message.answer(
        "Спосіб доставки:",
        reply_markup=kb(*[[IB(text=v, callback_data=f"dl:{k}")] for k, v in config.DELIVERY_METHODS.items()]),
    )


@dp.callback_query(Checkout.delivery, F.data.startswith("dl:"))
async def co_delivery(call: CallbackQuery, state: FSMContext):
    method = call.data.split(":", 1)[1]
    await state.update_data(delivery=method)
    await safe_edit(call.message, f"Доставка: {config.DELIVERY_METHODS[method]}")
    if method == "np":
        await state.set_state(Checkout.address)
        await call.message.answer("Місто та номер відділення або поштомату Нової Пошти\n(напр.: Львів, відділення 12):")
    else:
        await state.update_data(address="Самовивіз")
        await ask_payment(call.message, state)
    await call.answer()


@dp.message(Checkout.address, F.text)
async def co_address(message: Message, state: FSMContext):
    address = message.text.strip()[:150]
    if len(address) < 5:
        await message.answer("Вкажіть місто та номер відділення, будь ласка.")
        return
    await state.update_data(address=address)
    await ask_payment(message, state)


async def ask_payment(message: Message, state: FSMContext):
    await state.set_state(Checkout.payment)
    await message.answer(
        "Спосіб оплати:",
        reply_markup=kb(*[[IB(text=v, callback_data=f"pay:{k}")] for k, v in config.PAYMENT_METHODS.items()]),
    )


@dp.callback_query(Checkout.payment, F.data.startswith("pay:"))
async def co_payment(call: CallbackQuery, state: FSMContext):
    method = call.data.split(":", 1)[1]
    await state.update_data(payment=method)
    await state.set_state(Checkout.comment)
    await safe_edit(call.message, f"Оплата: {config.PAYMENT_METHODS[method]}")
    await call.message.answer("Коментар до замовлення (текст для листівки, побажання)?",
                              reply_markup=kb([IB(text="Без коментаря ➡️", callback_data="no_comment")]))
    await call.answer()


@dp.callback_query(Checkout.comment, F.data == "no_comment")
async def co_no_comment(call: CallbackQuery, state: FSMContext):
    await state.update_data(comment=None)
    await safe_edit(call.message, "Без коментаря.")
    await show_summary(call.message, call.from_user.id, state)
    await call.answer()


@dp.message(Checkout.comment, F.text)
async def co_comment(message: Message, state: FSMContext):
    await state.update_data(comment=message.text.strip()[:300])
    await show_summary(message, message.from_user.id, state)


def order_text(items, total, d) -> str:
    text = (
        f"{items_text(items)}\n\n<b>Разом: {total} грн</b>\n\n"
        f"👤 {d['name']}\n📞 {d['phone']}\n"
        f"{config.DELIVERY_METHODS.get(d['delivery'], d['delivery'])}: {d['address']}\n"
        f"{config.PAYMENT_METHODS.get(d['payment'], d['payment'])}"
    )
    if d.get("comment"):
        text += f"\n💬 {d['comment']}"
    return text


async def show_summary(message: Message, user_id: int, state: FSMContext):
    items = cart_items(user_id)
    if not items:
        await state.clear()
        await message.answer("Кошик порожній.", reply_markup=main_menu())
        return
    data = await state.get_data()
    await state.set_state(Checkout.confirm)
    await message.answer(
        "<b>Перевірте замовлення:</b>\n\n" + order_text(items, items_total(items), data),
        reply_markup=kb([IB(text="✅ Підтвердити", callback_data="co_ok"),
                         IB(text="✖️ Скасувати", callback_data="co_cancel")]),
    )


@dp.callback_query(Checkout.confirm, F.data == "co_ok")
async def co_ok(call: CallbackQuery, state: FSMContext, bot: Bot):
    items = cart_items(call.from_user.id)
    if not items:
        await state.clear()
        await call.answer("Кошик порожній", show_alert=True)
        return
    d = await state.get_data()
    total = items_total(items)
    order_id = db.order_create(call.from_user.id, items, total, d["name"], d["phone"],
                               d["delivery"], d["address"], d["payment"], d.get("comment"))
    db.cart_clear(call.from_user.id)
    await state.clear()

    await safe_edit(call.message, f"✅ <b>Замовлення №{order_id} прийнято!</b>\n\n" + order_text(items, total, d))
    if d["payment"] == "card":
        await call.message.answer(
            f"💳 Сума до оплати: <b>{total} грн</b>\n{config.CARD_DETAILS}\n"
            f"Призначення: замовлення №{order_id}\n\n"
            "Після оплати надішліть, будь ласка, скрін квитанції сюди в чат."
        )
    await call.message.answer("Менеджер зв'яжеться з вами найближчим часом. Дякуємо! 🧡", reply_markup=main_menu())

    username = f"@{call.from_user.username}" if call.from_user.username else f"id {call.from_user.id}"
    await notify_admins(bot, f"🆕 <b>Нове замовлення №{order_id}</b> ({username})\n\n" + order_text(items, total, d),
                        status_kb(order_id))
    await call.answer()


# ---------- мої замовлення ----------

@dp.message(F.text == BTN_ORDERS)
async def my_orders(message: Message, state: FSMContext):
    await state.clear()
    orders = db.orders_by_user(message.from_user.id)
    if not orders:
        await message.answer("У вас поки немає замовлень.")
        return
    lines = [f"№{o['id']} · {o['total']} грн · {db.STATUSES.get(o['status'], o['status'])}" for o in orders]
    await message.answer("<b>Ваші замовлення:</b>\n\n" + "\n".join(lines))


# Скріни оплати та інші фото від клієнта пересилаємо адміну
@dp.message(F.photo | F.document)
async def forward_receipt(message: Message, state: FSMContext, bot: Bot):
    if message.from_user.id in ADMIN_IDS:
        return
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, f"📎 Файл від клієнта {message.from_user.full_name} (id {message.from_user.id}):")
            await message.forward(admin_id)
        except Exception as e:
            logging.warning("Не вдалося переслати адміну %s: %s", admin_id, e)
    await message.answer("Дякуємо, передали менеджеру 👍")


# ---------- адмін ----------

def status_kb(order_id: int) -> InlineKeyboardMarkup:
    btns = [IB(text=label, callback_data=f"st:{order_id}:{code}") for code, label in db.STATUSES.items() if code != "new"]
    return kb(btns[:2], btns[2:])


async def notify_admins(bot: Bot, text: str, markup=None):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text, reply_markup=markup)
        except Exception as e:
            logging.warning("Не вдалося надіслати адміну %s: %s", admin_id, e)


@dp.callback_query(F.data.startswith("st:"))
async def set_status(call: CallbackQuery, bot: Bot):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer()
        return
    _, oid, status = call.data.split(":")
    order = db.order_get(int(oid))
    if not order:
        await call.answer("Замовлення не знайдено", show_alert=True)
        return
    db.order_set_status(order["id"], status)
    label = db.STATUSES[status]
    base = call.message.html_text.split("\n\n📌")[0]
    await safe_edit(call.message, f"{base}\n\n📌 Статус: {label}", status_kb(order["id"]))
    try:
        await bot.send_message(order["user_id"], f"Статус вашого замовлення №{order['id']}: <b>{label}</b>")
    except Exception as e:
        logging.warning("Не вдалося повідомити клієнта: %s", e)
    await call.answer(f"Статус: {label}")


@dp.message(Command("orders"))
async def admin_orders(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    orders = db.orders_active()
    if not orders:
        await message.answer("Активних замовлень немає 🎉")
        return
    for o in orders:
        d = dict(o)
        items = json.loads(o["items"])
        await message.answer(
            f"<b>№{o['id']}</b> · {db.STATUSES.get(o['status'])} · {o['created_at']}\n\n" + order_text(items, o["total"], d),
            reply_markup=status_kb(o["id"]),
        )


@dp.message(Command("stats"))
async def admin_stats(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    n, s = db.stats()
    await message.answer(f"📊 Замовлень: <b>{n}</b>\n💰 Сума: <b>{s} грн</b>")


@dp.message(Command("myid"))
async def my_id(message: Message):
    await message.answer(f"Ваш Telegram ID: <code>{message.from_user.id}</code>")


async def main():
    if not TOKEN:
        raise SystemExit("Немає BOT_TOKEN. Створи файл .env (див. .env.example).")
    logging.basicConfig(level=logging.INFO)
    db.init()
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
