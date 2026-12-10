# Course Outline & Library Reserve Portal - Deployment Guide

## 1. Quick Start

```bash
cp .env.example .env
cp docker-compose.template.yml compose.yaml
docker compose up -d --build
curl http://127.0.0.1:5000/health
```

## 2. First-Time Setup (/setup)

Open https://<your-domain>/setup to create the initial Superadmin account and configure Institution Name, Catalog Mode (koha_opac / local_csv / no_opac), and UI Languages.
This wizard locks automatically once the first user account exists.

## 3. Daily SQLite Backup

```bash
python3 scripts/backup_db.py --keep 14
```

## 4. Upgrading

```bash
python3 scripts/backup_db.py
git pull
docker compose up -d --build
```
