#!/usr/bin/env python3
"""
Video Games Bot v2 - IMPROVED & HARDENED
- Увеличены столбцы в меню (2-3 кнопки в ряд для красоты)
- Меньше флуда: редактирование сообщений, меньше новых
- Категории логов + больше логов (category в БД)
- Кнопка "Выдать поддержку" теперь работает (admin_set_support)
- Анонимность: "🛠 Агент поддержки" везде (рассылка, тикеты)
- Приятное меню тикетов + управление прямо в ответе
- При закрытии тикета: "Выдать компенсацию?" Да/Нет → спросить сумму → официальное сообщение + начисление
- Тикеты: рандомные 3-значные ID (ticket_code) — уже было, улучшено отображение
"""

import asyncio
import aiosqlite
import logging
import os
import random
import string
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    BotCommand, InputMediaPhoto, InputMediaVideo
)
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties

# ==================== НАСТРОЙКИ ====================
BOT_TOKEN = "8987010493:AAFBgnSb-41JsNlCqNvgZvPwOz0syFdwRMs"
OWNER_ID = 8592184380
DB_NAME = "video_games_bot.db"

REQUIRED_CHANNEL_LINK = "https://t.me/doeload"
REQUIRED_CHANNEL = "@doeload"

REFERRAL_BONUS = 10
REFERRAL_MIN_AGE_HOURS = 12

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не задан!")

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

# ==================== БАЗА ДАННЫХ ====================
async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            diamonds INTEGER DEFAULT 0,
            last_bonus TEXT,
            is_banned INTEGER DEFAULT 0,
            status TEXT DEFAULT 'user',
            referrer_id INTEGER DEFAULT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            referral_paid INTEGER DEFAULT 0,
            internal_id TEXT UNIQUE,
            last_active TEXT
        )""")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_users_referrer ON users(referrer_id)")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_users_internal ON users(internal_id)")

        await db.execute("""CREATE TABLE IF NOT EXISTS content (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id TEXT,
            content_type TEXT,
            added_by INTEGER
        )""")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_content_type ON content(content_type)")

        await db.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_username TEXT,
            reward INTEGER DEFAULT 5,
            is_active INTEGER DEFAULT 1
        )""")

        await db.execute("""CREATE TABLE IF NOT EXISTS support_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_code TEXT UNIQUE,
            user_id INTEGER,
            status TEXT DEFAULT 'open',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        try:
            await db.execute("ALTER TABLE support_tickets ADD COLUMN ticket_code TEXT UNIQUE")
        except aiosqlite.OperationalError:
            pass  # Column already exists

        await db.execute("""CREATE TABLE IF NOT EXISTS support_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER,
            user_id INTEGER,
            message TEXT,
            is_admin INTEGER DEFAULT 0
        )""")

        await db.execute("""CREATE TABLE IF NOT EXISTS promo_codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE,
            diamonds INTEGER,
            max_uses INTEGER,
            current_uses INTEGER DEFAULT 0,
            created_by INTEGER
        )""")

        await db.execute("""CREATE TABLE IF NOT EXISTS packs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            description TEXT,
            price INTEGER DEFAULT 20,
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")

        await db.execute("""CREATE TABLE IF NOT EXISTS pack_content (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pack_id INTEGER,
            file_id TEXT,
            content_type TEXT,
            added_by INTEGER,
            added_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_pack_content_pack_id ON pack_content(pack_id)")

        await db.execute("""CREATE TABLE IF NOT EXISTS user_packs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            pack_id INTEGER,
            purchased_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, pack_id)
        )""")

        await db.execute("""CREATE TABLE IF NOT EXISTS admin_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
            actor_id INTEGER,
            action TEXT,
            target_id INTEGER,
            details TEXT,
            category TEXT DEFAULT 'general'
        )""")
        try:
            await db.execute("ALTER TABLE admin_logs ADD COLUMN category TEXT DEFAULT 'general'")
        except aiosqlite.OperationalError:
            pass  # Column already exists

        await db.commit()
        logger.info("База данных инициализирована (с категориями логов)")

async def log_action(actor_id: int, action: str, target_id: int = None, details: str = "", category: str = "general"):
    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute(
                "INSERT INTO admin_logs (actor_id, action, target_id, details, category) VALUES (?, ?, ?, ?, ?)",
                (actor_id, action, target_id, details, category)
            )
            await db.commit()
    except Exception as e:
        logger.error(f"Log error: {e}")

# ==================== ВСПОМОГАТЕЛЬНЫЕ ====================
async def get_user_info(user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        row = await (await db.execute(
            """SELECT diamonds, is_banned, status, referrer_id, created_at, internal_id, last_active 
               FROM users WHERE user_id = ?""", (user_id,)
        )).fetchone()
        if row:
            return {
                "diamonds": row[0], "is_banned": row[1], "status": row[2],
                "referrer_id": row[3], "created_at": row[4], "internal_id": row[5], "last_active": row[6]
            }
        return {"diamonds": 0, "is_banned": 0, "status": "user", "referrer_id": None,
                "created_at": None, "internal_id": None, "last_active": None}

async def check_banned(user_id: int) -> bool:
    info = await get_user_info(user_id)
    return info["is_banned"] == 1

async def is_staff(user_id: int) -> bool:
    if user_id == OWNER_ID:
        return True
    info = await get_user_info(user_id)
    return info.get("status") in ["owner", "support"]

async def get_user_status(user_id: int) -> str:
    if user_id == OWNER_ID:
        return "owner"
    info = await get_user_info(user_id)
    return info.get("status", "user")

async def generate_internal_id() -> str:
    while True:
        new_id = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
        async with aiosqlite.connect(DB_NAME) as db:
            exists = await (await db.execute("SELECT 1 FROM users WHERE internal_id = ?", (new_id,))).fetchone()
            if not exists:
                return new_id

async def get_or_create_user(user_id: int, username: str = None, referrer_id: int = None):
    async with aiosqlite.connect(DB_NAME) as db:
        existing = await (await db.execute(
            "SELECT user_id, referrer_id, internal_id FROM users WHERE user_id = ?", (user_id,)
        )).fetchone()
        if existing:
            if referrer_id and existing[1] is None and referrer_id != user_id:
                await db.execute("UPDATE users SET referrer_id = ? WHERE user_id = ?", (referrer_id, user_id))
                await db.commit()
            return
        internal_id = await generate_internal_id()
        await db.execute(
            "INSERT INTO users (user_id, username, referrer_id, internal_id, last_active) VALUES (?, ?, ?, ?, ?)",
            (user_id, username or "", referrer_id, internal_id, datetime.now().isoformat())
        )
        await db.commit()

async def update_last_active(user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET last_active = ? WHERE user_id = ?", (datetime.now().isoformat(), user_id))
        await db.commit()

async def give_referral_bonus(user_id: int):
    async with aiosqlite.connect(DB_NAME) as db:
        try:
            row = await (await db.execute(
                "SELECT referrer_id, referral_paid, created_at FROM users WHERE user_id = ?", (user_id,)
            )).fetchone()
            if not row or not row[0] or row[1] == 1:
                return
            referrer_id = row[0]
            if referrer_id == user_id:
                return
            created_at = row[2]
            if created_at:
                created_dt = datetime.fromisoformat(created_at)
                if (datetime.now() - created_dt).total_seconds() < REFERRAL_MIN_AGE_HOURS * 3600:
                    return
            ref_info = await (await db.execute("SELECT is_banned FROM users WHERE user_id = ?", (referrer_id,))).fetchone()
            if not ref_info or ref_info[0] == 1:
                return
            await db.execute("UPDATE users SET diamonds = diamonds + ?, referral_paid = 1 WHERE user_id = ?", (REFERRAL_BONUS, user_id))
            await db.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (REFERRAL_BONUS, referrer_id))
            await db.commit()
            await log_action(user_id, "referral_bonus", target_id=referrer_id, details=f"+{REFERRAL_BONUS} 💎", category="referral")
            try:
                await bot.send_message(referrer_id, f"🎉 <b>Новый реферал!</b>\n\n+{REFERRAL_BONUS} 💎")
                await bot.send_message(user_id, f"🎉 <b>Реферальный бонус начислен!</b>\n\n+{REFERRAL_BONUS} 💎")
            except Exception as e:
                logger.warning(f"Failed to send referral notification to {referrer_id} or {user_id}: {e}")
        except Exception as e:
            await db.rollback()
            logger.error(f"Referral error: {e}")

async def is_subscribed(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(REQUIRED_CHANNEL, user_id)
        return member.status in ["member", "administrator", "creator"]
    except Exception as e:
        logger.warning(f"Subscription check failed for user {user_id}: {e}")
        return False

def cancel_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Отмена", callback_data="cancel_fsm")]])

# ==================== FSM ====================
class AdminAddContent(StatesGroup):
    waiting_file = State()

class BulkUpload(StatesGroup):
    uploading = State()

class AdminGiveDiamonds(StatesGroup):
    waiting_user = State()
    waiting_amount = State()

class AdminMassGiveDiamonds(StatesGroup):
    waiting_amount = State()

class AdminBroadcast(StatesGroup):
    waiting_text = State()

class AdminBan(StatesGroup):
    waiting_user_id = State()

class AdminCreatePromo(StatesGroup):
    waiting_code = State()
    waiting_diamonds = State()
    waiting_max_uses = State()

class AdminViewUser(StatesGroup):
    waiting_user_id = State()

class AdminResetDiamonds(StatesGroup):
    waiting_user_id = State()

class SupportState(StatesGroup):
    waiting_message = State()

class AdminTicketReply(StatesGroup):
    waiting_reply = State()
    ticket_id = State()

class RedeemPromo(StatesGroup):
    waiting_code = State()

class AdminAddTask(StatesGroup):
    waiting_data = State()

class AdminCreatePack(StatesGroup):
    waiting_name = State()
    waiting_desc = State()
    waiting_price = State()

class AdminEditPack(StatesGroup):
    waiting_value = State()

class AdminAddPackContent(StatesGroup):
    waiting_file = State()

class SupportWriteChannel(StatesGroup):
    waiting_text = State()

class PackView(StatesGroup):
    pack_id = State()
    offset = State()

class AdminSetSupport(StatesGroup):
    waiting_user = State()

class AdminTicketCompensation(StatesGroup):
    waiting_amount = State()
    ticket_id = State()
    user_id = State()

# ==================== МЕНЮ (КРАСИВЕЕ + БОЛЬШЕ СТОЛБЦОВ) ====================
async def main_menu(user_id: int):
    info = await get_user_info(user_id)
    status = await get_user_status(user_id)
    keyboard = [
        [InlineKeyboardButton(text="📸 Фото (1💎)", callback_data="watch_photo"),
         InlineKeyboardButton(text="🎥 Видео (2💎)", callback_data="watch_video"),
         InlineKeyboardButton(text="🎁 +10 Бонус", callback_data="daily_bonus")],
        [InlineKeyboardButton(text="📦 Пакеты", callback_data="packs_browse"),
         InlineKeyboardButton(text="🎒 Мои паки", callback_data="my_packs"),
         InlineKeyboardButton(text="📋 Задания", callback_data="tasks")],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="profile"),
         InlineKeyboardButton(text="🛒 Магазин", callback_data="shop"),
         InlineKeyboardButton(text="🎟 Промокод", callback_data="redeem_promo")],
        [InlineKeyboardButton(text="🛠 Поддержка", callback_data="support"),
         InlineKeyboardButton(text="🎟 Мои тикеты", callback_data="my_tickets"),
         InlineKeyboardButton(text="👥 Рефералка", callback_data="my_referrals")]
    ]
    if status == "owner":
        keyboard.append([InlineKeyboardButton(text="🔧 ПАНЕЛЬ ВЛАДЕЛЬЦА", callback_data="owner_menu")])
    elif status == "support":
        keyboard.append([InlineKeyboardButton(text="🛠 ПАНЕЛЬ ПОДДЕРЖКИ", callback_data="support_menu")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def owner_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📦 Управление паками", callback_data="admin_packs"),
         InlineKeyboardButton(text="📤 Загрузить контент", callback_data="admin_add_content")],
        [InlineKeyboardButton(text="📤 МАССОВАЯ ЗАГРУЗКА", callback_data="bulk_upload_start"),
         InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="🚫 Бан/Разбан", callback_data="admin_ban"),
         InlineKeyboardButton(text="🎟 Тикеты", callback_data="admin_tickets")],
        [InlineKeyboardButton(text="💎 Выдать алмазики", callback_data="admin_give_diamonds"),
         InlineKeyboardButton(text="💎 Массово алмазики", callback_data="admin_mass_give")],
        [InlineKeyboardButton(text="👥 Все пользователи", callback_data="admin_all_users"),
         InlineKeyboardButton(text="🎟 Промокод", callback_data="admin_create_promo")],
        [InlineKeyboardButton(text="📜 Логи", callback_data="admin_logs"),
         InlineKeyboardButton(text="🛠 Выдать поддержку", callback_data="admin_set_support")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")]
    ])

def support_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎟 Тикеты", callback_data="support_tickets"),
         InlineKeyboardButton(text="✉️ Написать в канал", callback_data="support_write_channel")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="support_stats"),
         InlineKeyboardButton(text="📜 Логи", callback_data="admin_logs")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")]
    ])

# ==================== ХЕНДЛЕРЫ ====================
@dp.message(CommandStart())
async def start(message: Message):
    user_id = message.from_user.id
    args = message.text.split()
    referrer_id = None
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            referrer_id = int(args[1][4:])
        except ValueError:
            logger.warning(f"Invalid referral ID in start args: {args[1]}")
    await get_or_create_user(user_id, message.from_user.username, referrer_id)
    await update_last_active(user_id)
    if await check_banned(user_id):
        await message.answer("🚫 Ты забанен.")
        return
    if not await is_subscribed(user_id):
        text = f"🔒 <b>Подпишись на канал</b>\n\n{REQUIRED_CHANNEL_LINK}"
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Проверить подписку", callback_data="check_subscription")]])
        await message.answer(text, reply_markup=kb)
        return
    await give_referral_bonus(user_id)
    await message.answer("🎮 <b>Video Games Bot</b>", reply_markup=await main_menu(user_id))

@dp.callback_query(F.data == "check_subscription")
async def check_subscription(callback: CallbackQuery):
    if await is_subscribed(callback.from_user.id):
        await give_referral_bonus(callback.from_user.id)
        await callback.message.edit_text("✅ Спасибо за подписку!", reply_markup=await main_menu(callback.from_user.id))
    else:
        await callback.answer("❌ Ты ещё не подписан!", show_alert=True)

@dp.callback_query(F.data == "profile")
async def profile(callback: CallbackQuery):
    user_id = callback.from_user.id
    info = await get_user_info(user_id)
    status_map = {"owner": "👑 Владелец", "support": "🛠 Поддержка", "user": "👤 Пользователь"}
    status = status_map.get(info.get("status", "user"), "👤 Пользователь")
    if user_id == OWNER_ID:
        status = "👑 Владелец"
    ref_count = 0
    async with aiosqlite.connect(DB_NAME) as db:
        ref_count = (await (await db.execute("SELECT COUNT(*) FROM users WHERE referrer_id = ?", (user_id,))).fetchone())[0]
    internal = info.get("internal_id") or "—"
    text = (f"👤 <b>Профиль</b>\n\n"
            f"🆔 Внутренний ID: <code>{internal}</code>\n"
            f"💎 Алмазики: <b>{info['diamonds']}</b>\n"
            f"📌 Статус: <b>{status}</b>\n"
            f"👥 Рефералов: <b>{ref_count}</b>")
    await callback.message.edit_text(text, reply_markup=await main_menu(user_id))

@dp.callback_query(F.data == "daily_bonus")
async def daily_bonus(callback: CallbackQuery):
    user_id = callback.from_user.id
    if await check_banned(user_id):
        await callback.answer("🚫 Забанен", show_alert=True)
        return
    today = datetime.now().strftime("%Y-%m-%d")
    async with aiosqlite.connect(DB_NAME) as db:
        last = (await (await db.execute("SELECT last_bonus FROM users WHERE user_id = ?", (user_id,))).fetchone())[0]
        if last == today:
            await callback.answer("❌ Бонус уже брал сегодня!", show_alert=True)
            return
        await db.execute("UPDATE users SET diamonds = diamonds + 10, last_bonus = ? WHERE user_id = ?", (today, user_id))
        await db.commit()
        await log_action(user_id, "daily_bonus", details="+10 💎", category="diamonds")
    await callback.answer("🎁 +10 💎!", show_alert=True)
    await profile(callback)

# ==================== ПРОСМОТР КОНТЕНТА ====================
@dp.callback_query(F.data == "watch_photo")
async def watch_photo(callback: CallbackQuery):
    user_id = callback.from_user.id
    if await check_banned(user_id):
        await callback.answer("🚫 Забанен", show_alert=True)
        return
    info = await get_user_info(user_id)
    if info["diamonds"] < 1:
        await callback.message.edit_text("❌ Нужно 1 💎", reply_markup=await main_menu(user_id))
        return
    async with aiosqlite.connect(DB_NAME) as db:
        content = await (await db.execute("SELECT file_id FROM content WHERE content_type = 'photo' ORDER BY RANDOM() LIMIT 1")).fetchone()
        if not content:
            await callback.answer("❌ Фото нет", show_alert=True)
            return
        try:
            await bot.send_photo(user_id, content[0], caption="📸 Фото!")
            await db.execute("UPDATE users SET diamonds = diamonds - 1 WHERE user_id = ?", (user_id,))
            await db.commit()
            await update_last_active(user_id)
            await bot.send_message(user_id, f"💎 Остаток: {info['diamonds']-1}", reply_markup=await main_menu(user_id))
        except Exception as e:
            logger.error(f"Send photo error: {e}")
            await callback.answer("❌ Ошибка отправки", show_alert=True)

@dp.callback_query(F.data == "watch_video")
async def watch_video(callback: CallbackQuery):
    user_id = callback.from_user.id
    if await check_banned(user_id):
        await callback.answer("🚫 Забанен", show_alert=True)
        return
    info = await get_user_info(user_id)
    if info["diamonds"] < 2:
        await callback.message.edit_text("❌ Нужно 2 💎", reply_markup=await main_menu(user_id))
        return
    async with aiosqlite.connect(DB_NAME) as db:
        content = await (await db.execute("SELECT file_id FROM content WHERE content_type = 'video' ORDER BY RANDOM() LIMIT 1")).fetchone()
        if not content:
            await callback.answer("❌ Видео нет", show_alert=True)
            return
        try:
            await bot.send_video(user_id, content[0], caption="🎥 Видео!")
            await db.execute("UPDATE users SET diamonds = diamonds - 2 WHERE user_id = ?", (user_id,))
            await db.commit()
            await update_last_active(user_id)
            await bot.send_message(user_id, f"💎 Остаток: {info['diamonds']-2}", reply_markup=await main_menu(user_id))
        except Exception as e:
            logger.error(f"Send video error: {e}")
            await callback.answer("❌ Ошибка отправки", show_alert=True)

# ==================== ЗАДАНИЯ ====================
@dp.callback_query(F.data == "tasks")
async def tasks(callback: CallbackQuery):
    async with aiosqlite.connect(DB_NAME) as db:
        tasks_list = await (await db.execute("SELECT channel_username, reward FROM tasks WHERE is_active = 1")).fetchall()
    text = "📋 <b>Задания</b>\n" + "\n".join([f"• {t[0]} → +{t[1]} 💎" for t in tasks_list]) if tasks_list else "Заданий нет"
    await callback.message.edit_text(text, reply_markup=await main_menu(callback.from_user.id))

# ==================== МАГАЗИН ====================
@dp.callback_query(F.data == "shop")
async def shop(callback: CallbackQuery):
    await callback.message.edit_text(
        "🛒 <b>Магазин алмазиков</b>\n\nНапиши в поддержку — обсудим условия и цены.",
        reply_markup=await main_menu(callback.from_user.id)
    )
    await callback.answer()

# ==================== ПРОМОКОДЫ ====================
@dp.callback_query(F.data == "redeem_promo")
async def redeem_promo_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(RedeemPromo.waiting_code)
    await callback.message.edit_text("🎟 Введи промокод:", reply_markup=cancel_keyboard())

@dp.message(RedeemPromo.waiting_code)
async def redeem_promo(message: Message, state: FSMContext):
    code = message.text.strip().upper()
    user_id = message.from_user.id
    async with aiosqlite.connect(DB_NAME) as db:
        promo = await (await db.execute("SELECT id, diamonds, max_uses, current_uses FROM promo_codes WHERE code = ?", (code,))).fetchone()
        if not promo or promo[3] >= promo[2]:
            await message.answer("❌ Промокод недействителен!")
            await state.clear()
            return
        await db.execute("UPDATE promo_codes SET current_uses = current_uses + 1 WHERE id = ?", (promo[0],))
        await db.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (promo[1], user_id))
        await db.commit()
        await log_action(user_id, "redeem_promo", details=f"Код: {code} +{promo[1]}💎", category="promo")
    await message.answer(f"✅ +{promo[1]} 💎 активировано!")
    await state.clear()
    await message.answer("🎮 Меню:", reply_markup=await main_menu(user_id))

# ==================== ПОДДЕРЖКА ====================
@dp.callback_query(F.data == "support")
async def support(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SupportState.waiting_message)
    await callback.message.edit_text("🛠 Напиши сообщение в поддержку:", reply_markup=cancel_keyboard())

@dp.message(SupportState.waiting_message)
async def support_save(message: Message, state: FSMContext):
    user_id = message.from_user.id
    async with aiosqlite.connect(DB_NAME) as db:
        open_ticket = await (await db.execute(
            "SELECT id, ticket_code FROM support_tickets WHERE user_id = ? AND status = 'open' LIMIT 1", (user_id,)
        )).fetchone()
        if open_ticket:
            ticket_id = open_ticket[0]
            ticket_code = open_ticket[1] or str(ticket_id)
            await db.execute("INSERT INTO support_messages (ticket_id, user_id, message) VALUES (?, ?, ?)", (ticket_id, user_id, message.text))
            action = "добавлено в существующий"
        else:
            while True:
                ticket_code = str(random.randint(100, 999))
                exists = await (await db.execute("SELECT 1 FROM support_tickets WHERE ticket_code = ?", (ticket_code,))).fetchone()
                if not exists:
                    break
            cursor = await db.execute("INSERT INTO support_tickets (user_id, ticket_code) VALUES (?, ?) RETURNING id", (user_id, ticket_code))
            ticket_id = (await cursor.fetchone())[0]
            await db.execute("INSERT INTO support_messages (ticket_id, user_id, message) VALUES (?, ?, ?)", (ticket_id, user_id, message.text))
            action = "создан новый"
        await db.commit()
    await message.answer(f"✅ Сообщение {action} в тикет #{ticket_code}!")
    await state.clear()
    await message.answer("🎮 Меню:", reply_markup=await main_menu(user_id))

@dp.callback_query(F.data == "my_tickets")
async def my_tickets(callback: CallbackQuery):
    user_id = callback.from_user.id
    async with aiosqlite.connect(DB_NAME) as db:
        tickets = await (await db.execute(
            "SELECT id, ticket_code, status FROM support_tickets WHERE user_id = ? ORDER BY id DESC LIMIT 10", (user_id,)
        )).fetchall()
    if not tickets:
        await callback.message.edit_text("🎟 У тебя нет тикетов.", reply_markup=await main_menu(user_id))
        return
    text = "🎟 <b>Твои тикеты</b>\n\n"
    kb_list = []
    for t in tickets:
        emoji = "🟢" if t[2] == "open" else "🔴"
        display_code = t[1] or str(t[0])
        text += f"{emoji} #{display_code} — {'Открыт' if t[2]=='open' else 'Закрыт'}\n"
        if t[2] == "open":
            kb_list.append([InlineKeyboardButton(text=f"🔒 Закрыть #{display_code}", callback_data=f"close_my_ticket_{t[0]}")])
    kb_list.append([InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_list))

@dp.callback_query(F.data.startswith("close_my_ticket_"))
async def close_my_ticket(callback: CallbackQuery):
    user_id = callback.from_user.id
    ticket_id = int(callback.data.split("_")[3])
    async with aiosqlite.connect(DB_NAME) as db:
        owner = await (await db.execute("SELECT user_id FROM support_tickets WHERE id = ?", (ticket_id,))).fetchone()
        if not owner or owner[0] != user_id:
            await callback.answer("❌ Это не твой тикет!", show_alert=True)
            return
        await db.execute("UPDATE support_tickets SET status = 'closed' WHERE id = ?", (ticket_id,))
        await db.commit()
    await callback.answer("✅ Закрыто")
    await my_tickets(callback)

@dp.callback_query(F.data == "my_referrals")
async def my_referrals(callback: CallbackQuery):
    user_id = callback.from_user.id
    ref_link = f"https://t.me/{(await bot.get_me()).username}?start=ref_{user_id}"
    async with aiosqlite.connect(DB_NAME) as db:
        ref_count = (await (await db.execute("SELECT COUNT(*) FROM users WHERE referrer_id = ?", (user_id,))).fetchone())[0]
    text = (f"👥 <b>Реферальная программа</b>\n\n"
            f"Приглашай друзей и получай <b>+{REFERRAL_BONUS} 💎</b>!\n\n"
            f"🔗 Твоя ссылка:\n<code>{ref_link}</code>\n"
            f"👥 Приглашено: <b>{ref_count}</b>\n\n"
            f"⚠️ Бонус начисляется только через {REFERRAL_MIN_AGE_HOURS} часов после регистрации друга.")
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")]]))

# ==================== МАССОВАЯ ЗАГРУЗКА ====================
@dp.callback_query(F.data == "bulk_upload_start")
async def bulk_upload_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    await state.set_state(BulkUpload.uploading)
    msg = await callback.message.edit_text(
        "📤 <b>МАССОВАЯ ЗАГРУЗКА АКТИВИРОВАНА</b>\n\nКидай фото и видео подряд.\nЧтобы завершить — /start",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Завершить", callback_data="bulk_upload_finish")]])
    )
    await state.update_data(counter_msg_id=msg.message_id, count=0)

@dp.message(BulkUpload.uploading, F.photo | F.video)
async def bulk_save_content(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    content_type = "photo" if message.photo else "video"
    file_id = message.photo[-1].file_id if message.photo else message.video.file_id
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT INTO content (file_id, content_type, added_by) VALUES (?, ?, ?)", (file_id, content_type, message.from_user.id))
        await db.commit()
    data = await state.get_data()
    new_count = data.get("count", 0) + 1
    await state.update_data(count=new_count)
    try:
        await bot.edit_message_text(
            chat_id=message.chat.id,
            message_id=data["counter_msg_id"],
            text=f"📤 Сохранено: <b>{new_count}</b> файлов",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Завершить", callback_data="bulk_upload_finish")]])
        )
    except Exception as e:
        logger.debug(f"Could not update bulk upload counter message: {e}")

@dp.callback_query(F.data == "bulk_upload_finish")
async def bulk_upload_finish(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    count = data.get("count", 0)
    await state.clear()
    await callback.message.edit_text(f"✅ Загрузка завершена! Сохранено: <b>{count}</b> файлов.", reply_markup=owner_menu())

# ==================== ВЛАДЕЛЕЦ ПАНЕЛЬ ====================
@dp.callback_query(F.data == "owner_menu")
async def owner_menu_handler(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    await callback.message.edit_text("🔧 <b>ПАНЕЛЬ ВЛАДЕЛЬЦА</b>", reply_markup=owner_menu())

@dp.callback_query(F.data == "admin_add_content")
async def admin_add_content(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminAddContent.waiting_file)
    await callback.message.edit_text("📤 Кидай фото или видео:", reply_markup=cancel_keyboard())

@dp.message(AdminAddContent.waiting_file, F.photo | F.video)
async def save_content(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    content_type = "photo" if message.photo else "video"
    file_id = message.photo[-1].file_id if message.photo else message.video.file_id
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT INTO content (file_id, content_type, added_by) VALUES (?, ?, ?)", (file_id, content_type, message.from_user.id))
        await db.commit()
    await message.answer(f"✅ {content_type.capitalize()} сохранено!", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="owner_menu")]]))
    await state.clear()

# ==================== ТИКЕТЫ (УЛУЧШЕННОЕ УПРАВЛЕНИЕ + КОМПЕНСАЦИЯ) ====================
TICKETS_PER_PAGE = 8

async def show_tickets_page(message, page: int = 0, is_support: bool = False):
    offset = page * TICKETS_PER_PAGE
    async with aiosqlite.connect(DB_NAME) as db:
        tickets = await (await db.execute(
            "SELECT id, user_id FROM support_tickets WHERE status='open' ORDER BY id DESC LIMIT ? OFFSET ?",
            (TICKETS_PER_PAGE, offset)
        )).fetchall()
        total = (await (await db.execute("SELECT COUNT(*) FROM support_tickets WHERE status='open'")).fetchone())[0]
    total_pages = max(1, (total + TICKETS_PER_PAGE - 1) // TICKETS_PER_PAGE)
    back_cb = "support_menu" if is_support else "owner_menu"
    if not tickets:
        text = "🎟 Нет активных тикетов"
        kb = support_menu() if is_support else owner_menu()
    else:
        text = f"🎟 <b>Активные тикеты</b> (стр. {page+1}/{total_pages})\n\nНажми чтобы ответить."
        kb_list = []
        for t in tickets:
            kb_list.append([InlineKeyboardButton(text=f"📖 #{t[0]} | Пользователь {t[1]}", callback_data=f"view_ticket_{t[0]}")])
        nav = []
        flag = 1 if is_support else 0
        if page > 0:
            nav.append(InlineKeyboardButton(text="◀️", callback_data=f"tickets_page_{page-1}_{flag}"))
        nav.append(InlineKeyboardButton(text=f"{page+1}/{total_pages}", callback_data="noop"))
        if page < total_pages-1:
            nav.append(InlineKeyboardButton(text="▶️", callback_data=f"tickets_page_{page+1}_{flag}"))
        if nav:
            kb_list.append(nav)
        kb_list.append([InlineKeyboardButton(text="◀️ Назад", callback_data=back_cb)])
        kb = InlineKeyboardMarkup(inline_keyboard=kb_list)
    await message.edit_text(text, reply_markup=kb)

@dp.callback_query(F.data == "admin_tickets")
async def admin_tickets(callback: CallbackQuery):
    if not await is_staff(callback.from_user.id):
        return
    await show_tickets_page(callback.message, 0, is_support=False)

@dp.callback_query(F.data == "support_tickets")
async def support_tickets(callback: CallbackQuery):
    if not await is_staff(callback.from_user.id):
        return
    await show_tickets_page(callback.message, 0, is_support=True)

@dp.callback_query(F.data.startswith("tickets_page_"))
async def tickets_page(callback: CallbackQuery):
    if not await is_staff(callback.from_user.id):
        return
    parts = callback.data.split("_")
    page = int(parts[2])
    is_support = bool(int(parts[3])) if len(parts) > 3 else False
    await show_tickets_page(callback.message, page, is_support=is_support)

@dp.callback_query(F.data.startswith("view_ticket_"))
async def view_ticket(callback: CallbackQuery):
    if not await is_staff(callback.from_user.id):
        return
    ticket_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        messages = await (await db.execute(
            "SELECT user_id, message, is_admin FROM support_messages WHERE ticket_id = ? ORDER BY id ASC LIMIT 30",
            (ticket_id,)
        )).fetchall()
        user_id = (await (await db.execute("SELECT user_id FROM support_tickets WHERE id = ?", (ticket_id,))).fetchone())[0]
        ticket_code_row = await (await db.execute("SELECT ticket_code FROM support_tickets WHERE id = ?", (ticket_id,))).fetchone()
        ticket_code = ticket_code_row[0] if ticket_code_row else str(ticket_id)
    user_info = await get_user_info(user_id)
    diamonds = user_info["diamonds"]
    status = user_info.get("status", "user")
    banned = "Да" if user_info["is_banned"] else "Нет"
    internal = user_info.get("internal_id", "—")
    text = (f"🎟 <b>Тикет #{ticket_code}</b> (Пользователь {user_id})\n"
            f"💎 Алмазики: {diamonds} | 📌 Статус: {status} | 🚫 Забанен: {banned}\n"
            f"🆔 Internal ID: {internal}\n\n")
    for msg in messages:
        prefix = "👤 Пользователь:" if msg[2] == 0 else "🛠 Агент поддержки:"
        msg_text = msg[1][:120] + "..." if len(msg[1]) > 120 else msg[1]
        text += f"{prefix} {msg_text}\n\n"
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✍️ Ответить", callback_data=f"reply_ticket_{ticket_id}")],
        [InlineKeyboardButton(text="🔒 Закрыть тикет", callback_data=f"close_ticket_{ticket_id}")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_tickets" if callback.from_user.id == OWNER_ID else "support_tickets")]
    ]))

# ==================== ЗАКРЫТИЕ ТИКЕТА С КОМПЕНСАЦИЕЙ ====================
@dp.callback_query(F.data.startswith("close_ticket_"))
async def close_ticket_start(callback: CallbackQuery):
    if not await is_staff(callback.from_user.id):
        return
    ticket_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        user_id = (await (await db.execute("SELECT user_id FROM support_tickets WHERE id=?", (ticket_id,))).fetchone())[0]
        ticket_code_row = await (await db.execute("SELECT ticket_code FROM support_tickets WHERE id=?", (ticket_id,))).fetchone()
        ticket_code = ticket_code_row[0] if ticket_code_row else str(ticket_id)
    await callback.message.edit_text(
        f"🎟 <b>Закрыть тикет #{ticket_code}?</b>\n\nВыдать компенсацию пользователю?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, выдать 💎", callback_data=f"compensate_yes_{ticket_id}_{user_id}")],
            [InlineKeyboardButton(text="❌ Нет, просто закрыть", callback_data=f"compensate_no_{ticket_id}")],
            [InlineKeyboardButton(text="◀️ Отмена", callback_data=f"view_ticket_{ticket_id}")]
        ])
    )

@dp.callback_query(F.data.startswith("compensate_no_"))
async def compensate_no(callback: CallbackQuery):
    if not await is_staff(callback.from_user.id):
        return
    ticket_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        user_id = (await (await db.execute("SELECT user_id FROM support_tickets WHERE id=?", (ticket_id,))).fetchone())[0]
        await db.execute("UPDATE support_tickets SET status='closed' WHERE id=?", (ticket_id,))
        await db.commit()
    try:
        await bot.send_message(user_id, f"🔒 Тикет #{ticket_id} закрыт.")
    except Exception as e:
        logger.warning(f"Failed to notify user {user_id} about ticket closure: {e}")
    await callback.answer("✅ Тикет закрыт")
    await show_tickets_page(callback.message, 0, is_support=callback.from_user.id != OWNER_ID)

@dp.callback_query(F.data.startswith("compensate_yes_"))
async def compensate_yes(callback: CallbackQuery, state: FSMContext):
    if not await is_staff(callback.from_user.id):
        return
    parts = callback.data.split("_")
    ticket_id = int(parts[2])
    user_id = int(parts[3])
    await state.set_state(AdminTicketCompensation.waiting_amount)
    await state.update_data(ticket_id=ticket_id, user_id=user_id)
    await callback.message.edit_text(f"💎 Сколько алмазиков выдать в качестве компенсации по тикету #{ticket_id}?", reply_markup=cancel_keyboard())

@dp.message(AdminTicketCompensation.waiting_amount)
async def give_compensation(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    try:
        amount = int(message.text)
        data = await state.get_data()
        ticket_id = data["ticket_id"]
        target = data["user_id"]
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (amount, target))
            await db.execute("UPDATE support_tickets SET status='closed' WHERE id=?", (ticket_id,))
            await db.commit()
        await message.answer(f"✅ +{amount} 💎 компенсация выдана пользователю {target} по тикету #{ticket_id}")
        try:
            await bot.send_message(target, f"🎁 <b>Официальная компенсация по тикету #{ticket_id}</b>\n\n+{amount} 💎\n\nСпасибо за обращение! 🛠 Агент поддержки")
        except Exception as e:
            logger.warning(f"Failed to notify user {target} about compensation: {e}")
        await log_action(message.from_user.id, "ticket_compensation", target_id=target, details=f"Тикет #{ticket_id} +{amount}💎", category="ticket")
    except ValueError:
        await message.answer("❌ Введи число!")
    except Exception as e:
        logger.error(f"Compensation error: {e}")
        await message.answer("❌ Ошибка при выдаче компенсации")
    await state.clear()
    if message.from_user.id == OWNER_ID:
        await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())
    else:
        await message.answer("🛠 Панель поддержки:", reply_markup=support_menu())

@dp.callback_query(F.data.startswith("reply_ticket_"))
async def reply_ticket_start(callback: CallbackQuery, state: FSMContext):
    if not await is_staff(callback.from_user.id):
        return
    ticket_id = int(callback.data.split("_")[2])
    await state.set_state(AdminTicketReply.waiting_reply)
    await state.update_data(ticket_id=ticket_id)
    await callback.message.edit_text(f"✍️ Напиши ответ на тикет #{ticket_id}:", reply_markup=cancel_keyboard())

@dp.message(AdminTicketReply.waiting_reply)
async def reply_ticket_send(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    data = await state.get_data()
    ticket_id = data["ticket_id"]
    role = "🛠 Агент поддержки"
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT INTO support_messages (ticket_id, user_id, message, is_admin) VALUES (?, ?, ?, 1)", (ticket_id, message.from_user.id, message.text))
        user_id = (await (await db.execute("SELECT user_id FROM support_tickets WHERE id=?", (ticket_id,))).fetchone())[0]
        await db.commit()
    try:
        await bot.send_message(user_id, f"📩 <b>Ответ от {role}:</b>\n\n{message.text}")
    except Exception as e:
        logger.warning(f"Failed to deliver ticket reply to user {user_id}: {e}")
    await message.answer("✅ Ответ отправлен!")
    await log_action(message.from_user.id, "ticket_reply", target_id=user_id, details=f"Тикет #{ticket_id}", category="ticket")
    await state.clear()
    if message.from_user.id == OWNER_ID:
        await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())
    else:
        await message.answer("🛠 Панель поддержки:", reply_markup=support_menu())

# ==================== ВЫДАЧА АЛМАЗИКОВ ====================
@dp.callback_query(F.data == "admin_give_diamonds")
async def admin_give_diamonds(callback: CallbackQuery, state: FSMContext):
    if not await is_staff(callback.from_user.id):
        return
    await state.set_state(AdminGiveDiamonds.waiting_user)
    await callback.message.edit_text("💎 Введи ID пользователя:", reply_markup=cancel_keyboard())

@dp.message(AdminGiveDiamonds.waiting_user)
async def give_diamonds_user(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    try:
        await state.update_data(user_id=int(message.text))
        await state.set_state(AdminGiveDiamonds.waiting_amount)
        await message.answer("Сколько алмазиков?", reply_markup=cancel_keyboard())
    except ValueError:
        await message.answer("❌ Неверный ID — введи числовое значение")

@dp.message(AdminGiveDiamonds.waiting_amount)
async def give_diamonds_amount(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    try:
        amount = int(message.text)
        data = await state.get_data()
        target = data["user_id"]
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (amount, target))
            await db.commit()
        await message.answer(f"✅ +{amount} 💎 пользователю {target}")
        try:
            await bot.send_message(target, f"🎉 +{amount} 💎!")
        except Exception as e:
            logger.warning(f"Failed to notify user {target} about diamond gift: {e}")
        await log_action(message.from_user.id, "give_diamonds", target_id=target, details=f"+{amount}", category="diamonds")
    except ValueError:
        await message.answer("❌ Введи число!")
    except Exception as e:
        logger.error(f"Give diamonds error: {e}")
        await message.answer("❌ Ошибка при выдаче алмазиков")
    await state.clear()
    if message.from_user.id == OWNER_ID:
        await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())
    else:
        await message.answer("🛠 Панель поддержки:", reply_markup=support_menu())

@dp.callback_query(F.data == "admin_mass_give")
async def admin_mass_give_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminMassGiveDiamonds.waiting_amount)
    await callback.message.edit_text("💎 Введи количество для всех:", reply_markup=cancel_keyboard())

@dp.message(AdminMassGiveDiamonds.waiting_amount)
async def admin_mass_give(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    try:
        amount = int(message.text)
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("UPDATE users SET diamonds = diamonds + ? WHERE is_banned=0", (amount,))
            await db.commit()
        await message.answer(f"✅ +{amount} 💎 выдано всем!")
        await log_action(message.from_user.id, "mass_give", details=f"+{amount}", category="diamonds")
    except ValueError:
        await message.answer("❌ Введи число!")
    except Exception as e:
        logger.error(f"Mass give diamonds error: {e}")
        await message.answer("❌ Ошибка при массовой выдаче")
    await state.clear()
    await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())

# ==================== БАН ====================
@dp.callback_query(F.data == "admin_ban")
async def admin_ban(callback: CallbackQuery, state: FSMContext):
    if not await is_staff(callback.from_user.id):
        return
    await state.set_state(AdminBan.waiting_user_id)
    await callback.message.edit_text("🚫 Введи ID пользователя:", reply_markup=cancel_keyboard())

@dp.message(AdminBan.waiting_user_id)
async def do_ban(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    try:
        uid = int(message.text)
        async with aiosqlite.connect(DB_NAME) as db:
            row = await (await db.execute("SELECT is_banned FROM users WHERE user_id=?", (uid,))).fetchone()
            if row:
                new = 0 if row[0] == 1 else 1
                await db.execute("UPDATE users SET is_banned=? WHERE user_id=?", (new, uid))
                await db.commit()
                await message.answer(f"✅ {uid} {'разбанен' if new==0 else 'забанен'}")
                try:
                    if new == 1:
                        await bot.ban_chat_member(REQUIRED_CHANNEL, uid)
                    else:
                        await bot.unban_chat_member(REQUIRED_CHANNEL, uid)
                except Exception as e:
                    logger.warning(f"Failed to ban/unban user {uid} in channel: {e}")
                await log_action(message.from_user.id, "ban_user", target_id=uid, details=f"Статус: {'забанен' if new==1 else 'разбанен'}", category="user")
    except ValueError:
        await message.answer("❌ Неверный ID — введи числовое значение")
    except Exception as e:
        logger.error(f"Ban/unban error: {e}")
        await message.answer("❌ Ошибка при бане/разбане")
    await state.clear()
    if message.from_user.id == OWNER_ID:
        await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())
    else:
        await message.answer("🛠 Панель поддержки:", reply_markup=support_menu())

# ==================== РАССЫЛКА (АНОНИМНАЯ) ====================
@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminBroadcast.waiting_text)
    await callback.message.edit_text("📢 Текст рассылки всем пользователям:", reply_markup=cancel_keyboard())

@dp.message(AdminBroadcast.waiting_text)
async def do_broadcast(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    async with aiosqlite.connect(DB_NAME) as db:
        users = await (await db.execute("SELECT user_id FROM users WHERE is_banned=0")).fetchall()
    count = 0
    for (uid,) in users:
        try:
            await bot.send_message(uid, f"📢 <b>Сообщение от агента поддержки:</b>\n\n{message.text}")
            count += 1
            await asyncio.sleep(0.03)
        except Exception as e:
            logger.debug(f"Broadcast to {uid} failed: {e}")
    await message.answer(f"✅ Разослано {count} пользователям")
    await log_action(message.from_user.id, "broadcast", details=f"Разослано {count}", category="broadcast")
    await state.clear()
    await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())

# ==================== ПРОМОКОДЫ (ВЛАДЕЛЕЦ) ====================
@dp.callback_query(F.data == "admin_create_promo")
async def admin_create_promo(callback: CallbackQuery, state: FSMContext):
    if not await is_staff(callback.from_user.id):
        return
    await state.set_state(AdminCreatePromo.waiting_code)
    await callback.message.edit_text("🎟 Код промокода:", reply_markup=cancel_keyboard())

@dp.message(AdminCreatePromo.waiting_code)
async def create_promo_code(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    await state.update_data(code=message.text.strip().upper())
    await state.set_state(AdminCreatePromo.waiting_diamonds)
    await message.answer("Сколько алмазиков даёт?", reply_markup=cancel_keyboard())

@dp.message(AdminCreatePromo.waiting_diamonds)
async def create_promo_diamonds(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    await state.update_data(diamonds=int(message.text))
    await state.set_state(AdminCreatePromo.waiting_max_uses)
    await message.answer("Максимум использований?", reply_markup=cancel_keyboard())

@dp.message(AdminCreatePromo.waiting_max_uses)
async def create_promo_max_uses(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    data = await state.get_data()
    try:
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT INTO promo_codes (code, diamonds, max_uses, created_by) VALUES (?, ?, ?, ?)", (data["code"], data["diamonds"], int(message.text), message.from_user.id))
            await db.commit()
        await message.answer(f"✅ Промокод {data['code']} создан!")
        await log_action(message.from_user.id, "create_promo", details=f"Код: {data['code']}", category="promo")
    except aiosqlite.IntegrityError:
        await message.answer("❌ Такой код уже существует!")
    await state.clear()
    await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())

# ==================== ВСЕ ПОЛЬЗОВАТЕЛИ ====================
@dp.callback_query(F.data == "admin_all_users")
async def admin_all_users(callback: CallbackQuery, page: int = 0):
    if callback.from_user.id != OWNER_ID:
        return
    USERS_PER_PAGE = 30
    offset = page * USERS_PER_PAGE
    async with aiosqlite.connect(DB_NAME) as db:
        users = await (await db.execute(
            "SELECT user_id, diamonds, is_banned, status, internal_id FROM users ORDER BY user_id DESC LIMIT ? OFFSET ?",
            (USERS_PER_PAGE, offset)
        )).fetchall()
        total = (await (await db.execute("SELECT COUNT(*) FROM users")).fetchone())[0]
    total_pages = max(1, (total + USERS_PER_PAGE - 1) // USERS_PER_PAGE)
    if not users:
        text = "👥 Нет пользователей"
        kb = owner_menu()
    else:
        text = f"👥 <b>Все пользователи</b> (стр. {page+1}/{total_pages})\n\n"
        for u in users:
            status_emoji = "🚫" if u[2] else ("👑" if u[3] == "owner" else ("🛠" if u[3] == "support" else "👤"))
            internal = u[4] or "—"
            text += f"{status_emoji} {u[0]} | {internal} | 💎 {u[1]}\n"
        kb_list = []
        for u in users:
            kb_list.append([InlineKeyboardButton(text=f"👤 {u[0]} ({u[4] or '—'})", callback_data=f"view_user_{u[0]}")])
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="◀️", callback_data=f"all_users_page_{page-1}"))
        nav.append(InlineKeyboardButton(text=f"{page+1}/{total_pages}", callback_data="noop"))
        if page < total_pages-1:
            nav.append(InlineKeyboardButton(text="▶️", callback_data=f"all_users_page_{page+1}"))
        if nav:
            kb_list.append(nav)
        kb_list.append([InlineKeyboardButton(text="◀️ Назад", callback_data="owner_menu")])
        kb = InlineKeyboardMarkup(inline_keyboard=kb_list)
    await callback.message.edit_text(text, reply_markup=kb)

@dp.callback_query(F.data.startswith("all_users_page_"))
async def all_users_page(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    page = int(callback.data.split("_")[3])
    await admin_all_users(callback, page)

@dp.callback_query(F.data.startswith("view_user_"))
async def view_user_from_list(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    uid = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        row = await (await db.execute(
            "SELECT user_id, diamonds, is_banned, status, internal_id, created_at, referrer_id FROM users WHERE user_id = ?",
            (uid,)
        )).fetchone()
        if not row:
            await callback.answer("Пользователь не найден", show_alert=True)
            return
        ref_count = (await (await db.execute("SELECT COUNT(*) FROM users WHERE referrer_id = ?", (uid,))).fetchone())[0]
        status_text = {"owner": "👑 Владелец", "support": "🛠 Поддержка", "user": "👤 Пользователь"}.get(row[3], "👤 Пользователь")
        internal = row[4] or "—"
        text = (f"👤 <b>Пользователь {uid}</b>\n\n"
                f"🆔 Внутренний ID: <code>{internal}</code>\n"
                f"💎 Алмазики: <b>{row[1]}</b>\n"
                f"🚫 Забанен: {'Да' if row[2] else 'Нет'}\n"
                f"📌 Статус: {status_text}\n"
                f"👥 Рефералов: <b>{ref_count}</b>\n"
                f"📅 Зарегистрирован: {row[5][:10] if row[5] else '—'}")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💎 Выдать алмазики", callback_data=f"give_diamonds_{uid}"),
         InlineKeyboardButton(text="💎 Обнулить", callback_data=f"reset_diamonds_{uid}")],
        [InlineKeyboardButton(text="🚫 Забанить/Разбанить", callback_data=f"ban_user_{uid}")],
        [InlineKeyboardButton(text="◀️ Назад к списку", callback_data="admin_all_users")]
    ])
    await callback.message.edit_text(text, reply_markup=kb)

@dp.callback_query(F.data.startswith("reset_diamonds_"))
async def reset_diamonds_confirm(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    uid = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET diamonds = 0 WHERE user_id = ?", (uid,))
        await db.commit()
    await callback.answer("✅ Алмазики обнулены!", show_alert=True)
    await log_action(callback.from_user.id, "reset_diamonds", target_id=uid, details="Обнулено", category="diamonds")
    await admin_all_users(callback)

@dp.callback_query(F.data.startswith("give_diamonds_"))
async def give_diamonds_from_list(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    uid = int(callback.data.split("_")[2])
    await state.set_state(AdminGiveDiamonds.waiting_amount)
    await state.update_data(user_id=uid)
    await callback.message.edit_text(f"💎 Сколько алмазиков выдать пользователю {uid}?", reply_markup=cancel_keyboard())

@dp.callback_query(F.data.startswith("ban_user_"))
async def ban_user_from_list(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    uid = int(callback.data.split("_")[2])
    await do_ban_from_list(callback, uid)

async def do_ban_from_list(callback, uid):
    async with aiosqlite.connect(DB_NAME) as db:
        row = await (await db.execute("SELECT is_banned FROM users WHERE user_id=?", (uid,))).fetchone()
        if row:
            new = 0 if row[0] == 1 else 1
            await db.execute("UPDATE users SET is_banned=? WHERE user_id=?", (new, uid))
            await db.commit()
            await callback.answer(f"✅ {'Разбанен' if new==0 else 'Забанен'}", show_alert=True)
            await log_action(callback.from_user.id, "ban_user", target_id=uid, details=f"Статус: {'забанен' if new==1 else 'разбанен'}", category="user")
    await admin_all_users(callback)

# ==================== ЛОГИ (С КАТЕГОРИЯМИ + БОЛЬШЕ ЗАПИСЕЙ) ====================
@dp.callback_query(F.data == "admin_logs")
async def admin_logs(callback: CallbackQuery, page: int = 0):
    if not await is_staff(callback.from_user.id):
        return
    LOGS_PER_PAGE = 15  # больше логов на странице
    offset = page * LOGS_PER_PAGE
    async with aiosqlite.connect(DB_NAME) as db:
        logs = await (await db.execute(
            "SELECT timestamp, actor_id, action, target_id, details, category FROM admin_logs ORDER BY id DESC LIMIT ? OFFSET ?",
            (LOGS_PER_PAGE, offset)
        )).fetchall()
        total = (await (await db.execute("SELECT COUNT(*) FROM admin_logs")).fetchone())[0]
    total_pages = max(1, (total + LOGS_PER_PAGE - 1) // LOGS_PER_PAGE) if total > 0 else 1
    text = f"📜 <b>Логи</b> (стр. {page+1}/{total_pages}) — Категории: referral / diamonds / ticket / user / promo / broadcast / content / pack\n\n"
    if not logs:
        text += "Пока нет записей."
    else:
        for log in logs:
            ts = log[0][5:16] if log[0] else "—"
            cat = log[5] or "general"
            line = f"• [{cat}] {ts} | {log[1]} → {log[2][:18]}"
            if log[3]:
                line += f" →{log[3]}"
            if log[4]:
                line += f" | {log[4][:25]}"
            text += line + "\n"
    kb_list = []
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"logs_page_{page-1}"))
    nav.append(InlineKeyboardButton(text=f"{page+1}/{total_pages}", callback_data="noop"))
    if page < total_pages-1:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"logs_page_{page+1}"))
    if nav:
        kb_list.append(nav)
    kb_list.append([InlineKeyboardButton(text="◀️ Назад", callback_data="owner_menu" if callback.from_user.id == OWNER_ID else "support_menu")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_list))

@dp.callback_query(F.data.startswith("logs_page_"))
async def logs_page(callback: CallbackQuery):
    if not await is_staff(callback.from_user.id):
        return
    page = int(callback.data.split("_")[2])
    await admin_logs(callback, page)

# ==================== ПАКЕТЫ ====================
PACKS_PER_PAGE = 8
CONTENT_PER_PAGE = 12

async def show_packs_browse(message, page: int = 0):
    offset = page * PACKS_PER_PAGE
    async with aiosqlite.connect(DB_NAME) as db:
        packs = await (await db.execute(
            "SELECT id, name, description, price FROM packs WHERE is_active=1 ORDER BY id DESC LIMIT ? OFFSET ?",
            (PACKS_PER_PAGE, offset)
        )).fetchall()
        total = (await (await db.execute("SELECT COUNT(*) FROM packs WHERE is_active=1")).fetchone())[0]
    total_pages = max(1, (total + PACKS_PER_PAGE - 1) // PACKS_PER_PAGE)
    if not packs:
        await message.edit_text("📦 Пакетов пока нет.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")]]))
        return
    text = "📦 <b>Доступные пакеты контента</b>\n\n"
    kb_list = []
    for p in packs:
        desc = (p[2] or "")[:55] + "..." if p[2] and len(p[2]) > 55 else (p[2] or "Без описания")
        text += f"• <b>{p[1]}</b> — {p[3]} 💎\n  {desc}\n\n"
        kb_list.append([InlineKeyboardButton(text=f"🛒 Купить «{p[1]}» ({p[3]}💎)", callback_data=f"buy_pack_{p[0]}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"packs_page_{page-1}"))
    nav.append(InlineKeyboardButton(text=f"{page+1}/{total_pages}", callback_data="noop"))
    if page < total_pages-1:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"packs_page_{page+1}"))
    if nav:
        kb_list.append(nav)
    kb_list.append([InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")])
    await message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_list))

@dp.callback_query(F.data == "packs_browse")
async def packs_browse(callback: CallbackQuery):
    user_id = callback.from_user.id
    if await check_banned(user_id):
        await callback.answer("🚫 Забанен", show_alert=True)
        return
    await show_packs_browse(callback.message, 0)

@dp.callback_query(F.data.startswith("packs_page_"))
async def packs_page(callback: CallbackQuery):
    page = int(callback.data.split("_")[2])
    await show_packs_browse(callback.message, page)

@dp.callback_query(F.data.startswith("buy_pack_"))
async def buy_pack(callback: CallbackQuery):
    user_id = callback.from_user.id
    if await check_banned(user_id):
        await callback.answer("🚫 Забанен", show_alert=True)
        return
    pack_id = int(callback.data.split("_")[2])
    info = await get_user_info(user_id)
    async with aiosqlite.connect(DB_NAME) as db:
        pack = await (await db.execute("SELECT price, name FROM packs WHERE id=? AND is_active=1", (pack_id,))).fetchone()
        if not pack:
            await callback.answer("❌ Пак не найден или неактивен!", show_alert=True)
            return
        price = pack[0]
        if info["diamonds"] < price:
            await callback.answer(f"❌ Нужно минимум {price} 💎", show_alert=True)
            return
        owned = await (await db.execute("SELECT 1 FROM user_packs WHERE user_id=? AND pack_id=?", (user_id, pack_id))).fetchone()
        if owned:
            await callback.answer("✅ У тебя уже есть этот пак!", show_alert=True)
            return
        await db.execute("UPDATE users SET diamonds = diamonds - ? WHERE user_id = ?", (price, user_id))
        await db.execute("INSERT INTO user_packs (user_id, pack_id) VALUES (?, ?)", (user_id, pack_id))
        await db.commit()
        await log_action(user_id, "buy_pack", target_id=pack_id, details=f"Куплен пак #{pack_id} за {price}💎", category="pack")
    await callback.answer(f"✅ Пак «{pack[1]}» куплен за {price} 💎!", show_alert=True)
    await callback.message.edit_text("🎒 Перейди в «Мои паки» чтобы открыть контент.", reply_markup=await main_menu(user_id))

@dp.callback_query(F.data == "my_packs")
async def my_packs(callback: CallbackQuery):
    user_id = callback.from_user.id
    async with aiosqlite.connect(DB_NAME) as db:
        packs = await (await db.execute(
            """SELECT p.id, p.name, p.description, p.price, up.purchased_at 
               FROM user_packs up JOIN packs p ON up.pack_id = p.id 
               WHERE up.user_id = ? ORDER BY up.purchased_at DESC""", (user_id,)
        )).fetchall()
    if not packs:
        await callback.message.edit_text("🎒 У тебя пока нет купленных паков.\n\nКупи в разделе «Пакеты».", reply_markup=await main_menu(user_id))
        return
    text = "🎒 <b>Твои паки</b>\n\n"
    kb_list = []
    for p in packs:
        text += f"• <b>{p[1]}</b> (куплен {p[4][:10]})\n"
        kb_list.append([InlineKeyboardButton(text=f"📂 Открыть «{p[1]}»", callback_data=f"open_pack_{p[0]}")])
    kb_list.append([InlineKeyboardButton(text="◀️ Назад", callback_data="main_menu")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_list))

@dp.callback_query(F.data.startswith("open_pack_"))
async def open_pack(callback: CallbackQuery):
    user_id = callback.from_user.id
    pack_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        pack = await (await db.execute("SELECT name, description FROM packs WHERE id=?", (pack_id,))).fetchone()
        owns = await (await db.execute("SELECT 1 FROM user_packs WHERE user_id=? AND pack_id=?", (user_id, pack_id))).fetchone()
    if not owns or not pack:
        await callback.answer("❌ Нет доступа к этому паку", show_alert=True)
        return
    text = f"📦 <b>{pack[0]}</b>\n\n{pack[1] or 'Описание отсутствует.'}\n\nКонтент доступен бесплатно навсегда!"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎞 Посмотреть контент", callback_data=f"view_pack_content_{pack_id}_0")],
        [InlineKeyboardButton(text="◀️ Назад к моим пакам", callback_data="my_packs")]
    ])
    await callback.message.edit_text(text, reply_markup=kb)

@dp.callback_query(F.data.startswith("view_pack_content_"))
async def view_pack_content(callback: CallbackQuery):
    user_id = callback.from_user.id
    parts = callback.data.split("_")
    pack_id = int(parts[3])
    offset = int(parts[4]) if len(parts) > 4 else 0
    async with aiosqlite.connect(DB_NAME) as db:
        owns = await (await db.execute("SELECT 1 FROM user_packs WHERE user_id=? AND pack_id=?", (user_id, pack_id))).fetchone()
        contents = await (await db.execute(
            "SELECT file_id, content_type FROM pack_content WHERE pack_id=? ORDER BY id ASC LIMIT ? OFFSET ?",
            (pack_id, CONTENT_PER_PAGE, offset)
        )).fetchall()
        total_content = (await (await db.execute("SELECT COUNT(*) FROM pack_content WHERE pack_id=?", (pack_id,))).fetchone())[0]
        pack_name = (await (await db.execute("SELECT name FROM packs WHERE id=?", (pack_id,))).fetchone())[0]
    if not owns:
        await callback.answer("❌ Нет доступа", show_alert=True)
        return
    if not contents:
        await callback.answer("📭 В паке пока нет контента", show_alert=True)
        return
    await callback.answer(f"📤 Отправляю {len(contents)} файлов...", show_alert=True)
    media_items = []
    for file_id, ctype in contents:
        if ctype == "photo":
            media = InputMediaPhoto(media=file_id, caption=f"📸 Из пака: {pack_name}")
        elif ctype == "video":
            media = InputMediaVideo(media=file_id, caption=f"🎥 Из пака: {pack_name}")
        else:
            continue
        media_items.append(media)
    try:
        await bot.send_media_group(user_id, media_items)
    except Exception as e:
        logger.warning(f"Media group error: {e}")
        for item in media_items:
            try:
                if isinstance(item, InputMediaPhoto):
                    await bot.send_photo(user_id, item.media, caption=item.caption)
                else:
                    await bot.send_video(user_id, item.media, caption=item.caption)
                await asyncio.sleep(0.3)
            except Exception as e:
                logger.warning(f"Failed to send pack content item to {user_id}: {e}")
    kb = []
    if offset + CONTENT_PER_PAGE < total_content:
        kb.append([InlineKeyboardButton(text="➡️ Следующие", callback_data=f"view_pack_content_{pack_id}_{offset + CONTENT_PER_PAGE}")])
    kb.append([InlineKeyboardButton(text="◀️ Назад к паку", callback_data=f"open_pack_{pack_id}")])
    await bot.send_message(user_id, f"✅ Показано {offset + len(contents)} / {total_content} файлов из пака «{pack_name}»", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

# ==================== УПРАВЛЕНИЕ ПАКАМИ (ВЛАДЕЛЕЦ) ====================
@dp.callback_query(F.data == "admin_packs")
async def admin_packs(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    async with aiosqlite.connect(DB_NAME) as db:
        packs = await (await db.execute("SELECT id, name, price, is_active FROM packs ORDER BY id DESC")).fetchall()
    text = "📦 <b>Управление паками</b>\n\n"
    kb_list = [[InlineKeyboardButton(text="➕ Создать новый пак", callback_data="admin_create_pack_start")]]
    if packs:
        text += "\nСписок паков:\n"
        for p in packs:
            status = "✅" if p[3] else "❌"
            text += f"{status} #{p[0]} {p[1]} — {p[2]}💎\n"
            kb_list.append([InlineKeyboardButton(text=f"⚙️ #{p[0]} {p[1][:25]}", callback_data=f"pack_manage_{p[0]}")])
    else:
        text += "\nПакетов пока нет — создай первый!"
    kb_list.append([InlineKeyboardButton(text="◀️ Назад", callback_data="owner_menu")])
    await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_list))

@dp.callback_query(F.data.startswith("pack_manage_"))
async def pack_manage(callback: CallbackQuery, state: FSMContext = None, pack_id: int = None):
    if callback.from_user.id != OWNER_ID:
        return
    if state:
        await state.clear()
    if pack_id is None:
        pack_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        pack = await (await db.execute("SELECT id, name, description, price, is_active FROM packs WHERE id=?", (pack_id,))).fetchone()
        content_count = (await (await db.execute("SELECT COUNT(*) FROM pack_content WHERE pack_id=?", (pack_id,))).fetchone())[0]
    if not pack:
        return
    status = "✅ Активен" if pack[4] else "❌ Неактивен"
    text = (f"📦 <b>Пак #{pack[0]}: {pack[1]}</b>\n\n"
            f"💰 Цена: {pack[3]} 💎\n"
            f"📝 Описание: {pack[2] or '—'}\n"
            f"📊 Контента: {content_count} шт.\n"
            f"Статус: {status}")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Название", callback_data=f"edit_pack_name_{pack_id}"),
         InlineKeyboardButton(text="✏️ Цена", callback_data=f"edit_pack_price_{pack_id}")],
        [InlineKeyboardButton(text="✏️ Описание", callback_data=f"edit_pack_desc_{pack_id}"),
         InlineKeyboardButton(text="🔄 Активность", callback_data=f"toggle_pack_{pack_id}")],
        [InlineKeyboardButton(text="➕ Фото", callback_data=f"add_pack_photo_{pack_id}"),
         InlineKeyboardButton(text="➕ Видео", callback_data=f"add_pack_video_{pack_id}")],
        [InlineKeyboardButton(text="📋 Контент", callback_data=f"list_pack_content_{pack_id}")],
        [InlineKeyboardButton(text="🗑 Удалить пак", callback_data=f"delete_pack_{pack_id}")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_packs")]
    ])
    await callback.message.edit_text(text, reply_markup=kb)

@dp.callback_query(F.data == "admin_create_pack_start")
async def admin_create_pack_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminCreatePack.waiting_name)
    await callback.message.edit_text("📦 Введи название пака:", reply_markup=cancel_keyboard())

@dp.message(AdminCreatePack.waiting_name)
async def create_pack_name(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    await state.update_data(name=message.text.strip())
    await state.set_state(AdminCreatePack.waiting_desc)
    await message.answer("📝 Введи описание (или /skip):", reply_markup=cancel_keyboard())

@dp.message(AdminCreatePack.waiting_desc)
async def create_pack_desc(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    desc = message.text.strip() if message.text != "/skip" else ""
    await state.update_data(description=desc)
    await state.set_state(AdminCreatePack.waiting_price)
    await message.answer("💰 Введи цену в алмазиках (число):", reply_markup=cancel_keyboard())

@dp.message(AdminCreatePack.waiting_price)
async def create_pack_price(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    try:
        price = int(message.text)
        data = await state.get_data()
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT INTO packs (name, description, price, is_active) VALUES (?, ?, ?, 1)", (data["name"], data["description"], price))
            await db.commit()
        await message.answer(f"✅ Пак «{data['name']}» создан за {price} 💎!")
        await log_action(message.from_user.id, "create_pack", details=f"Пак: {data['name']}", category="pack")
    except ValueError:
        await message.answer("❌ Цена должна быть числом!")
    except Exception as e:
        logger.error(f"Pack creation error: {e}")
        await message.answer(f"❌ Ошибка создания пака: {e}")
    await state.clear()
    await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())

@dp.callback_query(F.data.startswith("edit_pack_name_"))
async def edit_pack_name_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    pack_id = int(callback.data.split("_")[3])
    await state.set_state(AdminEditPack.waiting_value)
    await state.update_data(pack_id=pack_id, field="name")
    await callback.message.edit_text("✏️ Введи новое название:", reply_markup=cancel_keyboard())

@dp.callback_query(F.data.startswith("edit_pack_price_"))
async def edit_pack_price_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    pack_id = int(callback.data.split("_")[3])
    await state.set_state(AdminEditPack.waiting_value)
    await state.update_data(pack_id=pack_id, field="price")
    await callback.message.edit_text("✏️ Введи новую цену (число):", reply_markup=cancel_keyboard())

@dp.callback_query(F.data.startswith("edit_pack_desc_"))
async def edit_pack_desc_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    pack_id = int(callback.data.split("_")[3])
    await state.set_state(AdminEditPack.waiting_value)
    await state.update_data(pack_id=pack_id, field="description")
    await callback.message.edit_text("✏️ Введи новое описание:", reply_markup=cancel_keyboard())

@dp.message(AdminEditPack.waiting_value)
async def edit_pack_value(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    data = await state.get_data()
    pack_id = data["pack_id"]
    field = data["field"]
    value = message.text.strip()
    if field == "price":
        try:
            value = int(value)
        except ValueError:
            await message.answer("❌ Цена должна быть числом!")
            return
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(f"UPDATE packs SET {field} = ? WHERE id = ?", (value, pack_id))
        await db.commit()
    await message.answer(f"✅ Поле обновлено!")
    await log_action(message.from_user.id, "edit_pack", target_id=pack_id, details=f"Поле {field}", category="pack")
    await state.clear()
    await message.answer("🔧 Управление паками:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ К пакам", callback_data="admin_packs")]]))

@dp.callback_query(F.data.startswith("add_pack_photo_"))
async def add_pack_photo_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    pack_id = int(callback.data.split("_")[3])
    await state.set_state(AdminAddPackContent.waiting_file)
    await state.update_data(pack_id=pack_id, content_type="photo")
    await callback.message.edit_text("📸 Кидай фото для пака:", reply_markup=cancel_keyboard())

@dp.callback_query(F.data.startswith("add_pack_video_"))
async def add_pack_video_start(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    pack_id = int(callback.data.split("_")[3])
    await state.set_state(AdminAddPackContent.waiting_file)
    await state.update_data(pack_id=pack_id, content_type="video")
    await callback.message.edit_text("🎥 Кидай видео для пака:", reply_markup=cancel_keyboard())

@dp.message(AdminAddPackContent.waiting_file, F.photo | F.video)
async def save_pack_content(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    data = await state.get_data()
    pack_id = data["pack_id"]
    ctype = data["content_type"]
    file_id = message.photo[-1].file_id if message.photo else message.video.file_id
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("INSERT INTO pack_content (pack_id, file_id, content_type, added_by) VALUES (?, ?, ?, ?)", (pack_id, file_id, ctype, message.from_user.id))
        await db.commit()
        count = (await (await db.execute("SELECT COUNT(*) FROM pack_content WHERE pack_id=?", (pack_id,))).fetchone())[0]
    await log_action(message.from_user.id, "add_pack_content", target_id=pack_id, details=f"{ctype}", category="content")
    # НЕ сбрасываем FSM — можно заливать следующее фото/видео сразу
    await message.answer(
        f"✅ Добавлено! Всего в паке: {count} файлов\n\nКидай ещё или нажми Готово.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Готово", callback_data=f"pack_manage_{pack_id}")
        ]])
    )

@dp.callback_query(F.data == "finish_pack_upload")
async def finish_pack_upload(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer()


@dp.callback_query(F.data.startswith("list_pack_content_"))
async def list_pack_content_handler(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    parts = callback.data.split("_")
    pack_id = int(parts[3])
    page = int(parts[4]) if len(parts) > 4 else 0
    await list_pack_content(callback, pack_id, page)

async def list_pack_content(callback, pack_id: int, page: int = 0):
    if callback.from_user.id != OWNER_ID:
        return
    CONTENT_PER_PAGE = 10
    offset = page * CONTENT_PER_PAGE
    async with aiosqlite.connect(DB_NAME) as db:
        contents = await (await db.execute(
            "SELECT id, file_id, content_type FROM pack_content WHERE pack_id=? ORDER BY id ASC LIMIT ? OFFSET ?",
            (pack_id, CONTENT_PER_PAGE, offset)
        )).fetchall()
        total = (await (await db.execute("SELECT COUNT(*) FROM pack_content WHERE pack_id=?", (pack_id,))).fetchone())[0]
    if not contents:
        text = "📭 В паке нет контента."
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="◀️ Назад", callback_data=f"pack_manage_{pack_id}")]])
    else:
        text = f"📋 <b>Контент пака #{pack_id}</b> (стр. {page+1})\n\n"
        kb_list = []
        for c in contents:
            ctype_emoji = "📸" if c[2] == "photo" else "🎥"
            text += f"{ctype_emoji} #{c[0]}\n"
            kb_list.append([InlineKeyboardButton(text=f"🗑 Удалить #{c[0]}", callback_data=f"delete_pack_content_{c[0]}_{pack_id}")])
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="◀️", callback_data=f"list_pack_content_{pack_id}_{page-1}"))
        nav.append(InlineKeyboardButton(text=f"{page+1}", callback_data="noop"))
        if (page + 1) * CONTENT_PER_PAGE < total:
            nav.append(InlineKeyboardButton(text="▶️", callback_data=f"list_pack_content_{pack_id}_{page+1}"))
        if nav:
            kb_list.append(nav)
        kb_list.append([InlineKeyboardButton(text="◀️ Назад к паку", callback_data=f"pack_manage_{pack_id}")])
        kb = InlineKeyboardMarkup(inline_keyboard=kb_list)
    await callback.message.edit_text(text, reply_markup=kb)

@dp.callback_query(F.data.startswith("delete_pack_content_"))
async def delete_pack_content(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    parts = callback.data.split("_")
    content_id = int(parts[3])
    pack_id = int(parts[4])
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM pack_content WHERE id=?", (content_id,))
        await db.commit()
    await callback.answer("✅ Контент удалён")
    await log_action(callback.from_user.id, "delete_pack_content", target_id=pack_id, details=f"Контент #{content_id}", category="content")
    await list_pack_content(callback, pack_id, 0)

@dp.callback_query(F.data.startswith("toggle_pack_"))
async def toggle_pack(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    pack_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        row = await (await db.execute("SELECT is_active FROM packs WHERE id=?", (pack_id,))).fetchone()
        new_active = 0 if row[0] else 1
        await db.execute("UPDATE packs SET is_active=? WHERE id=?", (new_active, pack_id))
        await db.commit()
    await callback.answer(f"✅ Статус: {'Активен' if new_active else 'Неактивен'}")
    await log_action(callback.from_user.id, "toggle_pack", target_id=pack_id, details=f"Активен: {new_active}", category="pack")
    await pack_manage(callback, pack_id=pack_id)

@dp.callback_query(F.data.startswith("delete_pack_"))
async def delete_pack(callback: CallbackQuery):
    if callback.from_user.id != OWNER_ID:
        return
    pack_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("DELETE FROM pack_content WHERE pack_id=?", (pack_id,))
        await db.execute("DELETE FROM user_packs WHERE pack_id=?", (pack_id,))
        await db.execute("DELETE FROM packs WHERE id=?", (pack_id,))
        await db.commit()
    await callback.answer("✅ Пак и весь контент удалён!")
    await log_action(callback.from_user.id, "delete_pack", target_id=pack_id, details="Полное удаление", category="pack")
    await admin_packs(callback)

# ==================== SUPPORT WRITE TO CHANNEL ====================
@dp.callback_query(F.data == "support_write_channel")
async def support_write_channel_start(callback: CallbackQuery, state: FSMContext):
    if not await is_staff(callback.from_user.id):
        return
    await state.set_state(SupportWriteChannel.waiting_text)
    await callback.message.edit_text("✉️ Напиши текст для публикации в канал:", reply_markup=cancel_keyboard())

@dp.message(SupportWriteChannel.waiting_text)
async def support_write_channel_send(message: Message, state: FSMContext):
    if not await is_staff(message.from_user.id):
        return
    try:
        await bot.send_message(REQUIRED_CHANNEL, message.text)
        await message.answer("✅ Опубликовано в канал!")
        await log_action(message.from_user.id, "channel_post", details=message.text[:50], category="channel")
    except Exception as e:
        await message.answer(f"❌ Ошибка публикации: {e}")
    await state.clear()
    if message.from_user.id == OWNER_ID:
        await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())
    else:
        await message.answer("🛠 Панель поддержки:", reply_markup=support_menu())

# ==================== ВСПОМОГАТЕЛЬНЫЕ ====================
@dp.callback_query(F.data == "cancel_fsm")
async def cancel_fsm(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("❌ Отменено.", reply_markup=await main_menu(callback.from_user.id))

@dp.callback_query(F.data == "noop")
async def noop_handler(callback: CallbackQuery):
    await callback.answer()

@dp.callback_query(F.data == "main_menu")
async def back_to_main(callback: CallbackQuery):
    await callback.message.edit_text("🎮 <b>Video Games Bot</b>", reply_markup=await main_menu(callback.from_user.id))

# ==================== СТАТИСТИКА ДЛЯ ПОДДЕРЖКИ ====================
@dp.callback_query(F.data == "support_stats")
async def support_stats(callback: CallbackQuery):
    if not await is_staff(callback.from_user.id):
        return
    async with aiosqlite.connect(DB_NAME) as db:
        total = (await (await db.execute("SELECT COUNT(*) FROM users")).fetchone())[0]
        open_tickets = (await (await db.execute("SELECT COUNT(*) FROM support_tickets WHERE status='open'")).fetchone())[0]
    await callback.message.edit_text(f"📊 <b>Статистика</b>\n👥 Пользователей: {total}\n🎟 Открытых тикетов: {open_tickets}", reply_markup=support_menu())

# ==================== ВЫДАЧА ПОДДЕРЖКИ (НОВЫЙ ХЕНДЛЕР) ====================
@dp.callback_query(F.data == "admin_set_support")
async def admin_set_support(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminSetSupport.waiting_user)
    await callback.message.edit_text("🛠 Введи ID пользователя для выдачи/снятия роли поддержки:", reply_markup=cancel_keyboard())

@dp.message(AdminSetSupport.waiting_user)
async def set_support(message: Message, state: FSMContext):
    if message.from_user.id != OWNER_ID:
        return
    try:
        uid = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Введи числовой ID пользователя")
        await state.clear()
        await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())
        return
    try:
        async with aiosqlite.connect(DB_NAME) as db:
            row = await (await db.execute("SELECT status FROM users WHERE user_id=?", (uid,))).fetchone()
            if row:
                current = row[0]
                new_status = "support" if current != "support" else "user"
                await db.execute("UPDATE users SET status=? WHERE user_id=?", (new_status, uid))
                await db.commit()
                await message.answer(f"✅ Пользователь {uid} теперь {'🛠 Поддержка' if new_status=='support' else '👤 Пользователь'}")
                await log_action(message.from_user.id, "set_support", target_id=uid, details=f"Статус: {new_status}", category="user")
            else:
                await message.answer(f"❌ Пользователь {uid} не найден. Он должен сначала написать боту /start")
    except Exception as e:
        logger.error(f"set_support error: {e}")
        await message.answer(f"❌ Ошибка: {e}")
    await state.clear()
    await message.answer("🔧 Панель владельца:", reply_markup=owner_menu())

# ==================== ЗАПУСК ====================
async def main():
    await init_db()
    commands = [BotCommand(command="start", description="Главное меню")]
    await bot.set_my_commands(commands)
    logger.info("🚀 Video Games Bot v2 (IMPROVED: колонки, логи+категории, компенсации, анонимность, set_support) запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())