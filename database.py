"""SQLite storage. Every shop (sender number) has its own products and history."""
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from parser import CATALOGUE, Line

# Bangladesh has no daylight saving, so a fixed offset is enough.
DHAKA = timezone(timedelta(hours=6))
SIGN = {"sale": -1, "waste": -1, "restock": 1, "return": 1}
LOW_STOCK_SHARE = 0.2  # default alert level: 20% of the first delivery


class StockError(Exception):
    """A request the shopkeeper has to correct. code picks the reply text."""

    def __init__(self, code: str, **info):
        super().__init__(code)
        self.code, self.info = code, info


@contextmanager
def _db():
    conn = sqlite3.connect(os.getenv("DATABASE_PATH", "dukandost.db"), isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def init_db():
    with _db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS products (
            shop TEXT NOT NULL, name TEXT NOT NULL, unit TEXT NOT NULL,
            stock REAL NOT NULL CHECK (stock >= 0), reorder_point REAL NOT NULL,
            PRIMARY KEY (shop, name))""")
        db.execute("""CREATE TABLE IF NOT EXISTS movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT, shop TEXT NOT NULL, batch TEXT NOT NULL,
            kind TEXT NOT NULL, item TEXT NOT NULL, unit TEXT NOT NULL, delta REAL NOT NULL, price REAL,
            old_unit TEXT NOT NULL, old_reorder_point REAL NOT NULL,
            created_at INTEGER NOT NULL, undone INTEGER NOT NULL DEFAULT 0)""")
        db.execute("CREATE INDEX IF NOT EXISTS movements_shop ON movements (shop, created_at)")
        db.execute("""CREATE TABLE IF NOT EXISTS inbox (
            message_sid TEXT PRIMARY KEY, shop TEXT NOT NULL, body TEXT NOT NULL,
            created_at INTEGER NOT NULL)""")


def claim_message(message_sid: str, shop: str, body: str) -> bool:
    """Records a message. False if Twilio already delivered it once."""
    with _db() as db:
        cur = db.execute("INSERT OR IGNORE INTO inbox VALUES (?, ?, ?, ?)",
                         (message_sid, shop, body, int(time.time())))
        return cur.rowcount == 1


def products(shop: str) -> list[dict]:
    with _db() as db:
        return [dict(r) for r in db.execute("SELECT * FROM products WHERE shop = ? ORDER BY name", (shop,))]


def _get(db, shop, name):
    return db.execute("SELECT * FROM products WHERE shop = ? AND name = ?", (shop, name)).fetchone()


def _missing(db, shop, name) -> StockError:
    words = set(name.split())
    names = [r["name"] for r in db.execute("SELECT name FROM products WHERE shop = ?", (shop,))]
    return StockError("unknown_item", item=name, similar=[n for n in names if words & set(n.split())])


def _check_unit(product, line: Line):
    if line.unit is None or line.unit == product["unit"]:
        return
    # "৫টা" is how people count anything that isn't weighed
    if line.unit == "পিস" and product["unit"] not in ("কেজি", "লিটার"):
        return
    raise StockError("wrong_unit", item=product["name"], unit=product["unit"], given=line.unit)


def _record(db, batch: str, kind: str, old, unit: str, delta: float, price: float | None = None):
    """Adds to the history. old is the product row before the change, which undo puts back."""
    db.execute("""INSERT INTO movements (shop, batch, kind, item, unit, delta, price, old_unit, old_reorder_point,
                  created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
               (old["shop"], batch, kind, old["name"], unit, delta, price, old["unit"], old["reorder_point"],
                int(time.time())))


def apply(shop: str, batch: str, kind: str, lines: list[Line]) -> list[dict]:
    """Books all lines, or none of them if one is refused."""
    results = []
    with _db() as db:
        for line in lines:
            product, created = _get(db, shop, line.item), False
            if product is None:
                if kind not in ("restock", "set"):
                    raise _missing(db, shop, line.item)
                default_unit = next((CATALOGUE[w] for w in reversed(line.item.split()) if w in CATALOGUE), "পিস")
                db.execute("INSERT INTO products VALUES (?, ?, ?, 0, ?)",
                           (shop, line.item, line.unit or default_unit, round(line.quantity * LOW_STOCK_SHARE, 3)))
                product, created = _get(db, shop, line.item), True
            unit, reorder_point = product["unit"], product["reorder_point"]
            try:
                _check_unit(product, line)
            except StockError:
                if kind != "set":
                    raise
                # A correction is a fresh count, so it may also change what the item is counted in.
                unit, reorder_point = line.unit, round(line.quantity * LOW_STOCK_SHARE, 3)

            stock = product["stock"]
            delta = line.quantity - stock if kind == "set" else SIGN[kind] * line.quantity
            new = round(stock + delta, 3)
            if new < 0:
                raise StockError("not_enough", item=line.item, stock=stock, unit=unit,
                                 wanted=line.quantity)
            db.execute("UPDATE products SET stock = ?, unit = ?, reorder_point = ? WHERE shop = ? AND name = ?",
                       (new, unit, reorder_point, shop, line.item))
            _record(db, batch, kind, product, unit, delta, line.price)
            results.append({"item": line.item, "quantity": line.quantity, "unit": unit,
                            "price": line.price, "stock": new, "created": created,
                            "low": new <= reorder_point})
    return results


def set_alert(shop: str, batch: str, lines: list[Line]) -> list[dict]:
    with _db() as db:
        for line in lines:
            product = _get(db, shop, line.item)
            if product is None:
                raise _missing(db, shop, line.item)
            _check_unit(product, line)
            db.execute("UPDATE products SET reorder_point = ? WHERE shop = ? AND name = ?",
                       (line.quantity, shop, line.item))
            _record(db, batch, "alert", product, product["unit"], 0)
        return [dict(_get(db, shop, line.item)) for line in lines]


def undo_last(shop: str) -> list[dict]:
    """Reverses everything the shop's latest message changed."""
    with _db() as db:
        last = db.execute("SELECT batch FROM movements WHERE shop = ? AND undone = 0 ORDER BY id DESC LIMIT 1",
                          (shop,)).fetchone()
        if last is None:
            return []
        rows = db.execute("SELECT * FROM movements WHERE shop = ? AND batch = ? AND undone = 0 ORDER BY id DESC",
                          (shop, last["batch"])).fetchall()
        results = []
        for m in rows:
            product = _get(db, shop, m["item"])
            # max() only absorbs float dust: undo runs newest first
            stock = max(0, round(product["stock"] - m["delta"], 3))
            db.execute("UPDATE products SET stock = ?, unit = ?, reorder_point = ? WHERE shop = ? AND name = ?",
                       (stock, m["old_unit"], m["old_reorder_point"], shop, m["item"]))
            db.execute("UPDATE movements SET undone = 1 WHERE id = ?", (m["id"],))
            results.append({"item": m["item"], "kind": m["kind"], "unit": m["old_unit"], "stock": stock})
            # A product that only existed because of a misheard message goes away again.
            if not db.execute("SELECT 1 FROM movements WHERE shop = ? AND item = ? AND undone = 0 LIMIT 1",
                              (shop, m["item"])).fetchone():
                db.execute("DELETE FROM products WHERE shop = ? AND name = ?", (shop, m["item"]))
        return results


def today(shop: str, now: datetime | None = None) -> list[dict]:
    """Per item and kind: quantity, taka, and how many entries had no price."""
    now = (now or datetime.now(DHAKA)).astimezone(DHAKA)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = int(midnight.timestamp())
    with _db() as db:
        return [dict(r) for r in db.execute("""
            SELECT kind, item, unit, SUM(ABS(delta)) AS quantity,
                   SUM(COALESCE(price, 0)) AS taka, SUM(price IS NULL) AS unpriced
            FROM movements
            WHERE shop = ? AND undone = 0 AND kind NOT IN ('set', 'alert')
              AND created_at >= ? AND created_at < ?
            GROUP BY kind, item, unit ORDER BY kind, taka DESC""",
            (shop, start, start + 86400))]
