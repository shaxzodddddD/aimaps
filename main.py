"""
AI MAPS — main.py (TAKOMILLASHTIRILGAN, REAL ISHLAYDIGAN)
===========================================================
Render da ishlash uchun:
  Build Command:  pip install -r requirements.txt
  Start Command:  uvicorn main:app --host 0.0.0.0 --port $PORT
  Health Check:   /health

Mahalliyda ishlatish:
  pip install fastapi uvicorn
  python main.py
  -> http://localhost:8000  (sayt)
  -> http://localhost:8000/docs  (API hujjatlar)
  -> http://localhost:8000/health

Nima real ishlaydi:
  - / da index.html (sayt ochiladi)
  - /health — Render tekshiruvi
  - SQLite baza: users, places, orders, reviews, coupons, businesses
  - Ro'yxatdan o'tish / Kirish — parol SHA256 hash, token beriladi
  - Joylar: qidiruv, shahar, kategoriya, eng arzon osh
  - Buyurtma: savat -> buyurtma -> bonus 5% -> status o'zgaradi
  - Sharh: yulduz + matn, joy reytingi yangilanadi
  - Kupon: AI10, OSH5 — real chegirma hisoblaydi
  - Hisobni bo'lishish: /split
  - Ob-havo: /weather/{city} — real Open-Meteo API dan oladi (internet bo'lsa), bo'lmasa demo qaytaradi
  - Biznes: reklama paketi sotib olish, restoran qo'shish
  - Kurer: buyurtmani olish / yetkazildi qilish
  - Butun dunyo: /world
  - Admin: /admin/stats
"""
import hashlib, json, os, secrets, sqlite3, time, urllib.request, urllib.error
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

# ---------- RENDER SOZLAMALARI ----------
PORT = int(os.environ.get("PORT", 8000))
BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"
# Render da yoziladigan joy — /tmp. Mahalliyda shu papka.
DB_PATH = os.environ.get("DB_FILE", "/tmp/aimaps.db" if os.path.exists("/tmp") else str(BASE_DIR / "aimaps.db"))

app = FastAPI(title="AI Maps API", version="2.0.0", description="AI Maps — real backend")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ---------- BAZA (SQLite) ----------
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    c = db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT, phone TEXT UNIQUE, password TEXT,
        city TEXT DEFAULT 'Toshkent', bonus INTEGER DEFAULT 0,
        role TEXT DEFAULT 'user', created REAL
    );
    CREATE TABLE IF NOT EXISTS places(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT, cat TEXT DEFAULT 'osh', price INTEGER DEFAULT 0,
        rating REAL DEFAULT 5.0, city TEXT DEFAULT 'Toshkent',
        desc TEXT DEFAULT '', lat REAL DEFAULT 41.2995, lng REAL DEFAULT 69.2401,
        owner_phone TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS orders(
        id TEXT PRIMARY KEY, items TEXT, total INTEGER, discount INTEGER DEFAULT 0,
        final_total INTEGER, phone TEXT DEFAULT 'guest', address TEXT DEFAULT '',
        status TEXT DEFAULT 'Qabul qilindi', courier TEXT DEFAULT '', created REAL
    );
    CREATE TABLE IF NOT EXISTS reviews(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        place_id INTEGER, user TEXT, stars INTEGER, text TEXT, created REAL
    );
    CREATE TABLE IF NOT EXISTS coupons(
        code TEXT PRIMARY KEY, discount INTEGER, active INTEGER DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS businesses(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT, phone TEXT, package TEXT, price INTEGER, status TEXT DEFAULT 'Faol', created REAL
    );
    """)
    # Boshlang'ich joylar — baza bo'sh bo'lsa
    if c.execute("SELECT COUNT(*) FROM places").fetchone()[0] == 0:
        defaults = [
            ("Osh Markazi","osh",35000,4.9,"Toshkent","Milliy osh, tez xizmat",41.2995,69.2401),
            ("Samarqand Osh","osh",38000,4.8,"Samarqand","Samarqand uslubi",39.6550,66.9750),
            ("Buxoro Oshxonasi","osh",32000,4.7,"Buxoro","Arzon va mazali",39.7747,64.4286),
            ("Choyxona Kafe","kafe",25000,4.7,"Toshkent","Kofe va shirinlik",41.3110,69.2790),
            ("Amir Temur Parki","park",0,4.9,"Toshkent","Sayr uchun",41.3112,69.2400),
            ("Xiva Milliy Taomlar","osh",40000,4.8,"Xiva","Xiva oshi",41.3775,60.3567),
            ("Andijon Osh","osh",30000,4.6,"Andijon","Andijon oshi",40.7821,72.3442),
            ("Fargona Plov","osh",33000,4.7,"Fargona","Fargona plovi",40.3842,71.7843),
            ("Istanbul Kebab House","kebab",55000,4.8,"Istanbul","Turkiya kebabi",41.0082,28.9784),
            ("Dubai Mall Food Court","fastfood",60000,4.7,"Dubai","Dubai taomlari",25.1972,55.2744),
        ]
        c.executemany("INSERT INTO places(name,cat,price,rating,city,desc,lat,lng) VALUES(?,?,?,?,?,?,?,?)", defaults)
    if c.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 0:
        c.executemany("INSERT INTO coupons(code,discount) VALUES(?,?)", [("AI10",10000),("OSH5",5000),("YANGI",15000)])
    # Demo user
    if not c.execute("SELECT 1 FROM users WHERE phone=?", ("+998901234567",)).fetchone():
        c.execute("INSERT INTO users(name,phone,password,city,bonus,created) VALUES(?,?,?,?,?,?)",
                  ("Demo User","+998901234567",hash_pw("123456"),"Toshkent",5000,time.time()))
    c.commit(); c.close()

def hash_pw(pw: str) -> str:
    return hashlib.sha256(("aimaps-salt-" + pw).encode()).hexdigest()

def make_token(phone: str) -> str:
    return secrets.token_hex(16) + "." + hashlib.sha256(phone.encode()).hexdigest()[:12]

# Tokenlar xotirada — server qayta ishga tushsa qayta kirish kerak
TOKENS = {}

def get_user(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization[7:]
    return TOKENS.get(token)

def require_user(authorization: Optional[str] = Header(None)):
    u = get_user(authorization)
    if not u:
        raise HTTPException(401, "Avval kiring — Authorization: Bearer <token> kerak")
    return u

def row_to_place(r) -> dict:
    return {"id": r["id"], "name": r["name"], "cat": r["cat"], "price": r["price"],
            "rating": r["rating"], "city": r["city"], "desc": r["desc"],
            "lat": r["lat"], "lng": r["lng"], "owner_phone": r["owner_phone"]}

init_db()

# ---------- MODELLAR ----------
class Register(BaseModel):
    name: str = Field(min_length=2)
    phone: str = Field(min_length=9)
    password: str = Field(min_length=6)
    city: Optional[str] = "Toshkent"

class Login(BaseModel):
    phone: str
    password: str

class PlaceIn(BaseModel):
    name: str
    cat: str = "osh"
    price: int = 0
    rating: float = 5.0
    city: str = "Toshkent"
    desc: str = ""
    lat: float = 41.2995
    lng: float = 69.2401

class OrderIn(BaseModel):
    items: List[str]
    total: int
    phone: str = "guest"
    address: str = ""
    coupon: Optional[str] = None

class ReviewIn(BaseModel):
    place_id: int
    user: str = "Mehmon"
    stars: int = Field(ge=1, le=5)
    text: str = ""

class AdIn(BaseModel):
    business: str
    package: str
    phone: str

class StatusIn(BaseModel):
    status: str

# ---------- SAYT + HEALTH ----------
@app.get("/", include_in_schema=False)
def serve_index():
    if INDEX_FILE.exists():
        return FileResponse(INDEX_FILE, media_type="text/html")
    return JSONResponse({"app": "AI Maps", "status": "ishlayapti", "note": "index.html topilmadi — repo ildiziga yuklang"})

@app.get("/index.html", include_in_schema=False)
def serve_index2():
    return serve_index()

@app.get("/health")
def health():
    return {"ok": True, "app": "AI Maps", "version": "2.0.0", "time": time.time(), "db": DB_PATH}

@app.get("/healthz", include_in_schema=False)
def healthz():
    return PlainTextResponse("ok")

@app.get("/api")
def api_home():
    return {"app": "AI Maps", "status": "ishlayapti ✅", "version": "2.0.0", "docs": "/docs"}

@app.get("/{fname}", include_in_schema=False)
def serve_static(fname: str):
    allowed = {"styles.css": "text/css", "app.js": "application/javascript",
               "manifest.json": "application/json", "sw.js": "application/javascript",
               "favicon.ico": "image/x-icon"}
    if fname in allowed:
        f = BASE_DIR / fname
        if f.exists():
            return FileResponse(f, media_type=allowed[fname])
    return JSONResponse({"detail": "Not found"}, status_code=404)

# ---------- AUTH ----------
@app.post("/register")
def register(data: Register):
    c = db()
    if c.execute("SELECT 1 FROM users WHERE phone=?", (data.phone,)).fetchone():
        c.close(); raise HTTPException(400, "Bu telefon allaqachon ro'yxatdan o'tgan")
    c.execute("INSERT INTO users(name,phone,password,city,bonus,created) VALUES(?,?,?,?,?,?)",
              (data.name, data.phone, hash_pw(data.password), data.city, 0, time.time()))
    c.commit(); c.close()
    token = make_token(data.phone)
    TOKENS[token] = {"name": data.name, "phone": data.phone, "city": data.city}
    return {"ok": True, "token": token, "user": {"name": data.name, "phone": data.phone, "city": data.city, "bonus": 0}}

@app.post("/login")
def login(data: Login):
    c = db()
    r = c.execute("SELECT * FROM users WHERE phone=?", (data.phone,)).fetchone()
    c.close()
    if not r or r["password"] != hash_pw(data.password):
        raise HTTPException(400, "Telefon yoki parol noto'g'ri")
    token = make_token(data.phone)
    TOKENS[token] = {"name": r["name"], "phone": r["phone"], "city": r["city"]}
    return {"ok": True, "token": token, "user": {"name": r["name"], "phone": r["phone"], "city": r["city"], "bonus": r["bonus"]}}

@app.get("/me")
def me(user=Depends(require_user)):
    return {"ok": True, "user": user}

@app.get("/users")
def users():
    c = db(); rows = c.execute("SELECT name,phone,city,bonus FROM users").fetchall(); c.close()
    return [{"name": r["name"], "phone": r["phone"], "city": r["city"], "bonus": r["bonus"]} for r in rows]

# ---------- JOYLAR ----------
@app.get("/places")
def get_places(city: Optional[str] = None, cat: Optional[str] = None, q: Optional[str] = None,
               sort: Optional[str] = None, limit: int = 100):
    c = db()
    sql = "SELECT * FROM places WHERE 1=1"; args = []
    if city: sql += " AND LOWER(city)=LOWER(?)"; args.append(city)
    if cat: sql += " AND cat=?"; args.append(cat)
    if q: sql += " AND (LOWER(name) LIKE ? OR LOWER(city) LIKE ?)"; args += [f"%{q.lower()}%", f"%{q.lower()}%"]
    if sort == "cheap": sql += " ORDER BY price ASC"
    elif sort == "rating": sql += " ORDER BY rating DESC"
    else: sql += " ORDER BY rating DESC"
    sql += " LIMIT ?"; args.append(limit)
    rows = c.execute(sql, args).fetchall(); c.close()
    return [row_to_place(r) for r in rows]

@app.get("/places/{place_id}")
def get_place(place_id: int):
    c = db(); r = c.execute("SELECT * FROM places WHERE id=?", (place_id,)).fetchone(); c.close()
    if not r: raise HTTPException(404, "Joy topilmadi")
    return row_to_place(r)

@app.post("/places")
def add_place(p: PlaceIn, user=Depends(require_user)):
    c = db()
    cur = c.execute("INSERT INTO places(name,cat,price,rating,city,desc,lat,lng,owner_phone) VALUES(?,?,?,?,?,?,?,?,?)",
                    (p.name, p.cat, p.price, p.rating, p.city, p.desc, p.lat, p.lng, user["phone"]))
    c.commit(); nid = cur.lastrowid; c.close()
    return {"ok": True, "place": {**p.model_dump(), "id": nid}}

@app.get("/cheapest-osh")
def cheapest_osh():
    c = db(); rows = c.execute("SELECT * FROM places WHERE cat='osh' ORDER BY price ASC LIMIT 5").fetchall(); c.close()
    return [row_to_place(r) for r in rows]

@app.get("/nearby")
def nearby(lat: float, lng: float, km: float = 10):
    # Oddiy masofa — real GPS bilan ishlaydi
    c = db(); rows = c.execute("SELECT * FROM places").fetchall(); c.close()
    out = []
    for r in rows:
        d = ((r["lat"]-lat)**2 + (r["lng"]-lng)**2) ** 0.5 * 111
        if d <= km:
            p = row_to_place(r); p["distance_km"] = round(d, 2); out.append(p)
    return sorted(out, key=lambda x: x["distance_km"])

# ---------- BUYURTMA ----------
@app.post("/orders")
def create_order(o: OrderIn):
    c = db()
    discount = 0
    if o.coupon:
        r = c.execute("SELECT * FROM coupons WHERE code=? AND active=1", (o.coupon,)).fetchone()
        if r: discount = r["discount"]
    final = max(0, o.total - discount)
    oid = f"AIM-{int(time.time())%100000}"
    c.execute("INSERT INTO orders(id,items,total,discount,final_total,phone,address,status,created) VALUES(?,?,?,?,?,?,?,?,?)",
              (oid, json.dumps(o.items, ensure_ascii=False), o.total, discount, final, o.phone, o.address, "Qabul qilindi", time.time()))
    # Bonus 5%
    u = c.execute("SELECT * FROM users WHERE phone=?", (o.phone,)).fetchone()
    if u:
        c.execute("UPDATE users SET bonus=bonus+? WHERE phone=?", (int(final*0.05), o.phone))
    c.commit(); c.close()
    return {"ok": True, "order": {"id": oid, "items": o.items, "total": o.total, "discount": discount,
            "final_total": final, "status": "Qabul qilindi", "bonus": int(final*0.05)}}

@app.get("/orders")
def list_orders(phone: Optional[str] = None, status: Optional[str] = None):
    c = db(); sql = "SELECT * FROM orders WHERE 1=1"; args = []
    if phone: sql += " AND phone=?"; args.append(phone)
    if status: sql += " AND status=?"; args.append(status)
    sql += " ORDER BY created DESC"
    rows = c.execute(sql, args).fetchall(); c.close()
    return [{"id": r["id"], "items": json.loads(r["items"]), "total": r["total"], "discount": r["discount"],
             "final_total": r["final_total"], "phone": r["phone"], "address": r["address"],
             "status": r["status"], "courier": r["courier"], "created": r["created"]} for r in rows]

@app.post("/orders/{order_id}/status")
def change_status(order_id: str, s: StatusIn, user=Depends(require_user)):
    allowed = ["Qabul qilindi","Tayyorlanmoqda","Kurerda","Yetkazildi","Bekor qilindi"]
    if s.status not in allowed:
        raise HTTPException(400, f"Status bunday bo'lmaydi: {allowed}")
    c = db()
    if not c.execute("SELECT 1 FROM orders WHERE id=?", (order_id,)).fetchone():
        c.close(); raise HTTPException(404, "Buyurtma topilmadi")
    c.execute("UPDATE orders SET status=? WHERE id=?", (s.status, order_id)); c.commit(); c.close()
    return {"ok": True, "order_id": order_id, "status": s.status}

@app.post("/orders/{order_id}/take")
def take_order(order_id: str, user=Depends(require_user)):
    # Kurer buyurtmani oladi
    c = db()
    if not c.execute("SELECT 1 FROM orders WHERE id=?", (order_id,)).fetchone():
        c.close(); raise HTTPException(404, "Buyurtma topilmadi")
    c.execute("UPDATE orders SET courier=?, status='Kurerda' WHERE id=?", (user["phone"], order_id)); c.commit(); c.close()
    return {"ok": True, "order_id": order_id, "courier": user["phone"], "status": "Kurerda"}

# ---------- SHARHLAR ----------
@app.post("/reviews")
def add_review(r: ReviewIn):
    c = db()
    if not c.execute("SELECT 1 FROM places WHERE id=?", (r.place_id,)).fetchone():
        c.close(); raise HTTPException(404, "Joy topilmadi")
    c.execute("INSERT INTO reviews(place_id,user,stars,text,created) VALUES(?,?,?,?,?)",
              (r.place_id, r.user, r.stars, r.text, time.time()))
    # Reytingni yangilash — o'rtacha
    avg = c.execute("SELECT AVG(stars) FROM reviews WHERE place_id=?", (r.place_id,)).fetchone()[0]
    c.execute("UPDATE places SET rating=? WHERE id=?", (round(avg, 1), r.place_id))
    c.commit(); c.close()
    return {"ok": True, "new_rating": round(avg, 1)}

@app.get("/reviews/{place_id}")
def get_reviews(place_id: int):
    c = db(); rows = c.execute("SELECT * FROM reviews WHERE place_id=? ORDER BY created DESC", (place_id,)).fetchall(); c.close()
    return [{"user": r["user"], "stars": r["stars"], "text": r["text"], "created": r["created"]} for r in rows]

# ---------- KUPON / HISOB / OB-HAVO / BIZNES / DUNYO ----------
@app.get("/coupons")
def coupons():
    c = db(); rows = c.execute("SELECT * FROM coupons WHERE active=1").fetchall(); c.close()
    return [{"code": r["code"], "discount": r["discount"], "active": True} for r in rows]

@app.get("/split")
def split_bill(total: int, people: int):
    if people <= 0: raise HTTPException(400, "Kishi soni 0 dan katta bo'lsin")
    return {"total": total, "people": people, "per_person": round(total/people)}

@app.get("/weather/{city}")
def weather(city: str):
    # Real: Open-Meteo (bepul, kalit kerak emas). Internet bo'lmasa demo.
    coords = {"toshkent": (41.2995,69.2401), "samarqand": (39.655,66.975), "buxoro": (39.7747,64.4286),
              "xiva": (41.3775,60.3567), "andijon": (40.7821,72.3442), "fargona": (40.3842,71.7843),
              "istanbul": (41.0082,28.9784), "dubai": (25.1972,55.2744), "moskva": (55.7558,37.6173),
              "london": (51.5074,-0.1278), "seoul": (37.5665,126.978), "new york": (40.7128,-74.006)}
    lat, lng = coords.get(city.lower(), (41.2995,69.2401))
    try:
        url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lng}&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read())
        cur = data.get("current", {})
        return {"city": city, "temp": cur.get("temperature_2m"), "humidity": cur.get("relative_humidity_2m"),
                "wind": cur.get("wind_speed_10m"), "weather_code": cur.get("weather_code"),
                "source": "Open-Meteo (real)", "advice": "Ob-havo real — shunga qarab joy tanlang"}
    except Exception:
        return {"city": city, "temp": 18, "condition": "Quyoshli", "humidity": 42, "wind": 3,
                "source": "demo (internet yo'q)", "advice": "Bugun salqin park tavsiya qilamiz"}

PRICES = {"BOSHLANGICH": 99000, "PRO": 249000, "PREMIUM": 499000}

@app.post("/ads/buy")
def buy_ad(data: AdIn, user=Depends(require_user)):
    if data.package not in PRICES:
        raise HTTPException(400, "Bunday paket yo'q")
    c = db()
    c.execute("INSERT INTO businesses(name,phone,package,price,created) VALUES(?,?,?,?,?)",
              (data.business, data.phone, data.package, PRICES[data.package], time.time()))
    c.commit(); c.close()
    return {"ok": True, "business": data.business, "package": data.package,
            "price": PRICES[data.package], "status": "Faol 🟢"}

@app.get("/ads/packages")
def ad_packages():
    return [
        {"name": "BOSHLANGICH", "price": 99000, "features": ["Qidiruvda yuqori chiqish", "5 ta push-xabar"]},
        {"name": "PRO", "price": 249000, "features": ["Banner", "1-o'rin", "15 ta push", "Haftalik hisobot"]},
        {"name": "PREMIUM", "price": 499000, "features": ["Hamma joyda birinchi", "Cheksiz push", "Video sharh", "Shaxsiy menejer"]},
    ]

@app.get("/taxi-price")
def taxi_price(distance_km: float = 5):
    return {"min": int(distance_km*5000), "max": int(distance_km*6400), "minutes": int(distance_km*3.6)}

@app.get("/report/weekly")
def weekly_report(phone: str = "guest"):
    c = db()
    rows = c.execute("SELECT * FROM orders WHERE phone=?", (phone,)).fetchall(); c.close()
    total = sum(r["final_total"] for r in rows)
    return {"orders": len(rows), "spent": total, "top_food": "Osh", "bonus": int(total*0.05)}

@app.get("/events")
def events():
    return [{"name": "Osh festivali", "place": "Amir Temur xiyoboni", "day": "Shanba"}]

WORLD_PLACES = [
    {"id": 101, "name": "Osh Markazi", "city": "Toshkent", "country": "Ozbekiston", "region": "Osiyo", "lat": 41.2995, "lng": 69.2401, "rating": 4.9},
    {"id": 201, "name": "Istanbul Kebab House", "city": "Istanbul", "country": "Turkiya", "region": "Yevropa", "lat": 41.0082, "lng": 28.9784, "rating": 4.8},
    {"id": 301, "name": "Dubai Mall Food Court", "city": "Dubai", "country": "BAA", "region": "Osiyo", "lat": 25.1972, "lng": 55.2744, "rating": 4.7},
    {"id": 401, "name": "Moskva Plov", "city": "Moskva", "country": "Rossiya", "region": "Yevropa", "lat": 55.7558, "lng": 37.6173, "rating": 4.7},
    {"id": 501, "name": "London Fish & Chips", "city": "London", "country": "Angliya", "region": "Yevropa", "lat": 51.5074, "lng": -0.1278, "rating": 4.5},
    {"id": 601, "name": "Seoul BBQ", "city": "Seoul", "country": "Koreya", "region": "Osiyo", "lat": 37.5665, "lng": 126.9780, "rating": 4.8},
    {"id": 701, "name": "New York Pizza", "city": "New York", "country": "AQSH", "region": "AQSH", "lat": 40.7128, "lng": -74.0060, "rating": 4.6},
]

@app.get("/world")
def world_places(country: Optional[str] = None, region: Optional[str] = None, q: Optional[str] = None):
    out = WORLD_PLACES
    if country: out = [p for p in out if p["country"].lower() == country.lower()]
    if region: out = [p for p in out if p["region"].lower() == region.lower()]
    if q: out = [p for p in out if q.lower() in (p["name"]+p["city"]+p["country"]).lower()]
    return out

@app.get("/world/countries")
def world_countries():
    return sorted({p["country"] for p in WORLD_PLACES})

@app.get("/admin/stats")
def admin_stats(user=Depends(require_user)):
    c = db()
    stats = {
        "users": c.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "places": c.execute("SELECT COUNT(*) FROM places").fetchone()[0],
        "orders": c.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
        "revenue": c.execute("SELECT COALESCE(SUM(final_total),0) FROM orders").fetchone()[0],
        "reviews": c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0],
    }
    c.close(); return stats

if __name__ == "__main__":
    import uvicorn
    print(f"AI Maps v2 ishga tushdi -> http://0.0.0.0:{PORT}  |  /health  |  /docs")
    uvicorn.run(app, host="0.0.0.0", port=PORT)
