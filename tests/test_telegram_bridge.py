"""Tests for Telegram history database, admin controls, and worker job lifecycle."""

from pathlib import Path

from archit_dz.telegram_db import TelegramHistoryDB


def test_multi_user_history_and_admin_isolation(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ADMIN_TELEGRAM_IDS", raising=False)
    db = TelegramHistoryDB(tmp_path / "hist.db")
    try:
        db.upsert_user(101, username="karim", first_name="Karim")
        db.upsert_user(202, username="amine", first_name="Amine")

        assert not db.is_admin(101)
        db.set_admin(101, True)
        assert db.is_admin(101)
        assert not db.is_admin(202)

        j1 = db.create_job(101, 101, "Villa R+1 Alger 12x16")
        j2 = db.create_job(202, 202, "Immeuble R+3 Setif 15x20")
        db.log_message(101, 101, "in", j1["request_text"], job_id=j1["id"])
        db.log_message(202, 202, "in", j2["request_text"], job_id=j2["id"])

        # Admin sees all jobs; user 202 filtered sees only theirs
        all_jobs = db.list_jobs()
        assert len(all_jobs) == 2
        u2_jobs = db.list_jobs(user_id=202)
        assert len(u2_jobs) == 1
        assert u2_jobs[0]["telegram_user_id"] == 202

        # Queue claims oldest pending job first
        claimed = db.claim_next_pending_job()
        assert claimed is not None
        assert claimed["id"] == j1["id"]
        assert claimed["status"] == "processing"

        db.mark_job_completed(j1["id"], summary={"total_ttc_dzd": 16343389.61}, reply_text="Done")
        fetched = db.get_job(j1["id"])
        assert fetched["status"] == "completed"
        assert fetched["summary"]["total_ttc_dzd"] == 16343389.61

        # Next claim picks j2
        claimed2 = db.claim_next_pending_job()
        assert claimed2 is not None
        assert claimed2["id"] == j2["id"]
    finally:
        db.close()
