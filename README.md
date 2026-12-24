# Dukan Dost

A messaging assistant for small shops in Bangladesh. The shopkeeper sends a Bangla voice note or a photo of the sales ledger, and Dukan Dost updates the stock and warns when an item is running low.

## How it works

1. A message arrives through Twilio at the `/webhook` endpoint.
2. Voice notes are turned into Bangla text with Google Speech Recognition. Photos are read with EasyOCR in Bangla and English.
3. A small parser picks out the item, quantity and price.
4. The sale is taken off the stock in SQLite, and the reply gives the new level.

For example, a voice note saying "৫ কেজি চাল ২৫০ টাকা" (5 kg of rice, 250 taka) takes 5 off the rice stock. When stock reaches the reorder point, the reply includes a low-stock alert.

## Tech stack

Python, FastAPI, Twilio, SpeechRecognition, pydub, EasyOCR, OpenCV and SQLite.

## Getting started

You need Python 3.12, a Twilio account, and a way to give your computer a public address, such as ngrok.

```bash
git clone https://github.com/jasondhaki/Dukan-Dost.git
cd Dukan-Dost
pip install -r requirements.txt
```

Create a `.env` file:

```
TWILIO_ACCOUNT_SID=your_sid
TWILIO_AUTH_TOKEN=your_token
```

Voice notes need FFmpeg. The code expects `ffmpeg.exe` and `ffprobe.exe` in the project folder, so on Mac or Linux change those paths in `main.py`.

```bash
uvicorn main:app --reload
```

Then point your Twilio number's incoming message webhook to `https://<your-public-address>/webhook`. The first start is slow because EasyOCR downloads its models.

## Limitations

This is a prototype.

- It only recognises two products: rice (চাল) and lentils (ডাল).
- Typed messages are saved but don't change the stock yet.
- Prices are read but not stored.
