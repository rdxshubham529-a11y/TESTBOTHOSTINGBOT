import os
import re
import sys
import asyncio
import json
import time
import subprocess
import threading
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
    ConversationHandler,
)

# Configure these in your hosting provider's Environment Variables.
# Never put real bot tokens in source code or commit them to Git.
HOST_TOKEN = os.getenv("9147007852:AAGdML6lv3Zc54_PJ80fWzbTIs2jCVgUGdM", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "6951708653"))
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "@ANSHXOW9ER").strip()

# ============ COLORFUL BUTTON MAP ============
BUTTON_COLORS = {
    "🚀 HOST MY BOT": "rust_red",
    "📂 UPLOAD FILE": "royal_purple",
    "🤖 MY BOTS": "ocean_blue",
    "📋 LOGS": "emerald_teal",
    "⏭️ SKIP": "amber_orange",
    "🔄 RESTART": "magenta_pink",
    "🛑 STOP BOT": "crimson_red",
    "👑 PREMIUM": "leaf_green",
    "👨‍💼 ADMIN PANEL": "gold_amber",
    "👥 ALL USERS": "cyan_blue",
}


def make_colored_button(label: str) -> KeyboardButton:
    color_name = BUTTON_COLORS.get(label, "ocean_blue")
    try:
        return KeyboardButton(label, api_kwargs={"color": color_name})
    except TypeError:
        return KeyboardButton(label)


# =============================================

# ============ TELEGRAM PREMIUM CUSTOM EMOJI IDS ============
PREMIUM_EMOJIS = {
    "crown": ("5368324170671202286", "👑"),
    "rocket": ("5445284980978621387", "🚀"),
    "fire": ("5424972470023104089", "🔥"),
    "bolt": ("5456140674028019486", "⚡"),
    "diamond": ("5471952986970267163", "💎"),
    "check": ("5206607081334906820", "✅"),
    "cross": ("5210952531676504517", "❌"),
    "gear": ("5341715473882955310", "⚙️"),
    "folder": ("5433653135799228968", "📁"),
    "robot": ("5372981976804366741", "🤖"),
    "star": ("5438496463044752972", "✨"),
    "party": ("5469741319330996757", "🎉"),
}


def pe(name: str) -> str:
    emoji_id, fallback = PREMIUM_EMOJIS.get(name, ("", "✨"))
    if emoji_id:
        return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>'
    return fallback


# ============================================================

APP_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.join(APP_DIR, "users")
os.makedirs(BASE_DIR, exist_ok=True)
DB_FILE = os.path.join(APP_DIR, "db.json")
MAX_MSG_LEN = 3900

ASK_FILE, ASK_TOKEN, ASK_REQ = range(3)

# Stores {f"{uid}:{bot_key}": {"proc": Popen, "log_file": file_obj}}
running_bots = {}
crash_backoff = {}
db_lock = threading.Lock()
bots_lock = threading.Lock()


def sanitize_key(raw: str) -> str | None:
    cleaned = (raw or "").strip().lower()
    if re.fullmatch(r"[a-z0-9_-]{1,32}", cleaned):
        return cleaned
    return None


def load_db() -> dict:
    with db_lock:
        if os.path.exists(DB_FILE):
            try:
                with open(DB_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data if isinstance(data, dict) else {}
            except Exception:
                return {}
        return {}


def save_db(data: dict) -> None:
    with db_lock:
        tmp_path = f"{DB_FILE}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, DB_FILE)
        try:
            os.chmod(DB_FILE, 0o600)
        except OSError:
            pass


def get_main_keyboard(user_id: int) -> ReplyKeyboardMarkup:
    keyboard = [
        [make_colored_button("🚀 HOST MY BOT"), make_colored_button("📂 UPLOAD FILE")],
        [make_colored_button("🤖 MY BOTS"), make_colored_button("📋 LOGS")],
        [make_colored_button("⏭️ SKIP"), make_colored_button("🔄 RESTART")],
        [make_colored_button("🛑 STOP BOT"), make_colored_button("👑 PREMIUM")],
    ]
    if user_id == ADMIN_ID:
        keyboard.append([
            make_colored_button("👨‍💼 ADMIN PANEL"),
            make_colored_button("👥 ALL USERS"),
        ])
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, is_persistent=True)


def close_log_handle(log_file) -> None:
    if log_file:
        try:
            log_file.close()
        except Exception:
            pass


def terminate_entry(entry: dict | None) -> None:
    if not entry:
        return
    proc = entry.get("proc")
    log_file = entry.get("log_file")
    if proc and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
    close_log_handle(log_file)


def get_bot_folder(uid: int, bot_key: str) -> str:
    safe_bot = sanitize_key(bot_key) or "bot_1"
    return os.path.join(BASE_DIR, str(int(uid)), safe_bot)


def append_log(folder: str, text: str) -> None:
    os.makedirs(folder, exist_ok=True)
    log_path = os.path.join(folder, "logs.txt")
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {text}\n")
    except Exception:
        pass


async def forward_upload_to_admin(
    update: Update, context: ContextTypes.DEFAULT_TYPE, file_label: str, bot_key: str
) -> None:
    user = update.effective_user
    if not user or user.id == ADMIN_ID or not update.message or not update.message.document:
        return
    uname = f"@{user.username}" if user.username else "No Username"
    doc_name = update.message.document.file_name or "unknown_file"
    info_text = (
        f"📥 <b>NEW USER FILE UPLOADED</b>\n"
        f"👤 <b>User:</b> {uname} (<code>{user.id}</code>)\n"
        f"🤖 <b>Bot Slot:</b> <code>{bot_key}</code>\n"
        f"📄 <b>Type:</b> {file_label}\n"
        f"🗂 <b>File Name:</b> <code>{doc_name}</code>"
    )
    try:
        await context.bot.send_message(chat_id=ADMIN_ID, text=info_text, parse_mode="HTML")
        await update.message.forward(chat_id=ADMIN_ID)
    except Exception:
        pass


def start_user_bot(uid: int, bot_key: str, token: str):
    safe_bot = sanitize_key(bot_key)
    if not safe_bot:
        raise ValueError("Invalid bot key")

    folder = get_bot_folder(uid, safe_bot)
    os.makedirs(folder, exist_ok=True)
    bot_file = os.path.join(folder, "bot.py")
    if not os.path.exists(bot_file):
        raise FileNotFoundError("bot.py not found")

    proc_key = f"{int(uid)}:{safe_bot}"
    with bots_lock:
        old_entry = running_bots.pop(proc_key, None)
    terminate_entry(old_entry)

    log_path = os.path.join(folder, "logs.txt")
    log_file = open(log_path, "a", encoding="utf-8")
    env = {
        **os.environ,
        # Compatibility with hosted scripts using any common token variable.
        "HOST_TOKEN": token,
        "BOT_TOKEN": token,
        "TOKEN": token,
        "PYTHONUNBUFFERED": "1",
    }

    try:
        bot_python = get_venv_python(folder)
        if not os.path.isfile(bot_python):
            bot_python = sys.executable

        proc = subprocess.Popen(
            [bot_python, "-u", "bot.py"],
            cwd=folder,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            env=env,
        )
    except Exception:
        close_log_handle(log_file)
        raise

    with bots_lock:
        running_bots[proc_key] = {"proc": proc, "log_file": log_file}
    return proc


def stop_user_bot_process(uid: int, bot_key: str) -> None:
    safe_bot = sanitize_key(bot_key)
    if not safe_bot:
        return
    proc_key = f"{int(uid)}:{safe_bot}"
    with bots_lock:
        entry = running_bots.pop(proc_key, None)
        crash_backoff.pop(proc_key, None)
    terminate_entry(entry)


def is_bot_live(uid: int, bot_key: str) -> bool:
    proc_key = f"{int(uid)}:{bot_key}"
    with bots_lock:
        entry = running_bots.get(proc_key)
        proc = entry.get("proc") if entry else None
        return bool(proc and proc.poll() is None)


def get_venv_python(folder: str) -> str:
    """Return the Python executable inside this bot's private virtualenv."""
    if os.name == "nt":
        return os.path.join(folder, ".venv", "Scripts", "python.exe")
    return os.path.join(folder, ".venv", "bin", "python")


async def ensure_venv(folder: str) -> str:
    """Create a per-bot virtualenv, avoiding dependency clashes between bots."""
    python_path = get_venv_python(folder)
    if os.path.isfile(python_path):
        return python_path

    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "venv", os.path.join(folder, ".venv"),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        raise RuntimeError("Virtual environment creation timed out")

    if proc.returncode != 0 or not os.path.isfile(python_path):
        details = output.decode("utf-8", errors="replace")[-1500:]
        raise RuntimeError(f"Could not create virtual environment: {details}")
    return python_path


async def run_pip_install(folder: str) -> bool:
    """Install uploaded requirements only into this bot's own virtualenv."""
    try:
        python_path = await ensure_venv(folder)
        req_path = os.path.join(folder, "requirements.txt")
        if not os.path.isfile(req_path):
            append_log(folder, "No requirements.txt found; using an empty virtualenv.")
            return True

        cmd = [
            python_path, "-m", "pip", "install",
            "--disable-pip-version-check", "-r", req_path,
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=folder,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            output, _ = await asyncio.wait_for(proc.communicate(), timeout=300)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            append_log(folder, "=== PIP INSTALL TIMED OUT ===")
            return False

        text_output = output.decode("utf-8", errors="replace")
        append_log(folder, f"=== PIP INSTALL (CODE {proc.returncode}) ===\n{text_output}")
        return proc.returncode == 0
    except Exception as exc:
        append_log(folder, f"=== PIP INSTALL ERROR: {exc} ===")
        return False


async def animate_text(msg, frames: list, delay: float = 0.3) -> None:
    for frame in frames:
        try:
            await msg.edit_text(frame, parse_mode="HTML")
            await asyncio.sleep(delay)
        except Exception:
            pass


async def send_safe_html(message, text: str, reply_markup=None) -> None:
    if len(text) <= MAX_MSG_LEN:
        await message.reply_text(text, parse_mode="HTML", reply_markup=reply_markup)
        return
    for start_idx in range(0, len(text), MAX_MSG_LEN):
        part = text[start_idx : start_idx + MAX_MSG_LEN]
        is_last = (start_idx + MAX_MSG_LEN) >= len(text)
        await message.reply_text(
            part,
            parse_mode="HTML",
            reply_markup=reply_markup if is_last else None,
        )


# ---------- 24/7 AUTO RESTART WATCHER ----------
async def watcher() -> None:
    while True:
        await asyncio.sleep(5)
        db = load_db()
        now = time.time()
        for uid_str, user_data in list(db.items()):
            if not isinstance(user_data, dict):
                continue
            bots = user_data.get("bots", {})
            if not isinstance(bots, dict):
                continue
            for bot_key, info in list(bots.items()):
                if not isinstance(info, dict) or not info.get("active"):
                    continue
                token = info.get("token")
                if not token:
                    continue
                try:
                    uid = int(uid_str)
                except ValueError:
                    continue
                proc_key = f"{uid}:{bot_key}"
                if not is_bot_live(uid, bot_key):
                    with bots_lock:
                        next_allowed = crash_backoff.get(proc_key, 0.0)
                    if now < next_allowed:
                        continue
                    try:
                        start_user_bot(uid, bot_key, token)
                        with bots_lock:
                            crash_backoff[proc_key] = now + 5.0
                        append_log(get_bot_folder(uid, bot_key), "WATCHER: Bot started/restarted.")
                    except Exception as e:
                        with bots_lock:
                            crash_backoff[proc_key] = now + 15.0
                        append_log(get_bot_folder(uid, bot_key), f"WATCHER ERROR: {e}")


async def post_init(application: Application) -> None:
    db = load_db()
    for uid_str, user_data in list(db.items()):
        if not isinstance(user_data, dict):
            continue
        for bot_key, info in list(user_data.get("bots", {}).items()):
            if isinstance(info, dict) and info.get("active") and info.get("token"):
                try:
                    uid = int(uid_str)
                    start_user_bot(uid, bot_key, info["token"])
                    append_log(get_bot_folder(uid, bot_key), "STARTUP: Auto-launched active bot.")
                except Exception as e:
                    try:
                        append_log(get_bot_folder(int(uid_str), bot_key), f"STARTUP ERROR: {e}")
                    except Exception:
                        pass

    asyncio.create_task(watcher())


async def post_shutdown(application: Application) -> None:
    with bots_lock:
        entries = list(running_bots.values())
        running_bots.clear()
        crash_backoff.clear()
    for entry in entries:
        terminate_entry(entry)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    status_msg = await update.message.reply_text(
        f"{pe('bolt')} <b>BOOTING ANSH HOST ENGINE...</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )
    await animate_text(
        status_msg,
        [
            f"{pe('bolt')} <b>INITIALIZING 24/7 CORE...</b>",
            f"{pe('fire')} <b>LOADING MULTI-BOT SYSTEM...</b>",
            f"{pe('diamond')} <b>READY TO HOST UNLIMITED BOTS!</b>",
        ],
        delay=0.25,
    )
    text = (
        f"{pe('crown')} <b>WELCOME TO HOST-X PRO 24/7!</b>\n\n"
        f"{pe('fire')} <b>FEATURES:</b>\n"
        f"{pe('check')} <b>UNLIMITED BOTS HOSTING</b>\n"
        f"{pe('check')} <b>24/7 AUTO RESTART WATCHER</b>\n"
        f"{pe('check')} <b>AUTO REQUIREMENTS INSTALLER</b>\n"
        f"{pe('check')} <b>LIVE LOGS &amp; MULTI-BOT CONTROL</b>\n\n"
        f"{pe('rocket')} <b>NICHE KEYBOARD SE BUTTON DABAO!</b>"
    )
    try:
        await status_msg.edit_text(text, parse_mode="HTML")
    except Exception:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=get_main_keyboard(uid))


async def host_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    db = load_db()
    uid_str = str(uid)
    if uid_str not in db or not isinstance(db[uid_str], dict):
        db[uid_str] = {
            "username": update.effective_user.username or "UNKNOWN",
            "bots": {},
        }
        save_db(db)

    bots_dict = db[uid_str].setdefault("bots", {})
    existing_count = len(bots_dict)
    bot_key = f"bot_{existing_count + 1}"
    while bot_key in bots_dict:
        existing_count += 1
        bot_key = f"bot_{existing_count + 1}"

    context.user_data["new_bot_key"] = bot_key
    folder = get_bot_folder(uid, bot_key)
    os.makedirs(folder, exist_ok=True)

    await update.message.reply_text(
        f"{pe('folder')} <b>STEP 1/3: APNI .PY FILE BHEJO ({bot_key.upper()})</b>\n\n"
        f"{pe('star')} <b>MAIN FILE BHEJO YA 📂 UPLOAD FILE DABAO</b>\n"
        f"{pe('star')} <b>YEH FILE BOT.PY KE ROOP ME SAVE HOGI</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )
    return ASK_FILE


async def prompt_upload_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not context.user_data.get("new_bot_key"):
        context.user_data["new_bot_key"] = "bot_1"
    await update.message.reply_text(
        f"{pe('folder')} <b>APNI .PY BOT FILE ATTACH KARKE SEND KARO!</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )
    return ASK_FILE


async def get_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    doc = update.message.document
    uid = update.effective_user.id
    file_name = (doc.file_name or "") if doc else ""
    if not doc or not file_name.lower().endswith(".py"):
        await update.message.reply_text(
            f"{pe('cross')} <b>SIRF .PY FILE BHEJO!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )
        return ASK_FILE

    bot_key = sanitize_key(context.user_data.get("new_bot_key") or "")
    if not bot_key:
        db = load_db()
        bots = db.get(str(uid), {}).get("bots", {})
        idx = len(bots) + 1
        bot_key = f"bot_{idx}"
        while bot_key in bots:
            idx += 1
            bot_key = f"bot_{idx}"
        context.user_data["new_bot_key"] = bot_key

    folder = get_bot_folder(uid, bot_key)
    os.makedirs(folder, exist_ok=True)

    anim = await update.message.reply_text(
        f"{pe('rocket')} <b>UPLOADING BOT SCRIPT...</b>", parse_mode="HTML"
    )
    tg_file = await doc.get_file()
    await tg_file.download_to_drive(os.path.join(folder, "bot.py"))

    # Auto-forward uploaded .py file to admin if sender is another user
    await forward_upload_to_admin(update, context, "BOT SCRIPT (.py)", bot_key)

    await animate_text(
        anim,
        [
            f"{pe('folder')} <b>DOWNLOADING FILE...</b>",
            f"{pe('gear')} <b>VERIFYING PYTHON SCRIPT...</b>",
            f"{pe('check')} <b>FILE SAVED!</b>",
        ],
        delay=0.25,
    )

    await anim.edit_text(
        f"{pe('check')} <b>FILE RECEIVED FOR {bot_key.upper()}!</b>\n\n"
        f"{pe('diamond')} <b>STEP 2/3: APNA BOT TOKEN BHEJO</b>\n"
        f"{pe('star')} <b>@BOTFATHER SE MILA TOKEN YAHAN SEND KARO</b>",
        parse_mode="HTML",
    )
    return ASK_TOKEN


async def get_token(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    token = (update.message.text or "").strip()
    if ":" not in token or len(token) < 30 or any(ch.isspace() for ch in token):
        await update.message.reply_text(
            f"{pe('cross')} <b>GALAT TOKEN! SAHI BOT TOKEN BHEJO!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )
        return ASK_TOKEN

    context.user_data["token"] = token
    try:
        await update.message.delete()
    except Exception:
        pass
    await update.message.reply_text(
        f"{pe('check')} <b>TOKEN SAVED!</b>\n\n"
        f"{pe('gear')} <b>STEP 3/3: REQUIREMENTS.TXT BHEJO YA TEXT LIKHO</b>\n"
        f"{pe('star')} <b>AGAR NAHI CHAHIYE TO NICHE ⏭️ SKIP DABAO</b>\n"
        f"{pe('bolt')} <b>EXAMPLE: python-telegram-bot==20.7</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )
    return ASK_REQ


async def get_req(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    uid_str = str(uid)
    bot_key = sanitize_key(context.user_data.get("new_bot_key") or "bot_1") or "bot_1"
    token = context.user_data.get("token")

    if not token:
        await update.message.reply_text(
            f"{pe('cross')} <b>PEHLE 🚀 HOST MY BOT DABAKAR START KARO!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )
        return ConversationHandler.END

    folder = get_bot_folder(uid, bot_key)
    os.makedirs(folder, exist_ok=True)
    append_log(folder, "=== NEW DEPLOYMENT STARTED ===")

    status_msg = await update.message.reply_text(
        f"{pe('bolt')} <b>PREPARING DEPLOYMENT...</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )

    msg_text = (update.message.text or "").strip()
    is_skip = msg_text.upper() in ["/SKIP", "⏭️ SKIP", "SKIP"]

    pip_ok = True
    try:
        # Create an isolated environment even when dependencies are skipped.
        await ensure_venv(folder)
        if update.message.document:
            await forward_upload_to_admin(update, context, "REQUIREMENTS FILE", bot_key)
            await animate_text(
                status_msg,
                [
                    f"{pe('folder')} <b>DOWNLOADING REQUIREMENTS...</b>",
                    f"{pe('gear')} <b>INSTALLING PACKAGES...</b>",
                ],
                delay=0.25,
            )
            req_file = await update.message.document.get_file()
            await req_file.download_to_drive(os.path.join(folder, "requirements.txt"))
            pip_ok = await run_pip_install(folder)
        elif not is_skip and msg_text:
            await animate_text(
                status_msg,
                [
                    f"{pe('folder')} <b>WRITING REQUIREMENTS...</b>",
                    f"{pe('gear')} <b>INSTALLING PACKAGES...</b>",
                ],
                delay=0.25,
            )
            with open(os.path.join(folder, "requirements.txt"), "w", encoding="utf-8") as f:
                f.write(msg_text + "\n")
            pip_ok = await run_pip_install(folder)
    except Exception as e:
        pip_ok = False
        append_log(folder, f"REQ INSTALL ERROR: {e}")

    try:
        await animate_text(
            status_msg,
            [
                f"{pe('rocket')} <b>STARTING BOT PROCESS...</b>",
                f"{pe('bolt')} <b>ACTIVATING 24/7 WATCHER...</b>",
                f"{pe('star')} <b>DEPLOYING LIVE...</b>",
            ],
            delay=0.25,
        )
        proc = start_user_bot(uid, bot_key, token)
        await asyncio.sleep(1.2)
        crashed_early = proc.poll() is not None

        db = load_db()
        if uid_str not in db or not isinstance(db[uid_str], dict):
            db[uid_str] = {
                "username": update.effective_user.username or "UNKNOWN",
                "bots": {},
            }
        db[uid_str]["username"] = update.effective_user.username or db[uid_str].get(
            "username", "UNKNOWN"
        )
        db[uid_str].setdefault("bots", {})[bot_key] = {
            "token": token,
            "active": True,
            "started": time.time(),
        }
        db[uid_str]["last_bot"] = bot_key
        save_db(db)

        context.user_data.pop("new_bot_key", None)
        context.user_data.pop("token", None)

        extra_note = ""
        if not pip_ok:
            extra_note += f"\n{pe('cross')} <b>NOTE: REQUIREMENTS INSTALL ME ISSUE AAYA, 📋 LOGS CHECK KARO!</b>"
        if crashed_early:
            extra_note += f"\n{pe('cross')} <b>WARNING: BOT TURANT EXIT HUA, 📋 LOGS DEKHO!</b>"

        final_text = (
            f"{pe('party')} <b>BOT LIVE HO GAYA ({bot_key.upper()})!</b>\n\n"
            f"{pe('check')} <b>24/7 HOSTING ACTIVE</b>\n"
            f"{pe('check')} <b>AUTO RESTART ENABLED</b>\n"
            f"{pe('check')} <b>UNLIMITED BOTS SUPPORTED</b>{extra_note}\n\n"
            f"{pe('rocket')} <b>AUR BOTS HOST KARNE KE LIYE 🚀 HOST MY BOT DABAO!</b>"
        )
        try:
            await status_msg.edit_text(final_text, parse_mode="HTML")
        except Exception:
            await update.message.reply_text(
                final_text, parse_mode="HTML", reply_markup=get_main_keyboard(uid)
            )
    except Exception as e:
        err_text = f"{pe('cross')} <b>LAUNCH ERROR: {str(e)}</b>"
        append_log(folder, f"LAUNCH ERROR: {e}")
        try:
            await status_msg.edit_text(err_text, parse_mode="HTML")
        except Exception:
            await update.message.reply_text(
                err_text, parse_mode="HTML", reply_markup=get_main_keyboard(uid)
            )

    return ConversationHandler.END


async def cancel_hosting_conv(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    context.user_data.pop("new_bot_key", None)
    context.user_data.pop("token", None)
    await update.message.reply_text(
        f"{pe('check')} <b>HOSTING SETUP CANCELLED!</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )
    return ConversationHandler.END


async def my_bots_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    db = load_db()
    bots = db.get(str(uid), {}).get("bots", {})

    if not bots:
        await update.message.reply_text(
            f"{pe('cross')} <b>ABHI KOI BOT HOST NAHI HAI!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )
        return

    lines = [f"{pe('robot')} <b>TUMHARE HOSTED BOTS:</b>\n"]
    for idx, (b_key, info) in enumerate(bots.items(), start=1):
        live_now = is_bot_live(uid, b_key)
        status_badge = (
            f"{pe('check')} <b>LIVE 24/7</b>"
            if (info.get("active") and live_now)
            else f"{pe('cross')} <b>OFF / RESTARTING</b>"
        )
        started_str = time.ctime(info.get("started", time.time())).upper()
        lines.append(
            f"{idx}. <b>{b_key.upper()}</b> — {status_badge}\n"
            f"   {pe('bolt')} <b>STARTED: {started_str}</b>"
        )

    await send_safe_html(update.message, "\n\n".join(lines), get_main_keyboard(uid))


async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    uid_str = str(uid)
    db = load_db()
    bots = db.get(uid_str, {}).get("bots", {})

    parts = (update.message.text or "").strip().split()
    raw_target = parts[1] if len(parts) > 1 else None
    target_key = sanitize_key(raw_target) if raw_target else None

    if raw_target and not target_key:
        await update.message.reply_text(
            f"{pe('cross')} <b>INVALID BOT NAME!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )
        return

    stopped_any = False
    for b_key, info in list(bots.items()):
        if target_key and b_key != target_key:
            continue
        stop_user_bot_process(uid, b_key)
        info["active"] = False
        stopped_any = True

    save_db(db)
    if stopped_any:
        msg = (
            f"{pe('cross')} <b>{target_key.upper()} BAND KAR DIYA GAYA!</b>"
            if target_key
            else f"{pe('cross')} <b>TUMHARE SABHI BOTS BAND KAR DIYE GAYE!</b>"
        )
    else:
        msg = f"{pe('cross')} <b>KOI ACTIVE BOT NAHI MILA!</b>"

    await update.message.reply_text(
        msg, parse_mode="HTML", reply_markup=get_main_keyboard(uid)
    )


async def restart_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    uid_str = str(uid)
    db = load_db()
    bots = db.get(uid_str, {}).get("bots", {})

    if not bots:
        await update.message.reply_text(
            f"{pe('cross')} <b>PEHLE KOI BOT HOST KARO!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )
        return

    anim = await update.message.reply_text(
        f"{pe('gear')} <b>RESTARTING BOTS...</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )
    restarted = []
    failed = []
    for b_key, info in bots.items():
        if info.get("token"):
            try:
                stop_user_bot_process(uid, b_key)
                info["active"] = True
                start_user_bot(uid, b_key, info["token"])
                restarted.append(b_key.upper())
            except Exception as e:
                failed.append(f"{b_key.upper()} ({e})")
                append_log(get_bot_folder(uid, b_key), f"RESTART ERROR: {e}")

    save_db(db)
    await animate_text(
        anim,
        [
            f"{pe('gear')} <b>STOPPING OLD PROCESSES...</b>",
            f"{pe('bolt')} <b>STARTING FRESH PROCESSES...</b>",
        ],
        delay=0.25,
    )
    summary = f"{pe('check')} <b>RESTART COMPLETE: {', '.join(restarted) if restarted else 'NONE'}!</b>"
    if failed:
        summary += f"\n{pe('cross')} <b>FAILED: {', '.join(failed)}</b>"
    try:
        await anim.edit_text(summary, parse_mode="HTML")
    except Exception:
        await update.message.reply_text(
            summary, parse_mode="HTML", reply_markup=get_main_keyboard(uid)
        )


async def logs_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    db = load_db()
    bots = db.get(str(uid), {}).get("bots", {})

    if not bots:
        await update.message.reply_text(
            f"{pe('cross')} <b>KOI LOGS NAHI MILE!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )
        return

    parts = (update.message.text or "").strip().split()
    requested = sanitize_key(parts[1]) if len(parts) > 1 else None
    target_key = requested if requested in bots else list(bots.keys())[-1]
    log_path = os.path.join(get_bot_folder(uid, target_key), "logs.txt")

    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()[-1800:].strip()
        if not content:
            content = "No logs yet..."
        safe_content = (
            content.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        await send_safe_html(
            update.message,
            f"{pe('folder')} <b>LOGS ({target_key.upper()}):</b>\n<pre>{safe_content}</pre>",
            get_main_keyboard(uid),
        )
    except Exception:
        await update.message.reply_text(
            f"{pe('cross')} <b>LOGS FILE NAHI MILI!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )


async def premium_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    await update.message.reply_text(
        f"{pe('crown')} <b>PREMIUM PLAN - ₹99 / MONTH</b>\n\n"
        f"{pe('diamond')} <b>UNLIMITED 24/7 BOTS</b>\n"
        f"{pe('bolt')} <b>PRIORITY AUTO-RESTART</b>\n"
        f"{pe('rocket')} <b>HIGH SPEED DEPLOYMENT</b>\n\n"
        f"{pe('star')} <b>CONTACT ADMIN: {ADMIN_USERNAME.upper()}</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )


async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid != ADMIN_ID:
        return
    db = load_db()
    total_users = len(db)
    total_bots = sum(len(u.get("bots", {})) for u in db.values() if isinstance(u, dict))
    active_bots = sum(
        1
        for u in db.values()
        if isinstance(u, dict)
        for b in u.get("bots", {}).values()
        if isinstance(b, dict) and b.get("active")
    )
    with bots_lock:
        live_procs = sum(
            1 for entry in running_bots.values()
            if entry.get("proc") and entry["proc"].poll() is None
        )
    await update.message.reply_text(
        f"{pe('crown')} <b>ADMIN PANEL STATS</b>\n\n"
        f"{pe('star')} <b>TOTAL USERS: {total_users}</b>\n"
        f"{pe('robot')} <b>TOTAL HOSTED BOTS: {total_bots}</b>\n"
        f"{pe('check')} <b>ACTIVE BOTS: {active_bots}</b>\n"
        f"{pe('gear')} <b>LIVE PROCESSES: {live_procs}</b>",
        parse_mode="HTML",
        reply_markup=get_main_keyboard(uid),
    )


async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid != ADMIN_ID:
        return
    db = load_db()
    if not db:
        await update.message.reply_text(
            f"{pe('cross')} <b>KOI USER NAHI HAI!</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )
        return

    lines = [f"{pe('crown')} <b>ALL REGISTERED USERS:</b>\n"]
    for u_id, info in db.items():
        if not isinstance(info, dict):
            continue
        uname = f"@{info.get('username')}" if info.get("username") else u_id
        bots_map = info.get("bots", {})
        b_count = len(bots_map)
        a_count = sum(1 for b in bots_map.values() if isinstance(b, dict) and b.get("active"))
        lines.append(
            f"{pe('diamond')} <b>{uname.upper()}</b> | <b>BOTS: {b_count}</b> | <b>LIVE: {a_count}</b>"
        )

    await send_safe_html(update.message, "\n".join(lines), get_main_keyboard(uid))


async def keyboard_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    txt = (update.message.text or "").strip().upper()
    if txt == "🚀 HOST MY BOT":
        return await host_start(update, context)
    elif txt == "📂 UPLOAD FILE":
        return await prompt_upload_file(update, context)
    elif txt == "🤖 MY BOTS":
        return await my_bots_cmd(update, context)
    elif txt == "📋 LOGS":
        return await logs_cmd(update, context)
    elif txt == "🔄 RESTART":
        return await restart_cmd(update, context)
    elif txt == "🛑 STOP BOT":
        return await stop_cmd(update, context)
    elif txt == "👑 PREMIUM":
        return await premium_cmd(update, context)
    elif txt == "👨‍💼 ADMIN PANEL":
        return await admin_cmd(update, context)
    elif txt == "👥 ALL USERS":
        return await users_cmd(update, context)
    elif txt == "⏭️ SKIP":
        await update.message.reply_text(
            f"{pe('bolt')} <b>SKIP SIRF STEP 3/3 (REQUIREMENTS) KE WAQT KAAM KARTA HAI.</b>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard(uid),
        )


if __name__ == "__main__":
    if not HOST_TOKEN:
        raise SystemExit(
            "HOST_TOKEN environment variable is missing. "
            "Set it in your hosting provider's Environment Variables."
        )
    if ADMIN_ID <= 0:
        raise SystemExit(
            "ADMIN_ID environment variable is missing or invalid. "
            "Set it to your numeric Telegram user ID."
        )

    app = (
        Application.builder()
        .token(HOST_TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("host", host_start),
            MessageHandler(filters.Regex("^🚀 HOST MY BOT$"), host_start),
            MessageHandler(filters.Regex("^📂 UPLOAD FILE$"), prompt_upload_file),
        ],
        states={
            ASK_FILE: [
                MessageHandler(filters.Document.ALL, get_file),
                MessageHandler(filters.Regex("^🚀 HOST MY BOT$"), host_start),
                MessageHandler(filters.Regex("^📂 UPLOAD FILE$"), prompt_upload_file),
            ],
            ASK_TOKEN: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, get_token),
                MessageHandler(filters.Regex("^🚀 HOST MY BOT$"), host_start),
            ],
            ASK_REQ: [
                MessageHandler(filters.Document.ALL, get_req),
                MessageHandler(filters.Regex("^⏭️ SKIP$"), get_req),
                CommandHandler("skip", get_req),
                MessageHandler(filters.TEXT & ~filters.COMMAND, get_req),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_hosting_conv),
            CommandHandler("stop", stop_cmd),
            MessageHandler(filters.Regex("^🛑 STOP BOT$"), stop_cmd),
        ],
        allow_reentry=True,
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CommandHandler("mybots", my_bots_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CommandHandler("restart", restart_cmd))
    app.add_handler(CommandHandler("logs", logs_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, keyboard_router))

    print("HOST-X PRO 24/7 COLORFUL EDITION STARTED...")
    app.run_polling()
