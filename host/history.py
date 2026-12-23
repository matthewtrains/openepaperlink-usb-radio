"""Signal, battery and check-ins of every tag, summed up per hour in a small database.

A problem here is logged and never stops the radio or the web page.
"""

from __future__ import annotations

import logging
import os
import pathlib
import sqlite3
import threading
import time

log = logging.getLogger("history")
HOUR = 3600
KEEP_HOURS = 400 * 24
STEPS = {1: 1, 7: 1, 30: 6, 365: 24}  # days shown -> hours in one point of the chart
SAME_CHECKIN_S = 10  # a tag that missed the answer asks again within a few seconds
NO_READING = (0, 1337)  # what tags send before they have measured their battery
FORECAST_DAYS, NEEDED_DAYS = 90, 14
TABLES = """
CREATE TABLE IF NOT EXISTS hours (mac TEXT, hour INTEGER, checkins INTEGER, rssi_sum INTEGER, rssi_min INTEGER,
    rssi_max INTEGER, battery INTEGER, PRIMARY KEY (mac, hour)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS radio (hour INTEGER PRIMARY KEY, seconds REAL);
"""


def forecast(points: list[tuple[float, float]], low: int) -> dict:
    """(day, millivolts) in order -> when the battery reaches the low mark, if that can be told."""
    start = 0
    for i in range(1, len(points)):
        if points[i][1] - points[i - 1][1] >= 150:
            start = i  # a new battery
    points = points[start:]
    if not points:
        return {"state": "unknown"}
    if points[-1][1] < low:
        return {"state": "low"}
    span = points[-1][0] - points[0][0]
    if span < NEEDED_DAYS or len(points) < NEEDED_DAYS // 2:
        return {"state": "learning", "days": max(1, round(NEEDED_DAYS - span))}
    mean_x = sum(x for x, _ in points) / len(points)
    mean_y = sum(y for _, y in points) / len(points)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / sum((x - mean_x) ** 2 for x, _ in points)
    if -slope * span < 20:  # less than warmth and rounding do
        return {"state": "steady"}
    now = mean_y + slope * (points[-1][0] - mean_x)
    return {"state": "falling", "days": max(1, round((now - low) / -slope))}


class History:
    def __init__(self, path: str | pathlib.Path):
        self.path = pathlib.Path(path)
        self.lock = threading.Lock()
        self.hours: dict[tuple[str, int], list] = {}  # not written yet
        self.last: dict[str, float] = {}
        self.radio: dict[int, float] = {}
        self.db: sqlite3.Connection | None = None
        self.cleaned = 0
        try:
            try:
                self._open()
            except sqlite3.DatabaseError as err:
                if isinstance(err, sqlite3.OperationalError):
                    raise
                log.error("the history file is damaged, starting a new one: %s", err)
                os.replace(self.path, self.path.with_suffix(".damaged"))
                self._open()
        except (sqlite3.Error, OSError) as err:
            log.error("no history is kept: %s", err)

    def _open(self) -> None:
        db = sqlite3.connect(self.path, check_same_thread=False)
        try:
            db.executescript(TABLES)
        except sqlite3.Error:
            db.close()
            raise
        self.db = db

    def checkin(self, mac: str, rssi: int, battery: int | None = None, now: float | None = None) -> None:
        now = time.time() if now is None else now
        battery = 0 if battery in NO_READING or battery is None else battery
        with self.lock:
            again = 0 <= now - self.last.get(mac, -1e9) < SAME_CHECKIN_S
            self.last[mac] = now
            row = self.hours.get((mac, int(now // HOUR)))
            if row is None:
                self.hours[mac, int(now // HOUR)] = [1 - again, 0 if again else rssi, rssi, rssi, battery]
                return
            if not again:
                row[0] += 1
                row[1] += rssi
            row[2], row[3], row[4] = min(row[2], rssi), max(row[3], rssi), battery or row[4]

    def online(self, seconds: float, now: float | None = None) -> None:
        """The radio was connected for the last so many seconds."""
        hour = int((time.time() if now is None else now) // HOUR)
        with self.lock:
            self.radio[hour] = self.radio.get(hour, 0) + seconds

    def flush(self) -> None:
        with self.lock:
            self._flush()

    def _flush(self) -> None:
        if self.db is None:
            self.hours.clear()
            self.radio.clear()
            return
        if not self.hours and not self.radio:
            return
        try:
            with self.db:
                self.db.executemany(
                    "INSERT INTO hours VALUES (?,?,?,?,?,?,?) ON CONFLICT (mac, hour) DO UPDATE SET "
                    "checkins = checkins + excluded.checkins, rssi_sum = rssi_sum + excluded.rssi_sum, "
                    "rssi_min = min(rssi_min, excluded.rssi_min), rssi_max = max(rssi_max, excluded.rssi_max), "
                    "battery = CASE WHEN excluded.battery THEN excluded.battery ELSE battery END",
                    [(*key, *row) for key, row in self.hours.items()])
                self.db.executemany("INSERT INTO radio VALUES (?,?) ON CONFLICT (hour) DO UPDATE SET "
                                    "seconds = seconds + excluded.seconds", list(self.radio.items()))
                day = int(time.time() // 86400)
                if day != self.cleaned:
                    for table in ("hours", "radio"):
                        self.db.execute(f"DELETE FROM {table} WHERE hour < ?", (day * 24 - KEEP_HOURS,))
                    self.cleaned = day
        except sqlite3.Error as err:
            log.error("cannot save the history: %s", err)
            if len(self.hours) < 5000:
                return  # tried again a minute later
        self.hours.clear()
        self.radio.clear()

    def forget(self, mac: str) -> None:
        with self.lock:
            self.last.pop(mac, None)
            for key in [k for k in self.hours if k[0] == mac]:
                del self.hours[key]
            if self.db:
                try:
                    with self.db:
                        self.db.execute("DELETE FROM hours WHERE mac = ?", (mac,))
                except sqlite3.Error as err:
                    log.error("cannot delete the history of %s: %s", mac, err)

    def report(self, mac: str, days: int, low: int, now: float | None = None) -> dict:
        """What the web page draws. Times are in seconds, the start of each point."""
        step = STEPS[days]
        hour = int((time.time() if now is None else now) // HOUR)
        start = (hour // step - days * 24 // step + 1) * step
        empty = {"step": step * HOUR, "start": start * HOUR, "end": (hour // step + 1) * step * HOUR, "points": [],
                 "radio": [], "heard": 0, "possible": 0, "battery": {"state": "unknown"}}
        with self.lock:
            self._flush()
            if self.db is None:
                return empty
            try:
                points = self.db.execute(
                    "SELECT hour / ? * ?, sum(checkins), sum(rssi_sum) * 1.0 / max(1, sum(checkins)), min(rssi_min), "
                    "max(rssi_max), avg(nullif(battery, 0)) FROM hours WHERE mac = ? AND hour >= ? AND hour <= ? "
                    "GROUP BY 1 ORDER BY 1", (step, step, mac, start, hour)).fetchall()
                radio = self.db.execute("SELECT hour / ? * ?, sum(seconds) FROM radio WHERE hour >= ? AND hour <= ? "
                                        "GROUP BY 1 ORDER BY 1", (step, step, start, hour)).fetchall()
                # only full hours count, from the first one after this tag was heard at all
                possible, heard = self.db.execute(
                    "SELECT count(*), count(h.hour) FROM radio r LEFT JOIN hours h ON h.hour = r.hour AND h.mac = ?1 "
                    "WHERE r.seconds >= 3300 AND r.hour >= ?2 AND r.hour < ?3 "
                    "AND r.hour > (SELECT min(hour) FROM hours WHERE mac = ?1)", (mac, start, hour)).fetchone()
                battery = self.db.execute(
                    "SELECT hour / 24, avg(battery) FROM hours WHERE mac = ? AND battery > 0 AND hour >= ? "
                    "GROUP BY 1 ORDER BY 1", (mac, hour - FORECAST_DAYS * 24)).fetchall()
            except sqlite3.Error as err:
                log.error("cannot read the history: %s", err)
                return empty
        return empty | {
            "points": [{"t": t * HOUR, "n": n, "rssi": round(avg, 1) if n else worst, "min": worst, "max": best,
                        "mv": round(mv) if mv else None} for t, n, avg, worst, best, mv in points],
            "radio": [[t * HOUR, round(s)] for t, s in radio],
            "heard": heard, "possible": possible, "battery": forecast(battery, low)}

    def close(self) -> None:
        with self.lock:
            self._flush()
            if self.db:
                self.db.close()
                self.db = None
