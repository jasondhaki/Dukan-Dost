import pytest

from parser import parse


def lines(text, products=("চাল", "ডাল", "ডিম"), **kw):
    return [(l.item, l.quantity, l.unit, l.price) for l in parse(text, list(products), **kw).lines]


RICE = ("চাল", 5, "কেজি", 250)


@pytest.mark.parametrize("text", [
    "৫ কেজি চাল ২৫০ টাকা",  # the README example the old parser booked as 250 kg
    "5 kg rice 250 taka", "৫কেজি চাল ২৫০টাকা", "চাল ৫ কেজি ২৫০ টাকা", "২৫০ টাকা ৫ কেজি চাল",
    "পাঁচ কেজি চাল আড়াইশ টাকা", "পাঁচ কেজি চাল দুইশ পঞ্চাশ টাকা", "৫ কে.জি. চাল ৳২৫০",
    "চাল ৫ কেজি ২৫০/-", "চাল ৫ কেজি ২৫০", "আজ রহিম ভাই ৫ কেজি চাল নিলো ২৫০ টাকা",
    "৫ কেজি চালের দাম ২৫০ টাকা", "৫ কেজি চাল ৫০ টাকা কেজি", "৫ কেজি চাল ৫০ টাকা দরে",
    "৫ কেজি চাল প্রতি কেজি ৫০ টাকা", "বিক্রি করে ৫ কেজি চাল ২৫০ টাকা", "১২/১০/২৫ চাল ৫ কেজি ২৫০ টাকা",
    "চাল ৫০ টাকা কেজি ৫ কেজি", "৫ কেজি চাল ২৫০ টাকা ৫% ছাড়", "৫ কেজি চIন ২৫০ টাকা", "৫ কেজি চাল, ২৫০ টাকা", "৫ কেজি চাল\n২৫০ টাকা",
])
def test_one_sale_many_spellings(text):
    assert parse(text, ["চাল"]).kind == "sale"
    assert lines(text) == [RICE]


@pytest.mark.parametrize("text,quantity,unit", [
    ("আধা কেজি চাল", 0.5, "কেজি"), ("দেড় কেজি চাল", 1.5, "কেজি"), ("সাড়ে তিন কেজি চাল", 3.5, "কেজি"),
    ("পৌনে দুই কেজি চাল", 1.75, "কেজি"), ("৫০০ গ্রাম চাল", 0.5, "কেজি"), ("২ কেজি ৫০০ গ্রাম চাল", 2.5, "কেজি"),
    ("১/২ কেজি চাল", 0.5, "কেজি"), ("২.৫ কেজি চাল", 2.5, "কেজি"), ("১,৫০০ কেজি চাল", 1500, "কেজি"),
    ("এক মণ চাল", 40, "কেজি"), ("৫ চাল", 5, None),
])
def test_quantities(text, quantity, unit):
    assert lines(text) == [("চাল", quantity, unit, None)]


def test_a_thousand():
    assert lines("হাজার টাকা ২০ কেজি চাল") == [("চাল", 20, "কেজি", 1000)]


def test_eggs():
    assert lines("দুই হালি ডিম ১০০ টাকা") == [("ডিম", 8, "পিস", 100)]
    assert lines("পাঁচটা ডিম") == [("ডিম", 5, "পিস", None)]


def test_two_encodings_of_the_same_letter():
    for ya in ("\u09df", "\u09af\u09bc"):
        assert lines(f"২ কেজি ম{ya}দা", [])[0][0] == lines("২ কেজি flour", [])[0][0]


@pytest.mark.parametrize("text", [
    "৫ কেজি চাল ২৫০ টাকা ২ কেজি ডাল ৩০০ টাকা", "চাল ৫ কেজি ২৫০ টাকা, ডাল ২ কেজি ৩০০ টাকা",
    "৫ কেজি চাল ২৫০ টাকা আর ২ কেজি ডাল ৩০০ টাকা", "চাল ৫ কেজি ২৫০ টাকা\nডাল ২ কেজি ৩০০ টাকা",
])
def test_several_items(text):
    assert lines(text) == [RICE, ("ডাল", 2, "কেজি", 300)]


@pytest.mark.parametrize("text", ["চাল ৫ ২৫০", "চাল ২৫০ টাকা", "৫ কেজি ২৫০ টাকা", "চাল ডাল ৫ কেজি", "০ কেজি চাল"])
def test_ambiguous_messages_are_not_complete(text):
    parsed = parse(text, ["চাল", "ডাল"])
    assert not all(l.complete(parsed.kind) for l in parsed.lines)


def test_stock_can_be_set_to_zero():
    parsed = parse("স্টক চাল ০ কেজি", ["চাল"])
    assert parsed.kind == "set" and parsed.lines[0].complete("set")


@pytest.mark.parametrize("text,kind", [
    ("৫০ কেজি চাল কিনলাম", "restock"), ("add 50 kg rice", "restock"), ("ফেরত ১ কেজি চাল", "return"),
    ("নষ্ট ২টা ডিম", "waste"), ("স্টক চাল ৪০ কেজি", "set"), ("স্টক", "stock"), ("চাল কত আছে?", "stock"),
    ("সতর্কতা চাল ১০ কেজি", "alert"), ("হিসাব", "summary"), ("আজকের বিক্রি", "summary"), ("বাতিল", "undo"),
    ("বাতিল ৫ কেজি চাল", "unclear"), ("৫ কেজি চাল না", "unclear"), ("৫ কেজি চাল বিক্রি হয়নি", "unclear"), ("সাহায্য", "help"), ("hello", "help"), ("কেমন আছেন", "unclear"), ("", "unclear"),
    # a sale must never overwrite the stock level
    ("স্টক থেকে ৫ কেজি চাল বিক্রি", "unclear"), ("৫ কেজি চাল বিক্রি করলাম, স্টক কত", "unclear"),
    ("৫ কেজি চাল ২৫০ টাকা, স্টক কত", "unclear"), ("স্টক থেকে ৫ কেজি চাল দিলাম", "unclear"),
    ("স্টক ৫ কেজি চাল ২৫০ টাকা", "unclear"), ("স্টক চাল ৪০ কেজি আছে", "set"),
    ("ফেরত দিলাম ৫ কেজি চাল", "return"), ("আজ কত বিক্রি হলো", "summary"), ("স্টক কত", "stock"),
])
def test_commands(text, kind):
    assert parse(text, ["চাল", "ডিম"]).kind == kind


def test_product_names():
    stocked = ["মসুর ডাল", "মুগ ডাল", "চাল", "মিনিকেট চাল"]
    assert lines("২ কেজি মুগ ডাল", stocked)[0][0] == "মুগ ডাল"
    assert lines("২ কেজি মিনিকেট চাল", stocked)[0][0] == "মিনিকেট চাল"
    assert lines("২ কেজি ডাল", stocked)[0][0] == "ডাল"  # two candidates: the database will ask
    assert lines("২ কেজি ডাল", ["মসুর ডাল"])[0][0] == "মসুর ডাল"
    assert lines("২০ কেজি মসুর ডাল কিনলাম", ["ডাল"])[0][0] == "মসুর ডাল"
    assert lines("১০টা কলা কিনলাম", [])[0][:2] == ("কলা", 10)
    assert lines("রহিম ট্রেডার্স থেকে ৫০ কেজি চাল কিনলাম", [])[0][0] == "চাল"


@pytest.mark.parametrize("text,prices", [
    ("৫ কেজি চাল ২৫০ টাকা, ২ কেজি ডাল ৩০০ টাকা, মোট ৫৫০ টাকা", [250, 300]),
    ("৫ কেজি চাল ২৫০ টাকা, ২ কেজি ডাল, মোট ৫৫০ টাকা", [250, 300]),
    ("৫ কেজি চাল ২৫০, ২ কেজি ডাল ৩০০ মোট ৫৫০", [250, 300]),
    ("মোট ৫ কেজি চাল ২৫০ টাকা", [250]),
    ("৫ কেজি চাল মোট ২৫০ টাকা", [250]),
])
def test_message_total(text, prices):
    assert [l[3] for l in lines(text)] == prices
    assert all(l.complete("sale") for l in parse(text, ["চাল", "ডাল"]).lines)


def test_total_that_cannot_be_right_is_asked_about():
    parsed = parse("৫ কেজি চাল ২৫০ টাকা, ২ কেজি ডাল, মোট ২০০ টাকা", ["চাল", "ডাল"])
    assert not all(l.complete("sale") for l in parsed.lines)


def test_product_before_the_supplier():
    assert lines("৫০ কেজি চাল আড়ত থেকে কিনলাম", [])[0][:2] == ("চাল", 50)


def test_sacks_of_a_known_weight():
    assert lines("৫০ কেজির ২ বস্তা চাল কিনলাম") == [("চাল", 100, "কেজি", None)]
    assert lines("চাল ৫ কেজি ২ বস্তা আলু") == [("চাল", 5, "কেজি", None), ("আলু", 2, "বস্তা", None)]
