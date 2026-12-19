"""
TONNY bot (@TONNY_143_BOT) - standalone runner.

The bot is ALREADY built into app.py and starts together with the website, so
normally you do not need this file. Use it only if you want to run the bot as its
own process (same folder as app.py so it shares token.txt / coupons.json):

    TYNEX_EXTERNAL_BOT=1 python app.py        # website without the built-in bot
    python tonny_bot.py                       # the bot alone

Bot token: env TG_BOT_TOKEN, or bot_token.txt, or Admin Panel > Verify.
"""
import asyncio
import json
import os

import verify_gate

BASE = os.path.dirname(os.path.abspath(__file__))
COUPONS = os.path.join(BASE, "coupons.json")


def load_coupons():
    try:
        with open(COUPONS, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_coupons(c):
    tmp = COUPONS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=2)
    os.replace(tmp, COUPONS)


if __name__ == "__main__":
    verify_gate.ensure_pool()
    verify_gate._hooks.update(load_coupons=load_coupons, save_coupons=save_coupons, current_user=lambda r: None)
    print("TONNY bot running (Ctrl+C to stop)...")
    try:
        asyncio.run(verify_gate.bot_loop())
    except KeyboardInterrupt:
        pass
