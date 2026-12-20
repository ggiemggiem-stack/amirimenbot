import asyncio
import json
import logging
import os
import sqlite3
import time
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery, LabeledPrice, PreCheckoutQuery,
    InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup,
    KeyboardButton
)
from dotenv import load_dotenv
from aiohttp import web
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
DB_PATH = os.getenv("DB_PATH", "amirimen.sqlite3")

if not BOT_TOKEN:
    raise RuntimeError("Set BOT_TOKEN in .env")
if not ADMIN_ID:
    raise RuntimeError("Set ADMIN_ID in .env (your numeric Telegram user ID)")

logging.basicConfig(level=logging.INFO)
bot = Bot(BOT_TOKEN)
dp = Dispatcher()

# Catalog prices: 40% markup already included, rounded to whole Stars.
GIFTS = {
    "heart": ("💝 Сердце с бантом", 21, "heart"),
    "teddy": ("🧸 Мишка", 21, "teddy"),
    "box": ("🎁 Подарочная коробка", 35, "box"),
    "rose": ("🌹 Красная роза", 35, "rose"),
    "cake": ("🎂 Торт", 70, "cake"),
    "bouquet": ("💐 Букет цветов", 70, "bouquet"),
    "rocket": ("🚀 Ракета", 70, "rocket"),
    "trophy": ("🏆 Кубок", 140, "trophy"),
    "ring": ("💍 Кольцо", 140, "ring"),
    "diamond": ("💎 Алмаз", 140, "diamond"),
    "champagne": ("🍾 Шампанское", 70, "champagne"),
}

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            product_key TEXT NOT NULL,
            product_name TEXT NOT NULL,
            amount INTEGER NOT NULL,
            recipient TEXT NOT NULL,
            caption TEXT,
            status TEXT NOT NULL DEFAULT 'awaiting_payment',
            telegram_charge_id TEXT,
            created_at INTEGER NOT NULL
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_seen INTEGER NOT NULL
        )""")

class OrderFlow(StatesGroup):
    recipient = State()
    caption = State()

def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⭐ Купить звёзды"), KeyboardButton(text="🎁 Premium")],
            [KeyboardButton(text="✨ Росписи"), KeyboardButton(text="🛍 NFT Market")],
            [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="💬 Поддержка")],
        ],
        resize_keyboard=True
    )

def gift_keyboard():
    rows, row = [], []
    for key, (name, price, _) in GIFTS.items():
        row.append(InlineKeyboardButton(text=f"{name} · {price} ⭐", callback_data=f"gift:{key}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)

def admin_order_keyboard(order_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Выполнен", callback_data=f"done:{order_id}"),
            InlineKeyboardButton(text="❌ Отменить", callback_data=f"cancel:{order_id}")
        ]
    ])

@dp.message(CommandStart())
async def start(message: Message):
    with db() as con:
        con.execute(
            "INSERT OR REPLACE INTO users(user_id, username, first_seen) VALUES(?,?,COALESCE((SELECT first_seen FROM users WHERE user_id=?),?))",
            (message.from_user.id, message.from_user.username, message.from_user.id, int(time.time()))
        )
    await message.answer(
        "✨ <b>Amirimen</b>\n\nПокупка Telegram-подарков, звёзд и Premium.\nВыбери нужный раздел:",
        reply_markup=main_menu(), parse_mode="HTML"
    )

@dp.message(F.text == "✨ Росписи")
async def catalog(message: Message):
    await message.answer(
        "✨ <b>Магазин росписей Amirimen</b>\n"
        "Выбери подарок. Подпись будет передана администратору вместе с заказом.\n\n"
        "Все цены указаны в Telegram Stars:",
        reply_markup=gift_keyboard(), parse_mode="HTML"
    )

@dp.callback_query(F.data.startswith("gift:"))
async def choose_gift(call: CallbackQuery, state: FSMContext):
    key = call.data.split(":", 1)[1]
    if key not in GIFTS:
        await call.answer("Товар не найден", show_alert=True)
        return
    name, price, _ = GIFTS[key]
    await state.update_data(product_key=key)
    await state.set_state(OrderFlow.recipient)
    await call.message.answer(f"Вы выбрали <b>{name}</b> за <b>{price} ⭐</b>.\n\nОтправьте @username получателя:", parse_mode="HTML")
    await call.answer()

@dp.message(OrderFlow.recipient)
async def get_recipient(message: Message, state: FSMContext):
    recipient = (message.text or "").strip()
    if not recipient.startswith("@") or len(recipient) < 3 or " " in recipient:
        await message.answer("Укажите username в формате @username.")
        return
    await state.update_data(recipient=recipient)
    await state.set_state(OrderFlow.caption)
    await message.answer("Напишите подпись к подарку. Если подпись не нужна, отправьте —")

@dp.message(OrderFlow.caption)
async def get_caption(message: Message, state: FSMContext):
    data = await state.get_data()
    key = data["product_key"]
    name, price, _ = GIFTS[key]
    caption = (message.text or "").strip()
    if caption == "—":
        caption = ""
    if len(caption) > 180:
        await message.answer("Подпись слишком длинная. Максимум 180 символов.")
        return

    with db() as con:
        cur = con.execute(
            """INSERT INTO orders(user_id, username, product_key, product_name, amount, recipient, caption, status, created_at)
               VALUES(?,?,?,?,?,?,?,'awaiting_payment',?)""",
            (message.from_user.id, message.from_user.username, key, name, price, data["recipient"], caption, int(time.time()))
        )
        order_id = cur.lastrowid

    await state.clear()
    payload = f"amirimen_order:{order_id}:{message.from_user.id}"
    try:
        await bot.send_invoice(
            chat_id=message.chat.id,
            title=f"Amirimen — {name}",
            description=f"Подарок для {data['recipient']}. Подпись: {caption or 'без подписи'}",
            payload=payload,
            currency="XTR",
            prices=[LabeledPrice(label=name, amount=price)],
            provider_token=""
        )
    except Exception:
        with db() as con:
            con.execute("UPDATE orders SET status='payment_error' WHERE id=?", (order_id,))
        raise

@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    try:
        prefix, order_id, user_id = query.invoice_payload.split(":")
        order_id, user_id = int(order_id), int(user_id)
        with db() as con:
            order = con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        valid = (
            prefix == "amirimen_order" and order is not None
            and order["user_id"] == query.from_user.id == user_id
            and order["amount"] == query.total_amount
            and order["status"] == "awaiting_payment"
            and query.currency == "XTR"
        )
        await query.answer(ok=valid, error_message=None if valid else "Заказ недействителен или уже оплачен.")
    except Exception:
        await query.answer(ok=False, error_message="Не удалось проверить заказ. Попробуйте ещё раз.")

@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payment = message.successful_payment
    try:
        prefix, order_id, user_id = payment.invoice_payload.split(":")
        order_id = int(order_id)
    except Exception:
        await message.answer("Оплата получена, но заказ не удалось сопоставить. Напишите в поддержку.")
        return

    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order or order["user_id"] != message.from_user.id:
            await message.answer("Оплата получена. Напишите в поддержку и укажите платёж.")
            return
        if order["status"] != "awaiting_payment":
            await message.answer("Этот заказ уже обработан.")
            return
        con.execute(
            "UPDATE orders SET status='paid', telegram_charge_id=? WHERE id=?",
            (payment.telegram_payment_charge_id, order_id)
        )

    uname = f"@{order['username']}" if order["username"] else "не указан"
    ticket = (
        f"🎫 <b>Новый тикет Amirimen №{order_id}</b>\n\n"
        f"Покупатель: {uname}\n"
        f"Telegram ID: <code>{order['user_id']}</code>\n"
        f"Подарок: {order['product_name']}\n"
        f"Оплата: {order['amount']} ⭐\n"
        f"Получатель: {order['recipient']}\n"
        f"Подпись: {order['caption'] or 'без подписи'}\n"
        f"Статус: 🟡 Ожидает выдачи"
    )
    await bot.send_message(ADMIN_ID, ticket, parse_mode="HTML", reply_markup=admin_order_keyboard(order_id))
    await message.answer(
        f"✅ Оплата прошла! Заказ №{order_id} отправлен администратору.\n"
        "Подарок будет выдан вручную. Статус можно уточнить в поддержке."
    )

@dp.callback_query(F.data.startswith(("done:", "cancel:")))
async def admin_update_order(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        await call.answer("Нет доступа", show_alert=True)
        return
    action, raw_id = call.data.split(":")
    order_id = int(raw_id)
    status = "completed" if action == "done" else "cancelled"
    with db() as con:
        order = con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            await call.answer("Заказ не найден", show_alert=True)
            return
        if order["status"] not in ("paid", "completed", "cancelled"):
            await call.answer("Заказ ещё не оплачен", show_alert=True)
            return
        con.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
    label = "✅ Выполнен" if status == "completed" else "❌ Отменён"
    await call.message.edit_text(call.message.text + f"\n\n<b>{label}</b>", parse_mode="HTML", reply_markup=None)
    await bot.send_message(order["user_id"], f"Статус заказа №{order_id}: {label}.")
    await call.answer("Статус обновлён")

@dp.message(F.text == "👤 Профиль")
async def profile(message: Message):
    with db() as con:
        total = con.execute("SELECT COUNT(*) FROM orders WHERE user_id=?", (message.from_user.id,)).fetchone()[0]
        paid = con.execute("SELECT COUNT(*) FROM orders WHERE user_id=? AND status IN ('paid','completed')", (message.from_user.id,)).fetchone()[0]
    await message.answer(
        f"👤 <b>Профиль Amirimen</b>\nID: <code>{message.from_user.id}</code>\n"
        f"Заказов: {total}\nОплачено: {paid}",
        parse_mode="HTML"
    )

@dp.message(F.text == "🛍 NFT Market")
async def nft(message: Message):
    await message.answer("🛍 NFT Market\n\n<em>Раздел находится в разработке.</em>", parse_mode="HTML")

@dp.message(F.text == "⭐ Купить звёзды")
async def stars(message: Message):
    await message.answer("⭐ Покупка Telegram Stars\n\nНапишите в поддержку, чтобы оформить заказ. Цены добавим в админ-панель.")

@dp.message(F.text == "🎁 Premium")
async def premium(message: Message):
    await message.answer("🎁 Telegram Premium\n\nНапишите в поддержку, чтобы оформить заказ. Цены добавим в админ-панель.")

@dp.message(F.text == "💬 Поддержка")
async def support(message: Message):
    await message.answer("💬 Напишите сообщение для поддержки — я передам его администратору.")
    await dp.storage.close() if False else asyncio.sleep(0)
    # Next ordinary message is handled by support_message below.

@dp.message(F.text & ~F.text.startswith("/"))
async def support_message(message: Message):
    if message.text in {"⭐ Купить звёзды", "🎁 Premium", "✨ Росписи", "🛍 NFT Market", "👤 Профиль", "💬 Поддержка"}:
        return
    if message.from_user.id == ADMIN_ID:
        return
    await bot.send_message(
        ADMIN_ID,
        f"💬 <b>Сообщение в поддержку</b>\nОт: @{message.from_user.username or 'без username'} "
        f"(<code>{message.from_user.id}</code>)\n\n{message.text}",
        parse_mode="HTML"
    )
    await message.answer("Сообщение отправлено в поддержку.")

@dp.message(Command("admin"))
async def admin(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("Нет доступа.")
        return
    with db() as con:
        rows = con.execute("SELECT id, product_name, amount, status FROM orders ORDER BY id DESC LIMIT 15").fetchall()
    if not rows:
        await message.answer("Заказов пока нет.")
        return
    lines = ["<b>Последние заказы Amirimen</b>"]
    for row in rows:
        lines.append(f"№{row['id']} · {row['product_name']} · {row['amount']} ⭐ · {row['status']}")
    await message.answer("\n".join(lines), parse_mode="HTML")

async def main():
    init_db()

    host = os.getenv("RENDER_EXTERNAL_HOSTNAME")
    port = int(os.getenv("PORT", "10000"))

    if not host:
        raise RuntimeError("RENDER_EXTERNAL_HOSTNAME is missing")

    webhook_path = "/telegram-webhook"
    webhook_secret = "amirimen_webhook_secret_2026"

    app = web.Application()

    SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=webhook_secret
    ).register(app, path=webhook_path)

    setup_application(app, dp, bot=bot)

    await bot.set_webhook(
        url=f"https://{host}{webhook_path}",
        secret_token=webhook_secret
    )

    runner = web.AppRunner(app)
    await runner.setup()

    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    logging.info("Webhook server started on port %s", port)

    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
