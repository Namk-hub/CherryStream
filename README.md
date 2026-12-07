# CherryStream

Music streaming web application built with **Flask**, **PyMySQL** (parameterised SQL only), and **Bootstrap 5** on an existing MariaDB `music_app` database.

## Project Structure

```text
DBMS_PROJECT/
├── app.py                      # Local WSGI/Flask entry point
├── requirements.txt
├── .env.example                # Copy to .env locally (never commit .env)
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
├── scripts/
│   ├── set_admin_password.py   # CLI tool to hash & set the ADMIN password in DB
│   └── test_connection.py      # Read-only DB & schema diagnostic check
├── tests/
│   └── test_app.py
└── uploads/                    # Local audio uploads (gitignored)
```

## Setup (Windows PowerShell)

1. **Create `.env`** from `.env.example` and fill in your MariaDB credentials (`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`) and a random `SECRET_KEY`.
2. **Install dependencies**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. **Verify database connection & set the local admin password**:
   ```powershell
   python scripts\test_connection.py
   python scripts\set_admin_password.py
   ```
4. **Run tests & start the app**:
   ```powershell
   python -m pytest -v
   python app.py
   ```
   - Client: `http://127.0.0.1:5000/login`
   - Admin: `http://127.0.0.1:5000/admin/login`
