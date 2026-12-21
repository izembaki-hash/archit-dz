"""24/7 Telegram Long-Polling Bridge + Local Web History Dashboard (BEA-DZ)."""

from __future__ import annotations

import json
import mimetypes
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from dotenv import load_dotenv

from .telegram_api import TelegramAPI
from .telegram_db import WORKSPACE_ROOT, TelegramHistoryDB

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>سجل أعمال المهندس المعماري الجزائري — Telegram History</title>
<style>
  :root { --bg: #0f172a; --card: #ffffff; --ink: #0f172a; --muted: #64748b; --accent: #1d4ed8; --ok: #15803d; --warn: #b45309; --err: #b91c1c; }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: 'Segoe UI', Tahoma, sans-serif; background: #f1f5f9; color: var(--ink); }
  header { background: var(--bg); color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }
  header h1 { margin: 0; font-size: 1.15rem; }
  header .sub { font-size: 0.82rem; color: #94a3b8; }
  .wrap { max-width: 1440px; margin: 18px auto; padding: 0 18px; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 16px; }
  .kpi { background: var(--card); border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px 16px; }
  .kpi .lbl { font-size: 0.78rem; color: var(--muted); }
  .kpi .val { font-size: 1.4rem; font-weight: 700; margin-top: 4px; color: var(--accent); }
  .filters { background: var(--card); border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px; display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 16px; }
  .filters input, .filters select { padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 0.85rem; }
  .grid { display: grid; grid-template-columns: 1.15fr 1fr; gap: 16px; align-items: start; }
  @media (max-width: 1000px) { .grid { grid-template-columns: 1fr; } }
  .card { background: var(--card); border: 1px solid #e2e8f0; border-radius: 10px; overflow: hidden; }
  table { width: 100%; border-collapse: collapse; font-size: 0.84rem; }
  th, td { padding: 10px 12px; text-align: right; border-bottom: 1px solid #f1f5f9; }
  th { background: #f8fafc; color: #334155; font-weight: 700; }
  tr.job-row { cursor: pointer; }
  tr.job-row:hover { background: #eff6ff; }
  tr.job-row.active { background: #dbeafe; }
  .pill { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 700; }
  .pill.completed { background: #dcfce7; color: var(--ok); }
  .pill.pending { background: #fef3c7; color: var(--warn); }
  .pill.processing { background: #dbeafe; color: var(--accent); }
  .pill.failed { background: #fee2e2; color: var(--err); }
  .detail { padding: 16px; }
  .detail h2 { margin-top: 0; font-size: 1.05rem; color: #1e3a8a; }
  .msg { padding: 8px 10px; border-radius: 8px; margin-bottom: 8px; font-size: 0.84rem; white-space: pre-wrap; }
  .msg.in { background: #f1f5f9; border-right: 3px solid #64748b; }
  .msg.out { background: #eff6ff; border-right: 3px solid #1d4ed8; }
  .gallery { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; margin-top: 10px; }
  .gallery a { display: block; border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden; text-decoration: none; color: inherit; background: #fff; }
  .gallery img { width: 100%; height: 150px; object-fit: contain; background: #fff; }
  .gallery .cap { padding: 5px 8px; font-size: 0.75rem; background: #f8fafc; text-align: center; }
  .btn-row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
  .btn { display: inline-block; padding: 7px 12px; border-radius: 6px; background: var(--accent); color: #fff; text-decoration: none; font-size: 0.82rem; font-weight: 600; }
  .btn.sec { background: #334155; }
</style>
</head>
<body>
<header>
  <div>
    <h1>سجل أعمال المكتب المعماري الجزائري (Telegram Archive)</h1>
    <div class="sub">متابعة جميع الطلبات والمخططات والتكاليف لجميع المستخدمين</div>
  </div>
  <div id="botBadge" class="sub">جاري الاتصال...</div>
</header>
<div class="wrap">
  <div class="kpis">
    <div class="kpi"><div class="lbl">إجمالي الطلبات</div><div class="val" id="kTotal">0</div></div>
    <div class="kpi"><div class="lbl">مشاريع منجزة</div><div class="val" id="kDone" style="color:#15803d">0</div></div>
    <div class="kpi"><div class="lbl">قيد المعالجة / الانتظار</div><div class="val" id="kPend" style="color:#b45309">0</div></div>
    <div class="kpi"><div class="lbl">عدد المستخدمين</div><div class="val" id="kUsers">0</div></div>
  </div>
  <div class="filters">
    <input id="qInput" type="text" placeholder="بحث في الطلبات أو اسم المستخدم..." style="min-width:240px;" />
    <select id="userSelect"><option value="">كل المستخدمين</option></select>
    <select id="statusSelect">
      <option value="">كل الحالات</option>
      <option value="pending">قيد الانتظار</option>
      <option value="processing">جاري العمل</option>
      <option value="completed">منجز</option>
      <option value="failed">فشل</option>
    </select>
    <label style="font-size:0.82rem;"><input type="checkbox" id="autoRefresh" checked /> تحديث تلقائي (5 ثوانٍ)</label>
  </div>
  <div class="grid">
    <div class="card">
      <table>
        <thead><tr><th>#</th><th>المستخدم</th><th>الطلب</th><th>الحالة</th><th>التكلفة (TTC)</th><th>التاريخ</th></tr></thead>
        <tbody id="jobsBody"></tbody>
      </table>
    </div>
    <div class="card detail" id="detailBox">
      <h2>اختر مشروعاً من القائمة لعرض التفاصيل والمخططات</h2>
    </div>
  </div>
</div>
<script>
let activeJobId = null;
function fmtDzd(v) { return v ? new Intl.NumberFormat('fr-DZ', {maximumFractionDigits:0}).format(v) + ' دج' : '-'; }
function userLabel(j) {
  const u = j.username ? '@' + j.username : '';
  const n = [j.first_name || '', j.last_name || ''].join(' ').trim();
  return (n || u || ('User #' + j.telegram_user_id)) + (u && n ? ` (${u})` : '');
}
async function loadData() {
  const q = encodeURIComponent(document.getElementById('qInput').value.trim());
  const uid = document.getElementById('userSelect').value;
  const st = document.getElementById('statusSelect').value;
  const res = await fetch(`/api/jobs?q=${q}&user_id=${uid}&status=${st}`);
  const data = await res.json();
  document.getElementById('kTotal').textContent = data.stats.total;
  document.getElementById('kDone').textContent = data.stats.completed;
  document.getElementById('kPend').textContent = data.stats.pending;
  document.getElementById('kUsers').textContent = data.users.length;
  document.getElementById('botBadge').textContent = data.bot_username ? `Bot: @${data.bot_username}` : '';

  const usel = document.getElementById('userSelect');
  const prevU = usel.value;
  usel.innerHTML = '<option value="">كل المستخدمين</option>' + data.users.map(u => {
    const lbl = u.username ? `@${u.username} (${u.first_name || ''})` : `${u.first_name || 'User'} #${u.telegram_user_id}`;
    return `<option value="${u.telegram_user_id}">${lbl} [${u.total_jobs}]</option>`;
  }).join('');
  usel.value = prevU;

  const tbody = document.getElementById('jobsBody');
  tbody.innerHTML = '';
  data.jobs.forEach(j => {
    const tr = document.createElement('tr');
    tr.className = 'job-row' + (j.id === activeJobId ? ' active' : '');
    const ttc = j.summary && j.summary.total_ttc_dzd ? fmtDzd(j.summary.total_ttc_dzd) : '-';
    tr.innerHTML = `<td>#${j.id}</td><td>${userLabel(j)}</td><td>${(j.request_text||'').slice(0,55)}</td><td><span class="pill ${j.status}">${j.status}</span></td><td>${ttc}</td><td style="font-size:0.75rem;color:#64748b">${j.created_at}</td>`;
    tr.onclick = () => selectJob(j.id);
    tbody.appendChild(tr);
  });
}
async function selectJob(id) {
  activeJobId = id;
  const res = await fetch(`/api/jobs/${id}`);
  const j = await res.json();
  const box = document.getElementById('detailBox');
  const s = j.summary || {};
  const files = j.files || [];
  const imgs = files.filter(f => f.endsWith('.png'));
  const docs = files.filter(f => f.endsWith('.dxf') || f.endsWith('.xlsx') || f.endsWith('.pdf') || f.endsWith('.html'));
  box.innerHTML = `
    <h2>مشروع #${j.id} — ${userLabel(j)}</h2>
    <div style="font-size:0.84rem;margin-bottom:10px;color:#334155;">
      <b>الولاية:</b> ${s.wilaya || '-'} | <b>SHOB:</b> ${s.shob_m2 || '-'} m² | <b>CES/COS:</b> ${s.ces || '-'} / ${s.cos || '-'} | <b>TTC:</b> ${fmtDzd(s.total_ttc_dzd)}
    </div>
    <div class="btn-row">
      ${docs.map(f => `<a class="btn ${f.endsWith('.html') ? '' : 'sec'}" href="/files/${j.id}/${encodeURIComponent(f)}" target="_blank">${f.split('/').pop()}</a>`).join('')}
    </div>
    <h3 style="font-size:0.9rem;margin-top:14px;">المحادثة والردود</h3>
    ${(j.messages || []).map(m => `<div class="msg ${m.direction}">${m.direction === 'in' ? '👤 المستخدم:' : '🏛️ المهندس:'}\n${m.text}</div>`).join('')}
    ${imgs.length ? `<h3 style="font-size:0.9rem;margin-top:14px;">المخططات المولدة</h3><div class="gallery">${imgs.map(f => `<a href="/files/${j.id}/${encodeURIComponent(f)}" target="_blank"><img src="/files/${j.id}/${encodeURIComponent(f)}" /><div class="cap">${f.split('/').pop()}</div></a>`).join('')}</div>` : ''}
  `;
}
['qInput','userSelect','statusSelect'].forEach(id => document.getElementById(id).addEventListener('input', loadData));
setInterval(() => { if (document.getElementById('autoRefresh').checked) loadData(); }, 5000);
loadData();
</script>
</body>
</html>
"""


def _collect_job_files(job: dict[str, Any]) -> list[str]:
    pdir = job.get("project_dir") or ""
    if not pdir:
        return []
    out_dir = Path(pdir) / "output"
    if not out_dir.exists():
        return []
    files: list[str] = []
    for p in sorted(out_dir.rglob("*")):
        if p.is_file():
            files.append(p.relative_to(out_dir).as_posix())
    return files


def _send_job_deliverables(api: TelegramAPI, chat_id: int, job: dict[str, Any]) -> None:
    pdir = Path(job.get("project_dir") or "")
    out_dir = pdir / "output"
    if not out_dir.exists():
        api.send_message(chat_id, f"المشروع #{job['id']} لا يحتوي على ملفات مخرجة بعد.")
        return

    summary = job.get("summary") or {}
    if job.get("reply_text"):
        api.send_message(chat_id, job["reply_text"])
    elif summary:
        api.send_message(
            chat_id,
            f"📁 ملخص المشروع #{job['id']} ({summary.get('wilaya', '')}):\n"
            f"SHOB: {summary.get('shob_m2', '-')} m² | CES: {summary.get('ces', '-')} | COS: {summary.get('cos', '-')}\n"
            f"التكلفة التقديرية TTC: {summary.get('total_ttc_dzd', 0):,.2f} دج",
        )

    plans_dir = out_dir / "plans"
    if plans_dir.exists():
        for png in sorted(plans_dir.glob("*.png")):
            api.send_photo(chat_id, png, caption=png.stem.replace("_", " ").upper())
        for dxf in sorted(plans_dir.glob("*.dxf")):
            api.send_document(chat_id, dxf, caption="AutoCAD DXF")

    for pattern, label in (("*.xlsx", "Devis DQE Excel"), ("*.pdf", "Notice & Devis PDF"), ("studio_viewer.html", "Studio Interactif HTML")):
        for doc in sorted(out_dir.glob(pattern)):
            api.send_document(chat_id, doc, caption=label)


def _handle_incoming_message(db: TelegramHistoryDB, api: TelegramAPI, msg: dict[str, Any]) -> None:
    user_obj = msg.get("from") or {}
    user_id = int(user_obj.get("id", 0))
    chat_id = int((msg.get("chat") or {}).get("id", user_id))
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if not user_id or not text:
        return

    db.upsert_user(
        user_id=user_id,
        username=user_obj.get("username") or "",
        first_name=user_obj.get("first_name") or "",
        last_name=user_obj.get("last_name") or "",
    )

    if text.startswith("/start") or text.startswith("/help"):
        welcome = (
            "🏛️ *مرحباً بك في مكتب الدراسات المعمارية الجزائري (BEA-DZ)*\n\n"
            "أرسل لي تفاصيل مشروعك لأقوم بتصميمه وتدقيقه (COS/CES, RPA 2024, DTR) وحساب التكلفة بالدينار الجزائري:\n"
            "• أبعاد قطعة الأرض (مثلاً: 12م × 16م) وعدد الواجهات\n"
            "• الولاية والبلدية\n"
            "• عدد الطوابق (R+1, R+2...) والبرنامج المطلوب (غرف، مرآب، حوش، محلات...)\n"
            "• مستوى التشطيب (اقتصادي / قياسي / رفيع)\n\n"
            "الأوامر المتاحة:\n"
            "• `/myjobs` — عرض مشاريعك السابقة\n"
            "• `/view <رقم>` — إعادة تحميل مخططات وملفات مشروع\n"
            "• `/history` — سجل جميع المستخدمين (للمدير فقط)\n"
            "• `/id` — معرفة معرّف حسابك"
        )
        api.send_message(chat_id, welcome, parse_mode="Markdown")
        return

    if text.startswith("/id"):
        is_adm = db.is_admin(user_id)
        api.send_message(chat_id, f"🆔 معرّف حسابك هو: {user_id}\nصلاحية المدير (Admin): {'نعم ✅' if is_adm else 'لا'}")
        return

    if text.startswith("/claim_admin"):
        parts = text.split(maxsplit=1)
        pin_expected = os.getenv("ADMIN_SETUP_PIN", "").strip()
        if len(parts) == 2 and pin_expected and parts[1].strip() == pin_expected:
            db.set_admin(user_id, True)
            api.send_message(chat_id, "✅ تم تفعيل صلاحية المدير (Admin) لحسابك. يمكنك الآن استخدام /history لرؤية أعمال كل المستخدمين.")
        else:
            api.send_message(chat_id, "❌ رمز التفعيل غير صحيح.")
        return

    if text.startswith("/myjobs"):
        jobs = db.list_jobs(limit=10, user_id=user_id)
        if not jobs:
            api.send_message(chat_id, "لا توجد لديك مشاريع مسجلة بعد. أرسل طلبك الأول الآن!")
            return
        lines = ["📂 *مشاريعك الأخيرة:*"]
        for j in jobs:
            ttc = j["summary"].get("total_ttc_dzd")
            ttc_str = f" | {ttc:,.0f} دج" if ttc else ""
            lines.append(f"• *#{j['id']}* [{j['status']}]{ttc_str}\n  {j['request_text'][:70]}")
        lines.append("\nاستخدم `/view <رقم>` لإعادة إرسال الملفات.")
        api.send_message(chat_id, "\n".join(lines), parse_mode="Markdown")
        return

    if text.startswith("/history"):
        if not db.is_admin(user_id):
            api.send_message(chat_id, "⛔ هذا الأمر مخصص للمدير (Admin) فقط. استخدم /myjobs لعرض مشاريعك.")
            return
        jobs = db.list_jobs(limit=15)
        if not jobs:
            api.send_message(chat_id, "السجل فارغ حالياً.")
            return
        lines = ["🗂️ *سجل جميع الأعمال (كل المستخدمين):*"]
        for j in jobs:
            uname = f"@{j['username']}" if j.get("username") else (j.get("first_name") or str(j["telegram_user_id"]))
            ttc = j["summary"].get("total_ttc_dzd")
            ttc_str = f" | {ttc:,.0f} دج" if ttc else ""
            lines.append(f"• *#{j['id']}* ({uname}) [{j['status']}]{ttc_str}\n  {j['request_text'][:60]}")
        lines.append("\nاستخدم `/view <رقم>` لتحميل ملفات أي مشروع.")
        api.send_message(chat_id, "\n".join(lines), parse_mode="Markdown")
        return

    if text.startswith("/view"):
        parts = text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip().isdigit():
            api.send_message(chat_id, "الاستخدام الصحيح: /view <رقم المشروع>")
            return
        job_id = int(parts[1].strip())
        job = db.get_job(job_id)
        if not job:
            api.send_message(chat_id, f"المشروع #{job_id} غير موجود.")
            return
        if job["telegram_user_id"] != user_id and not db.is_admin(user_id):
            api.send_message(chat_id, "⛔ لا تملك صلاحية الوصول لمشروع مستخدم آخر.")
            return
        _send_job_deliverables(api, chat_id, job)
        return

    # Regular architectural request -> queue job + ack immediately
    job = db.create_job(user_id=user_id, chat_id=chat_id, request_text=text)
    db.log_message(user_id=user_id, chat_id=chat_id, direction="in", text=text, job_id=job["id"])
    api.send_chat_action(chat_id, "typing")
    api.send_message(
        chat_id,
        f"📐 تم استلام طلبك رقم *#{job['id']}* بنجاح!\n"
        "المهندس المعماري الجزائري يراجع المواصفات الآن وسيقوم بإعداد المخططات وحساب التكلفة وإرسال الملفات فور الانتهاء.",
        parse_mode="Markdown",
    )


def make_dashboard_handler(db: TelegramHistoryDB, bot_username: str):
    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, obj: Any, status: int = 200) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                body = DASHBOARD_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/jobs":
                qs = parse_qs(parsed.query)
                q = (qs.get("q") or [""])[0].strip() or None
                uid_str = (qs.get("user_id") or [""])[0].strip()
                uid = int(uid_str) if uid_str.isdigit() else None
                st = (qs.get("status") or [""])[0].strip() or None
                jobs = db.list_jobs(limit=100, user_id=uid, status=st, search=q)
                all_jobs = db.list_jobs(limit=1000)
                stats = {
                    "total": len(all_jobs),
                    "completed": sum(1 for j in all_jobs if j["status"] == "completed"),
                    "pending": sum(1 for j in all_jobs if j["status"] in ("pending", "processing")),
                }
                self._send_json({"bot_username": bot_username, "stats": stats, "users": db.list_users(), "jobs": jobs})
                return

            if path.startswith("/api/jobs/"):
                id_part = path[len("/api/jobs/"):].strip("/")
                if not id_part.isdigit():
                    self._send_json({"error": "invalid job id"}, status=400)
                    return
                job = db.get_job(int(id_part))
                if not job:
                    self._send_json({"error": "not found"}, status=404)
                    return
                job["files"] = _collect_job_files(job)
                self._send_json(job)
                return

            if path.startswith("/files/"):
                rest = path[len("/files/"):]
                parts = rest.split("/", 1)
                if len(parts) != 2 or not parts[0].isdigit():
                    self.send_error(400)
                    return
                job = db.get_job(int(parts[0]))
                if not job or not job.get("project_dir"):
                    self.send_error(404)
                    return
                out_root = (Path(job["project_dir"]) / "output").resolve()
                target = (out_root / unquote(parts[1])).resolve()
                if not str(target).startswith(str(out_root)) or not target.is_file():
                    self.send_error(404)
                    return
                ctype, _ = mimetypes.guess_type(str(target))
                data = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            self.send_error(404)

    return DashboardHandler


def run_bridge() -> None:
    load_dotenv(WORKSPACE_ROOT / ".env", override=False)
    db = TelegramHistoryDB()
    api = TelegramAPI()
    me = api.get_me()
    bot_username = me.get("username", "hamidaARCH_Bot")

    host = os.getenv("TELEGRAM_DASHBOARD_HOST", "127.0.0.1")
    port = int(os.getenv("TELEGRAM_DASHBOARD_PORT", "8765"))
    httpd = ThreadingHTTPServer((host, port), make_dashboard_handler(db, bot_username))

    stop_event = threading.Event()

    def _shutdown(*_args):
        stop_event.set()
        httpd.shutdown()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    web_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    web_thread.start()
    print(f"[BRIDGE READY] Bot: @{bot_username} | Dashboard: http://{host}:{port}", flush=True)

    offset_str = db.get_kv("telegram_update_offset")
    offset = int(offset_str) if offset_str and offset_str.isdigit() else None

    try:
        while not stop_event.is_set():
            try:
                updates = api.get_updates(offset=offset, timeout=25)
                for upd in updates:
                    upd_id = int(upd["update_id"])
                    offset = upd_id + 1
                    db.set_kv("telegram_update_offset", str(offset))
                    if "message" in upd:
                        _handle_incoming_message(db, api, upd["message"])
            except Exception as exc:
                print(f"[BRIDGE WARN] Poll error: {exc}", file=sys.stderr, flush=True)
                time.sleep(3.0)
    finally:
        api.close()
        db.close()


if __name__ == "__main__":
    run_bridge()
