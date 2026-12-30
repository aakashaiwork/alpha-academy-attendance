# Alpha Academy — Standard-Wise Attendance Web App (Python + Vercel)

A **mobile-first web application** built with **Python (Flask)** designed for **Vercel** deployment and everyday use on mobile phones (supports **Add to Home Screen / PWA**).

## Features
- **Standard-Wise Lectures & Attendance**: Filter by Standard (`Standard 8` to `Standard 12 Science/Commerce`), Batch (`Morning`, `Afternoon`, `Evening`), Date, and Lecture/Subject.
- **Mobile-Friendly One-Tap Attendance**: Mark `Present`, `Absent`, or `Leave` with large touch buttons, `All Present` / `All Absent` shortcuts, and live counts.
- **Student Management**: Add and delete students with roll number, standard, batch, and parent phone.
- **Monthly Reports & CSV Export**: View attendance totals and percentages, and download CSV reports on mobile or desktop.
- **Cloud Database Ready**: Automatically uses **PostgreSQL** (`DATABASE_URL`) for permanent cloud storage on Vercel, and falls back to SQLite for quick local testing/demos.

## Project Structure
```text
alpha-academy-web/
├── static/
│   └── manifest.json     # Mobile PWA manifest
├── templates/
│   └── index.html        # Mobile-first web UI
├── app.py                # Flask backend + REST API + DB layer
├── requirements.txt      # Flask + psycopg2-binary
└── .gitignore
```

## 1. Upload to GitHub
```bash
git init
git add .
git commit -m "Initial commit: Alpha Academy mobile web app for Vercel"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/alpha-academy-attendance.git
git push -u origin main
```

## 2. Deploy on Vercel (Cloud)
1. Go to [vercel.com](https://vercel.com) and sign in with your **GitHub** account.
2. Click **Add New → Project** and import your `alpha-academy-attendance` repository.
3. Click **Deploy** (Vercel automatically detects Python using `app.py` and `requirements.txt`).

## 3. Connect Permanent Cloud Database (Important!)
Vercel serverless functions reset temporary `/tmp` files. To keep your attendance data permanently:
1. Create a free PostgreSQL database on **Neon** (neon.tech), **Supabase** (supabase.com), or **Vercel Postgres / Storage**.
2. Copy the PostgreSQL connection string (`postgresql://...`).
3. In your Vercel project go to **Settings → Environment Variables**.
4. Add:
   - **Key**: `DATABASE_URL`
   - **Value**: your PostgreSQL connection string
5. Go to **Deployments → Redeploy**. Once connected, the yellow demo banner disappears automatically and all data is saved permanently in the cloud.

## 4. Use Like a Mobile App
- Open your deployed Vercel URL (e.g. `https://alpha-academy-attendance.vercel.app`) on Chrome (Android) or Safari (iPhone).
- Tap **Add to Home Screen** to install it as an app icon.

## Local Testing (Optional)
```bash
pip install -r requirements.txt
python app.py
```
Open `http://127.0.0.1:5000` in your browser.

## Logins and database
Set these in Vercel **Settings → Environment Variables**, then redeploy:

| Name | What it is |
|---|---|
| `ADMIN_PASSWORD` (or the older `APP_PASSWORD`) | Admin login, full access |
| `ASSISTANT_PASSWORD` | Assistant login, attendance only |
| `SECRET_KEY` | Any long random text |
| `DATABASE_URL` | Supabase **Transaction pooler** connection string |

Run `db/supabase.sql`, then `db/002_left_students_and_passwords.sql`, `db/003_standards_and_subjects.sql` and `db/004_standards_1_to_7.sql`, once each in the Supabase SQL editor before first use.
Locally: `ADMIN_PASSWORD=a ASSISTANT_PASSWORD=b python app.py` (uses SQLite).

The environment passwords are only the starting passwords. Both logins can change theirs under **Account**.
If the admin password is forgotten, delete the `admin` row in `academy.users` to fall back to the Vercel value.
