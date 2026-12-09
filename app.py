import os
import json
import secrets
import sqlite3
import hmac
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from contextlib import contextmanager
from flask import Flask, request, session, jsonify, render_template, abort

from catalog import MAIN, EXTRAS, SERVICES, quote
BRANCHES = {"marx": "Карла Маркса, 90", "krasrab": "Красноярский рабочий, 118"}
ACTIVE = ("new", "confirmed")
TRANSITIONS = {"new": {"confirmed", "rejected"}, "confirmed": {"completed", "rejected"}}

def create_app(config=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=os.getenv("BARBER_SECRET"), DATABASE=os.getenv("BARBER_DB", "barber.sqlite3"),
                      ADMIN_PASSWORD=os.getenv("BARBER_ADMIN_PASSWORD"), DAILY_CAPACITY=int(os.getenv("BARBER_DAILY_CAPACITY", "1")),
                      TZ=os.getenv("BARBER_TZ", "Asia/Krasnoyarsk"), SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_SECURE=os.getenv("BARBER_HTTPS") == "1",
                      MAX_CONTENT_LENGTH=16384, MASTERS=json.loads(os.getenv("BARBER_MASTERS", "{}")), DEMO_MASTERS=os.getenv("BARBER_DEMO_MASTERS","1")=="1")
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
        cols={r["name"] for r in c.execute("PRAGMA table_info(bookings)")}
        for col,definition in (("extras_json","TEXT NOT NULL DEFAULT '[]'"),("total","INTEGER"),("from_price","INTEGER"),("requested_barber","INTEGER")):
            if col not in cols: c.execute(f"ALTER TABLE bookings ADD COLUMN {col} {definition}")

    def branch_value(value):
        if not isinstance(value,str) or value not in BRANCHES:
            abort(400,"Выберите филиал")
        return value

    def masters(branch):
        items = app.config["MASTERS"].get(branch, [])
        if not items and app.config["DEMO_MASTERS"]:
            items=[{"id": -1 if branch=="marx" else -2,"name":"Тестовый мастер","demo":True}]
        return [{"id": x["id"], "name": x["name"], "demo": bool(x.get("demo",False))} for x in items]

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

    def candidates(c,d,branch,barber=None,duration=60):
        if c.execute("SELECT 1 FROM branch_blocks WHERE branch=? AND date=?", (branch,d)).fetchone():
            return []
        ids=[m["id"] for m in masters(branch) if barber is None or m["id"]==barber]
        # Also protect shared masters across branches, including a master's first booking here.
        bookings=list(c.execute("SELECT branch,barber_id,start_minute,duration_minutes FROM bookings WHERE date=? AND status IN ('new','confirmed')",(d,)))
        now=datetime.now(ZoneInfo(app.config["TZ"]))
        slots=[]
        for start in range(540,1260-duration+1,30):
            if d==now.date().isoformat() and start<=now.hour*60+now.minute:
                continue
            available=[]
            for mid in ids:
                conflict=False
                for r in bookings:
                    if r["barber_id"]!=mid and not (r["branch"]==branch and r["barber_id"] is None):
                        continue
                    if r["start_minute"] is None or (start<r["start_minute"]+r["duration_minutes"] and start+duration>r["start_minute"]):
                        conflict=True
                        break
                if not conflict: available.append(mid)
            if available: slots.append({"start":start,"masters":available})
        return slots

    def barber_value(branch,value):
        if value is None or value=="": return None
        if type(value) is not int or value not in {x["id"] for x in masters(branch)}:
            abort(400,"Мастер недоступен в этом филиале")
        return value

    def order_quote(p):
        try: return quote(p.get("service"),p.get("extras",[]))
        except ValueError as e: abort(400,str(e))

    def public_slots(c,d,branch,barber,duration):
        return [{"start":s["start"],"count":len(s["masters"])} for s in candidates(c,d,branch,barber,duration)]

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
            return jsonify([{"date": d, "remaining": len(candidates(c,d,branch))} for d in dates])

    @app.get("/api/catalog")
    def catalog():
        return jsonify(main=MAIN,extras=EXTRAS)

    @app.get("/api/slots")
    def slots():
        branch=branch_value(request.args.get("branch"))
        d=date_value(request.args.get("date"))
        raw=request.args.get("barber","")
        try: barber=barber_value(branch,int(raw) if raw else None)
        except ValueError: abort(400,"Некорректный мастер")
        with db() as c:
            return jsonify(public_slots(c,d,branch,barber,60))

    @app.post("/api/quote")
    def estimate():
        p=payload()
        q=order_quote(p)
        branch=branch_value(p.get("branch"))
        d=date_value(p.get("date"))
        barber=barber_value(branch,p.get("barber_id"))
        with db() as c:
            q["slots"]=public_slots(c,d,branch,barber,q["duration_minutes"])
        return jsonify(q)

    @app.post("/api/bookings")
    def booking():
        p=payload()
        d=date_value(p.get("date"))
        branch=branch_value(p.get("branch"))
        barber=barber_value(branch,p.get("barber_id"))
        q=order_quote(p)
        start=p.get("start_minute")
        if type(start) is not int or start%30 or not 540<=start<=1200:
            abort(400,"Выберите время")
        name,comment=text_value(p,"name",80),text_value(p,"comment",500,False)
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            match=next((x for x in candidates(c,d,branch,barber,q["duration_minutes"]) if x["start"]==start),None)
            if not match: abort(409,"Это окно уже недоступно для выбранных услуг. Выберите другое время.")
            # Deterministic assignment: least booked eligible master, then stable ID.
            def load(mid):
                return c.execute("SELECT COALESCE(SUM(duration_minutes),0) FROM bookings WHERE date=? AND barber_id=? AND status IN ('new','confirmed')",(d,mid)).fetchone()[0],mid
            assigned=min(match["masters"],key=load)
            i=c.execute("INSERT INTO bookings(owner,date,service,name,comment,branch,barber_id,requested_barber,start_minute,duration_minutes,extras_json,total,from_price) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(owner(),d,p["service"],name,comment,branch,assigned,barber,start,q["duration_minutes"],json.dumps(p.get("extras",[])),q["total"],int(q["from_price"]))).lastrowid
        return jsonify(id=i,status="new",barber_id=assigned,total=q["total"],duration_minutes=q["duration_minutes"]),201

    @app.get("/api/bookings")
    def mine():
        with db() as c:
            return jsonify(rows(c,"SELECT id,date,service,status,duration_minutes,branch,barber_id,requested_barber,start_minute,extras_json,total,from_price FROM bookings WHERE owner=? ORDER BY date DESC,id DESC",(owner(),)))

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
            return jsonify(bookings=rows(c,"SELECT * FROM bookings ORDER BY date,start_minute,id"),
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
