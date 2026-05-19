import asyncio
import aiosqlite
import aiohttp
import logging
import random
import string
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ─── CONFIG ───────────────────────────────────────────────────────────────────
BOT_TOKEN       = "7751296426:AAH1MaAGsH4kM2DfXgMqEcBwuBWSON-1Vww"
OWNER_ID        = 8592184380
FRAGMENT_API    = "9f3c0e12-6a23-42d9-b2b6-b0d0e72b0133"
PREMIUM_CONTACT = "@teqqines"
DB_PATH         = "bot.db"
FRAGMENT_URL    = "https://fragment.com/api"

# ─── WORD BASE (5-6 letter English words) ────────────────────────────────────
WORD_BASE = [
    "stone","blade","flame","frost","ghost","storm","night","light","swift","brave",
    "cloud","steel","eagle","tiger","shark","wolf","bear","hawk","lion","drake",
    "sonic","lunar","solar","pixel","cyber","ultra","hyper","power","turbo","super",
    "blaze","shade","smoke","spark","flash","crash","clash","slash","smash","steam",
    "ocean","river","mount","delta","sigma","alpha","omega","nexus","zenith","prime",
    "force","pulse","surge","boost","drift","glide","shift","twist","grind","climb",
    "raven","falcon","viper","cobra","lynx","panther","bison","moose","crane","heron",
    "ember","amber","onyx","opal","topaz","quartz","flint","slate","chalk","basalt",
    "frost","ice","snow","rain","wind","thunder","bolt","gale","mist","haze",
    "realm","guild","clan","tribe","squad","elite","prime","major","ultra","mega",
    "scout","rider","pilot","racer","boxer","hunter","seeker","keeper","maker","ruler"
]

# ─── TRANSLITERATION VARIANTS ─────────────────────────────────────────────────
VOWEL_SUBS = {
    "a": ["a","4","@","4","aa"],
    "e": ["e","3","ee","eh"],
    "i": ["i","1","y","ii","ie"],
    "o": ["o","0","oo","oh"],
    "u": ["u","uu","uh","v"],
}
CONSONANT_SUBS = {
    "c": ["c","k","ck"],
    "s": ["s","z","ss"],
    "k": ["k","c","ck"],
    "f": ["f","ph"],
    "w": ["w","vv","ww"],
    "y": ["y","ie","i"],
    "n": ["n","nn"],
    "r": ["r","rr"],
    "l": ["l","ll"],
    "t": ["t","tt"],
}

def generate_variants(word: str, count: int = 8) -> list[str]:
    """Generate transliteration variants of a word"""
    variants = set()
    variants.add(word)

    for _ in range(count * 3):
        w = list(word)
        changed = False
        for idx, ch in enumerate(w):
            if ch in VOWEL_SUBS and random.random() < 0.5:
                w[idx] = random.choice(VOWEL_SUBS[ch])
                changed = True
            elif ch in CONSONANT_SUBS and random.random() < 0.3:
                w[idx] = random.choice(CONSONANT_SUBS[ch])
                changed = True
        result = "".join(w)
        if changed and result != word and len(result) >= 4:
            variants.add(result)
        if len(variants) >= count + 1:
            break

    variants.discard(word)
    return list(variants)[:count]

# ─── FRAGMENT API ─────────────────────────────────────────────────────────────
async def fragment_check_username(session: aiohttp.ClientSession, username: str) -> dict:
    """Check if username is available on Fragment"""
    try:
        headers = {
            "Authorization": f"Bearer {FRAGMENT_API}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0"
        }
        # Fragment GraphQL endpoint
        payload = {
            "query": """
                query checkUsername($username: String!) {
                    username(username: $username) {
                        username
                        price { ton usd }
                        auction { minBid { ton usd } endsAt }
                        sold
                        available
                    }
                }
            """,
            "variables": {"username": username}
        }
        async with session.post(
            f"{FRAGMENT_URL}",
            json=payload,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            if resp.status == 200:
                data = await resp.json()
                un = data.get("data", {}).get("username", {})
                if un:
                    return {
                        "username": username,
                        "available": un.get("available", False),
                        "sold": un.get("sold", False),
                        "price_ton": un.get("price", {}).get("ton"),
                        "price_usd": un.get("price", {}).get("usd"),
                        "auction_min": un.get("auction", {}).get("minBid", {}).get("ton"),
                    }
    except Exception as e:
        logger.warning(f"Fragment API error for {username}: {e}")
    return {"username": username, "available": False, "error": True}

async def search_fragment_usernames(
    session: aiohttp.ClientSession,
    query: str,
    count: int = 20,
    no_nft: bool = True,
    only_letters: bool = True,
    length_min: int = 5,
    length_max: int = 6,
) -> list[dict]:
    """Search available usernames on Fragment with filters"""
    try:
        headers = {
            "Authorization": f"Bearer {FRAGMENT_API}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0"
        }
        payload = {
            "query": """
                query searchUsernames($query: String!, $count: Int) {
                    usernames(query: $query, count: $count, filter: AVAILABLE) {
                        username
                        price { ton usd }
                        auction { minBid { ton usd } endsAt }
                        sold
                        available
                        isNft
                    }
                }
            """,
            "variables": {"query": query, "count": count * 3}
        }
        async with session.post(
            f"{FRAGMENT_URL}",
            json=payload,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15)
        ) as resp:
            if resp.status == 200:
                data = await resp.json()
                results = data.get("data", {}).get("usernames", [])
                filtered = []
                for item in results:
                    un = item.get("username", "")
                    if no_nft and item.get("isNft", False):
                        continue
                    if only_letters and not un.replace("_", "").isalpha():
                        continue
                    if not (length_min <= len(un) <= length_max):
                        continue
                    if not item.get("available", False):
                        continue
                    filtered.append({
                        "username": un,
                        "price_ton": item.get("price", {}).get("ton"),
                        "price_usd": item.get("price", {}).get("usd"),
                        "auction_min": item.get("auction", {}).get("minBid", {}).get("ton"),
                    })
                    if len(filtered) >= count:
                        break
                return filtered
    except Exception as e:
        logger.warning(f"Fragment search error: {e}")
    return []

# ─── DATABASE ─────────────────────────────────────────────────────────────────
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id     INTEGER PRIMARY KEY,
                username    TEXT,
                full_name   TEXT,
                joined_at   TEXT,
                is_banned   INTEGER DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS premiums (
                user_id     INTEGER PRIMARY KEY,
                expires_at  TEXT,
                granted_by  INTEGER,
                granted_at  TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS broadcasts (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                text        TEXT,
                sent_at     TEXT,
                sent_by     INTEGER,
                total_sent  INTEGER DEFAULT 0
            )
        """)
        await db.commit()

async def register_user(user_id: int, username: str, full_name: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT OR IGNORE INTO users (user_id, username, full_name, joined_at)
            VALUES (?, ?, ?, ?)
        """, (user_id, username, full_name, datetime.now().isoformat()))
        await db.execute("""
            UPDATE users SET username=?, full_name=? WHERE user_id=?
        """, (username, full_name, user_id))
        await db.commit()

async def get_all_users() -> list[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT user_id FROM users WHERE is_banned=0") as cur:
            rows = await cur.fetchall()
    return [r[0] for r in rows]

async def get_user_count() -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as cur:
            row = await cur.fetchone()
    return row[0] if row else 0

async def set_premium(user_id: int, days: int, granted_by: int):
    expires = (datetime.now() + timedelta(days=days)).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT OR REPLACE INTO premiums (user_id, expires_at, granted_by, granted_at)
            VALUES (?, ?, ?, ?)
        """, (user_id, expires, granted_by, datetime.now().isoformat()))
        await db.commit()

async def check_premium(user_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT expires_at FROM premiums WHERE user_id=?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return False
    return datetime.fromisoformat(row[0]) > datetime.now()

async def get_premium_info(user_id: int) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT expires_at FROM premiums WHERE user_id=?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return None
    expires = datetime.fromisoformat(row[0])
    if expires < datetime.now():
        return None
    return expires.strftime("%d.%m.%Y %H:%M")

async def revoke_premium(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM premiums WHERE user_id=?", (user_id,))
        await db.commit()

async def ban_user(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET is_banned=1 WHERE user_id=?", (user_id,))
        await db.commit()

async def unban_user(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET is_banned=0 WHERE user_id=?", (user_id,))
        await db.commit()

# ─── FSM STATES ───────────────────────────────────────────────────────────────
class SearchStates(StatesGroup):
    waiting_query     = State()
    waiting_filters   = State()

class AdminStates(StatesGroup):
    broadcast_text    = State()
    premium_user_id   = State()
    premium_days      = State()
    revoke_user_id    = State()
    ban_user_id       = State()
    unban_user_id     = State()

# ─── KEYBOARDS ────────────────────────────────────────────────────────────────
def main_menu(is_premium: bool = False) -> ReplyKeyboardMarkup:
    buttons = [
        [KeyboardButton(text="🔍 Поиск тегов"), KeyboardButton(text="🎲 Случайный тег")],
        [KeyboardButton(text="⭐ Премиум"), KeyboardButton(text="👤 Профиль")],
    ]
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

def admin_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")],
        [
            InlineKeyboardButton(text="⭐ Выдать премиум", callback_data="admin_give_premium"),
            InlineKeyboardButton(text="❌ Забрать премиум", callback_data="admin_revoke_premium"),
        ],
        [
            InlineKeyboardButton(text="🚫 Забанить", callback_data="admin_ban"),
            InlineKeyboardButton(text="✅ Разбанить", callback_data="admin_unban"),
        ],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats")],
    ])

def search_filter_kb(
    no_nft: bool = True,
    only_letters: bool = True,
    length: str = "5-6",
    with_variants: bool = True,
) -> InlineKeyboardMarkup:
    nft_icon     = "✅" if no_nft       else "❌"
    letters_icon = "✅" if only_letters else "❌"
    variants_icon = "✅" if with_variants else "❌"

    length_options = ["4","5","6","5-6","4-6","any"]
    next_len = length_options[(length_options.index(length) + 1) % len(length_options)] \
        if length in length_options else "5-6"

    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{nft_icon} Без NFT юзеров",
            callback_data=f"filter_nft_{not no_nft}"
        )],
        [InlineKeyboardButton(
            text=f"{letters_icon} Только буквы (без цифр)",
            callback_data=f"filter_letters_{not only_letters}"
        )],
        [InlineKeyboardButton(
            text=f"📏 Длина: {length} букв",
            callback_data=f"filter_len_{next_len}"
        )],
        [InlineKeyboardButton(
            text=f"{variants_icon} Транслит варианты",
            callback_data=f"filter_variants_{not with_variants}"
        )],
        [InlineKeyboardButton(text="🔍 Искать", callback_data="filter_search")],
    ])

# ─── BOT + DISPATCHER ─────────────────────────────────────────────────────────
bot = Bot(token=BOT_TOKEN)
dp  = Dispatcher(storage=MemoryStorage())

# ─── USER SESSION FILTER STATE ────────────────────────────────────────────────
user_filters: dict[int, dict] = {}

def get_filters(user_id: int) -> dict:
    if user_id not in user_filters:
        user_filters[user_id] = {
            "no_nft":       True,
            "only_letters": True,
            "length":       "5-6",
            "with_variants": True,
            "query":        "",
        }
    return user_filters[user_id]

def parse_length(length: str) -> tuple[int, int]:
    if "-" in length:
        a, b = length.split("-")
        return int(a), int(b)
    if length == "any":
        return 3, 32
    n = int(length)
    return n, n

# ─── FORMAT RESULT ────────────────────────────────────────────────────────────
def format_result(item: dict, idx: int) -> str:
    un = item["username"]
    line = f"{idx}. <code>@{un}</code>"
    if item.get("price_ton"):
        line += f"  💎 {item['price_ton']} TON"
    if item.get("auction_min"):
        line += f"  🔨 от {item['auction_min']} TON"
    return line

# ─── /start ───────────────────────────────────────────────────────────────────
@dp.message(Command("start"))
async def cmd_start(msg: Message):
    await register_user(msg.from_user.id, msg.from_user.username or "", msg.from_user.full_name)
    is_prem = await check_premium(msg.from_user.id)
    prem_badge = " ⭐" if is_prem else ""
    await msg.answer(
        f"👋 Привет, <b>{msg.from_user.first_name}</b>{prem_badge}!\n\n"
        "Я помогу найти свободные Telegram-юзернеймы на Fragment.\n\n"
        "Выбирай действие:",
        reply_markup=main_menu(is_prem),
        parse_mode="HTML"
    )

# ─── /admin ───────────────────────────────────────────────────────────────────
@dp.message(Command("admin"))
async def cmd_admin(msg: Message):
    if msg.from_user.id != OWNER_ID:
        return
    cnt = await get_user_count()
    await msg.answer(
        f"🛠 <b>Панель администратора</b>\n\n👥 Пользователей: <b>{cnt}</b>",
        reply_markup=admin_menu(),
        parse_mode="HTML"
    )

# ─── PROFILE ──────────────────────────────────────────────────────────────────
@dp.message(F.text == "👤 Профиль")
async def show_profile(msg: Message):
    await register_user(msg.from_user.id, msg.from_user.username or "", msg.from_user.full_name)
    is_prem = await check_premium(msg.from_user.id)
    prem_info = await get_premium_info(msg.from_user.id)
    prem_text = f"⭐ Премиум до: <b>{prem_info}</b>" if prem_info else "❌ Без премиума"
    await msg.answer(
        f"👤 <b>Профиль</b>\n\n"
        f"ID: <code>{msg.from_user.id}</code>\n"
        f"Имя: {msg.from_user.full_name}\n"
        f"Юзернейм: @{msg.from_user.username or '—'}\n\n"
        f"{prem_text}",
        parse_mode="HTML"
    )

# ─── PREMIUM INFO ─────────────────────────────────────────────────────────────
@dp.message(F.text == "⭐ Премиум")
async def show_premium(msg: Message):
    is_prem = await check_premium(msg.from_user.id)
    if is_prem:
        prem_info = await get_premium_info(msg.from_user.id)
        await msg.answer(
            f"⭐ У тебя уже есть <b>Премиум</b> до {prem_info}!\n\n"
            "Тебе доступны расширенные фильтры поиска и варианты транслита.",
            parse_mode="HTML"
        )
    else:
        await msg.answer(
            f"⭐ <b>Премиум-подписка</b>\n\n"
            "Что даёт премиум:\n"
            "• Расширенные фильтры поиска\n"
            "• Больше вариантов за запрос\n"
            "• Приоритетный поиск\n"
            "• Транслитерация вариантов\n\n"
            f"Для покупки обращайся: {PREMIUM_CONTACT}",
            parse_mode="HTML"
        )

# ─── SEARCH — ENTER QUERY ─────────────────────────────────────────────────────
@dp.message(F.text == "🔍 Поиск тегов")
async def search_start(msg: Message, state: FSMContext):
    await state.set_state(SearchStates.waiting_query)
    await msg.answer(
        "🔍 Введи слово или часть слова для поиска тегов:\n\n"
        "<i>Пример: wood, fire, shark, night...</i>",
        parse_mode="HTML"
    )

@dp.message(SearchStates.waiting_query)
async def search_got_query(msg: Message, state: FSMContext):
    query = msg.text.strip().lower()
    if not query.isalpha():
        await msg.answer("⚠️ Введи только буквы, без цифр и символов.")
        return
    filters = get_filters(msg.from_user.id)
    filters["query"] = query
    await state.clear()
    await msg.answer(
        f"🔧 <b>Настройки поиска</b> для «{query}»\n\nВыбери фильтры и нажми 🔍 Искать:",
        reply_markup=search_filter_kb(
            no_nft=filters["no_nft"],
            only_letters=filters["only_letters"],
            length=filters["length"],
            with_variants=filters["with_variants"],
        ),
        parse_mode="HTML"
    )

# ─── FILTER CALLBACKS ─────────────────────────────────────────────────────────
@dp.callback_query(F.data.startswith("filter_"))
async def filter_callback(cb: CallbackQuery):
    filters = get_filters(cb.from_user.id)
    data = cb.data

    if data.startswith("filter_nft_"):
        filters["no_nft"] = data.split("_")[2] == "True"
    elif data.startswith("filter_letters_"):
        filters["only_letters"] = data.split("_")[2] == "True"
    elif data.startswith("filter_len_"):
        filters["length"] = data[len("filter_len_"):]
    elif data.startswith("filter_variants_"):
        filters["with_variants"] = data.split("_")[2] == "True"
    elif data == "filter_search":
        await cb.message.edit_reply_markup(reply_markup=None)
        await do_search(cb.message, cb.from_user.id)
        await cb.answer()
        return

    await cb.message.edit_reply_markup(
        reply_markup=search_filter_kb(
            no_nft=filters["no_nft"],
            only_letters=filters["only_letters"],
            length=filters["length"],
            with_variants=filters["with_variants"],
        )
    )
    await cb.answer()

async def do_search(msg: Message, user_id: int):
    filters = get_filters(user_id)
    query   = filters.get("query", "")
    is_prem = await check_premium(user_id)
    lmin, lmax = parse_length(filters["length"])
    count   = 20 if is_prem else 10

    wait = await msg.answer("⏳ Ищу свободные теги на Fragment...")

    async with aiohttp.ClientSession() as session:
        results = await search_fragment_usernames(
            session, query,
            count=count,
            no_nft=filters["no_nft"],
            only_letters=filters["only_letters"],
            length_min=lmin,
            length_max=lmax,
        )

        # Also check transliteration variants
        extra = []
        if filters["with_variants"] and query:
            variants = generate_variants(query, count=6 if is_prem else 3)
            for v in variants:
                if not (lmin <= len(v) <= lmax):
                    continue
                checked = await fragment_check_username(session, v)
                if checked.get("available") and not checked.get("error"):
                    if filters["only_letters"] and not v.replace("_","").isalpha():
                        continue
                    extra.append(checked)

    await bot.delete_message(msg.chat.id, wait.message_id)

    all_results = results + extra
    # Deduplicate
    seen = set()
    deduped = []
    for r in all_results:
        if r["username"] not in seen:
            seen.add(r["username"])
            deduped.append(r)

    if not deduped:
        await msg.answer(
            "😔 По запросу <b>" + query + "</b> ничего не найдено.\n\n"
            "Попробуй другое слово или измени фильтры.",
            parse_mode="HTML"
        )
        return

    lines = [f"✅ <b>Найдено {len(deduped)} свободных тегов</b> по запросу «{query}»:\n"]
    for i, item in enumerate(deduped, 1):
        lines.append(format_result(item, i))
    if is_prem:
        lines.append("\n⭐ <i>Премиум: расширенный поиск активен</i>")

    text = "\n".join(lines)
    if len(text) > 4096:
        text = text[:4090] + "\n..."

    await msg.answer(text, parse_mode="HTML")

# ─── RANDOM TAG ───────────────────────────────────────────────────────────────
@dp.message(F.text == "🎲 Случайный тег")
async def random_tag(msg: Message):
    is_prem = await check_premium(msg.from_user.id)
    wait = await msg.answer("🎲 Ищу случайный свободный тег...")

    word = random.choice(WORD_BASE)
    candidates = [word] + generate_variants(word, count=5)

    async with aiohttp.ClientSession() as session:
        found = []
        for candidate in candidates:
            if not (4 <= len(candidate) <= 8):
                continue
            result = await fragment_check_username(session, candidate)
            if result.get("available") and not result.get("error"):
                found.append(result)
            if len(found) >= (3 if is_prem else 1):
                break

    await bot.delete_message(msg.chat.id, wait.message_id)

    if found:
        lines = [f"🎲 <b>Случайные свободные теги:</b>\n"]
        for i, item in enumerate(found, 1):
            lines.append(format_result(item, i))
        await msg.answer("\n".join(lines), parse_mode="HTML")
    else:
        await msg.answer(
            f"Слово «{word}» занято. Нажми ещё раз 🎲 для другого варианта!"
        )

# ─── ADMIN: BROADCAST ─────────────────────────────────────────────────────────
@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminStates.broadcast_text)
    await cb.message.answer("📢 Введи текст рассылки (поддерживается HTML):")
    await cb.answer()

@dp.message(AdminStates.broadcast_text)
async def admin_broadcast_send(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    await state.clear()
    users = await get_all_users()
    text  = msg.text or msg.caption or ""
    sent  = 0
    failed = 0
    status_msg = await msg.answer(f"📤 Рассылка: 0/{len(users)}...")

    for i, uid in enumerate(users):
        try:
            await bot.send_message(uid, text, parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        if i % 20 == 0:
            try:
                await bot.edit_message_text(
                    f"📤 Рассылка: {i+1}/{len(users)}...",
                    msg.chat.id, status_msg.message_id
                )
            except Exception:
                pass
        await asyncio.sleep(0.05)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO broadcasts (text, sent_at, sent_by, total_sent) VALUES (?,?,?,?)",
            (text, datetime.now().isoformat(), msg.from_user.id, sent)
        )
        await db.commit()

    await bot.edit_message_text(
        f"✅ Рассылка завершена!\n✉️ Отправлено: {sent}\n❌ Ошибок: {failed}",
        msg.chat.id, status_msg.message_id
    )

# ─── ADMIN: GIVE PREMIUM ──────────────────────────────────────────────────────
@dp.callback_query(F.data == "admin_give_premium")
async def admin_give_prem_start(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminStates.premium_user_id)
    await cb.message.answer("⭐ Введи ID пользователя для выдачи премиума:")
    await cb.answer()

@dp.message(AdminStates.premium_user_id)
async def admin_give_prem_id(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        await state.update_data(target_uid=uid)
        await state.set_state(AdminStates.premium_days)
        await msg.answer(f"📅 Сколько дней выдать премиум пользователю <code>{uid}</code>?", parse_mode="HTML")
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.")

@dp.message(AdminStates.premium_days)
async def admin_give_prem_days(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        days = int(msg.text.strip())
        data = await state.get_data()
        uid  = data["target_uid"]
        await set_premium(uid, days, msg.from_user.id)
        await state.clear()
        expires = (datetime.now() + timedelta(days=days)).strftime("%d.%m.%Y")
        await msg.answer(
            f"✅ Премиум выдан!\n👤 ID: <code>{uid}</code>\n📅 Дней: {days}\n⏰ До: {expires}",
            parse_mode="HTML"
        )
        try:
            await bot.send_message(
                uid,
                f"⭐ Тебе выдан <b>Премиум</b> на {days} дней (до {expires})!\n\n"
                "Теперь тебе доступны расширенные фильтры и больше результатов поиска.",
                parse_mode="HTML"
            )
        except Exception:
            pass
    except ValueError:
        await msg.answer("⚠️ Введи число дней.")

# ─── ADMIN: REVOKE PREMIUM ────────────────────────────────────────────────────
@dp.callback_query(F.data == "admin_revoke_premium")
async def admin_revoke_start(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminStates.revoke_user_id)
    await cb.message.answer("❌ Введи ID пользователя для снятия премиума:")
    await cb.answer()

@dp.message(AdminStates.revoke_user_id)
async def admin_revoke_do(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        await revoke_premium(uid)
        await state.clear()
        await msg.answer(f"✅ Премиум снят с пользователя <code>{uid}</code>.", parse_mode="HTML")
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.")

# ─── ADMIN: BAN / UNBAN ───────────────────────────────────────────────────────
@dp.callback_query(F.data == "admin_ban")
async def admin_ban_start(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminStates.ban_user_id)
    await cb.message.answer("🚫 Введи ID пользователя для бана:")
    await cb.answer()

@dp.message(AdminStates.ban_user_id)
async def admin_ban_do(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        await ban_user(uid)
        await state.clear()
        await msg.answer(f"✅ Пользователь <code>{uid}</code> забанен.", parse_mode="HTML")
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.")

@dp.callback_query(F.data == "admin_unban")
async def admin_unban_start(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != OWNER_ID:
        return
    await state.set_state(AdminStates.unban_user_id)
    await cb.message.answer("✅ Введи ID пользователя для разбана:")
    await cb.answer()

@dp.message(AdminStates.unban_user_id)
async def admin_unban_do(msg: Message, state: FSMContext):
    if msg.from_user.id != OWNER_ID:
        return
    try:
        uid = int(msg.text.strip())
        await unban_user(uid)
        await state.clear()
        await msg.answer(f"✅ Пользователь <code>{uid}</code> разбанен.", parse_mode="HTML")
    except ValueError:
        await msg.answer("⚠️ Введи числовой ID.")

# ─── ADMIN: STATS ─────────────────────────────────────────────────────────────
@dp.callback_query(F.data == "admin_stats")
async def admin_stats(cb: CallbackQuery):
    if cb.from_user.id != OWNER_ID:
        return
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM users") as cur:
            total = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM users WHERE is_banned=1") as cur:
            banned = (await cur.fetchone())[0]
        async with db.execute(
            "SELECT COUNT(*) FROM premiums WHERE expires_at > ?",
            (datetime.now().isoformat(),)
        ) as cur:
            prems = (await cur.fetchone())[0]
        async with db.execute("SELECT COUNT(*) FROM broadcasts") as cur:
            bcasts = (await cur.fetchone())[0]

    await cb.message.answer(
        f"📊 <b>Статистика бота</b>\n\n"
        f"👥 Всего пользователей: <b>{total}</b>\n"
        f"⭐ Активных премиумов: <b>{prems}</b>\n"
        f"🚫 Забанено: <b>{banned}</b>\n"
        f"📢 Рассылок отправлено: <b>{bcasts}</b>",
        parse_mode="HTML"
    )
    await cb.answer()

# ─── MAIN ─────────────────────────────────────────────────────────────────────
async def main():
    await init_db()
    logger.info("Bot started")
    await dp.start_polling(bot, skip_updates=True)

if __name__ == "__main__":
    asyncio.run(main())
