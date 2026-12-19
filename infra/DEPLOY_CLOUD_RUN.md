# Deploying FILM FORCE to Google Cloud Run (HTTPS for Mobile PWA)

> Do **not** deploy until you explicitly approve billing/IAM changes in your Google Cloud project.

## 1. Prerequisites
- Google Cloud project with billing enabled & `gcloud` CLI authenticated.
- Enable APIs:
  ```bash
  gcloud services enable run.googleapis.com cloudbuild.googleapis.com secretmanager.googleapis.com
  ```

## 2. Store Your Gemini Key in Secret Manager (Never in Code)
```bash
echo -n "YOUR_GEMINI_API_KEY" | gcloud secrets create GEMINI_API_KEY --data-file=-
```

## 3. Build & Deploy
```bash
gcloud builds submit --config infra/cloudbuild.yaml .
```
Cloud Run gives you an **HTTPS URL** (e.g. `https://filmforce-xxxx.a.run.app`).
Open that URL on **iOS Safari** or **Android Chrome** and tap **Add to Home Screen** — HTTPS unlocks full native-feeling PWA install & offline caching from anywhere.

## 4. Smoke Test
```bash
curl -fsS https://<your-cloud-run-url>/api/health
```

## 5. Rollback
```bash
gcloud run revisions list --service=filmforce --region=asia-southeast1
gcloud run services update-traffic filmforce --region=asia-southeast1 --to-revisions=<PREV_REV>=100
```

## Note on Storage
SQLite (`data/filmforce.db`) inside a single container is ephemeral across restarts/revisions. Before storing real multi-user production data in the cloud, switch `ProjectStore` to **Cloud SQL (PostgreSQL + pgvector)** and mount artifacts in **Google Cloud Storage**.
