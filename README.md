# LabSpace

Temporary room storage for moving lab work between computers without signing into email. Create a room, save its generated code, and reopen it on another device with an optional password.

## Features

- Unique random 12-character room codes and optional room names (for example, S3 Java Lab); no account required.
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

The production `serve_storage` command runs cleanup on startup and hourly while the server is running. Render Free can sleep when idle, so enable the daily cleanup workflow described below. Access ends at expiry even if physical deletion must wait for the next successful cleanup. If Supabase itself is paused, resume the project before cleanup can run.

## Hosting

LabSpace supports **Supabase Free for PostgreSQL and private file storage**, plus **Render Free for the Django server**. No paid disk is requested by the included [Render blueprint](render.yaml). GitHub Pages hosts the project page; it cannot execute Django or store room uploads.

Free-tier limits apply: Supabase currently includes 1 GB of file storage across the project, a 500 MB database, and transfer allowances. The 100 MB room limit does not mean unlimited rooms. Supabase may pause a project after a week of low activity; Render Free may sleep after 15 idle minutes and take about a minute to wake. These services do not guarantee six months of uninterrupted availability on free plans. See [Supabase pricing](https://supabase.com/pricing), [project pausing](https://supabase.com/docs/guides/platform/free-project-pausing), and [Render Free limits](https://render.com/docs/free).

### 1. Create Supabase storage

1. Create a project on the **Free** plan at [Supabase](https://supabase.com/dashboard). Keep its database password in your password manager.
2. Under **Storage**, create a bucket named `labspace`. Leave **Public bucket OFF**. Optionally set the bucket file-size limit to 20 MB.
3. Open **Storage > S3** and generate server-side S3 credentials. Copy the endpoint, region, Access Key ID, and Secret Access Key. These are not the publishable/anon key or the service-role API key. Follow [Supabase's S3 guide](https://supabase.com/docs/guides/storage/s3/authentication).
4. Open **Connect > Session pooler** and copy its PostgreSQL connection string on port 5432. Replace the password placeholder with your database password, URL-encoding reserved characters. Copy the actual pooler host shown; do not guess it from the region. Session pooling supports IPv4 on the Free plan. See [connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres).

### 2. Deploy the app on Render Free

Open [Deploy on Render](https://render.com/deploy?repo=https://github.com/njansanjay/labspace), connect your repository, and confirm **Free** is selected. Fill the environment values requested by the blueprint:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | The complete Session pooler connection string, including the encoded password |
| `SUPABASE_S3_ENDPOINT` | The complete HTTPS S3 endpoint ending in `/storage/v1/s3` |
| `SUPABASE_S3_REGION` | Region copied from Supabase's S3 settings |
| `SUPABASE_S3_ACCESS_KEY_ID` | Generated S3 Access Key ID |
| `SUPABASE_S3_SECRET_ACCESS_KEY` | Generated S3 Secret Access Key |

The blueprint sets `USE_SUPABASE=True`, `SUPABASE_STORAGE_BUCKET=labspace`, and `DEBUG=False`, and generates `SECRET_KEY` and `CLEANUP_TOKEN`. Keep keys, tokens, and the database URL in server environment settings, never in GitHub Pages, browser code, Git, or chat.

Startup runs `prepare_supabase`, then `migrate`, then `serve_storage`. Django tables are created in a **private `labspace` PostgreSQL schema** with public/anonymous schema access revoked. Keep this schema out of Supabase's exposed Data API schemas. Uploaded objects are read and deleted through the signed S3 connection; all browser requests still pass through the room authorization checks. Do not make the bucket public or add public storage read policies.

When Render reports **Live**, open its HTTPS URL, create a room, upload a small TXT file, and join the room from another device. Local development data is not automatically transferred to Supabase. Download anything you want to keep from local rooms and re-upload it to newly created hosted rooms.

### 3. Enable daily expiry cleanup

The server cleans expired rooms on startup and hourly while running. To request cleanup when the free web service is asleep, configure these repository secrets in **GitHub > Settings > Secrets and variables > Actions**:

- `LABSPACE_APP_URL`: the Render app's HTTPS URL.
- `LABSPACE_CLEANUP_TOKEN`: the value of `CLEANUP_TOKEN` from Render's environment settings.

The [cleanup workflow](.github/workflows/cleanup.yml) sends an authenticated POST once per day. You can test it from **Actions > Clean up expired rooms > Run workflow**. Without secrets it skips the request. The endpoint rejects missing or wrong tokens and has no browser access to room contents. Do not put this token in the Pages configuration.

GitHub schedules can be delayed, and scheduled workflows in public repositories can be disabled after 60 days without repository activity. Check Actions during the semester and re-enable the schedule if necessary. Supabase pausing can also prevent cleanup until you resume the project. Room access is checked against its expiry on every request regardless of cleanup timing.

### 4. Public homepage

The app homepage shows create and join forms immediately. [The GitHub Pages entry](docs/index.html) redirects directly to https://labspace.onrender.com/ with no extra landing page. If the server address changes, update the redirect, canonical link, fallback link, and script in that file.

### Verify the cloud connection

If running locally with Supabase environment settings, run:

```powershell
.\venv\Scripts\python.exe manage.py prepare_supabase
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py check_supabase
```

`check_supabase` checks PostgreSQL's schema and uploads, reads, then deletes a small temporary object. It does not require credentials to be printed. Verify separately in the Supabase dashboard that the bucket remains private. Live cloud verification requires your own project and credentials; local automated tests use a simulated object store, and CI also tests PostgreSQL.

Basic create/join throttling is per process and client address and resets on restart. For wider public use, configure proxy-aware rate limits and monitor database, storage, and bandwidth usage. All uploaded objects belong in the private bucket; temporary ZIP files can use the server's ephemeral disk.

## GitHub Pages

The address https://njansanjay.github.io/labspace/ redirects to the app. Publishing uses **Settings > Pages > Deploy from a branch > main > /docs**.

## Configuration

See [.env.example](.env.example). Local development defaults to SQLite and local files; enable `USE_SUPABASE=True` only after configuring all cloud settings. The cloud mode fails at startup if PostgreSQL or required storage credentials are missing, rather than silently saving uploads to an ephemeral disk.
