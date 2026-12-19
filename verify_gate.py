"""
TYNEX GLORY (VIP) - Device verification gate + Telegram bot (@TONNY_143_BOT)

Flow
  1. New device opens the site  -> redirected to /verify
  2. /verify sends the user to the Telegram bot, user taps "Verify" and the bot
     hands out a DEVICE VERIFICATION KEY (taken from token.txt, removed from the
     pool the moment it is issued).
  3. User pastes the key on /verify. The key works ONCE, on ONE device, then it is
     deleted everywhere. The device is remembered, so the site never asks again.
  4. Verified users can also claim coupons from the bot (limits set by admin).

Files (next to app.py)
  token.txt           pool of available keys, one per line ('#' = comment)
  verify_state.json   issued keys, verified devices, telegram users
  verify_settings.json admin settings
  bot_token.txt       Telegram bot token (or env TG_BOT_TOKEN)
"""
import asyncio
import html
import json
import os
import re
import secrets
import time

import aiohttp
import aiohttp.web as web

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(BASE_DIR, "token.txt")
STATE_FILE = os.path.join(BASE_DIR, "verify_state.json")
SETTINGS_FILE = os.path.join(BASE_DIR, "verify_settings.json")
BOT_TOKEN_FILE = os.path.join(BASE_DIR, "bot_token.txt")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")

DEFAULT_SETTINGS = {
    "verify_required": True,       # turn the gate on/off
    "bot_username": "TONNY_143_BOT",
    "site_url": "",                # optional: adds an "Open website" button in the bot
    "coupon_enabled": True,        # coupons inside the bot
    "coupon_credits": 1,           # coins per coupon
    "coupon_daily_limit": 0,       # legacy daily limit disabled; cooldown controls claims
    "coupon_cooldown": 600,
    "required_channels": ["MrYamimFF1M", "MrTripleR10", "TYNEX_OFFICIAL", "MrTripleR_YT0"],
    "admin_ids": [8017553129],
    "coupon_autogen": True,        # bot makes a fresh coupon when the uploaded pool is empty
}

ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

_hooks = {}          # injected from app.py: load_coupons, save_coupons, current_user
_bot_status = {"running": False, "error": "", "username": "", "last_ok": 0}
_attempts = {}       # ip -> [timestamps]  (brute-force guard)


# ------------------------------------------------------------------ storage
def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(_read_json(SETTINGS_FILE, {}))
    return s


def save_settings(s):
    _write_json(SETTINGS_FILE, s)


def state():
    st = _read_json(STATE_FILE, {})
    st.setdefault("issued", {})     # folded key -> {key, tg_id, name, at}
    st.setdefault("devices", {})    # device_id -> {key, tg_id, at, ip, ua}
    st.setdefault("used", [])       # log of consumed keys (never reusable)
    st.setdefault("tg", {})         # tg_id -> {name, username, key, issued_at, verified, claims{date:n}}
    fixed = {}
    for k, v in st["issued"].items():
        v = dict(v)
        v.setdefault("key", k)
        fixed[kfold(v["key"])] = v
    st["issued"] = fixed
    return st


def save_state(st):
    _write_json(STATE_FILE, st)


def _rand(n):
    return "".join(secrets.choice(ALNUM) for _ in range(n))


def new_key():
    """TYNEX-KEY-966O7T"""
    return "TYNEX-KEY-" + _rand(6)


def new_coupon_code():
    """TYNEX-OFC-87UO7"""
    return "TYNEX-OFC-" + _rand(5)


def norm_key(k):
    """Keys can be anything. Only trim spaces / quotes around them."""
    return str(k or "").strip().strip("\"'`").strip()[:80]


def kfold(k):
    return norm_key(k).casefold()


def extract_tokens(text):
    """Read keys/coupons from .txt or .json text. Returns [(token, credits|None)]."""
    out, seen = [], set()

    def add(t, c=None):
        t = norm_key(t)
        if t and kfold(t) not in seen and not t.startswith("#"):
            seen.add(kfold(t))
            out.append((t, c))

    def split_add(x):
        for part in re.split(r"[\s,;]+", x):
            add(part)

    def walk(o):
        if isinstance(o, str):
            split_add(o)
        elif isinstance(o, list):
            for x in o:
                walk(x)
        elif isinstance(o, dict):
            f = next((k for k in ("key", "code", "coupon", "token", "id") if isinstance(o.get(k), str)), None)
            if f:
                c = next((o[k] for k in ("credits", "coins", "value") if isinstance(o.get(k), (int, float))), None)
                add(o[f], int(c) if c else None)
            else:
                for k, v in o.items():
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        add(k, int(v))
                    elif isinstance(v, (str, list, dict)):
                        walk(v)

    body = str(text or "").lstrip("\ufeff").strip()
    try:
        walk(json.loads(body))
    except ValueError:
        for line in body.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                split_add(line)
    return out


def pool_read():
    keys = []
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    keys.append(norm_key(line))
    except FileNotFoundError:
        pass
    seen, out = set(), []
    for k in keys:
        if kfold(k) not in seen:
            seen.add(kfold(k))
            out.append(k)
    return out


def pool_write(keys):
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write("# TYNEX device verification keys - one key per line.\n")
        f.write("# A key is removed from this file the moment the Telegram bot hands it to a user.\n")
        f.write("# You can add keys by hand here or from Admin Panel > Verify.\n")
        for k in keys:
            f.write(k + "\n")


def ensure_pool(default_count=50):
    if not os.path.exists(TOKEN_FILE):
        pool_write([new_key() for _ in range(default_count)])


# ------------------------------------------------------------------ device
def _ip(request):
    fwd = request.headers.get("X-Forwarded-For", "")
    return (fwd.split(",")[0].strip() if fwd else (request.remote or "")) or "?"


def device_id(request):
    d = request.cookies.get("tx_dev", "")
    return d if re.fullmatch(r"[a-f0-9]{32}", d or "") else ""


def is_verified(request):
    d = device_id(request)
    return bool(d) and d in state()["devices"]


def _set_dev_cookie(resp, dev):
    resp.set_cookie("tx_dev", dev, max_age=3650 * 86400, httponly=True, samesite="Lax", path="/")


def _rate_ok(ip, limit=8, window=600):
    now = time.time()
    arr = [t for t in _attempts.get(ip, []) if now - t < window]
    if len(arr) >= limit:
        _attempts[ip] = arr
        return False
    arr.append(now)
    _attempts[ip] = arr
    return True


# ------------------------------------------------------------------ middleware
_EXEMPT = ("/assets/", "/favicon.ico", "/verify", "/api/verify/", "/api/ping",
           "/admin", "/api/admin/")


@web.middleware
async def gate_middleware(request, handler):
    path = request.path
    if request.method == "OPTIONS" or any(path == p or path.startswith(p) for p in _EXEMPT):
        return await handler(request)
    if not settings().get("verify_required", True):
        return await handler(request)
    if is_verified(request):
        return await handler(request)
    cu = _hooks.get("current_user")
    try:
        s = cu(request) if cu else None
    except Exception:
        s = None
    if s and s.get("is_admin"):
        return await handler(request)
    if path.startswith("/api/"):
        return web.json_response({"ok": False, "error": "Device not verified", "verify": True}, status=403)
    raise web.HTTPFound("/verify")


# ------------------------------------------------------------------ web handlers
async def serve_verify(request):
    try:
        host = request.headers.get("X-Forwarded-Host") or request.headers.get("Host", "")
        proto = request.headers.get("X-Forwarded-Proto", request.scheme)
        if host and proto == "https":
            ss = settings()
            clean_host = host.split(",")[0].strip()
            if clean_host and not any(ch in clean_host for ch in "/\\\\?# "):
                new_url = "https://" + clean_host
                if ss.get("site_url") != new_url:
                    ss["site_url"] = new_url
                    save_settings(ss)
    except Exception:
        pass
    if is_verified(request) or not settings().get("verify_required", True):
        raise web.HTTPFound("/")
    path = os.path.join(TEMPLATES_DIR, "verify.html")
    with open(path, "r", encoding="utf-8") as f:
        resp = web.Response(text=f.read(), content_type="text/html")
    if not device_id(request):
        _set_dev_cookie(resp, secrets.token_hex(16))
    return resp


async def api_verify_info(request):
    s = settings()
    return web.json_response({
        "ok": True,
        "verified": is_verified(request) or not s.get("verify_required", True),
        "bot": s.get("bot_username", "TONNY_143_BOT").lstrip("@"),
    })


async def api_verify_restore(request):
    """Cookie was wiped (WebView) but localStorage kept the device id -> re-trust it."""
    try:
        dev = str((await request.json()).get("device", ""))
    except Exception:
        dev = ""
    if re.fullmatch(r"[a-f0-9]{32}", dev) and dev in state()["devices"]:
        resp = web.json_response({"ok": True})
        _set_dev_cookie(resp, dev)
        return resp
    return web.json_response({"ok": False})


async def api_verify_submit(request):
    ip = _ip(request)
    if not _rate_ok(ip):
        return web.json_response({"ok": False, "error": "Too many attempts. Wait a few minutes."})
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Bad request"})
    key = norm_key(body.get("key"))
    if not key:
        return web.json_response({"ok": False, "error": "Paste your verification key"})

    dev = device_id(request) or secrets.token_hex(16)
    st = state()
    if dev in st["devices"]:
        resp = web.json_response({"ok": True, "device": dev, "already": True})
        _set_dev_cookie(resp, dev)
        return resp

    owner = None
    fk = kfold(key)
    if fk in st["issued"]:                        # handed out by the bot
        owner = st["issued"].pop(fk)
        key = owner.get("key", key)
    else:                                         # still in pool (given by admin by hand)
        pool = pool_read()
        hit = next((k for k in pool if kfold(k) == fk), None)
        if hit:
            pool.remove(hit)
            pool_write(pool)
            key = hit
            owner = {"tg_id": "", "name": "manual", "at": 0}
    if owner is None:
        used = any(kfold(u.get("key", "")) == fk for u in st["used"])
        return web.json_response({"ok": False, "error": "This key was already used." if used else "Wrong key."})

    now = time.time()
    st["devices"][dev] = {"key": key, "tg_id": str(owner.get("tg_id", "")), "at": now,
                          "ip": ip, "ua": request.headers.get("User-Agent", "")[:160]}
    st["used"].append({"key": key, "device": dev, "tg_id": str(owner.get("tg_id", "")), "at": now, "ip": ip})
    st["used"] = st["used"][-3000:]
    tg = st["tg"].get(str(owner.get("tg_id", "")))
    if tg:
        tg["verified"] = True
        tg["device"] = dev
        tg["verified_at"] = now
    save_state(st)
    resp = web.json_response({"ok": True, "device": dev})
    _set_dev_cookie(resp, dev)
    return resp


# ------------------------------------------------------------------ admin API
def _admin(request):
    cu = _hooks.get("current_user")
    s = cu(request) if cu else None
    return bool(s and s.get("is_admin"))


def _deny():
    return web.json_response({"ok": False, "error": "Unauthorized"})


def _bot_token():
    t = os.environ.get("TG_BOT_TOKEN", "").strip()
    if t:
        return t
    try:
        with open(BOT_TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


async def api_admin_overview(request):
    if not _admin(request):
        return _deny()
    st = state()
    pool = pool_read()
    day = time.strftime("%Y-%m-%d")
    claims_today = sum(int(u.get("claims", {}).get(day, 0)) for u in st["tg"].values())
    issued = [dict(v) for v in st["issued"].values()]
    issued.sort(key=lambda x: x.get("at", 0), reverse=True)
    devices = [{"device": d, **v} for d, v in st["devices"].items()]
    devices.sort(key=lambda x: x.get("at", 0), reverse=True)
    tgs = [{"tg_id": k, "name": v.get("name", ""), "username": v.get("username", ""),
            "verified": bool(v.get("verified")), "has_key": bool(v.get("key")),
            "claims_today": int(v.get("claims", {}).get(day, 0))} for k, v in st["tg"].items()]
    return web.json_response({
        "ok": True,
        "settings": settings(),
        "bot": {**_bot_status, "has_token": bool(_bot_token())},
        "stats": {"available": len(pool), "issued": len(issued), "used": len(st["used"]),
                  "devices": len(devices), "tg_users": len(st["tg"]), "claims_today": claims_today},
        "available": pool[:300], "issued": issued[:300], "devices": devices[:300], "tg": tgs[:300],
    })


async def api_admin_keys_add(request):
    if not _admin(request):
        return _deny()
    body = await request.json()
    pool = pool_read()
    have = {kfold(k) for k in pool} | set(state()["issued"].keys())
    added = skipped = 0
    for k, _c in extract_tokens(body.get("keys", "")):
        if kfold(k) in have:
            skipped += 1
            continue
        pool.append(k)
        have.add(kfold(k))
        added += 1
    pool_write(pool)
    return web.json_response({"ok": True, "added": added, "skipped": skipped, "available": len(pool)})


async def api_admin_coupons_import(request):
    """Upload coupon.txt / coupon.json. Codes may look like anything, e.g. TYNEX-OFC-87UO7."""
    if not _admin(request):
        return _deny()
    body = await request.json()
    default_credits = max(1, min(100000, int(body.get("credits", 1) or 1)))
    pooled = bool(body.get("pool", True))
    load_c, save_c = _hooks["load_coupons"], _hooks["save_coupons"]
    coupons = load_c()
    have = {kfold(k) for k in coupons}
    added = skipped = 0
    now = time.time()
    for code, c in extract_tokens(body.get("coupons", "")):
        if kfold(code) in have:
            skipped += 1
            continue
        coupons[code] = {"credits": int(c or default_credits), "created": now, "used_by": None,
                         "source": "upload", "pool": pooled}
        have.add(kfold(code))
        added += 1
    save_c(coupons)
    return web.json_response({"ok": True, "added": added, "skipped": skipped})


async def api_admin_keys_generate(request):
    if not _admin(request):
        return _deny()
    body = await request.json()
    n = max(1, min(500, int(body.get("count", 10) or 10)))
    pool = pool_read()
    have = {kfold(k) for k in pool} | set(state()["issued"].keys())
    new = []
    while len(new) < n:
        k = new_key()
        if kfold(k) not in have:
            have.add(kfold(k))
            new.append(k)
    pool.extend(new)
    pool_write(pool)
    return web.json_response({"ok": True, "keys": new, "available": len(pool)})


async def api_admin_keys_delete(request):
    if not _admin(request):
        return _deny()
    body = await request.json()
    scope = body.get("scope", "available")
    key = norm_key(body.get("key"))
    if scope == "available":
        pool = [k for k in pool_read() if kfold(k) != kfold(key)] if key else []
        pool_write(pool)
    elif scope == "issued":
        st = state()
        st["issued"].pop(kfold(key), None)
        save_state(st)
    return web.json_response({"ok": True})


async def api_admin_device_revoke(request):
    if not _admin(request):
        return _deny()
    body = await request.json()
    st = state()
    dev = str(body.get("device", ""))
    info = st["devices"].pop(dev, None)
    if info:
        tg = st["tg"].get(str(info.get("tg_id", "")))
        if tg:
            tg["verified"] = False
    save_state(st)
    return web.json_response({"ok": True})


async def api_admin_tg_reset(request):
    """Allow a Telegram user to receive a fresh key."""
    if not _admin(request):
        return _deny()
    body = await request.json()
    tid = str(body.get("tg_id", ""))
    st = state()
    st["tg"].pop(tid, None)
    for k in [k for k, v in st["issued"].items() if str(v.get("tg_id")) == tid]:
        st["issued"].pop(k, None)
    save_state(st)
    return web.json_response({"ok": True})


async def api_admin_settings(request):
    if not _admin(request):
        return _deny()
    body = await request.json()
    s = settings()
    if "verify_required" in body:
        s["verify_required"] = bool(body["verify_required"])
    if "coupon_enabled" in body:
        s["coupon_enabled"] = bool(body["coupon_enabled"])
    if "coupon_autogen" in body:
        s["coupon_autogen"] = bool(body["coupon_autogen"])
    if "coupon_credits" in body:
        s["coupon_credits"] = max(1, min(1000, int(body["coupon_credits"] or 1)))
    if "coupon_daily_limit" in body:
        s["coupon_daily_limit"] = max(1, min(50, int(body["coupon_daily_limit"] or 1)))
    if "bot_username" in body:
        s["bot_username"] = re.sub(r"[^A-Za-z0-9_]", "", str(body["bot_username"]))[:64] or s["bot_username"]
    if "site_url" in body:
        u = str(body["site_url"]).strip()
        s["site_url"] = u if (u.startswith("https://") or u == "") else s.get("site_url", "")
    save_settings(s)
    tok = str(body.get("bot_token", "")).strip()
    if tok and re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{20,}", tok):
        with open(BOT_TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(tok)
        _bot_status["error"] = ""
    return web.json_response({"ok": True, "settings": s})


# ------------------------------------------------------------------ telegram bot
async def _tg(session, method, payload=None, timeout=40):
    token = _bot_token()
    async with session.post("https://api.telegram.org/bot%s/%s" % (token, method), json=payload or {},
                            timeout=aiohttp.ClientTimeout(total=timeout)) as r:
        return await r.json()



CHANNELS = [
    ("MrYamimFF1M", "https://t.me/MrYamimFF1M"),
    ("MrTripleR10", "https://t.me/MrTripleR10"),
    ("TYNEX_OFFICIAL", "https://t.me/TYNEX_OFFICIAL"),
    ("MrTripleR_YT0", "https://t.me/MrTripleR_YT0"),
]
ADMIN_IDS = {8017553129}
VP_LINK_FILE = os.path.join(BASE_DIR, "vp_link.txt")


def _vp_link():
    value = os.environ.get("VP_LINK", "").strip()
    if value:
        return value
    try:
        with open(VP_LINK_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _is_admin(u):
    try:
        return int(u.get("id", 0)) in set(int(x) for x in settings().get("admin_ids", ADMIN_IDS))
    except Exception:
        return False


async def _joined_all(session, user_id):
    for username, _url in CHANNELS:
        try:
            r = await _tg(session, "getChatMember", {"chat_id": "@" + username, "user_id": int(user_id)}, timeout=12)
            if not r.get("ok"):
                return False
            status = r.get("result", {}).get("status", "")
            if status not in ("creator", "administrator", "member"):
                return False
        except Exception:
            return False
    return True


def _join_kb():
    rows = [[{"text": "📢 Join @" + name, "url": url}] for name, url in CHANNELS]
    rows.append([{"text": "✅ Verify Membership", "callback_data": "check_join"}])
    return {"inline_keyboard": rows}


def _kb(verified, s, u=None):
    rows = [
        [{"text": "🔑 Get Verification Key", "callback_data": "key"}],
        [{"text": "🎟 Get VIP Coupon", "callback_data": "coupon"},
         {"text": "📊 My Status", "callback_data": "status"}],
    ]
    if s.get("site_url"):
        rows.append([{"text": "🌐 Go To Website & Redeem Your Code", "url": s["site_url"]}])
    if u:
        rows.append([{"text": "👥 My Referral Link", "callback_data": "referral"}])
    return {"inline_keyboard": rows}


WELCOME = (
    "👑 <b>TYNEX GLORY VIP</b>\n"
    "━━━━━━━━━━━━━━━━━━\n"
    "Welcome to the official premium verification board.\n\n"
    "🔐 <b>Device Verification Key</b> — one Telegram account, one key.\n"
    "🎟 <b>VIP Coupon</b> — unlock after 2 successful referrals; one claim every 10 minutes.\n\n"
    "⚠️ Leave any required channel and the bot services will stop working."
)


def _user_rec(st, u):
    tid = str(u["id"])
    rec = st["tg"].setdefault(tid, {"claims": {}, "referrals": [], "verified": False})
    rec["name"] = ((u.get("first_name") or "") + " " + (u.get("last_name") or "")).strip()
    rec["username"] = u.get("username", "")
    return tid, rec


def _register_referral(st, new_user, referrer_id):
    new_id = str(new_user["id"])
    referrer_id = str(referrer_id or "")
    if not referrer_id or referrer_id == new_id:
        return False
    if not referrer_id.isdigit():
        return False
    _tid, new_rec = _user_rec(st, new_user)
    if new_rec.get("referred_by"):
        return False
    parent = st["tg"].setdefault(referrer_id, {"claims": {}, "referrals": []})
    refs = parent.setdefault("referrals", [])
    if new_id in refs:
        new_rec["referred_by"] = referrer_id
        return False
    refs.append(new_id)
    new_rec["referred_by"] = referrer_id
    return True


def _give_key(u):
    st = state()
    tid, rec = _user_rec(st, u)
    if _is_admin(u):
        # Admin can receive a key without referrals; still only one key per Telegram account.
        pass
    if rec.get("verified") or rec.get("key"):
        save_state(st)
        return ("✅ <b>This Telegram account has already received/used its verification key.</b>\n"
                "One Telegram account can receive only one key."), bool(rec.get("verified"))
    pool = pool_read()
    if not pool:
        save_state(st)
        return "😕 No verification keys are available right now. Please try again later.", False
    key = pool.pop(0)
    pool_write(pool)
    st["issued"][kfold(key)] = {"key": key, "tg_id": tid, "name": rec["name"], "at": time.time()}
    rec["key"] = key
    rec["issued_at"] = time.time()
    save_state(st)
    return _key_msg(key), False


def _key_msg(key, again=False):
    return (
        "🔐 <b>DEVICE VERIFICATION KEY</b>%s\n\n"
        "<code>%s</code>\n\n"
        "⚠️ This is <b>NOT a coupon</b>. It unlocks the website on one device.\n"
        "• One-time use; one Telegram account gets one key.\n"
        "• Paste it on the website verification page.\n"
        "• Your verified browser stays remembered."
    ) % (" (your key)" if again else "", html.escape(key))


def _claim_coupon(u):
    s = settings()
    st = state()
    tid, rec = _user_rec(st, u)
    if not s.get("coupon_enabled", True):
        save_state(st)
        return "🎟 Coupons are temporarily disabled."
    if not rec.get("verified"):
        save_state(st)
        return "🔒 Verify your device first by getting your Device Verification Key and redeeming it on the website."
    is_admin = _is_admin(u)
    referral_count = len(set(rec.get("referrals", [])))
    if not is_admin and referral_count < 2:
        save_state(st)
        vp = _vp_link()
        msg = ("👥 <b>Two successful referrals are required to claim a VIP coupon.</b>\n"
               "Your referrals: <b>%d / 2</b>\n\n" % referral_count)
        if vp:
            msg += "Prefer not to refer? Use the alternative link:\n" + html.escape(vp)
        else:
            msg += "Prefer not to refer? Contact the administrator for the VP Link."
        return msg
    last = float(rec.get("last_coupon_at", 0) or 0)
    remaining = int(600 - (time.time() - last))
    if not is_admin and remaining > 0:
        return "⏳ Next coupon available in <b>%d min %d sec</b>." % (remaining // 60, remaining % 60)
    load_c, save_c = _hooks.get("load_coupons"), _hooks.get("save_coupons")
    if not load_c or not save_c:
        return "⚠️ Coupon system is unavailable."
    coupons = load_c()
    code = next((k for k, v in coupons.items() if v.get("pool") and not v.get("used_by")), None)
    if code:
        credits = int(coupons[code].get("credits", 1))
        coupons[code]["pool"] = False
        coupons[code]["tg_id"] = tid
        coupons[code]["given_at"] = time.time()
    elif s.get("coupon_autogen", True):
        have = {kfold(k) for k in coupons}
        code = new_coupon_code()
        while kfold(code) in have:
            code = new_coupon_code()
        credits = int(s.get("coupon_credits", 1))
        coupons[code] = {"credits": credits, "created": time.time(), "used_by": None,
                         "source": "telegram", "tg_id": tid}
    else:
        save_state(st)
        return "😕 No coupons are available right now. Please try again later."
    save_c(coupons)
    rec["last_coupon_at"] = time.time()
    rec.setdefault("claims", {})[time.strftime("%Y-%m-%d")] = int(rec.get("claims", {}).get(time.strftime("%Y-%m-%d"), 0)) + 1
    save_state(st)
    return ("🎟 <b>Your VIP coupon</b>\n\n<code>%s</code>\n\n"
            "💎 Worth <b>%d coin%s</b>\n"
            "Tap <b>Go To Website & Redeem Your Code</b> to redeem it." %
            (html.escape(code), credits, "" if credits == 1 else "s"))



def _status(u):
    st = state()
    tid, rec = _user_rec(st, u)
    save_state(st)
    day = time.strftime("%Y-%m-%d")
    used = int(rec.get("claims", {}).get(day, 0))
    remain = max(0, int(600 - (time.time() - float(rec.get("last_coupon_at", 0) or 0))))
    return ("📊 <b>YOUR VIP STATUS</b>\n\n"
            "Device: %s\nReferrals: <b>%d / 2</b>\nCoupons today: <b>%d</b>\nNext coupon: <b>%s</b>" %
            ("✅ verified" if rec.get("verified") else "❌ not verified",
             len(set(rec.get("referrals", []))), used,
             "Ready" if remain == 0 else "%dm %ds" % (remain // 60, remain % 60)))


async def _handle(session, upd):
    s = settings()
    pending_ref = ""
    if "callback_query" in upd:
        cq = upd["callback_query"]
        u, chat = cq["from"], cq["message"]["chat"]["id"]
        act = cq.get("data", "")
        try:
            await _tg(session, "answerCallbackQuery", {"callback_query_id": cq["id"]})
        except Exception:
            pass
    elif "message" in upd and upd["message"].get("from") and not upd["message"]["from"].get("is_bot"):
        m = upd["message"]
        u, chat = m["from"], m["chat"]["id"]
        t = (m.get("text") or "").strip()
        if m["chat"].get("type") != "private":
            return
        act = "menu"
        if t.startswith("/start"):
            parts = t.split(maxsplit=1)
            if len(parts) > 1 and parts[1].startswith("ref_"):
                pending_ref = parts[1][4:]
        elif t.split("@")[0].split(" ")[0] in ("/key", "/verify"):
            act = "key"
        elif t.split("@")[0].split(" ")[0] == "/coupon":
            act = "coupon"
        elif t.split("@")[0].split(" ")[0] == "/status":
            act = "status"
    else:
        return

    # Mandatory channel membership before any bot feature.
    if not await _joined_all(session, u["id"]):
        await _tg(session, "sendMessage", {
            "chat_id": chat,
            "text": "🔒 <b>TYNEX VIP FORCE JOIN</b>\n\nবট ব্যবহার করতে নিচের চারটি চ্যানেলে Join করুন। কোনো চ্যানেল Leave করলে বটের সুবিধা বন্ধ থাকবে।",
            "parse_mode": "HTML", "reply_markup": _join_kb()
        })
        return

    if pending_ref:
        st = state()
        _register_referral(st, u, pending_ref)
        save_state(st)

    if act == "check_join":
        text = "✅ <b>Membership verified!</b>\n\n" + WELCOME
    elif act == "key":
        text, _ = _give_key(u)
    elif act == "coupon":
        text = _claim_coupon(u)
    elif act == "status":
        text = _status(u)
    elif act == "referral":
        st = state()
        tid, rec = _user_rec(st, u)
        save_state(st)
        me = await _tg(session, "getMe")
        username = me.get("result", {}).get("username", settings().get("bot_username", ""))
        text = ("👥 <b>Your referral link</b>\n\n"
                "<code>https://t.me/%s?start=ref_%s</code>\n\n"
                "Successful referrals: <b>%d / 2</b>" %
                (html.escape(username), tid, len(set(rec.get("referrals", [])))))
    else:
        text = WELCOME
    await _tg(session, "sendMessage", {
        "chat_id": chat, "text": text, "parse_mode": "HTML",
        "disable_web_page_preview": True, "reply_markup": _kb(
            bool(state()["tg"].get(str(u["id"]), {}).get("verified")), s, u)
    })


async def bot_loop():
    offset = 0
    async with aiohttp.ClientSession() as session:
        while True:
            if not _bot_token():
                _bot_status.update(running=False, error="No bot token (set it in Admin > Verify or bot_token.txt)")
                await asyncio.sleep(6)
                continue
            try:
                me = await _tg(session, "getMe", timeout=15)
                if not me.get("ok"):
                    _bot_status.update(running=False, error="Telegram rejected the token")
                    await asyncio.sleep(10)
                    continue
                _bot_status.update(running=True, error="", username=me["result"].get("username", ""))
                await _tg(session, "deleteWebhook", {"drop_pending_updates": False}, timeout=15)
                while _bot_token():
                    r = await _tg(session, "getUpdates", {"offset": offset, "timeout": 25,
                                                          "allowed_updates": ["message", "callback_query"]}, timeout=40)
                    if not r.get("ok"):
                        raise RuntimeError(str(r.get("description", "getUpdates failed")))
                    _bot_status["last_ok"] = time.time()
                    for upd in r.get("result", []):
                        offset = upd["update_id"] + 1
                        try:
                            await _handle(session, upd)
                        except Exception as e:  # one bad update must not kill the loop
                            print("[verify-bot] handler error:", e)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                _bot_status.update(running=False, error=str(e)[:160])
                await asyncio.sleep(5)


# ------------------------------------------------------------------ wiring
def setup(app, load_coupons, save_coupons, current_user):
    _hooks.update(load_coupons=load_coupons, save_coupons=save_coupons, current_user=current_user)
    ensure_pool()
    app.middlewares.append(gate_middleware)
    r = app.router
    r.add_get("/verify", serve_verify)
    r.add_get("/api/verify/info", api_verify_info)
    r.add_post("/api/verify/restore", api_verify_restore)
    r.add_post("/api/verify/submit", api_verify_submit)
    r.add_get("/api/admin/verify/overview", api_admin_overview)
    r.add_post("/api/admin/verify/keys/add", api_admin_keys_add)
    r.add_post("/api/admin/verify/keys/generate", api_admin_keys_generate)
    r.add_post("/api/admin/verify/keys/delete", api_admin_keys_delete)
    r.add_post("/api/admin/verify/coupons/import", api_admin_coupons_import)
    r.add_post("/api/admin/verify/device/revoke", api_admin_device_revoke)
    r.add_post("/api/admin/verify/tg/reset", api_admin_tg_reset)
    r.add_post("/api/admin/verify/settings", api_admin_settings)

    async def _start(a):
        if os.environ.get("TYNEX_EXTERNAL_BOT") == "1":   # bot runs separately via tonny_bot.py
            return
        a["verify_bot_task"] = asyncio.create_task(bot_loop())

    async def _stop(a):
        t = a.get("verify_bot_task")
        if t:
            t.cancel()

    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
