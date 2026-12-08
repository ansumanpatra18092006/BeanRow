# BeanRow — connected MVP
Animated React/Vite marketing demo plus separate authenticated live workspace (`/?workspace=1`). Demo is illustrative and isolated from database.

## Supabase
Create a project, run `backend/schema.sql` in SQL Editor, enable email/password Auth. Copy project URL and anon/publishable key. Obtain the session pooler connection URI from Connect; replace password (URL encode special characters). Never expose DB credentials in Vite. SQL uses RLS to block direct browser access; API validates Supabase tokens and checks restaurant membership. Backend DB connection is privileged; keep it private.

## Backend
From `backend`, copy `.env.example` to `.env`, fill values, then:
```
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```
API docs: http://localhost:8000/docs. Health: /health.

## Frontend
From project root, copy `.env.example` to `.env`, fill public configuration, then `npm install` and `npm run dev`. Click Sign in, create an account, confirm email if required, sign in and create restaurant. Main outlet and sample menu are seeded. Place an order, advance in Kitchen, confirm cash only after receiving cash. Open two signed-in tabs to see three-second polling updates. Add staff, branches and menu items. Access uses existing Auth user UUIDs (from Supabase dashboard). Sign in again after token expiry; no automatic refresh yet.

## Deploy
Frontend: Vercel Vite preset, set VITE_* environment variables. Backend: Render Python service, root `backend`, build `pip install -r requirements.txt`, start `uvicorn main:app --host 0.0.0.0 --port $PORT`, set backend env vars including exact frontend origin in ALLOWED_ORIGINS. Run schema manually before starting.

## Scope / limitations
Live POS, cash recording, kitchen workflow, tenant-scoped access, basic analytics, tables derived from latest 200 orders, create-only menu/branch/staff management, staff shifts, polling. Prices are whole INR, tax and discounts not implemented. Card/UPI orders remain unpaid; no gateway or webhook. QR public ordering, customer tracking, reservations, loyalty ledger, invoice printing, inventory, subscriptions, WhatsApp, automated token refresh, true websocket push, audit logs and production hardening are not implemented. Loyalty schema is reserved only. No production readiness claim. No live Supabase instance or credentials provided; integration and browser tests remain required.
