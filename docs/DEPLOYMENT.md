# Deployment

## Single machine (recommended: what the originals were built for)

1. Install as in [SETUP.md](SETUP.md) and build the UI (`npm run build`).
2. Keep `UTP_HOST=127.0.0.1`. The platform holds broker credentials and must not be exposed directly.
3. Run it as a service. Either:
   - use a Windows Scheduled Task "At log on" running `uv run python -m app` in `backend\`, or
   - use NSSM to wrap the same command as a Windows service. The service must run as the same Windows user who stored credentials, because the keyring is per user.
4. Back up `data/utp.db` and `data/` regularly. The SQLite file can be copied while running (WAL): use `sqlite3 utp.db ".backup backup.db"`.

## Behind a reverse proxy (LAN / multiple users)

- Terminate TLS at the proxy (Caddy, nginx or IIS) and forward `/` to `127.0.0.1:8800`.
- Enable WebSocket upgrade for `/ws`.
- Set `UTP_ENV=production`. With it the platform refuses to start with a `UTP_JWT_SECRET` under 32 characters or the memory secrets backend. Leaving `UTP_JWT_SECRET` empty uses a generated secret kept in the keyring. See [SECURITY.md](SECURITY.md).
- Create individual accounts with the least role needed (viewer, trader or admin).

## Docker (`deploy/`)

```bash
UTP_JWT_SECRET=$(openssl rand -hex 32) UTP_SECRETS_KEY=$(openssl rand -hex 32) docker compose -f deploy/docker-compose.yml up -d --build
```

- The image builds the UI, installs the backend with `uv sync --frozen`, and serves on port 8800 (published on 127.0.0.1 only). Data lives in the `utp-data` volume.
- Containers have no OS keyring, so the compose file uses the encrypted file backend (`UTP_SECRETS_BACKEND=file`) with the key from `UTP_SECRETS_KEY`. Keep that key outside the volume (e.g. a `.env` next to the compose file with restricted permissions); without it the stored credentials cannot be decrypted.
- `.dockerignore` (project root) keeps host environments (`.venv`, `node_modules`), `data/`, `.env` and docs out of the image. Without it the Windows `.venv` and `node_modules` would replace the Linux ones.
- Status (Phase 8): every build step passes on this PC, but **the image was not run**. Docker Desktop's virtual machine here restarted each time it saved the image. Try it on a machine where Docker Desktop is stable.
- The image does not contain the PyneCore runtime or the original projects. Mount them and set `UTP_PYNECORE_DIR`, `UTP_PYNE_PYTHON`, `UTP_MARKETLAB_DIR` and `UTP_FLOW_SNAPSHOT_FILE` to use those features; without them the pages say what is missing.

## Upgrades

Migrations run automatically on start. To upgrade, stop the app, pull or copy the new code, run `uv sync`, rebuild the UI, then start the app again.
