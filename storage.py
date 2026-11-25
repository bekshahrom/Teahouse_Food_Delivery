import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime

DB_FILE = "bot.db"
OLD_MENU_FILE = "menu.json"  # файли кӯҳна, як маротиба ба SQLite кӯчонида мешавад

STATUS_LABELS = {
    "new": "🆕 Нав",
    "accepted": "🍳 Тайёр мешавад",
    "delivering": "🚚 Дар роҳ",
    "done": "✅ Расонида шуд",
    "cancelled": "❌ Бекор шуд",
}

PAYMENT_LABELS = {
    "cash": "💵 Нақд",
    "card": "💳 Бо корт",
}


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Ҷадвалҳоро месозад ва базаи кӯҳнаро нав мекунад. Дар оғози main() як бор даъват кунед."""
    with closing(_connect()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS menu (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                price INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                user_name TEXT NOT NULL,
                phone TEXT,
                address TEXT,
                items TEXT NOT NULL,
                total INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'new',
                created_at TEXT NOT NULL,
                payment TEXT,
                lat REAL,
                lon REAL
            )
            """
        )
        _migrate_orders(conn)
    _import_old_menu()


def _migrate_orders(conn: sqlite3.Connection) -> None:
    """Агар bot.db-и кӯҳна бошад, сутунҳои навро илова мекунад."""
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(orders)")}
    for column, ddl in (("payment", "TEXT"), ("lat", "REAL"), ("lon", "REAL")):
        if column not in existing:
            conn.execute(f"ALTER TABLE orders ADD COLUMN {column} {ddl}")


def _import_old_menu() -> None:
    if not os.path.exists(OLD_MENU_FILE) or get_menu():
        return
    try:
        with open(OLD_MENU_FILE, "r", encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, json.JSONDecodeError):
        return
    for item in old:
        try:
            add_item(str(item["name"]).strip(), int(str(item["price"]).strip()))
        except (KeyError, TypeError, ValueError):
            continue


# ---------- Меню ----------

def get_menu() -> list[dict]:
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT id, name, price FROM menu ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT id, name, price FROM menu WHERE id = ?", (item_id,)
        ).fetchone()
    return dict(row) if row else None


def add_item(name: str, price: int) -> int | None:
    """Id-и хуроки нав ё None, агар чунин ном аллакай бошад."""
    if any(i["name"].casefold() == name.casefold() for i in get_menu()):
        return None
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "INSERT INTO menu (name, price) VALUES (?, ?)", (name, price)
        )
        return cur.lastrowid


def update_item(item_id: int, name: str, price: int) -> bool:
    """False, агар хурок ёфт нашавад ё ном бо хуроки дигар такрор шавад."""
    for i in get_menu():
        if i["id"] != item_id and i["name"].casefold() == name.casefold():
            return False
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "UPDATE menu SET name = ?, price = ? WHERE id = ?", (name, price, item_id)
        )
        return cur.rowcount > 0


def delete_item(item_id: int) -> bool:
    with closing(_connect()) as conn, conn:
        cur = conn.execute("DELETE FROM menu WHERE id = ?", (item_id,))
        return cur.rowcount > 0


# ---------- Фармоишҳо ----------

def create_order(
    user_id: int,
    user_name: str,
    items: list[dict],
    phone: str | None = None,
    address: str | None = None,
    payment: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
) -> int:
    """items: [{"name": "Палав", "price": 25, "qty": 2}, ...]"""
    total = sum(i["price"] * i["qty"] for i in items)
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            """
            INSERT INTO orders
                (user_id, user_name, phone, address, items, total, status,
                 created_at, payment, lat, lon)
            VALUES (?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?)
            """,
            (
                user_id,
                user_name,
                phone,
                address,
                json.dumps(items, ensure_ascii=False),
                total,
                datetime.now().isoformat(timespec="seconds"),
                payment,
                lat,
                lon,
            ),
        )
        return cur.lastrowid


def get_order(order_id: int) -> dict | None:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not row:
        return None
    order = dict(row)
    order["items"] = json.loads(order["items"])
    return order


def get_user_orders(user_id: int, limit: int = 5) -> list[dict]:
    with closing(_connect()) as conn:
        rows = conn.execute(
            """
            SELECT id, total, status, created_at
            FROM orders WHERE user_id = ?
            ORDER BY id DESC LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def set_order_status(order_id: int, status: str) -> bool:
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "UPDATE orders SET status = ? WHERE id = ?", (status, order_id)
        )
        return cur.rowcount > 0
