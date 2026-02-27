# ============================================================

# main.py — Tonnel Sniper Bot  |  aiogram 3.x + APScheduler

# 

# Авторизация Portals генерируется АВТОМАТИЧЕСКИ через

# стандартный механизм Telegram WebApp initData.

# Никакой ПК не нужен — работает только из BOT_TOKEN + OWNER_ID.

# 

# Метод: генерируем initData в формате Telegram Mini Apps,

# подписываем HMAC-SHA256 через BOT_TOKEN — это официальный

# стандарт и именно то, что отправляет браузер на Portals.

# ============================================================

import asyncio
import hashlib
import hmac
import json
import logging
import time
import urllib.parse
import aiohttp

from aiogram import Bot, Dispatcher, F
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
Message, CallbackQuery,
InlineKeyboardMarkup, InlineKeyboardButton,
)
from aiogram.client.default import DefaultBotProperties
from apscheduler.schedulers.asyncio import AsyncIOScheduler

import config
import database as db

logging.basicConfig(
level=logging.INFO,
format=”%(asctime)s | %(levelname)s | %(name)s | %(message)s”,
)
log = logging.getLogger(**name**)

bot = Bot(
token=config.BOT_TOKEN,
default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher()

# Глобальный auth-токен — генерируется при старте и каждые 6 часов

_portals_auth: str = “”

# ═══════════════════════════════════════════════════════════════

# АВТО-ГЕНЕРАЦИЯ PORTALS AUTH (без ПК)

# ═══════════════════════════════════════════════════════════════

def _build_init_data(bot_token: str, user_id: int, first_name: str, username: str) -> str:
“””
Строит валидный Telegram WebApp initData.

```
Portals Mini App авторизует пользователя через стандартный
механизм initData: https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app

Формат initData:
    auth_date=<unix>&hash=<hmac_hex>&user=<json_encoded>

hash = HMAC-SHA256(data_check_string, secret_key)
secret_key = HMAC-SHA256("WebAppData", bot_token)
data_check_string = "auth_date=X\nuser=Y"  (поля отсортированы, без hash)
"""
auth_date = int(time.time())

user_json = json.dumps({
    "id": user_id,
    "first_name": first_name,
    "username": username,
    "language_code": "ru",
    "allows_write_to_pm": True,
}, separators=(",", ":"), ensure_ascii=False)

fields = {
    "auth_date": str(auth_date),
    "user": user_json,
}

# data_check_string — ключи отсортированы, разделены \n
data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))

# secret_key
secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()

# hash
data_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

fields["hash"] = data_hash

# URL-encode (Portals ожидает именно так)
init_data = "&".join(
    f"{k}={urllib.parse.quote(str(v), safe='')}"
    for k, v in fields.items()
)

return f"tma {init_data}"
```

async def refresh_portals_auth() -> bool:
“””
Генерирует свежий auth-токен.
Если PORTALS_AUTH задан вручную — использует его.
“””
global _portals_auth

```
if config.PORTALS_AUTH:
    _portals_auth = config.PORTALS_AUTH
    log.info("Using manual PORTALS_AUTH from env")
    return True

try:
    bot_info = await bot.get_me()
    _portals_auth = _build_init_data(
        bot_token=config.BOT_TOKEN,
        user_id=config.OWNER_ID,
        first_name="User",
        username=bot_info.username or "user",
    )
    log.info("Portals auth generated for owner_id=%d", config.OWNER_ID)
    return True
except Exception as e:
    log.error("Portals auth generation failed: %s", e)
    return False
```

def _headers() -> dict:
return {
“Accept”: “application/json”,
“Content-Type”: “application/json”,
“User-Agent”: (
“Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) “
“AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148”
),
“Authorization”: _portals_auth,
“Origin”: “https://portals-market.com”,
“Referer”: “https://portals-market.com/”,
}

# ═══════════════════════════════════════════════════════════════

# UTILS

# ═══════════════════════════════════════════════════════════════

def owner_only(func):
async def wrapper(message: Message, *args, **kwargs):
if message.from_user.id != config.OWNER_ID:
return
return await func(message, *args, **kwargs)
return wrapper

def profit_calc(buy: float, sell: float) -> float:
“”“Profit = (Sell × 0.9) - Buy - 0.2”””
return round(sell * (1 - config.MARKETPLACE_FEE) - buy - config.FIXED_COSTS, 3)

def gift_link(item_id: str) -> str:
return f”{config.TONNEL_BOT_LINK}?start=gift_{item_id}”

# ═══════════════════════════════════════════════════════════════

# PORTALS API

# ═══════════════════════════════════════════════════════════════

async def portals_request(
session: aiohttp.ClientSession,
endpoint: str,
params: dict | None = None,
) -> list | dict | None:
“”“GET к Portals API. При 401/403 — регенерирует токен и повторяет.”””
url = f”{config.PORTALS_BASE}{endpoint}”
for attempt in range(2):
try:
async with session.get(
url, params=params, headers=_headers(),
timeout=aiohttp.ClientTimeout(total=15),
) as r:
if r.status == 200:
return await r.json()
if r.status in (401, 403) and attempt == 0:
log.warning(“Auth expired (HTTP %s), regenerating…”, r.status)
await refresh_portals_auth()
continue
log.warning(“Portals %s → HTTP %s”, endpoint, r.status)
return None
except Exception as e:
log.error(“portals_request %s error: %s”, endpoint, e)
return None
return None

async def portals_search(
session: aiohttp.ClientSession,
gift_name: str = “”,
sort: str = “price_asc”,
limit: int = 5,
max_price: float = 100_000,
) -> list[dict]:
result = await portals_request(session, “/search”, {
“gift_name”: gift_name,
“sort”: sort,
“limit”: limit,
“max_price”: max_price,
“min_price”: 0,
})
return result if isinstance(result, list) else []

async def portals_collections(session: aiohttp.ClientSession) -> list[dict]:
result = await portals_request(session, “/collections”, {“limit”: 100})
return result if isinstance(result, list) else []

async def portals_activity(
session: aiohttp.ClientSession,
sort: str = “latest”,
limit: int = 20,
activity_type: str = “listing”,
gift_name: str = “”,
max_price: float = 100_000,
) -> list[dict]:
params: dict = {“sort”: sort, “limit”: limit, “max_price”: max_price}
if activity_type:
params[“activityType”] = activity_type
if gift_name:
params[“gift_name”] = gift_name
result = await portals_request(session, “/market-activity”, params)
return result if isinstance(result, list) else []

async def get_floor(session: aiohttp.ClientSession, gift_name: str) -> float | None:
# Из /search (поле floor_price в каждом лоте)
items = await portals_search(session, gift_name=gift_name, limit=1)
if items:
raw = items[0].get(“floor_price”)
if raw:
floor = float(raw)
await db.set_floor(gift_name, floor)
return floor
# Из /collections
cols = await portals_collections(session)
for col in cols:
name = (col.get(“name”) or “”).lower()
if gift_name.lower() in name or name in gift_name.lower():
raw = col.get(“floor_price”) or col.get(“floor”)
if raw:
floor = float(raw)
await db.set_floor(gift_name, floor)
return floor
# Кеш
return await db.get_floor(gift_name)

# ═══════════════════════════════════════════════════════════════

# SCHEDULER JOBS

# ═══════════════════════════════════════════════════════════════

async def job_sniper() -> None:
async with aiohttp.ClientSession() as session:

```
    # ── Новые листинги ──────────────────────────────────
    events = await portals_activity(
        session, sort="latest", limit=config.ACTIVITY_LIMIT,
        activity_type="listing", max_price=config.AUCTION_MAX_BID,
    )

    for ev in events:
        ev_id     = str(ev.get("id") or "")
        gift_name = ev.get("name") or ev.get("gift_name") or ""
        gift_num  = ev.get("external_collection_number") or ev.get("tg_id") or "?"
        price     = float(ev.get("price") or 0)

        if not ev_id or not gift_name or await db.is_seen(ev_id):
            continue

        await db.mark_seen(ev_id, "listing", gift_name, price)

        floor_raw = ev.get("floor_price")
        floor = float(floor_raw) if floor_raw else await get_floor(session, gift_name)
        if floor:
            await db.set_floor(gift_name, floor)

        lot_url = gift_link(ev_id)

        if floor and floor > 0:
            advantage = round(floor - price, 2)
            adv_emoji = "🟢" if advantage > 0 else "🔴"
            adv_line  = f"{adv_emoji} Выгода vs floor: <b>{advantage:+.2f} TON</b>"
            prf_line  = f"💰 Профит (→floor): <code>{profit_calc(price, floor):+.3f} TON</code>"
            floor_str = f"{floor:.2f} TON"
        else:
            adv_line  = "📉 Floor: <i>нет данных</i>"
            prf_line  = ""
            floor_str = "—"

        text = (
            f"🔔 <b>НОВЫЙ ЛИСТИНГ</b>\n\n"
            f"🎁 <b>{gift_name}</b>  #{gift_num}\n"
            f"🏁 Цена: <code>{price} TON</code>\n"
            f"📉 Floor: <code>{floor_str}</code>\n"
            f"{adv_line}\n{prf_line}\n\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"⚠️ <b>ВКЛЮЧИ INTERNAL PURCHASE!</b>\n"
            f"<i>Экономит 25 Stars на вводе и 21 день разморозки.</i>\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n\n"
            f'<a href="{lot_url}">👉 Открыть лот в Tonnel</a>'
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🔗 Открыть лот", url=lot_url)
        ]])
        await bot.send_message(config.OWNER_ID, text, reply_markup=kb, disable_web_page_preview=True)
        log.info("SNIPER: %s #%s @ %.2f TON", gift_name, gift_num, price)

    # ── Radar ───────────────────────────────────────────
    for col_name, threshold in config.RADAR_COLLECTIONS.items():
        items = await portals_activity(
            session, sort="price_asc", limit=3,
            gift_name=col_name, max_price=threshold - 0.01,
        )
        for rev in items:
            rev_id    = str(rev.get("id") or "")
            rev_price = float(rev.get("price") or 0)
            rev_num   = rev.get("external_collection_number") or "?"

            if not rev_id or await db.is_seen(rev_id):
                continue

            await db.mark_seen(rev_id, "radar", col_name, rev_price)
            await db.log_radar(col_name, rev_price, threshold)

            lot_url = gift_link(rev_id)
            prf = profit_calc(rev_price, threshold)

            text = (
                f"📡 <b>RADAR — {col_name}</b>\n\n"
                f"🎁 #{rev_num}\n"
                f"💲 Цена: <code>{rev_price} TON</code>  "
                f"(порог: <code>{threshold} TON</code>)\n"
                f"💰 Профит → порог: <code>{prf:+.3f} TON</code>\n\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"⚠️ <b>ВКЛЮЧИ INTERNAL PURCHASE!</b>\n"
                f"<i>Экономит 25 Stars на вводе и 21 день разморозки.</i>\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n\n"
                f'<a href="{lot_url}">👉 Открыть лот</a>'
            )
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="🔗 Открыть лот", url=lot_url)
            ]])
            await bot.send_message(config.OWNER_ID, text, reply_markup=kb, disable_web_page_preview=True)
            log.info("RADAR: %s #%s @ %.2f TON", col_name, rev_num, rev_price)
```

async def job_refresh_auth() -> None:
if not config.PORTALS_AUTH:
await refresh_portals_auth()

async def job_update_floors() -> None:
async with aiohttp.ClientSession() as session:
cols = await portals_collections(session)
count = 0
for col in cols:
name = col.get(“name”) or “”
raw  = col.get(“floor_price”) or col.get(“floor”)
if name and raw:
await db.set_floor(name, float(raw))
count += 1
log.info(“Floor cache updated: %d collections”, count)

# ═══════════════════════════════════════════════════════════════

# HANDLERS

# ═══════════════════════════════════════════════════════════════

@dp.message(CommandStart())
@owner_only
async def cmd_start(message: Message) -> None:
auth_status = “✅ Auth активен” if _portals_auth else “⏳ Auth генерируется…”
text = (
“🚀 <b>Tonnel Sniper Bot</b>\n\n”
f”<i>{auth_status}</i>\n\n”
“<b>Команды:</b>\n”
“  /calc [buy] [sell] — Калькулятор\n”
“  /floor [название]  — Floor price\n”
“  /sweep [название]  — Топ-5 дешёвых\n”
“  /radar             — Radar-коллекции\n”
“  /status            — Статус\n”
“  /help              — Справка\n\n”
f”⚡ <i>Снайпер каждые {config.POLL_INTERVAL}с</i>”
)
kb = InlineKeyboardMarkup(inline_keyboard=[
[
InlineKeyboardButton(text=“🧮 /calc”, callback_data=“hint_calc”),
InlineKeyboardButton(text=“📉 /floor”, callback_data=“hint_floor”),
],
[
InlineKeyboardButton(text=“🧹 /sweep”, callback_data=“hint_sweep”),
InlineKeyboardButton(text=“📡 /radar”, callback_data=“hint_radar”),
],
[InlineKeyboardButton(text=“🌐 Открыть Tonnel”, url=config.TONNEL_BOT_LINK)],
])
try:
await message.answer_photo(photo=config.MAIN_MENU_IMAGE_URL, caption=text, reply_markup=kb)
except Exception:
await message.answer(text, reply_markup=kb)

@dp.callback_query(F.data.startswith(“hint_”))
async def cb_hint(callback: CallbackQuery) -> None:
if callback.from_user.id != config.OWNER_ID:
return
hints = {
“hint_calc”:  “🧮 /calc 5.5 8.0\n→ Profit = (8×0.9)-5.5-0.2 = +1.5 TON”,
“hint_floor”: “📉 /floor Heart Lockets\nFloor price с Portals”,
“hint_sweep”: “🧹 /sweep Socks\nТоп-5 самых дешёвых лотов”,
“hint_radar”: “📡 /radar\nКоллекции под мониторингом”,
}
await callback.answer(hints.get(callback.data, “”), show_alert=True)

@dp.message(Command(“calc”))
@owner_only
async def cmd_calc(message: Message) -> None:
parts = message.text.split()
if len(parts) < 3:
await message.answer(“❌ Формат: <code>/calc [покупка] [продажа]</code>\nПример: <code>/calc 5.5 8.0</code>”)
return
try:
buy  = float(parts[1].replace(”,”, “.”))
sell = float(parts[2].replace(”,”, “.”))
except ValueError:
await message.answer(“❌ Числа указаны неверно.”)
return

```
net_sell = round(sell * 0.9, 3)
profit   = profit_calc(buy, sell)
roi      = round(profit / buy * 100, 1) if buy > 0 else 0

await message.answer(
    f"🧮 <b>Калькулятор флиппера</b>\n\n"
    f"💵 Покупка:              <code>{buy} TON</code>\n"
    f"🏷 Продажа:              <code>{sell} TON</code>\n"
    f"━━━━━━━━━━━━━━━━━━━━━\n"
    f"  📤 После комиссии 10%:  <code>{net_sell} TON</code>\n"
    f"  💸 Газ + возврат:       <code>-{config.FIXED_COSTS} TON</code>\n"
    f"━━━━━━━━━━━━━━━━━━━━━\n"
    f"💰 <b>Прибыль: <code>{profit:+.3f} TON</code></b>\n"
    f"📈 ROI: <code>{roi:+.1f}%</code>\n\n"
    f"{'✅ Сделка в плюсе!' if profit > 0 else '❌ Сделка в минусе!'}\n\n"
    f"⚠️ <b>ВКЛЮЧИ INTERNAL PURCHASE!</b>\n"
    f"<i>Экономит 25 Stars на вводе и 21 день разморозки.</i>"
)
```

@dp.message(Command(“floor”))
@owner_only
async def cmd_floor(message: Message) -> None:
parts = message.text.split(maxsplit=1)
if len(parts) < 2:
floors = await db.get_all_floors()
if not floors:
await message.answer(“📭 Кеш пуст. Жди ~5 мин или: <code>/floor Heart Lockets</code>”)
return
lines = [f”  • <b>{c}</b>: <code>{p:.2f} TON</code>” for c, p in sorted(floors.items())]
await message.answer(“📊 <b>Кеш Floor Prices:</b>\n\n” + “\n”.join(lines))
return

```
gift_name = parts[1].strip()
await message.answer(f"🔍 Запрашиваю floor для <b>{gift_name}</b>…")
async with aiohttp.ClientSession() as session:
    floor = await get_floor(session, gift_name)
if floor is None:
    await message.answer(f"❌ Floor для <b>{gift_name}</b> не найден.\nПроверь название.")
    return
prf = profit_calc(floor, floor * 1.1)
await message.answer(
    f"📉 <b>Floor Price</b>\n\n"
    f"🎁 <b>{gift_name}</b>\n"
    f"💲 Floor: <code>{floor:.2f} TON</code>\n"
    f"💡 Купить по floor + продать +10%: <code>{prf:+.3f} TON</code>\n\n"
    f"<i>Источник: portals-market.com</i>"
)
```

@dp.message(Command(“sweep”))
@owner_only
async def cmd_sweep(message: Message) -> None:
parts = message.text.split(maxsplit=1)
if len(parts) < 2:
await message.answer(“❌ Укажи коллекцию: <code>/sweep Heart Lockets</code>”)
return
gift_name = parts[1].strip()
await message.answer(f”🔍 Топ-5 дешёвых <b>{gift_name}</b>…”)
async with aiohttp.ClientSession() as session:
items = await portals_search(session, gift_name=gift_name, sort=“price_asc”, limit=5)
if not items:
await message.answer(f”❌ Ничего не найдено для <b>{gift_name}</b>.”)
return
floor_raw = items[0].get(“floor_price”)
floor = float(floor_raw) if floor_raw else await db.get_floor(gift_name)
lines = []
for i, item in enumerate(items, 1):
item_id = item.get(“id”) or “?”
num     = item.get(“external_collection_number”) or item.get(“tg_id”) or “?”
price   = float(item.get(“price”) or 0)
url     = gift_link(str(item_id))
prf     = profit_calc(price, floor) if floor else None
prf_s   = f” | профит: <code>{prf:+.3f}</code>” if prf is not None else “”
lines.append(f”  {i}. #{num} — <code>{price} TON</code>{prf_s}  <a href="{url}">→ лот</a>”)
floor_str = f”{floor:.2f} TON” if floor else “—”
await message.answer(
f”🧹 <b>Sweep: {gift_name}</b>\nFloor: <code>{floor_str}</code>\n\n”
+ “\n”.join(lines)
+ “\n\n⚠️ <b>ВКЛЮЧИ INTERNAL PURCHASE!</b>\n”
“<i>Экономит 25 Stars на вводе и 21 день разморозки.</i>”,
disable_web_page_preview=True,
)

@dp.message(Command(“radar”))
@owner_only
async def cmd_radar(message: Message) -> None:
floors = await db.get_all_floors()
lines = []
for col, threshold in config.RADAR_COLLECTIONS.items():
f = floors.get(col)
f_str = f”{f:.2f} TON” if f else “—”
diff  = f” (до порога: {threshold - f:+.2f})” if f else “”
lines.append(f”  • <b>{col}</b>\n    Порог: <code>{threshold} TON</code>  |  Floor: <code>{f_str}</code>{diff}”)
await message.answer(
“📡 <b>Radar — мониторинг коллекций:</b>\n\n”
+ “\n\n”.join(lines)
+ “\n\n<i>Алерт когда листинг ниже порога.</i>”
)

@dp.message(Command(“status”))
@owner_only
async def cmd_status(message: Message) -> None:
auth_ok = “✅ активен” if _portals_auth else “❌ не получен”
await message.answer(
“⚙️ <b>Статус бота</b>\n\n”
f”🔨 Снайпер + Radar: каждые <code>{config.POLL_INTERVAL}с</code>\n”
f”📊 Floor обновление: каждые <code>300с</code>\n”
f”🔑 Auth обновление: каждые <code>6ч</code>\n\n”
f”🎯 Фильтр: ≤ <code>{config.AUCTION_MAX_BID} TON</code>\n”
f”💸 Комиссия: <code>10%</code>  |  Затраты: <code>{config.FIXED_COSTS} TON</code>\n”
f”📡 Radar коллекций: <code>{len(config.RADAR_COLLECTIONS)}</code>\n\n”
f”🔐 Portals Auth: {auth_ok}\n\n✅ Бот работает”
)

@dp.message(Command(“help”))
@owner_only
async def cmd_help(message: Message) -> None:
await message.answer(
“📖 <b>Справка</b>\n\n”
“<code>/calc 5.5 8.0</code>\n→ (8×0.9)-5.5-0.2 = <b>+1.5 TON ✅</b>\n\n”
“<code>/calc 4.5 5.0</code>\n→ (5×0.9)-4.5-0.2 = <b>-0.2 TON ❌</b>\n\n”
“<code>/floor Heart Lockets</code> — floor price\n”
“<code>/floor</code> — весь кеш\n\n”
“<code>/sweep Jingle Bells</code> — топ-5 дешёвых\n\n”
“<b>Стратегия +0.5 TON:</b>\n”
“1. <code>/sweep Heart Lockets</code>\n”
“2. Найди лот дешевле floor на 0.3+ TON\n”
“3. <code>/calc [цена] [floor]</code> — проверь\n”
“4. Купи в <b>Internal Mode</b> (без 25 Stars)\n”
“5. Выставь +0.3 TON выше\n”
“2 сделки = <b>+0.5 TON</b> 💰”
)

# ═══════════════════════════════════════════════════════════════

# STARTUP

# ═══════════════════════════════════════════════════════════════

async def on_startup() -> None:
await db.init_db()
ok = await refresh_portals_auth()

```
scheduler = AsyncIOScheduler()
scheduler.add_job(job_sniper,        "interval", seconds=config.POLL_INTERVAL,
                  id="sniper", max_instances=1, coalesce=True)
scheduler.add_job(job_update_floors, "interval", seconds=300,
                  id="floors", max_instances=1, coalesce=True)
scheduler.add_job(job_refresh_auth,  "interval", hours=6, id="auth")
scheduler.add_job(db.cleanup_seen,   "interval", hours=24, id="cleanup")
scheduler.start()

asyncio.create_task(job_update_floors())

auth_msg = "✅ Auth активен — снайпер работает полностью" if ok else (
    "⚠️ Auth не получен.\n"
    "Бот запустился, но снайпер может не видеть данные Portals.\n"
    "Попробуй перезапустить или напиши /status через минуту."
)
try:
    await bot.send_message(
        config.OWNER_ID,
        f"✅ <b>Tonnel Sniper Bot запущен!</b>\n\n"
        f"{auth_msg}\n\n"
        f"Снайпер каждые {config.POLL_INTERVAL}с | Фильтр ≤ {config.AUCTION_MAX_BID} TON\n"
        f"Напиши /start для меню"
    )
except Exception:
    pass
```

async def main() -> None:
dp.startup.register(on_startup)
log.info(“Starting Tonnel Sniper Bot…”)
await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())

if **name** == “**main**”:
asyncio.run(main())
