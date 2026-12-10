import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).with_name("bookings.db")


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init():
    with _conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                service TEXT NOT NULL,
                day TEXT NOT NULL,
                time TEXT NOT NULL,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(day, time)
            )"""
        )


def taken_times(day: str) -> set[str]:
    with _conn() as c:
        rows = c.execute("SELECT time FROM bookings WHERE day = ?", (day,)).fetchall()
    return {r["time"] for r in rows}


def add(user_id: int, service: str, day: str, time: str, name: str, phone: str) -> int | None:
    """Повертає id запису або None, якщо слот уже зайнятий."""
    try:
        with _conn() as c:
            cur = c.execute(
                "INSERT INTO bookings (user_id, service, day, time, name, phone) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, service, day, time, name, phone),
            )
            return cur.lastrowid
    except sqlite3.IntegrityError:
        return None


def user_bookings(user_id: int, from_day: str):
    with _conn() as c:
        return c.execute(
            "SELECT * FROM bookings WHERE user_id = ? AND day >= ? ORDER BY day, time",
            (user_id, from_day),
        ).fetchall()


def upcoming(from_day: str):
    with _conn() as c:
        return c.execute(
            "SELECT * FROM bookings WHERE day >= ? ORDER BY day, time", (from_day,)
        ).fetchall()


def get(booking_id: int):
    with _conn() as c:
        return c.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()


def delete(booking_id: int, user_id: int | None = None) -> bool:
    with _conn() as c:
        if user_id is None:
            cur = c.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
        else:
            cur = c.execute("DELETE FROM bookings WHERE id = ? AND user_id = ?", (booking_id, user_id))
        return cur.rowcount > 0
