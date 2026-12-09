import os
import json
import secrets
import sqlite3
import hmac
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from contextlib import contextmanager
from flask import Flask, request, session, jsonify, render_template, abort

SERVICES = {"haircut": "Мужская стрижка", "haircut_beard": "Стрижка + борода"}
BRANCHES = {"marx": "Карла Маркса, 90", "krasrab": "Красноярский рабочий, 118"}
ACTIVE = ("new", "confirmed")
TRANSITIONS = {"new": {"confirmed", "rejected"}, "confirmed": {"completed", "rejected"}}

def create_app(config=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=os.getenv("BARBER_SECRET"), DATABASE=os.getenv("BARBER_DB", "barber.sqlite3"),
                      ADMIN_PASSWORD=os.getenv("BARBER_ADMIN_PASSWORD"), DAILY_CAPACITY=int(os.getenv("BARBER_DAILY_CAPACITY", "1")),
                      TZ=os.getenv("BARBER_TZ", "Asia/Krasnoyarsk"), SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_SECURE=os.getenv("BARBER_HTTPS") == "1",
                      MAX_CONTENT_LENGTH=16384, MASTERS=json.loads(os.getenv("BARBER_MASTERS", "{}")))
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"] or not app.config["ADMIN_PASSWORD"] or app.config["DAILY_CAPACITY"] < 1:
        raise RuntimeError("Set BARBER_SECRET and BARBER_ADMIN_PASSWORD and a positive capacity")

    @contextmanager
    def db():
        conn = sqlite3.connect(app.config["DATABASE"], timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS bookings (
          id INTEGER PRIMARY KEY, owner TEXT NOT NULL, date TEXT NOT NULL, service TEXT NOT NULL,
          name TEXT NOT NULL, comment TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
          duration_minutes INTEGER NOT NULL DEFAULT 60, start_minute INTEGER, barber_id INTEGER
        );
        CREATE INDEX IF NOT EXISTS bookings_date_status ON bookings(date,status);
        CREATE TABLE IF NOT EXISTS blocks (date TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, sender TEXT NOT NULL, text TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, rating INTEGER NOT NULL, text TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 0);
        """)

        # Migrate existing demo records without deleting them.
        if "branch" not in {r["name"] for r in c.execute("PRAGMA table_info(bookings)")}:
            c.execute("ALTER TABLE bookings ADD COLUMN branch TEXT NOT NULL DEFAULT 'marx'")
        c.execute("CREATE INDEX IF NOT EXISTS bookings_branch_date ON bookings(branch,date,status)")
        c.execute("CREATE TABLE IF NOT EXISTS branch_blocks (branch TEXT NOT NULL, date TEXT NOT NULL, PRIMARY KEY(branch,date))")
        c.execute("INSERT OR IGNORE INTO branch_blocks SELECT 'marx',date FROM blocks")
        c.execute("INSERT OR IGNORE INTO branch_blocks SELECT 'krasrab',date FROM blocks")
        c.execute("DELETE FROM blocks")

    def branch_value(value):
        if not isinstance(value,str) or value not in BRANCHES:
            abort(400,"Выберите филиал")
        return value

    def masters(branch):
        items = app.config["MASTERS"].get(branch, [])
        return [{"id": x["id"], "name": x["name"]} for x in items]

    def today():
        return datetime.now(ZoneInfo(app.config["TZ"])).date()

    def owner():
        if "owner" not in session:
            session["owner"] = secrets.token_urlsafe(24)
        return session["owner"]

    def csrf():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    def date_value(value):
        try:
            d = datetime.strptime(value, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            abort(400, "Некорректная дата")
        if d.isoformat() != value or not today() <= d < today() + timedelta(days=150):
            abort(400, "Дата вне периода записи")
        return value

    def text_value(p, key, limit, required=True):
        v = p.get(key, "")
        if not isinstance(v, str) or len(v) > limit or (required and not v.strip()):
            abort(400, "Проверьте поле " + key)
        return v.strip()

    def payload():
        p = request.get_json(silent=True)
        if not isinstance(p, dict):
            abort(400, "Ожидается JSON")
        return p

    def admin():
        if not session.get("admin"):
            abort(403, "Требуется вход администратора")

    def remaining(c, d, branch):
        if c.execute("SELECT 1 FROM branch_blocks WHERE branch=? AND date=?", (branch,d)).fetchone():
            return 0
        count = c.execute("SELECT COUNT(*) FROM bookings WHERE branch=? AND date=? AND status IN ('new','confirmed')", (branch,d)).fetchone()[0]
        return max(0, app.config["DAILY_CAPACITY"] - count)

    def rows(c, sql, args=()):
        return [dict(r) for r in c.execute(sql, args)]

    @app.before_request
    def protect():
        if request.method == "POST":
            supplied = request.headers.get("X-CSRF-Token", "")
            if not session.get("csrf") or not hmac.compare_digest(supplied, session["csrf"]):
                abort(403, "Обновите страницу")

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(409)
    def error(e):
        return jsonify(error=e.description), e.code

    @app.after_request
    def headers(r):
        r.headers["Cache-Control"] = "no-store"
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return r

    @app.get("/")
    def home():
        owner()
        return render_template("index.html", csrf=csrf())

    @app.get("/api/branches")
    def branches():
        return jsonify([{"id": k, "name": v, "masters": masters(k)} for k,v in BRANCHES.items()])

    @app.get("/api/calendar")
    def calendar():
        branch = branch_value(request.args.get("branch","marx"))
        with db() as c:
            dates = [(today() + timedelta(days=i)).isoformat() for i in range(150)]
            return jsonify([{"date": d, "remaining": remaining(c, d, branch)} for d in dates])

    @app.post("/api/bookings")
    def booking():
        p = payload()
        d = date_value(p.get("date"))
        branch = branch_value(p.get("branch"))
        barber = p.get("barber_id")
        if barber is not None and (type(barber) is not int or barber not in {x["id"] for x in masters(branch)}):
            abort(400,"Мастер недоступен в этом филиале")
        service = p.get("service")
        if not isinstance(service, str) or service not in SERVICES:
            abort(400, "Выберите услугу")
        name, comment = text_value(p,"name",80), text_value(p,"comment",500,False)
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            if not remaining(c,d,branch):
                abort(409, "День уже занят")
            i = c.execute("INSERT INTO bookings(owner,date,service,name,comment,branch,barber_id) VALUES(?,?,?,?,?,?,?)",
                          (owner(),d,service,name,comment,branch,barber)).lastrowid
        return jsonify(id=i, status="new"), 201

    @app.get("/api/bookings")
    def mine():
        with db() as c:
            return jsonify(rows(c,"SELECT id,date,service,status,duration_minutes,branch,barber_id FROM bookings WHERE owner=? ORDER BY date DESC,id DESC",(owner(),)))

    @app.post("/api/bookings/<int:i>/cancel")
    def cancel(i):
        with db() as c:
            changed = c.execute("UPDATE bookings SET status='cancelled' WHERE id=? AND owner=? AND status IN ('new','confirmed')",(i,owner())).rowcount
            if not changed:
                abort(409,"Нельзя отменить запись")
        return jsonify(ok=True)

    @app.route("/api/chat", methods=["GET","POST"])
    def chat():
        with db() as c:
            if request.method == "POST":
                c.execute("INSERT INTO messages(owner,sender,text) VALUES(?,'client',?)",(owner(),text_value(payload(),"text",1000)))
                return jsonify(ok=True)
            return jsonify(rows(c,"SELECT sender,text FROM messages WHERE owner=? ORDER BY id",(owner(),)))

    @app.route("/api/reviews", methods=["GET","POST"])
    def reviews():
        with db() as c:
            if request.method == "POST":
                p=payload()
                try: rating=int(p.get("rating"))
                except (TypeError,ValueError): abort(400,"Некорректная оценка")
                if not 1<=rating<=5: abort(400,"Некорректная оценка")
                if not c.execute("SELECT 1 FROM bookings WHERE owner=? AND status='completed'",(owner(),)).fetchone():
                    abort(403,"Отзыв доступен после завершённого визита")
                c.execute("INSERT INTO reviews(owner,rating,text) VALUES(?,?,?)",(owner(),rating,text_value(p,"text",1000)))
                return jsonify(ok=True)
            return jsonify(rows(c,"SELECT rating,text FROM reviews WHERE approved=1 ORDER BY id DESC"))

    @app.post("/api/admin/login")
    def login():
        password=text_value(payload(),"password",512)
        if not hmac.compare_digest(password.encode(),app.config["ADMIN_PASSWORD"].encode()):
            abort(403,"Неверный пароль")
        session["admin"]=True
        return jsonify(ok=True)

    @app.post("/api/admin/logout")
    def logout():
        session.pop("admin",None)
        return jsonify(ok=True)

    @app.get("/api/admin")
    def dashboard():
        admin()
        with db() as c:
            return jsonify(bookings=rows(c,"SELECT * FROM bookings ORDER BY date,id"),
                           messages=rows(c,"SELECT * FROM messages ORDER BY id"),
                           reviews=rows(c,"SELECT id,rating,text,approved FROM reviews ORDER BY id DESC"))

    @app.post("/api/admin/bookings/<int:i>")
    def transition(i):
        admin()
        target=payload().get("status")
        if not isinstance(target,str): abort(400,"Некорректный статус")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            r=c.execute("SELECT status FROM bookings WHERE id=?",(i,)).fetchone()
            if not r or target not in TRANSITIONS.get(r["status"],set()):
                abort(409,"Недопустимый переход")
            c.execute("UPDATE bookings SET status=? WHERE id=?",(target,i))
        return jsonify(ok=True)

    @app.post("/api/admin/blocks")
    def block():
        admin()
        p=payload(); d=date_value(p.get("date")); branch=branch_value(p.get("branch"))
        with db() as c:
            if p.get("blocked")=="1":
                c.execute("INSERT OR IGNORE INTO branch_blocks VALUES(?,?)",(branch,d))
            elif p.get("blocked")=="0":
                c.execute("DELETE FROM branch_blocks WHERE branch=? AND date=?",(branch,d))
            else: abort(400,"Некорректное действие")
        return jsonify(ok=True)

    @app.post("/api/admin/reply")
    def reply():
        admin()
        p=payload(); recipient=text_value(p,"owner",100)
        with db() as c:
            if not c.execute("SELECT 1 FROM messages WHERE owner=?",(recipient,)).fetchone():
                abort(404,"Диалог не найден")
            c.execute("INSERT INTO messages(owner,sender,text) VALUES(?,'admin',?)",(recipient,text_value(p,"text",1000)))
        return jsonify(ok=True)

    @app.post("/api/admin/reviews/<int:i>")
    def moderate(i):
        admin()
        approved=payload().get("approved")
        if not isinstance(approved,bool): abort(400,"Некорректное действие")
        with db() as c:
            c.execute("UPDATE reviews SET approved=? WHERE id=?",(int(approved),i))
        return jsonify(ok=True)
    return app

if __name__ == "__main__":
    create_app().run(host="127.0.0.1",port=8000)
