import re
import os
from flask import Flask, render_template, request, redirect, url_for, jsonify, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash

import spacy

# ---------- load spaCy model (do download before running) ----------
try:
    nlp = spacy.load("en_core_web_sm")
except Exception as e:
    # If model not found, tell the user in runtime
    nlp = None
    print("spaCy model not loaded. Run: python -m spacy download en_core_web_sm")

# ---------- Flask setup ----------
app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET", "dev-secret-change")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///db.sqlite3"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

# ---------- Database models ----------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(300), nullable=False)
    points = db.Column(db.Integer, default=0)
    attempts = db.Column(db.Integer, default=0)
    completed_levels = db.Column(db.String(120), default="")  # comma-separated list

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

    def has_completed(self, level):
        return level.lower() in (self.completed_levels or "").split(",")

    def mark_completed(self, level):
        levels = set((self.completed_levels or "").split(","))
        levels.add(level.lower())
        self.completed_levels = ",".join(l for l in levels if l)
        db.session.commit()

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ---------- Natural-language constraints (developer-editable) ----------
# Write the constraints as plain English. The NLP matcher will parse these.
CONSTRAINTS = {
    "easy": [
        "Password must be at least 6 characters long.",
        "Password must contain at least one digit."
    ],
    "medium": [
        "Password must be at least 8 characters long.",
        "Password must start with a capital letter.",
        "Password must contain at least one digit."
    ],
    "hard": [
        "Password must be at least 12 characters long.",
        "Password must start with a capital letter.",
        "Password must contain at least one lowercase letter.",
        "Password must contain at least one digit.",
        "Password must contain at least one special character (e.g. !@#$%^&*).",
        "Password must not contain sequential digits of length 4 (like 1234).",
        "Password must not contain the username."
    ]
}

POINTS = {"easy": 5, "medium": 10, "hard": 15}

# ---------- NLP-driven validator ----------
def _extract_number_from_doc(doc):
    for token in doc:
        if token.like_num:
            try:
                return int(token.text)
            except:
                pass
    # fallback: find integer with regex
    m = re.search(r'(\d+)', doc.text)
    if m:
        return int(m.group(1))
    return None

def _has_special(password):
    return bool(re.search(r'[!@#\$%\^&\*\-_\+=\[\]\(\)\{\};:\'",.<>\/\?\\|`~]', password))

def _has_sequential_digits(password, seq_len=4):
    digits = re.findall(r'\d', password)
    if len(digits) < seq_len:
        return False
    s = ''.join(digits)
    for i in range(len(s) - seq_len + 1):
        chunk = s[i:i+seq_len]
        try:
            nums = [int(x) for x in chunk]
        except:
            continue
        if all(nums[j] + 1 == nums[j+1] for j in range(len(nums)-1)):
            return True
    return False

def evaluate_constraints_nlp(level, password, username):
    """
    Iterate constraints in order. For each English constraint, parse with spaCy
    and run the matching check. Return (True, message) if all pass, or (False, fail_message)
    for the first failure. fail_message is a readable hint for the player.
    """
    if nlp is None:
        # Defensive: if spaCy not loaded treat as simple fallback using regex rules
        return False, "Server NLP not available (run spaCy model install)."

    rules = CONSTRAINTS.get(level, [])
    for rule in rules:
        doc = nlp(rule.lower())

        # 1) minimum length: look for "at least|minimum" + number + "character"
        if any(tok.lemma_ in ("least","minimum") for tok in doc) and any("char" in tok.text for tok in doc):
            min_len = _extract_number_from_doc(doc)
            if min_len and len(password) < min_len:
                return False, f"It should contain at least {min_len} characters."

        # 2) start with capital / start with uppercase
        if "start" in [t.lemma_ for t in doc] and any("capital" in t.text or "uppercase" in t.text for t in doc):
            if not password or not password[0].isupper():
                return False, "It should start with a capital letter."

        # 3) uppercase / lowercase presence
        if any("uppercase" in t.text or "capital" in t.text for t in doc) and "start" not in [t.lemma_ for t in doc]:
            if not any(c.isupper() for c in password):
                return False, "It should contain at least one uppercase letter."
        if any("lowercase" in t.text or "small" in t.text for t in doc):
            if not any(c.islower() for c in password):
                return False, "It should include at least one lowercase letter."

        # 4) digit / number presence
        if any(t.lemma_ in ("digit","number","numeric") or "digit" in t.text for t in doc):
            if not any(c.isdigit() for c in password):
                return False, "It should include at least one digit."

        # 5) special character
        if any("special" in t.text or "symbol" in t.text for t in doc):
            if not _has_special(password):
                return False, "It should include at least one special character (e.g. !@#$%)."

        # 6) not contain spaces
        if any("space" in t.text or "whitespace" in t.text for t in doc) and any(tok.lemma_ in ("not","no") for tok in doc):
            if " " in password:
                return False, "It must not contain spaces."

        # 7) sequential digits (like 1234)
        if any("sequential" in t.text and "digit" in t.text for t in doc) or ("1234" in rule):
            if _has_sequential_digits(password, seq_len=4):
                return False, "It must not contain sequential digits (like 1234)."

        # 8) must not contain username
        if "username" in [t.text for t in doc] and any(tok.lemma_ in ("not","no") for tok in doc):
            if username and username.lower() in password.lower():
                return False, "It must not contain your username."

        # 9) fallback: "must be" + something numeric -> treat as min length
        if "must" in [t.lemma_ for t in doc] and any("char" in t.text for t in doc):
            min_len = _extract_number_from_doc(doc)
            if min_len and len(password) < min_len:
                return False, f"It should contain at least {min_len} characters."

        # If a rule is unrecognized by above handlers, we skip it (safe choice).
        # Optionally you can log unrecognized rules for future expansion.

    # all passed
    return True, "The spirits accept your password — conjuring successful!"

# ---------- Flask routes ----------
@app.route("/")
def home():
    return redirect(url_for("login"))

@app.route("/signup", methods=["GET","POST"])
def signup():
    from flask import render_template
    if request.method == "POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","")
        if not username or not password:
            flash("Provide both username and password.", "error")
            return redirect(url_for("signup"))
        if User.query.filter_by(username=username).first():
            flash("Username already exists.", "error")
            return redirect(url_for("signup"))
        u = User(username=username)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        login_user(u)
        flash("Account created. Welcome to the Conjurer's Vault!", "success")
        return redirect(url_for("difficulty"))
    return render_template("signup.html")

@app.route("/login", methods=["GET","POST"])
def login():
    from flask import render_template
    if request.method == "POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","")
        user = User.query.filter_by(username=username).first()
        if not user or not user.check_password(password):
            flash("Invalid credentials.", "error")
            return redirect(url_for("login"))
        login_user(user)
        flash("Logged in.", "success")
        return redirect(url_for("difficulty"))
    return render_template("login.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("Logged out.", "success")
    return redirect(url_for("login"))

@app.route("/difficulty")
@login_required
def difficulty():
    from flask import render_template
    return render_template("difficulty.html", points=current_user.points, attempts=current_user.attempts, username=current_user.username)

@app.route("/play/<level>")
@login_required
def play(level):
    from flask import render_template
    level = level.lower()
    if level not in CONSTRAINTS:
        flash("Unknown difficulty.", "error")
        return redirect(url_for("difficulty"))
    if current_user.has_completed(level):
        flash(f"You have already completed the {level.capitalize()} question. You cannot replay it.", "error")
        return redirect(url_for("difficulty"))
    return render_template("game.html", level=level.capitalize())

@app.route("/api/check", methods=["POST"])
@login_required
def api_check():
    data = request.get_json() or {}
    password = data.get("password","")
    level = (data.get("level") or "").lower()
    if level not in CONSTRAINTS:
        return jsonify({"ok": False, "msg": "Invalid level."}), 400

    # update attempt count in DB
    current_user.attempts = (current_user.attempts or 0) + 1
    db.session.commit()

    # Prevent replaying completed level
    if current_user.has_completed(level):
        return jsonify({"ok": False, "msg": "You have already completed this question.", "attempts": current_user.attempts}), 403

    passed, message = evaluate_constraints_nlp(level, password, current_user.username)
    response = {"ok": True, "passed": bool(passed), "message": message, "attempts": current_user.attempts}

    if passed:
        # award points
        pts = POINTS.get(level, 0)
        current_user.points = (current_user.points or 0) + pts
        current_user.mark_completed(level)
        db.session.commit()
        response["points_awarded"] = pts
        response["total_points"] = current_user.points

    return jsonify(response)

# ---------- CLI helper ----------
@app.cli.command("initdb")
def initdb():
    db.create_all()
    print("Database created (db.sqlite3).")

# ---------- startup ----------
if __name__ == "__main__":
    db.create_all()
    app.run(debug=True)
