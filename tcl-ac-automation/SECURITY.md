# Security Policy

## Reporting a problem
Please **do not open a public issue** for security problems.

Report privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Include what you found, how to reproduce it, and which version or commit you used. You should get a reply within 7 days.

If you accidentally posted a secret (TCL password, Tuya key, webhook secret, dashboard token) in an issue or pull request, edit it out right away, then rotate that secret.

## Supported versions
Only the latest release on the `main` branch receives fixes.

## How secrets are handled
- All credentials come from environment variables or a local `.env` file. Nothing is hardcoded.
- `.env` is listed in `.gitignore`. `configure.py` writes it with file mode `600` where the OS supports it.
- TCL tokens are removed from every log line (`_loggable`). The dashboard shows ACs as `AC 1`, `AC 2`, never their device IDs.
- Webhook secrets and dashboard tokens are compared in constant time (`hmac.compare_digest`).
- HTTP responses include `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and a strict `Content-Security-Policy`. Request bodies are capped at 4 KB, and idle connections are closed after 15 seconds.

## Why `IOT_TLS_VERIFY=0` is the default
TLS certificate checks stay **on** for every request that carries your password hash or tokens: the TCL login and token hosts, and AWS Cognito (`TCL_TLS_VERIFY=1`).

The one exception is the legacy AWS IoT data endpoint (`data.iot.<region>.amazonaws.com`) that TCL devices use. It serves a certificate chain that current CA bundles reject, so verification has to be off for that single client. What travels on that connection is:
- short-lived AWS credentials (refreshed at least every 50 minutes) used to sign requests, and
- AC shadow reads and desired-state updates.

An attacker who can intercept your traffic could read or change your AC state during that window. They would not get your TCL password or long-lived tokens. If the certificate chain in your region is fixed, try `IOT_TLS_VERIFY=1`. If shadow reads keep working, leave it on.

The TCL login sends an MD5 hash of your password because that is what TCL's API expects. That request always uses verified TLS.

## Exposing the service
Only expose `/webhook` and `/control/*` over HTTPS (Render provides it; self-hosters should use a reverse proxy or tunnel). Never forward the plain HTTP port to the internet. Use long random values for `WEBHOOK_SECRET` and `DASHBOARD_TOKEN`; `configure.py` generates them for you.
