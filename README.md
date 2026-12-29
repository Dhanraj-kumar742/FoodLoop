# FoodLoop

Good food deserves a second chance.

FoodLoop helps canteens, restaurants and households donate surplus food to verified NGOs before it goes to waste.

## Team Project
HyperLearningTech Winter Hackathon '26

## Team Contributions
- Dhiraj Kumar Tiwari: Frontend
- Dhanraj Kumar: Backend
- Aman Singh: Features
- Hariom Panjre: Testing

## Tools Used
Python, Flask, SQLite, Pillow, HTML, CSS and JavaScript. Maps use Leaflet with OpenStreetMap.

## Features
- Donor, NGO and admin accounts with hashed passwords and role based access
- NGO verification by the admin
- Donations with photo, category, diet type, portions, deadline and pickup point
- Search, filters, distance and recommendations for NGOs
- CAPTCHA when an NGO accepts food
- 6 digit pickup code checked at handover
- Automatic expiry and in-app notifications
- Impact numbers, history, CSV export and admin reports
- Light and dark mode, works on mobile, tablet and desktop

## Install and Run
You need Python 3.9 or newer.

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

If PowerShell blocks the activate script, run `Set-ExecutionPolicy -Scope Process RemoteSigned` first.

macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000.

On the first run an admin account is created. The email is `admin@foodloop.local` and the password is saved in the `.env` file. Never commit `.env`.

## How to Use
1. Register as a **Donor** and as an **NGO** (use a private window for the second account).
2. Sign in as **admin**, open Users and verify the NGO.
3. As the donor, press **Create New Donation**.
4. As the NGO, open the donation, press **Accept Donation** and solve the CAPTCHA.
5. The NGO gets a pickup code. At handover the donor enters it to mark the food collected.

## Settings
All are optional on your own computer. Put them in a `.env` file or in your host's environment variables.

| Name | Purpose |
|---|---|
| `FOODLOOP_ADMIN_EMAIL`, `FOODLOOP_ADMIN_PASSWORD` | Admin login (password 8 or more characters). Used only to create the account the first time |
| `FOODLOOP_SECRET_KEY` | Keeps users signed in across restarts. If missing, a `.secret_key` file is made |
| `FOODLOOP_TZ` | Time zone for forms and display. Default `Asia/Kolkata` |
| `FOODLOOP_CONTACT_EMAIL` | Contact email shown in the footer |
| `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | Use Cloudflare Turnstile instead of the built-in CAPTCHA |
| `GOOGLE_MAPS_API_KEY` | Use Google Maps instead of OpenStreetMap |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | AI answers in the help chat |
| `FOODLOOP_DB` | Database file path |
| `FOODLOOP_RATE` | Allowed requests per minute for each action. Default 20 |
| `FOODLOOP_HTTPS` | Set to `1` for secure cookies when using HTTPS |

### CAPTCHA
It appears only when an NGO accepts food and is checked on the server. The built-in image CAPTCHA only stops simple bots and has no audio option. For a public site, create a widget in Cloudflare > Turnstile, add your domain, and set both keys.

### Your own hero photo
Put a photo you have the right to use at `static/images/hero.jpg`. It replaces the illustration on the home page.

## Run the Tests
```bash
python -m pytest
```

## Upgrading an Old Database
Keep your `foodloop.db` in the project folder and start the app. It is first copied to `foodloop.db.backup-<date>`, then new tables and columns are added. No records are deleted.

- The old agency PIN and admin token are no longer used.
- Old agencies have no login. NGOs need to register again and be verified.
- Old orders stay in the database and are visible to the admin.

## Deploy on Render
- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn app:app`
- Environment variables: `FOODLOOP_ADMIN_EMAIL`, `FOODLOOP_ADMIN_PASSWORD`, `FOODLOOP_SECRET_KEY`

Without a persistent disk, Render erases the database and uploaded photos on every redeploy or restart.

`gunicorn` does not run on Windows. Use `python app.py` there.

## Food Safety
Donate only fresh, covered food. Check allergens, storage and the pickup deadline before serving.
