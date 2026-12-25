# Dukan Dost (দোকান দোস্ত)

A messaging assistant for small shops in Bangladesh. The shopkeeper sends a Bangla text, a voice note or a photo of the sales ledger through Twilio (WhatsApp or another Twilio messaging channel). Dukan Dost keeps the stock, warns when something runs low and adds up the day. It replies in Bangla, and there is no app to install.

```text
Shopkeeper:  ৫ কেজি চাল ২৫০ টাকা
Dukan Dost:  ✅ বিক্রি লেখা হয়েছে
             • চাল: ৫ কেজি, ২৫০ টাকা → এখন আছে ৯৫ কেজি
```

**Contents:** [Features](#features) · [What you can send](#what-you-can-send) · [Architecture](#architecture) · [Getting started](#getting-started) · [Configuration](#configuration) · [Deployment](#deployment) · [Tests](#tests) · [Limitations](#limitations) · [License](#license)

## Features

- **Three ways to record:** text, voice notes and ledger photos.
- **Everyday Bangla:** understands number words (`দেড়`, `আড়াইশ`, `সাড়ে তিন`), local units (`মণ`, `হালি`, `ডজন`, `পোয়া`), common spelling variants and simple English.
- **Full stock keeping:** sales, deliveries, returns, damaged goods and stock corrections.
- **Low-stock alerts:** the default level is 20% of the first delivery, and it can be set per product.
- **Daily report:** quantities and taka for the day, in Bangladesh time.
- **Undo:** `বাতিল` reverses everything the last message changed, including a whole ledger photo.
- **Asks instead of guessing:** an unclear text saves nothing. A message with several items is booked completely or not at all.
- **Separate shops:** each sender number has its own stock and history.
- **Safe with Twilio:** request signatures are checked, and a message delivered twice is booked once.

## What you can send

| Purpose | Example |
| --- | --- |
| Sale | `৫ কেজি চাল ২৫০ টাকা` |
| Several items | `৫ কেজি চাল ২৫০ টাকা, ২ কেজি ডাল ৩০০ টাকা` |
| Delivery (also adds a new product) | `৫০ কেজি চাল কিনলাম` |
| Customer return | `ফেরত ১ কেজি চাল` |
| Damaged goods | `নষ্ট ২টা ডিম` |
| Correct the stock (can also change the unit, e.g. from বস্তা to কেজি) | `স্টক চাল ৪০ কেজি` |
| Set the low-stock level | `সতর্কতা চাল ১০ কেজি` |
| See the stock | `স্টক` or `চাল কত আছে?` |
| Today's report | `হিসাব` |
| Undo the last message | `বাতিল` |
| Help | `সাহায্য` |

These also work:

- Prices per unit: `৫ কেজি চাল ৫০ টাকা কেজি`
- A closing total: `৫ কেজি চাল ২৫০ টাকা, ২ কেজি ডাল, মোট ৫৫০ টাকা`
- Sacks of a known weight: `৫০ কেজির ২ বস্তা চাল কিনলাম`
- Simple English: `5 kg rice 250 taka`

**Ledger photos** are read row by row. Only products already in stock are booked, and the reply lists product rows that could not be booked. Send the photo with the caption `কিনলাম` to record a delivery instead of sales.

## Architecture

```mermaid
flowchart TD
    S[Shopkeeper] <-->|text, voice or photo| T[Twilio]
    T -->|POST /webhook| W["main.py<br/>signature and duplicate check"]
    W -->|text| P["parser.py<br/>Bangla text to command"]
    W -->|voice or photo, in the background| M["media.py<br/>download and convert"]
    M -->|voice| G["FFmpeg and Google<br/>Speech Recognition"]
    M -->|photo| O["OpenCV and EasyOCR"]
    G --> P
    O --> P
    P --> D["database.py<br/>stock, history, undo"]
    D <--> Q[(SQLite)]
    D --> R[Bangla reply]
    R -->|TwiML for text, Twilio API for media| T
```

1. Twilio posts each message to `/webhook`. The signature is checked, and repeated deliveries are ignored.
2. Text is answered in the same request. Voice notes and photos can take longer than Twilio waits, so they are processed in the background and answered through the Twilio API.
3. `parser.py` turns the text into a command such as sale, delivery or undo. It uses rules, not an AI model, and touches neither the network nor the database.
4. `database.py` books the command in one SQLite transaction and records it in the history, which is what undo and the daily report use.

### Project structure

| File | Purpose |
| --- | --- |
| `main.py` | FastAPI app, Twilio webhook, commands and reply wording |
| `parser.py` | Bangla and English message parser, units and product names |
| `media.py` | Media download, speech to text, ledger OCR |
| `database.py` | SQLite tables, stock changes, undo and daily report |
| `tests/` | Parser and app tests |
| `Dockerfile` | Image with FFmpeg and the OCR models included |

### Data

| Table | Holds |
| --- | --- |
| `products` | Current stock, unit and alert level for each shop |
| `movements` | Every change, with price, time and whether it was undone |
| `inbox` | Received message IDs and texts, used to skip duplicates |

### Built with

Python 3.12, FastAPI, Twilio, SQLite, EasyOCR (PyTorch), OpenCV, SpeechRecognition, FFmpeg and Docker.

## Getting started

You need a [Twilio](https://www.twilio.com) account and a public address, for example from [ngrok](https://ngrok.com).

```bash
git clone https://github.com/jasondhaki/Dukan-Dost.git
cd Dukan-Dost
cp .env.example .env   # then fill it in
```

With Docker (the image is about 3.5 GB, mostly PyTorch):

```bash
docker build -t dukan-dost .
docker run --env-file .env -p 8000:8000 -v dukan-data:/data dukan-dost
```

Or with Python 3.12 and [FFmpeg](https://ffmpeg.org) on the PATH:

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

Then point your Twilio sender's incoming message webhook to `https://<your-public-address>/webhook` and send `সাহায্য`.

## Configuration

| Variable | Required | Purpose |
| --- | --- | --- |
| `TWILIO_ACCOUNT_SID` | For voice and photos | Downloads media and sends replies |
| `TWILIO_AUTH_TOKEN` | Yes | Same, and checks Twilio's signature |
| `PUBLIC_URL` | Behind a tunnel or proxy | The exact address Twilio calls, without `/webhook`. If it is wrong, every message is refused with a 403 |
| `DATABASE_PATH` | No | SQLite file. Defaults to `dukandost.db`, or `/data/dukandost.db` in Docker |
| `SKIP_TWILIO_SIGNATURE` | No | `1` turns the signature check off for local testing. Never set it on a public server |

## Deployment

- Keep `/data` (or `DATABASE_PATH`) on a persistent volume. Hosts with temporary disks, such as Heroku, erase the stock on every restart.
- EasyOCR loads PyTorch, so very small memory plans will not run photo reading.
- Run a single process. Photos are read one at a time, on the CPU.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

FFmpeg must be on the PATH. The tests use stand-ins for Twilio, Google and EasyOCR, so they need no account.

## Limitations

- EasyOCR is made for printed text and still misreads some printed digits. Expect more mistakes with handwriting. Always check the reply and send `বাতিল` if it is wrong.
- Use either Bangla or English digits on a ledger page, not both. A mixed page can be misread.
- Voice notes are cut at 55 seconds, and the free Google speech service has no uptime guarantee.
- If the server restarts while reading a photo or voice note, that message is lost and must be sent again.
- Everything is booked under the day it is sent, even if the message says গতকাল.
- Credit sales (বাকি) are booked as normal sales. Who owes what is not tracked.

## License

[MIT](LICENSE)
