import subprocess
from datetime import datetime, timedelta
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

import database
import main
import media

TOKEN, URL = "test-token", "https://shop.example"
A, B = "whatsapp:+8801000000001", "whatsapp:+8801000000002"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("PUBLIC_URL", URL)
    monkeypatch.delenv("SKIP_TWILIO_SIGNATURE", raising=False)
    sent = []
    monkeypatch.setattr(main, "send", lambda to, from_, text: sent.append((to, from_, text)))
    count = iter(range(10_000))

    def post(body="", shop=A, sid=None, signature=None, **extra):
        form = {"From": shop, "To": "whatsapp:+1", "Body": body, "NumMedia": "0",
                "MessageSid": sid or f"SM{next(count)}", "ProfileName": "দোকান", **extra}
        good = RequestValidator(TOKEN).compute_signature(URL + "/webhook", form)
        r = client.post("/webhook", data=form, headers={"X-Twilio-Signature": signature or good})
        if r.status_code != 200:
            return r.status_code
        return "\n".join(m.text for m in ElementTree.fromstring(r.text))

    with TestClient(main.app) as client:
        post.sent, post.client = sent, client
        yield post


def stock(shop=A):
    return {p["name"]: p["stock"] for p in database.products(shop)}


VOICE = {"NumMedia": "1", "MediaUrl0": "https://api.twilio.com/x", "MediaContentType0": "audio/ogg"}
PHOTO = {**VOICE, "MediaContentType0": "image/jpeg"}


def test_sale_and_low_stock_alert(app):
    app("১০০ কেজি চাল কিনলাম")
    reply = app("৫ কেজি চাল ২৫০ টাকা")
    assert stock() == {"চাল": 95} and "৯৫ কেজি" in reply and "🚨" not in reply
    assert "🚨" in app("৭৫ কেজি চাল")
    app("সতর্কতা চাল ৫ কেজি")
    assert "🚨" not in app("১ কেজি চাল")


def test_shops_are_separate(app):
    app("১০০ কেজি চাল কিনলাম")
    app("১০ কেজি চাল কিনলাম", shop=B)
    app("১ কেজি চাল", shop=B)
    assert stock(A) == {"চাল": 100} and stock(B) == {"চাল": 9}
    app("বাতিল", shop=B)
    assert stock(A) == {"চাল": 100} and stock(B) == {"চাল": 10}


def test_refused_message_changes_nothing(app):
    app("১০ কেজি চাল কিনলাম")
    assert "⚠️" in app("২ কেজি চাল, ৩ কেজি মাছ")  # unknown item in second line
    assert "⚠️" in app("১১ কেজি চাল")  # more than there is
    assert "⚠️" in app("২ বস্তা চাল")  # wrong unit
    assert "⚠️" in app("চাল ৫ ২৫০")  # ambiguous
    assert stock() == {"চাল": 10}


def test_undo_reverses_whole_message_and_misheard_products(app):
    app("১০ কেজি চাল কিনলাম")
    app("৫ কেজি ডাল কিনলাম")
    app("২ কেজি চাল আর ১ কেজি ডাল")
    app("বাতিল")
    assert stock() == {"চাল": 10, "ডাল": 5}
    app("বাতিল")
    assert stock() == {"চাল": 10}
    app("স্টক চাল ৭ কেজি")
    app("বাতিল")
    assert stock() == {"চাল": 10}


def test_daily_report(app):
    app("১০ কেজি চাল ৪০০ টাকা কিনলাম")
    app("২ কেজি চাল ১০০ টাকা")
    app("১ কেজি চাল")
    report = app("হিসাব")
    assert "বিক্রি: ১০০ টাকা" in report and "৩ কেজি" in report and "১টি" in report
    assert database.today(A, datetime.now(database.DHAKA) + timedelta(days=1)) == []


def test_duplicate_delivery_counts_once(app):
    app("১০ কেজি চাল কিনলাম")
    app("১ কেজি চাল", sid="SMsame")
    assert app("১ কেজি চাল", sid="SMsame") == ""
    assert stock() == {"চাল": 9}


def test_only_twilio_gets_in(app, monkeypatch):
    assert app("স্টক", signature="forged") == 403
    monkeypatch.delenv("TWILIO_AUTH_TOKEN")
    assert app("স্টক") == 503


def test_voice_note_without_caption(app, monkeypatch):
    app("১০ কেজি চাল কিনলাম")
    monkeypatch.setattr(media, "download", lambda url: b"x")
    monkeypatch.setattr(media, "transcribe", lambda data: "দুই কেজি চাল")
    assert app("", **VOICE) == ""  # answered later through the API
    to, from_, text = app.sent[0]
    assert (to, from_) == (A, "whatsapp:+1") and "শুনেছি" in text
    assert stock() == {"চাল": 8}


def test_ledger_photo(app, monkeypatch):
    app("১০ কেজি চাল কিনলাম")
    app("১০ কেজি ডাল কিনলাম")
    monkeypatch.setattr(media, "download", lambda url: b"x")
    rows = ["আজকের হিসাব ১২/১০/২৫", "চাল ২ কেজি ১০০", "ডাল ১ কেজি ১২০", "ক্খগ ৩ কেজি", "মোট ২২০ টাকা"]
    monkeypatch.setattr(media, "read_ledger", lambda data: rows)
    app("", **PHOTO)
    assert stock() == {"চাল": 8, "ডাল": 9}
    assert "ক্খগ" in app.sent[0][2] and "মোট" not in app.sent[0][2]
    app("বাতিল")
    assert stock() == {"চাল": 10, "ডাল": 10}


def test_ledger_lists_every_unread_product_row(app, monkeypatch):
    app("১০ কেজি চাল কিনলাম")
    app("১০ কেজি ডাল কিনলাম")
    monkeypatch.setattr(media, "download", lambda url: b"x")
    rows = ["চাল ২ কেজি মোট ১০০ টাকা", "ডাল কেজি টাকা", "স্টক চাল ৩ কেজি", "মোট ১০০ টাকা"]
    monkeypatch.setattr(media, "read_ledger", lambda data: rows)
    app("", **PHOTO)
    reply = app.sent[0][2]
    assert stock() == {"চাল": 8, "ডাল": 10}
    assert rows[1] in reply and rows[2] in reply and rows[3] not in reply


def test_correcting_the_stock_can_change_the_unit(app):
    app("২ বস্তা চাল কিনলাম")
    assert "⚠️" in app("৫ কেজি চাল")
    assert "১০০ কেজি" in app("স্টক চাল ১০০ কেজি")
    app("৫ কেজি চাল")
    assert "২ বস্তা" in app("হিসাব")  # history keeps the unit it was written in
    app("বাতিল")
    assert "২ বস্তা" in app("বাতিল")
    assert stock() == {"চাল": 2}


def test_undo_after_setting_an_alert_leaves_the_last_sale_alone(app):
    app("১০০ কেজি চাল কিনলাম")
    app("৫ কেজি চাল")
    app("সতর্কতা চাল ৯৬ কেজি")
    app("বাতিল")
    assert stock() == {"চাল": 95}
    assert database.products(A)[0]["reorder_point"] == 20
    app("বাতিল")
    assert stock() == {"চাল": 100}


def test_background_failure_still_replies(app, monkeypatch):
    def boom(url):
        raise RuntimeError
    monkeypatch.setattr(media, "download", boom)
    app("", **VOICE)
    assert "দুঃখিত" in app.sent[0][2]


def test_credentials_only_go_to_twilio(app):
    for url in ("https://evil.example/x", "http://api.twilio.com/x", "https://twilio.com.evil.example/x"):
        with pytest.raises(media.MediaError):
            media.download(url)


def test_rows_from_ocr_boxes():
    def box(x, y, text):
        return ([[x, y], [x + 50, y], [x + 50, y + 20], [x, y + 20]], text, 0.9)
    assert media.group_rows([box(100, 4, "২ কেজি"), box(0, 0, "চাল"), box(0, 40, "ডাল"), box(100, 38, "১ কেজি")]) \
        == ["চাল ২ কেজি", "ডাল ১ কেজি"]


@pytest.mark.parametrize("first,blocked", [
    ("৪ কেজি ৫২০ ১88", "0123456789"), ("480 7 ৪", "০১২৩৪৫৬৭৮৯"), ("৪ কেজি ৫২০", None),
])
def test_mixed_digits_are_read_again_in_the_main_script(first, blocked):
    calls = []
    media.read_in_one_script(lambda b: calls.append(b) or [([], first, 0.9)])
    assert calls == (["", blocked] if blocked else [""])


def test_misread_two_is_only_fixed_before_a_unit():
    assert media.fix_two("ডাল > কেজি ৩০০ টাকা") == "ডাল ২ কেজি ৩০০ টাকা"
    assert media.fix_two("ডাল > ৫ কেজি") == "ডাল > ৫ কেজি"


def test_ffmpeg_decodes_a_real_ogg():
    ogg = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", "-c:a", "libopus",
                          "-f", "ogg", "pipe:1"], capture_output=True, check=True).stdout
    assert abs(len(media.to_pcm(ogg)) - 32000) < 2000  # 1 s of 16-bit 16 kHz mono
    with pytest.raises(media.MediaError):
        media.to_pcm(b"not audio")


def test_long_replies_are_split():
    text = "\n".join("ক" * 100 for _ in range(50))
    parts = main.split_reply(text)
    assert all(len(p) <= 1500 for p in parts) and "\n".join(parts) == text
