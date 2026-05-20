import asyncio
import aiosqlite
import aiohttp
import logging
import random
import string
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── CONFIG ─────────────────────────────────────────────────────────────────────
BOT_TOKEN       = "7751296426:AAH1MaAGsH4kM2DfXgMqEcBwuBWSON-1Vww"
OWNER_ID        = 8592184380
PREMIUM_CONTACT = "@teqqines"
SUPPORT_CONTACT = "@teqqines"
CHANNEL         = "@krectbII"
DB_PATH         = "bot.db"
FREE_DAILY      = 5        # бесплатных поисков в день
SEARCH_DELAY    = 1.2      # секунд между проверками (защита от флуда)
MAX_ATTEMPTS    = 200      # максимум попыток на один поиск

# ── USERNAME GENERATION ────────────────────────────────────────────────────────
LETTERS = "abcdefghijklmnopqrstuvwxyz"

def gen_username(length: int) -> str:
    """Generate random lowercase username of given length, letters only"""
    return "".join(random.choices(LETTERS, k=length))

def gen_username_trap(length: int) -> str:
    """
    'Ловушка' — похожие на реальные слова, но не настоящие.
    Чередует согласные и гласные для произносимости.
    """
    vowels = "aeiou"
    consonants = "bcdfghjklmnpqrstvwxyz"
    result = []
    use_vowel = random.choice([True, False])
    for _ in range(length):
        if use_vowel:
            result.append(random.choice(vowels))
        else:
            result.append(random.choice(consonants))
        use_vowel = not use_vowel
    return "".join(result)

# ── TELEGRAM CHECK ─────────────────────────────────────────────────────────────
async def is_username_free(session: aiohttp.ClientSession, username: str, bot_token: str) -> bool:
    """
    Check via Telegram Bot API getChat.
    Returns True if username is FREE (404 / chat not found).
    """
    try:
        url = f"https://api.telegram.org/bot{bot_token}/getChat"
        async with session.get(
            url,
            params={"chat_id": f"@{username}"},
            timeout=aiohttp.ClientTimeout(total=6)
        ) as r:
            data = await r.json()
            # if ok=True → chat exists → NOT free
            # if ok=False with error_code 400 → doesn't exist → FREE
            if data.get("ok"):
                return False
            err = data.get("error_code", 0)
            desc = data.get("description", "").lower()
            if err == 400 and ("not found" in desc or "invalid" in desc or "chat not found" in desc):
                return True
            return False
    except Exception as e:
        logger.debug(f"check {username}: {e}")
        return False

# ── DATABASE ───────────────────────────────────────────────────────────────────
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id   INTEGER PRIMARY KEY,
                username  TEXT, full_name TEXT,
                joined_at TEXT, is_banned INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS premiums (
                user_id    INTEGER PRIMARY KEY,
                expires_at TEXT, granted_by INTEGER, granted_at TEXT
            );
            CREATE TABLE IF NOT EXISTS daily_usage (
                user_id  INTEGER PRIMARY KEY,
                date     TEXT,
                count    INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS support_tickets (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER, username TEXT,
                text       TEXT, created_at TEXT, answered INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS broadcasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT, sent_at TEXT, total_sent INTEGER DEFAULT 0
            );
        """)
        await db.commit()

async def reg(uid: int, uname: str, fname: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users(user_id,username,full_name,joined_at) VALUES(?,?,?,?)",
            (uid, uname, fname, datetime.now().isoformat())
        )
        await db.execute(
            "UPDATE users SET username=?,full_name=? WHERE user_id=?", (uname, fname, uid)
        )
        await db.commit()

async def is_banned(uid: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT is_banned FROM users WHERE user_id=?", (uid,)) as c:
            r = await c.fetchone()
    return bool(r and r[0])

async def is_premium(uid: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT expires_at FROM premiums WHERE user_id=?", (uid,)) as c:
            r = await c.fetchone()
    return bool(r and datetime.fromisoformat(r[0]) > datetime.now())

async def premium_until(uid: int) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT expires_at FROM premiums WHERE user_id=?", (uid,)) as c:
            r = await c.fetchone()
    if not r:
        return None
    d = datetime.fromisoformat(r[0])
    return d.strftime("%d.%m.%Y") if d > datetime.now() else None

async def give_premium(uid: int, days: int, by: int):
    exp = (datetime.now() + timedelta(days=days)).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR REPLACE INTO premiums(user_id,expires_at,granted_by,granted_at) VALUES(?,?,?,?)",
            (uid, exp, by, datetime.now().isoformat())
        )
        await db.commit()

async def remove_premium(uid: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM premiums WHERE user_id=?", (uid,))
        await db.commit()

async def daily_count(uid: int) -> int:
    today = datetime.now().strftime("%Y-%m-%d")
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT count,date FROM daily_usage WHERE user_id=?", (uid,)
        ) as c:
            r = await c.fetchone()
    if not r or r[1] != today:
        return 0
    return r[0]

async def inc_daily(uid: int):
    today = datetime.now().strftime("%Y-%m-%d")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO daily_usage(user_id,date,count) VALUES(?,?,1) "
            "ON CONFLICT(user_id) DO UPDATE SET "
            "count = CASE WHEN date=? THEN count+1 ELSE 1 END, date=?",
            (uid, today, today, today)
        )
        await db.commit()

async def save_ticket(uid: int, uname: str, text: str) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO support_tickets(user_id,username,text,created_at) VALUES(?,?,?,?)",
            (uid, uname, text, datetime.now().isoformat())
        )
        await db.commit()
        return cur.lastrowid

async def get_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c:
            total = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE is_banned=1") as c:
            banned = (await c.fetchone())[0]
        async with db.execute(
            "SELECT COUNT(*) FROM premiums WHERE expires_at>?", (datetime.now().isoformat(),)
        ) as c:
            prems = (await c.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM support_tickets WHERE answered=0") as c:
            tickets = (await c.fetchone())[0]
    return {"total": total, "banned": banned, "prems": prems, "tickets": tickets}

async def all_users() -> list[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT user_id FROM users WHERE is_banned=0") as c:
            return [r[0] for r in await c.fetchall()]

# ── FSM ────────────────────────────────────────────────────────────────────────
class Support(StatesGroup):
    waiting_text = State()

class Admin(StatesGroup):
    broadcast    = State()
    prem_uid     = State()
    prem_days    = State()
    revoke_uid   = State()
    ban_uid      = State()
    unban_uid    = State()
    reply_ticket = State()

# ── KEYBOARDS ──────────────────────────────────────────────────────────────────
def kb_main() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 Поиск юзернеймов", callback_data="menu_search")],
        [
            InlineKeyboardButton(text="⭐ Премиум",    callback_data="menu_premium"),
            InlineKeyboardButton(text="🆘 Поддержка",  callback_data="menu_support"),
        ],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="menu_profile")],
    ])

def kb_search_type() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="5️⃣  5 букв",           callback_data="search_5")],
        [InlineKeyboardButton(text="6️⃣  6 букв",           callback_data="search_6")],
        [InlineKeyboardButton(text="🪤  Ловушка (5 букв)",  callback_data="search_trap5")],
        [InlineKeyboardButton(text="🪤  Ловушка (6 букв)",  callback_data="search_trap6")],
        [InlineKeyboardButton(text="◀️  Назад",             callback_data="back_main")],
    ])

def kb_back_main() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 Искать ещё",   callback_data="menu_search")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_main")],
    ])

def kb_admin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Рассылка",          callback_data="adm_broadcast")],
        [
            InlineKeyboardButton(text="⭐ Выдать премиум",  callback_data="adm_give_prem"),
            InlineKeyboardButton(text="❌ Снять премиум",   callback_data="adm_revoke_prem"),
        ],
        [
            InlineKeyboardButton(text="🚫 Забанить",  callback_data="adm_ban"),
            InlineKeyboardButton(text="✅ Разбанить",  callback_data="adm_unban"),
        ],
        [InlineKeyboardButton(text="📊 Статистика",  callback_data="adm_stats")],
        [InlineKeyboardButton(text="💬 Тикеты",      callback_data="adm_tickets")],
    ])

def kb_cancel_admin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="adm_cancel")]
    ])

# ── BOT ────────────────────────────────────────────────────────────────────────
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp  = Dispatcher(storage=MemoryStorage())

# ── HELPERS ────────────────────────────────────────────────────────────────────
MAIN_TEXT = "🏠 <b>Главное меню</b>\nВыбери действие:"

async def edit_or_send(cb: CallbackQuery, text: str, kb=None):
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except Exception:
        await cb.message.answer(text, reply_markup=kb)

# ── /start ─────────────────────────────────────────────────────────────────────
@dp.message(Command("start"))
async def cmd_start(msg: Message):
    await reg(msg.from_user.id, msg.from_user.username or "", msg.from_user.full_name)
    if await is_banned(msg.from_user.id):
        await msg.answer("🚫 Ты заблокирован.")
        return
    prem = await is_premium(msg.from_user.id)
    badge = " ⭐" if prem else ""
    await msg.answer(
        f"👋 Привет, <b>{msg.from_user.first_name}</b>{badge}!\n\n"
        "Я нахожу свободные Telegram-юзернеймы.\n\n" + MAIN_TEXT,
        reply_markup=kb_main()
    )

# ── /admin — только для владельца ──────────────────────────────────────────────
@dp.message(Command("admin"))
async def cmd_admin(msg: Message):
    if msg.from_user.id != OWNER_ID:
        return   # тихо игнорируем
    st = await get_stats()
    await msg.answer(
        f"🛠 <b>Панель администратора</b>\n\n"
        f"👥 Пользователей: <b>{st['total']}</b>\n"
        f"⭐ Премиумов: <b>{st['prems']}</b>\n"
        f"🚫 Банов: <b>{st['banned']}</b>\n"
        f"💬 Новых тикетов: <b>{st['tickets']}</b>",
        reply_markup=kb_admin()
    )

# ── BACK ───────────────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "back_main")
async def back_main(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await edit_or_send(cb, MAIN_TEXT, kb_main())
    await cb.answer()

# ── PROFILE ────────────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "menu_profile")
async def menu_profile(cb: CallbackQuery):
    uid  = cb.from_user.id
    prem = await is_premium(uid)
    prem_str = await premium_until(uid)
    used = await daily_count(uid)
    left = "∞" if prem else str(max(0, FREE_DAILY - used))
    prem_text = f"⭐ Премиум до: <b>{prem_str}</b>" if prem_str else "❌ Без премиума"
    await edit_or_send(cb,
        f"👤 <b>Профиль</b>\n\n"
        f"ID: <code>{uid}</code>\n"
        f"Имя: {cb.from_user.full_name}\n"
        f"Юзернейм: @{cb.from_user.username or '—'}\n\n"
        f"{prem_text}\n"
        f"🔍 Поисков сегодня: <b>{used}</b> (осталось: {left})",
        InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_main")]
        ])
    )
    await cb.answer()

# ── PREMIUM ────────────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "menu_premium")
async def menu_premium(cb: CallbackQuery):
    prem = await is_premium(cb.from_user.id)
    prem_str = await premium_until(cb.from_user.id)
    if prem:
        text = (
            f"⭐ <b>Премиум активен</b>\n\n"
            f"До: <b>{prem_str}</b>\n\n"
            "• Безлимитные поиски каждый день\n"
            "• Больше результатов за раз\n"
            "• Приоритетная поддержка"
        )
    else:
        text = (
            "⭐ <b>Премиум-подписка</b>\n\n"
            "• Безлимитные поиски каждый день\n"
            "• Больше результатов за раз\n"
            "• Приоритетная поддержка\n\n"
            f"Для покупки: {PREMIUM_CONTACT}"
        )
    await edit_or_send(cb, text,
        InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💬 Написать для покупки",
                                  url=f"https://t.me/{PREMIUM_CONTACT.lstrip('@')}")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_main")],
        ])
    )
    await cb.answer()

# ── SUPPORT ────────────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "menu_support")
async def menu_support(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Support.waiting_text)
    await edit_or_send(cb,
        "🆘 <b>Поддержка</b>\n\n"
        "Напиши свой вопрос — ответим как можно скорее.",
        InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data="back_main")]
        ])
    )
    await cb.answer()

@dp.message(Support.waiting_text)
async def support_got_text(msg: Message, state: FSMContext):
    await state.clear()
    uid   = msg.from_user.id
    uname = msg.from_user.username or str(uid)
    ticket_id = await save_ticket(uid, uname, msg.text or "")
    await msg.answer(
        f"✅ <b>Обращение #{ticket_id} принято!</b>\n\nОтветим в ближайшее время.",
        reply_markup=kb_back_main()
    )
    try:
        await bot.send_message(
            OWNER_ID,
            f"💬 <b>Новый тикет #{ticket_id}</b>\n\n"
            f"От: @{uname} (<code>{uid}</code>)\n\n"
            f"{msg.text}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=f"✉️ Ответить", callback_data=f"adm_reply_{uid}")]
            ])
        )
    except Exception:
        pass

# ── SEARCH ─────────────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "menu_search")
async def menu_search(cb: CallbackQuery):
    uid  = cb.from_user.id
    prem = await is_premium(uid)
    used = await daily_count(uid)
    if not prem and used >= FREE_DAILY:
        await edit_or_send(cb,
            f"⛔ <b>Лимит исчерпан</b>\n\n"
            f"Бесплатно доступно {FREE_DAILY} поисков в день.\n"
            "Возвращайся завтра или купи ⭐ Премиум.",
            InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⭐ Купить Премиум", callback_data="menu_premium")],
                [InlineKeyboardButton(text="🏠 Главное меню",   callback_data="back_main")],
            ])
        )
        await cb.answer()
        return
    left = "∞" if prem else str(FREE_DAILY - used)
    await edit_or_send(cb,
        f"🔍 <b>Поиск юзернеймов</b>\n\nОсталось поисков: <b>{left}</b>\n\nВыбери формат:",
        kb_search_type()
    )
    await cb.answer()

@dp.callback_query(F.data.in_({"search_5", "search_6", "search_trap5", "search_trap6"}))
async def do_search(cb: CallbackQuery):
    uid  = cb.from_user.id
    prem = await is_premium(uid)

    # parse mode and length
    raw = cb.data  # search_5 / search_6 / search_trap5 / search_trap6
    if raw == "search_5":
        mode, length, label = "random", 5, "5 букв"
    elif raw == "search_6":
        mode, length, label = "random", 6, "6 букв"
    elif raw == "search_trap5":
        mode, length, label = "trap", 5, "Ловушка 5 букв"
    else:
        mode, length, label = "trap", 6, "Ловушка 6 букв"

    count = 10 if prem else FREE_DAILY

    # check remaining searches
    used = await daily_count(uid)
    if not prem and used >= FREE_DAILY:
        await edit_or_send(cb,
            "⛔ Лимит исчерпан. Купи ⭐ Премиум или возвращайся завтра.",
            kb_back_main()
        )
        await cb.answer()
        return

    await edit_or_send(cb, f"⏳ Ищу свободные юзернеймы ({label})...")
    await cb.answer()

    found = []
    attempts = 0

    async with aiohttp.ClientSession() as session:
        while len(found) < count and attempts < MAX_ATTEMPTS:
            attempts += 1
            username = gen_username_trap(length) if mode == "trap" else gen_username(length)

            free = await is_username_free(session, username, BOT_TOKEN)
            if free:
                found.append(username)

                # update daily counter once per found username
                await inc_daily(uid)
                used = await daily_count(uid)
                left = "∞" if prem else str(max(0, FREE_DAILY - used))

                # send each found username as separate message
                msg_text = (
                    f"⭐ Ник найден!\n\n"
                    f"✝️┌ Ник: @{username}\n"
                    f"✝️├ Кликабельно: {username}\n"
                    f"🔤└ Букв: {length}\n\n"
                    f"🔤 Осталось поисков: {left}\n"
                    f"📢 Канал: {CHANNEL}"
                )
                await cb.message.answer(msg_text)
                await asyncio.sleep(SEARCH_DELAY)

                # stop if limit hit for free users
                if not prem and used >= FREE_DAILY:
                    break

    if not found:
        await cb.message.answer(
            "😔 Не удалось найти свободные юзернеймы. Попробуй ещё раз.",
            reply_markup=kb_back_main()
        )
    else:
        await cb.message.answer(
            f"✅ Поиск завершён. Найдено: <b>{len(found)}</b>",
            reply_markup=kb_back_main()
        )

# ── ADMIN GUARD ────────────────────────────────────────────────────────────────
def owner_only(cb: CallbackQuery) -> bool:
    return cb.from_user.id == OWNER_ID

# ── ADMIN CANCEL ───────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "adm_cancel")
async def adm_cancel(cb: CallbackQuery, state: FSMContext):
    if not owner_only(cb):
        return
    await state.clear()
    await cb.message.answer("❌ Отменено.", reply_markup=kb_admin())
    await cb.answer()

# ── ADMIN STATS ────────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "adm_stats")
async def adm_stats(cb: CallbackQuery):
    if not owner_only(cb):
        return
    st = await get_stats()
    await cb.message.answer(
        f"📊 <b>Статистика</b>\n\n"
        f"👥 Всего: <b>{st['total']}</b>\n"
        f"⭐ Премиумов: <b>{st['prems']}</b>\n"
        f"🚫 Банов: <b>{st['banned']}</b>\n"
        f"💬 Необработанных тикетов: <b>{st['tickets']}</b>",
        reply_markup=kb_admin()
    )
    await cb.answer()

# ── ADMIN BROADCAST ────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "adm_broadcast")
async def adm_broadcast(cb: CallbackQuery, state: FSMContext):
    if not owner_only(cb):
        return
    await state.set_state(Admin.broadcast)
    await cb.message.answer("📢 Введи текст рассылки:", reply_markup=kb_cancel_admin())
    await cb.answer()

@dp.message(Admin.broadcast)
async def adm_broadcast_send(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    await state.clear()
    users = await all_users()
    text  = msg.text or ""
    sent  = 0
    st_msg = await msg.answer(f"📤 Отправка: 0/{len(users)}...")
    for i, uid in enumerate(users):
        try:
            await bot.send_message(uid, text)
            sent += 1
        except Exception:
            pass
        if i % 30 == 0:
            try:
                await bot.edit_message_text(
                    f"📤 Отправка: {i+1}/{len(users)}...",
                    msg.chat.id, st_msg.message_id
                )
            except Exception:
                pass
        await asyncio.sleep(0.05)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO broadcasts(text,sent_at,total_sent) VALUES(?,?,?)",
            (text, datetime.now().isoformat(), sent)
        )
        await db.commit()
    await bot.edit_message_text(
        f"✅ Рассылка завершена! Отправлено: {sent}/{len(users)}",
        msg.chat.id, st_msg.message_id, reply_markup=kb_admin()
    )

# ── ADMIN GIVE PREMIUM ─────────────────────────────────────────────────────────
@dp.callback_query(F.data == "adm_give_prem")
async def adm_give_prem(cb: CallbackQuery, state: FSMContext):
    if not owner_only(cb):
        return
    await state.set_state(Admin.prem_uid)
    await cb.message.answer("⭐ Введи ID пользователя:", reply_markup=kb_cancel_admin())
    await cb.answer()

@dp.message(Admin.prem_uid)
async def adm_prem_uid(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        await state.update_data(prem_uid=uid)
        await state.set_state(Admin.prem_days)
        await msg.answer(f"📅 Сколько дней для <code>{uid}</code>?", reply_markup=kb_cancel_admin())
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.", reply_markup=kb_cancel_admin())

@dp.message(Admin.prem_days)
async def adm_prem_days(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        days = int(msg.text.strip())
        data = await state.get_data()
        uid  = data["prem_uid"]
        await give_premium(uid, days, msg.from_user.id)
        await state.clear()
        exp = (datetime.now() + timedelta(days=days)).strftime("%d.%m.%Y")
        await msg.answer(
            f"✅ Премиум выдан!\n👤 <code>{uid}</code>\n📅 {days} дней (до {exp})",
            reply_markup=kb_admin()
        )
        try:
            await bot.send_message(
                uid,
                f"🎉 Тебе выдан <b>Премиум</b> на {days} дней!\n"
                f"Действует до: <b>{exp}</b>"
            )
        except Exception:
            pass
    except ValueError:
        await msg.answer("⚠️ Введи число дней.", reply_markup=kb_cancel_admin())

# ── ADMIN REVOKE PREMIUM ───────────────────────────────────────────────────────
@dp.callback_query(F.data == "adm_revoke_prem")
async def adm_revoke_prem(cb: CallbackQuery, state: FSMContext):
    if not owner_only(cb):
        return
    await state.set_state(Admin.revoke_uid)
    await cb.message.answer("❌ Введи ID для снятия премиума:", reply_markup=kb_cancel_admin())
    await cb.answer()

@dp.message(Admin.revoke_uid)
async def adm_revoke_do(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        await remove_premium(uid)
        await state.clear()
        await msg.answer(f"✅ Премиум снят с <code>{uid}</code>.", reply_markup=kb_admin())
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.", reply_markup=kb_cancel_admin())

# ── ADMIN BAN / UNBAN ──────────────────────────────────────────────────────────
@dp.callback_query(F.data == "adm_ban")
async def adm_ban(cb: CallbackQuery, state: FSMContext):
    if not owner_only(cb):
        return
    await state.set_state(Admin.ban_uid)
    await cb.message.answer("🚫 Введи ID для бана:", reply_markup=kb_cancel_admin())
    await cb.answer()

@dp.message(Admin.ban_uid)
async def adm_ban_do(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET is_banned=1 WHERE user_id=?", (uid,))
            await db.commit()
        await state.clear()
        await msg.answer(f"✅ <code>{uid}</code> забанен.", reply_markup=kb_admin())
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.", reply_markup=kb_cancel_admin())

@dp.callback_query(F.data == "adm_unban")
async def adm_unban(cb: CallbackQuery, state: FSMContext):
    if not owner_only(cb):
        return
    await state.set_state(Admin.unban_uid)
    await cb.message.answer("✅ Введи ID для разбана:", reply_markup=kb_cancel_admin())
    await cb.answer()

@dp.message(Admin.unban_uid)
async def adm_unban_do(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE users SET is_banned=0 WHERE user_id=?", (uid,))
            await db.commit()
        await state.clear()
        await msg.answer(f"✅ <code>{uid}</code> разбанен.", reply_markup=kb_admin())
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.", reply_markup=kb_cancel_admin())

# ── ADMIN TICKETS ──────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "adm_tickets")
async def adm_tickets(cb: CallbackQuery):
    if not owner_only(cb):
        return
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id,user_id,username,text,created_at FROM support_tickets "
            "WHERE answered=0 ORDER BY id DESC LIMIT 10"
        ) as c:
            rows = await c.fetchall()
    if not rows:
        await cb.message.answer("💬 Новых тикетов нет.", reply_markup=kb_admin())
        await cb.answer()
        return
    for row in rows:
        tid, uid, uname, text, created = row
        await cb.message.answer(
            f"💬 <b>Тикет #{tid}</b>\n"
            f"От: @{uname} (<code>{uid}</code>)\n"
            f"Дата: {created[:16]}\n\n{text}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✉️ Ответить", callback_data=f"adm_reply_{uid}")]
            ])
        )
    await cb.answer()

@dp.callback_query(F.data.startswith("adm_reply_"))
async def adm_reply_start(cb: CallbackQuery, state: FSMContext):
    if not owner_only(cb):
        return
    uid = int(cb.data.split("_")[2])
    await state.set_state(Admin.reply_ticket)
    await state.update_data(reply_uid=uid)
    await cb.message.answer(f"✉️ Введи ответ для <code>{uid}</code>:", reply_markup=kb_cancel_admin())
    await cb.answer()

@dp.message(Admin.reply_ticket)
async def adm_reply_send(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    data = await state.get_data()
    uid  = data["reply_uid"]
    await state.clear()
    try:
        await bot.send_message(uid, f"💬 <b>Ответ от поддержки:</b>\n\n{msg.text}")
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE support_tickets SET answered=1 WHERE user_id=? AND answered=0", (uid,)
            )
            await db.commit()
        await msg.answer(f"✅ Ответ отправлен <code>{uid}</code>.", reply_markup=kb_admin())
    except Exception as e:
        await msg.answer(f"❌ Ошибка: {e}", reply_markup=kb_admin())

# ── MAIN ───────────────────────────────────────────────────────────────────────
async def main():
    await init_db()
    logger.info("Bot started")
    await dp.start_polling(bot, skip_updates=True)

if __name__ == "__main__":
    asyncio.run(main())
