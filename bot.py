import os
import sqlite3
import asyncio
import time
import logging
import secrets
import string
import yt_dlp
import requests

from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

# ================= CONFIG =================

BOT_TOKEN = "7989353438:AAEBYNEnJUTDVmAdoohS_nGztPGPIu5DjEQ"
ADMINS = [1407397702]
BOT_NAME = "كشك ميوزك"
DEV_USERNAME = "Sphinxwx"

ANTI_SPAM_SECONDS = 10
MAX_CONCURRENT_DOWNLOADS = 3
AD_MESSAGE = "🔥 إعلان: اشترك في قناتنا الرسمية!"

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

START_IMAGE = "Cover.jpg"

# ================= LOG =================

logging.basicConfig(level=logging.INFO)

# ================= DATABASE =================

conn = sqlite3.connect("koshk.db", check_same_thread=False)
cursor = conn.cursor()

cursor.execute("""CREATE TABLE IF NOT EXISTS users(
user_id INTEGER PRIMARY KEY,
premium_until TEXT,
last_request INTEGER DEFAULT 0
)""")

cursor.execute("""CREATE TABLE IF NOT EXISTS cache(
query TEXT PRIMARY KEY,
file_id TEXT
)""")

cursor.execute("""CREATE TABLE IF NOT EXISTS premium_codes(
code TEXT PRIMARY KEY,
days INTEGER
)""")

cursor.execute("""CREATE TABLE IF NOT EXISTS history(
user_id INTEGER,
song TEXT
)""")

cursor.execute("""CREATE TABLE IF NOT EXISTS playlist(
user_id INTEGER,
song TEXT
)""")

conn.commit()

semaphore = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)

# ================= HELPERS =================

def register(user_id):
    cursor.execute("INSERT OR IGNORE INTO users(user_id) VALUES(?)",(user_id,))
    conn.commit()

def is_premium(user_id):
    cursor.execute("SELECT premium_until FROM users WHERE user_id=?",(user_id,))
    row = cursor.fetchone()
    if not row or not row[0]:
        return False
    return datetime.strptime(row[0], "%Y-%m-%d") > datetime.now()

def set_premium(user_id, days):
    expiry = datetime.now() + timedelta(days=days)
    cursor.execute("UPDATE users SET premium_until=? WHERE user_id=?",
                   (expiry.strftime("%Y-%m-%d"), user_id))
    conn.commit()

def rate_limit(user_id):
    if is_premium(user_id):
        return True
    cursor.execute("SELECT last_request FROM users WHERE user_id=?",(user_id,))
    row = cursor.fetchone()
    now = int(time.time())
    if row and row[0] and now - row[0] < ANTI_SPAM_SECONDS:
        return False
    cursor.execute("UPDATE users SET last_request=? WHERE user_id=?",(now,user_id))
    conn.commit()
    return True

def generate_code():
    return ''.join(secrets.choice(string.ascii_uppercase+string.digits) for _ in range(8))

def fetch_lyrics(title, artist):
    try:
        r = requests.get(f"https://api.lyrics.ovh/v1/{artist}/{title}",timeout=5)
        if r.status_code==200:
            return r.json().get("lyrics","")
    except:
        pass
    return ""

# ================= START =================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register(update.effective_user.id)

    caption = (
        f"🎵 <b>{BOT_NAME}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "🔥 تحميل MP3 320\n"
        "⚡ سريع • 🔍 بحث ذكي\n\n"
        f"🧠 <a href='https://t.me/{DEV_USERNAME}'>Engineered by {DEV_USERNAME}</a>"
    )

    keyboard = [
        [InlineKeyboardButton("🎧 تحميل أغنية", callback_data="menu_search")],
        [InlineKeyboardButton("👑 بريميوم", callback_data="menu_premium")],
        [InlineKeyboardButton("📜 آخر ما استمعت", callback_data="menu_history")],
        [InlineKeyboardButton("🎶 بلاي ليستي", callback_data="menu_playlist")]
    ]

    await update.message.reply_photo(
        photo=open(START_IMAGE,"rb"),
        caption=caption,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

# ================= MENU HANDLER =================

async def menu_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id

    if query.data == "menu_search":
        await query.message.reply_text("اكتب:\n/koshk اسم_الأغنية")

    elif query.data == "menu_premium":
        if is_premium(user_id):
            await query.message.reply_text("👑 أنت بريميوم.\nبدون انتظار وبدون إعلانات.")
        else:
            await query.message.reply_text(
                "👑 مميزات البريميوم:\n"
                "• بدون انتظار\n"
                "• بدون إعلانات\n"
                "• أولوية تحميل\n\n"
                "استخدم:\n/activate CODE"
            )

    elif query.data == "menu_history":
        cursor.execute("SELECT song FROM history WHERE user_id=? ORDER BY ROWID DESC LIMIT 10",(user_id,))
        rows = cursor.fetchall()
        if not rows:
            await query.message.reply_text("لا يوجد سجل.")
        else:
            text = "📜 آخر ما استمعت:\n\n"
            for r in rows:
                text += f"- {r[0]}\n"
            await query.message.reply_text(text)

    elif query.data == "menu_playlist":
        cursor.execute("SELECT song FROM playlist WHERE user_id=?",(user_id,))
        rows = cursor.fetchall()
        if not rows:
            await query.message.reply_text("🎶 البلاي ليست فارغة.")
        else:
            text = "🎶 بلاي ليستك:\n\n"
            for r in rows:
                text += f"- {r[0]}\n"
            await query.message.reply_text(text)

# ================= SEARCH =================

async def koshk(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    register(user_id)

    if not context.args:
        await update.message.reply_text("اكتب اسم الأغنية.")
        return

    if not rate_limit(user_id):
        await update.message.reply_text("⏳ استنى 10 ثواني.")
        return

    query = " ".join(context.args)

    cursor.execute("SELECT file_id FROM cache WHERE query=?",(query,))
    cached = cursor.fetchone()
    if cached:
        await update.message.reply_audio(cached[0])
        return

    await update.message.reply_text("🔍 جاري البحث...")

    with yt_dlp.YoutubeDL({"quiet":True}) as ydl:
        info = ydl.extract_info(f"ytsearch5:{query}",download=False)

    results = info.get("entries",[])
    if not results:
        await update.message.reply_text("لا يوجد نتائج.")
        return

    buttons = []
    for i,r in enumerate(results):
        buttons.append([InlineKeyboardButton(r["title"][:60],callback_data=f"dl|{i}|{query}")])

    await update.message.reply_text("اختر:",reply_markup=InlineKeyboardMarkup(buttons))

# ================= DOWNLOAD =================

async def download_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query_data = update.callback_query
    await query_data.answer()

    _,index,search_query = query_data.data.split("|")
    index=int(index)

    async with semaphore:
        try:
            ydl_opts={
                "format":"bestaudio/best",
                "outtmpl":f"{DOWNLOAD_DIR}/%(id)s.%(ext)s",
                "postprocessors":[{
                    "key":"FFmpegExtractAudio",
                    "preferredcodec":"mp3",
                    "preferredquality":"320",
                }],
                "quiet":True
            }

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                search = ydl.extract_info(f"ytsearch5:{search_query}",download=False)
                video = search["entries"][index]
                info = ydl.extract_info(video["webpage_url"],download=True)
                title = info.get("title","Unknown")
                artist = info.get("uploader","")
                file_path = os.path.splitext(ydl.prepare_filename(info))[0]+".mp3"

            # cover
            if info.get("thumbnail"):
                await query_data.message.reply_photo(info["thumbnail"],
                                                     caption=f"🎵 {title}\n👤 {artist}")

            with open(file_path,"rb") as f:
                msg = await query_data.message.reply_audio(
                    audio=f,
                    title=title,
                    performer=artist
                )

            cursor.execute("INSERT OR REPLACE INTO cache(query,file_id) VALUES(?,?)",
                           (search_query,msg.audio.file_id))
            cursor.execute("INSERT INTO history(user_id,song) VALUES(?,?)",
                           (query_data.from_user.id,title))
            conn.commit()

            lyrics = fetch_lyrics(title,artist)
            if lyrics:
                await query_data.message.reply_text(lyrics[:4000])

            if not is_premium(query_data.from_user.id):
                await query_data.message.reply_text(AD_MESSAGE)

            os.remove(file_path)

        except Exception as e:
            logging.error(e)
            await query_data.message.reply_text("فشل التحميل.")

# ================= PREMIUM =================

async def gen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMINS:
        return
    if not context.args:
        return
    days=int(context.args[0])
    code=generate_code()
    cursor.execute("INSERT INTO premium_codes(code,days) VALUES(?,?)",(code,days))
    conn.commit()
    await update.message.reply_text(f"Code: {code}\nمدة: {days} يوم")

async def activate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register(update.effective_user.id)
    if not context.args:
        return
    code=context.args[0].upper()
    cursor.execute("SELECT days FROM premium_codes WHERE code=?",(code,))
    row=cursor.fetchone()
    if not row:
        await update.message.reply_text("كود غير صالح.")
        return
    set_premium(update.effective_user.id,row[0])
    cursor.execute("DELETE FROM premium_codes WHERE code=?",(code,))
    conn.commit()
    await update.message.reply_text("تم التفعيل 👑")

# ================= BROADCAST =================

async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMINS:
        return
    if not context.args:
        return
    text=" ".join(context.args)
    cursor.execute("SELECT user_id FROM users")
    users=cursor.fetchall()
    for u in users:
        try:
            await context.bot.send_message(u[0],text)
        except:
            pass
    await update.message.reply_text("تم الإرسال.")

# ================= MAIN =================

async def set_commands(app):
    await app.bot.set_my_commands([
        BotCommand("start","تشغيل"),
        BotCommand("koshk","تحميل"),
        BotCommand("gen","إنشاء كود"),
        BotCommand("activate","تفعيل"),
        BotCommand("broadcast","إذاعة")
    ])

def main():
    app=Application.builder().token(BOT_TOKEN).post_init(set_commands).build()

    app.add_handler(CommandHandler("start",start))
    app.add_handler(CommandHandler("koshk",koshk))
    app.add_handler(CommandHandler("gen",gen))
    app.add_handler(CommandHandler("activate",activate))
    app.add_handler(CommandHandler("broadcast",broadcast))
    app.add_handler(CallbackQueryHandler(download_handler,pattern="^dl\|"))
    app.add_handler(CallbackQueryHandler(menu_handler,pattern="^menu_"))

    print("Koshk Music Full System Running...")
    app.run_polling()

if __name__=="__main__":
    main()