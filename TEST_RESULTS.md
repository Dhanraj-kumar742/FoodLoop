# Test Results (29 Dec 2026)

## Automated tests: 31 passed
`python -m pytest`

Covers registration and login, password hashing, roles, CSRF, safe redirects, donation creation and validation, photo upload, search filters, address privacy, NGO verification, CAPTCHA (wrong or empty answer, Turnstile failure), double acceptance, expiry, pickup code, edit and cancel, notifications, blocked users, CSV export, rate limit and old database upgrade.

## Browser tests: 187 checks passed
Run in Chromium on 1280px, 768px and 360px screens, light and dark mode. Covers the donor, NGO and admin flow from registration to verified pickup, page overflow, text contrast, console errors, mobile menu, help chat and search. On phones, table rows are shown as cards.

## Not tested
- Real map tiles (a stand-in map was used), Google Maps and device location permission prompts
- Live Turnstile and Gemini keys
- Render and gunicorn
- Windows
- Firefox and Safari
- Real phones

## Limits
- No email or SMS. Notifications are inside the app, with optional browser alerts while a page is open.
- No password reset.
- The rate limit is kept in memory, per server process.
- "People helped" is not shown because the app does not measure it.
