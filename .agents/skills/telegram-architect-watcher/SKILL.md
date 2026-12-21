---
name: telegram-architect-watcher
description: >-
  Monitor incoming architectural requests from the Telegram bot (@hamidaARCH_Bot),
  process them through the Algerian Architect pipeline (validate, build, visual QC),
  deliver PNG/DXF/Excel/PDF/HTML back to the Telegram user, and maintain multi-user history.
  Use whenever the user asks to watch, monitor, or reply to Telegram.
---

# Telegram Architect Live Watcher Protocol

Follow these steps whenever monitoring `@hamidaARCH_Bot` in Antigravity:

1. **Ensure the 24/7 Bridge Daemon is Running**:
   - Check running tasks with `manage_task(Action="list")`.
   - If `archit_dz.telegram_bridge` is not running, launch it as a background daemon:
     `e:\archit\.venv\Scripts\python.exe -m archit_dz.telegram_bridge` (`IsDaemon: true`, `WaitMsBeforeAsync: 5000`).
   - This keeps Telegram polling active and serves the **History Dashboard** at `http://127.0.0.1:8765`.

2. **Wait for the Next Pending Job (Zero-CPU Blocking Wait)**:
   - Run `e:\archit\.venv\Scripts\python.exe -m archit_dz.telegram_worker wait --timeout 600` (`WaitMsBeforeAsync: 5000`, `NotificationTimeoutSeconds: 600`), then stop calling tools so Antigravity wakes up automatically as soon as a Telegram message arrives!
   - If the command outputs `{"event": "timeout_no_jobs"}`, immediately re-launch `wait --timeout 600` and stay asleep.

3. **Process `{"event": "new_job", "job": ...}`**:
   - Inspect `job["id"]`, `job["request_text"]`, `job["recent_messages"]`, and `job["project_dir"]`.
   - **If it is a general question or missing critical info (e.g. unclear plot/type)**:
     - If minor details are missing (e.g. soil class or finishing tier), choose sensible Algerian defaults, state them explicitly, and design the full project!
     - If it is a pure Q&A (no blueprint requested), answer concisely via:
       `e:\archit\.venv\Scripts\python.exe -m archit_dz.telegram_worker reply --job-id <ID> --message "..."`
   - **If it is an architectural design / cost request**:
     1. Author `<project_dir>/project.arch.json` following `algerian-architect-design` and `cad-plan-drafting`.
     2. Run `validate` and fix all `[ERROR]` items.
     3. Run `build <project_dir>/project.arch.json --out <project_dir>/output`.
     4. Inspect key PNGs (`plan_rdc.png`, `plan_etage_1.png`, etc.) with `read_file` to verify legibility.
     5. Deliver everything to the Telegram user:
        ```powershell
        e:\archit\.venv\Scripts\python.exe -m archit_dz.telegram_worker deliver --job-id <ID> --out-dir "<project_dir>/output" --message "<Executive summary in Arabic with exact SHOB, CES, COS, RPA 2024, and DZD TTC>"
        ```
   - **If something fails unexpectedly**, notify cleanly with `telegram_worker fail --job-id <ID> --error "..."`.

4. **Immediately Re-Arm the Watcher**:
   - Right after delivering, launch `telegram_worker wait --timeout 600` again and stop calling tools to wait for the next Telegram message!
