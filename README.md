# LabSpace

Temporary room storage for moving lab work between computers without signing into email. Create a room, save its generated code, and reopen it on another device with an optional password.

## Features

- Unique random 12-character room codes; no account required.
- Optional hashed room passwords; browser sessions end on browser close or **Lock room**.
- TXT, JPG, JPEG, PNG, and PDF uploads, with server-side validation.
- Paste code or notes without losing indentation, then download them as UTF-8 TXT files.
- Image previews, file search and filters, individual downloads, and ZIP export.
- 20 MiB per file, 100 MiB per room, up to 100 files and 100 notes.
- Six calendar months from room creation. All later uploads share that expiry.
- File access checks the unlocked room and expiry; uploaded media is never served publicly.
- POST and CSRF protection for all writes and deletions.

Anyone who can enter a room can read, upload, and delete its contents. Save your code and password: there is no email recovery.

## Run locally

Requires Python 3.13+.

```powershell
py -3.13 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py runserver
```

Open http://127.0.0.1:8000. SQLite and uploads stay in the project directory by default and are ignored by Git. `runserver` is for local development and does not run hourly cleanup; run the cleanup command below when needed.

## Verify

```powershell
.\venv\Scripts\python.exe manage.py check
.\venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\venv\Scripts\python.exe manage.py collectstatic --noinput
.\venv\Scripts\python.exe manage.py test core
```

The tests cover separate browser sessions, optional passwords, private downloads, image/PDF/TXT uploads, validation, storage limits, TXT/ZIP downloads, expiry on every room endpoint, physical cleanup and retry behavior, CSRF, and POST-only deletion.

## Expiry and deletion

Room access ends immediately at `expires_at`. The date is six calendar months from creation, preserving the UTC time and clamping to the last valid day of the target month. Uploading does not extend it.

```powershell
.\venv\Scripts\python.exe manage.py cleanup_expired_rooms --dry-run
.\venv\Scripts\python.exe manage.py cleanup_expired_rooms
```

Cleanup deletes files from storage, then room and note records. If storage fails, the room record remains so a later run can retry. The command is safe to rerun. Local files are deleted with the storage API; this does not mean forensic disk erasure. Hosting provider backups and disk snapshots can retain earlier copies under their own retention policies.

The production `serve_storage` command runs cleanup on startup and hourly alongside Gunicorn, including when the site has no visitors. Expired content may remain on the live disk until that next successful run. If the service is stopped, cleanup resumes at startup.

## Hosting

GitHub Pages serves the public project page in [docs/](docs/). **GitHub Pages cannot run Django or store room uploads.** The full app needs a running Python server and persistent storage.

The included [Render blueprint](render.yaml) defines one web service with a persistent disk. It uses a paid service tier because an ephemeral filesystem would lose SQLite and uploaded files on restart. Creating that service may incur charges; no server is provisioned by pushing this repository.

1. Open [Deploy on Render](https://render.com/deploy?repo=https://github.com/njansanjay/labspace) and connect this repository.
2. Review the service tier and disk before creating the service. The blueprint stores both SQLite and uploads under `/var/data`.
3. Render generates `SECRET_KEY`; `DEBUG=False` enables secure cookies and HTTPS. The Render hostname is accepted automatically.
4. The build installs dependencies and collects static files. The startup command migrates the mounted database, then runs Gunicorn with the hourly cleanup supervisor.
5. Once deployed, set `window.LABSPACE_APP_URL` in [docs/config.js](docs/config.js) to the actual HTTPS app URL and push it. The Pages button then opens the storage app.

Use a single service instance with this local-disk setup. Basic create/join throttling is per process and client address, and resets on restart; configure proxy-aware rate limits at the hosting edge for wider public use. The initial 1 GB disk is a starting allocation, not unlimited total storage: monitor disk usage and increase capacity before admitting many rooms. Do not expose the media directory through a separate web server or CDN.

For another Linux host, set a strong `SECRET_KEY`, `DEBUG=False`, `ALLOWED_HOSTS`, and `DATA_DIR` to an existing persistent directory. Run `collectstatic` during build, then `migrate` and `serve_storage` at startup. Terminate TLS at a trusted proxy and configure Django's proxy settings for that host. PostgreSQL via `DATABASE_URL` is optional and requires installing a compatible PostgreSQL driver separately.

## GitHub Pages

Set repository **Settings → Pages → Deploy from a branch → main → /docs**. The site appears at https://njansanjay.github.io/labspace/ after GitHub finishes its build. It remains a project page until a real app URL is configured; it does not simulate room storage in the browser.

## Configuration

See [.env.example](.env.example). Never commit secrets, SQLite data, or user uploads. The web server must have read/write access to `DATA_DIR` and enough temporary disk space for ZIP downloads.
