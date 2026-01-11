from flask import Flask, render_template, request, redirect, session, g
import sqlite3, requests
from datetime import datetime
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "jokegram-secret"

# ---------------- DATABASE ----------------
DATABASE = "jokes.db"


def init_db():
    """Initialize database with required tables (run once at startup)."""
    with sqlite3.connect(DATABASE) as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY,
                username TEXT,
                password TEXT
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS posts(
                id INTEGER PRIMARY KEY,
                user TEXT,
                type TEXT,
                setup TEXT,
                punchline TEXT,
                image TEXT,
                likes INTEGER,
                created_at TEXT
            )
            """
        )

        # Simple migration for older databases: ensure all expected columns exist
        cols = {row[1] for row in db.execute("PRAGMA table_info(posts)")}  # row[1] is column name
        if "type" not in cols:
            db.execute('ALTER TABLE posts ADD COLUMN type TEXT DEFAULT "text"')
        if "image" not in cols:
            db.execute("ALTER TABLE posts ADD COLUMN image TEXT")
        if "likes" not in cols:
            db.execute("ALTER TABLE posts ADD COLUMN likes INTEGER DEFAULT 0")
        if "created_at" not in cols:
            db.execute("ALTER TABLE posts ADD COLUMN created_at TEXT")

        db.commit()


def get_db():
    """Get a per-request database connection stored on flask.g."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


init_db()


# ---------------- HELPERS ----------------
def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user" not in session:
            return redirect("/login")
        return view(*args, **kwargs)

    return wrapped_view


def current_user():
    return session.get("user")


# ---------------- APIs (external) ----------------
def get_random_joke():
    try:
        resp = requests.get(
            "https://official-joke-api.appspot.com/random_joke", timeout=5
        )
        resp.raise_for_status()
        return resp.json()
    except Exception:
        # Fallback joke if API is unavailable
        return {"setup": "Why did the API fail?", "punchline": "Because it had no jokes!"}


def get_random_meme():
    try:
        resp = requests.get("https://meme-api.com/gimme", timeout=5)
        resp.raise_for_status()
        data = resp.json()
        # Return both title (caption) and image URL
        return {
            "title": data.get("title", ""),
            "url": data.get("url", ""),
        }
    except Exception:
        # Fallback to an empty meme structure
        return {"title": "", "url": ""}


# ---------------- AUTH ----------------
@app.route("/", methods=["GET","POST"])
@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

        if user and check_password_hash(user["password"], password):
            session["user"] = username
            # Store session start time - feed will only show posts created after this
            session["session_start"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return redirect("/feed")

        # invalid login: fall through to form again (optionally show message)
        return render_template("login.html", error="Invalid username or password")

    return render_template("login.html")

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            return render_template(
                "register.html", error="Username and password are required"
            )

        db = get_db()
        existing = db.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()
        if existing:
            return render_template(
                "register.html", error="Username already taken, please choose another"
            )

        hashed = generate_password_hash(password)
        db.execute(
            "INSERT INTO users (username, password) VALUES (?, ?)",
            (username, hashed),
        )
        db.commit()
        return redirect("/login")

    return render_template("register.html")

# ---------------- FEED ----------------
@app.route("/feed")
@login_required
def feed():
    user = current_user()
    db = get_db()
    # Show only posts created AFTER the current session started (during this login)
    # If session_start is not set (old session), set it now and show empty feed
    if "session_start" not in session:
        session["session_start"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        posts = []
    else:
        session_start = session["session_start"]
        posts = db.execute(
            "SELECT * FROM posts WHERE user = ? AND created_at > ? ORDER BY id DESC",
            (user, session_start),
        ).fetchall()
    return render_template("feed.html", posts=posts)


# ---------------- CREATE ----------------
@app.route("/new")
@login_required
def new():
    return render_template("post.html")


@app.route("/post", methods=["POST"])
@login_required
def post():
    t = request.form.get("type", "").strip()
    setup = request.form.get("setup", "").strip()
    punch = request.form.get("punchline", "").strip()
    img = request.form.get("image")
    time = datetime.now().strftime("%Y-%m-%d %H:%M")

    db = get_db()
    db.execute(
        """
        INSERT INTO posts (user, type, setup, punchline, image, likes, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (current_user(), t, setup, punch, img, time),
    )
    db.commit()
    return redirect("/feed")


# ---------------- AUTO ----------------
@app.route("/auto-text")
@login_required
def auto_text():
    """Create a text-only joke post from the joke API."""
    j = get_random_joke()
    time = datetime.now().strftime("%Y-%m-%d %H:%M")

    db = get_db()
    db.execute(
        """
        INSERT INTO posts (user, type, setup, punchline, image, likes, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (current_user(), "text", j.get("setup", ""), j.get("punchline", ""), None, time),
    )
    db.commit()
    return redirect("/feed")


@app.route("/auto-meme")
@login_required
def auto_meme():
    """Create a meme post from the meme API (image + caption)."""
    meme = get_random_meme()
    time = datetime.now().strftime("%Y-%m-%d %H:%M")

    db = get_db()
    db.execute(
        """
        INSERT INTO posts (user, type, setup, punchline, image, likes, created_at)
        VALUES (?, ?, ?, ?, ?, 0, ?)
        """,
        (current_user(), "meme", meme.get("title", ""), "", meme.get("url", ""), time),
    )
    db.commit()
    return redirect("/feed")


# ---------------- LIKE ----------------
@app.route("/like/<int:id>")
@login_required
def like(id):
    db = get_db()
    db.execute("UPDATE posts SET likes=likes+1 WHERE id=?", (id,))
    db.commit()
    return redirect("/feed")


# ---------------- HISTORY ----------------
@app.route("/history")
@login_required
def history():
    user = current_user()
    date = request.args.get("date")
    db = get_db()
    
    # Get session start time - history shows posts created BEFORE this session
    session_start = session.get("session_start")
    if not session_start:
        # If no session_start, show all posts (fallback)
        session_start = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if date:
        # Filter by specific date chosen by the user
        posts = db.execute(
            "SELECT * FROM posts WHERE user=? AND date(created_at) = ? ORDER BY id DESC",
            (user, date),
        ).fetchall()
    else:
        # By default, show all posts created BEFORE the current session started
        posts = db.execute(
            "SELECT * FROM posts WHERE user=? AND created_at < ? ORDER BY id DESC",
            (user, session_start),
        ).fetchall()
    return render_template("history.html", posts=posts)

if __name__=="__main__":
    app.run(debug=True)
