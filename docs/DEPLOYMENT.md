# Deployment and operations

The app is designed for Python hosting. The Sites connector's Cloudflare Worker runtime cannot run Django. No public deployment, DNS changes, hosting purchase or messages to the firm were made by this build.

## Configuration

Use PostgreSQL in production and set `DJANGO_ENV=production`. Missing keys, a missing PostgreSQL URL, wildcard hosts and an invalid canonical HTTPS origin cause startup to fail. The application does not auto-load `.env`; provide variables through the host's configuration or a secrets manager. Docker Compose supplies them from its ignored `.env` file.

Generate separate production values in a trusted terminal and save them directly to the secrets manager. Do not paste them into a chat:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The first value is `DJANGO_SECRET_KEY`; the second is `ENQUIRY_ENCRYPTION_KEYS`. The latter accepts a comma-separated list, newest first, for rotation. Do not reuse a Django key as an encryption key or use local development secrets.

Use `.env.example` as the complete variable reference. Set a real domain, exact allowed hosts, the canonical HTTPS `SITE_URL`, a PostgreSQL connection string and optional SMTP credentials. If the database is remote, require TLS with certificate validation according to the provider's connection requirements. Choose the provider and region after the firm approves its processing arrangements.

The default email backend discards notifications. To send generic staff alerts, set `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, the SMTP variables, a verified `DEFAULT_FROM_EMAIL` and `ENQUIRY_NOTIFICATION_EMAIL`. Notification failure does not discard an enquiry. Staff must monitor the protected inbox regardless.

## Static assets and notices

Before a release that changes public templates or styles, run `npm ci` and `npm run build:css` at the project root. The container collects the compiled stylesheet. On an existing deployment, back up the database before migrations and check notice history in the staff workspace afterwards. Migration 0002 retains old consent snapshots and updates only unchanged, unapproved starter notices. Record the actual hosting, provider, international transfer, email and backup arrangements before approving the privacy policy. Confirm retention schedules match the configured jobs.

Migration 0003 adds optional website images. Migration 0004 adds the homepage hero image and crop focus, preserving the default Lady Justice design. Migration 0005 adds a separate homepage About image and its description. Install the pinned dependencies including Pillow, migrate, and collect static files before restarting the app. Include the website image table in database backups and check storage growth. No media volume is needed. Route `/images/` through Django and respect private, no-store responses so draft and removed images stay restricted. Apply the updated proxy limits in the same release.

## Supplied container stack

The supplied Docker Compose stack includes PostgreSQL, a non-root Gunicorn app and Caddy for automatic HTTPS. Only the proxy publishes network ports. The web container has a read-only root filesystem, a temporary writable `/tmp`, no Linux capabilities and no privilege escalation. Database and certificate volumes persist between container recreations.

1. Install a supported Docker Engine/Compose on the host and point the intended domain at it. Confirm ports 80/443 are reachable for TLS provisioning. Check that the example subnet `172.30.53.0/24` does not conflict with your host networks; if changing it, change the proxy's fixed address and `TRUSTED_PROXY_CIDRS` together.
2. Copy `.env.example` to `.env`, restrict its permissions (`chmod 600 .env`) and fill in unique secrets, database credentials and domain values. Leave `SITE_APPROVED=false` and `INTAKE_ENABLED=false`.
3. Build and initialise:

```bash
docker compose build
docker compose up -d db
docker compose run --rm web python manage.py migrate --noinput
docker compose run --rm web python manage.py seed_site
docker compose run --rm web python manage.py setup_roles
docker compose run --rm -it web python manage.py createsuperuser
docker compose up -d
```

4. Enroll the production superuser's authenticator on a trusted operator terminal. For example, run `docker compose exec -it web python manage.py enroll_totp YOUR_USERNAME --qr-file /tmp/firm-staff-qr.svg`. While it waits, retrieve that file through a secure administrative channel, view it locally, scan it and enter the code into the waiting terminal. Keep local copies private and delete both the temporary container file and local copies immediately after enrollment. The QR is a credential. Never serve it through the website. A managed Python host can instead run the same command directly on a trusted private filesystem.
5. Sign in at `/staff/`, verify all public details, review all notices and assign staff roles. The branded workspace is the client-facing management interface. Add only verified biographies. Confirm content with the firm rather than inferring services from the starter categories.
6. Configure daily maintenance, database backups, key recovery, monitoring, hosting log limits and a staff intake owner. Confirm backup expiry and processing locations in the privacy notice. Test a synthetic enquiry and its generic notification in staging.
7. Run checks:

```bash
docker compose exec web python manage.py check --deploy
docker compose exec web python manage.py launch_review
```

8. Complete desktop/mobile visual review, keyboard/form validation and staff sign-in. Set `SITE_APPROVED=true`, and set `INTAKE_ENABLED=true` only when the inbox and retention are operational. Apply the updated environment with `docker compose up -d --force-recreate web`. Validate HTTPS, headers, a synthetic submission, MFA, an unauthorised staff denial and the retention dry run. Remove synthetic data through an authorised privacy-manager account.

`manage.py check --deploy` intentionally warns while the site is awaiting approval, or if notifications are disabled with intake enabled. Django also reports `security.W021` because HSTS preload is deliberately disabled for an unconfirmed domain; normal one-year HSTS is enabled. Preloading is a separate domain-owner decision that requires confirming HTTPS for the entire intended scope. Review those warnings in context. No Docker runtime was available in the build workspace, so this deployment recipe still requires host-level verification.

## Other Python hosts

Install `requirements.txt`, set the same environment variables, migrate, seed, provision MFA, and run `collectstatic --noinput`. Start with `gunicorn config.wsgi:application --config deploy/gunicorn.conf.py`. WhiteNoise serves the collected, hashed static files. Run migrations as a separate release step, not concurrently in each web worker.

Keep Gunicorn private behind HTTPS. Enable `TRUST_PROXY_HTTPS=true` only when the edge strips and overwrites incoming `X-Forwarded-Proto`. If preserving per-visitor rate limits behind a proxy, set `TRUSTED_PROXY_CIDRS` to the exact trusted peer address/range and have that edge overwrite `X-Firm-Client-IP` with the real connection peer address. With no trusted peer configured, arbitrary forwarded addresses are ignored and all traffic through one proxy shares its limits.

Disable provider access logs containing IPs, paths and query strings, or configure a documented short retention and access policy. Do not enable request-body capture, error-email tracebacks containing submitted data or third-party session recording. Restrict database access and use storage/backup encryption. Configure host-level body limits of 16 KiB for public requests and 128 KiB for `/staff/` and `/manage/`. For the image editor POST routes listed in `deploy/Caddyfile`, allow 11 MiB for team and article edits and 21 MiB for site settings. Keep hosting-level abuse controls enabled.

## Daily maintenance and recovery

Schedule the following once daily under the production environment:

```bash
docker compose run --rm web sh scripts/maintenance.sh
```

On a conventional host, schedule `sh scripts/maintenance.sh` with `FIRM_PYTHON` pointing to the virtualenv Python. The script deletes expired enquiries unless held, removes expired counters and old audit events, and clears expired sessions. Monitor exit status and alert an operator on failure. Review holds regularly and keep the justification and next review date in encrypted notes. Website enquiry retention remains 90 days even when its status changes.

Preview deletions with `python manage.py purge_expired --dry-run`. Avoid unrestricted dumps of enquiry data. Encrypt backups, isolate them from application secrets, give them a defined expiry and test restores. Before reopening a restored app, run maintenance so overdue enquiries are removed. Preserve keys needed for still-valid backups.

For enquiry key rotation, configure `ENQUIRY_ENCRYPTION_KEYS=new,old`, run `python manage.py rotate_enquiry_keys`, verify access, then retire old keys only after backup considerations are resolved. If a large dataset is being rotated, use a maintenance window. Do not change or delete the development secret file while its local database is in use.

## Staff lifecycle

Staff use `/staff/`, and existing staff accounts share the same credentials and authenticator as the technical maintenance interface. Create additional staff from a trusted operator terminal with `python manage.py create_staff STAFF_USERNAME --role 'Website editors'`, then run `enroll_totp` for that person. Other role options are `Enquiry team` and `Privacy managers`. The new command validates and hashes the privately entered password, creates an ordinary staff account, and never grants superuser access. Owners can update role assignments and pause access from **Staff access** in the workspace. Pausing an account revokes its database sessions, including when access is later re-enabled. Privileged owner accounts are protected from that form to prevent an accidental lockout.

Use individual accounts. Assign website editing, enquiry handling and privacy responsibilities separately. Verify MFA before handing access to a colleague. Review active users and privileged groups regularly; disable leavers promptly and revoke their existing sessions. Keep a second, separately controlled administrator for recovery.

### Authenticator recovery

Verify the staff member’s identity through an established channel before replacing a lost authenticator. For a suspected compromise, contain the incident and revoke access immediately using your incident procedure. For an active account with exactly one confirmed TOTP device, a trusted operator can replace it with this command.

```bash
.venv/bin/python manage.py enroll_totp STAFF_USERNAME --replace --qr-file /tmp/replacement-qr.svg
```

Scan the new QR privately and enter the fresh code at the terminal. Verification failure leaves the previous device and sessions unchanged. Successful verification replaces that device, revokes the account’s active and pending database sessions, and records an audit event. Other recovery devices are separate. Review them during recovery. If several authenticators exist, have a verified administrator identify the affected device before changing it.

An account with no confirmed authenticator requires initial enrollment. Use the ordinary enrollment command without `--replace`. The development-only `--prepare-local` flow is restricted to SQLite and loopback requests. Never share QR images, app codes or passwords in support conversations.


## Privacy requests and incidents

Direct privacy requests to the firm's verified contact route. Verify identity proportionately through an agreed channel; do not ask for identity documents in the initial website form. Locate a record using the protected inbox and the agreed facts. Encrypted contact fields cannot be searched in plaintext at database level; this avoids a searchable identity index. Do not create unprotected CSV exports to make a search easier.

Use the authorised privacy role to correct/delete an enquiry when appropriate, taking preservation obligations and documented holds into account. Keep client case files separate. Explain any applicable limits and document the request in the firm's approved privacy workflow. The enquiry inbox is not itself a full statutory request register.

If compromise is suspected, pause intake, restrict staff access, preserve proportionate evidence without copying case content unnecessarily, involve the responsible practitioner/operator, and assess applicable notification duties. Rotate affected credentials and keys through a controlled plan. Check provider logs and backups under their approved retention arrangements. Restore only from verified sources and document what was done.
