import asyncio
import aiosqlite
import aiohttp
import logging
import random
import string
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── CONFIG ─────────────────────────────────────────────────────────────────────
BOT_TOKEN       = "7751296426:AAH1MaAGsH4kM2DfXgMqEcBwuBWSON-1Vww"
OWNER_ID        = 8592184380
FRAGMENT_API    = "9f3c0e12-6a23-42d9-b2b6-b0d0e72b0133"
PREMIUM_CONTACT = "@teqqines"
SUPPORT_CONTACT = "@teqqines"
DB_PATH         = "bot.db"
FREE_DAILY      = 3

# ── WORD BASE ──────────────────────────────────────────────────────────────────
WORDS_5 = [
    "stone","blade","flame","frost","ghost","storm","night","light","swift","brave",
    "cloud","steel","eagle","tiger","shark","bears","hawks","lions","drake","sonic",
    "lunar","solar","pixel","cyber","ultra","hyper","power","turbo","blaze","shade",
    "smoke","spark","flash","crash","clash","slash","smash","steam","ocean","river",
    "delta","sigma","alpha","omega","nexus","force","pulse","surge","boost","drift",
    "glide","shift","twist","grind","climb","raven","viper","cobra","crane","ember",
    "amber","onyx","flint","slate","chalk","realm","guild","scout","rider","pilot",
    "racer","boxer","seeker","maker","ruler","prime","major","brave","crisp","lunar",
    "dense","frank","gloom","haste","ideal","jelly","kneel","lemon","manor","noble",
    "optic","panda","quake","rapid","sharp","tidal","urban","venom","width","xenon",
]
WORDS_6 = [
    "shadow","hunter","falcon","master","silver","golden","frozen","broken","chosen",
    "blazer","trader","raider","sniper","wizard","knight","priest","bishop","archer",
    "ranger","warder","caster","buster","tester","boxter","cosmic","mystic","static",
    "atomic","robotic","exotic","lunatic","frantic","giggle","ripple","bubble","rubble",
    "twitch","glitch","wrench","launch","breach","blazed","chased","erased","graced",
    "placed","traced","phased","glazed","crazed","dazed","hazed","razed","blazed",
    "carbon","weapon","turret","barrel","cannon","mortar","shield","helmet","armour",
    "mirror","bottle","candle","castle","garden","harbor","island","jungle","kennel",
    "ladder","magnet","napkin","oyster","parrot","rabbit","saddle","tablet","urchin",
]

VOWEL_MAP = {
    "a": ["a","4","aa","ah"],
    "e": ["e","3","ee","eh","ie"],
    "i": ["i","1","y","ii"],
    "o": ["o","0","oo","oh"],
    "u": ["u","uu","uh"],
}
CONSONANT_MAP = {
    "s": ["s","z","ss"],
    "k": ["k","c","ck"],
    "c": ["c","k","ck"],
    "w": ["w","vv"],
    "y": ["y","ie"],
    "n": ["n","nn"],
    "r": ["r","rr"],
    "l": ["l","ll"],
    "f": ["f","ph"],
}

def transliterate(word: str, n: int = 6) -> list[str]:
    out = set()
    for _ in range(n * 4):
        w = list(word)
        for idx, ch in enumerate(w):
            if ch in VOWEL_MAP and random.random() < 0.55:
                w[idx] = random.choice(VOWEL_MAP[ch])
            elif ch in CONSONANT_MAP and random.random() < 0.35:
                w[idx] = random.choice(CONSONANT_MAP[ch])
        result = "".join(w)
        if result != word and len(result) >= 4:
            out.add(result)
        if len(out) >= n:
            break
    return list(out)[:n]

# ── FRAGMENT API ───────────────────────────────────────────────────────────────
FRAGMENT_HEADERS = {
    "Authorization": f"Bearer {FRAGMENT_API}",
    "Content-Type": "application/json",
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0",
}

async def check_username(session: aiohttp.ClientSession, username: str) -> bool:
    """Returns True if username is free on Fragment"""
    try:
        payload = {
            "query": """
                query($u:String!){username(username:$u){available sold isNft}}
            """,
            "variables": {"u": username}
        }
        async with session.post(
            "https://fragment.com/api",
            json=payload, headers=FRAGMENT_HEADERS,
            timeout=aiohttp.ClientTimeout(total=8)
        ) as r:
            if r.status != 200:
                return False
            data = await r.json()
            un = (data.get("data") or {}).get("username") or {}
            return bool(un.get("available")) and not un.get("sold") and not un.get("isNft")
    except Exception as e:
        logger.debug(f"check {username}: {e}")
        return False

async def get_price(session: aiohttp.ClientSession, username: str) -> str:
    try:
        payload = {
            "query": """
                query($u:String!){username(username:$u){
                    price{ton usd} auction{minBid{ton}}
                }}
            """,
            "variables": {"u": username}
        }
        async with session.post(
            "https://fragment.com/api",
            json=payload, headers=FRAGMENT_HEADERS,
            timeout=aiohttp.ClientTimeout(total=8)
        ) as r:
            data = await r.json()
            un = (data.get("data") or {}).get("username") or {}
            p = un.get("price", {}) or {}
            a = (un.get("auction") or {}).get("minBid") or {}
            ton = p.get("ton") or a.get("ton")
            usd = p.get("usd")
            if ton and usd:
                return f"💎 {ton} TON (~${usd})"
            if ton:
                return f"💎 {ton} TON"
            return ""
    except Exception:
        return ""

async def find_free_usernames(
    mode: str,       # "5", "6", "trap"  (trap = трудночитаемый транслит)
    count: int = 5,
) -> list[dict]:
    """
    Randomly generates and checks usernames until `count` free ones found.
    mode: "5" -> 5 letters, "6" -> 6 letters, "trap" -> transliterated variants
    """
    results = []
    attempts = 0
    max_attempts = 120

    # build candidate pool
    async with aiohttp.ClientSession() as session:
        while len(results) < count and attempts < max_attempts:
            attempts += 1

            if mode == "5":
                word = random.choice(WORDS_5)
                candidates = [word] + transliterate(word, 3)
                candidates = [w for w in candidates if len(w) == 5 and w.isalpha()]
            elif mode == "6":
                word = random.choice(WORDS_6)
                candidates = [word] + transliterate(word, 3)
                candidates = [w for w in candidates if len(w) == 6 and w.isalpha()]
            else:  # trap — mix lengths, translits allowed to have digits
                base = random.choice(WORDS_5 + WORDS_6)
                candidates = transliterate(base, 5)
                candidates = [w for w in candidates if 4 <= len(w) <= 7]

            random.shuffle(candidates)
            for candidate in candidates:
                if len(results) >= count:
                    break
                ok = await check_username(session, candidate)
                if ok:
                    price = await get_price(session, candidate)
                    results.append({"username": candidate, "price": price})
                await asyncio.sleep(0.3)

    return results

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
        async with db.execute(
            "SELECT expires_at FROM premiums WHERE user_id=?", (uid,)
        ) as c:
            r = await c.fetchone()
    return bool(r and datetime.fromisoformat(r[0]) > datetime.now())

async def premium_until(uid: int) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT expires_at FROM premiums WHERE user_id=?", (uid,)
        ) as c:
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
            "SELECT count FROM daily_usage WHERE user_id=? AND date=?", (uid, today)
        ) as c:
            r = await c.fetchone()
    return r[0] if r else 0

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
    reply_uid    = State()

# ── KEYBOARDS ──────────────────────────────────────────────────────────────────
def kb_main() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 Поиск тегов", callback_data="menu_search")],
        [
            InlineKeyboardButton(text="⭐ Премиум",   callback_data="menu_premium"),
            InlineKeyboardButton(text="🆘 Поддержка", callback_data="menu_support"),
        ],
        [InlineKeyboardButton(text="👤 Профиль",    callback_data="menu_profile")],
    ])

def kb_search_type() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="5️⃣  5 букв",          callback_data="search_5")],
        [InlineKeyboardButton(text="6️⃣  6 букв",          callback_data="search_6")],
        [InlineKeyboardButton(text="🪤  Ловушка (транслит)", callback_data="search_trap")],
        [InlineKeyboardButton(text="◀️ Назад",             callback_data="back_main")],
    ])

def kb_back_main() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 Искать ещё",  callback_data="menu_search")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_main")],
    ])

def kb_admin() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Рассылка",         callback_data="adm_broadcast")],
        [
            InlineKeyboardButton(text="⭐ Выдать премиум", callback_data="adm_give_prem"),
            InlineKeyboardButton(text="❌ Снять премиум",  callback_data="adm_revoke_prem"),
        ],
        [
            InlineKeyboardButton(text="🚫 Забанить",  callback_data="adm_ban"),
            InlineKeyboardButton(text="✅ Разбанить",  callback_data="adm_unban"),
        ],
        [InlineKeyboardButton(text="📊 Статистика",  callback_data="adm_stats")],
        [InlineKeyboardButton(text="💬 Тикеты",      callback_data="adm_tickets")],
    ])

def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="adm_cancel")]
    ])

# ── BOT + DP ───────────────────────────────────────────────────────────────────
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp  = Dispatcher(storage=MemoryStorage())

# ── HELPERS ────────────────────────────────────────────────────────────────────
MAIN_TEXT = (
    "🏠 <b>Главное меню</b>\n\n"
    "Я нахожу свободные Telegram-юзернеймы на Fragment.\n"
    "Выбери действие:"
)

async def send_main(target, text=MAIN_TEXT):
    if isinstance(target, Message):
        await target.answer(text, reply_markup=kb_main())
    elif isinstance(target, CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=kb_main())
        except Exception:
            await target.message.answer(text, reply_markup=kb_main())

# ── /start ─────────────────────────────────────────────────────────────────────
@dp.message(Command("start"))
async def cmd_start(msg: Message):
    await reg(msg.from_user.id, msg.from_user.username or "", msg.from_user.full_name)
    if await is_banned(msg.from_user.id):
        await msg.answer("🚫 Ты заблокирован.")
        return
    await send_main(msg, f"👋 Привет, <b>{msg.from_user.first_name}</b>!\n\n" + MAIN_TEXT[MAIN_TEXT.index("\n"):])

# ── /admin ─────────────────────────────────────────────────────────────────────
@dp.message(Command("admin"))
async def cmd_admin(msg: Message):
    if msg.from_user.id != OWNER_ID:
        return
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
    await send_main(cb)
    await cb.answer()

# ── MAIN MENU CALLBACKS ────────────────────────────────────────────────────────
@dp.callback_query(F.data == "menu_search")
async def menu_search(cb: CallbackQuery):
    uid = cb.from_user.id
    prem = await is_premium(uid)
    used = await daily_count(uid)
    limit = FREE_DAILY

    if not prem and used >= limit:
        await cb.message.edit_text(
            f"⛔ <b>Лимит исчерпан</b>\n\n"
            f"Бесплатно доступно {limit} поиска в день.\n"
            f"Ты уже использовал все {limit}.\n\n"
            f"Обнови лимит с ⭐ Премиумом или возвращайся завтра!",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⭐ Купить Премиум", callback_data="menu_premium")],
                [InlineKeyboardButton(text="🏠 Главное меню",   callback_data="back_main")],
            ])
        )
        await cb.answer()
        return

    left = "∞" if prem else str(limit - used)
    await cb.message.edit_text(
        f"🔍 <b>Поиск свободных тегов</b>\n\n"
        f"Остаток поисков сегодня: <b>{left}</b>\n\n"
        "Выбери формат тега:",
        reply_markup=kb_search_type()
    )
    await cb.answer()

@dp.callback_query(F.data.in_({"search_5", "search_6", "search_trap"}))
async def do_search(cb: CallbackQuery):
    uid  = cb.from_user.id
    prem = await is_premium(uid)
    mode = cb.data.replace("search_", "")
    count = 5 if prem else 3

    labels = {"5": "5 букв", "6": "6 букв", "trap": "Ловушка (транслит)"}
    await cb.message.edit_text(
        f"⏳ Ищу свободные теги «{labels[mode]}»...\n<i>Проверяю Fragment, подожди</i>",
    )
    await cb.answer()

    results = await find_free_usernames(mode, count=count)
    await inc_daily(uid)

    if not results:
        await cb.message.edit_text(
            "😔 Fragment API не ответил. Попробуй ещё раз.",
            reply_markup=kb_back_main()
        )
        return

    lines = [f"✅ <b>Найдено {len(results)} свободных тегов:</b>\n"]
    for r in results:
        price_str = f"  {r['price']}" if r["price"] else ""
        lines.append(f"• <code>@{r['username']}</code>{price_str}")
    lines.append(f"\n🔗 Купить на <a href='https://fragment.com'>Fragment</a>")

    if not prem:
        used = await daily_count(uid)
        left = max(0, FREE_DAILY - used)
        lines.append(f"\n💡 Осталось бесплатных поисков сегодня: <b>{left}</b>")

    await cb.message.edit_text(
        "\n".join(lines),
        reply_markup=kb_back_main(),
        disable_web_page_preview=True
    )

@dp.callback_query(F.data == "menu_profile")
async def menu_profile(cb: CallbackQuery):
    uid  = cb.from_user.id
    prem = await is_premium(uid)
    prem_until_str = await premium_until(uid)
    used = await daily_count(uid)
    left = "∞" if prem else str(max(0, FREE_DAILY - used))

    prem_text = (
        f"⭐ Премиум до: <b>{prem_until_str}</b>" if prem_until_str
        else "❌ Без премиума"
    )
    await cb.message.edit_text(
        f"👤 <b>Профиль</b>\n\n"
        f"ID: <code>{uid}</code>\n"
        f"Имя: {cb.from_user.full_name}\n"
        f"Юзернейм: @{cb.from_user.username or '—'}\n\n"
        f"{prem_text}\n"
        f"🔍 Поисков сегодня: <b>{used}</b> (осталось: {left})",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="back_main")]
        ])
    )
    await cb.answer()

@dp.callback_query(F.data == "menu_premium")
async def menu_premium(cb: CallbackQuery):
    prem = await is_premium(cb.from_user.id)
    prem_until_str = await premium_until(cb.from_user.id)
    if prem:
        text = (
            f"⭐ <b>У тебя есть Премиум</b>\n\n"
            f"Действует до: <b>{prem_until_str}</b>\n\n"
            "Что даёт Премиум:\n"
            "• Безлимитные поиски каждый день\n"
            "• 5 результатов вместо 3\n"
            "• Приоритетная поддержка"
        )
    else:
        text = (
            "⭐ <b>Премиум-подписка</b>\n\n"
            "Что даёт Премиум:\n"
            "• Безлимитные поиски каждый день\n"
            "• 5 результатов вместо 3\n"
            "• Приоритетная поддержка\n\n"
            f"Для покупки: {PREMIUM_CONTACT}"
        )
    await cb.message.edit_text(
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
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
    await cb.message.edit_text(
        "🆘 <b>Поддержка</b>\n\n"
        "Напиши свой вопрос или проблему — мы ответим как можно скорее.\n\n"
        "<i>Или нажми Отмена, чтобы вернуться.</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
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
        f"✅ <b>Обращение #{ticket_id} принято!</b>\n\n"
        "Мы свяжемся с тобой в ближайшее время.",
        reply_markup=kb_back_main()
    )
    try:
        await bot.send_message(
            OWNER_ID,
            f"💬 <b>Новый тикет #{ticket_id}</b>\n\n"
            f"От: @{uname} (<code>{uid}</code>)\n\n"
            f"{msg.text}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text=f"✉️ Ответить #{ticket_id}",
                    callback_data=f"adm_reply_{uid}"
                )]
            ])
        )
    except Exception:
        pass

# ── ADMIN CALLBACKS ────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "adm_cancel")
async def adm_cancel(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.clear()
    await cb.message.answer("❌ Отменено.", reply_markup=kb_admin())
    await cb.answer()

@dp.callback_query(F.data == "adm_stats")
async def adm_stats(cb: CallbackQuery):
    if cb.from_user.id != OWNER_ID:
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

@dp.callback_query(F.data == "adm_broadcast")
async def adm_broadcast(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(Admin.broadcast)
    await cb.message.answer("📢 Введи текст рассылки (поддерживается HTML):", reply_markup=kb_cancel())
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
            await bot.send_message(uid, text, parse_mode="HTML")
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

@dp.callback_query(F.data == "adm_give_prem")
async def adm_give_prem(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(Admin.prem_uid)
    await cb.message.answer("⭐ Введи ID пользователя:", reply_markup=kb_cancel())
    await cb.answer()

@dp.message(Admin.prem_uid)
async def adm_prem_uid(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        await state.update_data(prem_uid=uid)
        await state.set_state(Admin.prem_days)
        await msg.answer(f"📅 Сколько дней премиума для <code>{uid}</code>?", reply_markup=kb_cancel())
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.", reply_markup=kb_cancel())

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
                f"Действует до: <b>{exp}</b>\n\n"
                "Теперь у тебя безлимитные поиски и больше результатов!",
            )
        except Exception:
            pass
    except ValueError:
        await msg.answer("⚠️ Введи число дней.", reply_markup=kb_cancel())

@dp.callback_query(F.data == "adm_revoke_prem")
async def adm_revoke_prem(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(Admin.revoke_uid)
    await cb.message.answer("❌ Введи ID пользователя для снятия премиума:", reply_markup=kb_cancel())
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
        await msg.answer("⚠️ Введи числовой ID.", reply_markup=kb_cancel())

@dp.callback_query(F.data == "adm_ban")
async def adm_ban(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(Admin.ban_uid)
    await cb.message.answer("🚫 Введи ID для бана:", reply_markup=kb_cancel())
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
        await msg.answer("⚠️ Введи числовой ID.", reply_markup=kb_cancel())

@dp.callback_query(F.data == "adm_unban")
async def adm_unban(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(Admin.unban_uid)
    await cb.message.answer("✅ Введи ID для разбана:", reply_markup=kb_cancel())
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
        await msg.answer("⚠️ Введи числовой ID.", reply_markup=kb_cancel())

# ── ADMIN: REPLY TO TICKET ─────────────────────────────────────────────────────
@dp.callback_query(F.data.startswith("adm_reply_"))
async def adm_reply_start(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    uid = int(cb.data.split("_")[2])
    await state.set_state(Admin.reply_ticket)
    await state.update_data(reply_uid=uid)
    await cb.message.answer(
        f"✉️ Введи ответ для <code>{uid}</code>:",
        reply_markup=kb_cancel()
    )
    await cb.answer()

@dp.callback_query(F.data == "adm_tickets")
async def adm_tickets(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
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

@dp.message(Admin.reply_ticket)
async def adm_reply_send(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    data = await state.get_data()
    uid  = data["reply_uid"]
    await state.clear()
    try:
        await bot.send_message(
            uid,
            f"💬 <b>Ответ от поддержки:</b>\n\n{msg.text}"
        )
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "UPDATE support_tickets SET answered=1 WHERE user_id=? AND answered=0",
                (uid,)
            )
            await db.commit()
        await msg.answer(f"✅ Ответ отправлен пользователю <code>{uid}</code>.", reply_markup=kb_admin())
    except Exception as e:
        await msg.answer(f"❌ Не удалось отправить: {e}", reply_markup=kb_admin())

# ── MAIN ───────────────────────────────────────────────────────────────────────
async def main():
    await init_db()
    logger.info("Bot started")
    await dp.start_polling(bot, skip_updates=True)

if __name__ == "__main__":
    asyncio.run(main())
