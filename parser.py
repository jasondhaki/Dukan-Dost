"""Turns a Bangla (or simple English) shop message into a command.

Pure text in, dataclasses out: no database, no network.
"""
import re
import unicodedata
from dataclasses import dataclass, field


@dataclass
class Line:
    item: str | None = None
    quantity: float | None = None
    unit: str | None = None  # None = bare number, use the product's own unit
    price: float | None = None  # total for the line, in taka

    def complete(self, kind: str) -> bool:
        if not self.item or self.quantity is None or self.quantity > 1_000_000:
            return False
        if self.price is not None and self.price > 1_000_000_000:
            return False
        return self.quantity > 0 or (self.quantity == 0 and kind in ("set", "alert"))


@dataclass
class Command:
    # sale, restock, return, waste, set, alert, stock, summary, undo, help, unclear
    kind: str
    lines: list[Line] = field(default_factory=list)


def normalize(text: str) -> str:
    # NFC gives ড়/ঢ়/য় one spelling; phones and speech engines send both.
    text = unicodedata.normalize("NFC", text).lower()
    text = re.sub("[\u200b-\u200d\ufeff']", "", text)
    return text.translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))


def _words(text: str) -> list[str]:
    return normalize(text).split()


BN = "\u0980-\u09ff"

_UNITS_RAW = {
    ("কেজি", 1): "কেজি কেজির কিলো কেজী কৌজি kg kgs kilo",
    ("কেজি", 0.001): "গ্রাম গ্রামের gram grams gm g",
    ("কেজি", 0.25): "পোয়া",
    ("কেজি", 40): "মণ মন",
    ("লিটার", 1): "লিটার লিটারের litre litres liter liters l",
    ("লিটার", 0.001): "মিলি মিলিলিটার ml",
    ("পিস", 1): "পিস টা টি টো খানা pcs pc piece pieces",
    ("পিস", 4): "হালি",
    ("পিস", 12): "ডজন dozen",
    ("প্যাকেট", 1): "প্যাকেট packet packets pack packs",
    ("বস্তা", 1): "বস্তা sack sacks bag bags",
    ("বোতল", 1): "বোতল bottle bottles",
    ("কার্টন", 1): "কার্টন carton cartons",
}
PER_CONTAINER = set(_words("কেজির গ্রামের লিটারের"))  # "৫০ কেজির ২ বস্তা" is 100 kg
UNITS = {w: unit for unit, names in _UNITS_RAW.items() for w in _words(names)}

# Common goods: canonical name -> (default unit, other spellings).
# The aliases of চাল include known OCR misreads. Keep these explicit: fuzzy
# matching cannot tell চাল from ডাল.
_CATALOGUE_RAW = {
    "চাল": ("কেজি", "চাউল চান চল rice chal"),
    "ডাল": ("কেজি", "ডাইল dal daal lentil lentils"),
    "আটা": ("কেজি", "atta"),
    "ময়দা": ("কেজি", "flour"),
    "চিনি": ("কেজি", "sugar"),
    "লবণ": ("কেজি", "লবন নুন salt"),
    "আলু": ("কেজি", "potato potatoes"),
    "পেঁয়াজ": ("কেজি", "পেয়াজ পিয়াজ পিঁয়াজ onion onions"),
    "রসুন": ("কেজি", "garlic"),
    "আদা": ("কেজি", "ginger"),
    "তেল": ("লিটার", "oil"),
    "দুধ": ("লিটার", "milk"),
    "ডিম": ("পিস", "egg eggs"),
    "সাবান": ("পিস", "soap"),
    "বিস্কুট": ("প্যাকেট", "বিস্কিট biscuit biscuits"),
    "চা": ("প্যাকেট", "tea"),
}
CATALOGUE = {normalize(k): v[0] for k, v in _CATALOGUE_RAW.items()}
ALIASES = {a: normalize(k) for k, v in _CATALOGUE_RAW.items() for a in _words(v[1])}

_INTENTS_RAW = {
    "undo": "বাতিল undo cancel",
    "alert": "সতর্কতা সতর্ক সীমা alert",
    "return": "ফেরত return returned",
    "waste": "নষ্ট পচা waste damaged",
    "restock": "কিনলাম কিনেছি কেনা ক্রয় এনেছি আনলাম এসেছে এলো তুললাম তুলেছি ঢুকলো যোগ add restock buy bought",
    "set": "স্টক মজুদ সেট stock set",
    "summary": "হিসাব হিসেব আজকের রিপোর্ট সারাংশ summary report today",
    "help": "সাহায্য help হেল্প hi hello হাই হ্যালো সালাম start",
}
INTENTS = {k: set(_words(v)) for k, v in _INTENTS_RAW.items()}
_INTENT_WORDS = set().union(*INTENTS.values())

SELL = set(_words("বিক্রি বিক্রয় বেচলাম বেচেছি sold sell sale sales"))
TAKA = set(_words("টাকা টাকার টাকায় taka tk bdt ৳"))
TOTAL = set(_words("মোট সর্বমোট total"))
EACH_BEFORE = set(_words("প্রতি per"))
EACH = EACH_BEFORE | set(_words("দরে করে each"))
NOISE = TAKA | TOTAL | EACH | SELL | _INTENT_WORDS | set(_words(
    "দিলাম দিয়েছি নিলো নিল নিয়েছে "
    "আজ আজকে আজকের গতকাল দাম মূল্য হয়েছে হলো করলাম করেছি করো করুন ভাই আমি নতুন মাল "
    "বাকি নগদ কত আছে তালিকা দেখাও list show how much of for the at a and i আর এবং ও থেকে জন্য"
))
NEGATIONS = set(_words("না হয়নি করিনি বাদ not no"))
SEPARATORS = set(_words("আর এবং ও and")) | set(",;।|&+\n")

_NUM_NAMES = (
    "শূন্য এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ এগারো বারো তেরো চৌদ্দ পনেরো ষোলো সতেরো আঠারো উনিশ "
    "বিশ একুশ বাইশ তেইশ চব্বিশ পঁচিশ ছাব্বিশ সাতাশ আটাশ ঊনত্রিশ ত্রিশ একত্রিশ বত্রিশ তেত্রিশ চৌত্রিশ "
    "পঁয়ত্রিশ ছত্রিশ সাঁইত্রিশ আটত্রিশ ঊনচল্লিশ চল্লিশ একচল্লিশ বিয়াল্লিশ তেতাল্লিশ চুয়াল্লিশ পঁয়তাল্লিশ "
    "ছেচল্লিশ সাতচল্লিশ আটচল্লিশ ঊনপঞ্চাশ পঞ্চাশ একান্ন বায়ান্ন তিপ্পান্ন চুয়ান্ন পঞ্চান্ন ছাপ্পান্ন সাতান্ন "
    "আটান্ন ঊনষাট ষাট একষট্টি বাষট্টি তেষট্টি চৌষট্টি পঁয়ষট্টি ছেষট্টি সাতষট্টি আটষট্টি ঊনসত্তর সত্তর "
    "একাত্তর বাহাত্তর তিয়াত্তর চুয়াত্তর পঁচাত্তর ছিয়াত্তর সাতাত্তর আটাত্তর ঊনআশি আশি একাশি বিরাশি তিরাশি "
    "চুরাশি পঁচাশি ছিয়াশি সাতাশি আটাশি ঊননব্বই নব্বই একানব্বই বিরানব্বই তিরানব্বই চুরানব্বই পঁচানব্বই "
    "ছিয়ানব্বই সাতানব্বই আটানব্বই নিরানব্বই"
)
NUMBERS: dict[str, float] = {w: i for i, w in enumerate(_words(_NUM_NAMES))}
NUMBERS.update({normalize(k): v for k, v in {
    "দু": 2, "পাচ": 5, "ছ": 6, "এগার": 11, "বার": 12, "তের": 13, "পনের": 15, "ষোল": 16,
    "সতের": 17, "আঠার": 18, "কুড়ি": 20, "পচিশ": 25, "তিরিশ": 30,
    "আধা": 0.5, "অর্ধেক": 0.5, "দেড়": 1.5, "আড়াই": 2.5,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "half": 0.5,
}.items()})
# সাড়ে তিন = 3.5, সোয়া দুই = 2.25, পৌনে দুই = 1.75
OFFSETS = {normalize(k): v for k, v in {"সাড়ে": 0.5, "সোয়া": 0.25, "পৌনে": -0.25}.items()}
SCALES = {normalize(k): v for k, v in {
    "শ": 100, "শো": 100, "শত": 100, "hundred": 100, "হাজার": 1000, "thousand": 1000, "লাখ": 100_000,
}.items()}


def _split_glued(token: str) -> list[str]:
    """পাঁচটা -> পাঁচ টা, দুইশ -> দুই শ, আধাকেজি -> আধা কেজি."""
    if token in NUMBERS or token in CATALOGUE:
        return [token]
    for suffix in sorted([*UNITS, *SCALES], key=len, reverse=True):
        head = token[: -len(suffix)]
        if token.endswith(suffix) and (head in NUMBERS or head in OFFSETS):
            return [head, suffix]
    return [token]


def tokenize(text: str) -> list[str]:
    t = normalize(text)
    t = re.sub(r"\d+[/.-]\d+[/.-]\d+", " ", t)  # dates in ledgers
    t = re.sub(r"(?<=\d),(?=\d{2,3}(?!\d)|\d{2},\d)", "", t)  # 1,500 / 1,00,000
    t = re.sub(r"(\d)\s*/[-=]", r"\1 টাকা ", t)  # 250/-
    t = re.sub(r"(?<![\d.])(\d)/([1-9])(?!\d)", lambda m: str(round(int(m[1]) / int(m[2]), 3)), t)
    t = t.replace("½", " 0.5 ")
    t = re.sub(r"\d+(\.\d+)?\s*%", " ", t)
    t = re.sub(rf"(?<![{BN}])কে[.\s]*জি\.?(?![{BN}])", " কেজি ", t)
    t = re.sub(r"চi[নল]", "চাল", t)  # OCR misread
    raw = re.findall(rf"\d+(?:\.\d+)?|৳|[{BN}]+|[a-z]+|[,;।|&+\n]", t)
    return [part for tok in raw for part in _split_glued(tok)]


def _is_digit(token: str) -> bool:
    return token[0].isdigit()


def _number(tokens: list[str], i: int) -> tuple[float, int] | None:
    """Reads one number starting at i; returns (value, next index)."""
    start, offset = i, 0.0
    if tokens[i] in OFFSETS:
        offset, i = OFFSETS[tokens[i]], i + 1
    if i < len(tokens) and _is_digit(tokens[i]):
        value, i = float(tokens[i]), i + 1
    elif i < len(tokens) and tokens[i] in NUMBERS:
        value, i = float(NUMBERS[tokens[i]]), i + 1
    elif offset or (i < len(tokens) and SCALES.get(tokens[i], 0) >= 1000):  # হাজার টাকা
        value = 1.0  # সোয়া কেজি = 1.25 kg
    else:
        return None
    value += offset
    if i < len(tokens) and tokens[i] in SCALES:
        scale = SCALES[tokens[i]]
        value, i = value * scale, i + 1
        rest = _number(tokens, i) if i < len(tokens) else None
        if rest and rest[0] < scale:  # এক হাজার পাঁচশ
            value, i = value + rest[0], rest[1]
    return (round(value, 3), i) if i > start else None


def canonical_word(word: str, vocab: set[str]) -> str:
    """Maps spelling variants and case endings (চালের, ডিমটা) to a known word."""
    for suffix in ("", "গুলো", "ের", "টা", "টি", "র"):
        if word.endswith(suffix):
            stem = word[: len(word) - len(suffix)]
            if stem in vocab:
                return stem
            if stem in ALIASES:
                return ALIASES[stem]
    return word


def _find(needle: list[str], hay: list[str]) -> int:
    for i in range(len(hay) - len(needle) + 1):
        if hay[i : i + len(needle)] == needle:
            return i
    return -1


def _items(phrase: list[str], products: list[str], creating: bool) -> list[tuple[str, bool]]:
    """Names in a run of words, as (name, recognised)."""
    if "থেকে" in phrase:  # "from <supplier>"
        at = phrase.index("থেকে")
        known = set(CATALOGUE) | {w for p in products for w in p.split()}
        ends = [i + 1 for i in range(at) if phrase[i] in known]
        # "৫০ কেজি চাল আড়ত থেকে" names the product first. Marked unrecognised, so that
        # "চালের আড়ত থেকে ৫০ কেজি ডাল" still books the ডাল.
        before = _items(phrase[: ends[-1]], products, creating) if ends else []
        return [(name, False) for name, _ in before] + _items(phrase[at + 1 :], products, creating)
    words = [w for w in phrase if w not in NOISE]
    if not words:
        return []
    full = " ".join(words)
    if full in products:
        return [(full, True)]

    found, rest = [], list(words)
    for product in sorted(products, key=lambda p: -len(p.split())):
        at = _find(product.split(), rest)
        if at >= 0:
            found.append((at, product))
            rest[at : at + len(product.split())] = [""] * len(product.split())
    if len(found) > 1 or (found and not creating):
        return [(p, True) for _, p in sorted(found)]

    if not creating:  # "ডাল" when the shop only stocks "মসুর ডাল"
        partial = [p for p in products if _find(words, p.split()) >= 0]
        if len(partial) == 1:
            return [(partial[0], True)]
    return [(full, any(w in CATALOGUE for w in words))]


def _intent(tokens: list[str], has_number: bool) -> str | None:
    present = set(tokens)
    for kind, words in INTENTS.items():
        if present & words:
            if kind == "set" and not has_number:
                return "stock"
            if kind in ("restock", "set") and has_number and present & SELL:
                return "unclear"  # "স্টক থেকে ৫ কেজি চাল বিক্রি" must not set the stock to 5
            if kind in ("undo", "summary", "help") and has_number:
                # "বাতিল ৫ কেজি চাল" must not be booked as a sale
                if kind == "undo":
                    return "unclear"
                continue
            return kind
    return None


def _split_total(tokens: list[str]) -> tuple[list[str], float | None, bool]:
    """Cuts a closing "মোট ৫৫০ টাকা" off: (other tokens, taka, stood apart from the last item)."""
    at = [i for i, t in enumerate(tokens) if t in TOTAL]
    if len(at) != 1:  # several: each belongs to its own item
        return tokens, None, False
    start = at[0] + 1
    start += tokens[start : start + 1] == ["৳"]
    num = _number(tokens, start) if start < len(tokens) else None
    if not num or any(t not in NOISE and t not in SEPARATORS for t in tokens[num[1] :]):
        return tokens, None, False
    head = tokens[: at[0]]
    return head + tokens[num[1] :], num[0], not head or head[-1] in SEPARATORS


def _add_total(lines: list[Line], total: float, apart: bool):
    """Prices what the message total covers beyond the lines that have a price."""
    unpriced = [line for line in lines if line.price is None]
    if lines and not unpriced:
        return
    left = total
    if apart or lines and lines[-1].price is not None:
        left -= sum(line.price or 0 for line in lines)
    if not lines or left <= 0:
        lines.append(Line(price=total))  # incomplete, so the shopkeeper is asked
    else:
        # ponytail: several unpriced items share one price on the last of them.
        # The day's taka is right, the split per item is unknown.
        unpriced[-1].price = round(left, 2)


def _parse_lines(tokens: list[str], products: list[str], creating: bool) -> list[Line]:
    tokens, total, apart = _split_total(tokens)
    vocab = set(CATALOGUE) | {w for p in products for w in p.split()}
    lines: list[Line] = []
    cur, maybe, each = Line(), None, False
    rate = None  # (taka, unit factor), priced once the quantity is known
    last_unit_factor, prev_was_qty = 1.0, False

    def flush():
        nonlocal cur, maybe, each, rate
        if rate and cur.quantity is not None:
            cur.price = round(rate[0] * cur.quantity / (rate[1] or last_unit_factor), 2)
        if cur.item is None:
            cur.item = maybe
        only_price = cur.price is not None and cur.item is None and cur.quantity is None
        if only_price and lines and lines[-1].price is None:
            lines[-1].price = cur.price
        elif cur.quantity is not None or cur.price is not None or (cur.item and cur.item != maybe):
            lines.append(cur)
        # otherwise it was just chatter
        cur, maybe, each, rate = Line(), None, False, None

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        was_qty, prev_was_qty = prev_was_qty, False

        if tok in SEPARATORS:
            if cur.quantity is not None and (cur.item or maybe):
                flush()
            i += 1
            continue

        if tok in EACH_BEFORE:  # "প্রতি কেজি ৫০ টাকা"
            each, i = True, i + 1
            continue

        num = _number(tokens, i)
        if num:
            value, i = num
            nxt = tokens[i] if i < len(tokens) else ""
            before = tokens[i - 2] if i >= 2 else ""
            if nxt in TAKA or before == "৳":
                i += nxt in TAKA
                nxt = tokens[i] if i < len(tokens) else ""
                per_unit = each
                if cur.price is not None or rate:
                    flush()
                if nxt in UNITS:  # "৫০ টাকা কেজি"
                    rate, i = (value, UNITS[nxt][1]), i + 1
                elif nxt in EACH:  # "৫০ টাকা দরে"
                    rate, i = (value, None), i + 1
                elif per_unit:
                    rate = (value, None)
                else:
                    cur.price = round(value, 2)
                each = False
            elif nxt in UNITS:
                unit, factor = UNITS[nxt]
                i += 1
                count = _number(tokens, i) if nxt in PER_CONTAINER and i < len(tokens) else None
                if count and count[1] < len(tokens) and UNITS.get(tokens[count[1]], (unit,))[0] not in ("কেজি", "লিটার"):
                    value, i = value * count[0], count[1] + 1
                qty = round(value * factor, 3)
                if was_qty and cur.unit == unit and factor < last_unit_factor:
                    cur.quantity = round(cur.quantity + qty, 3)  # ২ কেজি ৫০০ গ্রাম
                else:
                    if cur.quantity is not None:
                        flush()
                    cur.quantity, cur.unit = qty, unit
                    last_unit_factor = factor
                prev_was_qty = True
            elif cur.quantity is None:
                cur.quantity, last_unit_factor = value, 1.0
            elif cur.unit and cur.price is None:
                cur.price = value  # ledger style: চাল ৫ কেজি ২৫০
            else:
                flush()
                cur.quantity, last_unit_factor = value, 1.0
            continue

        if tok in UNITS or tok in TAKA or tok in EACH:
            i += 1
            continue

        phrase = []
        while i < len(tokens) and not (
            tokens[i] in SEPARATORS or tokens[i] in EACH or tokens[i] in UNITS
            or tokens[i] in TAKA or _number(tokens, i)
        ):
            phrase.append(canonical_word(tokens[i], vocab))
            i += 1
        for name, recognised in _items(phrase, products, creating):
            if recognised:
                if cur.item:
                    flush()
                cur.item = name
            else:
                if cur.item and cur.quantity is not None:
                    flush()
                maybe = maybe or name
    flush()
    if total is not None:
        _add_total(lines, total, apart)
    return lines


def parse(text: str, products: list[str] = (), default: str = "sale") -> Command:
    """products: the names this shop already stocks. default: kind when no verb is given."""
    tokens = tokenize(text)
    has_number = any(_number(tokens, i) for i in range(len(tokens)))
    kind = _intent(tokens, has_number)
    if has_number and set(tokens) & NEGATIONS:
        kind = "unclear"  # "৫ কেজি চাল বিক্রি হয়নি": ask rather than book it
    if kind in ("undo", "summary", "help"):
        return Command(kind)
    creating = (kind or default) in ("restock", "set")
    lines = _parse_lines(tokens, list(products), creating)
    # A stock count has no price, কত or থেকে. With one of those it is a sale mentioning the stock.
    if kind == "set" and (set(tokens) & {"কত", "থেকে"} or any(line.price is not None for line in lines)):
        kind = "unclear"
    if kind == "unclear":
        return Command(kind, lines)
    if kind == "stock" or (kind is None and not has_number and lines):
        return Command("stock", lines)
    if not has_number and kind is None:
        if set(tokens) & SELL:  # "আজ কত বিক্রি হলো"
            return Command("summary")
        listing = set(tokens) & set(_words("তালিকা list কত"))
        return Command("stock" if listing else "unclear")
    return Command(kind or default, lines)


def is_total_row(text: str) -> bool:
    """A "মোট ৫০০ টাকা" row in a ledger photo, which is not a sale."""
    return bool(set(tokenize(text)) & TOTAL)
