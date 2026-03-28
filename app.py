import os
from functools import wraps
from datetime import timedelta
import uuid

from flask import Flask, render_template, request, redirect, url_for, flash, session, abort
from werkzeug.security import generate_password_hash, check_password_hash
import mysql.connector

from db import get_conn

app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = os.getenv("SECRET_KEY", "dev-secret")
app.permanent_session_lifetime = timedelta(days=14)


# -----------------------------
# DB helpers
# -----------------------------
def q_all(sql, params=None):
    conn = get_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute(sql, params or ())
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows


def q_one(sql, params=None):
    rows = q_all(sql, params)
    return rows[0] if rows else None


def exec_sql(sql, params=None):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(sql, params or ())
    conn.commit()
    cur.close()
    conn.close()


def exec_tx(statements):
    conn = get_conn()
    cur = conn.cursor()
    try:
        conn.start_transaction()
        for sql, params in statements:
            cur.execute(sql, params or ())
        conn.commit()
        return True, None
    except mysql.connector.Error as e:
        conn.rollback()
        return False, str(e)
    finally:
        cur.close()
        conn.close()


# ============================================================
# Compatibility patches (safe)
# ============================================================
def _column_exists(table_name: str, column_name: str) -> bool:
    row = q_one("""
        SELECT 1 AS x
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
        LIMIT 1
    """, (table_name, column_name))
    return bool(row)


def _table_exists(table_name: str) -> bool:
    row = q_one("""
        SELECT 1 AS x
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = %s
        LIMIT 1
    """, (table_name,))
    return bool(row)


def ensure_schema_compat():
    # Ensure custorder.total_amount exists
    if _table_exists("custorder") and (not _column_exists("custorder", "total_amount")):
        try:
            exec_sql("ALTER TABLE custorder ADD COLUMN total_amount DECIMAL(10,2) NOT NULL DEFAULT 0;")
        except mysql.connector.Error:
            pass

    # Ensure rating has customer_id + van_id (because templates use them)
    if _table_exists("rating"):
        if not _column_exists("rating", "customer_id"):
            try:
                exec_sql("ALTER TABLE rating ADD COLUMN customer_id VARCHAR(50) NOT NULL;")
            except mysql.connector.Error:
                pass
        if not _column_exists("rating", "van_id"):
            try:
                exec_sql("ALTER TABLE rating ADD COLUMN van_id VARCHAR(50) NOT NULL;")
            except mysql.connector.Error:
                pass


@app.before_request
def _ensure_schema_once():
    if not getattr(app, "_schema_checked", False):
        try:
            ensure_schema_compat()
        except Exception:
            pass
        app._schema_checked = True


# -----------------------------
# Auth helpers
# -----------------------------
def get_current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return q_one("""
        SELECT user_id, person_id, role, login_email, is_active
        FROM appuser
        WHERE user_id=%s
    """, (uid,))


def is_valid_email(email: str) -> bool:
    if not email:
        return False
    email = email.strip()
    return ("@" in email) and (" " not in email) and (len(email) <= 120)


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        u = get_current_user()
        if not u:
            flash("Please login first.", "error")
            return redirect(url_for("login"))
        if not u.get("is_active", 0):
            session.clear()
            flash("Account is disabled.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            u = get_current_user()
            if not u:
                flash("Please login first.", "error")
                return redirect(url_for("login"))
            if u["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def _password_ok(stored: str, entered: str) -> bool:
    """
    Supports BOTH:
    - hashed (werkzeug)
    - plain text (prototype)
    """
    if stored is None:
        return False
    stored = str(stored)

    # if looks like werkzeug hash -> verify
    if stored.startswith("pbkdf2:") or stored.startswith("scrypt:") or stored.startswith("argon2:"):
        try:
            return check_password_hash(stored, entered)
        except Exception:
            return False

    # otherwise plain compare
    return stored == entered


# -----------------------------
# Signup (customer)
# -----------------------------
@app.get("/signup")
def signup():
    return render_template("signup.html")


@app.post("/signup")
def signup_post():
    first_name = (request.form.get("first_name") or "").strip()
    last_name  = (request.form.get("last_name") or "").strip()
    email      = (request.form.get("email") or "").strip().lower()
    password   = request.form.get("password") or ""

    role = "customer"

    if not (first_name and last_name and email and password):
        flash("Please fill all required fields.", "error")
        return redirect(url_for("signup"))

    if not is_valid_email(email):
        flash("Please enter a valid email address.", "error")
        return redirect(url_for("signup"))

    if q_one("SELECT 1 AS x FROM appuser WHERE login_email=%s", (email,)):
        flash("Email already exists. Please sign in.", "error")
        return redirect(url_for("login"))

    person_id = ("P_" + uuid.uuid4().hex[:8]).upper()
    user_id   = ("U_" + uuid.uuid4().hex[:8]).upper()

    # store as hash for customers
    phash = generate_password_hash(password)

    stmts = [
        ("""
          INSERT INTO person (person_id, first_name, last_name, email, street, city)
          VALUES (%s,%s,%s,%s,%s,%s)
        """, (person_id, first_name, last_name, email, None, None)),
        ("""
          INSERT INTO appuser (user_id, person_id, role, login_email, password_hash, is_active)
          VALUES (%s,%s,%s,%s,%s,1)
        """, (user_id, person_id, role, email, phash)),
        ("INSERT INTO customer (customer_id) VALUES (%s)", (person_id,))
    ]

    ok, err = exec_tx(stmts)
    if not ok:
        flash(f"Signup failed: {err}", "error")
        return redirect(url_for("signup"))

    flash("Account created successfully. Please sign in.", "success")
    return redirect(url_for("login"))


# -----------------------------
# Login / Logout
# -----------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    remember = request.form.get("remember") == "1"

    if not is_valid_email(email):
        flash("Please enter a valid email address.", "error")
        return redirect(url_for("login"))

    user = q_one("""
        SELECT user_id, role, password_hash, is_active
        FROM appuser
        WHERE login_email=%s
    """, (email,))

    if (not user) or (not user.get("is_active", 0)) or (not _password_ok(user.get("password_hash"), password)):
        flash("Invalid email or password.", "error")
        return redirect(url_for("login"))

    session.clear()
    session["user_id"] = user["user_id"]
    session["role"] = user["role"]
    session.permanent = remember

    if user["role"] == "admin":
        return redirect(url_for("dashboard"))
    if user["role"] == "owner":
        return redirect(url_for("owner_home"))
    if user["role"] == "supplier":
        return redirect(url_for("supplier_home"))
    return redirect(url_for("customer_home"))


@app.get("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("login"))


@app.errorhandler(403)
def forbidden(e):
    return render_template("403.html"), 403


# -----------------------------
# Role homes
# -----------------------------
@app.get("/owner/home")
@login_required
@role_required("owner")
def owner_home():
    u = get_current_user()
    return render_template("role_home.html", title="Owner Home", user=u)


@app.get("/supplier/home")
@login_required
@role_required("supplier")
def supplier_home():
    u = get_current_user()
    return render_template("role_home.html", title="Supplier Home", user=u)


@app.get("/customer/home")
@login_required
@role_required("customer")
def customer_home():
    return redirect(url_for("customer_vans"))


# ============================================================
# CUSTOMER AREA
# ============================================================
@app.get("/customer/vans")
@login_required
@role_required("customer")
def customer_vans():
    vans = q_all("""
        SELECT v.van_id, v.plate_no, v.cuisine_type, v.status, p.first_name, p.last_name
        FROM van v
        JOIN owner o ON o.owner_id = v.owner_id
        JOIN person p ON p.person_id = o.owner_id
        WHERE v.status = 'ACTIVE'
        ORDER BY v.van_id
    """)
    return render_template("customer_vans.html", title="Vans", vans=vans)


@app.get("/customer/vans/<van_id>")
@login_required
@role_required("customer")
def van_menu(van_id):
    van = q_one("""
        SELECT v.van_id, v.plate_no, v.cuisine_type, v.status, p.first_name, p.last_name
        FROM van v
        JOIN owner o ON o.owner_id = v.owner_id
        JOIN person p ON p.person_id = o.owner_id
        WHERE v.van_id=%s
    """, (van_id,))
    if not van:
        abort(404)

    products = q_all("""
        SELECT
            p.product_id,
            p.title,
            p.category,
            p.unit,
            p.cost_price,
            SUM(ws.qty_on_hand) AS qty_on_hand
        FROM warehouse w
        JOIN warehousestock ws ON ws.warehouse_id = w.warehouse_id
        JOIN product p ON p.product_id = ws.product_id
        WHERE w.van_id = %s
        GROUP BY p.product_id, p.title, p.category, p.unit, p.cost_price
        HAVING SUM(ws.qty_on_hand) > 0
        ORDER BY p.title
    """, (van_id,))

    return render_template("van_menu.html", title=f"Van {van_id} Menu", van=van, products=products)


def _recalc_order_total(order_id):
    exec_sql("""
        UPDATE custorder
        SET total_amount = (
          SELECT COALESCE(SUM(qty * unit_price),0)
          FROM orderitem
          WHERE order_id=%s
        )
        WHERE order_id=%s
    """, (order_id, order_id))


@app.post("/customer/vans/<van_id>/order")
@login_required
@role_required("customer")
def create_order_for_van(van_id):
    u = get_current_user()
    customer_id = u["person_id"]

    v = q_one("SELECT van_id FROM van WHERE van_id=%s", (van_id,))
    if not v:
        abort(404)

    order_id = "ORD_" + uuid.uuid4().hex[:8].upper()

    ok, err = exec_tx([
        ("""
            INSERT INTO custorder (order_id, customer_id, van_id, order_date, status, total_amount)
            VALUES (%s,%s,%s,NOW(),'CREATED',0)
        """, (order_id, customer_id, van_id))
    ])

    if not ok:
        flash(f"Create order failed: {err}", "error")
        return redirect(url_for("van_menu", van_id=van_id))

    flash("Order created. Add items below.", "success")
    return redirect(url_for("customer_order_view", order_id=order_id))


@app.get("/customer/orders/<order_id>")
@login_required
@role_required("customer")
def customer_order_view(order_id):
    u = get_current_user()
    customer_id = u["person_id"]

    order = q_one("""
        SELECT *
        FROM custorder
        WHERE order_id=%s AND customer_id=%s
    """, (order_id, customer_id))
    if not order:
        abort(404)

    items = q_all("""
        SELECT oi.product_id, p.title, oi.qty, oi.unit_price,
               (oi.qty*oi.unit_price) AS line_total
        FROM orderitem oi
        JOIN product p ON p.product_id = oi.product_id
        WHERE oi.order_id=%s
        ORDER BY p.title
    """, (order_id,))

    products = q_all("""
        SELECT product_id, title, cost_price
        FROM product
        WHERE active=1
        ORDER BY title
    """)

    return render_template(
        "customer_order.html",
        title=f"Order {order_id}",
        order=order,
        items=items,
        products=products
    )


@app.post("/customer/orders/<order_id>/add-item")
@login_required
@role_required("customer")
def customer_add_item(order_id):
    u = get_current_user()
    customer_id = u["person_id"]

    order = q_one("""
        SELECT *
        FROM custorder
        WHERE order_id=%s AND customer_id=%s
    """, (order_id, customer_id))
    if not order:
        abort(404)

    pid = (request.form.get("product_id") or "").strip()
    qty_raw = request.form.get("qty") or "0"
    try:
        qty = int(qty_raw)
    except ValueError:
        qty = 0

    if not pid or qty <= 0:
        flash("Choose a product and quantity > 0.", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))

    prod = q_one("SELECT cost_price FROM product WHERE product_id=%s AND active=1", (pid,))
    if not prod:
        flash("Invalid product.", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))

    unit_price = float(prod["cost_price"] or 0)

    wh = q_one("SELECT warehouse_id FROM warehouse WHERE van_id=%s", (order["van_id"],))
    if not wh:
        flash("This van has no warehouse.", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))
    warehouse_id = wh["warehouse_id"]

    stock_row = q_one("""
        SELECT qty_on_hand
        FROM warehousestock
        WHERE warehouse_id=%s AND product_id=%s
    """, (warehouse_id, pid))

    current_qty = float(stock_row["qty_on_hand"]) if stock_row else 0
    if current_qty < qty:
        flash(f"Not enough stock. On hand: {current_qty}", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))

    ok, err = exec_tx([
        ("""
            INSERT INTO orderitem (order_id, product_id, qty, unit_price)
            VALUES (%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE qty = qty + VALUES(qty), unit_price = VALUES(unit_price)
        """, (order_id, pid, qty, unit_price)),
        ("""
            UPDATE warehousestock
            SET qty_on_hand = qty_on_hand - %s
            WHERE warehouse_id=%s AND product_id=%s
        """, (qty, warehouse_id, pid)),
    ])

    if not ok:
        flash(f"Add item failed: {err}", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))

    _recalc_order_total(order_id)
    flash("Item added to order.", "success")
    return redirect(url_for("customer_order_view", order_id=order_id))


@app.post("/customer/orders/<order_id>/delete-item")
@login_required
@role_required("customer")
def customer_delete_item(order_id):
    u = get_current_user()
    customer_id = u["person_id"]

    order = q_one("""
        SELECT *
        FROM custorder
        WHERE order_id=%s AND customer_id=%s
    """, (order_id, customer_id))
    if not order:
        abort(404)

    pid = (request.form.get("product_id") or "").strip()
    if not pid:
        flash("Invalid item.", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))

    oi = q_one("""
        SELECT qty
        FROM orderitem
        WHERE order_id=%s AND product_id=%s
    """, (order_id, pid))
    if not oi:
        flash("Item not found.", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))

    qty = float(oi["qty"] or 0)

    wh = q_one("SELECT warehouse_id FROM warehouse WHERE van_id=%s", (order["van_id"],))
    if not wh:
        flash("This van has no warehouse.", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))
    warehouse_id = wh["warehouse_id"]

    ok, err = exec_tx([
        ("DELETE FROM orderitem WHERE order_id=%s AND product_id=%s", (order_id, pid)),
        ("""
            INSERT INTO warehousestock (warehouse_id, product_id, entry_date, qty_on_hand, min_qty)
            VALUES (%s,%s,CURDATE(),%s,0)
            ON DUPLICATE KEY UPDATE qty_on_hand = qty_on_hand + VALUES(qty_on_hand)
        """, (warehouse_id, pid, qty)),
    ])

    if not ok:
        flash(f"Remove item failed: {err}", "error")
        return redirect(url_for("customer_order_view", order_id=order_id))

    _recalc_order_total(order_id)
    flash("Item removed.", "success")
    return redirect(url_for("customer_order_view", order_id=order_id))


# ============================================================
# OWNER AREA
# ============================================================
@app.get("/owner/vans")
@login_required
@role_required("owner")
def owner_vans():
    u = get_current_user()
    owner_id = u["person_id"]

    vans = q_all("""
        SELECT v.van_id, v.plate_no, v.cuisine_type, v.status,
               w.warehouse_id
        FROM van v
        LEFT JOIN warehouse w ON w.van_id = v.van_id
        WHERE v.owner_id = %s
        ORDER BY v.van_id
    """, (owner_id,))
    return render_template("owner_vans.html", title="My Vans", vans=vans)


@app.get("/owner/vans/<van_id>/stock")
@login_required
@role_required("owner")
def owner_van_stock(van_id):
    u = get_current_user()
    owner_id = u["person_id"]

    van = q_one("""
        SELECT v.van_id, v.plate_no, v.cuisine_type, v.status
        FROM van v
        WHERE v.van_id=%s AND v.owner_id=%s
    """, (van_id, owner_id))
    if not van:
        abort(404)

    wh = q_one("SELECT warehouse_id FROM warehouse WHERE van_id=%s", (van_id,))
    if not wh:
        flash("No warehouse found for this van.", "error")
        return redirect(url_for("owner_vans"))
    warehouse_id = wh["warehouse_id"]

    products = q_all("""
        SELECT product_id, title
        FROM product
        WHERE active=1
        ORDER BY title
    """)

    stock_rows = q_all("""
        SELECT ws.product_id, p.title,
               SUM(ws.qty_on_hand) AS qty_on_hand,
               MAX(ws.min_qty) AS min_qty
        FROM warehousestock ws
        JOIN product p ON p.product_id = ws.product_id
        WHERE ws.warehouse_id=%s
        GROUP BY ws.product_id, p.title
        ORDER BY p.title
    """, (warehouse_id,))

    return render_template(
        "owner_stock.html",
        title=f"Stock - {van_id}",
        van=van,
        warehouse_id=warehouse_id,
        products=products,
        stock_rows=stock_rows
    )


@app.post("/owner/vans/<van_id>/stock/add")
@login_required
@role_required("owner")
def owner_stock_add(van_id):
    u = get_current_user()
    owner_id = u["person_id"]

    if not q_one("SELECT 1 AS x FROM van WHERE van_id=%s AND owner_id=%s", (van_id, owner_id)):
        abort(403)

    wh = q_one("SELECT warehouse_id FROM warehouse WHERE van_id=%s", (van_id,))
    if not wh:
        flash("No warehouse found for this van.", "error")
        return redirect(url_for("owner_van_stock", van_id=van_id))
    warehouse_id = wh["warehouse_id"]

    pid = (request.form.get("product_id") or "").strip()
    qty_raw = request.form.get("qty") or "0"
    min_raw = request.form.get("min_qty") or "0"

    try:
        qty = float(qty_raw)
        min_qty = float(min_raw)
    except ValueError:
        qty = 0
        min_qty = 0

    if not pid or qty <= 0:
        flash("Choose a product and qty > 0.", "error")
        return redirect(url_for("owner_van_stock", van_id=van_id))

    if not q_one("SELECT 1 AS x FROM product WHERE product_id=%s AND active=1", (pid,)):
        flash("Invalid product.", "error")
        return redirect(url_for("owner_van_stock", van_id=van_id))

    exec_sql("""
        INSERT INTO warehousestock (warehouse_id, product_id, entry_date, qty_on_hand, min_qty)
        VALUES (%s,%s,CURDATE(),%s,%s)
        ON DUPLICATE KEY UPDATE
          qty_on_hand = qty_on_hand + VALUES(qty_on_hand),
          min_qty = GREATEST(min_qty, VALUES(min_qty)),
          entry_date = VALUES(entry_date)
    """, (warehouse_id, pid, qty, min_qty))

    flash("Stock updated for this van.", "success")
    return redirect(url_for("owner_van_stock", van_id=van_id))


# ============================================================
# ADMIN AREA
# ============================================================
@app.route("/")
@login_required
@role_required("admin")
def dashboard():
    counts = {
        "products": q_one("SELECT COUNT(*) AS c FROM product")["c"],
        "vans": q_one("SELECT COUNT(*) AS c FROM van")["c"],
        "customers": q_one("SELECT COUNT(*) AS c FROM customer")["c"],
        "orders": q_one("SELECT COUNT(*) AS c FROM custorder")["c"],
        "ratings": q_one("SELECT COUNT(*) AS c FROM rating")["c"],
        "users": q_one("SELECT COUNT(*) AS c FROM appuser")["c"],
    }

    latest_orders = q_all("""
        SELECT co.order_id, co.customer_id, co.van_id, co.total_amount, co.status, co.order_date
        FROM custorder co
        ORDER BY co.order_date DESC, co.order_id DESC
        LIMIT 5
    """)

    low_stock = q_all("""
        SELECT ws.warehouse_id, ws.product_id, p.title, ws.qty_on_hand, ws.min_qty
        FROM warehousestock ws
        JOIN product p ON p.product_id = ws.product_id
        WHERE ws.qty_on_hand <= ws.min_qty
        ORDER BY ws.qty_on_hand ASC
        LIMIT 8
    """)

    return render_template("dashboard.html", counts=counts, latest_orders=latest_orders, low_stock=low_stock)


# -----------------------------
# Admin: Users
# -----------------------------
@app.get("/users")
@login_required
@role_required("admin")
def users():
    items = q_all("""
        SELECT au.user_id, au.person_id, au.role, au.login_email, au.is_active, au.created_at,
               p.first_name, p.last_name
        FROM appuser au
        JOIN person p ON p.person_id = au.person_id
        ORDER BY au.created_at DESC
    """)
    persons = q_all("SELECT person_id, first_name, last_name FROM person ORDER BY person_id")
    return render_template("users.html", title="Users", items=items, persons=persons)


@app.post("/users/add")
@login_required
@role_required("admin")
def users_add():
    first_name = (request.form.get("first_name") or "").strip()
    last_name  = (request.form.get("last_name") or "").strip()
    role       = (request.form.get("role") or "").strip()
    email      = (request.form.get("login_email") or "").strip().lower()
    password   = request.form.get("password") or ""
    is_active  = 1 if request.form.get("is_active") == "on" else 0

    if not (first_name and last_name and role and email and password):
        flash("All fields are required.", "error")
        return redirect(url_for("users"))

    if not is_valid_email(email):
        flash("Invalid email.", "error")
        return redirect(url_for("users"))

    if q_one("SELECT 1 AS x FROM appuser WHERE login_email=%s", (email,)):
        flash("Email already exists.", "error")
        return redirect(url_for("users"))

    person_id = ("P_" + uuid.uuid4().hex[:8]).upper()
    user_id   = ("U_" + uuid.uuid4().hex[:8]).upper()
    phash     = generate_password_hash(password)

    stmts = [
        ("""
            INSERT INTO person (person_id, first_name, last_name, email, street, city)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (person_id, first_name, last_name, email, None, None)),
        ("""
            INSERT INTO appuser (user_id, person_id, role, login_email, password_hash, is_active)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (user_id, person_id, role, email, phash, is_active)),
    ]

    if role == "owner":
        stmts.append(("INSERT INTO owner (owner_id) VALUES (%s)", (person_id,)))
    elif role == "customer":
        stmts.append(("INSERT INTO customer (customer_id) VALUES (%s)", (person_id,)))
    elif role == "supplier":
        stmts.append(("INSERT INTO supplier (supplier_id) VALUES (%s)", (person_id,)))

    ok, err = exec_tx(stmts)
    if not ok:
        flash(f"Create user failed: {err}", "error")
        return redirect(url_for("users"))

    flash(f"User created: {user_id} ({role})", "success")
    return redirect(url_for("users"))


@app.post("/users/toggle")
@login_required
@role_required("admin")
def users_toggle():
    uid = request.form["user_id"]
    exec_sql("UPDATE appuser SET is_active = NOT is_active WHERE user_id=%s", (uid,))
    flash("User status updated.", "success")
    return redirect(url_for("users"))


@app.post("/users/reset-password")
@login_required
@role_required("admin")
def users_reset_password():
    uid = request.form["user_id"]
    new_pw = request.form.get("new_password") or ""
    if not new_pw:
        flash("New password required.", "error")
        return redirect(url_for("users"))
    phash = generate_password_hash(new_pw)
    exec_sql("UPDATE appuser SET password_hash=%s WHERE user_id=%s", (phash, uid))
    flash("Password reset.", "success")
    return redirect(url_for("users"))


@app.post("/users/delete")
@login_required
@role_required("admin")
def users_delete():
    uid = request.form["user_id"]
    exec_sql("DELETE FROM appuser WHERE user_id=%s", (uid,))
    flash("User deleted.", "success")
    return redirect(url_for("users"))


# -----------------------------
# Admin: Products
# -----------------------------
@app.get("/products")
@login_required
@role_required("admin")
def products():
    items = q_all("""
        SELECT p.*
        FROM product p
        ORDER BY p.product_id
    """)
    suppliers = q_all("SELECT supplier_id FROM supplier ORDER BY supplier_id")
    return render_template("products.html", title="Products", items=items, suppliers=suppliers)


@app.post("/products/add")
@login_required
@role_required("admin")
def products_add():
    pid = ("PR_" + uuid.uuid4().hex[:6]).upper()

    sid = (request.form.get("supplier_id") or "").strip()
    title = (request.form.get("title") or "").strip()
    category = (request.form.get("category") or "").strip() or None
    unit = (request.form.get("unit") or "").strip() or None

    cost_raw = (request.form.get("cost_price") or "").strip()
    cost = None
    if cost_raw:
        try:
            cost = float(cost_raw)
        except ValueError:
            flash("Cost price must be a number.", "error")
            return redirect(url_for("products"))

    active = 1 if request.form.get("active") == "on" else 0

    if not sid or not title:
        flash("Supplier and Title are required.", "error")
        return redirect(url_for("products"))

    try:
        exec_sql("""
            INSERT INTO product (product_id, supplier_id, category, unit, title, active, cost_price)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
        """, (pid, sid, category, unit, title, active, cost))
        flash(f"Product added: {pid}", "success")
    except mysql.connector.Error as e:
        flash(f"Add product failed: {e}", "error")

    return redirect(url_for("products"))


@app.post("/products/delete")
@login_required
@role_required("admin")
def products_delete():
    pid = request.form["product_id"]
    exec_sql("DELETE FROM product WHERE product_id=%s", (pid,))
    flash("Product deleted.", "success")
    return redirect(url_for("products"))


# -----------------------------
# Admin: Vans
# -----------------------------
@app.get("/vans")
@login_required
@role_required("admin")
def vans():
    items = q_all("SELECT * FROM van ORDER BY van_id")
    owners = q_all("SELECT owner_id FROM owner ORDER BY owner_id")
    return render_template("vans.html", title="Vans", items=items, owners=owners)


@app.post("/vans/add")
@login_required
@role_required("admin")
def vans_add():
    vid = request.form["van_id"].strip()
    owner_id = request.form["owner_id"].strip()
    plate = request.form["plate_no"].strip()
    status = (request.form.get("status") or "").strip() or None
    cuisine = (request.form.get("cuisine_type") or "").strip() or None
    permit = (request.form.get("permit_expiry") or "").strip() or None

    ok, err = exec_tx([
        ("""
          INSERT INTO van (van_id, owner_id, plate_no, status, cuisine_type, permit_expiry)
          VALUES (%s,%s,%s,%s,%s,%s)
        """, (vid, owner_id, plate, status, cuisine, permit)),
        ("INSERT INTO warehouse (warehouse_id, van_id) VALUES (%s,%s)", (f"W_{vid}", vid))
    ])

    if ok:
        flash("Van + Warehouse created.", "success")
    else:
        flash(f"Add van failed: {err}", "error")
    return redirect(url_for("vans"))


@app.post("/vans/delete")
@login_required
@role_required("admin")
def vans_delete():
    vid = request.form["van_id"]
    exec_sql("DELETE FROM van WHERE van_id=%s", (vid,))
    flash("Van deleted.", "success")
    return redirect(url_for("vans"))


# -----------------------------
# Admin: Customers (✅ fixes BuildError)
# -----------------------------
@app.get("/customers")
@login_required
@role_required("admin")
def customers():
    items = q_all("""
        SELECT c.customer_id, p.first_name, p.last_name, p.email, p.street, p.city
        FROM customer c
        JOIN person p ON p.person_id = c.customer_id
        ORDER BY c.customer_id
    """)
    return render_template("customers.html", title="Customers", items=items)


@app.post("/customers/add")
@login_required
@role_required("admin")
def customers_add():
    pid = (request.form.get("customer_id") or "").strip()
    fn = (request.form.get("first_name") or "").strip()
    ln = (request.form.get("last_name") or "").strip()
    email = (request.form.get("email") or "").strip() or None
    street = (request.form.get("street") or "").strip() or None
    city = (request.form.get("city") or "").strip() or None

    if not pid or not fn or not ln:
        flash("Customer ID, First Name, Last Name required.", "error")
        return redirect(url_for("customers"))

    if q_one("SELECT 1 AS x FROM person WHERE person_id=%s", (pid,)):
        flash("Person ID already exists.", "error")
        return redirect(url_for("customers"))

    ok, err = exec_tx([
        ("""
            INSERT INTO person (person_id, first_name, last_name, email, street, city)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (pid, fn, ln, email, street, city)),
        ("INSERT INTO customer (customer_id) VALUES (%s)", (pid,))
    ])

    if ok:
        flash("Customer added.", "success")
    else:
        flash(f"Customer add failed: {err}", "error")
    return redirect(url_for("customers"))


@app.post("/customers/delete")
@login_required
@role_required("admin")
def customers_delete():
    cid = request.form.get("customer_id")
    if cid:
        exec_sql("DELETE FROM person WHERE person_id=%s", (cid,))
        flash("Customer deleted.", "success")
    return redirect(url_for("customers"))


# -----------------------------
# Admin: Warehouses
# -----------------------------
@app.get("/warehouses")
@login_required
@role_required("admin")
def warehouses():
    items = q_all("""
        SELECT w.warehouse_id, w.van_id, v.plate_no, v.status
        FROM warehouse w
        JOIN van v ON v.van_id = w.van_id
        ORDER BY w.warehouse_id
    """)
    return render_template("warehouses.html", title="Warehouses", items=items)


# -----------------------------
# Admin: Stock
# -----------------------------
@app.get("/stock")
@login_required
@role_required("admin")
def stock():
    whs = q_all("SELECT warehouse_id FROM warehouse ORDER BY warehouse_id")
    prods = q_all("SELECT product_id, title FROM product ORDER BY title")
    rows = q_all("""
        SELECT ws.warehouse_id, ws.product_id, p.title, ws.qty_on_hand, ws.min_qty
        FROM warehousestock ws
        JOIN product p ON p.product_id = ws.product_id
        ORDER BY ws.warehouse_id, p.title
    """)
    return render_template("stock.html", title="Stock", rows=rows, warehouses=whs, products=prods)


@app.post("/stock/add")
@login_required
@role_required("admin")
def stock_add():
    warehouse_id = request.form["warehouse_id"].strip()
    product_id = request.form["product_id"].strip()
    qty = int(request.form["qty"])
    min_qty = int(request.form.get("min_qty") or 0)

    exec_sql("""
        INSERT INTO warehousestock (warehouse_id, product_id, entry_date, qty_on_hand, min_qty)
        VALUES (%s,%s,CURDATE(),%s,%s)
        ON DUPLICATE KEY UPDATE qty_on_hand = qty_on_hand + VALUES(qty_on_hand),
                                min_qty = GREATEST(min_qty, VALUES(min_qty))
    """, (warehouse_id, product_id, qty, min_qty))

    flash("Stock updated (increment).", "success")
    return redirect(url_for("stock"))


# -----------------------------
# Admin: Orders
# -----------------------------
@app.get("/orders")
@login_required
@role_required("admin")
def orders():
    items = q_all("""
        SELECT order_id, customer_id, van_id, order_date, status, total_amount
        FROM custorder
        ORDER BY order_date DESC, order_id DESC
    """)
    customers_ = q_all("SELECT customer_id FROM customer ORDER BY customer_id")
    vans_ = q_all("SELECT van_id FROM van ORDER BY van_id")
    return render_template("orders.html", title="Orders", items=items, customers=customers_, vans=vans_)


@app.post("/orders/create")
@login_required
@role_required("admin")
def orders_create():
    oid = request.form["order_id"].strip()
    cid = request.form["customer_id"].strip()
    vid = request.form["van_id"].strip()
    status = (request.form.get("status") or "Pending").strip()

    try:
        exec_sql("""
            INSERT INTO custorder (order_id, customer_id, van_id, order_date, status, total_amount)
            VALUES (%s,%s,%s,CURDATE(),%s,0)
        """, (oid, cid, vid, status))
        flash("Order created. Add items now.", "success")
        return redirect(url_for("order_view", order_id=oid))
    except mysql.connector.Error as e:
        flash(f"Create order failed: {e}", "error")
        return redirect(url_for("orders"))


@app.get("/orders/<order_id>")
@login_required
@role_required("admin")
def order_view(order_id):
    order = q_one("SELECT * FROM custorder WHERE order_id=%s", (order_id,))
    if not order:
        abort(404)

    items = q_all("""
        SELECT oi.order_id, oi.product_id, p.title, oi.qty, oi.unit_price,
               (oi.qty*oi.unit_price) AS line_total
        FROM orderitem oi
        JOIN product p ON p.product_id = oi.product_id
        WHERE oi.order_id=%s
        ORDER BY p.title
    """, (order_id,))

    products_ = q_all("SELECT product_id, title, cost_price FROM product WHERE active=1 ORDER BY title")

    wh = q_one("SELECT warehouse_id FROM warehouse WHERE van_id=%s", (order["van_id"],))
    warehouse_id = wh["warehouse_id"] if wh else None

    return render_template("order_view.html",
                           title=f"Order {order_id}",
                           order=order, items=items, products=products_, warehouse_id=warehouse_id)


@app.post("/orders/<order_id>/add-item")
@login_required
@role_required("admin")
def order_add_item(order_id):
    pid = request.form["product_id"].strip()
    qty = int(request.form["qty"])
    unit_price_raw = (request.form.get("unit_price") or "").strip()

    order = q_one("SELECT * FROM custorder WHERE order_id=%s", (order_id,))
    if not order:
        abort(404)

    if unit_price_raw == "":
        prod = q_one("SELECT cost_price FROM product WHERE product_id=%s", (pid,))
        unit_price = float(prod["cost_price"] or 0)
    else:
        try:
            unit_price = float(unit_price_raw)
        except ValueError:
            flash("Unit price must be a number.", "error")
            return redirect(url_for("order_view", order_id=order_id))

    wh = q_one("SELECT warehouse_id FROM warehouse WHERE van_id=%s", (order["van_id"],))
    if not wh:
        flash("No warehouse for this van.", "error")
        return redirect(url_for("order_view", order_id=order_id))
    warehouse_id = wh["warehouse_id"]

    stock_row = q_one("""
        SELECT qty_on_hand
        FROM warehousestock
        WHERE warehouse_id=%s AND product_id=%s
    """, (warehouse_id, pid))

    current_qty = int(stock_row["qty_on_hand"]) if stock_row else 0
    if current_qty < qty:
        flash(f"Not enough stock. On hand: {current_qty}", "error")
        return redirect(url_for("order_view", order_id=order_id))

    ok, err = exec_tx([
        ("""
            INSERT INTO orderitem (order_id, product_id, qty, unit_price)
            VALUES (%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE qty = qty + VALUES(qty), unit_price = VALUES(unit_price)
        """, (order_id, pid, qty, unit_price)),
        ("""
            UPDATE warehousestock
            SET qty_on_hand = qty_on_hand - %s
            WHERE warehouse_id=%s AND product_id=%s
        """, (qty, warehouse_id, pid)),
    ])

    if not ok:
        flash(f"Add item failed: {err}", "error")
        return redirect(url_for("order_view", order_id=order_id))

    _recalc_order_total(order_id)
    flash("Item added + stock decremented.", "success")
    return redirect(url_for("order_view", order_id=order_id))


@app.post("/orders/<order_id>/delete-item")
@login_required
@role_required("admin")
def order_delete_item(order_id):
    pid = request.form["product_id"]

    order = q_one("SELECT * FROM custorder WHERE order_id=%s", (order_id,))
    if not order:
        abort(404)

    oi = q_one("SELECT qty FROM orderitem WHERE order_id=%s AND product_id=%s", (order_id, pid))
    if not oi:
        flash("Item not found.", "error")
        return redirect(url_for("order_view", order_id=order_id))
    qty = int(oi["qty"])

    wh = q_one("SELECT warehouse_id FROM warehouse WHERE van_id=%s", (order["van_id"],))
    warehouse_id = wh["warehouse_id"] if wh else None
    if not warehouse_id:
        flash("No warehouse for this van.", "error")
        return redirect(url_for("order_view", order_id=order_id))

    ok, err = exec_tx([
        ("DELETE FROM orderitem WHERE order_id=%s AND product_id=%s", (order_id, pid)),
        ("""
            INSERT INTO warehousestock (warehouse_id, product_id, entry_date, qty_on_hand, min_qty)
            VALUES (%s,%s,CURDATE(),%s,0)
            ON DUPLICATE KEY UPDATE qty_on_hand = qty_on_hand + VALUES(qty_on_hand)
        """, (warehouse_id, pid, qty)),
    ])

    if not ok:
        flash(f"Remove item failed: {err}", "error")
        return redirect(url_for("order_view", order_id=order_id))

    _recalc_order_total(order_id)
    flash("Item removed + stock restored.", "success")
    return redirect(url_for("order_view", order_id=order_id))


# -----------------------------
# Admin: Ratings
# -----------------------------
@app.get("/ratings")
@login_required
@role_required("admin")
def ratings():
    items = q_all("""
        SELECT rating_id, order_id, customer_id, van_id, score, comment, created_at
        FROM rating
        ORDER BY created_at DESC, rating_id DESC
    """)
    orders_ = q_all("SELECT order_id FROM custorder ORDER BY order_date DESC, order_id DESC")
    customers_ = q_all("SELECT customer_id FROM customer ORDER BY customer_id")
    vans_ = q_all("SELECT van_id FROM van ORDER BY van_id")
    return render_template("ratings.html", title="Ratings", items=items, orders=orders_, customers=customers_, vans=vans_)


@app.post("/ratings/add")
@login_required
@role_required("admin")
def ratings_add():
    rid = request.form["rating_id"].strip()
    oid = request.form["order_id"].strip()
    cid = request.form["customer_id"].strip()
    vid = request.form["van_id"].strip()
    score = int(request.form["score"])
    comment = (request.form.get("comment") or "").strip() or None

    try:
        exec_sql("""
            INSERT INTO rating (rating_id, order_id, customer_id, van_id, score, comment)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (rid, oid, cid, vid, score, comment))
        flash("Rating added.", "success")
    except mysql.connector.Error as e:
        flash(f"Add rating failed: {e}", "error")
    return redirect(url_for("ratings"))


@app.post("/ratings/delete")
@login_required
@role_required("admin")
def ratings_delete():
    rid = request.form["rating_id"]
    exec_sql("DELETE FROM rating WHERE rating_id=%s", (rid,))
    flash("Rating deleted.", "success")
    return redirect(url_for("ratings"))


# -----------------------------
# Admin: Reports
# -----------------------------
@app.get("/reports")
@login_required
@role_required("admin")
def reports():
    sales_by_van = q_all("""
        SELECT v.van_id, COALESCE(SUM(co.total_amount),0) AS total_sales
        FROM van v
        LEFT JOIN custorder co ON v.van_id = co.van_id
        GROUP BY v.van_id
        ORDER BY total_sales DESC
    """)
    top_products = q_all("""
        SELECT p.title, COALESCE(SUM(oi.qty),0) AS total_sold
        FROM product p
        LEFT JOIN orderitem oi ON oi.product_id = p.product_id
        GROUP BY p.title
        ORDER BY total_sold DESC
    """)
    avg_rating = q_all("""
        SELECT van_id, AVG(score) AS avg_rating, COUNT(*) AS cnt
        FROM rating
        GROUP BY van_id
        ORDER BY avg_rating DESC
    """)
    invoice = q_all("SELECT * FROM invoiceview ORDER BY order_date DESC, order_id DESC")

    return render_template(
        "reports.html",
        title="Reports",
        sales_by_van=sales_by_van,
        top_products=top_products,
        avg_rating=avg_rating,
        invoice=invoice
    )


if __name__ == "__main__":
    try:
        ensure_schema_compat()
    except Exception:
        pass
    app.run(debug=True)
