"""Input rules (the same ones as frontend/js/validate.js). A bad value raises ApiError(400, message).

Sections: errors + small helpers, login / signup / password reset, borrower + loan forms, risk prediction input.
"""
import re

from image_processing import image_validation


class ApiError(Exception):
    """An error the person should see: HTTP status + message. Raised by validators, middleware and services,
    turned into JSON by the error handler in app.py."""
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


# ---------- helpers ----------------------------------------------------------------------------------------------
EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
AADHAAR, MOBILE = re.compile(r"^[0-9]{12}$"), re.compile(r"^[0-9]{10}$")
PHONE = re.compile(r"^\+?[0-9][0-9\s-]{8,14}$")
EMAIL_MSG = "Enter a valid email address, for example name@example.com."


def body(request):
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        raise ApiError(400, "Invalid request.")
    return d


def s(v, n=200):
    return v.strip()[:n] if isinstance(v, str) else ""


def pw(v):
    return v if isinstance(v, str) else ""


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def norm_name(n):
    return " ".join(n.lower().split())


def fail_first(errors):
    if errors:
        raise ApiError(400, next(iter(errors.values())))


def email(b, key="email"):
    e = s(b.get(key), 120).lower()
    if not EMAIL.match(e):
        raise ApiError(400, EMAIL_MSG)
    return e


def page_args(request, default=20, maximum=50):
    """?page=1&per_page=20 -> (page, per_page)"""
    try:
        page, per = int(request.args.get("page", 1)), int(request.args.get("per_page", default))
    except ValueError:
        raise ApiError(400, "Page and per_page must be whole numbers.")
    if page < 1 or not 1 <= per <= maximum:
        raise ApiError(400, f"page must be 1 or more and per_page between 1 and {maximum}.")
    return page, per


# ---------- signup, login, forgot password -----------------------------------------------------------------------
def signup(b):
    v = {"first": s(b.get("first"), 60), "last": s(b.get("last"), 60), "email": s(b.get("email"), 120).lower(),
         "phone": "".join(s(b.get("phone"), 20).split()).replace("-", ""), "password": pw(b.get("password"))}
    e = {}
    if not v["first"]: e["first"] = "Enter your first name."
    if not v["last"]: e["last"] = "Enter your last name."
    if not EMAIL.match(v["email"]): e["email"] = EMAIL_MSG
    if not PHONE.match(v["phone"]): e["phone"] = "Enter a valid phone number (9 to 15 digits)."
    if len(v["password"]) < 8: e["password"] = "Password must be at least 8 characters."
    fail_first(e)
    return v


def login(b):
    return s(b.get("email"), 120).lower(), pw(b.get("password"))


def forgot(b):
    return email(b)


def verify_otp(b):
    return email(b), s(b.get("otp"), 6)


def reset_password(b):
    new = pw(b.get("password"))
    if len(new) < 8:
        raise ApiError(400, "Password must be at least 8 characters.")
    return email(b), s(b.get("resetToken"), 100), new


def contact(b):
    v = {"first": s(b.get("first"), 60), "last": s(b.get("last"), 60), "email": s(b.get("email"), 120),
         "phone": s(b.get("phone"), 20), "message": s(b.get("message"), 2000)}
    e = {}
    if not v["first"]: e["first"] = "Enter your first name."
    if not v["last"]: e["last"] = "Enter your last name."
    if not EMAIL.match(v["email"]): e["email"] = EMAIL_MSG
    if not PHONE.match(v["phone"]): e["phone"] = "Enter a valid phone number (9 to 15 digits)."
    if len(v["message"]) < 10: e["message"] = "Write a message of at least 10 characters."
    fail_first(e)
    return v


# ---------- borrower + loan forms --------------------------------------------------------------------------------
STATUS_MAP = {"Low class": "below_middle", "Middle class": "middle", "High class": "high"}   # form label -> model value
OCCUPATIONS = ("worker", "student_working", "student", "employee", "self_employed", "unemployed")
AGREEMENT = re.compile(r"^data:(application/pdf|application/msword|application/vnd\.openxmlformats-officedocument\.wordprocessingml\.document|text/plain|application/octet-stream|image/(png|jpeg|gif|webp))?;base64,[A-Za-z0-9+/=]+$")


def credentials(b, need_password=False):
    """name + Aadhaar + mobile (+ the loan's own password) that identify a borrower / loan."""
    c = {"name": s(b.get("name"), 100), "aadhaar": s(b.get("aadhaar"), 12), "mobile": s(b.get("mobile"), 10), "password": pw(b.get("password"))}
    e = {}
    if not c["name"]: e["name"] = "Enter the borrower name."
    if not AADHAAR.match(c["aadhaar"]): e["aadhaar"] = "Aadhaar number must be exactly 12 digits."
    if not MOBILE.match(c["mobile"]): e["mobile"] = "Mobile number must be exactly 10 digits."
    if need_password and len(c["password"]) < 8: e["password"] = "Password must be at least 8 characters."
    fail_first(e)
    return c


def new_lending(b):
    c = credentials(b, need_password=True)
    d = {**c, "email": s(b.get("email"), 120), "status": b.get("status"), "occupation": b.get("occupation"),
         "age": b.get("age"), "income": b.get("income"), "amount": b.get("amount"), "photo": b.get("photo"),
         "agreement_data": b.get("agreementData"), "agreement_name": s(b.get("agreementName"), 120)}
    e = {}
    if not EMAIL.match(d["email"]): e["email"] = EMAIL_MSG
    if d["status"] not in STATUS_MAP: e["status"] = "Select the borrower status."
    if d["occupation"] not in OCCUPATIONS: e["occupation"] = "Select the borrower occupation."
    if not (is_int(d["age"]) and 18 <= d["age"] <= 100): e["age"] = "Age must be a whole number from 18 to 100."
    if not (is_int(d["income"]) and d["income"] >= 0): e["income"] = "Enter the monthly income (0 or more)."
    if not (is_int(d["amount"]) and d["amount"] > 0): e["amount"] = "Enter a loan amount greater than 0."
    ag = d["agreement_data"]
    if not isinstance(ag, str) or not AGREEMENT.match(ag): e["agreement"] = "That agreement file type is not allowed."
    elif len(ag) > 2.1 * 1024 * 1024: e["agreement"] = "The agreement file must be 1.5 MB or smaller."
    photo_error = image_validation.error_message(d["photo"], allowed=("jpeg",))
    if photo_error: e["photo"] = photo_error
    fail_first(e)
    d["agreement_name"] = re.sub(r"[^\w .()-]", "_", d["agreement_name"]) or "agreement"
    return d


def paying(b):
    v = b.get("paying")
    if not is_int(v) or v <= 0:
        raise ApiError(400, "Enter the amount being paid now (more than 0).")
    return v


def face_check(b):
    out = {"photo": b.get("photo"), "aadhaar": s(b.get("aadhaar"), 12), "mobile": s(b.get("mobile"), 10)}
    out["has_ids"] = bool(AADHAAR.match(out["aadhaar"]) and MOBILE.match(out["mobile"]))
    return out


# ---------- risk prediction input --------------------------------------------------------------------------------
def prediction_input(b):
    """Same fields as the enter-lending form. income and amount are whole paise, like everywhere else."""
    d = {"age": b.get("age"), "occupation": b.get("occupation"), "status": b.get("status"),
         "income": b.get("income"), "amount": b.get("amount")}
    e = {}
    if not (is_int(d["age"]) and 18 <= d["age"] <= 100): e["age"] = "Age must be a whole number from 18 to 100."
    if d["occupation"] not in OCCUPATIONS: e["occupation"] = "Select the borrower occupation."
    if d["status"] not in STATUS_MAP: e["status"] = "Select the borrower status."
    if not (is_int(d["income"]) and d["income"] >= 0): e["income"] = "Enter the monthly income (0 or more)."
    if not (is_int(d["amount"]) and d["amount"] > 0): e["amount"] = "Enter a loan amount greater than 0."
    fail_first(e)
    d["status"] = STATUS_MAP[d["status"]]
    return d
