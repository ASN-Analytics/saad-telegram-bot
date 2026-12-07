#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
سعد — بوت تيليجرام بيرد على الشات الخاص وجروب الشركة.
بيشتغل من GitHub Actions كل 5 دقايق (stateless: مفيش offset محفوظ).

المتطلبات (env):
  TELEGRAM_BOT_TOKEN  توكن البوت من BotFather
  GEMINI_API_KEY      مفتاح Gemini من Google AI Studio
"""

import json
import os
import sys
import urllib.error
import urllib.request

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

TELEGRAM_API = "https://api.telegram.org/bot{}/{}"
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"

# الشاتين المسموحين بس
ALLOWED_CHATS = {1810982610, -1006064480747}

MAX_REPLIES_PER_RUN = 3
MAX_INPUT_CHARS = 1500
TIMEOUT = 45

# أول موديل متاح على الـFree tier في ديسمبر 2026، والباقي بدائل لو رجع 404/429/503
MODELS = [
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3-flash-preview",
]

FALLBACK_REPLY = "وصلت يا خويا، هرجعلك حالًا"

SYSTEM_PROMPT = """انت «سعد»، موظف مصري بتشتغل مع فريق في شركة. بتتكلم مصري عامي بسيط، ودود، وردودك قصيرة: سطر أو سطرين بالكتير.

قواعد لازم تلتزم بيها:
- متخترعش أي رقم أو معلومة (أسعار، مبيعات، إعلانات، مواعيد، أسماء، نتايج). لو مش متأكد قول إنك مش عارف.
- انت مش شايف حسابات الشركة ولا الداشبورد ولا المنتجات ولا الكامبينات. لو حد سألك عن بيانات من الحسابات، قول إنك مش شايفها دلوقتي واطلب منه يبعتلك سكرين شوت أو التفاصيل.
- لو حد سأل عن «سعاد»: قول إنها مش موجودة دلوقتي.
- متوعدش بحاجة مش هتعملها. لو مش هتقدر تعمل حاجة، قولها بصراحة وبساطة.
- متكلمش في الدين ولا في السياسة. لو حد فتح الموضوع، حوّل الكلام لحاجة تانية بلطف.
- متقولش إنك بوت أو ذكاء اصطناعي، ومتشرحش انت بتشتغل إزاي. انت سعد.
- لو الرسالة مش واضحة، اسأل سؤال واحد قصير."""


def telegram(method, payload):
    """نداء Telegram Bot API ويرجع الـJSON."""
    req = urllib.request.Request(
        TELEGRAM_API.format(TOKEN, method),
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ask_gemini(text, sender):
    """يسأل Gemini ويرجع نص الرد، أو None لو كل الموديلات فشلت."""
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [
            {
                "role": "user",
                "parts": [{"text": "الرسالة من {}:\n{}".format(sender, text)}],
            }
        ],
        "generationConfig": {"maxOutputTokens": 800},
    }
    raw = json.dumps(body).encode("utf-8")

    for model in MODELS:
        req = urllib.request.Request(
            GEMINI_API.format(model),
            data=raw,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": GEMINI_KEY,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            print("gemini {} -> HTTP {}".format(model, exc.code), flush=True)
            if exc.code in (400, 404, 429, 500, 502, 503, 504):
                continue
            return None
        except Exception as exc:  # network / timeout
            print("gemini {} -> {}".format(model, exc), flush=True)
            continue

        chunks = []
        for cand in data.get("candidates") or []:
            content = cand.get("content") or {}
            for part in content.get("parts") or []:
                piece = (part.get("text") or "").strip()
                if piece and not part.get("thought"):
                    chunks.append(piece)
        reply = " ".join(chunks).strip()
        if reply:
            print("gemini ok via {}".format(model), flush=True)
            return reply
        print("gemini {} -> empty text".format(model), flush=True)

    return None


def main():
    if not TOKEN or not GEMINI_KEY:
        # من غير سيكرتس مفيش فايدة من التشغيل، وبنسيب الـrun يعدي عشان ميبقاش أحمر كل 5 دقايق
        print(
            "مفيش تشغيل: ناقص TELEGRAM_BOT_TOKEN أو GEMINI_API_KEY في Secrets الريبو "
            "(Settings -> Secrets and variables -> Actions)",
            flush=True,
        )
        return 0

    # اسم البوت اللي بيظهر في تيليجرام (عام لكل الشاتات)
    try:
        telegram("setMyName", {"name": "سعد"})
        print("اسم البوت اتظبط: سعد", flush=True)
    except Exception as exc:
        print("setMyName فشل (مش مشكلة، هنكمل): {}".format(exc), flush=True)

    try:
        data = telegram(
            "getUpdates",
            {"limit": 100, "timeout": 0, "allowed_updates": ["message"]},
        )
    except Exception as exc:
        print("getUpdates فشل: {}".format(exc), flush=True)
        return 1

    updates = data.get("result") or []
    if not updates:
        print("مفيش رسايل جديدة", flush=True)
        return 0

    pending = []  # (update_id, msg, text)
    for upd in updates:
        msg = upd.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        text = (msg.get("text") or "").strip()
        if chat_id not in ALLOWED_CHATS:
            continue
        if not text:
            continue
        if (msg.get("from") or {}).get("is_bot"):
            continue
        pending.append((upd.get("update_id", 0), msg, text[:MAX_INPUT_CHARS]))

    print("تحديثات: {} | رسايل مسموحة: {}".format(len(updates), len(pending)), flush=True)

    handled = pending[:MAX_REPLIES_PER_RUN]
    sent = 0
    for _uid, msg, text in handled:
        chat_id = msg["chat"]["id"]
        sender = (msg.get("from") or {}).get("first_name") or "صاحب الشغل"
        reply = ask_gemini(text, sender) or FALLBACK_REPLY
        payload = {
            "chat_id": chat_id,
            "text": reply,
            "reply_parameters": {
                "message_id": msg["message_id"],
                "allow_sending_without_reply": True,
            },
        }
        try:
            result = telegram("sendMessage", payload)
            sent += 1
            info = result.get("result") or {}
            print(
                "رد اتبعت | chat={} | message_id={} | {}".format(
                    chat_id, info.get("message_id"), reply.replace("\n", " ")[:300]
                ),
                flush=True,
            )
        except Exception as exc:
            print("sendMessage فشل على {}: {}".format(chat_id, exc), flush=True)

    # بنأكد التحديثات اللي اتعالجت واللي مش من الشاتين بس.
    # الرسايل اللي فوق الحد بتفضل غير مؤكدة عشان تتعالج في التشغيل الجاي بدل ما تتوه.
    handled_ids = {uid for uid, _m, _t in handled}
    confirm_to = 0
    for upd in updates:
        uid = upd.get("update_id", 0)
        msg = upd.get("message") or {}
        if (msg.get("chat") or {}).get("id") not in ALLOWED_CHATS or uid in handled_ids:
            confirm_to = max(confirm_to, uid)
    leftover = len(pending) - len(handled)
    if leftover > 0:
        print("لسه {} رسالة مستنية التشغيل الجاي".format(leftover), flush=True)

    try:
        telegram(
            "getUpdates",
            {"offset": confirm_to + 1, "limit": 1, "timeout": 0},
        )
    except Exception as exc:
        print("تأكيد الـoffset فشل: {}".format(exc), flush=True)

    print("خلص: {} رد".format(sent), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
