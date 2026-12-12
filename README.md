# Fintrack

    backend/         Flask + SQLite backend (layered)
      app.py         creates the app, registers middleware + routes
      routes/        HTTP only: read request -> validate -> call a service -> JSON
      validators/    input rules (same as frontend/js/validate.js); raise a 400 with a message
      services/      business rules: auth, password reset (OTP), borrower check, lending, face_service, risk_service, mail
        face/ ml/    your original detector.py / recognizer.py / fintrack_forest.py (logic unchanged)
        ml/risk_model.py + risk_model.json   trained random forest, run in plain Python (see "Risk" below)
      ml_training/   train.py: trains the forest and writes risk_model.json (needs scikit-learn, numpy, pandas - all in requirements.txt)
      repositories/  ALL SQL lives here (user, session, otp, borrower, loan, payment, contact) + database.py
      models/        dataclasses (User, Borrower, Loan...), SQL schema, ApiError
      middleware/    CSRF, security headers, error handlers, login_required, rate limiting (stored in the database)
      config/        settings from environment variables
    frontend/        pages, css, js (built into frontend/dist)
    server_legacy_node/   the old Node reference server (no longer used)
    tests/           pytest suite: test_auth.py, test_backend.py, test_ml.py, test_image.py (+ conftest.py)
    e2e/             Playwright browser tests
    .env             settings for development (loaded automatically; real environment variables override it)
    requirements.txt everything needed to run the site and the tests
    Dockerfile, docker-compose.yml, gunicorn.conf.py   production packaging
    .github/workflows/ci.yml                            tests + coverage on every push

## Run (development)
    pip install -r requirements.txt      # site + tests (settings are read from .env automatically)
    npm run build                        # frontend -> frontend/dist
    # e-mail for OTP: set SMTP_* (see backend/.env.example). Without SMTP the code is printed in this console.
    python -m backend.app                # Flask development server, http://localhost:4173 (not for production)

## Run (production)
Any one of these; all use `backend.wsgi:app` and read the settings in `backend/.env.example`.

    # Docker (builds the site inside the image; add --build-arg WITH_FACE=1 for face matching)
    docker compose up --build                                       # http://localhost:4173, data in the "fintrack-data" volume
    # Linux / macOS without Docker
    pip install -r backend/requirements.txt && npm run build
    gunicorn -c gunicorn.conf.py backend.wsgi:app
    # Windows
    pip install -r backend/requirements.txt && npm run build
    python -m backend.serve                                         # waitress

Health checks for load balancers: `GET /health` (process is up) and `GET /health/ready` (database readable).
Put a TLS proxy (nginx, Caddy, a cloud load balancer) in front, then set `TRUSTED_PROXIES=1` so the real client address is used
for rate limiting. Never set it when clients can reach the app directly.

Face matching needs the YuNet model file `face_detection_yunet_2023mar.onnx` in `backend/services/face/`
(it was not in borrower_img.zip; download it from the OpenCV Zoo). Without it, or without torch/OpenCV,
the server still runs and simply skips the face check (`FACE_MODE=1` makes it refuse to start instead).

## What the backend does
- **Signup** (10 per hour per IP): same e-mail or phone again -> "account already exists". **Login**: unknown e-mail or wrong password both answer
  "Incorrect email or password." (so nobody can find out which e-mails have accounts; 5 wrong tries lock that e-mail/IP for 15 minutes).
- **Forgot password**: always answers "If an account exists, we sent a code"; a 6-digit OTP is e-mailed (only if the account exists) (10 min, 5 tries, 60 s resend gap, 5 per hour) -> verify -> new password.
  A successful reset logs the user out everywhere.
- **Enter lending**: typing name + Aadhaar + mobile checks the shared borrower registry. If it matches an existing borrower,
  every earlier loan is shown with amount, date, time, lender name and lender phone. Same Aadhaar+mobile under another
  name is refused. The photo goes through face detection + FaceNet; a face already registered under other details,
  or a face that differs from the one registered for these details, is refused.
- **Edit lending**: confirms the loan belongs to that person (name + Aadhaar + mobile + your own record password),
  shows the old loan amount (what is still owed), and due = old loan - paying now. The server recalculates it;
  every payment is stored, and the risk score is refreshed from the payment history.
- **Thank you**: enter / edit / remove all end on `pages/thankyou.html`.
- **Risk**: a trained random forest (`services/ml/risk_model.json`) scores each loan from age, occupation, status, income,
  amount and, once there are 2+ payments, how much was paid and how often. It decides only when its top probability is at
  least 60%; otherwise, or if the model file is missing or broken, the original four-tree rule forest decides. The API still
  returns the four rule votes plus `model`, `modelProbabilities` and `decidedBy` ("model" or "rules").
  **The shipped model is a bootstrap**: with no repayment history yet, it was trained on generated borrowers labelled by the
  rule forest (about 92% agreement on held-out data). It fills gaps the rules leave open but knows nothing the rules do not.
  When you have real outcomes: `python -m backend.ml_training.train --csv loans.csv` (columns are listed in train.py).
- **Security fixes in this version**: protected pages can no longer be fetched with `/pages/../services.html` (or other letter
  case) while logged out; `lendings/find|update|remove` lock a record for 15 minutes after 5 wrong loan passwords.

## Before release
- Serve over https and set `APP_ENV=production` (Secure cookies, HSTS). Set `SITE_URL` when building.
- Back up `backend/instance/` (Docker: the `/data` volume) - the database and secret.key. Losing secret.key breaks Aadhaar lookups.
- Use a real SMTP account. Run behind gunicorn/waitress (not the Flask development server) and a TLS proxy; set `TRUSTED_PROXIES`.

## Performance notes
- Lists are paginated: `GET /api/lendings?page=1&per_page=20` and `GET /api/results?page=1&per_page=50` return
  `{items, page, perPage, total, hasMore}` (per_page max 50).
- List responses carry no photo or agreement data. The browser loads them one at a time from
  `GET /api/lendings/<id>/photo` and `/agreement` (only the lender who made the loan can read them; the agreement is always a download).
- Database indexes are created automatically (also on an existing database) when the server starts.

## Testing and CI
    python -m pytest                       # all backend tests (about 200): auth, backend, ML, image
    python -m pytest tests/test_auth.py    # one file
    npm run test:cov                       # backend tests + coverage (fails under 80 %)
    npm run test:unit                      # frontend validation (node --test)
    npm run test:e2e                       # Playwright (needs: npm install && npx playwright install)

| File | What it covers |
|---|---|
| `tests/test_auth.py` | signup, login, lockouts, sessions, CSRF, forgot-password OTP, password hashing |
| `tests/test_backend.py` | borrower registry, lending create / edit / remove, pagination, photo + agreement access, rate limits, health, security headers, static site, settings, `.env` |
| `tests/test_ml.py` | rule forest, feature vector, trained model runner, fallback to rules, training script |
| `tests/test_image.py` | photo decoding, YuNet / FaceNet stand-ins, similarity + matching, lending and face-check with face matching on |

The tests need no network, SMTP, torch or YuNet file: e-mail is captured and face models are replaced by stand-ins.
Tests that need optional packages (scikit-learn, OpenCV, torch) skip themselves when those are not installed.
GitHub Actions (`.github/workflows/ci.yml`) runs all of these on every push and pull request, uploads the coverage reports,
fails if backend coverage drops under 80 %, and builds the Docker image and checks that it answers `/health/ready`.

## Rate limits
Rate limits and login lockouts are stored in the database, so they are shared by every worker process (several gunicorn workers are fine).
Limits can be scaled with `RATE_LIMIT_SCALE` (default 1; only the automated browser tests raise it).
