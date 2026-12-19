# Free HTTPS Hosting (No Google Cloud Billing Card)

Two zero-billing ways to run **FILM FORCE** on your phone with full HTTPS & PWA **Add to Home Screen** installability.

---

## 2A. Instant Free HTTPS Link (Cloudflare Quick Tunnel — 60 seconds)
Best for testing on your phone from anywhere **while your PC is running**.

1. Install Cloudflare Tunnel:
   ```powershell
   winget install Cloudflare.cloudflared
   ```
   *(Close and reopen PowerShell after install.)*
2. Make sure FILM FORCE is running on `http://127.0.0.1:8000` (with `$env:GEMINI_API_KEY` set if you want live AI mode).
3. In a new PowerShell window, run:
   ```powershell
   cloudflared tunnel --url http://127.0.0.1:8000
   ```
4. Copy the printed **`https://<random>.trycloudflare.com`** URL and open it on your phone (iOS Safari / Android Chrome) → **Add to Home Screen**.

> Note: Quick Tunnel URLs are public until you stop `cloudflared` (Ctrl+C). Use **2B** for a permanent URL.

---

## 2B. 24/7 Free Hosting on Render (Docker + GitHub)
Best for a permanent `https://filmforce-app.onrender.com` URL (free tier sleeps when idle and wakes in ~30–60s).

1. Push `C:\Users\soura\.gemini\antigravity\scratch\filmforce` to a **private GitHub repo** (double-check `.env` and `data/` are ignored by `.gitignore`).
2. Sign in to **[Render](https://render.com)** → **New +** → **Blueprint** → select your GitHub repo.
3. Render automatically reads `render.yaml` and `Dockerfile`, checks `/api/health`, and prompts you for **`GEMINI_API_KEY`** (stored encrypted in Render — never in Git).
4. Click **Apply** and wait for the build to finish.
5. **Smoke test:**
   ```powershell
   curl https://filmforce-app.onrender.com/api/health
   ```
6. Open your Render HTTPS URL on your phone → **Add to Home Screen**.

### Rollback on Render
Open your service in Render → **Events** → select a previous deploy → **Rollback to this deploy**.

### Storage Caveat
On Render's free tier, container disk storage (SQLite at `/app/data/filmforce.db`) resets on redeploys/restarts. For persistent cloud projects later, swap `ProjectStore` to a managed PostgreSQL database (Render Postgres, Neon, or Supabase).
