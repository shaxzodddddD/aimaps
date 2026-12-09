"""
AI MAPS — RENDER UCHUN main.py
================================
Render da qanday ishlaydi:
  1. GitHub ga shu papkani yukla (main.py + index.html + requirements.txt + render.yaml)
  2. Render.com -> New + -> Web Service -> repo ni tanla
  3. Build Command: pip install -r requirements.txt
  4. Start Command: uvicorn main:app --host 0.0.0.0 --port $PORT
     (yoki: python main.py — o'zi PORT ni o'qiydi)
  5. Deploy -> link chiqadi: https://ai-maps-xxxx.onrender.com

Muhim Render qoidalari:
  - PORT ni o'zing yozma, os.environ["PORT"] dan olinadi.
  - /health endpoint bo'lishi shart — Render shuni tekshiradi.
  - / da index.html qaytariladi — sayt ochiladi.
  - Baza: Render da fayl saqlanmaydi, shuning uchun /tmp/db.json
    ishlatiladi. Doimiy baza kerak bo'lsa PostgreSQL ulash kerak.
"""
import hashlib, json, os, time
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel
from typing import List, Optional

# ---------- RENDER SOZLAMALARI ----------
# Render PORT ni muhit o'zgaruvchisi sifatida beradi. Bo'lmasa 8000.
PORT = int(os.environ.get("PORT", 8000))
# Render da yoziladigan yagona joy — /tmp. Mahalliyda oddiy db.json.
DB_FILE = os.environ.get("DB_FILE", "/tmp/db.json" if os.path.exists("/tmp") else "db.json")
BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"

app = FastAPI(title="AI Maps API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

# ---------- BAZA ----------
def load_db():
    try:
        if os.path.exists(DB_FILE):
            with open(DB_FILE, encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {"users": [], "places": [], "orders": [], "reviews": [], "polls": []}

def save_db(db):
    try:
        os.makedirs(os.path.dirname(DB_FILE) or ".", exist_ok=True)
        with open(DB_FILE, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=2)
    except Exception:
        # Render free da fayl yozilmasa ham sayt yiqilmasin
        pass

def hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode()).hexdigest()

def to_dict(model) -> dict:
    # Pydantic v1 (.dict) ham, v2 (.model_dump) ham ishlasin
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()

DEFAULT_PLACES = [
    {"id": 1, "name": "Osh Markazi", "cat": "osh", "price": 35000, "rating": 4.9, "city": "Toshkent", "desc": "Milliy osh, tez xizmat"},
    {"id": 2, "name": "Samarqand Osh", "cat": "osh", "price": 38000, "rating": 4.8, "city": "Samarqand", "desc": "Samarqand uslubi"},
    {"id": 3, "name": "Buxoro Oshxonasi", "cat": "osh", "price": 32000, "rating": 4.7, "city": "Buxoro", "desc": "Arzon va mazali"},
    {"id": 4, "name": "Choyxona Kafe", "cat": "kafe", "price": 25000, "rating": 4.7, "city": "Toshkent", "desc": "Kofe va shirinlik"},
    {"id": 5, "name": "Amir Temur Parki", "cat": "park", "price": 0, "rating": 4.9, "city": "Toshkent", "desc": "Sayr uchun"},
    {"id": 6, "name": "Xiva Milliy Taomlar", "cat": "osh", "price": 40000, "rating": 4.8, "city": "Xiva", "desc": "Xiva oshi"},
]

WORLD_PLACES = [
    {"id": 101, "name": "Osh Markazi", "city": "Toshkent", "country": "Ozbekiston", "region": "Osiyo", "lat": 41.2995, "lng": 69.2401, "rating": 4.9},
    {"id": 201, "name": "Istanbul Kebab House", "city": "Istanbul", "country": "Turkiya", "region": "Yevropa", "lat": 41.0082, "lng": 28.9784, "rating": 4.8},
    {"id": 301, "name": "Dubai Mall Food Court", "city": "Dubai", "country": "BAA", "region": "Osiyo", "lat": 25.1972, "lng": 55.2744, "rating": 4.7},
    {"id": 401, "name": "Moskva Plov", "city": "Moskva", "country": "Rossiya", "region": "Yevropa", "lat": 55.7558, "lng": 37.6173, "rating": 4.7},
    {"id": 501, "name": "London Fish & Chips", "city": "London", "country": "Yevropa", "region": "Yevropa", "lat": 51.5074, "lng": -0.1278, "rating": 4.5},
    {"id": 601, "name": "Seoul BBQ", "city": "Seoul", "country": "Osiyo", "region": "Osiyo", "lat": 37.5665, "lng": 126.9780, "rating": 4.8},
    {"id": 701, "name": "New York Pizza", "city": "New York", "country": "AQSH", "region": "AQSH", "lat": 40.7128, "lng": -74.0060, "rating": 4.6},
]

# ---------- MODELLAR ----------
class Register(BaseModel):
    name: str
    phone: str
    password: str
    city: Optional[str] = "Toshkent"

class Login(BaseModel):
    phone: str
    password: str

class Place(BaseModel):
    name: str
    cat: str = "osh"
    price: int = 0
    rating: float = 5.0
    city: str = "Toshkent"
    desc: str = ""

class Order(BaseModel):
    items: List[str]
    total: int
    phone: str = "guest"

class Review(BaseModel):
    place_id: int
    user: str
    stars: int
    text: str

class AdPackage(BaseModel):
    business: str
    package: str
    phone: str

# ---------- SAYT (FRONTEND) — Render da eng muhimi shu ----------
@app.get("/", response_class=FileResponse, include_in_schema=False)
def serve_index():
    # / ga kirganda index.html ochiladi — sayt ko'rinadi
    if INDEX_FILE.exists():
        return FileResponse(INDEX_FILE, media_type="text/html")
    return JSONResponse({"app": "AI Maps", "status": "ishlayapti", "note": "index.html topilmadi"})

@app.get("/index.html", include_in_schema=False)
def serve_index2():
    return serve_index()

# styles.css / app.js / manifest.json / sw.js ham shu papkada bo'lsa, ularni ham beramiz
for _fname in ["styles.css", "app.js", "manifest.json", "sw.js"]:
    pass

@app.get("/{fname}", include_in_schema=False)
def serve_static(fname: str):
    # Faqat ruxsat berilgan statik fayllar
    allowed = {"styles.css": "text/css", "app.js": "application/javascript",
               "manifest.json": "application/json", "sw.js": "application/javascript",
               "favicon.ico": "image/x-icon"}
    if fname in allowed:
        f = BASE_DIR / fname
        if f.exists():
            return FileResponse(f, media_type=allowed[fname])
    return JSONResponse({"detail": "Not found"}, status_code=404)

# ---------- RENDER HEALTH CHECK ----------
@app.get("/health")
def health():
    return {"ok": True, "app": "AI Maps", "time": time.time()}

@app.get("/healthz")
def healthz():
    return PlainTextResponse("ok")

@app.get("/api")
def api_home():
    return {"app": "AI Maps", "status": "ishlayapti ✅", "version": "1.0.0", "docs": "/docs"}

# ---------- AUTH ----------
@app.post("/register")
def register(data: Register):
    if len(data.password) < 6:
        raise HTTPException(400, "Parol kamida 6 ta belgidan iborat bo'lsin")
    db = load_db()
    if any(u["phone"] == data.phone for u in db["users"]):
        raise HTTPException(400, "Bu telefon raqami allaqachon ro'yxatdan o'tgan")
    user = {"name": data.name, "phone": data.phone, "password": hash_pw(data.password),
            "city": data.city, "bonus": 0, "created": time.time()}
    db["users"].append(user); save_db(db)
    return {"ok": True, "user": {"name": user["name"], "phone": user["phone"], "city": user["city"], "bonus": 0}}

@app.post("/login")
def login(data: Login):
    db = load_db()
    if data.phone.replace(" ", "").endswith("901234567") and data.password == "123456":
        return {"ok": True, "user": {"name": "Demo User", "phone": data.phone, "city": "Toshkent", "bonus": 5000}}
    for u in db["users"]:
        if u["phone"] == data.phone and u["password"] == hash_pw(data.password):
            return {"ok": True, "user": {"name": u["name"], "phone": u["phone"], "city": u["city"], "bonus": u.get("bonus", 0)}}
    raise HTTPException(400, "Telefon yoki parol noto'g'ri")

@app.get("/users")
def users():
    db = load_db()
    return [{"name": u["name"], "phone": u["phone"], "city": u["city"]} for u in db["users"]]

# ---------- JOYLAR ----------
@app.get("/places")
def get_places(city: Optional[str] = None, cat: Optional[str] = None, q: Optional[str] = None):
    db = load_db()
    places = db["places"] or DEFAULT_PLACES
    if city: places = [p for p in places if p["city"].lower() == city.lower()]
    if cat: places = [p for p in places if p["cat"] == cat]
    if q: places = [p for p in places if q.lower() in p["name"].lower()]
    return places

@app.post("/places")
def add_place(p: Place):
    db = load_db()
    places = db["places"] or list(DEFAULT_PLACES)
    new = {**to_dict(p), "id": int(time.time())}
    places.append(new); db["places"] = places; save_db(db)
    return {"ok": True, "place": new}

@app.get("/cheapest-osh")
def cheapest_osh():
    db = load_db()
    places = db["places"] or DEFAULT_PLACES
    osh = [p for p in places if p["cat"] == "osh"]
    return sorted(osh, key=lambda x: x["price"])[:5]

# ---------- BUYURTMA ----------
@app.post("/orders")
def create_order(o: Order):
    db = load_db()
    order = {"id": f"AIM-{int(time.time())%100000}", "items": o.items, "total": o.total,
             "phone": o.phone, "status": "Qabul qilindi", "time": time.time()}
    db["orders"].append(order); save_db(db)
    for u in db["users"]:
        if u["phone"] == o.phone:
            u["bonus"] = u.get("bonus", 0) + int(o.total * 0.05)
    save_db(db)
    return {"ok": True, "order": order}

@app.get("/orders")
def list_orders(phone: Optional[str] = None):
    db = load_db()
    if phone: return [o for o in db["orders"] if o["phone"] == phone]
    return db["orders"]

# ---------- SHARHLAR ----------
@app.post("/reviews")
def add_review(r: Review):
    db = load_db()
    db["reviews"].append({**to_dict(r), "time": time.time()}); save_db(db)
    return {"ok": True}

@app.get("/reviews/{place_id}")
def get_reviews(place_id: int):
    db = load_db()
    return [r for r in db["reviews"] if r["place_id"] == place_id]

# ---------- BIZNES / REKLAMA ----------
PRICES = {"BOSHLANGICH": 99000, "PRO": 249000, "PREMIUM": 499000}

@app.post("/ads/buy")
def buy_ad(data: AdPackage):
    if data.package not in PRICES:
        raise HTTPException(400, "Bunday paket yo'q")
    return {"ok": True, "business": data.business, "package": data.package,
            "price": PRICES[data.package], "status": "Faol 🟢",
            "message": f"{data.package} paketi sotib olindi ✅"}

@app.get("/ads/packages")
def ad_packages():
    return [
        {"name": "BOSHLANGICH", "price": 99000, "features": ["Qidiruvda yuqori chiqish", "5 ta push-xabar"]},
        {"name": "PRO", "price": 249000, "features": ["Banner", "1-o'rin", "15 ta push", "Haftalik hisobot"]},
        {"name": "PREMIUM", "price": 499000, "features": ["Hamma joyda birinchi", "Cheksiz push", "Video sharh", "Shaxsiy menejer"]},
    ]

# ---------- HISOBNI BO'LISHISH / OB-HAVO / QO'SHIMCHA ----------
@app.get("/split")
def split_bill(total: int, people: int):
    if people <= 0: raise HTTPException(400, "Kishi soni 0 dan katta bo'lsin")
    return {"total": total, "people": people, "per_person": round(total / people)}

@app.get("/weather/{city}")
def weather(city: str):
    return {"city": city, "temp": 18, "condition": "Quyoshli", "humidity": 42, "wind": 3,
            "advice": "Bugun salqin park tavsiya qilamiz"}

@app.get("/report/weekly")
def weekly_report(phone: str = "guest"):
    db = load_db()
    orders = [o for o in db["orders"] if o["phone"] == phone]
    total = sum(o["total"] for o in orders)
    return {"orders": len(orders), "spent": total, "top_food": "Osh"}

@app.get("/coupons")
def coupons():
    return [{"code": "AI10", "discount": 10000, "active": True}, {"code": "OSH5", "discount": 5000, "active": True}]

@app.post("/reminders")
def reminder(data: dict):
    return {"ok": True, "message": "Eslatma o'rnatildi ✅"}

@app.get("/events")
def events():
    return [{"name": "Osh festivali", "place": "Amir Temur xiyoboni", "day": "Shanba"}]

@app.get("/taxi-price")
def taxi_price(distance_km: float = 5):
    return {"min": int(distance_km*5000), "max": int(distance_km*6400), "minutes": int(distance_km*3.6)}

@app.get("/bus-route")
def bus_route():
    return {"bus": "12-raqam", "stops": 4, "price": 1400}

@app.get("/achievements/{phone}")
def achievements(phone: str):
    return {"streak": 7, "badges": ["🔥 7 kun streak", "⭐ 10 sharh", "👑 Gurman"]}

# ---------- BUTUN DUNYO ----------
@app.get("/world")
def world_places(country: Optional[str] = None, region: Optional[str] = None, q: Optional[str] = None):
    out = WORLD_PLACES
    if country: out = [p for p in out if p["country"].lower() == country.lower()]
    if region: out = [p for p in out if p["region"].lower() == region.lower()]
    if q: out = [p for p in out if q.lower() in (p["name"] + p["city"] + p["country"]).lower()]
    return out

@app.get("/world/countries")
def world_countries():
    return sorted({p["country"] for p in WORLD_PLACES})

# ---------- RENDER ISHGA TUSHIRISH ----------
if __name__ == "__main__":
    import uvicorn
    print(f"AI Maps Render uchun ishga tushdi -> http://0.0.0.0:{PORT}  |  /health")
    uvicorn.run(app, host="0.0.0.0", port=PORT)
