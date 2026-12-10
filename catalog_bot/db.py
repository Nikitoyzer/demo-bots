import json
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).with_name("shop.db")

STATUSES = {
    "new": "🆕 Новий",
    "paid": "💰 Оплачено",
    "sent": "🚚 Відправлено",
    "done": "✅ Виконано",
    "canceled": "❌ Скасовано",
}


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init():
    with _conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS cart (
                user_id INTEGER NOT NULL,
                product TEXT NOT NULL,
                qty INTEGER NOT NULL,
                PRIMARY KEY (user_id, product)
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                items TEXT NOT NULL,
                total INTEGER NOT NULL,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                delivery TEXT NOT NULL,
                address TEXT NOT NULL,
                payment TEXT NOT NULL,
                comment TEXT,
                status TEXT NOT NULL DEFAULT 'new',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )"""
        )


# ---------- кошик ----------

def cart_get(user_id: int) -> dict[str, int]:
    with _conn() as c:
        rows = c.execute("SELECT product, qty FROM cart WHERE user_id = ?", (user_id,)).fetchall()
    return {r["product"]: r["qty"] for r in rows}


def cart_change(user_id: int, product: str, delta: int) -> int:
    """Змінює кількість товару в кошику, повертає нову кількість."""
    qty = cart_get(user_id).get(product, 0) + delta
    with _conn() as c:
        if qty <= 0:
            c.execute("DELETE FROM cart WHERE user_id = ? AND product = ?", (user_id, product))
            return 0
        c.execute(
            "INSERT INTO cart (user_id, product, qty) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, product) DO UPDATE SET qty = excluded.qty",
            (user_id, product, qty),
        )
    return qty


def cart_clear(user_id: int):
    with _conn() as c:
        c.execute("DELETE FROM cart WHERE user_id = ?", (user_id,))


# ---------- замовлення ----------

def order_create(user_id: int, items: dict[str, int], total: int, name: str, phone: str,
                 delivery: str, address: str, payment: str, comment: str | None) -> int:
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO orders (user_id, items, total, name, phone, delivery, address, payment, comment) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, json.dumps(items), total, name, phone, delivery, address, payment, comment),
        )
        return cur.lastrowid


def order_get(order_id: int):
    with _conn() as c:
        return c.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()


def order_set_status(order_id: int, status: str):
    with _conn() as c:
        c.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))


def orders_by_user(user_id: int, limit: int = 10):
    with _conn() as c:
        return c.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
        ).fetchall()


def orders_active():
    with _conn() as c:
        return c.execute(
            "SELECT * FROM orders WHERE status IN ('new', 'paid', 'sent') ORDER BY id"
        ).fetchall()


def stats():
    with _conn() as c:
        row = c.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(total), 0) AS s FROM orders WHERE status != 'canceled'"
        ).fetchone()
    return row["n"], row["s"]
