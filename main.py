"""Dukan Dost: Twilio webhook for small-shop stock keeping in Bangla."""
import logging
import os
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from twilio.request_validator import RequestValidator
from twilio.rest import Client
from twilio.twiml.messaging_response import MessagingResponse

import database
import media
from parser import Command, Line, is_total_row, parse

load_dotenv()
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("dukandost")

MAX_REPLY = 1500  # Twilio refuses bodies over 1600 characters

HELP = """দোকান দোস্ত 👋 লিখে, ভয়েসে বা খাতার ছবি তুলে পাঠান:

🛒 বিক্রি: ৫ কেজি চাল ২৫০ টাকা
📦 মাল কেনা: ৫০ কেজি চাল কিনলাম
↩️ ফেরত: ফেরত ১ কেজি চাল
🗑️ নষ্ট: নষ্ট ২টা ডিম
✏️ স্টক ঠিক করা: স্টক চাল ৪০ কেজি
🔔 কম হলে জানানো: সতর্কতা চাল ১০ কেজি
📋 স্টক দেখা: স্টক
📊 আজকের হিসাব: হিসাব
❌ শেষেরটা বাতিল: বাতিল"""

TITLES = {"sale": "✅ বিক্রি লেখা হয়েছে", "restock": "📦 মাল যোগ হয়েছে", "return": "↩️ ফেরত নেওয়া হয়েছে",
          "waste": "🗑️ নষ্ট মাল বাদ হয়েছে", "set": "✏️ স্টক ঠিক করা হয়েছে"}


@asynccontextmanager
async def lifespan(_app):
    database.init_db()
    yield


app = FastAPI(title="Dukan Dost", lifespan=lifespan)


# --- Wording -----------------------------------------------------------------

def num(value: float) -> str:
    text = f"{value:,.3f}".rstrip("0").rstrip(".")
    return text.translate(str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯"))


def describe_error(e: database.StockError) -> str:
    i = e.info
    if e.code == "unknown_item":
        if i["similar"]:
            return f"⚠️ '{i['item']}' নামে কিছু নেই। আছে: {', '.join(i['similar'])}। পুরো নাম লিখুন।"
        return f"⚠️ '{i['item']}' আপনার স্টকে নেই। আগে যোগ করুন, যেমন: ৫০ কেজি {i['item']} কিনলাম"
    if e.code == "wrong_unit":
        return (f"⚠️ {i['item']} {i['unit']} হিসাবে রাখা আছে, {i['given']} নয়। {i['unit']} দিয়ে লিখুন। "
                f"{i['given']} হিসাবে রাখতে চাইলে নতুন করে গুনে পাঠান, যেমন: স্টক {i['item']} ১০ {i['given']}")
    return (f"⚠️ {i['item']} আছে মাত্র {num(i['stock'])} {i['unit']}, {num(i['wanted'])} {i['unit']} বাদ দেওয়া যায় না। "
            f"গণনা ভুল হলে আগে ঠিক করুন, যেমন: স্টক {i['item']} {num(i['wanted'])} {i['unit']}")


def describe_booking(r: dict) -> str:
    text = f"• {r['item']}: {num(r['quantity'])} {r['unit']}"
    if r["price"] is not None:
        text += f", {num(r['price'])} টাকা"
    text += f" → এখন আছে {num(r['stock'])} {r['unit']}"
    if r["created"]:
        text += " (নতুন পণ্য)"
    if r["low"]:
        text += f"\n🚨 {r['item']} কমে গেছে, অর্ডার দিন!"
    return text


def ask_for_missing(line: Line) -> str:
    if line.item:
        return f"⚠️ '{line.item}' কতটুকু, বুঝিনি। কিছুই লেখা হয়নি। এভাবে পাঠান: ৫ কেজি {line.item} ২৫০ টাকা"
    return "⚠️ কোন পণ্য, বুঝিনি। কিছুই লেখা হয়নি। এভাবে পাঠান: ৫ কেজি চাল ২৫০ টাকা"


# --- Commands ----------------------------------------------------------------

def stock_report(shop: str, lines: list[Line]) -> str:
    products = database.products(shop)
    if not products:
        return "আপনার স্টক এখনো খালি। মাল যোগ করুন, যেমন: ৫০ কেজি চাল কিনলাম"
    wanted = {line.item for line in lines}
    chosen = [p for p in products if p["name"] in wanted] if wanted else products
    if not chosen:
        return f"⚠️ '{', '.join(filter(None, wanted))}' আপনার স্টকে নেই।"
    return "📋 স্টক:\n" + "\n".join(
        f"• {p['name']}: {num(p['stock'])} {p['unit']}{' 🚨' if p['stock'] <= p['reorder_point'] else ''}"
        for p in chosen)


def daily_report(shop: str) -> str:
    rows = database.today(shop)
    if not rows:
        return "📊 আজ এখনো কিছু লেখা হয়নি।"
    out = ["📊 আজকের হিসাব"]
    for kind, title in (("sale", "বিক্রি"), ("return", "ফেরত"), ("restock", "মাল কেনা"), ("waste", "নষ্ট")):
        part = [r for r in rows if r["kind"] == kind]
        if part:
            total = sum(r["taka"] for r in part)
            out.append(f"\n{title}" + (f": {num(total)} টাকা" if total else ":"))
            out += [f"• {r['item']}: {num(r['quantity'])} {r['unit']}" for r in part]
    unpriced = sum(r["unpriced"] for r in rows if r["kind"] == "sale")
    if unpriced:
        out.append(f"\n({num(unpriced)}টি বিক্রির দাম লেখা নেই, তাই মোটে ধরা হয়নি)")
    return "\n".join(out)


def undo(shop: str) -> str:
    rows = database.undo_last(shop)
    if not rows:
        return "বাতিল করার মতো কিছু নেই।"
    return "❌ শেষেরটা বাতিল হয়েছে:\n" + "\n".join(
        f"• {r['item']} → এখন আছে {num(r['stock'])} {r['unit']}" for r in rows)


def run(shop: str, batch: str, command: Command) -> str:
    if command.kind == "help":
        return HELP
    if command.kind == "undo":
        return undo(shop)
    if command.kind == "summary":
        return daily_report(shop)
    if command.kind == "stock":
        return stock_report(shop, command.lines)
    if command.kind == "unclear":
        return "বুঝতে পারিনি। 'সাহায্য' লিখলে নিয়ম দেখাবো।\nযেমন: ৫ কেজি চাল ২৫০ টাকা"

    bad = next((line for line in command.lines if not line.complete(command.kind)), None)
    if bad or not command.lines:
        return ask_for_missing(bad or Line())
    try:
        if command.kind == "alert":
            return "\n".join(f"🔔 {p['name']} {num(p['reorder_point'])} {p['unit']} বা কম হলে জানাবো।"
                             for p in database.set_alert(shop, batch, command.lines))
        results = database.apply(shop, batch, command.kind, command.lines)
    except database.StockError as e:
        return describe_error(e)
    return f"{TITLES[command.kind]}\n" + "\n".join(map(describe_booking, results))


def handle_text(shop: str, batch: str, text: str) -> str:
    return run(shop, batch, parse(text, [p["name"] for p in database.products(shop)]))


def handle_ledger(shop: str, batch: str, rows: list[str], caption: str) -> str:
    """Books the rows that read cleanly and lists the rest. One undo reverses the photo."""
    kind = parse(caption).kind
    if kind not in database.SIGN:
        kind = "sale"
    names = [p["name"] for p in database.products(shop)]
    booked, failed = [], []
    for row in rows:
        command = parse(row, names, default=kind)
        stocked = any(line.item in names for line in command.lines)
        bookable = command.kind in database.SIGN
        if not command.lines or not stocked and (not bookable or is_total_row(row)):
            continue  # headings, dates, totals
        try:
            # OCR noise must not become a new product, so only stocked items count.
            if not bookable or not all(line.complete(command.kind) and line.item in names for line in command.lines):
                raise ValueError
            booked += database.apply(shop, batch, command.kind, command.lines)
        except (ValueError, database.StockError) as e:
            failed.append(f"• {row}" + (f"\n  {describe_error(e)}" if isinstance(e, database.StockError) else ""))
    if not booked and not failed:
        return "ছবিতে কোনো হিসাব খুঁজে পাইনি। আলোতে সোজা করে আবার তুলুন।"
    parts = []
    if booked:
        parts.append(f"{TITLES[kind]}\n" + "\n".join(map(describe_booking, booked)))
    if failed:
        parts.append("⚠️ এগুলো লেখা হয়নি, লিখে পাঠান:\n" + "\n".join(failed))
    if booked:
        parts.append("ভুল হলে 'বাতিল' লিখুন।")
    return "\n\n".join(parts)


def handle_media(shop: str, batch: str, url: str, content_type: str, caption: str) -> str:
    try:
        if content_type.startswith("image/"):
            return handle_ledger(shop, batch, media.read_ledger(media.download(url)), caption)
        if content_type.startswith("audio/") or content_type == "application/ogg":
            heard = media.transcribe(media.download(url))
            return f"🎤 শুনেছি: {heard}\n\n{handle_text(shop, batch, heard)}"
        return "আমি শুধু লেখা, ভয়েস নোট আর খাতার ছবি বুঝি।"
    except media.MediaError as e:
        return str(e)


# --- Twilio ------------------------------------------------------------------

def split_reply(text: str) -> list[str]:
    parts = [""]
    for line in text.split("\n"):
        for piece in [line[i : i + MAX_REPLY] for i in range(0, len(line), MAX_REPLY)] or [""]:
            if len(parts[-1]) + len(piece) + 1 > MAX_REPLY:
                parts.append("")
            parts[-1] += ("\n" if parts[-1] else "") + piece
    return parts


def send(to: str, from_: str, text: str):
    client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
    for part in split_reply(text):
        client.messages.create(to=to, from_=from_, body=part)


def process_media(form: dict, batch: str):
    # ponytail: in-process background work, so a restart mid-photo loses that message.
    # Move to a real queue if that starts to matter.
    replies = []
    for i in range(int(form["NumMedia"])):
        try:
            replies.append(handle_media(form["From"], batch, form.get(f"MediaUrl{i}", ""),
                                        form.get(f"MediaContentType{i}", ""), form.get("Body", "")))
        except Exception:
            log.exception("media processing failed")
            replies.append("দুঃখিত, একটি সমস্যা হয়েছে। 'স্টক' লিখে দেখুন, না হলে আবার পাঠান।")
    try:
        send(form["From"], form["To"], "\n\n".join(replies))
    except Exception:
        log.exception("could not send reply")


def twiml(text: str = "") -> Response:
    reply = MessagingResponse()
    for part in split_reply(text) if text else []:
        reply.message(part)
    return Response(str(reply), media_type="application/xml")


async def twilio_form(request: Request) -> dict:
    """The form fields, once the request is proven to come from Twilio."""
    form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
    if os.getenv("SKIP_TWILIO_SIGNATURE") != "1":  # local development only
        token = os.getenv("TWILIO_AUTH_TOKEN")
        if not token:
            log.error("TWILIO_AUTH_TOKEN is not set; refusing all messages")
            raise HTTPException(503, "Not configured")
        # Behind a tunnel or proxy the app may see http://, but Twilio signed the public URL.
        base = os.getenv("PUBLIC_URL", "").rstrip("/")
        url = base + request.url.path if base else str(request.url)
        if not RequestValidator(token).validate(url, form, request.headers.get("X-Twilio-Signature", "")):
            log.warning("bad Twilio signature for %s; is PUBLIC_URL right?", url)
            raise HTTPException(403, "Invalid signature")
    if not form.get("From") or not form.get("NumMedia", "0").isdigit():
        raise HTTPException(400, "Not a Twilio message")
    return form


@app.get("/")
def health():
    return {"message": "DukanDost API is running!"}


@app.post("/webhook")
def webhook(background: BackgroundTasks, form: dict = Depends(twilio_form)):
    shop, body = form["From"], form.get("Body", "")
    batch = form.get("MessageSid") or uuid.uuid4().hex
    if not database.claim_message(batch, shop, body):
        return twiml()  # Twilio retried something we already handled
    if int(form.get("NumMedia", "0")):
        # OCR and speech can outlast Twilio's 15 s limit, so answer through the API later.
        background.add_task(process_media, form, batch)
        return twiml()
    try:
        return twiml(handle_text(shop, batch, body))
    except Exception:
        log.exception("text processing failed")
        return twiml("দুঃখিত, একটি সমস্যা হয়েছে। আবার চেষ্টা করুন।")
