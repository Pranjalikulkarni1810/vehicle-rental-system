# Decisions log

One line per decision that the specification left open, or where we chose a specific way to do something.

## Phase 0 – setup
- Host ports are **3307** (MySQL) and **27018** (MongoDB) instead of the defaults, so the containers never clash with a MySQL/MongoDB already installed on a student laptop. Change them in `.env` if needed.
- The MySQL server runs with `--default-time-zone=+00:00`, so `NOW()` and `CURDATE()` are UTC. This keeps the rule "store everything in UTC" true inside stored procedures and triggers too.
- `--log-bin-trust-function-creators=1` lets a non-root user create stored functions (MySQL needs this when binary logging is on).
- MySQL buffer pool 256 MB and Mongo cache 0.25 GB to stay comfortable on an 8 GB laptop.
- The Python virtual environment lives in `backend/.venv`. Scripts find `bin/python` (Unix) or `Scripts/python.exe` (Windows) automatically.
- `make` is not installed on Windows by default, so every Makefile target has a PowerShell script equivalent; the README shows both.
- Added `pydantic-settings` (reads `.env` into a typed settings object; it is the official Pydantic v2 split-out of `BaseSettings`), `email-validator` (needed by Pydantic's `EmailStr`), `cryptography` (PyMySQL needs it for MySQL 8's default `caching_sha2_password` login) and `tzdata` (Windows has no system time-zone database for `Asia/Kolkata`).
- `bcrypt` is pinned to 4.0.1 because newer versions break `passlib`'s version check.
