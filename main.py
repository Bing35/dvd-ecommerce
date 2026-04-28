from flask import Flask, render_template, g, request, session, redirect, url_for
import psycopg2
import psycopg2.extras
from dotenv import load_dotenv
import os
import uuid
import random
from datetime import timedelta
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()
# Initialize the Flask application
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "your-secret-key-here")
app.permanent_session_lifetime = timedelta(days=365 * 100)
DB_URL = os.getenv("DB_URL", "")

# for db
def get_db():
    """Opens a new database connection if there is none yet for the current application context."""
    if 'db' not in g:
        g.db = psycopg2.connect(DB_URL)
        g.db.autocommit = True
    return g.db

@app.teardown_appcontext
def close_db(error):
    """Closes the database again at the end of the request."""
    db = g.pop('db', None)
    if db is not None:
        db.close()

@app.before_request
def load_logged_in_user():
    g.username = None
    if "id" in session:
        db = get_db()
        cursor = db.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cursor.execute("""
            SELECT a.username 
            FROM session s JOIN account a ON s.user_id = a.id
            WHERE s.value = %s
        """, (session["id"],))
        acc = cursor.fetchone()
        if acc:
            if acc['username']:
                g.username = acc['username']
            else:
                g.username = 'anonymous'
        cursor.close()

@app.before_request
def require_login():
    session_paths = ['cart', 'checkout', 'orders']
    
    if request.endpoint in session_paths:
        db = get_db()
        cursor = db.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        user_id = None
        if "id" in session:
            cursor.execute("SELECT user_id FROM session WHERE value = %s", (session["id"],))
            sess = cursor.fetchone()
            if sess:
                user_id = sess['user_id']
                
        if user_id is None:
            # Generate a new session cookie value
            session["id"] = str(uuid.uuid4())
            session.permanent = True
            
            cursor.execute("INSERT INTO account (nickname) VALUES ('anonymous') RETURNING id")
            new_user = cursor.fetchone()
            user_id = new_user['id']
            
            cursor.execute("INSERT INTO session (value, user_id) VALUES (%s, %s)", (session["id"], user_id))
            
        g.user_id = user_id
        cursor.close()

@app.route("/")
@app.route("/store")
def store():
    db = get_db()
    cursor = db.cursor(cursor_factory=psycopg2.extras.DictCursor)
    cursor.execute("SELECT id, name as title, price FROM product ORDER BY id ASC")
    dvds = cursor.fetchall()
    cursor.close()
    return render_template("store.html", dvds=dvds)

@app.route("/cart", methods=["GET", "POST"])
def cart():
    db = get_db()
    cursor = db.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    if request.method == "GET":
        cursor.execute("SELECT id FROM cart WHERE user_id = %s AND isCheckedout = FALSE", (g.user_id,))
        cart_row = cursor.fetchone()
        
        cart_items = []
        total = 0
        
        if cart_row:
            cursor.execute("""
                SELECT p.id, p.name as title, p.price, b.quantity
                FROM between_product_cart b
                JOIN product p ON b.product_id = p.id
                WHERE b.cart_id = %s
                ORDER BY p.id ASC
            """, (cart_row["id"],))
            cart_items = cursor.fetchall()
            
            for item in cart_items:
                total += item['price'] * item['quantity']
                
        cursor.close()
        return render_template("cart.html", cart=cart_items, total=total)

    if request.method == "POST":
        try:
            dvd_id = int(request.form.get("dvd_id", ""))
        except (ValueError, TypeError):
            cursor.close()
            return redirect(url_for("store"))
            
        # Verify product exists before adding
        cursor.execute("SELECT id FROM product WHERE id = %s", (dvd_id,))
        if cursor.fetchone():
            # Get or create active cart for user
            cursor.execute("SELECT id FROM cart WHERE user_id = %s AND isCheckedout = FALSE", (g.user_id,))
            cart_row = cursor.fetchone()
            if not cart_row:
                cursor.execute("INSERT INTO cart (user_id, isCheckedout) VALUES (%s, FALSE) RETURNING id", (g.user_id,))
                cart_row = cursor.fetchone()
                
            cart_id = cart_row["id"]
            
            cursor.execute("""
                INSERT INTO between_product_cart (cart_id, product_id, quantity) 
                VALUES (%s, %s, 1) 
                ON CONFLICT (cart_id, product_id) 
                DO UPDATE SET quantity = between_product_cart.quantity + 1
            """, (cart_id, dvd_id))
            
        cursor.close()
        return redirect(url_for("store"))
    
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")
    elif request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        verify_password = request.form.get("verify_password", "")
        
        if password != verify_password:
            return render_template("register.html", error="Passwords do not match.", username=username)
            
        if len(password) <= 12 or not any(c.islower() for c in password) or not any(c.isupper() for c in password) or not any(c.isdigit() for c in password):
            return render_template("register.html", error="Password does not meet complexity requirements.", username=username)
            
        db = get_db()
        cursor = db.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        cursor.execute("SELECT id FROM account WHERE username = %s", (username,))
        if cursor.fetchone():
            cursor.close()
            return render_template("register.html", error="Username already exists.", username=username)
            
        hashed_password = generate_password_hash(password)
        
        # Check if user is current anonymous user
        user_id = None
        if "id" in session:
            cursor.execute("SELECT user_id FROM session WHERE value = %s", (session["id"],))
            sess = cursor.fetchone()
            if sess:
                cursor.execute("SELECT username FROM account WHERE id = %s", (sess['user_id'],))
                acc = cursor.fetchone()
                if acc and acc['username'] is None:
                    user_id = sess['user_id']
                    
        if user_id is not None:
            cursor.execute("UPDATE account SET username = %s, password = %s WHERE id = %s", (username, hashed_password, user_id))
        else:
            session.clear()
            cursor.execute("INSERT INTO account (username, password, nickname) VALUES (%s, %s, %s) RETURNING id", (username, hashed_password, username))
            new_user = cursor.fetchone()
            user_id = new_user['id']
            
            session["id"] = str(uuid.uuid4())
            session.permanent = True
            cursor.execute("INSERT INTO session (value, user_id) VALUES (%s, %s)", (session["id"], user_id))
            
        cursor.close()
        return redirect(url_for("store"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")
    elif request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        
        db = get_db()
        cursor = db.cursor(cursor_factory=psycopg2.extras.DictCursor)
        
        cursor.execute("SELECT id, password FROM account WHERE username = %s", (username,))
        user = cursor.fetchone()
        
        if user is None or not check_password_hash(user['password'], password):
            cursor.close()
            return render_template("login.html", error="Invalid username or password.")
            
        session.clear()
        session["id"] = str(uuid.uuid4())
        session.permanent = True
        cursor.execute("INSERT INTO session (value, user_id) VALUES (%s, %s)", (session["id"], user['id']))
        
        cursor.close()
        return redirect(url_for("store"))

@app.route("/logout")
def logout():
    if "id" in session:
        db = get_db()
        cursor = db.cursor()
        cursor.execute("DELETE FROM session WHERE value = %s", (session["id"],))
        cursor.close()
    session.clear()
    return redirect(url_for("store"))

@app.route("/checkout", methods=["POST", "PATCH"])
def checkout():
    db = get_db()
    cursor = db.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    if request.method == "POST":
        cursor.execute("SELECT id FROM cart WHERE user_id = %s AND isCheckedout = FALSE", (g.user_id,))
        cart_row = cursor.fetchone()
        
        if cart_row:
            cart_id = cart_row["id"]
            
            cursor.execute("UPDATE cart SET isCheckedout = TRUE WHERE id = %s", (cart_id,))
            
            cursor.execute("SELECT product_id FROM between_product_cart WHERE cart_id = %s", (cart_id,))
            items = cursor.fetchall()
            for item in items:
                is_shipped = random.choices([True, False], weights=[34, 66])[0]
                cursor.execute(
                    "UPDATE between_product_cart SET isShipped = %s WHERE cart_id = %s AND product_id = %s",
                    (is_shipped, cart_id, item["product_id"])
                )
                
        cursor.close()
        return redirect(url_for("orders"))

    elif request.method == "PATCH":
        order_id = request.form.get("order_id")
        try:
            item_id = int(request.form.get("item_id"))
        except (ValueError, TypeError):
            item_id = None
            
        if item_id is not None and order_id is not None:
            # Verify the order belongs to this user
            cursor.execute("SELECT id FROM cart WHERE id = %s AND user_id = %s AND isCheckedout = TRUE", (order_id, g.user_id))
            if cursor.fetchone():
                cursor.execute("""
                    UPDATE between_product_cart 
                    SET isReturned = TRUE 
                    WHERE cart_id = %s AND product_id = %s AND isShipped = FALSE
                """, (order_id, item_id))
                
        cursor.close()
        return redirect(url_for("orders"))

@app.route("/orders")
def orders():
    db = get_db()
    cursor = db.cursor(cursor_factory=psycopg2.extras.DictCursor)
    
    cursor.execute("SELECT id FROM cart WHERE user_id = %s AND isCheckedout = TRUE ORDER BY id DESC", (g.user_id,))
    order_rows = cursor.fetchall()
    
    orders = []
    for order_row in order_rows:
        order_id = order_row["id"]
        cursor.execute("""
            SELECT p.id, p.name as title, p.price, b.quantity,
                   b.isShipped as "isShipped", b.isReturned as "isReturned"
            FROM between_product_cart b
            JOIN product p ON b.product_id = p.id
            WHERE b.cart_id = %s
            ORDER BY p.id ASC
        """, (order_id,))
        
        order_items = []
        for item in cursor.fetchall():
            item_dict = dict(item)
            if item_dict.pop("isReturned"):
                item_dict["status"] = "returned"
            order_items.append(item_dict)

        orders.append({
            "orderid": str(order_id),
            "items": order_items
        })
        
    cursor.close()
    return render_template("orders.html", orders=orders)

if __name__ == "__main__":
    app.run(debug=True)
