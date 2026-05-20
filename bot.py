import sqlite3
import datetime
from datetime import timedelta
import re
import asyncio

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes, ChatMemberHandler
from telegram.constants import ParseMode
from telegram.error import TelegramError, BadRequest

# ========== КОНФИГ ==========
TOKEN = "8717481362:AAGQ9g2POOiKR4gJKZ2FNdHytbl5fyemoZ8"
ADMIN_ID = 8592184380
DB_NAME = "moderation.db"
MAX_WARNS = 3
AUTO_DELETE_DELAY = 35  # секунд, через сколько бот сам удаляет свои сообщения

# ========== ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ ДЛЯ УПРАВЛЕНИЯ ИЗ ЛС ==========
current_chat = {}  # user_id → chat_id (для работы команд в личке)

# ========== БАЗА ДАННЫХ ==========
def init_db():
    conn = sqlite3.connect(DB_NAME, timeout=15)
    c = conn.cursor()
    
    c.execute('''CREATE TABLE IF NOT EXISTS chats (
        chat_id INTEGER PRIMARY KEY,
        title TEXT,
        type TEXT,
        added_at TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS warnings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER,
        user_id INTEGER,
        count INTEGER DEFAULT 1,
        last_reason TEXT,
        updated_at TEXT,
        UNIQUE(chat_id, user_id)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS bans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER,
        user_id INTEGER,
        reason TEXT,
        banned_at TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS reputation (
        chat_id INTEGER,
        user_id INTEGER,
        rep INTEGER DEFAULT 0,
        UNIQUE(chat_id, user_id)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS chat_settings (
        chat_id INTEGER PRIMARY KEY,
        anti_spam_enabled INTEGER DEFAULT 0
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS global_admins (
        user_id INTEGER PRIMARY KEY
    )''')
    
    conn.commit()
    conn.close()

init_db()

# ========== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==========
def add_chat(chat_id, title, chat_type):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute('INSERT OR IGNORE INTO chats (chat_id, title, type, added_at) VALUES (?, ?, ?, ?)',
              (chat_id, title or "Без названия", chat_type, now))
    c.execute('INSERT OR IGNORE INTO chat_settings (chat_id) VALUES (?)', (chat_id,))
    conn.commit()
    conn.close()

def add_warning(chat_id, user_id, reason=""):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute('''INSERT INTO warnings (chat_id, user_id, count, last_reason, updated_at) 
                 VALUES (?, ?, 1, ?, ?)
                 ON CONFLICT(chat_id, user_id) DO UPDATE SET 
                 count = count + 1, last_reason = ?, updated_at = ?''',
              (chat_id, user_id, reason, now, reason, now))
    conn.commit()
    count = c.execute('SELECT count FROM warnings WHERE chat_id = ? AND user_id = ?', (chat_id, user_id)).fetchone()[0]
    conn.close()
    return count

def get_user_warnings(chat_id, user_id):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    row = c.execute('SELECT count, last_reason, updated_at FROM warnings WHERE chat_id=? AND user_id=?', 
                    (chat_id, user_id)).fetchone()
    conn.close()
    return (row[0], row[1], row[2]) if row else (0, "", "")

def reset_warnings(chat_id, user_id):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    c.execute('DELETE FROM warnings WHERE chat_id=? AND user_id=?', (chat_id, user_id))
    conn.commit()
    conn.close()

def log_ban(chat_id, user_id, reason):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute('INSERT INTO bans (chat_id, user_id, reason, banned_at) VALUES (?, ?, ?, ?)',
              (chat_id, user_id, reason, now))
    conn.commit()
    conn.close()

def get_chat_stats(chat_id):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    warns = c.execute('SELECT COUNT(*) FROM warnings WHERE chat_id=?', (chat_id,)).fetchone()[0]
    bans = c.execute('SELECT COUNT(*) FROM bans WHERE chat_id=?', (chat_id,)).fetchone()[0]
    conn.close()
    return warns, bans

def change_reputation(chat_id, user_id, delta):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    c.execute('''INSERT INTO reputation (chat_id, user_id, rep) VALUES (?, ?, ?)
                 ON CONFLICT(chat_id, user_id) DO UPDATE SET rep = rep + ?''',
              (chat_id, user_id, delta, delta))
    rep = c.execute('SELECT rep FROM reputation WHERE chat_id=? AND user_id=?', (chat_id, user_id)).fetchone()[0]
    conn.commit()
    conn.close()
    return rep

def get_reputation(chat_id, user_id):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    row = c.execute('SELECT rep FROM reputation WHERE chat_id=? AND user_id=?', (chat_id, user_id)).fetchone()
    conn.close()
    return row[0] if row else 0

def is_anti_spam_enabled(chat_id):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    row = c.execute('SELECT anti_spam_enabled FROM chat_settings WHERE chat_id=?', (chat_id,)).fetchone()
    conn.close()
    return bool(row[0]) if row else False

def toggle_anti_spam(chat_id):
    current = is_anti_spam_enabled(chat_id)
    new_value = 0 if current else 1
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    c.execute('UPDATE chat_settings SET anti_spam_enabled=? WHERE chat_id=?', (new_value, chat_id))
    conn.commit()
    conn.close()
    return not current

def is_global_admin(user_id):
    if user_id == ADMIN_ID:
        return True
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    row = c.execute('SELECT 1 FROM global_admins WHERE user_id=?', (user_id,)).fetchone()
    conn.close()
    return bool(row)

def add_global_admin(user_id):
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    c.execute('INSERT OR IGNORE INTO global_admins (user_id) VALUES (?)', (user_id,))
    conn.commit()
    conn.close()

def get_all_chats():
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    chats = c.execute('SELECT chat_id, title FROM chats ORDER BY added_at DESC').fetchall()
    conn.close()
    return chats

# ========== АВТОУДАЛЕНИЕ СООБЩЕНИЙ БОТА ==========
async def delete_after(message, delay=AUTO_DELETE_DELAY):
    if not message:
        return
    await asyncio.sleep(delay)
    try:
        await message.delete()
    except:
        pass

# ========== ПРОВЕРКА АДМИНА ==========
async def is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id: int = None) -> bool:
    user_id = update.effective_user.id
    if is_global_admin(user_id):
        return True
    if chat_id is None:
        chat_id = update.effective_chat.id
    if update.effective_chat.type == "private" and chat_id:
        # Для ЛС проверяем админство в выбранном чате
        try:
            admins = await context.bot.get_chat_administrators(chat_id)
            return any(admin.user.id == user_id for admin in admins)
        except:
            return False
    try:
        admins = await context.bot.get_chat_administrators(update.effective_chat.id)
        return any(admin.user.id == user_id for admin in admins)
    except:
        return False

# ========== ПОЛУЧЕНИЕ ЦЕЛИ (работает и в группе, и в ЛС) ==========
async def get_target_user(update: Update, context: ContextTypes.DEFAULT_TYPE, target_chat_id=None):
    if target_chat_id is None:
        target_chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    
    if not target_chat_id:
        await update.message.reply_text("❌ Сначала выберите чат командой /chats → выберите чат")
        return None

    if update.message.reply_to_message:
        return update.message.reply_to_message.from_user

    if context.args:
        arg = context.args[0]
        try:
            user_id = int(arg)
            member = await context.bot.get_chat_member(target_chat_id, user_id)
            return member.user
        except ValueError:
            username = arg.lstrip('@')
            try:
                member = await context.bot.get_chat_member(target_chat_id, f"@{username}")
                return member.user
            except:
                await update.message.reply_text("❌ Пользователь не найден в выбранном чате.")
                return None
        except TelegramError as e:
            await update.message.reply_text(f"❌ Ошибка: {e.message}")
            return None

    await update.message.reply_text("❌ Ответьте на сообщение или укажите @username / ID")
    return None

# ========== КОМАНДЫ ==========
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if chat.type != "private":
        add_chat(chat.id, chat.title, chat.type)
        msg = await update.message.reply_text(
            "👋 **Бот модерации запущен!**\n\n"
            "Используйте `/help` — список команд\n"
            "`/admin` — админ-панель",
            parse_mode=ParseMode.MARKDOWN
        )
        asyncio.create_task(delete_after(msg))
    else:
        msg = await update.message.reply_text(
            "🤖 **Бот модерации**\n\n"
            "Теперь вы можете управлять **всеми** чатами прямо из ЛС!\n"
            "Команда /chats — список ваших чатов",
            parse_mode=ParseMode.MARKDOWN
        )
        asyncio.create_task(delete_after(msg))

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "🛡️ **Полная справка модератора**\n\n"
        "**В группе и в ЛС работают:**\n"
        "• `/ban` [причина] — бан\n"
        "• `/kick` — кик\n"
        "• `/mute` [минуты] — мут\n"
        "• `/warn` [причина] — варн\n"
        "• `/unwarn` — снять варны\n"
        "• `/warnings` — посмотреть варны\n"
        "• `/userinfo` — информация + репутация\n"
        "• `/del` — удалить сообщение (в ответ)\n"
        "• `/purge <число>` — очистка\n"
        "• `/pin` / `/unpin` — закрепить/открепить\n"
        "• `/promote` / `/demote` — повысить/понизить админа\n"
        "• `/chatinfo` — информация о чате\n"
        "• `/leave` — бот выходит из чата\n\n"
        "**Только в ЛС:**\n"
        "• `/chats` — список чатов\n"
        "• `/select <ID>` — выбрать чат\n"
        "• `/current` — какой чат выбран\n"
        "• `/report` — жалоба админам (в ответ)\n"
        "• `/mywarns` — мои варны\n\n"
        "+ / - в ответ — изменить репутацию (только админы)"
    )
    msg = await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)
    asyncio.create_task(delete_after(msg))

# ========== ОСНОВНЫЕ МОДЕРАЦИОННЫЕ КОМАНДЫ (работают везде) ==========
async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target or target.id == update.effective_user.id:
        return
    
    reason = ' '.join(context.args[1:]) if context.args and len(context.args) > 1 else "Без причины"
    try:
        await context.bot.ban_chat_member(chat_id, target.id)
        log_ban(chat_id, target.id, reason)
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔓 Разбанить", callback_data=f"unban_{target.id}_{chat_id}")]])
        msg = await update.message.reply_text(
            f"✅ **{target.mention_html()} забанен**\n📝 Причина: {reason}",
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard
        )
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка бана: {str(e)}")

async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target:
        return
    try:
        await context.bot.unban_chat_member(chat_id, target.id)
        msg = await update.message.reply_text(f"✅ {target.mention_html()} разбанен", parse_mode=ParseMode.HTML)
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def kick_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target or target.id == update.effective_user.id:
        return
    try:
        await context.bot.ban_chat_member(chat_id, target.id)
        await context.bot.unban_chat_member(chat_id, target.id)
        msg = await update.message.reply_text(f"👢 {target.mention_html()} кикнут!", parse_mode=ParseMode.HTML)
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка кика: {str(e)}")

async def mute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target or target.id == update.effective_user.id:
        return
    minutes = 60
    if context.args and len(context.args) > 1:
        try:
            minutes = int(context.args[1])
        except:
            pass
    until_date = datetime.datetime.now() + timedelta(minutes=minutes)
    try:
        await context.bot.restrict_chat_member(
            chat_id, target.id,
            permissions={"can_send_messages": False},
            until_date=until_date
        )
        msg = await update.message.reply_text(
            f"🔇 {target.mention_html()} замучен на **{minutes} минут**",
            parse_mode=ParseMode.HTML
        )
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка мута: {str(e)}")

async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target:
        return
    try:
        await context.bot.restrict_chat_member(
            chat_id, target.id,
            permissions={
                "can_send_messages": True,
                "can_send_media_messages": True,
                "can_send_other_messages": True,
                "can_add_web_page_previews": True
            }
        )
        msg = await update.message.reply_text(f"✅ {target.mention_html()} размучен", parse_mode=ParseMode.HTML)
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target or target.id == update.effective_user.id:
        return
    reason = ' '.join(context.args[1:]) if context.args and len(context.args) > 1 else "Без причины"
    new_count = add_warning(chat_id, target.id, reason)
    msg = await update.message.reply_text(
        f"⚠️ {target.mention_html()} получил предупреждение!\n"
        f"📊 Варнов: **{new_count}**/{MAX_WARNS}\n📝 Причина: {reason}",
        parse_mode=ParseMode.HTML
    )
    asyncio.create_task(delete_after(msg))
    if new_count >= MAX_WARNS:
        try:
            await context.bot.ban_chat_member(chat_id, target.id)
            log_ban(chat_id, target.id, f"Авто-бан после {new_count} варнов")
            await update.message.reply_text(f"🚫 Авто-бан после {new_count} предупреждений!")
        except:
            pass

async def unwarn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target:
        return
    reset_warnings(chat_id, target.id)
    msg = await update.message.reply_text(f"✅ Варны сняты с {target.mention_html()}", parse_mode=ParseMode.HTML)
    asyncio.create_task(delete_after(msg))

async def warnings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target:
        return
    count, reason, _ = get_user_warnings(chat_id, target.id)
    rep = get_reputation(chat_id, target.id)
    text = f"✅ {target.mention_html()} — чистая репутация\n⭐ Репутация: **{rep}**" if count == 0 else \
           f"⚠️ {target.mention_html()}\n📊 Варнов: **{count}**/{MAX_WARNS}\n⭐ Репутация: **{rep}**\n📝 Причина: {reason or '—'}"
    msg = await update.message.reply_text(text, parse_mode=ParseMode.HTML)
    asyncio.create_task(delete_after(msg))

async def userinfo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target:
        return
    try:
        member = await context.bot.get_chat_member(chat_id, target.id)
        rep = get_reputation(chat_id, target.id)
        warn_count, _, _ = get_user_warnings(chat_id, target.id)
        text = (
            f"👤 **{target.full_name}**\n\n"
            f"• Username: @{target.username or 'нет'}\n"
            f"• ID: `{target.id}`\n"
            f"• Статус: {member.status}\n"
            f"• Репутация: **{rep}**\n"
            f"• Варнов: **{warn_count}**/{MAX_WARNS}"
        )
        msg = await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def del_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ Ответьте на сообщение")
        return
    try:
        await update.message.reply_to_message.delete()
        await update.message.delete()
    except:
        pass

async def purge_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    if not context.args:
        await update.message.reply_text("❌ Укажите число: /purge 10")
        return
    try:
        count = min(int(context.args[0]), 100)
        messages = []
        async for msg in context.bot.get_chat_history(chat_id, limit=count + 1):
            messages.append(msg.message_id)
        await context.bot.delete_messages(chat_id, messages)
        msg = await update.message.reply_text(f"✅ Удалено {count} сообщений")
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def pin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ Ответьте на сообщение")
        return
    try:
        await update.message.reply_to_message.pin(disable_notification=True)
        msg = await update.message.reply_text("📌 Сообщение закреплено")
        asyncio.create_task(delete_after(msg))
    except:
        await update.message.reply_text("❌ Не удалось закрепить")

async def unpin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    try:
        await context.bot.unpin_all_chat_messages(chat_id)
        msg = await update.message.reply_text("📌 Все сообщения откреплены")
        asyncio.create_task(delete_after(msg))
    except:
        await update.message.reply_text("❌ Ошибка")

async def promote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target:
        return
    try:
        await context.bot.promote_chat_member(chat_id, target.id, can_change_info=True, can_delete_messages=True,
                                              can_invite_users=True, can_restrict_members=True,
                                              can_pin_messages=True, can_manage_video_chats=True)
        msg = await update.message.reply_text(f"✅ {target.mention_html()} повышен до администратора", parse_mode=ParseMode.HTML)
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def demote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context, chat_id)
    if not target:
        return
    try:
        await context.bot.promote_chat_member(chat_id, target.id, can_change_info=False, can_delete_messages=False,
                                              can_invite_users=False, can_restrict_members=False,
                                              can_pin_messages=False, can_manage_video_chats=False)
        msg = await update.message.reply_text(f"✅ {target.mention_html()} понижен", parse_mode=ParseMode.HTML)
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def chatinfo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not await is_admin(update, context, chat_id):
        await update.message.reply_text("❌ Только администраторы!")
        return
    try:
        chat = await context.bot.get_chat(chat_id)
        warns, bans = get_chat_stats(chat_id)
        text = (
            f"📋 **Информация о чате**\n\n"
            f"Название: {chat.title or '—'}\n"
            f"ID: `{chat_id}`\n"
            f"Тип: {chat.type}\n"
            f"Участников: {await context.bot.get_chat_member_count(chat_id)}\n"
            f"Варнов: {warns}\n"
            f"Банов: {bans}"
        )
        msg = await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)
        asyncio.create_task(delete_after(msg))
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def leave_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_global_admin(update.effective_user.id):
        await update.message.reply_text("❌ Только владелец бота может использовать эту команду!")
        return
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not chat_id:
        await update.message.reply_text("❌ Выберите чат (/chats)")
        return
    try:
        await context.bot.leave_chat(chat_id)
        await update.message.reply_text("✅ Бот вышел из чата")
        if update.effective_user.id in current_chat:
            del current_chat[update.effective_user.id]
    except:
        await update.message.reply_text("❌ Не удалось выйти")

async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    if not context.args:
        await update.message.reply_text("❌ Напишите текст рассылки")
        return
    text = ' '.join(context.args)
    chats = get_all_chats()
    sent = 0
    for chat_id, _ in chats:
        try:
            await context.bot.send_message(chat_id, f"📢 **Рассылка от владельца бота**\n\n{text}", parse_mode=ParseMode.MARKDOWN)
            sent += 1
        except:
            pass
    await update.message.reply_text(f"✅ Рассылка отправлена в {sent} чатов")

# ========== РЕПУТАЦИЯ (+ / -) ==========
async def reputation_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private":
        return
    if not update.message.reply_to_message:
        return
    text = update.message.text.strip()
    if text not in ["+", "-", "➕", "➖"]:
        return
    if not await is_admin(update, context):
        return
    target = update.message.reply_to_message.from_user
    if target.id == update.effective_user.id:
        await update.message.reply_text("❌ Нельзя себе")
        return
    delta = 1 if text in ["+", "➕"] else -1
    new_rep = change_reputation(update.effective_chat.id, target.id, delta)
    sign = "🟢 +1" if delta > 0 else "🔴 -1"
    msg = await update.message.reply_text(
        f"{sign} Репутация {target.mention_html()}: **{new_rep}**",
        parse_mode=ParseMode.HTML
    )
    asyncio.create_task(delete_after(msg))

# ========== АНТИСПАМ ==========
async def anti_spam_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private" or not is_anti_spam_enabled(update.effective_chat.id):
        return
    text = update.message.text or ""
    if re.search(r'https?://|t\.me/', text, re.IGNORECASE):
        try:
            await update.message.delete()
            msg = await update.message.reply_text(
                f"🚫 {update.effective_user.mention_html()}, ссылки запрещены!",
                parse_mode=ParseMode.HTML
            )
            asyncio.create_task(delete_after(msg))
        except:
            pass

# ========== АДМИН-ПАНЕЛЬ И КНОПКИ ==========
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    chat_id = update.effective_chat.id
    anti_spam = "✅ Вкл" if is_anti_spam_enabled(chat_id) else "❌ Выкл"
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Статистика", callback_data="admin_stats")],
        [InlineKeyboardButton("⚠️ Предупреждённые", callback_data="admin_warn_list")],
        [InlineKeyboardButton("🚫 Забаненные", callback_data="admin_ban_list")],
        [InlineKeyboardButton(f"🛡️ Антиспам: {anti_spam}", callback_data="toggle_antispam")],
        [InlineKeyboardButton("👑 Глобальный админ", callback_data="make_global_admin")],
        [InlineKeyboardButton("🔙 Закрыть", callback_data="close_panel")]
    ])
    await update.message.reply_text("🛡️ **АДМИН-ПАНЕЛЬ**", reply_markup=keyboard)

def back_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Назад", callback_data="admin_panel")]])

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    chat_id = query.message.chat.id
    user_id = query.from_user.id
    await query.answer()

    if not await is_admin(update, context, chat_id if data != "make_global_admin" else None):
        await query.answer("❌ Только администраторы!", show_alert=True)
        return

    if data == "close_panel":
        await query.edit_message_text("✅ Панель закрыта")
        return

    elif data == "admin_stats":
        warns, bans = get_chat_stats(chat_id)
        members = "?"
        try:
            members = await context.bot.get_chat_member_count(chat_id)
        except:
            pass
        text = f"📊 **Статистика**\n\n👥 Участников: **{members}**\n⚠️ Варнов: **{warns}**\n🚫 Банов: **{bans}**"
        await query.edit_message_text(text, reply_markup=back_keyboard(), parse_mode=ParseMode.MARKDOWN)

    elif data == "admin_warn_list":
        conn = sqlite3.connect(DB_NAME, timeout=10)
        c = conn.cursor()
        rows = c.execute('SELECT user_id, count FROM warnings WHERE chat_id = ? ORDER BY count DESC LIMIT 8', (chat_id,)).fetchall()
        conn.close()
        if not rows:
            text = "✅ Нет предупреждённых"
        else:
            text = "⚠️ **Предупреждённые:**\n\n"
            for uid, cnt in rows:
                try:
                    member = await context.bot.get_chat_member(chat_id, uid)
                    name = member.user.mention_html()
                except:
                    name = f"ID:{uid}"
                text += f"• {name} — **{cnt}** варнов\n"
        await query.edit_message_text(text, reply_markup=back_keyboard(), parse_mode=ParseMode.HTML)

    elif data == "admin_ban_list":
        conn = sqlite3.connect(DB_NAME, timeout=10)
        c = conn.cursor()
        rows = c.execute('SELECT user_id, reason FROM bans WHERE chat_id = ? ORDER BY banned_at DESC LIMIT 8', (chat_id,)).fetchall()
        conn.close()
        if not rows:
            text = "✅ Нет забаненных"
        else:
            text = "🚫 **Забаненные:**\n\n"
            for uid, reason in rows:
                try:
                    member = await context.bot.get_chat_member(chat_id, uid)
                    name = member.user.mention_html()
                except:
                    name = f"ID:{uid}"
                text += f"• {name}\n  Причина: {reason[:40]}...\n"
        await query.edit_message_text(text, reply_markup=back_keyboard(), parse_mode=ParseMode.HTML)

    elif data == "toggle_antispam":
        new_state = toggle_anti_spam(chat_id)
        status = "включён" if new_state else "выключен"
        await query.edit_message_text(f"🛡️ Антиспам **{status}**", reply_markup=back_keyboard())

    elif data == "make_global_admin":
        add_global_admin(user_id)
        await query.edit_message_text("✅ Вы теперь глобальный администратор бота!", reply_markup=back_keyboard())

    elif data.startswith("unban_"):
        parts = data.split("_")
        target_id = int(parts[1])
        target_chat = int(parts[2]) if len(parts) > 2 else chat_id
        try:
            await context.bot.unban_chat_member(target_chat, target_id)
            await query.edit_message_text("✅ Пользователь разбанен!")
        except:
            await query.edit_message_text("❌ Не удалось разбанить")

# ========== УПРАВЛЕНИЕ ИЗ ЛС ==========
async def chats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_global_admin(update.effective_user.id):
        await update.message.reply_text("❌ Только владелец бота")
        return
    chats = get_all_chats()
    if not chats:
        await update.message.reply_text("📭 Бот ни в одном чате")
        return
    keyboard = [[InlineKeyboardButton(f"📍 {title[:30]}", callback_data=f"select_{chat_id}")] for chat_id, title in chats]
    await update.message.reply_text("📋 **Ваши чаты**\nВыберите для управления:", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.MARKDOWN)

async def select_chat_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = int(query.data.split("_")[1])
    current_chat[query.from_user.id] = chat_id
    try:
        chat = await context.bot.get_chat(chat_id)
        await query.edit_message_text(f"✅ Выбран чат:\n**{chat.title or chat_id}** (`{chat_id}`)", parse_mode=ParseMode.MARKDOWN)
    except:
        await query.edit_message_text(f"✅ Выбран чат ID: `{chat_id}`", parse_mode=ParseMode.MARKDOWN)

async def current_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        return
    chat_id = current_chat.get(update.effective_user.id)
    if not chat_id:
        await update.message.reply_text("❌ Чат не выбран. Используйте /chats")
        return
    try:
        chat = await context.bot.get_chat(chat_id)
        await update.message.reply_text(f"📍 **Текущий чат:**\n{chat.title or '—'}\n`{chat_id}`", parse_mode=ParseMode.MARKDOWN)
    except:
        await update.message.reply_text("❌ Чат не найден")

async def mywarns_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id if update.effective_chat.type != "private" else current_chat.get(update.effective_user.id)
    if not chat_id:
        await update.message.reply_text("❌ Выберите чат")
        return
    count, reason, _ = get_user_warnings(chat_id, update.effective_user.id)
    text = "✅ У вас нет варнов" if count == 0 else f"⚠️ Ваши варны: **{count}**/{MAX_WARNS}\nПричина: {reason or '—'}"
    msg = await update.message.reply_text(text, parse_mode=ParseMode.HTML)
    asyncio.create_task(delete_after(msg))

# ========== ЗАПУСК ==========
def main():
    app = Application.builder().token(TOKEN).build()

    # Основные команды
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("ban", ban_cmd))
    app.add_handler(CommandHandler("unban", unban_cmd))
    app.add_handler(CommandHandler("kick", kick_cmd))
    app.add_handler(CommandHandler("mute", mute_cmd))
    app.add_handler(CommandHandler("unmute", unmute_cmd))
    app.add_handler(CommandHandler("warn", warn_cmd))
    app.add_handler(CommandHandler("unwarn", unwarn_cmd))
    app.add_handler(CommandHandler("warnings", warnings_cmd))
    app.add_handler(CommandHandler("userinfo", userinfo_cmd))
    app.add_handler(CommandHandler("del", del_cmd))
    app.add_handler(CommandHandler("purge", purge_cmd))
    app.add_handler(CommandHandler("pin", pin_cmd))
    app.add_handler(CommandHandler("unpin", unpin_cmd))
    app.add_handler(CommandHandler("promote", promote_cmd))
    app.add_handler(CommandHandler("demote", demote_cmd))
    app.add_handler(CommandHandler("chatinfo", chatinfo_cmd))
    app.add_handler(CommandHandler("leave", leave_cmd))
    app.add_handler(CommandHandler("broadcast", broadcast_cmd))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("chats", chats_cmd))
    app.add_handler(CommandHandler("current", current_cmd))
    app.add_handler(CommandHandler("mywarns", mywarns_cmd))

    # ЛС управление
    app.add_handler(CallbackQueryHandler(select_chat_callback, pattern="^select_"))
    app.add_handler(CallbackQueryHandler(button_handler))

    # Сообщения
    app.add_handler(MessageHandler(filters.TEXT & \~filters.COMMAND, reputation_handler))
    app.add_handler(MessageHandler(filters.TEXT & \~filters.COMMAND, anti_spam_handler), group=1)

    # Добавление бота в чат
    app.add_handler(ChatMemberHandler(
        lambda u, c: add_chat(u.effective_chat.id, u.effective_chat.title, u.effective_chat.type) 
        if u.my_chat_member and u.my_chat_member.new_chat_member.status in ["member", "administrator"] else None,
        ChatMemberHandler.MY_CHAT_MEMBER
    ))

    print("🚀 БОТ МОДЕРАЦИИ ЗАПУЩЕН — полная версия с управлением из ЛС")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
