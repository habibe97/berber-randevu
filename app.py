from flask import Flask, render_template, request, redirect, session, jsonify
from urllib.parse import quote
from datetime import datetime
import sqlite3
import os

# ---------- APP ----------
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "fallback-secret-key")

# ---------- ADMIN ----------
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "1234"

# ---------- DB INIT ----------


def init_db():
    con = sqlite3.connect("database.db")
    cur = con.cursor()

    # randevular
    cur.execute("""
    CREATE TABLE IF NOT EXISTS appointments (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT,
      phone TEXT,
      date TEXT,
      time TEXT,
      status TEXT DEFAULT 'pending'
    )
    """)

    # ayarlar
    cur.execute("""
    CREATE TABLE IF NOT EXISTS settings (
      key TEXT PRIMARY KEY,
      value TEXT
    )
    """)

    # varsayılan günlük limit
    cur.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('daily_limit', '10')"
    )

    con.commit()
    con.close()


def db():
    return sqlite3.connect("database.db")


init_db()

# ---------- CACHE ENGELİ ----------


@app.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store"
    return response

# ---------- AYAR OKU ----------


def get_daily_limit():
    con = db()
    cur = con.cursor()
    cur.execute("SELECT value FROM settings WHERE key='daily_limit'")
    limit = int(cur.fetchone()[0])
    con.close()
    return limit

# ---------- YARDIMCI ----------


def sonraki_bos_saat(date, time):
    con = db()
    cur = con.cursor()
    cur.execute(
        "SELECT time FROM appointments WHERE date=? AND status!='rejected' ORDER BY time",
        (date,)
    )
    dolu = [r[0] for r in cur.fetchall()]
    con.close()

    saatler = [f"{h:02d}:00" for h in range(9, 20)]
    for s in saatler:
        if s > time and s not in dolu:
            return s
    return None

# ---------- ANA SAYFA ----------


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        name = request.form["name"]
        phone = request.form["phone"]
        date = request.form["date"]
        time = request.form["time"]

        selected_date = datetime.strptime(date, "%Y-%m-%d").date()
        today = datetime.now().date()

        if selected_date < today:
            return render_template("dolu.html", past_date=True)

        if selected_date.weekday() == 6:
            return render_template("dolu.html", sunday_closed=True)

        if time < "09:00" or time > "19:00":
            return render_template("dolu.html", work_hours=True)

        con = db()
        cur = con.cursor()

        daily_limit = get_daily_limit()
        cur.execute(
            "SELECT COUNT(*) FROM appointments WHERE date=? AND status='approved'",
            (date,)
        )
        if cur.fetchone()[0] >= daily_limit:
            con.close()
            return render_template("dolu.html", day_full=True)

        cur.execute(
            "SELECT id FROM appointments WHERE phone=? AND date=? AND status!='rejected'",
            (phone, date)
        )
        if cur.fetchone():
            con.close()
            return render_template("dolu.html", phone_block=True)

        cur.execute(
            "SELECT id FROM appointments WHERE date=? AND time=? AND status!='rejected'",
            (date, time)
        )
        if cur.fetchone():
            con.close()
            next_time = sonraki_bos_saat(date, time)
            return render_template("dolu.html", next_time=next_time)

        cur.execute(
            "INSERT INTO appointments (name, phone, date, time, status) VALUES (?,?,?,?,?)",
            (name, phone, date, time, "pending")
        )
        con.commit()
        con.close()

        return render_template("pending.html")

    return render_template("index.html")

# ---------- DOLU SAATLER ----------


@app.route("/dolu_saatler")
def dolu_saatler():
    date = request.args.get("date")
    con = db()
    cur = con.cursor()
    cur.execute(
        "SELECT time FROM appointments WHERE date=? AND status!='rejected'",
        (date,)
    )
    saatler = [r[0] for r in cur.fetchall()]
    con.close()
    return jsonify(saatler)

# ---------- LOGIN ----------


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form["username"] == ADMIN_USERNAME and request.form["password"] == ADMIN_PASSWORD:
            session["admin"] = True
            return redirect("/admin")
        return "Hatalı giriş"
    return render_template("login.html")

# ---------- ADMIN ----------


@app.route("/admin", methods=["GET", "POST"])
def admin():
    if not session.get("admin"):
        return redirect("/login")

    con = db()
    cur = con.cursor()

    if request.method == "POST":
        new_limit = request.form["daily_limit"]
        cur.execute(
            "UPDATE settings SET value=? WHERE key='daily_limit'",
            (new_limit,)
        )
        con.commit()

    cur.execute("SELECT * FROM appointments ORDER BY date, time")
    data = cur.fetchall()

    cur.execute("SELECT value FROM settings WHERE key='daily_limit'")
    daily_limit = cur.fetchone()[0]

    con.close()
    return render_template("admin.html", data=data, daily_limit=daily_limit)

# ---------- ONAY ----------


@app.route("/approve/<int:id>")
def approve(id):
    if not session.get("admin"):
        return redirect("/login")

    con = db()
    cur = con.cursor()
    cur.execute(
        "SELECT name, phone, date, time FROM appointments WHERE id=?", (id,))
    r = cur.fetchone()

    if not r:
        con.close()
        return redirect("/admin")

    cur.execute("UPDATE appointments SET status='approved' WHERE id=?", (id,))
    con.commit()
    con.close()

    mesaj = quote(f"""
✂️ Randevunuz Onaylandı!

📅 Tarih: {r[2]}
⏰ Saat: {r[3]}

🟢 Lütfen 5 dakika önce geliniz.
Görüşmek üzere 🙌
""")

    return redirect(f"https://wa.me/{r[1]}?text={mesaj}")

# ---------- RED ----------


@app.route("/reject/<int:id>")
def reject(id):
    if not session.get("admin"):
        return redirect("/login")

    con = db()
    cur = con.cursor()
    cur.execute("SELECT phone FROM appointments WHERE id=?", (id,))
    r = cur.fetchone()

    if not r:
        con.close()
        return redirect("/admin")

    cur.execute("UPDATE appointments SET status='rejected' WHERE id=?", (id,))
    con.commit()
    con.close()

    mesaj = quote(
        "❌ Üzgünüz, seçtiğiniz saat uygun değil.\nLütfen farklı bir saat seçerek tekrar deneyin."
    )

    return redirect(f"https://wa.me/{r[0]}?text={mesaj}")

# ---------- SİL ----------


@app.route("/delete/<int:id>")
def delete(id):
    if not session.get("admin"):
        return redirect("/login")

    con = db()
    cur = con.cursor()
    cur.execute("DELETE FROM appointments WHERE id=?", (id,))
    con.commit()
    con.close()
    return redirect("/admin")

# ---------- LOGOUT ----------


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")


# ---------- RUN ----------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
