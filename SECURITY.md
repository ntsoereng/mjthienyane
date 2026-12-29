# Security and privacy design

This application is a public firm website with a restricted intake inbox. It is not a case-management system, client portal, privileged document repository or payment system. Keep active client files in an approved system with its own access and retention rules.

## What is implemented

| Concern | Control |
| --- | --- |
| Minimise collection | Short introduction, essential contact information, no public uploads, no advertising subscription |
| Database disclosure | Contact details, message, topic, preferences and staff notes encrypted using independent, externally configured Fernet keys |
| Staff access | Custom `/staff/` workspace; mandatory password plus registered authenticator on every screen; least-privilege groups; 14-character password minimum; short idle and absolute session limits |
| Brute force | Shared database counters for staff address and username; django-otp device throttling and code replay prevention |
| Form abuse | CSRF, signed expiring token bound to the CSRF secret, timing check, honeypot, per-address and per-mailbox limits, field/body limits, nonce replay deduplication |
| XSS and injection | Django ORM and parameterisation; escaped plain-text content; no HTML editor or arbitrary embed support; restrictive public Content Security Policy |
| Clickjacking and browser capabilities | DENY framing, frame-ancestors none, restrictive Permissions-Policy, no off-site referrers, nosniff and same-origin resource policy |
| Transport and cookies | Production HTTPS redirect and HSTS; Secure/HttpOnly cookies; Lax CSRF and Strict staff sessions |
| Tracking | Locally served fonts, image, scripts and CSS; no analytics, pixels, embedded maps or third-party CAPTCHA |
| Accidental disclosure | No personal data in notification emails, URLs, record labels, dashboard rows or audit event targets; application request logs are suppressed/redacted |
| Retention | 90-day enquiry expiry, explicit legal hold exception, daily purge command, expired-counter cleanup, one-year audit expiry |
| Notice acceptance | Accepted notice versions recorded on the encrypted record's metadata; previous public wording retained in a read-only archive |
| Public launch | Production maintenance page until explicit release flag, firm review flags and all five reviewed notices agree |

The staff workspace uses Django authentication and permissions without using the Django admin interface. Permissions are checked on the server for list, view, create, update, delete and access-management operations. Enquiry lists do not decrypt contact details. Private previews stay behind MFA and are never exposed at public content URLs. All workspace responses are private/no-store and noindex/nofollow, with the public site's strict CSP. Sign-in throttles and session timeouts are shared with the technical administration endpoint. Staff pausing revokes that person's database sessions; privileged owner accounts cannot be disabled through the ordinary staff-access form. Initial staff provisioning and authenticator enrollment use a trusted operator terminal rather than emailed passwords or public registration.

## Website images

Public requests have a 16 KiB limit and cannot include attachments. Staff requests have a 128 KiB limit except for POST requests to image editors. The team and article editors accept one image with an 11 MiB request limit. Site settings accept a logo, favicon, hero and homepage About image together with a 21 MiB request limit. The text limit remains 128 KiB. Uploads require a verified staff session, CSRF validation and the applicable add or change permission.

Pillow decodes still JPEG, PNG and WebP files of at most 5 MiB, 20 megapixels and 10,000 pixels per side. The application applies orientation, resizes and encodes fresh WebP or PNG files without embedded metadata. Random file identifiers replace original names. The database stores only the processed versions. The serving view checks publication, scheduling and access permissions on each request, including for a known image URL. Replacing, clearing or deleting content removes unreferenced images from the active database. Existing backups and copies already downloaded by visitors may retain previous images. Only use images authorised for publication.

The dependency audit flags [CVE-2026-137940](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) in Pillow 13.0.0. The image processor does not use the affected ImageMath operations or accept TIFF. Upgrade to a patched release (13.1.0 or later) once available and rerun the audit and image tests. Keep the audit finding visible until then.

The theme toggle writes only a light or dark preference in browser local storage. It does not send the choice to the server.

## Staff verification

The two sign-in pages share a five-minute password challenge. The server rotates the session key after the password check and binds the pending step to the account, session authentication hash, login path and eligible devices. It grants no staff access until an authenticator code verifies. Password changes, deactivation, expiry or removal of the chosen device invalidate the challenge. The server locks eligible device records during verification and preserves failed-attempt throttling.

The development-only pairing command writes a private file in `.local/` with owner-only permissions. The local web flow never serves this file. A pending device is usable only for local first-time pairing with a fresh code, within 24 hours, while the file exists. Successful pairing removes the file. For production enrollment and replacement, use a trusted terminal and the [deployment procedure](docs/DEPLOYMENT.md#authenticator-recovery).

## Enquiry limits and form security

The application uses shared fixed windows. Each network has six POST attempts per minute and thirty per day for the enquiry form. Requests rejected by the minute limit do not consume the daily allowance. IPv4 uses a single address, including IPv4-mapped IPv6. Native IPv6 uses the /64 network. These checks run before CSRF validation and form parsing. After validation, each case-insensitive email address has five attempts per hour across networks. A conditional database update consumes a slot only while the counter is below its limit. HTTP 429 responses specify the remaining seconds for the blocking window in `Retry-After`. Counters store time-windowed keyed hashes. The proxy must supply the correct visitor address as described below.

Form pages use `Referrer-Policy: same-origin` so the browser can send same-site origin information for [Django CSRF validation](https://docs.djangoproject.com/en/5.2/ref/csrf/). Other pages default to `no-referrer`. Neither setting sends a referrer to other sites. Keep the form destination on the same HTTPS origin. Do not whitelist a null origin. If one of the three consent notices is missing, online intake pauses. Changed notice versions invalidate open forms and require fresh consent.

## Boundaries

Encryption protects a database copy when its separate encryption keys are unavailable to an attacker. It does not protect against compromise of the running application or an authorised staff account. Authorised staff can read decrypted enquiries, and can copy what they can read. Database metadata, staff identities and public content are not field-encrypted. Authenticator seeds in django-otp's tables require database/disk/backup encryption and restricted operator access.

The audit UI is read-only, not a cryptographically immutable ledger. A database administrator can alter records. If stronger audit guarantees are required, forward opaque events to a separately controlled append-only system, without adding enquiry content.

The signed token, timing checks and limits deter common abuse; they cannot guarantee that every submission is human or legitimate. Database rate counters protect multiple application workers. Volumetric denial of service still needs hosting-level controls. Shared office/NAT networks can hit common limits; review aggregate behaviour without adding persistent tracking.

Production is secure only behind a correctly configured HTTPS edge. A trusted proxy must overwrite `X-Forwarded-Proto` and `X-Firm-Client-IP`; the application must be reachable only through that edge. Trust only exact proxy peers with `TRUSTED_PROXY_CIDRS`. The supplied isolated Compose network gives Caddy a fixed peer address. Do not expose Gunicorn or PostgreSQL publicly or blindly trust `X-Forwarded-For`.

The public CSP permits local scripts and styles only. Django administration additionally permits inline styles for bundled widgets; it does not permit inline scripts. Essential cookies are not a tracking-consent system. Review consent requirements before adding any optional integrations.

No app can make claims about an unspecified hosting provider's logs, subprocessors, storage region or backup expiry. Configure and document those operational facts before approving the notices. Application log controls do not automatically configure infrastructure logs. Ordinary email and staff devices have their own security boundaries.

## Maintenance

Run `purge_expired` and `clearsessions` daily. A missed job means data remains past its scheduled expiry. Investigate failed jobs, inbox monitoring failures and notification failures. Review held enquiries regularly. Keep restore-tested encrypted backups with a defined short expiry; ensure restored backups have overdue enquiries purged before the app is reopened.

Store encryption keys separately from database backups, restrict access, and make protected recovery copies. Loss of every usable key means loss of access to enquiries. Rotate by adding a new key first in `ENQUIRY_ENCRYPTION_KEYS`, running `rotate_enquiry_keys`, checking successful reads, and retiring old keys only after all data and backups that need them have expired or been re-encrypted. Secret-key rotation also invalidates active form tokens, staff sessions and throttle hashes; plan it separately.

Patch the Python image, Django LTS and every dependency regularly. Refresh pinned versions, run the security suite, run a dependency audit and test staging before release. A vulnerability scan describes the database at its run time, not a continuing guarantee.

Use the deployment runbook for access reviews, backups, authenticator recovery, privacy requests and incident handling. Do not send real client data to a public issue tracker or a support chat when reporting a problem.
