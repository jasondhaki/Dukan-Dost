"""Voice notes and ledger photos to text. Heavy libraries load on first use."""
import logging
import os
import subprocess
import threading
from urllib.parse import urlparse

import requests

from parser import UNITS, normalize

log = logging.getLogger("dukandost")
MAX_BYTES = 16 * 1024 * 1024
BANGLA_DIGITS, LATIN_DIGITS = "০১২৩৪৫৬৭৮৯", "0123456789"
MAX_AUDIO_SECONDS = 55  # the free Google endpoint rejects longer clips

_reader = None
_ocr_lock = threading.Lock()


class MediaError(Exception):
    """str() is the Bangla reply for the shopkeeper."""


def download(url: str) -> bytes:
    host = urlparse(url)
    # Our Twilio credentials go out with this request, so only ever to Twilio.
    if host.scheme != "https" or not (host.hostname or "").endswith(".twilio.com"):
        raise MediaError("ফাইলটি নামানো যায়নি। আবার পাঠান।")
    try:
        auth = (os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
        with requests.get(url, auth=auth, timeout=(5, 30), stream=True) as r:
            r.raise_for_status()
            data = bytearray()
            for chunk in r.iter_content(65536):
                data += chunk
                if len(data) > MAX_BYTES:
                    raise MediaError("ফাইলটি অনেক বড়। ছোট করে পাঠান।")
            return bytes(data)
    except requests.RequestException as e:
        log.warning("media download failed: %s", e)
        raise MediaError("ফাইলটি নামানো যায়নি। আবার পাঠান।") from e


def to_pcm(audio: bytes) -> bytes:
    """Any audio format to 16 kHz mono 16-bit samples."""
    try:
        return subprocess.run(
            ["ffmpeg", "-v", "error", "-i", "pipe:0", "-t", str(MAX_AUDIO_SECONDS),
             "-f", "s16le", "-ac", "1", "-ar", "16000", "pipe:1"],
            input=audio, capture_output=True, check=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError) as e:
        log.error("ffmpeg failed: %s %s", e, getattr(e, "stderr", b""))
        raise MediaError("ভয়েস নোটটি পড়া যায়নি। আবার পাঠান।") from e


def transcribe(audio: bytes) -> str:
    import speech_recognition as sr

    recognizer = sr.Recognizer()
    recognizer.operation_timeout = 30
    try:
        return recognizer.recognize_google(sr.AudioData(to_pcm(audio), 16000, 2), language="bn-BD")
    except sr.UnknownValueError as e:
        raise MediaError("কথাটি বুঝতে পারিনি। একটু পরিষ্কার করে আবার বলুন।") from e
    except (sr.RequestError, OSError) as e:
        log.error("speech service failed: %s", e)
        raise MediaError("ভয়েস সেবা এখন বন্ধ আছে। লিখে পাঠান, যেমন: ৫ কেজি চাল ২৫০ টাকা") from e


def group_rows(boxes) -> list[str]:
    """EasyOCR boxes to ledger rows, top to bottom, each read left to right."""
    cells = []
    for corners, text, *_ in boxes:
        ys = [p[1] for p in corners]
        cells.append((sum(ys) / len(ys), max(ys) - min(ys), min(p[0] for p in corners), text))
    rows: list[list] = []
    for cell in sorted(cells):
        # same row if the centre is within half a text height of the row's average
        if rows and cell[0] - sum(c[0] for c in rows[-1]) / len(rows[-1]) < 0.5 * max(cell[1], rows[-1][-1][1]):
            rows[-1].append(cell)
        else:
            rows.append([cell])
    return [" ".join(c[3] for c in sorted(row, key=lambda c: c[2])) for row in rows]


def fix_two(row: str) -> str:
    """EasyOCR reads a lone ২ as ">". Only trust that right before a unit."""
    words = row.split()
    return " ".join("২" if w == ">" and normalize(after) in UNITS else w
                    for w, after in zip(words, [*words[1:], ""]))


def read_in_one_script(read) -> list:
    """read(blocklist) returns EasyOCR boxes. A ledger sticks to Bangla or Latin digits, but
    EasyOCR mixes up lookalikes (৪ and 8, ৭ and 4), so a mixed page is read again without the rarer kind."""
    boxes = read("")
    text = "".join(box[1] for box in boxes)
    bangla, latin = (sum(text.count(d) for d in digits) for digits in (BANGLA_DIGITS, LATIN_DIGITS))
    if bangla and latin:
        boxes = read(LATIN_DIGITS if bangla >= latin else BANGLA_DIGITS)
    return boxes


def read_ledger(image: bytes) -> list[str]:
    global _reader
    import cv2
    import numpy as np

    img = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR) if image else None
    if img is None:
        raise MediaError("ছবিটি খোলা যায়নি। আবার তুলে পাঠান।")
    with _ocr_lock:  # one photo at a time: the model is large and not thread-safe
        if _reader is None:
            import easyocr
            _reader = easyocr.Reader(["bn", "en"], gpu=False)
        # The default thresholds skip lone digits, which is what quantities are.
        rows = group_rows(read_in_one_script(
            lambda blocked: _reader.readtext(img, text_threshold=0.4, low_text=0.25, blocklist=blocked)))
    return [fix_two(row) for row in rows]
