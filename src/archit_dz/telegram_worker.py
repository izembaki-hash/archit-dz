"""Antigravity Agent Worker CLI for watching Telegram jobs and delivering results."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from .telegram_api import TelegramAPI
from .telegram_db import WORKSPACE_ROOT, TelegramHistoryDB


def cmd_wait(args: argparse.Namespace) -> int:
    """Wait efficiently until a pending Telegram job exists in SQLite, then output JSON."""
    db = TelegramHistoryDB()
    deadline = time.monotonic() + float(args.timeout)
    try:
        while True:
            job = db.claim_next_pending_job()
            if job is not None:
                Path(job["project_dir"]).mkdir(parents=True, exist_ok=True)
                print(json.dumps({"event": "new_job", "job": job}, indent=2, ensure_ascii=False), flush=True)
                return 0
            if time.monotonic() >= deadline:
                print(json.dumps({"event": "timeout_no_jobs"}, ensure_ascii=False), flush=True)
                return 0
            time.sleep(0.5)
    finally:
        db.close()


def cmd_deliver(args: argparse.Namespace) -> int:
    """Send executive summary + PNG plans + DXF/Excel/PDF/HTML back to Telegram user."""
    load_dotenv(WORKSPACE_ROOT / ".env", override=False)
    db = TelegramHistoryDB()
    api = TelegramAPI()
    try:
        job = db.get_job(args.job_id)
        if not job:
            print(f"Job #{args.job_id} introuvable.", file=sys.stderr)
            return 2

        chat_id = int(job["chat_id"])
        user_id = int(job["telegram_user_id"])
        out_dir = Path(args.out_dir)

        summary_file = out_dir / "summary.json"
        summary: dict = {}
        if summary_file.exists():
            summary = json.loads(summary_file.read_text(encoding="utf-8"))

        msg_text = args.message.strip()
        if msg_text:
            api.send_message(chat_id, msg_text)
            db.log_message(user_id=user_id, chat_id=chat_id, direction="out", text=msg_text, job_id=args.job_id)

        plans_dir = out_dir / "plans"
        if plans_dir.exists():
            for png in sorted(plans_dir.glob("*.png")):
                api.send_photo(chat_id, png, caption=png.stem.replace("_", " ").upper())
            for dxf in sorted(plans_dir.glob("*.dxf")):
                api.send_document(chat_id, dxf, caption="Fichier AutoCAD (.dxf)")

        for pattern, caption in (
            ("*.xlsx", "Devis Quantitatif et Estimatif (.xlsx)"),
            ("*.pdf", "Notice Descriptive & Devis (.pdf)"),
            ("studio_viewer.html", "Studio Interactif HTML5 (ouvrir dans navigateur)"),
        ):
            for f in sorted(out_dir.glob(pattern)):
                api.send_document(chat_id, f, caption=caption)

        db.mark_job_completed(args.job_id, summary=summary, reply_text=msg_text)
        print(json.dumps({"delivered": True, "job_id": args.job_id, "chat_id": chat_id}, ensure_ascii=False))
        return 0
    finally:
        api.close()
        db.close()


def cmd_reply(args: argparse.Namespace) -> int:
    """Send a text-only reply (e.g. clarifying question or Q&A) to a Telegram job."""
    load_dotenv(WORKSPACE_ROOT / ".env", override=False)
    db = TelegramHistoryDB()
    api = TelegramAPI()
    try:
        job = db.get_job(args.job_id)
        if not job:
            print(f"Job #{args.job_id} introuvable.", file=sys.stderr)
            return 2
        chat_id = int(job["chat_id"])
        user_id = int(job["telegram_user_id"])
        api.send_message(chat_id, args.message)
        db.log_message(user_id=user_id, chat_id=chat_id, direction="out", text=args.message, job_id=args.job_id)
        if not args.keep_open:
            db.mark_job_completed(args.job_id, summary={}, reply_text=args.message)
        print(json.dumps({"replied": True, "job_id": args.job_id}, ensure_ascii=False))
        return 0
    finally:
        api.close()
        db.close()


def cmd_fail(args: argparse.Namespace) -> int:
    """Mark a job failed and notify the Telegram user gracefully."""
    load_dotenv(WORKSPACE_ROOT / ".env", override=False)
    db = TelegramHistoryDB()
    api = TelegramAPI()
    try:
        job = db.get_job(args.job_id)
        if not job:
            return 2
        chat_id = int(job["chat_id"])
        user_id = int(job["telegram_user_id"])
        notice = f"⚠️ تعذر إكمال الطلب #{args.job_id}: {args.error}"
        api.send_message(chat_id, notice)
        db.log_message(user_id=user_id, chat_id=chat_id, direction="out", text=notice, job_id=args.job_id)
        db.mark_job_failed(args.job_id, args.error)
        return 0
    finally:
        api.close()
        db.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="archit-tg-worker", description="Telegram Worker CLI for Antigravity")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_wait = sub.add_parser("wait", help="Attendre le prochain message Telegram en attente")
    p_wait.add_argument("--timeout", type=int, default=600, help="Durée max d'attente en secondes")
    p_wait.set_defaults(func=cmd_wait)

    p_del = sub.add_parser("deliver", help="Envoyer plans PNG/DXF/Excel/PDF/HTML au client Telegram")
    p_del.add_argument("--job-id", type=int, required=True)
    p_del.add_argument("--out-dir", required=True)
    p_del.add_argument("--message", required=True)
    p_del.set_defaults(func=cmd_deliver)

    p_rep = sub.add_parser("reply", help="Envoyer une réponse texte / question de clarification")
    p_rep.add_argument("--job-id", type=int, required=True)
    p_rep.add_argument("--message", required=True)
    p_rep.add_argument("--keep-open", action="store_true")
    p_rep.set_defaults(func=cmd_reply)

    p_fail = sub.add_parser("fail", help="Signaler l'échec d'une tâche")
    p_fail.add_argument("--job-id", type=int, required=True)
    p_fail.add_argument("--error", required=True)
    p_fail.set_defaults(func=cmd_fail)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
