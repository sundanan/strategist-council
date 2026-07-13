#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

DATA_DIR = os.path.expanduser("~/.strategist-council")
DB_PATH = os.path.join(DATA_DIR, "meetings.db")


def init_db():
    Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS meeting_reports (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                idea TEXT NOT NULL,
                idea_summary TEXT NOT NULL,
                advisors_json TEXT NOT NULL,
                minutes TEXT NOT NULL,
                swot_json TEXT NOT NULL,
                actions_json TEXT NOT NULL
            )
        """)
        _migrate_schema(conn)
        conn.commit()


def _migrate_schema(conn):
    existing = {row[1] for row in conn.execute("PRAGMA table_info(meeting_reports)").fetchall()}
    if "full_record" not in existing:
        conn.execute("ALTER TABLE meeting_reports ADD COLUMN full_record TEXT NOT NULL DEFAULT ''")
    if "save_minutes" not in existing:
        conn.execute("ALTER TABLE meeting_reports ADD COLUMN save_minutes INTEGER NOT NULL DEFAULT 1")
    if "save_full_record" not in existing:
        conn.execute("ALTER TABLE meeting_reports ADD COLUMN save_full_record INTEGER NOT NULL DEFAULT 0")
    if "formatted_record" not in existing:
        conn.execute("ALTER TABLE meeting_reports ADD COLUMN formatted_record TEXT NOT NULL DEFAULT ''")


def save_report(meeting_id, idea, compact_result, save_minutes=True, save_full_record=False, full_record="", formatted_record="", reports_dir=""):
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO meeting_reports
            (id, created_at, idea, idea_summary, advisors_json, minutes, swot_json, actions_json, full_record, formatted_record, save_minutes, save_full_record)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                meeting_id,
                datetime.now().isoformat(timespec="seconds"),
                idea,
                compact_result.get("idea_summary", ""),
                json.dumps(compact_result.get("advisors", []), ensure_ascii=False),
                compact_result.get("minutes", "") if save_minutes else "",
                json.dumps(compact_result.get("swot", {}), ensure_ascii=False),
                json.dumps(compact_result.get("actions", []), ensure_ascii=False),
                full_record if save_full_record else "",
                formatted_record if save_full_record else "",
                int(save_minutes),
                int(save_full_record),
            )
        )
        conn.commit()
    if reports_dir:
        _save_report_file(meeting_id, idea, compact_result, save_minutes, save_full_record, full_record, formatted_record, reports_dir)


def _save_report_file(meeting_id, idea, compact_result, save_minutes, save_full_record, full_record, formatted_record, reports_dir):
    output_dir = Path(os.path.expanduser(reports_dir))
    output_dir.mkdir(parents=True, exist_ok=True)
    created_at = datetime.now().strftime("%Y%m%d-%H%M%S")
    title = compact_result.get("idea_summary") or idea or meeting_id
    file_name = f"{created_at}-{_safe_filename(title)[:40]}.md"
    path = output_dir / file_name
    path.write_text(_format_report_markdown(idea, compact_result, save_minutes, save_full_record, full_record, formatted_record), encoding="utf-8")


def _safe_filename(value):
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in value.strip())
    return "-".join(part for part in safe.split("-") if part) or "report"


def _format_report_markdown(idea, compact_result, save_minutes, save_full_record, full_record, formatted_record):
    lines = [
        f"# {compact_result.get('idea_summary') or idea or '军师团报告'}",
        "",
        "## 原始议题",
        idea,
        "",
        "## 参会军师",
        *[f"- {advisor}" for advisor in compact_result.get("advisors", [])],
        "",
        "## SWOT 分析",
    ]
    swot = compact_result.get("swot", {})
    for key, label in (("strengths", "优势"), ("weaknesses", "劣势"), ("opportunities", "机会"), ("threats", "威胁")):
        lines.extend([f"### {label}", *[f"- {item}" for item in swot.get(key, [])], ""])
    actions = compact_result.get("actions", [])
    lines.extend(["## 行动建议", *[f"{index}. {item}" for index, item in enumerate(actions, start=1)], ""])
    if save_minutes:
        lines.extend(["## 简报纪要", compact_result.get("minutes", ""), ""])
    if save_full_record and full_record:
        lines.extend(["## 全文记录", formatted_record or full_record, ""])
    return "\n".join(lines).strip() + "\n"


def list_reports(limit=20):
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, created_at, idea, idea_summary, advisors_json, minutes, swot_json, actions_json, full_record, formatted_record, save_minutes, save_full_record
            FROM meeting_reports
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,)
        ).fetchall()
    return [_row_to_report(row) for row in rows]


def get_report(report_id):
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, created_at, idea, idea_summary, advisors_json, minutes, swot_json, actions_json, full_record, formatted_record, save_minutes, save_full_record
            FROM meeting_reports
            WHERE id = ?
            """,
            (report_id,)
        ).fetchone()
    return _row_to_report(row) if row else None


def update_report_outputs(report_id, minutes, swot, actions, formatted_record):
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            """
            UPDATE meeting_reports
            SET minutes = ?, swot_json = ?, actions_json = ?, formatted_record = ?
            WHERE id = ?
            """,
            (
                minutes,
                json.dumps(swot, ensure_ascii=False),
                json.dumps(actions, ensure_ascii=False),
                formatted_record,
                report_id,
            )
        )
        conn.commit()
    return cursor.rowcount > 0


def delete_report(report_id):
    init_db()
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute("DELETE FROM meeting_reports WHERE id = ?", (report_id,))
        conn.commit()
    return cursor.rowcount > 0


def _row_to_report(row):
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "idea": row["idea"],
        "idea_summary": row["idea_summary"],
        "advisors": json.loads(row["advisors_json"]),
        "minutes": row["minutes"],
        "swot": json.loads(row["swot_json"]),
        "actions": json.loads(row["actions_json"]),
        "full_record": row["full_record"],
        "formatted_record": row["formatted_record"],
        "save_minutes": bool(row["save_minutes"]),
        "save_full_record": bool(row["save_full_record"]),
    }
