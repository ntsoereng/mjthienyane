# M.J. Thienyane & Associates

A complete, editable Django website for a law firm in Maseru, Lesotho. The public site uses a purple and deep purple Tailwind CSS theme with locally hosted images and fonts. The protected staff workspace and administration area share the purple palette.

## Run locally

Python 3.12–3.14 is recommended. This build was verified with Python 3.14 and Django 5.2 LTS.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
sh scripts/start-local.sh
```

Open **http://127.0.0.1:8000/**. The script creates the local database, adds starter content without overwriting edits, and starts Django on loopback. Stop it with Ctrl+C. Development keys are generated once in `.local/development-secrets.json` with restricted permissions. Never use those keys in production, delete that file while retaining its database, or commit `.local/`.

The application reads environment variables, not `.env` files automatically. Docker Compose reads `.env` for its deployment. Development runs in review mode, excluded from search indexing. Production serves a maintenance page until the site flag **and** the recorded firm approvals are complete.

## Styling and search visibility

The compiled `static/css/site.css` is included, so running Django or building the container requires no Node.js runtime. Edit the Tailwind 4 theme and reusable components in `styles/site.css` and use utility classes in the public templates. After changing styles or template classes, use Node.js 24 and the pinned dependencies.

```bash
npm ci
npm run build:css
# During development, rebuild on file changes
npm run watch:css
```

Include the rebuilt stylesheet with your changes and run `collectstatic` before deployment. Staff templates have separate styles in `static/css/workspace.css` and `static/css/admin.css`. The public theme targets [WCAG 2.2 AA contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html). Recheck text contrast over the photograph when changing the headline or typography.

Set `SITE_URL` to the canonical HTTPS origin. Existing `/areas/` links permanently redirect to `/practice-areas/`, preserving detail slugs. Keep published slugs stable. Insights have [distinct canonical URLs for each page](https://developers.google.com/search/docs/specialty/ecommerce/pagination-and-incremental-page-loading). Titles, descriptions, share previews, and LegalService, Article and breadcrumb structured data derive from public content. When approved, the sitemap includes the public contact page, reviewed notices and published content. Receipts, form errors, staff screens and previews stay out of search. Check `/robots.txt` and `/sitemap.xml` on the approved domain before submitting the sitemap to search engines.

## Firm workspace

The firm's own staff workspace is **http://127.0.0.1:8000/staff/**, also linked as **Staff sign-in** in the public site's footer. It has dedicated sign-in, dashboard, inbox and editing screens. Routine work uses this interface. Existing staff accounts and authenticators work here too.

There are no default accounts, passwords or public registrations. Create the first owner's account and enroll its authenticator from a trusted terminal:

```bash
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py enroll_totp YOUR_USERNAME --qr-file /tmp/firm-staff-qr.svg
```

While the enrollment command waits, open the private SVG locally, scan it in an authenticator and enter its current code in the terminal. The command removes the QR file when it finishes. Check for remaining copies after interruptions and remove them. Wait for the next code before signing in. **A QR is a credential. Never upload it, send it in chat or put it in public files.**

For first-time pairing on a development computer with the local SQLite database, an operator can prepare the QR ahead of sign-in.

```bash
.venv/bin/python manage.py enroll_totp YOUR_USERNAME --prepare-local
```

Open the private SVG named by the command in your browser, scan it with your authenticator, then sign in on this computer at `http://127.0.0.1:8000/staff/`. Pairing requires both the account password and a fresh app code. The QR is valid for 24 hours and is deleted after successful pairing. Run the same command to renew an expired pairing. The local option cannot replace a confirmed device.

Sign-in checks your password once and gives you five minutes to enter a fresh code. A single device is selected automatically. If you have more than one, select the one providing the code. An empty device list means setup is needed. For an existing lost device, follow [the recovery procedure](docs/DEPLOYMENT.md#authenticator-recovery).

The workspace includes:

- A dashboard with enquiry counts, recent activity and publication readiness.
- An encrypted enquiry inbox with assignment, statuses and encrypted internal notes. Inbox lists contain references, not client contact details.
- Firm contact details, opening arrangements, homepage copy and an intake pause switch.
- Areas of enquiry, scheduled resource publishing, FAQs and verified team biographies, with private previews of saved resources and area pages.
- Privacy, terms, disclaimer, cookie and accessibility notices, with retained versions for consent records.
- Account password changes, owner-managed staff responsibilities, access pausing with session revocation, and read-only audit history.

`setup_roles` creates **Website editors**, **Enquiry team**, and **Privacy managers**. Editors cannot access enquiries. Intake staff cannot delete enquiries or manage users. Only assign the permissions a person needs; reserve superuser access for administration. Existing group permissions are preserved when the command is repeated.

Provision additional individual accounts without opening Django admin:

```bash
.venv/bin/python manage.py create_staff STAFF_USERNAME --role 'Enquiry team'
.venv/bin/python manage.py enroll_totp STAFF_USERNAME --qr-file /tmp/new-staff-qr.svg
```

The command privately prompts for a validated password. Available roles are `Website editors`, `Enquiry team` and `Privacy managers`. Accounts cannot sign into the workspace until an authenticator is enrolled. Owners can subsequently change these responsibilities or pause access under **Staff access**. Initial account creation and authenticator recovery remain trusted operator tasks; there is no emailed temporary password or open registration. Django's technical maintenance interface is still available at `/manage/`, and the workspace's views and templates do not depend on that interface.

The custom workspace continues to use Django's authentication, permissions, CSRF and sessions, together with django-otp. Both sign-in endpoints share throttles; both interfaces enforce inactivity and total session limits. Every workspace route requires an active staff account and a verified authenticator. Buttons reflect permissions and the server checks each action independently. Public form requests remain limited to 16 KiB. The staff text limit is 128 KiB. Only the image editors have a larger request limit.

## Website images and appearance

Website editors can add, replace and remove images in the following sections.

| Workspace section | Where the image appears |
| --- | --- |
| **Team profiles** → **Profile picture** | The published biography on **The firm**. A workspace login does not create a public profile. |
| **Insights & resources** → **Featured image** | Cards on the homepage and Insights, the guide, staff previews and social sharing metadata. Provide a description for meaningful images. |
| **Firm & website settings** → **Website branding** | The logo in the public header and footer and a square favicon for browser tabs. Removing either restores the built-in version. |
| **Firm & website settings** → **Homepage hero** → **Hero image** | A full-width photo behind the homepage text and buttons. Also used in sharing previews when a page has no featured image. |
| **Firm & website settings** → **About the firm** → **Homepage About image** | The photo next to the homepage introduction. Add a description for screen readers if the photo conveys information. |

The homepage uses Lady Justice until you choose a custom hero. A wide photo around 2000 × 800 pixels with the subject on the right works well. The site adds the purple overlay automatically. Choose **Hero image focus** to keep the left, centre or right of the photo visible on phones. Removing the upload restores the original photo and framing.

The homepage About section displays an uploaded photo in its original colours, cropped to fit the available space. Removing it restores the tinted Lesotho landscape and its credit. The standalone firm page keeps its own landscape.

Choose approved JPEG, PNG or WebP still images up to 5 MiB and 20 megapixels each. Use a centred portrait, a landscape article image, a horizontal logo legible on white and a square favicon. Save to see a preview. The app stores resized versions in the database. Keep originals separately. Choose **Remove saved image** and save to clear a field, or upload a replacement directly.

The sticky header includes a light and dark mode button. Public pages and staff tools follow the device setting until someone chooses a theme. This choice is stored locally in that browser. Clearing site data restores the device default.

## Enquiries and privacy

The form collects only an introduction and contact details. It works without JavaScript. It does not accept attachments or subscribe people to marketing. A submission is not an engagement, appointment or deadline guarantee; this is explained beside the form and in the receipt.

Protections include CSRF, a signed expiring browser-bound form token, a timing check, a honeypot, shared database rate limits, field and body limits, server validation, and duplicate-submission protection. Client addresses and mailbox identifiers used for throttling are stored only as keyed, time-windowed hashes. Arbitrary forwarded headers are ignored.

Enquiry names, email addresses, telephone numbers, messages, topics, contact preferences and internal notes are authenticated-encrypted with Fernet before being stored. Staff notifications are optional and contain **no client details**. Notifications default to a dummy backend, so local tests do not contact the firm. The protected inbox remains the source of truth if notification delivery fails.

There are no analytics, advertising pixels, third-party CAPTCHA, external fonts or embedded maps. Public browsing does not create a session. Opening the form sets an essential HttpOnly CSRF cookie. Staff access uses secure session cookies in production. Content is plain text with automatic HTML escaping; editors cannot insert scripts or tracking embeds.

See [SECURITY.md](SECURITY.md) for protections and their limits, and [the deployment runbook](docs/DEPLOYMENT.md) for production setup and ongoing operations.

## Content that needs the firm's review

The supplied sign is the source for the starter name, address, main phone, email and postal address. They are **transcriptions, not confirmation of current details**. The supplied Google search could not be read directly, and public search results did not independently confirm the contact details. Alternate mobile numbers and fax details have therefore not been added.

The six areas and three introductory resources are proposed editorial content. They do not assert specialist accreditation. No practitioners, credentials, years of experience, case results or testimonials have been invented. Confirm the actual services, approved wording, telephone, email, address, office hours and team information before publication.

The five notices are **drafts for the firm to approve**. Migration 0002 updates only unchanged, unreviewed version 1.0 starter notices, retaining earlier text for consent records. A fresh installation seeds version 2.0. Review custom notices separately in the staff workspace. Keep the historical template in `firm/notice_drafts_v2.py` unchanged and assign a new version when editing a notice. They must match the chosen host, processors, backup policy, retention jobs, cross-border handling and applicable professional obligations. They are not a certification of legal compliance. A relevant source reviewed was the [Lesotho Data Protection Act, Act 5 of 2012](https://lesotholii.org/akn/ls/act/2012/5/eng%402012-02-22); the firm should confirm its application and any later requirements.

In production, `/staff/`, `/manage/` and `/health/` remain available during review while public pages return HTTP 503. Complete the review flags in Firm settings, mark each notice as reviewed, then run:

```bash
.venv/bin/python manage.py launch_review
```

Only then enable `SITE_APPROVED=true` in the production environment. Enabling the flag alone cannot bypass missing approvals. Enable `INTAKE_ENABLED=true` separately when monitoring and retention are operational.

## Verification

```bash
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py check
.venv/bin/python manage.py test firm
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip_audit -r requirements.txt
```

The suite checks public routes, unpublished content, submission validation, CSRF, anti-spam controls, replay protection, encryption, generic notifications, authenticator sign-in, staff permissions, session expiry, retention, legal holds, version archives, launch gating and trusted proxy handling. Workspace coverage also checks the independent templates, private previews, publishing, encrypted staff notes, legal notice versioning, role restrictions, access pausing, session revocation, password changes and operator account provisioning.

Production settings should additionally pass `manage.py check --deploy`. Local HTTP serving was verified. Desktop and mobile layouts, keyboard navigation and the enquiry flow were checked in a Chromium-based browser. Repeat the checks with production content and assistive technology before launch. The Docker stack requires a Docker-capable host and has not been started in this workspace.

Assets and attribution: [static/ASSETS.md](static/ASSETS.md). Security implementation references: [Django security](https://docs.djangoproject.com/en/5.2/topics/security/), [deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/), and [django-otp administration](https://django-otp-official.readthedocs.io/en/stable/auth.html).
