# CherryStream

Music streaming web application built with **Flask**, **PyMySQL** (parameterised SQL only), and **Bootstrap 5** on a MariaDB / MySQL `music_app` database.

## Project Structure

```text
DBMS_PROJECT/
├── app.py                      # Local WSGI/Flask entry point
├── requirements.txt
├── .env.example                # Copy to .env locally (never commit .env)
├── schema.sql                  # Database schema (13 tables, view, triggers, procedure)
├── seed.sql                    # Admin seed row + sample catalog data
├── music_app/                  # Core Flask package
│   ├── __init__.py             # create_app() factory
│   ├── config.py               # .env configuration & upload limits
│   ├── db.py                   # PyMySQL connections, transactions, error mapping
│   ├── auth.py                 # Role/status guards & Werkzeug password verification
│   ├── csrf.py                 # Session CSRF protection
│   ├── media.py                # Audio validation & Range streaming
│   ├── utils.py                # Shared formatters & parsers
│   ├── routes/
│   │   ├── admin.py            # /admin/* portal routes
│   │   └── client.py           # /* listener routes
│   ├── static/
│   └── templates/
├── sample_media/               # Sample audio & cover art for seeded songs
├── scripts/
│   ├── prepare_cloud_sql.py    # Clean local  mariadb-dump SQL for cloud hosts
│   ├── set_admin_password.py   # CLI tool to hash & set the ADMIN password in DB
│   └── test_connection.py      # Read-only DB & schema diagnostic check
├── tests/
│   └── test_app.py
└── uploads/                    # Local audio & cover uploads (gitignored)
```

## Setup (Windows PowerShell)

1. **Create `.env`** from `.env.example` and fill in your MariaDB/MySQL credentials (`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `DB_SSL`) and a random `SECRET_KEY`.
2. **Initialize the database** (skip if pointing to an already-populated database):
   - Create an empty database (e.g. `CREATE DATABASE IF NOT EXISTS music_app CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;`).
   - Run `schema.sql` to create all tables, the `playlist_summary` view, triggers, and `add_to_playlist` stored procedure.
   - Run `seed.sql` to insert the `ADMIN` account (`admin@musicapp.com`) and sample catalog matching `sample_media/`. *(If you don't want sample songs/demo users, run only the `ADMIN` `INSERT` at the top of `seed.sql`.)*
3. **Install dependencies**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
4. **Verify database connection & set the local admin password**:
   ```powershell
   python scripts\test_connection.py
   python scripts\set_admin_password.py
   ```
5. **Run tests & start the app**:
   ```powershell
   python -m pytest -v
   python app.py
   ```
   - Client: `http://127.0.0.1:5000/login`
   - Admin: `http://127.0.0.1:5000/admin/login`
