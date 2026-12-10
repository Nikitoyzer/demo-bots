import asyncio
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from . import config, db

TZ = ZoneInfo("Europe/Kyiv")
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]

BTN_BOOK = "💈 Записатися"
BTN_PRICES = "💰 Ціни"
BTN_MY = "📋 Мої записи"
BTN_CONTACTS = "📍 Контакти"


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


class Booking(StatesGroup):
    service = State()
    day = State()
    time = State()
    name = State()
    phone = State()
    confirm = State()


# ---------- клавіатури ----------

def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_BOOK)],
            [KeyboardButton(text=BTN_PRICES), KeyboardButton(text=BTN_MY)],
            [KeyboardButton(text=BTN_CONTACTS)],
        ],
        resize_keyboard=True,
    )


def services_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"{name} — {price} грн", callback_data=f"svc:{code}")]
        for code, (name, price, _) in config.SERVICES.items()
    ]
    rows.append([InlineKeyboardButton(text="✖️ Скасувати", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def now() -> datetime:
    return datetime.now(TZ)


def free_slots(day: str) -> list[str]:
    taken = db.taken_times(day)
    current = now()
    slots = []
    for h in range(config.WORK_START_HOUR, config.WORK_END_HOUR):
        t = f"{h:02d}:00"
        if t in taken:
            continue
        if day == current.strftime("%Y-%m-%d") and h <= current.hour:
            continue
        slots.append(t)
    return slots


def days_kb() -> InlineKeyboardMarkup:
    buttons = []
    today = now().date()
    for i in range(config.DAYS_AHEAD + 1):
        d = today + timedelta(days=i)
        if d.weekday() in config.DAYS_OFF:
            continue
        key = d.strftime("%Y-%m-%d")
        if not free_slots(key):
            continue
        label = "Сьогодні" if i == 0 else f"{WEEKDAYS[d.weekday()]} {d:%d.%m}"
        buttons.append(InlineKeyboardButton(text=label, callback_data=f"day:{key}"))
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back:service")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def times_kb(day: str) -> InlineKeyboardMarkup:
    buttons = [InlineKeyboardButton(text=t, callback_data=f"time:{t}") for t in free_slots(day)]
    rows = [buttons[i:i + 4] for i in range(0, len(buttons), 4)]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back:day")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def fmt_day(day: str) -> str:
    d = datetime.strptime(day, "%Y-%m-%d")
    return f"{WEEKDAYS[d.weekday()]} {d:%d.%m}"


def fmt_booking(b) -> str:
    name, price, _ = config.SERVICES.get(b["service"], (b["service"], 0, 0))
    return f"{fmt_day(b['day'])} о {b['time']} — {name} ({price} грн)"


# ---------- загальні команди ----------

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        f"Вітаємо в <b>{config.BUSINESS_NAME}</b>! 👋\n\n"
        "Тут можна записатися онлайн за пару кліків, подивитися ціни та свої записи.",
        reply_markup=main_menu(),
    )


@dp.message(F.text == BTN_PRICES)
async def prices(message: Message):
    lines = [f"• {name} — <b>{price} грн</b> (~{mins} хв)" for name, price, mins in config.SERVICES.values()]
    await message.answer("<b>Наші ціни:</b>\n\n" + "\n".join(lines))


@dp.message(F.text == BTN_CONTACTS)
async def contacts(message: Message):
    await message.answer(
        f"<b>{config.BUSINESS_NAME}</b>\n"
        f"📍 {config.ADDRESS}\n"
        f"📞 {config.PHONE}\n"
        f"📸 <a href=\"{config.INSTAGRAM}\">Instagram</a>\n"
        f"🗺 <a href=\"{config.MAPS_URL}\">Як дістатися</a>",
        disable_web_page_preview=True,
    )


@dp.message(F.text == BTN_MY)
async def my_bookings(message: Message):
    items = db.user_bookings(message.from_user.id, now().strftime("%Y-%m-%d"))
    if not items:
        await message.answer("У вас поки немає записів.")
        return
    for b in items:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ Скасувати запис", callback_data=f"del:{b['id']}")
        ]])
        await message.answer(fmt_booking(b), reply_markup=kb)


@dp.callback_query(F.data.startswith("del:"))
async def delete_booking(call: CallbackQuery, bot: Bot):
    booking_id = int(call.data.split(":")[1])
    b = db.get(booking_id)
    is_admin = call.from_user.id in ADMIN_IDS
    if b and db.delete(booking_id, None if is_admin else call.from_user.id):
        await call.message.edit_text(f"🗑 Скасовано: {fmt_booking(b)}")
        if not is_admin:
            await notify_admins(bot, f"❌ Клієнт скасував запис:\n{fmt_booking(b)}\n{b['name']}, {b['phone']}")
    else:
        await call.message.edit_text("Запис не знайдено.")
    await call.answer()


# ---------- запис ----------

@dp.message(F.text == BTN_BOOK)
async def book_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(Booking.service)
    await message.answer("Оберіть послугу:", reply_markup=services_kb())


@dp.callback_query(F.data == "cancel")
async def cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("Запис скасовано.")
    await call.answer()


@dp.callback_query(Booking.service, F.data.startswith("svc:"))
async def choose_service(call: CallbackQuery, state: FSMContext):
    code = call.data.split(":")[1]
    if code not in config.SERVICES:
        await call.answer("Послуга недоступна", show_alert=True)
        return
    await state.update_data(service=code)
    await state.set_state(Booking.day)
    await call.message.edit_text(f"Послуга: <b>{config.SERVICES[code][0]}</b>\n\nОберіть день:", reply_markup=days_kb())
    await call.answer()


@dp.callback_query(F.data == "back:service")
async def back_service(call: CallbackQuery, state: FSMContext):
    await state.set_state(Booking.service)
    await call.message.edit_text("Оберіть послугу:", reply_markup=services_kb())
    await call.answer()


@dp.callback_query(Booking.day, F.data.startswith("day:"))
async def choose_day(call: CallbackQuery, state: FSMContext):
    day = call.data.split(":", 1)[1]
    await state.update_data(day=day)
    await state.set_state(Booking.time)
    await call.message.edit_text(f"День: <b>{fmt_day(day)}</b>\n\nОберіть час:", reply_markup=times_kb(day))
    await call.answer()


@dp.callback_query(F.data == "back:day")
async def back_day(call: CallbackQuery, state: FSMContext):
    await state.set_state(Booking.day)
    await call.message.edit_text("Оберіть день:", reply_markup=days_kb())
    await call.answer()


@dp.callback_query(Booking.time, F.data.startswith("time:"))
async def choose_time(call: CallbackQuery, state: FSMContext):
    t = call.data.split(":", 1)[1]
    await state.update_data(time=t)
    await state.set_state(Booking.name)
    await call.message.edit_text(f"Час: <b>{t}</b>")
    await call.message.answer("Як до вас звертатися? Напишіть ім'я:")
    await call.answer()


@dp.message(Booking.name, F.text)
async def enter_name(message: Message, state: FSMContext):
    name = message.text.strip()[:50]
    if len(name) < 2:
        await message.answer("Напишіть, будь ласка, ім'я.")
        return
    await state.update_data(name=name)
    await state.set_state(Booking.phone)
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Надіслати номер", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )
    await message.answer("Надішліть номер телефону кнопкою нижче або напишіть його:", reply_markup=kb)


@dp.message(Booking.phone)
async def enter_phone(message: Message, state: FSMContext):
    if message.contact:
        phone = message.contact.phone_number
    else:
        phone = re.sub(r"[^\d+]", "", message.text or "")
        if len(re.sub(r"\D", "", phone)) < 10:
            await message.answer("Схоже, номер неправильний. Спробуйте ще раз, напр. +380671234567")
            return
    await state.update_data(phone=phone)
    await state.set_state(Booking.confirm)
    data = await state.get_data()
    svc_name, price, _ = config.SERVICES[data["service"]]
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Підтвердити", callback_data="confirm"),
        InlineKeyboardButton(text="✖️ Скасувати", callback_data="cancel"),
    ]])
    await message.answer("Перевірте дані:", reply_markup=ReplyKeyboardRemove())
    await message.answer(
        f"💈 {svc_name} — {price} грн\n"
        f"📅 {fmt_day(data['day'])} о {data['time']}\n"
        f"👤 {data['name']}\n"
        f"📞 {phone}",
        reply_markup=kb,
    )


@dp.callback_query(Booking.confirm, F.data == "confirm")
async def confirm(call: CallbackQuery, state: FSMContext, bot: Bot):
    data = await state.get_data()
    booking_id = db.add(call.from_user.id, data["service"], data["day"], data["time"], data["name"], data["phone"])
    await state.clear()
    if booking_id is None:
        await call.message.edit_text("😔 Цей час щойно зайняли. Спробуйте обрати інший.")
        await call.message.answer("Головне меню", reply_markup=main_menu())
        await call.answer()
        return
    b = db.get(booking_id)
    await call.message.edit_text(f"✅ Ви записані!\n\n{fmt_booking(b)}\n\nЧекаємо на вас 🙌")
    await call.message.answer("Головне меню", reply_markup=main_menu())
    username = f"@{call.from_user.username}" if call.from_user.username else "—"
    await notify_admins(bot, f"🆕 Новий запис!\n{fmt_booking(b)}\n👤 {b['name']} ({username})\n📞 {b['phone']}")
    await call.answer()


# ---------- адмін ----------

async def notify_admins(bot: Bot, text: str):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception as e:
            logging.warning("Не вдалося надіслати адміну %s: %s", admin_id, e)


@dp.message(Command("admin"))
async def admin(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    items = db.upcoming(now().strftime("%Y-%m-%d"))
    if not items:
        await message.answer("Майбутніх записів немає.")
        return
    await message.answer(f"<b>Майбутні записи ({len(items)}):</b>")
    for b in items:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ Видалити", callback_data=f"del:{b['id']}")
        ]])
        await message.answer(f"{fmt_booking(b)}\n👤 {b['name']}, 📞 {b['phone']}", reply_markup=kb)


@dp.message(Command("myid"))
async def my_id(message: Message):
    await message.answer(f"Ваш Telegram ID: <code>{message.from_user.id}</code>")


async def main():
    if not TOKEN:
        raise SystemExit("Немає BOT_TOKEN. Створи файл .env (див. .env.example).")
    logging.basicConfig(level=logging.INFO)
    db.init()
    from aiogram.client.default import DefaultBotProperties
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
