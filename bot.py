import random
import sqlite3
import datetime
from datetime import timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes, ChatMemberHandler

# ========== КОНФИГ ==========
TOKEN = "8717481362:AAGQ9g2POOiKR4gJKZ2FNdHytbl5fyemoZ8"
ADMIN_ID = 8592184380
DB_NAME = "moderation.db"
MAX_WARNS = 3

# ========== БАЗА ДАННЫХ ==========
def init_db():
    conn = sqlite3.connect(DB_NAME, timeout=10)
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
    conn.commit()
    conn.close()

def get_all_chats():
    conn = sqlite3.connect(DB_NAME, timeout=10)
    c = conn.cursor()
    chats = c.execute('SELECT chat_id, title, type, added_at FROM chats ORDER BY added_at DESC').fetchall()
    conn.close()
    return chats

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
    c.execute('SELECT count FROM warnings WHERE chat_id = ? AND user_id = ?', (chat_id, user_id))
    count = c.fetchone()[0]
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
    c.execute('SELECT COUNT(*) FROM warnings WHERE chat_id=?', (chat_id,))
    warns = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM bans WHERE chat_id=?', (chat_id,))
    bans = c.fetchone()[0]
    conn.close()
    return warns, bans

# ========== ПРОВЕРКА АДМИНА ==========
async def is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user_id = update.effective_user.id
    if user_id == ADMIN_ID:
        return True
    if update.effective_chat.type == "private":
        return False
    try:
        admins = await context.bot.get_chat_administrators(update.effective_chat.id)
        return any(admin.user.id == user_id for admin in admins)
    except:
        return False

# ========== ПОЛУЧЕНИЕ ЦЕЛИ ==========
async def get_target_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.reply_to_message:
        return update.message.reply_to_message.from_user
    
    if context.args:
        arg = context.args[0]
        chat_id = update.effective_chat.id
        try:
            if arg.startswith('@'):
                member = await context.bot.get_chat_member(chat_id, arg[1:])
            else:
                member = await context.bot.get_chat_member(chat_id, int(arg))
            return member.user
        except:
            await update.message.reply_text("❌ Пользователь не найден. Используйте ответ на сообщение или @username/ID")
            return None
    await update.message.reply_text("❌ Ответьте на сообщение пользователя или укажите @username / ID")
    return None

# ========== КОМАНДЫ ==========
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if chat.type != "private":
        add_chat(chat.id, chat.title, chat.type)
        await update.message.reply_text(
            "👋 **Бот модерации добавлен!**\n\n"
            "🛡️ Используйте `/help` для списка команд\n"
            "🛡️ Нажмите `/admin` для красивой админ-панели",
            parse_mode="Markdown"
        )
        return
    
    await update.message.reply_text(
        "🤖 **Бот модерации чатов**\n\n"
        "Я работаю только в группах.\n"
        "Добавьте меня в чат и используйте команды модерации.",
        parse_mode="Markdown"
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private":
        text = "🤖 Бот предназначен **только для групп**.\nДобавьте меня в чат и используйте `/help` там."
    else:
        text = (
            "🛡️ **МОДЕРАЦИЯ — Справка**\n\n"
            "**Основные команды (только для админов):**\n"
            "• `/ban` [ответ/@user/ID] [причина] — Забанить\n"
            "• `/kick` [ответ/@user/ID] — Кикнуть\n"
            "• `/mute` [ответ/@user/ID] [минуты] — Замутить\n"
            "• `/warn` [ответ/@user/ID] [причина] — Предупреждение\n"
            "• `/unwarn` [ответ/@user/ID] — Снять варны\n"
            "• `/warnings` [ответ/@user/ID] — Посмотреть варны\n"
            "• `/userinfo` [ответ/@user/ID] — Информация о пользователе\n"
            "• `/admins` — Список администраторов\n"
            "• `/admin` — **Красивая админ-панель с приколюхами**\n\n"
            "📌 Авто-бан после **3** предупреждений\n"
            "🎲 В админ-панели есть случайный штраф!"
        )
    await update.message.reply_text(text, parse_mode="Markdown")

# ========== МОДЕРАЦИЯ ==========
async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context)
    if not target: return
    
    reason = ' '.join(context.args[1:]) if len(context.args) > 1 else "Без причины"
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        log_ban(update.effective_chat.id, target.id, reason)
        await update.message.reply_text(
            f"🚫 {target.mention_html()} забанен!\n📝 Причина: {reason}",
            parse_mode="HTML"
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def kick_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context)
    if not target: return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await context.bot.unban_chat_member(update.effective_chat.id, target.id)
        await update.message.reply_text(f"👢 {target.mention_html()} кикнут из чата!", parse_mode="HTML")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка кика: {str(e)}")

async def mute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context)
    if not target: return
    
    minutes = 60
    if context.args and len(context.args) > 1:
        try:
            minutes = int(context.args[1])
        except:
            pass
    
    until_date = datetime.datetime.now() + timedelta(minutes=minutes)
    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id,
            target.id,
            permissions={"can_send_messages": False},
            until_date=until_date
        )
        await update.message.reply_text(
            f"🔇 {target.mention_html()} замучен на **{minutes} минут**!",
            parse_mode="HTML"
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка мута: {str(e)}")

async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context)
    if not target or target.id == update.effective_user.id:
        await update.message.reply_text("❌ Нельзя warn самого себя!")
        return
    
    reason = ' '.join(context.args[1:]) if len(context.args) > 1 else "Без причины"
    new_count = add_warning(update.effective_chat.id, target.id, reason)
    
    await update.message.reply_text(
        f"⚠️ {target.mention_html()} получил предупреждение!\n"
        f"📊 Варнов: **{new_count}**/{MAX_WARNS}\n📝 Причина: {reason}",
        parse_mode="HTML"
    )
    
    if new_count >= MAX_WARNS:
        try:
            await context.bot.ban_chat_member(update.effective_chat.id, target.id)
            log_ban(update.effective_chat.id, target.id, f"Авто-бан после {new_count} варнов")
            await update.message.reply_text(f"🚫 Авто-бан после {new_count} предупреждений!")
        except:
            pass

async def unwarn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context)
    if not target: return
    reset_warnings(update.effective_chat.id, target.id)
    await update.message.reply_text(f"✅ Варны сняты с {target.mention_html()}", parse_mode="HTML")

async def warnings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context)
    if not target: return
    count, reason, updated = get_user_warnings(update.effective_chat.id, target.id)
    if count == 0:
        text = f"✅ У {target.mention_html()} нет предупреждений."
    else:
        text = f"⚠️ {target.mention_html()}\n📊 Варнов: **{count}**/{MAX_WARNS}\n📝 Последняя причина: {reason or '—'}"
    await update.message.reply_text(text, parse_mode="HTML")

async def admins_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    try:
        admins = await context.bot.get_chat_administrators(update.effective_chat.id)
        text = "👑 **АДМИНИСТРАТОРЫ ЧАТА:**\n\n"
        for admin in admins:
            text += f"• {admin.user.mention_html()}"
            if admin.status == "creator":
                text += " *(Создатель)*"
            text += "\n"
        await update.message.reply_text(text, parse_mode="HTML")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

async def userinfo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    target = await get_target_user(update, context)
    if not target: return
    try:
        member = await context.bot.get_chat_member(update.effective_chat.id, target.id)
        text = (
            f"👤 **Информация о пользователе**\n\n"
            f"• Имя: {target.full_name}\n"
            f"• Username: @{target.username or 'нет'}\n"
            f"• ID: `{target.id}`\n"
            f"• Статус в чате: {member.status}\n"
            f"• Присоединился: {member.joined_date.strftime('%d.%m.%Y %H:%M') if member.joined_date else 'Неизвестно'}"
        )
        await update.message.reply_text(text, parse_mode="Markdown")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")

# ========== АДМИН ПАНЕЛЬ С ПРИКОЛЮХАМИ ==========
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_admin(update, context):
        await update.message.reply_text("❌ Только администраторы!")
        return
    if update.effective_chat.type == "private":
        await update.message.reply_text("🛡️ Админ-панель работает только в группах!")
        return
    
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Статистика чата", callback_data="admin_stats")],
        [InlineKeyboardButton("🏆 Топ нарушителей", callback_data="admin_top")],
        [InlineKeyboardButton("🎲 Случайный штраф", callback_data="admin_random_punish")],
        [InlineKeyboardButton("🔇 Замутить (1 час)", callback_data="admin_quick_mute")],
        [InlineKeyboardButton("🔙 Закрыть", callback_data="close_panel")]
    ])
    
    await update.message.reply_text(
        "🛡️ **АДМИН-ПАНЕЛЬ** — выбирай действие",
        reply_markup=keyboard
    )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    chat_id = query.message.chat.id
    await query.answer()
    
    if not await is_admin(update, context):
        await query.answer("❌ Только администраторы!", show_alert=True)
        return
    
    if data == "close_panel":
        await query.edit_message_text("✅ Панель закрыта")
        return
    
    elif data == "admin_stats":
        warns, bans = get_chat_stats(chat_id)
        try:
            members = await context.bot.get_chat_member_count(chat_id)
        except:
            members = "?"
        text = (
            f"📊 **Статистика чата**\n\n"
            f"👥 Участников: **{members}**\n"
            f"⚠️ Всего предупреждений: **{warns}**\n"
            f"🚫 Всего банов: **{bans}**"
        )
        await query.edit_message_text(text, reply_markup=back_keyboard())
    
    elif data == "admin_top":
        conn = sqlite3.connect(DB_NAME, timeout=10)
        c = conn.cursor()
        c.execute('SELECT user_id, count FROM warnings WHERE chat_id = ? ORDER BY count DESC LIMIT 5', (chat_id,))
        rows = c.fetchall()
        conn.close()
        
        if not rows:
            text = "✅ В этом чате все молодцы — нарушителей нет!"
        else:
            text = "🏆 **ТОП НАРУШИТЕЛЕЙ** (с приколом)\n\n"
            ranks = ["🥇 Штрафной король", "🥈 Вице-штрафник", "🥉 Бронзовый варновый", "4️⃣ Почётный нарушитель", "5️⃣ Просто любит внимание"]
            for i, (uid, cnt) in enumerate(rows):
                try:
                    member = await context.bot.get_chat_member(chat_id, uid)
                    name = member.user.mention_html()
                except:
                    name = f"ID:{uid}"
                text += f"{ranks[i]} — {name} (**{cnt}** варнов)\n"
        await query.edit_message_text(text, reply_markup=back_keyboard(), parse_mode="HTML")
    
    elif data == "admin_random_punish":
        conn = sqlite3.connect(DB_NAME, timeout=10)
        c = conn.cursor()
        c.execute('SELECT user_id FROM warnings WHERE chat_id = ? AND count > 0', (chat_id,))
        users = [row[0] for row in c.fetchall()]
        conn.close()
        
        if not users:
            await query.edit_message_text("🎲 Сегодня все хорошие — случайный штраф не выпал!", reply_markup=back_keyboard())
            return
        
        lucky = random.choice(users)
        try:
            member = await context.bot.get_chat_member(chat_id, lucky)
            name = member.user.mention_html()
        except:
            name = f"ID:{lucky}"
        
        new_count = add_warning(chat_id, lucky, "🎲 Случайный штраф от админ-панели!")
        
        funny_texts = [
            f"🎲 **ВНИМАНИЕ!** {name} выиграл в лотерею штрафов!",
            f"🎉 Поздравляем {name} — сегодня твой день! +1 варн",
            f"🍀 Счастливчик {name} получил бонусный варн от судьбы!",
            f"🎲 Рулетка решила: {name} сегодня наказан!"
        ]
        
        text = random.choice(funny_texts) + f"\n📊 Теперь у него **{new_count}** варнов"
        await query.edit_message_text(text, reply_markup=back_keyboard(), parse_mode="HTML")
        
        # Дополнительно пишем в чат
        await context.bot.send_message(chat_id, text, parse_mode="HTML")
    
    elif data == "admin_quick_mute":
        # Быстрый мут на 1 час (нужен ответ на сообщение)
        await query.edit_message_text(
            "🔇 Чтобы быстро замутить — ответьте на сообщение пользователя и нажмите `/mute 60`",
            reply_markup=back_keyboard()
        )

def back_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Назад в панель", callback_data="admin_panel")]])

async def chats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    chats = get_all_chats()
    if not chats:
        await update.message.reply_text("📭 Бот пока не в чатах.")
        return
    text = "📋 **Все чаты бота:**\n\n"
    for chat in chats:
        text += f"• **{chat[1]}** (`{chat[0]}`) — {chat[2]}\n"
    await update.message.reply_text(text, parse_mode="Markdown")

# ========== ЗАПУСК ==========
def main():
    app = Application.builder().token(TOKEN).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("ban", ban_cmd))
    app.add_handler(CommandHandler("kick", kick_cmd))
    app.add_handler(CommandHandler("mute", mute_cmd))
    app.add_handler(CommandHandler("warn", warn_cmd))
    app.add_handler(CommandHandler("unwarn", unwarn_cmd))
    app.add_handler(CommandHandler("warnings", warnings_cmd))
    app.add_handler(CommandHandler("admins", admins_cmd))
    app.add_handler(CommandHandler("userinfo", userinfo_cmd))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("chats", chats_cmd))
    
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(ChatMemberHandler(
        lambda u, c: add_chat(u.effective_chat.id, u.effective_chat.title, u.effective_chat.type) 
        if u.my_chat_member and u.my_chat_member.new_chat_member.status in ["member", "administrator"] else None,
        ChatMemberHandler.MY_CHAT_MEMBER
    ))
    
    print("🚀 БОТ МОДЕРАЦИИ ЗАПУЩЕН (чисто модерация + прикольная админ-панель)")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
