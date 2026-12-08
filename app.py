from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    g,
    session,
    jsonify,
    send_from_directory,
    flash
)

from raycrest_chatbot import (
    build_system_instruction,
    CHATBOT_TOOLS
)

import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import os
import json
import discord
from discord.ext import tasks
import asyncio
import threading
import re

from werkzeug.utils import secure_filename

from google import genai
from google.genai import types


app = Flask(__name__)
DATABASE = "/data/raycrest.db"

VIETNAM_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def vietnam_now():
    return datetime.now(VIETNAM_TZ)


# =========================================================
# CURRENT WEEK
# Tuần 21 bắt đầu Thứ Hai 28/09/2026
# Mỗi Thứ Hai tự động tăng thêm 1 tuần
# =========================================================

def get_current_week_name():

    base_date = datetime(2026, 9, 28).date()
    base_week = 21

    today = vietnam_now().date()

    weeks_passed = (
        today - base_date
    ).days // 7

    current_week_number = (
        base_week + weeks_passed
    )

    return f"Tuần {current_week_number}"

MANAGER_PASSWORD = "1213"
app.secret_key = "raycrest-secret-key"


# =========================================================
# GEMINI AI - INVENTORY SCANNER
# =========================================================

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

GEMINI_MODEL = "gemini-3.8-flash"


# =========================================================
# DISCORD BOT
# =========================================================

DISCORD_BOT_TOKEN = os.environ.get("DISCORD_BOT_TOKEN")

DISCORD_BILL_CHANNEL_ID = 1502195194299289640

DISCORD_LEADERBOARD_CHANNEL_ID = 1526048755889999882

DISCORD_LEADERBOARD_COLOR = 0xD9B86C


def get_gemini_client():

    if not GEMINI_API_KEY:
        raise RuntimeError(
            "GEMINI_API_KEY chưa được cấu hình."
        )

    return genai.Client(
        api_key=GEMINI_API_KEY
    )


@app.template_filter("money")
def money_format(value):
    try:
        if value is None:
            return "0"

        return "{:,.0f}".format(float(value)).replace(",", ".")
    except:
        return "0"
    

WAREHOUSE_UPLOAD_FOLDER = "/data/warehouse_images"

os.makedirs(
    WAREHOUSE_UPLOAD_FOLDER,
    exist_ok=True
)


WAREHOUSE_LEGACY_FOLDER = os.path.join(
    app.static_folder,
    "uploads",
    "warehouse"
)

ALLOWED_IMAGE_EXTENSIONS = {
    "png",
    "jpg",
    "jpeg",
    "webp"
}


def allowed_image(filename):

    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_IMAGE_EXTENSIONS
    )


# CB1: Giá bán 1.000$, nhà hàng thu 60%
COMBO_RESTAURANT_PRICE = 600
COMBO_STAFF_PRICE = 1000

# CB2: Giá bán 1.500$, nhà hàng thu 60%
SUB_COMBO_RESTAURANT_PRICE = 900
SUB_COMBO_STAFF_PRICE = 1500

WATER_RESTAURANT_PRICE = 50
WATER_STAFF_PRICE = 80

SMALL_BREAD_RESTAURANT_PRICE = 120
SMALL_BREAD_STAFF_PRICE = 200

BREAD_400_RESTAURANT_PRICE = 180
BREAD_400_STAFF_PRICE = 300

BREAD_600_RESTAURANT_PRICE = 240
BREAD_600_STAFF_PRICE = 400

WATER_PER_COMBO = 2
FREE_WATER_EVERY_COMBOS = 2


def get_week_number(week_name):
    numbers = "".join(ch for ch in week_name if ch.isdigit())
    return int(numbers) if numbers else 999


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(
            DATABASE,
            timeout=30
        )

        g.db.row_factory = sqlite3.Row

        g.db.execute(
            "PRAGMA busy_timeout = 30000"
        )

    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def add_column_if_missing(db, table, column, definition):
    columns = db.execute(f"PRAGMA table_info({table})").fetchall()
    column_names = [col["name"] for col in columns]

    if column not in column_names:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        db.commit()

def is_manager():
    return (
        "staff_name" in session
        and session.get("role") == "manager"
    )


def init_db():
    db = get_db()

    # =========================================================
    # DISCORD LEADERBOARD
    # Lưu tin nhắn bảng xếp hạng và chống gửi trùng
    # =========================================================

    db.execute("""
        CREATE TABLE IF NOT EXISTS discord_leaderboard (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            leaderboard_key TEXT UNIQUE NOT NULL,
            channel_id TEXT NOT NULL,
            message_id TEXT NOT NULL,
            week_name TEXT,
            created_at TEXT NOT NULL
        )
    """)

    db.commit()

    db.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            staff_name TEXT,
            week_name TEXT,
            combos INTEGER DEFAULT 0,
            sub_combo INTEGER DEFAULT 0,
            water_single INTEGER DEFAULT 0,
            small_bread INTEGER DEFAULT 0,
            bread_400 INTEGER DEFAULT 0,
            bread_600 INTEGER DEFAULT 0,
            restaurant_total INTEGER DEFAULT 0,
            staff_total INTEGER DEFAULT 0,
            profit INTEGER DEFAULT 0,
            free_water INTEGER DEFAULT 0,
            combo_water INTEGER DEFAULT 0,
            bill_done INTEGER DEFAULT 0,  -- legacy, no longer used
            bill_note TEXT DEFAULT '',  -- legacy, no longer used
            paid INTEGER DEFAULT 0,
            created_at TEXT
        )
    """)
    
    db.execute("""
        CREATE TABLE IF NOT EXISTS discord_imports (
            discord_message_id TEXT PRIMARY KEY,
            discord_user_id TEXT NOT NULL,
            staff_name TEXT NOT NULL,
            order_id INTEGER,
            raw_content TEXT,
            created_at TEXT
        )
    """)
    
    
    # =========================================================
    # STAFF WEEK SETTLEMENTS
    # Đối soát công nợ theo nhân viên + tuần
    # =========================================================
    db.execute("""
        CREATE TABLE IF NOT EXISTS staff_settlements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            staff_name TEXT NOT NULL,
            week_name TEXT NOT NULL,
            amount INTEGER NOT NULL DEFAULT 0,
            settled_at TEXT,
            settled_by TEXT,
            UNIQUE(staff_name, week_name)
        )
    """)
    
    
    # ==========================================
    # WEEKLY PAYMENT ADJUSTMENTS
    # ==========================================

    db.execute("""
        CREATE TABLE IF NOT EXISTS staff_week_payment_adjustments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            staff_name TEXT NOT NULL COLLATE NOCASE,
            week_name TEXT NOT NULL,
            bill_combos INTEGER NOT NULL,
            original_bill_combos INTEGER NOT NULL,
            original_total_combos INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            updated_by TEXT NOT NULL,
            UNIQUE(staff_name, week_name)
        )
    """)
    
    # Lưu riêng số CB1 và CB2 ghi Bill
    add_column_if_missing(
        db,
        "staff_week_payment_adjustments",
        "bill_cb1",
        "INTEGER"
    )

    add_column_if_missing(
        db,
        "staff_week_payment_adjustments",
        "bill_cb2",
        "INTEGER"
    )


    db.execute("""
        CREATE TABLE IF NOT EXISTS payment_adjustment_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            staff_name TEXT NOT NULL,
            week_name TEXT NOT NULL,
            old_bill_combos INTEGER NOT NULL,
            new_bill_combos INTEGER NOT NULL,
            changed_at TEXT NOT NULL,
            changed_by TEXT NOT NULL
        )
    """)
    
    for column in ("old_bill_cb1", "new_bill_cb1", "old_bill_cb2", "new_bill_cb2"):
        add_column_if_missing(db, "payment_adjustment_history", column, "INTEGER")
    

    db.commit()

    add_column_if_missing(db, "orders", "sub_combo", "INTEGER DEFAULT 0")
    add_column_if_missing(db, "orders", "small_bread", "INTEGER DEFAULT 0")
    add_column_if_missing(db, "orders", "bread_400", "INTEGER DEFAULT 0")
    add_column_if_missing(db, "orders", "bread_600", "INTEGER DEFAULT 0")
    add_column_if_missing(db, "orders", "bill_done", "INTEGER DEFAULT 0")
    add_column_if_missing(db, "orders", "bill_note", "TEXT DEFAULT ''")
    add_column_if_missing(db, "orders", "paid", "INTEGER DEFAULT 0")
    
    
    add_column_if_missing(
        db,
        "orders",
        "business_discount_percent",
        "INTEGER DEFAULT 0"
    )

    add_column_if_missing(
        db,
        "orders",
        "business_discount_amount",
        "INTEGER DEFAULT 0"
    )
      
    add_column_if_missing(
        db,
        "orders",
        "discount_type",
        "TEXT DEFAULT ''"
    )
    
    add_column_if_missing(
        db,
        "orders",
        "payment_method",
        "TEXT DEFAULT 'cash'"
    )
    
    
    # Staff
    db.execute("""
    CREATE TABLE IF NOT EXISTS staff (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        position TEXT DEFAULT 'Nhân Viên',
        role TEXT DEFAULT 'staff'
    )
    """)
    
        # =========================================================
    # REWARD PERIODS
    # Lưu từng kỳ phát thưởng đã chốt
    # =========================================================

    db.execute("""
        CREATE TABLE IF NOT EXISTS reward_periods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            week_name TEXT NOT NULL,

            period_name TEXT NOT NULL,

            reward_percent INTEGER NOT NULL,

            restaurant_revenue INTEGER DEFAULT 0,

            reward_pool INTEGER DEFAULT 0,

            total_points INTEGER DEFAULT 0,

            total_staff INTEGER DEFAULT 0,

            note TEXT DEFAULT '',

            closed_by TEXT,

            closed_at TEXT
        )
    """)


    # =========================================================
    # REWARD DETAILS
    # Snapshot tiền thưởng từng nhân viên
    # =========================================================

    db.execute("""
        CREATE TABLE IF NOT EXISTS reward_details (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            reward_period_id INTEGER NOT NULL,

            staff_name TEXT NOT NULL,

            points INTEGER DEFAULT 0,

            combos INTEGER DEFAULT 0,

            sub_combo INTEGER DEFAULT 0,

            restaurant_revenue INTEGER DEFAULT 0,

            reward_amount INTEGER DEFAULT 0,

            reward_ratio REAL DEFAULT 0,

            FOREIGN KEY (reward_period_id)
                REFERENCES reward_periods(id)
        )
    """)


    db.commit()
    
    
    # ==========================================
    # CREATE FIRST MANAGER IF NONE EXISTS
    # ==========================================

    manager_exists = db.execute("""
        SELECT id
        FROM staff
        WHERE role = 'manager'
        LIMIT 1
    """).fetchone()

    if manager_exists is None:
        db.execute("""
            INSERT OR IGNORE INTO staff (
                name,
                position,
                role
            )
            VALUES (?, ?, ?)
        """, (
            "Tommy",
            "Phó Giám Đốc",
            "manager"
        ))

    db.commit()
    
    
    add_column_if_missing(
        db,
        "staff",
        "discord_user_id",
        "TEXT DEFAULT ''"
    )
    
    db.execute("""
    CREATE TABLE IF NOT EXISTS warehouse (
        id INTEGER PRIMARY KEY AUTOINCREMENT,

        name TEXT NOT NULL,

        category TEXT DEFAULT 'Khác',

        quantity INTEGER DEFAULT 0,

        unit TEXT DEFAULT 'phần',

        image TEXT,

        note TEXT,

        created_at TEXT
    )
    """)
    
    db.execute("""
        UPDATE staff
        SET role = CASE
            WHEN position IN ('Giám Đốc', 'Phó Giám Đốc')
                THEN 'manager'
            ELSE 'staff'
        END
    """)

    db.commit()

    db.execute("""
        UPDATE staff
        SET position = ?, role = ?
        WHERE LOWER(name) = LOWER(?)
    """, ("Phó Giám Đốc", "manager", "Tommy"))

    db.execute("""
        UPDATE staff
        SET position = ?, role = ?
        WHERE LOWER(name) = LOWER(?)
    """, ("Nhân Viên", "staff", "Mia"))

    db.commit()
    
    db.execute("""
        CREATE TABLE IF NOT EXISTS cost_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_name TEXT UNIQUE,
            cost INTEGER DEFAULT 0
        )
    """)

    db.execute("""
     CREATE TABLE IF NOT EXISTS staff_advances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            staff_name TEXT,
            week_name TEXT,
            amount INTEGER DEFAULT 0,
            note TEXT DEFAULT '',
            created_at TEXT
        )
    """)
    
    add_column_if_missing(
        db,
            "staff_advances",
            "week_name",
            "TEXT DEFAULT 'Tuần 1'"
    )
    

    db.commit()
    
    
    # =========================================================
    # WAREHOUSE SCAN HISTORY
    # =========================================================
    
    # =========================================================
    # COMBO INGREDIENT HISTORY
    # Lịch sử nguyên liệu tự động trừ từ Discord Combo
    # =========================================================

    db.execute("""
        CREATE TABLE IF NOT EXISTS combo_ingredient_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            order_id INTEGER,
            discord_message_id TEXT,

            staff_name TEXT NOT NULL,
            week_name TEXT NOT NULL,

            combo_qty INTEGER DEFAULT 0,
            bread_qty INTEGER DEFAULT 0,
            water_qty INTEGER DEFAULT 0,

            corn_qty INTEGER DEFAULT 0,
            flavor_qty INTEGER DEFAULT 0,
            corn_powder_used INTEGER DEFAULT 0,
            raw_corn_used INTEGER DEFAULT 0,
            sauce_qty INTEGER DEFAULT 0,
            pure_water_qty INTEGER DEFAULT 0,

            status TEXT DEFAULT 'deducted',

            created_at TEXT NOT NULL,
            restored_at TEXT
        )
    """)
    
    
    combo_history_columns = [
        row["name"]
        for row in db.execute(
            "PRAGMA table_info(combo_ingredient_history)"
        ).fetchall()
    ]

    if "corn_powder_used" not in combo_history_columns:
        db.execute("""
            ALTER TABLE combo_ingredient_history
            ADD COLUMN corn_powder_used INTEGER DEFAULT 0
        """)

    if "raw_corn_used" not in combo_history_columns:
        db.execute("""
            ALTER TABLE combo_ingredient_history
            ADD COLUMN raw_corn_used INTEGER DEFAULT 0
        """)
    

    db.execute("""
        CREATE TABLE IF NOT EXISTS warehouse_scan_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scanned_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            item_count INTEGER DEFAULT 0
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS warehouse_scan_history_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            history_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            old_quantity INTEGER DEFAULT 0,
            new_quantity INTEGER DEFAULT 0,
            difference INTEGER DEFAULT 0,

            FOREIGN KEY (history_id)
                REFERENCES warehouse_scan_history(id)
        )
    """)

    db.commit()
    

    default_costs = [
        ("combo_3_2", 0),
        ("combo_4_4", 0),
        ("water", 0),
        ("bread_300", 0),
        ("bread_400", 0),
        ("bread_600", 0)
    ]

    for item, cost in default_costs:
        db.execute("""
            INSERT OR IGNORE INTO cost_settings (item_name, cost)
            VALUES (?, ?)
        """, (item, cost))


def calculate_order(combos, sub_combo, water_single, small_bread, bread_400, bread_600):
    restaurant_total = (
        combos * COMBO_RESTAURANT_PRICE
        + sub_combo * SUB_COMBO_RESTAURANT_PRICE
        + water_single * WATER_RESTAURANT_PRICE
        + small_bread * SMALL_BREAD_RESTAURANT_PRICE
        + bread_400 * BREAD_400_RESTAURANT_PRICE
        + bread_600 * BREAD_600_RESTAURANT_PRICE
    )

    staff_total = (
        combos * COMBO_STAFF_PRICE
        + sub_combo * SUB_COMBO_STAFF_PRICE
        + water_single * WATER_STAFF_PRICE
        + small_bread * SMALL_BREAD_STAFF_PRICE
        + bread_400 * BREAD_400_STAFF_PRICE
        + bread_600 * BREAD_600_STAFF_PRICE
    )

    profit = staff_total - restaurant_total
    combo_water = (combos * 4) + (sub_combo * 6)
    free_water = 0

    return {
        "restaurant_total": restaurant_total,
        "staff_total": staff_total,
        "profit": profit,
        "combo_water": combo_water,
        "free_water": free_water
    }
    
    

# =========================================================
# COMBO INGREDIENT RECIPE
# =========================================================

BREAD_PER_COMBO = 6
DRINK_PER_COMBO = 6

# =========================================================
# CB2 - INGREDIENT COST
# =========================================================

CB2_DEFAULT_INGREDIENT_COSTS = {
    "raw_corn": 28,
    "pure_water": 11,
    "flavor": 11,
    "sauce": 11,
    "fruit_juice": 11,
    "vegetable_juice": 11
}


def calculate_cb2_unit_cost(prices=None):

    if prices is None:
        prices = CB2_DEFAULT_INGREDIENT_COSTS

    corn_powder_cost = prices["raw_corn"] / 2

    bread_cost = (
        corn_powder_cost
        + prices["flavor"]
        + prices["sauce"]
    )

    drink_cost = (
        prices["pure_water"] * 2
        + prices["flavor"]
    )

    return (bread_cost * 6) + (drink_cost * 6)


def calculate_combo_ingredients(combo_qty):

    bread_qty = combo_qty * BREAD_PER_COMBO
    water_qty = combo_qty * DRINK_PER_COMBO

    corn_qty = bread_qty 
    sauce_qty = bread_qty

    flavor_qty = (
        bread_qty
        + water_qty
    )

    pure_water_qty = (
        water_qty * 2
    )

    return {
        "bread_qty": bread_qty,
        "water_qty": water_qty,

        "corn_qty": corn_qty,
        "flavor_qty": flavor_qty,
        "sauce_qty": sauce_qty,
        "pure_water_qty": pure_water_qty
    }


def deduct_combo_ingredients(
    db,
    order_id,
    discord_message_id,
    staff_name,
    week_name,
    combo_qty,
    created_at
):

    ingredients = calculate_combo_ingredients(combo_qty)

    # =====================================================
    # BỘT NGÔ / BẮP
    #
    # 1 bánh = 1 Bột ngô
    # 1 Bắp = 2 Bột ngô
    #
    # Ưu tiên:
    # 1. Dùng Bột ngô có sẵn
    # 2. Nếu thiếu -> dùng Bắp
    # =====================================================

    corn_needed = ingredients["corn_qty"]

    corn_powder_item = db.execute("""
        SELECT id, quantity
        FROM warehouse
        WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))
        LIMIT 1
    """, (
        "Bột ngô",
    )).fetchone()

    if not corn_powder_item:
        raise ValueError(
            "Không tìm thấy nguyên liệu 'Bột ngô' trong kho."
        )

    corn_powder_available = max(
        corn_powder_item["quantity"] or 0,
        0
    )

    # Dùng Bột ngô trước
    corn_powder_used = min(
        corn_needed,
        corn_powder_available
    )

    # Số Bột ngô còn thiếu
    corn_missing = (
        corn_needed
        - corn_powder_used
    )

    # Mỗi 1 Bắp tạo được 2 Bột ngô
    raw_corn_used = (
        (corn_missing + 1) // 2
        if corn_missing > 0
        else 0
    )

    # Nếu cần dùng Bắp
    raw_corn_item = None

    if raw_corn_used > 0:

        raw_corn_item = db.execute("""
            SELECT id, quantity
            FROM warehouse
            WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))
            LIMIT 1
        """, (
            "Cây bắp",
        )).fetchone()

        if not raw_corn_item:
            raise ValueError(
                "Không đủ Bột ngô và không tìm thấy 'Bắp' trong kho."
            )

        raw_corn_available = max(
            raw_corn_item["quantity"] or 0,
            0
        )

        if raw_corn_available < raw_corn_used:
            raise ValueError(
                "Không đủ Bột ngô và Bắp trong kho."
            )

    # =====================================================
    # KIỂM TRA CÁC NGUYÊN LIỆU KHÁC
    # =====================================================

    other_deductions = {
        "Hương vị": ingredients["flavor_qty"],
        "Sốt": ingredients["sauce_qty"],
        "Nước tinh khiết": ingredients["pure_water_qty"]
    }

    warehouse_items = {}

    for item_name, amount in other_deductions.items():

        item = db.execute("""
            SELECT id, quantity
            FROM warehouse
            WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))
            LIMIT 1
        """, (
            item_name,
        )).fetchone()

        if not item:
            raise ValueError(
                f"Không tìm thấy nguyên liệu '{item_name}' trong kho."
            )

        current_quantity = max(
            item["quantity"] or 0,
            0
        )

        if current_quantity < amount:
            raise ValueError(
                f"Không đủ nguyên liệu '{item_name}' trong kho."
            )

        warehouse_items[item_name] = item

    # =====================================================
    # TẤT CẢ ĐỦ -> BẮT ĐẦU TRỪ KHO
    # =====================================================

    # Trừ Bột ngô thực tế đã dùng
    if corn_powder_used > 0:

        db.execute("""
            UPDATE warehouse
            SET quantity = quantity - ?
            WHERE id = ?
        """, (
            corn_powder_used,
            corn_powder_item["id"]
        ))

    # Trừ Bắp nếu Bột ngô không đủ
    if raw_corn_used > 0:

        db.execute("""
            UPDATE warehouse
            SET quantity = quantity - ?
            WHERE id = ?
        """, (
            raw_corn_used,
            raw_corn_item["id"]
        ))

    # Trừ các nguyên liệu còn lại
    for item_name, amount in other_deductions.items():

        item = warehouse_items[item_name]

        db.execute("""
            UPDATE warehouse
            SET quantity = quantity - ?
            WHERE id = ?
        """, (
            amount,
            item["id"]
        ))

    # =====================================================
    # LƯU LỊCH SỬ
    # =====================================================

    db.execute("""
        INSERT INTO combo_ingredient_history (
            order_id,
            discord_message_id,
            staff_name,
            week_name,

            combo_qty,
            bread_qty,
            water_qty,

            corn_qty,
            corn_powder_used,
            raw_corn_used,
            flavor_qty,
            sauce_qty,
            pure_water_qty,

            status,
            created_at
        )
        VALUES (
            ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?, ?, ?,
            'deducted',
            ?
        )
    """, (
        order_id,
        str(discord_message_id),
        staff_name,
        week_name,

        combo_qty,
        ingredients["bread_qty"],
        ingredients["water_qty"],

        ingredients["corn_qty"],
        corn_powder_used,
        raw_corn_used,
        ingredients["flavor_qty"],
        ingredients["sauce_qty"],
        ingredients["pure_water_qty"],

        created_at
    ))

def restore_combo_ingredients(db, discord_message_id):

    history = db.execute("""
        SELECT *
        FROM combo_ingredient_history
        WHERE discord_message_id = ?
        LIMIT 1
    """, (
        str(discord_message_id),
    )).fetchone()

    # Không có lịch sử nguyên liệu
    if not history:
        return False

    # Đã hoàn kho rồi -> không hoàn lần nữa
    if history["status"] == "restored":
        return False

    warehouse_restores = {
        "Bột ngô": history["corn_powder_used"] or 0,
        "Cây bắp": history["raw_corn_used"] or 0,
        "Hương vị": history["flavor_qty"] or 0,
        "Sốt": history["sauce_qty"] or 0,
        "Nước tinh khiết": history["pure_water_qty"] or 0
    }

    # =========================================
    # CỘNG NGUYÊN LIỆU TRỞ LẠI WAREHOUSE
    # =========================================

    for item_name, amount in warehouse_restores.items():
               
        if amount <= 0:
            continue

        item = db.execute("""
            SELECT id, quantity
            FROM warehouse
            WHERE LOWER(TRIM(name)) = LOWER(TRIM(?))
            LIMIT 1
        """, (
            item_name,
        )).fetchone()

        if not item:
            raise ValueError(
                f"Không tìm thấy nguyên liệu '{item_name}' để hoàn kho."
            )

        current_quantity = item["quantity"] or 0

        new_quantity = current_quantity + amount

        db.execute("""
            UPDATE warehouse
            SET quantity = ?
            WHERE id = ?
        """, (
            new_quantity,
            item["id"]
        ))

    # =========================================
    # ĐÁNH DẤU HISTORY ĐÃ HOÀN KHO
    # =========================================

    restored_at = vietnam_now().strftime(
        "%Y-%m-%d %H:%M"
    )

    db.execute("""
        UPDATE combo_ingredient_history
        SET
            status = 'restored',
            restored_at = ?
        WHERE discord_message_id = ?
    """, (
        restored_at,
        str(discord_message_id)
    ))

    return True

# =========================================================
# COMBO INGREDIENT HISTORY API
# =========================================================

@app.route("/warehouse/combo-history")
def warehouse_combo_history():

    if "staff_name" not in session:
        return jsonify({
            "success": False,
            "error": "Bạn chưa đăng nhập."
        }), 401

    db = get_db()

    rows = db.execute("""
        SELECT
            id,
            order_id,
            discord_message_id,
            staff_name,
            week_name,

            combo_qty,
            bread_qty,
            water_qty,

            corn_qty,
            corn_powder_used,
            raw_corn_used,
            flavor_qty,
            sauce_qty,
            pure_water_qty,

            status,
            created_at,
            restored_at

        FROM combo_ingredient_history

        ORDER BY id DESC
        LIMIT 200
    """).fetchall()

    history = []

    for row in rows:

        history.append({
            "id": row["id"],

            "staff_name": row["staff_name"],
            "source": "Discord",

            "week_name": row["week_name"],

            "combo_qty": row["combo_qty"],
            "bread_qty": row["bread_qty"],
            "water_qty": row["water_qty"],

            "ingredients": [
                {
                    "name": "Bột ngô",
                    "quantity": row["corn_powder_used"]
                },
                {
                    "name": "Bắp",
                    "quantity": row["raw_corn_used"]
                },
                {
                    "name": "Hương vị",
                    "quantity": row["flavor_qty"]
                },
                {
                    "name": "Sốt",
                    "quantity": row["sauce_qty"]
                },
                {
                    "name": "Nước tinh khiết",
                    "quantity": row["pure_water_qty"]
                }
            ],

            "status": row["status"],

            "created_at": row["created_at"],
            "restored_at": row["restored_at"]
        })

    return jsonify({
        "success": True,
        "history": history
    })

# =========================================================
# DISCORD BILL BOT
# =========================================================

def get_current_bill_week(db):
    return get_current_week_name()


def ensure_discord_import_table():
    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    db.execute(
        "PRAGMA busy_timeout = 30000"
    )

    db.execute("""
        CREATE TABLE IF NOT EXISTS discord_imports (
            discord_message_id TEXT PRIMARY KEY,
            discord_user_id TEXT NOT NULL,
            staff_name TEXT NOT NULL,
            order_id INTEGER,
            raw_content TEXT,
            created_at TEXT
        )
    """)

    db.commit()
    db.close()


def import_discord_combo_bill(
    discord_message_id,
    discord_user_id,
    staff_name,
    combo_qty,
    combo_type,
    discount_percent,
    discount_type,
    payment_method,
    raw_content
):
    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    db.row_factory = sqlite3.Row

    db.execute(
        "PRAGMA busy_timeout = 30000"
    )

    try:
        # -----------------------------------------
        # CHỐNG NHẬP TRÙNG
        # -----------------------------------------

        existing = db.execute("""
            SELECT discord_message_id
            FROM discord_imports
            WHERE discord_message_id = ?
        """, (
            str(discord_message_id),
        )).fetchone()

        if existing:
            return False

        # -----------------------------------------
        # KIỂM TRA NHÂN VIÊN CÓ TRÊN WEBSITE
        # -----------------------------------------

        staff = db.execute("""
            SELECT id, name
            FROM staff
            WHERE LOWER(name) = LOWER(?)
            LIMIT 1
        """, (
            staff_name,
        )).fetchone()

        if not staff:
            print(
                f"[Discord] Không tìm thấy nhân viên: "
                f"{staff_name}"
            )
            return False

        real_staff_name = staff["name"]

        # -----------------------------------------
        # TUẦN HIỆN TẠI
        # -----------------------------------------

        week_name = get_current_bill_week(db)

        # -----------------------------------------
        # PHÂN BIỆT COMBO 1 VÀ COMBO 2
        # -----------------------------------------

        if combo_type == "CB2":
            combos = 0
            sub_combo = combo_qty
        else:
            combos = combo_qty
            sub_combo = 0

        water_single = 0
        small_bread = 0
        bread_400 = 0
        bread_600 = 0

        result = calculate_order(
            combos,
            sub_combo,
            water_single,
            small_bread,
            bread_400,
            bread_600
        )
        
        
        # =========================================
        # BUSINESS DISCOUNT
        # Nhà hàng chịu toàn bộ phần giảm giá
        # =========================================
        
        discount_percent = int(discount_percent or 0)

        if discount_percent not in (0, 10, 15, 20):
            discount_percent = 0

        if discount_percent == 0:
            discount_type = ""
        elif discount_type not in ("internal", "business"):
            discount_type = "internal"

        # Giá khách mua trước discount
        original_customer_total = result["staff_total"]

        # Số tiền giảm cho doanh nghiệp
        discount_amount = round(
            original_customer_total * discount_percent / 100
        )

        # Khách thực tế trả nhân viên
        result["staff_total"] = max(
            original_customer_total - discount_amount,
            0
        )

        # Nhà hàng chịu phần discount
        result["restaurant_total"] = max(
            result["restaurant_total"] - discount_amount,
            0
        )

        # Lợi nhuận nhân viên giữ nguyên
        result["profit"] = (
            result["staff_total"]
            - result["restaurant_total"]
        )
        
        # =========================================
        # PAYMENT METHOD
        # cash = nhân viên giữ tiền khách
        # bill = tiền khách vào ngân hàng nhà hàng
        # =========================================

        if payment_method not in ("cash", "bill"):
            payment_method = "cash"

        created_at = vietnam_now().strftime(
            "%Y-%m-%d %H:%M"
        )

        # -----------------------------------------
        # TẠO BILL
        # -----------------------------------------
        
        cursor = db.execute("""
            INSERT INTO orders (
                staff_name,
                week_name,
                combos,
                sub_combo,
                water_single,
                small_bread,
                bread_400,
                bread_600,
                restaurant_total,
                staff_total,
                profit,
                free_water,
                combo_water,
                business_discount_percent,
                business_discount_amount,
                discount_type,
                payment_method,
                bill_done,
                bill_note,
                paid,
                created_at
            )
            VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
        """, (
            real_staff_name,
            week_name,
            combos,
            sub_combo,
            water_single,
            small_bread,
            bread_400,
            bread_600,
            result["restaurant_total"],
            result["staff_total"],
            result["profit"],
            result["free_water"],
            result["combo_water"],
            discount_percent,
            discount_amount,
            discount_type,
            payment_method,
            0,
            "Discord Bot",
            1,
            created_at
        ))


        order_id = cursor.lastrowid
               
        # -----------------------------------------
        # TRỪ NGUYÊN LIỆU THEO LOẠI COMBO
        # -----------------------------------------

        # CB1: Chưa áp dụng công thức trừ kho mới.
        # CB2: Giữ nguyên công thức cũ 6 bánh + 6 nước.

        if combo_type == "CB2":
            deduct_combo_ingredients(
                db=db,
                order_id=order_id,
                discord_message_id=discord_message_id,
                staff_name=real_staff_name,
                week_name=week_name,
                combo_qty=combo_qty,
                created_at=created_at
            )

        # -----------------------------------------
        # LƯU MESSAGE ID
        # -----------------------------------------

        db.execute("""
            INSERT INTO discord_imports (
                discord_message_id,
                discord_user_id,
                staff_name,
                order_id,
                raw_content,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            str(discord_message_id),
            str(discord_user_id),
            real_staff_name,
            order_id,
            raw_content,
            created_at
        ))

        db.commit()

        print(
            f"[Discord] Đã nhập bill: "
            f"{real_staff_name} - "
            f"{combo_qty} CB - "
            f"{week_name}"
        )

        return True

    except Exception as e:
        db.rollback()

        print(
            "[Discord] Lỗi nhập bill:",
            e
        )

        return False

    finally:
        db.close()


# =========================================================
# DISCORD CLIENT
# =========================================================

discord_intents = discord.Intents.default()
discord_intents.message_content = True

discord_client = discord.Client(
    intents=discord_intents
)


@discord_client.event
async def on_ready():

    print(
        f"[Discord] Bot đã online: "
        f"{discord_client.user}",
        flush=True
    )

    # =============================================
    # KHỞI ĐỘNG RAYCREST LEADERBOARD
    # =============================================

    try:

        await initialize_discord_leaderboard()

    except Exception as e:

        print(
            "[Discord Leaderboard] Lỗi khởi động:",
            e,
            flush=True
        )


@discord_client.event
async def on_message(message):

    # Không đọc tin nhắn của bot
    if message.author.bot:
        return

    # Chỉ đọc đúng channel báo bill
    if message.channel.id != DISCORD_BILL_CHANNEL_ID:
        return

    discord_user_id = str(
        message.author.id
    )


    # =========================================
    # TÌM NHÂN VIÊN TỪ DATABASE
    # =========================================

    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    db.row_factory = sqlite3.Row

    db.execute(
        "PRAGMA busy_timeout = 30000"
    )

    try:

        staff = db.execute("""
            SELECT
                id,
                name,
                discord_user_id
            FROM staff
            WHERE discord_user_id = ?
            LIMIT 1
        """, (
            discord_user_id,
        )).fetchone()

    finally:
        db.close()


    # Discord chưa được liên kết với nhân viên
    if not staff:

        print(
            "[Discord] User chưa được liên kết:",
            discord_user_id,
            flush=True
        )

        return


    staff_name = staff["name"]
    content = message.content.strip()

    # -----------------------------------------
    # -----------------------------------------

    match = re.fullmatch(
        r"\s*(\d+)\s*(?:cb|combo)([12])?"
        r"(?:\s+(bill))?"
        r"(?:\s+(10|15|20)\s*%(?:\s+(dn))?)?"
        r"\s*",
        content,
        flags=re.IGNORECASE
    )

    if not match:
        return

    combo_qty = int(match.group(1))
    combo_type = "CB2" if match.group(2) == "2" else "CB1"

    # =========================================
    # PAYMENT METHOD
    # Mặc định không ghi BILL = tiền mặt
    # =========================================

    payment_method = (
        "bill"
        if match.group(3)
        else "cash"
    )

    # =========================================
    # DISCOUNT
    # =========================================

    discount_percent = (
        int(match.group(4))
        if match.group(4)
        else 0
    )

    if discount_percent > 0:
        discount_type = (
            "business"
            if match.group(5)
            else "internal"
        )
    else:
        discount_type = ""


    # Giới hạn an toàn
    if combo_qty <= 0 or combo_qty > 100000:
        return

    success = await asyncio.to_thread(
        import_discord_combo_bill,
        message.id,
        discord_user_id,
        staff_name,
        combo_qty,
        combo_type,
        discount_percent,
        discount_type,
        payment_method,
        content
    )

    if success:
        try:
            await message.add_reaction("✅")
        except Exception as e:
            print(
                "[Discord] Không thể thả reaction:",
                e
            )


def delete_discord_bill(discord_message_id):

    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    db.row_factory = sqlite3.Row

    db.execute(
        "PRAGMA busy_timeout = 30000"
    )

    try:
        # Tìm bill được tạo từ message Discord
        imported = db.execute("""
            SELECT order_id
            FROM discord_imports
            WHERE discord_message_id = ?
            LIMIT 1
        """, (
            str(discord_message_id),
        )).fetchone()

        # Tin nhắn này không tạo bill
        if not imported:
            return False

        order_id = imported["order_id"]

        restore_combo_ingredients(
            db,
            discord_message_id
        )
        
        # Xóa lịch sử nguyên liệu của bill đã xóa
        db.execute("""
            DELETE FROM combo_ingredient_history
            WHERE discord_message_id = ?
        """, (
            str(discord_message_id),
        ))

        # Xóa bill
        if order_id:
            db.execute("""
                DELETE FROM orders
                WHERE id = ?
            """, (
                order_id,
            ))

        # Xóa liên kết Discord
        db.execute("""
            DELETE FROM discord_imports
            WHERE discord_message_id = ?
        """, (
            str(discord_message_id),
        ))

        db.commit()

        print(
            f"[Discord] Đã xóa Bill #{order_id} "
            f"do message {discord_message_id} bị xóa.",
            flush=True
        )

        return True

    except Exception as e:
        db.rollback()

        print(
            "[Discord] Lỗi khi xóa bill:",
            e,
            flush=True
        )

        return False

    finally:
        db.close()
        
def update_discord_combo_bill(
    discord_message_id,
    new_combo_qty,
    combo_type,
    discount_percent,
    discount_type,
    payment_method,
    raw_content
):

    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout = 30000")

    try:

        imported = db.execute("""
            SELECT order_id, staff_name
            FROM discord_imports
            WHERE discord_message_id = ?
            LIMIT 1
        """, (
            str(discord_message_id),
        )).fetchone()

        if not imported:
            return False

        order_id = imported["order_id"]

        old_order = db.execute("""
            SELECT *
            FROM orders
            WHERE id = ?
            LIMIT 1
        """, (
            order_id,
        )).fetchone()

        if not old_order:
            return False

        old_cb1 = old_order["combos"] or 0
        old_cb2 = old_order["sub_combo"] or 0

        old_combo_qty = old_cb1 + old_cb2

        new_cb1 = new_combo_qty if combo_type == "CB1" else 0
        new_cb2 = new_combo_qty if combo_type == "CB2" else 0

        combo_changed = (
            old_cb1 != new_cb1
            or old_cb2 != new_cb2
        )
        
        # =========================================
        # CHUẨN HÓA DISCOUNT
        # =========================================

        discount_percent = int(discount_percent or 0)

        if discount_percent not in (0, 10, 15, 20):
            discount_percent = 0

        if discount_percent == 0:
            discount_type = ""
        elif discount_type not in ("internal", "business"):
            discount_type = "internal"

        # =========================================
        # PAYMENT METHOD
        # =========================================

        if payment_method not in ("cash", "bill"):
            payment_method = "cash"

        # =========================================
        # NẾU SỐ COMBO THAY ĐỔI
        # → HOÀN KHO CŨ
        # =========================================

        if combo_changed:
            restore_combo_ingredients(
                db,
                discord_message_id
            )

        # =========================================
        # TÍNH LẠI BILL
        # =========================================

        result = calculate_order(
            new_cb1,
            new_cb2,
            0,
            0,
            0,
            0
        )

        original_customer_total = result["staff_total"]

        discount_amount = round(
            original_customer_total
            * discount_percent
            / 100
        )

        result["staff_total"] = max(
            original_customer_total
            - discount_amount,
            0
        )

        result["restaurant_total"] = max(
            result["restaurant_total"]
            - discount_amount,
            0
        )

        result["profit"] = (
            result["staff_total"]
            - result["restaurant_total"]
        )

        # =========================================
        # UPDATE BILL
        # =========================================

        db.execute("""
            UPDATE orders
            SET
                combos = ?,
                sub_combo = ?,
                restaurant_total = ?,
                staff_total = ?,
                profit = ?,
                free_water = ?,
                combo_water = ?,
                business_discount_percent = ?,
                business_discount_amount = ?,
                discount_type = ?,
                payment_method = ?
            WHERE id = ?
        """, (
            new_cb1,
            new_cb2,
            result["restaurant_total"],
            result["staff_total"],
            result["profit"],
            result["free_water"],
            result["combo_water"],
            discount_percent,
            discount_amount,
            discount_type,
            payment_method,
            order_id
        ))

        # =========================================
        # NẾU COMBO THAY ĐỔI
        # → TẠO LẠI HISTORY + TRỪ KHO
        # =========================================

        if combo_changed:

            db.execute("""
                DELETE FROM combo_ingredient_history
                WHERE discord_message_id = ?
            """, (
                str(discord_message_id),
            ))

            # Chỉ CB2 dùng công thức kho cũ 6 bánh + 6 nước.
            # CB1 chưa áp dụng công thức kho mới.
            if new_cb2 > 0:

                created_at = vietnam_now().strftime(
                    "%Y-%m-%d %H:%M"
                )

                deduct_combo_ingredients(
                    db=db,
                    order_id=order_id,
                    discord_message_id=discord_message_id,
                    staff_name=imported["staff_name"],
                    week_name=old_order["week_name"],
                    combo_qty=new_cb2,
                    created_at=created_at
                )

        # =========================================
        # UPDATE RAW DISCORD MESSAGE
        # =========================================

        db.execute("""
            UPDATE discord_imports
            SET raw_content = ?
            WHERE discord_message_id = ?
        """, (
            raw_content,
            str(discord_message_id)
        ))

        db.commit()

        print(
            f"[Discord] Đã sửa bill #{order_id}: "
            f"{old_combo_qty} CB -> {new_combo_qty} CB | "
            f"{payment_method} | "
            f"{discount_percent}% {discount_type}",
            flush=True
        )

        return True

    except Exception as e:

        db.rollback()

        print(
            "[Discord] Lỗi sửa bill:",
            e,
            flush=True
        )

        return False

    finally:
        db.close()
        
        

@discord_client.event
async def on_message_edit(before, after):

    if after.author.bot:
        return

    if after.channel.id != DISCORD_BILL_CHANNEL_ID:
        return

    content = after.content.strip()

    match = re.fullmatch(
        r"\s*(\d+)\s*(?:cb|combo)([12])?"
        r"(?:\s+(bill))?"
        r"(?:\s+(10|15|20)\s*%(?:\s+(dn))?)?"
        r"\s*",
        content,
        flags=re.IGNORECASE
    )

    if not match:
        return

    new_combo_qty = int(match.group(1))
    combo_type = "CB2" if match.group(2) == "2" else "CB1"

    if new_combo_qty <= 0 or new_combo_qty > 100000:
        return

    # BILL / CASH
    payment_method = (
        "bill"
        if match.group(3)
        else "cash"
    )

    # DISCOUNT
    discount_percent = (
        int(match.group(4))
        if match.group(4)
        else 0
    )

    if discount_percent > 0:
        discount_type = (
            "business"
            if match.group(5)
            else "internal"
        )
    else:
        discount_type = ""

    updated = await asyncio.to_thread(
        update_discord_combo_bill,
        after.id,
        new_combo_qty,
        combo_type,
        discount_percent,
        discount_type,
        payment_method,
        content
    )

    if updated:
        try:
            await after.add_reaction("✏️")
        except:
            pass


@discord_client.event
async def on_raw_message_delete(payload):

    # Chỉ xử lý channel báo bill
    if payload.channel_id != DISCORD_BILL_CHANNEL_ID:
        return

    deleted = await asyncio.to_thread(
        delete_discord_bill,
        payload.message_id
    )

    if deleted:
        print(
            f"[Discord] Tin nhắn {payload.message_id} đã bị xóa "
            f"→ Bill tương ứng đã được xóa.",
            flush=True
        )


def run_discord_bot():

    if not DISCORD_BOT_TOKEN:
        print(
            "[Discord] Không có DISCORD_BOT_TOKEN."
        )
        return

    try:
        discord_client.run(
            DISCORD_BOT_TOKEN,
            log_handler=None
        )

    except Exception as e:
        print(
            "[Discord] Bot error:",
            e
        )


def start_discord_bot():
    thread = threading.Thread(
        target=run_discord_bot,
        daemon=True
    )

    thread.start()


# =========================================================
# KHỞI ĐỘNG DISCORD BOT AN TOÀN VỚI GUNICORN
# =========================================================

_discord_started = False
_discord_start_lock = threading.Lock()


def ensure_discord_bot_started():

    global _discord_started

    if _discord_started:
        return

    if not DISCORD_BOT_TOKEN:
        print(
            "[Discord] KHÔNG tìm thấy DISCORD_BOT_TOKEN.",
            flush=True
        )
        return

    with _discord_start_lock:

        if _discord_started:
            return

        print(
            "[Discord] Đang khởi động bot...",
            flush=True
        )

        start_discord_bot()

        _discord_started = True

    
@app.before_request
def start_discord_on_first_request():

    ensure_discord_bot_started()



    
def calculate_weekly_points_for_staff(staff_data):
    water = staff_data["total_water_single"]
    bread_300 = staff_data["total_small_bread"]
    bread_400 = staff_data["total_bread_400"]
    bread_600 = staff_data["total_bread_600"]

    combo_600_points = min(bread_600 // 2, water // 2)
    bread_600 -= combo_600_points * 2
    water -= combo_600_points * 2

    combo_400_points = min(bread_400 // 3, water // 2)
    bread_400 -= combo_400_points * 3
    water -= combo_400_points * 2

    combo_300_points = min(bread_300 // 4, water // 4)
    bread_300 -= combo_300_points * 4
    water -= combo_300_points * 4

    combo_main_points = staff_data["total_combos"]
    combo_sub_points = staff_data["total_sub_combo"]
    
    total_points = (
        combo_main_points
        + combo_sub_points
        + combo_600_points
        + combo_400_points
        + combo_300_points
    )

    return {
        "total_points": total_points,
        "combo_main_points": combo_main_points,
        "combo_sub_points": combo_sub_points,
        "combo_300_points": combo_300_points,
        "combo_400_points": combo_400_points,
        "combo_600_points": combo_600_points,
        "leftover_water": water,
        "leftover_bread_300": bread_300,
        "leftover_bread_400": bread_400,
        "leftover_bread_600": bread_600
    }

# =========================================================
# WAREHOUSE IMAGE ROUTE
# Manager và Staff đều sử dụng cùng một nguồn ảnh
# =========================================================

def get_discord_leaderboard_data(week_name=None):

    if week_name is None:
        week_name = get_current_week_name()

    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    db.row_factory = sqlite3.Row

    db.execute(
        "PRAGMA busy_timeout = 30000"
    )

    try:

        rows = db.execute("""
            SELECT
                staff_name,

                COALESCE(SUM(combos), 0)
                    AS total_combos,

                COALESCE(SUM(sub_combo), 0)
                    AS total_sub_combo,

                COALESCE(SUM(water_single), 0)
                    AS total_water_single,

                COALESCE(SUM(small_bread), 0)
                    AS total_small_bread,

                COALESCE(SUM(bread_400), 0)
                    AS total_bread_400,

                COALESCE(SUM(bread_600), 0)
                    AS total_bread_600

            FROM orders

            WHERE week_name = ?
              AND paid = 1
              AND staff_name IS NOT NULL
              AND TRIM(staff_name) != ''

            GROUP BY staff_name COLLATE NOCASE

        """, (
            week_name,
        )).fetchall()

        leaderboard = []

        for row in rows:

            staff_data = dict(row)

            # Sử dụng công thức tính điểm của website
            point_result = (
                calculate_weekly_points_for_staff(
                    staff_data
                )
            )

            total_points = (
                point_result["total_points"]
            )

            total_cb1 = (
                staff_data["total_combos"]
            )

            total_cb2 = (
                staff_data["total_sub_combo"]
            )

            total_combos = (
                total_cb1 + total_cb2
            )

            leaderboard.append({
                "staff_name": staff_data["staff_name"],

                "cb1": total_cb1,
                "cb2": total_cb2,

                "total_combos": total_combos,
                "total_points": total_points
            })

        # =============================================
        # SẮP XẾP BẢNG XẾP HẠNG
        # Ưu tiên điểm -> combo -> tên nhân viên
        # =============================================

        leaderboard.sort(
            key=lambda staff: (
                -staff["total_points"],
                -staff["total_combos"],
                staff["staff_name"].casefold()
            )
        )

        for index, staff in enumerate(
            leaderboard,
            start=1
        ):
            staff["rank"] = index

        # =============================================
        # TỔNG KẾT TOÀN NHÀ HÀNG
        # =============================================

        total_cb1 = sum(
            staff["cb1"]
            for staff in leaderboard
        )

        total_cb2 = sum(
            staff["cb2"]
            for staff in leaderboard
        )

        total_points = sum(
            staff["total_points"]
            for staff in leaderboard
        )

        # =============================================
        # XÁC ĐỊNH NGÀY BẮT ĐẦU VÀ KẾT THÚC TUẦN
        # =============================================

        base_date = datetime(
            2026, 9, 28
        ).date()

        base_week = 21

        week_number = get_week_number(
            week_name
        )

        week_start = base_date + timedelta(
            weeks=week_number - base_week
        )

        week_end = week_start + timedelta(
            days=6
        )

        return {
            "week_name": week_name,

            "week_start": week_start.strftime(
                "%d/%m/%Y"
            ),

            "week_end": week_end.strftime(
                "%d/%m/%Y"
            ),

            "leaderboard": leaderboard,

            "total_staff": len(leaderboard),

            "total_cb1": total_cb1,
            "total_cb2": total_cb2,

            "total_combos": total_cb1 + total_cb2,

            "total_points": total_points
        }

    finally:
        db.close()
        
# =========================================================
# DISCORD LEADERBOARD - EMBED DESIGN
# =========================================================

def format_leaderboard_number(value):

    return f"{int(value or 0):,}".replace(",", ".")


# =========================================================
# GIAO DIỆN TIN NHẮN CỐ ĐỊNH
# =========================================================

def build_leaderboard_panel_embed():

    embed = discord.Embed(
        title="📊 RAYCREST LEADERBOARD",

        description=(
            "Theo dõi thành tích của bạn và các "
            "nhân viên trong tuần hiện tại.\n\n"
            "Bấm nút bên dưới để xem bảng "
            "xếp hạng mới nhất."
        ),

        color=DISCORD_LEADERBOARD_COLOR
    )

    embed.set_footer(
        text="RayCrest Restaurant • Weekly Ranking"
    )

    return embed


# =========================================================
# GIAO DIỆN BẢNG XẾP HẠNG
# =========================================================

def build_leaderboard_embed(data, is_final=False):

    week_name = data["week_name"]
    leaderboard = data["leaderboard"]
    week_start = data["week_start"]
    week_end = data["week_end"]

    separator = "=" * 28

    embed = discord.Embed(
        title=f"🏆 BẢNG XẾP HẠNG {week_name.upper()}",
        description=(
            f"**{week_start} – {week_end}**\n\n"
            f"{separator}"
        ),
        color=DISCORD_LEADERBOARD_COLOR
    )

    # =============================================
    # BẢNG XẾP HẠNG NHÂN VIÊN
    # =============================================

    medals = {
        1: "🥇",
        2: "🥈",
        3: "🥉"
    }

    ranking_lines = []

    for staff in leaderboard[:20]:

        rank = staff["rank"]

        name = discord.utils.escape_markdown(
            staff["staff_name"][:80]
        )

        points = format_leaderboard_number(
            staff["total_points"]
        )

        combos = format_leaderboard_number(
            staff["total_combos"]
        )

        rank_label = medals.get(
            rank,
            f"{rank:02d} |"
        )

        ranking_lines.append(
            f"**{rank_label} {name} — {points} điểm**\n"
            f"{combos} Combo"
        )

    # Chia nội dung để không vượt giới hạn Discord
    if ranking_lines:

        ranking_text = ""

        for line in ranking_lines:

            if len(ranking_text) + len(line) + 2 > 1024:

                embed.add_field(
                    name="\u200b",
                    value=ranking_text,
                    inline=False
                )

                ranking_text = ""

            if ranking_text:
                ranking_text += "\n\n"

            ranking_text += line

        if ranking_text:

            embed.add_field(
                name="\u200b",
                value=ranking_text,
                inline=False
            )

    else:

        embed.add_field(
            name="\u200b",
            value="Chưa có dữ liệu bán hàng trong tuần này.",
            inline=False
        )

    if len(leaderboard) > 20:

        embed.add_field(
            name="\u200b",
            value=(
                f"Còn {len(leaderboard) - 20} "
                "nhân viên khác."
            ),
            inline=False
        )

    # =============================================
    # TỔNG KẾT TUẦN
    # =============================================

    embed.add_field(
        name=separator,
        value="**TỔNG KẾT TUẦN**",
        inline=False
    )

    total_combos = format_leaderboard_number(
        data["total_combos"]
    )

    total_points = format_leaderboard_number(
        data["total_points"]
    )

    total_staff = format_leaderboard_number(
        data["total_staff"]
    )

    embed.add_field(
        name="Tổng Combo",
        value=f"**{total_combos}**",
        inline=True
    )

    embed.add_field(
        name="Tổng điểm",
        value=f"**{total_points}**",
        inline=True
    )

    embed.add_field(
        name="Nhân viên",
        value=f"**{total_staff}**",
        inline=True
    )

    # =============================================
    # FOOTER
    # =============================================

    if is_final:

        embed.add_field(
            name=separator,
            value=(
                "Cảm ơn tất cả nhân viên đã nỗ lực "
                "và đồng hành cùng RayCrest Restaurant!"
            ),
            inline=False
        )

        embed.set_footer(
            text="RayCrest Restaurant • Kết quả chính thức"
        )

    else:

        embed.add_field(
            name="\u200b",
            value=separator,
            inline=False
        )

        embed.set_footer(
            text="RayCrest Restaurant • Dữ liệu tuần hiện tại"
        )

    return embed


# =========================================================
# DISCORD LEADERBOARD - PERSISTENT BUTTON
# =========================================================

class RayCrestLeaderboardView(discord.ui.View):

    def __init__(self):

        super().__init__(timeout=None)

    @discord.ui.button(
        label="Xem xếp hạng",
        emoji="🏆",
        style=discord.ButtonStyle.success,
        custom_id="raycrest:weekly_leaderboard"
    )

    async def view_leaderboard(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):

        # Chỉ xử lý trong channel bảng xếp hạng
        if (
            interaction.channel_id
            != DISCORD_LEADERBOARD_CHANNEL_ID
        ):

            await interaction.response.send_message(
                "Vui lòng sử dụng nút trong "
                "kênh bảng xếp hạng.",
                ephemeral=True
            )

            return

        # Phản hồi riêng tư trong lúc lấy dữ liệu
        await interaction.response.defer(
            ephemeral=True,
            thinking=True
        )

        try:

            # Lấy dữ liệu mới nhất từ database
            data = await asyncio.to_thread(
                get_discord_leaderboard_data
            )

            # Tạo bảng xếp hạng tuần hiện tại
            embed = build_leaderboard_embed(
                data,
                is_final=False
            )

            # Chỉ người bấm nút mới nhìn thấy
            await interaction.followup.send(
                embed=embed,
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none()
            )

        except Exception as e:

            print(
                "[Discord Leaderboard] Lỗi xem xếp hạng:",
                e,
                flush=True
            )

            await interaction.followup.send(
                "Không thể tải bảng xếp hạng lúc này. "
                "Vui lòng thử lại sau.",
                ephemeral=True
            )

# =========================================================
# DISCORD LEADERBOARD - MESSAGE STORAGE
# =========================================================

def get_leaderboard_message(leaderboard_key):

    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    db.row_factory = sqlite3.Row

    try:

        row = db.execute("""
            SELECT *
            FROM discord_leaderboard
            WHERE leaderboard_key = ?
        """, (
            leaderboard_key,
        )).fetchone()

        return dict(row) if row else None

    finally:
        db.close()


def save_leaderboard_message(
    leaderboard_key,
    channel_id,
    message_id,
    week_name=None
):

    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    try:

        db.execute("""
            INSERT INTO discord_leaderboard (
                leaderboard_key,
                channel_id,
                message_id,
                week_name,
                created_at
            )
            VALUES (?, ?, ?, ?, ?)

            ON CONFLICT(leaderboard_key)
            DO UPDATE SET
                channel_id = excluded.channel_id,
                message_id = excluded.message_id,
                week_name = excluded.week_name,
                created_at = excluded.created_at

        """, (
            leaderboard_key,
            str(channel_id),
            str(message_id),
            week_name,
            vietnam_now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
        ))

        db.commit()

    finally:
        db.close()


# =========================================================
# DISCORD LEADERBOARD - GET CHANNEL
# =========================================================

async def get_leaderboard_channel():

    channel = discord_client.get_channel(
        DISCORD_LEADERBOARD_CHANNEL_ID
    )

    if channel is None:

        channel = await discord_client.fetch_channel(
            DISCORD_LEADERBOARD_CHANNEL_ID
        )

    return channel


# =========================================================
# DISCORD LEADERBOARD - WEEKLY AUTO REPORT
# =========================================================

@tasks.loop(seconds=30)
async def weekly_leaderboard_task():

    try:

        now = vietnam_now()

        # =============================================
        # XÁC ĐỊNH TUẦN HIỆN TẠI VÀ TUẦN VỪA KẾT THÚC
        # =============================================

        current_week = get_current_week_name()

        current_week_number = get_week_number(
            current_week
        )

        previous_week_number = (
            current_week_number - 1
        )

        if previous_week_number < 30:
            return

        previous_week = (
            f"Tuần {previous_week_number}"
        )

        leaderboard_key = (
            f"weekly_result_{previous_week_number}"
        )

        # =============================================
        # KIỂM TRA ĐÃ CÔNG BỐ TUẦN NÀY CHƯA
        # =============================================

        existing = await asyncio.to_thread(
            get_leaderboard_message,
            leaderboard_key
        )

        if existing:
            return

        # =============================================
        # LẤY CHANNEL DISCORD
        # =============================================

        channel = await get_leaderboard_channel()

        # =============================================
        # KIỂM TRA TIN NHẮN ĐÃ GỬI TRÊN DISCORD
        # Phòng trường hợp bot restart trước khi lưu DB
        # =============================================

        result_marker = (
            f"Weekly Result #{previous_week_number}"
        )

        monday = (
            now.date()
            - timedelta(days=now.weekday())
        )

        monday_start = datetime.combine(
            monday,
            datetime.min.time(),
            tzinfo=VIETNAM_TZ
        )

        async for old_message in channel.history(
            limit=None,
            after=monday_start - timedelta(seconds=1)
        ):

            if old_message.author.id != discord_client.user.id:
                continue

            for old_embed in old_message.embeds:

                footer_text = (
                    old_embed.footer.text or ""
                )

                if result_marker in footer_text:

                    await asyncio.to_thread(
                        save_leaderboard_message,
                        leaderboard_key,
                        channel.id,
                        old_message.id,
                        previous_week
                    )

                    return

        # =============================================
        # LẤY DỮ LIỆU TUẦN VỪA KẾT THÚC
        # =============================================

        data = await asyncio.to_thread(
            get_discord_leaderboard_data,
            previous_week
        )

        # =============================================
        # TẠO BẢNG XẾP HẠNG CHÍNH THỨC
        # =============================================

        embed = build_leaderboard_embed(
            data,
            is_final=True
        )

        embed.set_footer(
            text=(
                "RayCrest Restaurant "
                "• Kết quả chính thức "
                f"• {result_marker}"
            )
        )

        # =============================================
        # GỬI BẢNG XẾP HẠNG LÊN DISCORD
        # =============================================

        message = await channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none()
        )

        # =============================================
        # LƯU MESSAGE ID - CHỐNG GỬI TRÙNG
        # =============================================

        await asyncio.to_thread(
            save_leaderboard_message,
            leaderboard_key,
            channel.id,
            message.id,
            previous_week
        )

        print(
            "[Discord Leaderboard] "
            f"Đã công bố kết quả {previous_week}",
            flush=True
        )

    except Exception as e:

        print(
            "[Discord Leaderboard] "
            "Lỗi công bố kết quả tuần:",
            e,
            flush=True
        )


@weekly_leaderboard_task.before_loop
async def before_weekly_leaderboard_task():

    await discord_client.wait_until_ready()


# =========================================================
# DISCORD LEADERBOARD - PERMANENT PANEL
# =========================================================

async def ensure_leaderboard_panel():

    channel = await get_leaderboard_channel()

    leaderboard_key = "permanent_panel"

    existing = await asyncio.to_thread(
        get_leaderboard_message,
        leaderboard_key
    )

    message = None

    # =============================================
    # TÌM TIN NHẮN ĐÃ LƯU TRONG DATABASE
    # =============================================

    if existing:

        try:

            message = await channel.fetch_message(
                int(existing["message_id"])
            )

        except discord.NotFound:

            message = None

    # =============================================
    # KIỂM TRA TIN NHẮN ĐÃ GHIM
    # =============================================

    if message is None:

        pinned_messages = await channel.pins()

        for pinned_message in pinned_messages:

            if pinned_message.author.id != discord_client.user.id:
                continue

            for embed in pinned_message.embeds:

                if embed.title == "📊 RAYCREST LEADERBOARD":

                    message = pinned_message
                    break

            if message is not None:
                break

    # =============================================
    # TÌM TIN NHẮN CŨ NẾU CHƯA ĐƯỢC GHIM
    # =============================================

    if message is None:

        async for old_message in channel.history(
            limit=100
        ):

            if old_message.author.id != discord_client.user.id:
                continue

            for embed in old_message.embeds:

                if embed.title == "📊 RAYCREST LEADERBOARD":

                    message = old_message
                    break

            if message is not None:
                break

    # =============================================
    # TẠO TIN NHẮN NẾU CHƯA TỒN TẠI
    # =============================================

    if message is None:

        message = await channel.send(
            embed=build_leaderboard_panel_embed(),
            view=RayCrestLeaderboardView(),
            allowed_mentions=discord.AllowedMentions.none()
        )

        print(
            "[Discord Leaderboard] "
            "Đã tạo tin nhắn bảng xếp hạng.",
            flush=True
        )

    # =============================================
    # LƯU MESSAGE ID
    # =============================================

    await asyncio.to_thread(
        save_leaderboard_message,
        leaderboard_key,
        channel.id,
        message.id
    )

    print(
        "[Discord Leaderboard] Panel đã sẵn sàng.",
        flush=True
    )


# =========================================================
# DISCORD LEADERBOARD - INITIALIZATION
# =========================================================

_leaderboard_view_registered = False


def ensure_leaderboard_database():

    db = sqlite3.connect(
        DATABASE,
        timeout=30
    )

    try:

        db.execute("""
            CREATE TABLE IF NOT EXISTS discord_leaderboard (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                leaderboard_key TEXT UNIQUE NOT NULL,
                channel_id TEXT NOT NULL,
                message_id TEXT NOT NULL,
                week_name TEXT,
                created_at TEXT NOT NULL
            )
        """)

        db.commit()

    finally:
        db.close()



async def initialize_discord_leaderboard():

    global _leaderboard_view_registered

    # Đảm bảo database tồn tại trước khi bot sử dụng
    await asyncio.to_thread(
        ensure_leaderboard_database
    )

    # Đăng ký nút bấm sau khi restart
    if not _leaderboard_view_registered:

        discord_client.add_view(
            RayCrestLeaderboardView()
        )

        _leaderboard_view_registered = True

    # Tạo hoặc khôi phục tin nhắn cố định
    await ensure_leaderboard_panel()

    # Khởi động chức năng công bố mỗi tuần
    if not weekly_leaderboard_task.is_running():

        weekly_leaderboard_task.start()

    print(
        "[Discord Leaderboard] Hệ thống đã hoạt động.",
        flush=True
    )

@app.route("/warehouse-images/<path:filename>")
def warehouse_image(filename):

    # Phải đăng nhập mới được xem ảnh kho
    if "staff_name" not in session:
        return "", 403


    # =====================================================
    # 1. TÌM ẢNH TRÊN PERSISTENT DISK
    # =====================================================

    persistent_path = os.path.join(
        WAREHOUSE_UPLOAD_FOLDER,
        filename
    )

    if os.path.isfile(persistent_path):

        return send_from_directory(
            WAREHOUSE_UPLOAD_FOLDER,
            filename
        )


    # =====================================================
    # 2. FALLBACK CHO ẢNH CŨ TRONG STATIC
    # =====================================================

    legacy_path = os.path.join(
        WAREHOUSE_LEGACY_FOLDER,
        filename
    )

    if os.path.isfile(legacy_path):

        return send_from_directory(
            WAREHOUSE_LEGACY_FOLDER,
            filename
        )


    # =====================================================
    # 3. KHÔNG TÌM THẤY
    # =====================================================

    return "", 404


@app.route("/warehouse")
def warehouse():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    init_db()
    db = get_db()

    items = db.execute("""
        SELECT *
        FROM warehouse
        ORDER BY
            CASE
                WHEN quantity <= 0 THEN 1
                WHEN quantity <= 5 THEN 2
                ELSE 3
            END,
            name COLLATE NOCASE
    """).fetchall()


    total_items = len(items)

    in_stock = 0
    low_stock = 0
    out_stock = 0


    for item in items:

        quantity = item["quantity"] or 0

        if quantity <= 0:
            out_stock += 1

        elif quantity <= 5:
            low_stock += 1

        else:
            in_stock += 1


    return render_template(
        "warehouse.html",

        items=items,

        total_items=total_items,
        in_stock=in_stock,
        low_stock=low_stock,
        out_stock=out_stock,

        is_manager=(
            session.get("role") == "manager"
        )
    )
    
    


@app.route(
    "/warehouse/add",
    methods=["POST"]
)
def warehouse_add():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("warehouse"))


    name = request.form.get(
        "name",
        ""
    ).strip()

    category = request.form.get(
        "category",
        "Khác"
    ).strip()

    unit = request.form.get(
        "unit",
        "phần"
    ).strip()

    note = request.form.get(
        "note",
        ""
    ).strip()


    try:
        quantity = int(
            request.form.get(
                "quantity",
                0
            )
        )

    except ValueError:
        quantity = 0


    quantity = max(
        quantity,
        0
    )


    if not name:
        return redirect(
            url_for("warehouse")
        )


    # IMAGE

    image_filename = None

    image = request.files.get(
        "image"
    )


    if (
        image
        and image.filename
        and allowed_image(
            image.filename
        )
    ):

        filename = secure_filename(
            image.filename
        )

        # tránh trùng tên
        filename = (
            datetime.now().strftime(
                "%Y%m%d%H%M%S%f"
            )
            + "_"
            + filename
        )

        image.save(
            os.path.join(
                WAREHOUSE_UPLOAD_FOLDER,
                filename
            )
        )

        image_filename = filename


    db = get_db()

    db.execute("""
        INSERT INTO warehouse (
            name,
            category,
            quantity,
            unit,
            image,
            note,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        name,
        category,
        quantity,
        unit,
        image_filename,
        note,
        datetime.now().strftime(
            "%Y-%m-%d %H:%M"
        )
    ))

    db.commit()


    return redirect(
        url_for("warehouse")
    )

@app.route(
    "/warehouse/<int:item_id>/quantity",
    methods=["POST"]
)
def warehouse_quantity(item_id):

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("warehouse"))


    action = request.form.get(
        "action"
    )


    db = get_db()

    item = db.execute("""
        SELECT *
        FROM warehouse
        WHERE id = ?
    """, (item_id,)).fetchone()


    if not item:
        return redirect(
            url_for("warehouse")
        )


    quantity = item["quantity"] or 0


    if action == "plus":
        quantity += 1

    elif action == "minus":
        quantity = max(
            quantity - 1,
            0
        )


    db.execute("""
        UPDATE warehouse
        SET quantity = ?
        WHERE id = ?
    """, (
        quantity,
        item_id
    ))

    db.commit()


    return redirect(
        url_for("warehouse")
    )
    
@app.route(
    "/warehouse/<int:item_id>/delete",
    methods=["POST"]
)
def warehouse_delete(item_id):

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("warehouse"))


    db = get_db()

    item = db.execute("""
        SELECT *
        FROM warehouse
        WHERE id = ?
    """, (item_id,)).fetchone()


    if item:

        # Xóa ảnh
        if item["image"]:

            image_path = os.path.join(
                WAREHOUSE_UPLOAD_FOLDER,
                item["image"]
            )

            if os.path.exists(image_path):
                os.remove(image_path)


        db.execute("""
            DELETE FROM warehouse
            WHERE id = ?
        """, (item_id,))

        db.commit()


    return redirect(
        url_for("warehouse")
    )
  
@app.route(
    "/warehouse/<int:item_id>/edit",
    methods=["POST"]
)
def warehouse_edit(item_id):

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("warehouse"))

    db = get_db()

    item = db.execute("""
        SELECT *
        FROM warehouse
        WHERE id = ?
    """, (item_id,)).fetchone()

    if not item:
        return redirect(url_for("warehouse"))

    name = request.form.get("name", "").strip()
    category = request.form.get("category", "Khác").strip()
    unit = request.form.get("unit", "phần").strip()
    note = request.form.get("note", "").strip()

    try:
        quantity = int(
            request.form.get("quantity", 0)
        )
    except ValueError:
        quantity = 0

    quantity = max(quantity, 0)

    if not name:
        return redirect(url_for("warehouse"))

    # Giữ ảnh cũ mặc định
    image_filename = item["image"]

    new_image = request.files.get("image")

    if (
        new_image
        and new_image.filename
        and allowed_image(new_image.filename)
    ):

        # Xóa ảnh cũ
        if image_filename:

            old_path = os.path.join(
                WAREHOUSE_UPLOAD_FOLDER,
                image_filename
            )

            if os.path.exists(old_path):
                os.remove(old_path)

        # Lưu ảnh mới
        filename = secure_filename(
            new_image.filename
        )

        filename = (
            datetime.now().strftime(
                "%Y%m%d%H%M%S%f"
            )
            + "_"
            + filename
        )

        new_image.save(
            os.path.join(
                WAREHOUSE_UPLOAD_FOLDER,
                filename
            )
        )

        image_filename = filename

    db.execute("""
        UPDATE warehouse
        SET
            name = ?,
            category = ?,
            quantity = ?,
            unit = ?,
            image = ?,
            note = ?
        WHERE id = ?
    """, (
        name,
        category,
        quantity,
        unit,
        image_filename,
        note,
        item_id
    ))

    db.commit()

    return redirect(url_for("warehouse"))

# =========================================================
# GEMINI INVENTORY SCANNER
# =========================================================

@app.route(
    "/warehouse/scan-inventory",
    methods=["POST"]
)
def warehouse_scan_inventory():

    # =========================================
    # LOGIN / PERMISSION
    # =========================================

    if "staff_name" not in session:
        return jsonify({
            "success": False,
            "error": "Bạn chưa đăng nhập."
        }), 401

    if session.get("role") != "manager":
        return jsonify({
            "success": False,
            "error": "Bạn không có quyền sử dụng Inventory Scanner."
        }), 403
        

    # =========================================
    # CHECK IMAGE
    # =========================================

    image = request.files.get("image")

    if not image or not image.filename:
        return jsonify({
            "success": False,
            "error": "Không tìm thấy ảnh Inventory."
        }), 400


    if not allowed_image(image.filename):
        return jsonify({
            "success": False,
            "error": "Ảnh không hợp lệ. Chỉ hỗ trợ PNG, JPG, JPEG hoặc WEBP."
        }), 400


    # =========================================
    # LIMIT IMAGE SIZE
    # =========================================

    image_bytes = image.read()

    if not image_bytes:
        return jsonify({
            "success": False,
            "error": "File ảnh trống."
        }), 400

    # 10 MB
    if len(image_bytes) > 10 * 1024 * 1024:
        return jsonify({
            "success": False,
            "error": "Ảnh quá lớn. Tối đa 10MB."
        }), 400


    mime_type = image.mimetype

    if mime_type not in (
        "image/png",
        "image/jpeg",
        "image/webp"
    ):
        return jsonify({
            "success": False,
            "error": "Định dạng ảnh không được hỗ trợ."
        }), 400


    db = get_db()

    warehouse_rows = db.execute("""
        SELECT name
        FROM warehouse
        ORDER BY name COLLATE NOCASE
    """).fetchall()

    allowed_items = [
    row["name"]
        for row in warehouse_rows
    ]

    # Luôn cho AI nhận diện Hộp mảnh ghép RayCrest
    special_items = [
        "Hộp mảnh ghép RayCrest",
    ]

    for special_item in special_items:
        if not any(
            name.casefold() == special_item.casefold()
            for name in allowed_items
        ):
            allowed_items.append(special_item)

    allowed_lookup = {
        name.casefold(): name
        for name in allowed_items
    }


    if not allowed_items:
        return jsonify({
            "success": False,
            "error": "Kho chưa có mặt hàng để đối chiếu."
        }), 400


    # =========================================
    # PROMPT
    # =========================================

    item_list = "\n".join(
        f"- {name}"
        for name in allowed_items
    )

    prompt = f"""
Bạn đang đọc screenshot Inventory của game FiveM
cho nhà hàng RayCrest Restaurant.

Inventory thường là grid 5 cột x 5 hàng.

Mỗi slot có:

- góc trên bên trái: số lượng, ví dụ:
  x3
  x100
  x999
  x1,000
  x1,440
  x2,450

- góc trên bên phải: trọng lượng, ví dụ:
  60g
  2kg
  19.98kg
  20kg

- giữa slot: hình item

- phía dưới: tên item


QUY TẮC CỰC KỲ QUAN TRỌNG:

1. Chỉ đọc SỐ LƯỢNG ở góc trên bên trái.

2. TUYỆT ĐỐI không sử dụng weight ở góc trên bên phải
   làm quantity.

3. Ví dụ:
   x999 + 19.98kg
   thì quantity = 999.

4. x1,440 nghĩa là quantity = 1440.

5. Đọc từng slot từ trái sang phải,
   từ trên xuống dưới.

6. Nếu cùng một item xuất hiện nhiều slot,
   hãy cộng tất cả quantity của item đó.

7. Chỉ được sử dụng chính xác tên item
   trong danh sách RayCrest bên dưới.

8. Không tự tạo tên item mới.

9. Nếu không chắc chắn một slot là item nào,
   hãy bỏ qua slot đó.

10. QUY TẮC STACK 1:
    Trong Inventory này, khi một slot chỉ có đúng 1 item,
    game có thể KHÔNG hiển thị "x1" ở góc trên bên trái.

    Nếu:
    - nhận diện chắc chắn tên item,
    - slot thực sự có item,
    - và góc trên bên trái hoàn toàn KHÔNG có quantity,

    thì quantity của slot đó = 1.

11. Không được nhầm trường hợp quantity bị mờ,
    bị che, bị cắt khỏi ảnh hoặc không đọc rõ với stack 1.

    Nếu có dấu hiệu quantity tồn tại nhưng không đọc được,
    hãy bỏ qua slot đó thay vì đoán quantity = 1.

12. Ví dụ:
    một slot "Nước cốt trái cây" không hiện quantity
    + một slot "Nước cốt trái cây" có x999

    thì tổng quantity của "Nước cốt trái cây" = 1000.
   
13. Ví dụ:
    một slot "Nước cốt rau củ" không hiện quantity
    + một slot "Nước cốt rau củ" có x999

    thì tổng quantity của "Nước cốt rau củ" = 1000.

14. Không đoán quantity.

15. Không tính slot trống.


DANH SÁCH ITEM HỢP LỆ:

{item_list}


Hãy phân tích screenshot và trả về các item đã cộng
quantity của những stack trùng nhau.
"""


    # =========================================
    # JSON SCHEMA
    # =========================================

    response_schema = {
        "type": "OBJECT",
        "properties": {

            "items": {
                "type": "ARRAY",

                "items": {
                    "type": "OBJECT",

                    "properties": {

                        "name": {
                            "type": "STRING"
                        },

                        "quantity": {
                            "type": "INTEGER"
                        }
                    },

                    "required": [
                        "name",
                        "quantity"
                    ]
                }
            }
        },

        "required": [
            "items"
        ]
    }


    # =========================================
    # CALL GEMINI
    # =========================================

    try:

        client = get_gemini_client()

        response = client.models.generate_content(

            model=GEMINI_MODEL,

            contents=[

                prompt,

                types.Part.from_bytes(
                    data=image_bytes,
                    mime_type=mime_type
                )
            ],

            config=types.GenerateContentConfig(

                temperature=0,

                response_mime_type="application/json",

                response_schema=response_schema
            )
        )


        if not response.text:
            raise RuntimeError(
                "Gemini không trả về kết quả."
            )


        result = json.loads(
            response.text
        )
        
        print("\n================ GEMINI DEBUG ================")
        print("MODEL:", GEMINI_MODEL)

        print("\nALLOWED ITEMS:")
        for item_name in allowed_items:
            print("-", repr(item_name))

        print("\nRAW GEMINI RESPONSE:")
        print(response.text)

        print("\nPARSED RESULT:")
        print(json.dumps(result, ensure_ascii=False, indent=2))

        print("================================================\n")


    except Exception as error:

        print(
            "GEMINI INVENTORY ERROR:",
            repr(error)
        )

        return jsonify({
            "success": False,
            "error":
                "Gemini không thể đọc Inventory. "
                + str(error)
        }), 500


    # =========================================
    # SERVER VALIDATION
    # =========================================

    allowed_lookup = {
        name.casefold(): name
        for name in allowed_items
    }

    totals = {}


    for ai_item in result.get("items", []):

        raw_name = str(
            ai_item.get("name", "")
        ).strip()

        try:
            quantity = int(
                ai_item.get("quantity", 0)
            )
        except (ValueError, TypeError):
            continue


        # invalid quantity
        if quantity <= 0:
            continue

        if quantity > 100000:
            continue



        database_name = allowed_lookup.get(
            raw_name.casefold()
        )

        # Gemini invented an item
        if not database_name:
            continue


        totals[database_name] = (
            totals.get(
                database_name,
                0
            )
            + quantity
        )


    # =========================================
    # FINAL RESULT
    # =========================================

    items = [
        {
            "name": name,
            "quantity": quantity
        }

        for name, quantity
        in totals.items()
    ]


    return jsonify({
        "success": True,
        "items": items,
        "count": len(items)
    })

  # =========================================================
# CONFIRM AI INVENTORY SCAN -> UPDATE WAREHOUSE
# =========================================================

@app.route("/warehouse/confirm-inventory-scan", methods=["POST"])
def warehouse_confirm_inventory_scan():

    # =====================================================
    # LOGIN / PERMISSION
    # =====================================================

    if "staff_name" not in session:
        return jsonify({
            "success": False,
            "error": "Bạn chưa đăng nhập."
        }), 401

    if session.get("role") != "manager":
        return jsonify({
            "success": False,
            "error": "Bạn không có quyền nhập kho."
        }), 403


    # =====================================================
    # READ JSON
    # =====================================================

    data = request.get_json(silent=True)

    if not data:
        return jsonify({
            "success": False,
            "error": "Không nhận được dữ liệu nhập kho."
        }), 400

    items = data.get("items", [])

    if not isinstance(items, list):
        return jsonify({
            "success": False,
            "error": "Dữ liệu Inventory không hợp lệ."
        }), 400


    # =====================================================
    # DATABASE
    # =====================================================

    init_db()
    db = get_db()


    # =====================================================
    # LẤY TOÀN BỘ ITEM HIỆN CÓ TRONG KHO
    #
    # Scanner được xem là snapshot toàn bộ Inventory:
    #
    # - Có trong ảnh      -> quantity = số AI đọc được
    # - Không có trong ảnh -> quantity = 0
    #
    # =====================================================

    warehouse_rows = db.execute("""
        SELECT
            id,
            name,
            quantity
        FROM warehouse
        ORDER BY id ASC
    """).fetchall()

    if not warehouse_rows:
        return jsonify({
            "success": False,
            "error": "Kho hiện chưa có mặt hàng."
        }), 400


    # =====================================================
    # LOOKUP TÊN ITEM
    # =====================================================

    warehouse_lookup = {
        row["name"].casefold(): row
        for row in warehouse_rows
    }


    # =====================================================
    # VALIDATE KẾT QUẢ AI
    # =====================================================

    scanned_totals = {}

    for item in items:

        if not isinstance(item, dict):
            continue

        raw_name = str(
            item.get("name", "")
        ).strip()

        try:
            quantity = int(
                item.get("quantity", 0)
            )

        except (ValueError, TypeError):
            continue


        # Không nhận số âm
        if quantity < 0:
            continue

        # Chặn quantity bất thường
        if quantity > 100000:
            continue


        existing = warehouse_lookup.get(
            raw_name.casefold()
        )

        # Chỉ cho phép item đã tồn tại trong warehouse
        if not existing:
            continue


        real_name = existing["name"]

        # Nếu AI trả trùng item nhiều lần thì cộng lại
        scanned_totals[real_name] = (
            scanned_totals.get(real_name, 0)
            + quantity
        )


    # =====================================================
    # PHẢI CÓ ÍT NHẤT 1 ITEM AI NHẬN DIỆN
    #
    # Tránh trường hợp Gemini lỗi / đọc ảnh thất bại rồi
    # vô tình reset toàn bộ warehouse về 0.
    # =====================================================

    if not scanned_totals:
        return jsonify({
            "success": False,
            "error":
                "Không nhận diện được mặt hàng nào. "
                "Kho chưa được thay đổi."
        }), 400


    # =====================================================
    # SCAN INFO
    # =====================================================

    scan_time = vietnam_now().strftime(
        "%Y-%m-%d %H:%M"
    )

    scanned_by = session.get(
        "staff_name",
        "Không rõ"
    )

    imported_items = []


    try:

        # =================================================
        # CREATE HISTORY SESSION
        # =================================================

        history_cursor = db.execute("""
            INSERT INTO warehouse_scan_history (
                scanned_by,
                created_at,
                item_count
            )
            VALUES (?, ?, ?)
        """, (
            scanned_by,
            scan_time,
            0
        ))

        history_id = history_cursor.lastrowid


        # =================================================
        # CHỈ CẬP NHẬT ITEM XUẤT HIỆN TRONG SCREENSHOT
        # =================================================

        for warehouse_item in warehouse_rows:

            item_id = warehouse_item["id"]
            name = warehouse_item["name"]

            old_quantity = (
                warehouse_item["quantity"] or 0
            )


            # ---------------------------------------------
            # Không có trong screenshot:
            # GIỮ NGUYÊN dữ liệu hiện tại
            # ---------------------------------------------

            if name not in scanned_totals:
                continue


            # ---------------------------------------------
            # Có trong screenshot:
            # cập nhật theo số AI đọc được
            # ---------------------------------------------

            new_quantity = scanned_totals[name]

            difference = (
                new_quantity - old_quantity
            )


            # =================================================
            # UPDATE WAREHOUSE
            # =================================================

            db.execute("""
                UPDATE warehouse
                SET quantity = ?
                WHERE id = ?
            """, (
                new_quantity,
                item_id
            ))


            # =================================================
            # RESPONSE DATA
            # =================================================

            imported_items.append({
                "name": name,
                "old_quantity": old_quantity,
                "new_quantity": new_quantity,
                "difference": difference
            })


            # =================================================
            # HISTORY ITEM
            # Lưu tất cả item, kể cả không thay đổi
            # =================================================

            db.execute("""
                INSERT INTO warehouse_scan_history_items (
                    history_id,
                    item_name,
                    old_quantity,
                    new_quantity,
                    difference
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                history_id,
                name,
                old_quantity,
                new_quantity,
                difference
            ))


        # =====================================================
        # COUNT ITEM THỰC SỰ THAY ĐỔI
        # =====================================================

        changed_count = sum(
            1
            for item in imported_items
            if item["difference"] != 0
        )


        db.execute("""
            UPDATE warehouse_scan_history
            SET item_count = ?
            WHERE id = ?
        """, (
            changed_count,
            history_id
        ))


        db.commit()


    except Exception as error:

        db.rollback()

        print(
            "WAREHOUSE IMPORT ERROR:",
            repr(error)
        )

        return jsonify({
            "success": False,
            "error": "Không thể cập nhật kho."
        }), 500


    # =====================================================
    # SUCCESS
    # =====================================================

    return jsonify({
        "success": True,

        "message":
            f"Đã đồng bộ Inventory. "
            f"{changed_count} mặt hàng thay đổi.",

        "count": changed_count,

        "items": imported_items
    })
    


# =========================================================
# WAREHOUSE SCAN HISTORY
# =========================================================

@app.route("/warehouse/scan-history")
def warehouse_scan_history():

    # =========================================
    # LOGIN / PERMISSION
    # =========================================

    if "staff_name" not in session:
        return jsonify({
            "success": False,
            "error": "Bạn chưa đăng nhập."
        }), 401

    if session.get("role") != "manager":
        return jsonify({
            "success": False,
            "error": "Bạn không có quyền xem lịch sử quét kho."
        }), 403

    init_db()
    db = get_db()

    # =========================================
    # LẤY 30 LẦN QUÉT GẦN NHẤT
    # =========================================

    history_rows = db.execute("""
        SELECT
            id,
            scanned_by,
            created_at,
            item_count
        FROM warehouse_scan_history
        ORDER BY id DESC
        LIMIT 30
    """).fetchall()

    history = []

    for row in history_rows:

        item_rows = db.execute("""
            SELECT
                item_name,
                old_quantity,
                new_quantity,
                difference
            FROM warehouse_scan_history_items
            WHERE history_id = ?
            ORDER BY id ASC
        """, (
            row["id"],
        )).fetchall()

        items = []

        for item in item_rows:

            items.append({
                "name": item["item_name"],
                "old_quantity": item["old_quantity"] or 0,
                "new_quantity": item["new_quantity"] or 0,
                "difference": item["difference"] or 0
            })

        history.append({
            "id": row["id"],
            "scanned_by": row["scanned_by"],
            "created_at": row["created_at"],
            "item_count": row["item_count"] or 0,
            "items": items
        })

    return jsonify({
        "success": True,
        "history": history
    })

  
@app.route("/dashboard")
def index():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    init_db()
    db = get_db()

    orders = db.execute("""
        SELECT *
        FROM orders
        ORDER BY id DESC
    """).fetchall()

    weeks = {}

    for order in orders:
        week = order["week_name"]

        if week not in weeks:
            weeks[week] = {
                "orders": [],
                "staff_rank": {},
                "total_combos": 0,
                "total_sub_combo": 0,
                "total_water_single": 0,
                "total_small_bread": 0,
                "total_bread_400": 0,
                "total_bread_600": 0,
                "total_restaurant": 0,
                "total_staff": 0,
                "total_profit": 0,
                "total_paid": 0,
                "total_unpaid": 0
            }

        weeks[week]["orders"].append(order)

        if order["paid"] == 1:
            weeks[week]["total_paid"] += 1
        else:
            weeks[week]["total_unpaid"] += 1
            continue

        staff_name = order["staff_name"]

        if staff_name not in weeks[week]["staff_rank"]:
            weeks[week]["staff_rank"][staff_name] = {
                "staff_name": staff_name,
                "total_records": 0,
                "total_combos": 0,
                "total_sub_combo": 0,
                "total_water_single": 0,
                "total_small_bread": 0,
                "total_bread_400": 0,
                "total_bread_600": 0,
                "total_points": 0,
                "total_restaurant": 0,
                "total_staff": 0,
                "total_profit": 0,
            }

        combos = order["combos"] or 0
        sub_combo = order["sub_combo"] or 0
        water = order["water_single"] or 0
        bread_300 = order["small_bread"] or 0
        bread_400 = order["bread_400"] or 0
        bread_600 = order["bread_600"] or 0
        restaurant_total = order["restaurant_total"] or 0
        staff_total = order["staff_total"] or 0
        profit = order["profit"] or 0

        weeks[week]["total_combos"] += combos
        weeks[week]["total_sub_combo"] += sub_combo
        weeks[week]["total_water_single"] += water
        weeks[week]["total_small_bread"] += bread_300
        weeks[week]["total_bread_400"] += bread_400
        weeks[week]["total_bread_600"] += bread_600
        weeks[week]["total_restaurant"] += restaurant_total
        weeks[week]["total_staff"] += staff_total
        weeks[week]["total_profit"] += profit

        staff = weeks[week]["staff_rank"][staff_name]

        staff["total_records"] += 1
        staff["total_combos"] += combos
        staff["total_sub_combo"] += sub_combo
        staff["total_water_single"] += water
        staff["total_small_bread"] += bread_300
        staff["total_bread_400"] += bread_400
        staff["total_bread_600"] += bread_600
        staff["total_restaurant"] += restaurant_total
        staff["total_staff"] += staff_total
        staff["total_profit"] += profit

    sorted_weeks = dict(
        sorted(
            weeks.items(),
            key=lambda item: get_week_number(item[0])
        )
    )

    for week_name, week_data in sorted_weeks.items():
        for staff in week_data["staff_rank"].values():
            point_result = calculate_weekly_points_for_staff(staff)

            staff["total_points"] = point_result["total_points"]
            staff["combo_300_points"] = point_result["combo_300_points"]
            staff["combo_400_points"] = point_result["combo_400_points"]
            staff["combo_600_points"] = point_result["combo_600_points"]
            staff["leftover_water"] = point_result["leftover_water"]
            staff["leftover_bread_300"] = point_result["leftover_bread_300"]
            staff["leftover_bread_400"] = point_result["leftover_bread_400"]
            staff["leftover_bread_600"] = point_result["leftover_bread_600"]

        week_data["staff_rank"] = sorted(
            week_data["staff_rank"].values(),
            key=lambda x: (
                x["total_points"],
                x["total_restaurant"],
                x["total_staff"]
            ),
            reverse=True
        )

    return render_template("index.html", weeks=sorted_weeks)

@app.route("/data-entry")
def data_entry():
    if "staff_name" not in session:
        return redirect(url_for("login"))

    return render_template("data_entry.html")

@app.route("/employees")
def employees():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    init_db()
    db = get_db()

    staff_list = db.execute("""
        SELECT
            id,
            name,
            position,
            role,
            discord_user_id
        FROM staff
        ORDER BY
            CASE position
                WHEN 'Giám Đốc' THEN 1
                WHEN 'Phó Giám Đốc' THEN 2
                WHEN 'Quản Lý' THEN 3
                WHEN 'Nhân Viên' THEN 4
                WHEN 'Thực Tập' THEN 5
                ELSE 6
            END,
            name COLLATE NOCASE
    """).fetchall()

    return render_template(
        "employees.html",
        staff_list=staff_list
    )


@app.route("/employees/add", methods=["POST"])
def add_employee():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("employees"))

    name = request.form.get(
        "name",
        ""
    ).strip()

    position = request.form.get(
        "position",
        "Nhân Viên"
    ).strip()

    discord_user_id = request.form.get(
        "discord_user_id",
        ""
    ).strip()


    manager_positions = [
        "Giám Đốc",
        "Phó Giám Đốc",
    ]

    role = (
        "manager"
        if position in manager_positions
        else "staff"
    )


    if not name:
        return redirect(url_for("employees"))


    # Discord ID nếu có thì phải là số
    if discord_user_id:

        if not discord_user_id.isdigit():
            return redirect(url_for("employees"))

        # Discord snowflake hiện tại thường dài,
        # giới hạn rộng để tránh nhập sai rõ ràng
        if len(discord_user_id) < 15 or len(discord_user_id) > 25:
            return redirect(url_for("employees"))


    db = get_db()


    # Không cho một Discord ID gắn cho 2 nhân viên
    if discord_user_id:

        existing_discord = db.execute("""
            SELECT id
            FROM staff
            WHERE discord_user_id = ?
            LIMIT 1
        """, (
            discord_user_id,
        )).fetchone()

        if existing_discord:
            return redirect(url_for("employees"))


    try:

        db.execute("""
            INSERT INTO staff (
                name,
                position,
                role,
                discord_user_id
            )
            VALUES (?, ?, ?, ?)
        """, (
            name,
            position,
            role,
            discord_user_id
        ))

        db.commit()

    except sqlite3.IntegrityError:
        pass


    return redirect(url_for("employees"))


@app.route(
    "/employees/edit/<int:staff_id>",
    methods=["POST"]
)
def edit_employee(staff_id):

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("employees"))


    name = request.form.get(
        "name",
        ""
    ).strip()

    position = request.form.get(
        "position",
        "Nhân Viên"
    ).strip()

    discord_user_id = request.form.get(
        "discord_user_id",
        ""
    ).strip()


    manager_positions = [
        "Giám Đốc",
        "Phó Giám Đốc",
    ]

    role = (
        "manager"
        if position in manager_positions
        else "staff"
    )


    if not name:
        return redirect(url_for("employees"))


    # =========================================
    # VALIDATE DISCORD ID
    # =========================================

    if discord_user_id:

        if not discord_user_id.isdigit():
            return redirect(url_for("employees"))

        if len(discord_user_id) < 15 or len(discord_user_id) > 25:
            return redirect(url_for("employees"))


    db = get_db()


    # =========================================
    # KHÔNG CHO TRÙNG DISCORD ID
    # =========================================

    if discord_user_id:

        existing_discord = db.execute("""
            SELECT id
            FROM staff
            WHERE discord_user_id = ?
              AND id != ?
            LIMIT 1
        """, (
            discord_user_id,
            staff_id
        )).fetchone()

        if existing_discord:
            return redirect(url_for("employees"))


    try:

        db.execute("""
            UPDATE staff
            SET
                name = ?,
                position = ?,
                role = ?,
                discord_user_id = ?
            WHERE id = ?
        """, (
            name,
            position,
            role,
            discord_user_id,
            staff_id
        ))

        db.commit()


        # Nếu đang sửa chính tài khoản đang login
        if staff_id == session.get("staff_id"):

            session["staff_name"] = name
            session["position"] = position
            session["role"] = role


    except sqlite3.IntegrityError:
        pass


    return redirect(url_for("employees"))


@app.route("/employees/delete/<int:staff_id>", methods=["POST"])
def delete_employee(staff_id):

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("data_entry"))

    # Không cho xóa chính tài khoản đang sử dụng
    if staff_id == session.get("staff_id"):
        return redirect(url_for("employees"))

    db = get_db()

    db.execute("""
        DELETE FROM staff
        WHERE id = ?
    """, (staff_id,))

    db.commit()

    return redirect(url_for("employees"))



# =========================================================
# REWARD CALCULATION
# =========================================================

def calculate_reward_data(
    db,
    week_name,
    reward_percent
):

    # =====================================================
    # CHỈ LẤY BILL ĐÃ THANH TOÁN
    # =====================================================

    rows = db.execute("""
        SELECT *
        FROM orders
        WHERE week_name = ?
          AND paid = 1
    """, (
        week_name,
    )).fetchall()


    staff_data = {}

    total_restaurant_revenue = 0


    # =====================================================
    # GOM DỮ LIỆU THEO NHÂN VIÊN
    # =====================================================

    for row in rows:

        staff_name = (
            row["staff_name"]
            or "Không rõ"
        ).strip()


        if staff_name not in staff_data:

            staff_data[staff_name] = {
                "name": staff_name,

                "total_combos": 0,
                "total_sub_combo": 0,

                "total_water_single": 0,

                "total_small_bread": 0,
                "total_bread_400": 0,
                "total_bread_600": 0,

                "restaurant_revenue": 0
            }


        staff = staff_data[
            staff_name
        ]


        combos = (
            row["combos"]
            or 0
        )

        sub_combo = (
            row["sub_combo"]
            or 0
        )

        water = (
            row["water_single"]
            or 0
        )

        bread_300 = (
            row["small_bread"]
            or 0
        )

        bread_400 = (
            row["bread_400"]
            or 0
        )

        bread_600 = (
            row["bread_600"]
            or 0
        )

        restaurant_total = (
            row["restaurant_total"]
            or 0
        )


        staff["total_combos"] += (
            combos
        )

        staff["total_sub_combo"] += (
            sub_combo
        )

        staff["total_water_single"] += (
            water
        )

        staff["total_small_bread"] += (
            bread_300
        )

        staff["total_bread_400"] += (
            bread_400
        )

        staff["total_bread_600"] += (
            bread_600
        )

        staff["restaurant_revenue"] += (
            restaurant_total
        )


        total_restaurant_revenue += (
            restaurant_total
        )


    # =====================================================
    # TÍNH ĐIỂM
    # =====================================================

    reward_staff = []

    total_points = 0


    for staff in staff_data.values():

        point_result = (
            calculate_weekly_points_for_staff(
                staff
            )
        )


        points = (
            point_result[
                "total_points"
            ]
        )


        # Không có điểm thì không nhận thưởng
        if points <= 0:
            continue


        total_points += points


        reward_staff.append({
            "name":
                staff["name"],

            "points":
                points,

            "combos":
                staff["total_combos"],

            "sub_combo":
                staff["total_sub_combo"],

            "restaurant_revenue":
                staff["restaurant_revenue"],

            "reward_ratio":
                0,

            "reward_amount":
                0
        })


    # =====================================================
    # QUỸ THƯỞNG
    # =====================================================

    reward_pool = round(
        total_restaurant_revenue
        * reward_percent
        / 100
    )


    # =====================================================
    # CHIA THƯỞNG THEO ĐIỂM
    # =====================================================

    distributed = 0


    reward_staff.sort(
        key=lambda item: (
            item["points"],
            item["combos"],
            item["restaurant_revenue"]
        ),
        reverse=True
    )


    for index, staff in enumerate(
        reward_staff
    ):

        if total_points <= 0:

            reward_ratio = 0
            reward_amount = 0

        else:

            reward_ratio = (
                staff["points"]
                / total_points
            )


            # Người cuối cùng nhận phần dư
            # để tổng tiền luôn đúng reward_pool
            if (
                index
                == len(reward_staff) - 1
            ):

                reward_amount = (
                    reward_pool
                    - distributed
                )

            else:

                reward_amount = round(
                    reward_pool
                    * reward_ratio
                )


        staff[
            "reward_ratio"
        ] = reward_ratio


        staff[
            "reward_amount"
        ] = reward_amount


        distributed += (
            reward_amount
        )


    return {
        "week_name":
            week_name,

        "reward_percent":
            reward_percent,

        "restaurant_revenue":
            total_restaurant_revenue,

        "reward_pool":
            reward_pool,

        "total_points":
            total_points,

        "total_staff":
            len(reward_staff),

        "staff":
            reward_staff
    }
    

# =========================================================
# REWARDS PAGE
# =========================================================

@app.route("/rewards")
def rewards():

    if "staff_name" not in session:
        return redirect(
            url_for("login")
        )


    # Chỉ Manager được vào
    if session.get("role") != "manager":

        return redirect(
            url_for("index")
        )


    init_db()

    db = get_db()


    # =====================================================
    # DANH SÁCH TUẦN
    # =====================================================

    week_rows = db.execute("""
        SELECT DISTINCT week_name
        FROM orders
        WHERE week_name IS NOT NULL
          AND TRIM(week_name) != ''
    """).fetchall()


    weeks = [
        row["week_name"]
        for row in week_rows
    ]


    weeks = sorted(
        weeks,
        key=get_week_number,
        reverse=True
    )


    # =====================================================
    # TUẦN ĐANG CHỌN
    # =====================================================

    selected_week = request.args.get(
        "week",
        ""
    ).strip()


    if (
        not selected_week
        and weeks
    ):

        selected_week = weeks[0]


    # =====================================================
    # % QUỸ THƯỞNG
    # =====================================================

    try:

        reward_percent = int(
            request.args.get(
                "percent",
                25
            )
        )

    except (
        ValueError,
        TypeError
    ):

        reward_percent = 25


    # Chỉ cho phép 20%, 25%, 30%
    if reward_percent not in (20, 25, 30):
        reward_percent = 25


    # =====================================================
    # CALCULATE
    # =====================================================

    reward_data = {
        "week_name":
            selected_week,

        "reward_percent":
            reward_percent,

        "restaurant_revenue":
            0,

        "reward_pool":
            0,

        "total_points":
            0,

        "total_staff":
            0,

        "staff":
            []
    }


    if selected_week:

        reward_data = (
            calculate_reward_data(
                db,
                selected_week,
                reward_percent
            )
        )


    # =====================================================
    # KIỂM TRA TUẦN ĐÃ CHỐT CHƯA
    # =====================================================

    closed_period = None


    if selected_week:

        closed_period = db.execute("""
            SELECT *
            FROM reward_periods
            WHERE week_name = ?
            ORDER BY id DESC
            LIMIT 1
        """, (
            selected_week,
        )).fetchone()


    # =====================================================
    # LỊCH SỬ
    # =====================================================

    history = db.execute("""
        SELECT *
        FROM reward_periods
        ORDER BY id DESC
        LIMIT 50
    """).fetchall()


    return render_template(
        "rewards.html",

        weeks=weeks,

        selected_week=
            selected_week,

        reward_percent=
            reward_percent,

        reward_data=
            reward_data,

        closed_period=
            closed_period,

        history=
            history
    )
    
 
 # =========================================================
# CLOSE REWARD PERIOD
# =========================================================

@app.route(
    "/rewards/close",
    methods=["POST"]
)
def close_reward_period():

    if "staff_name" not in session:

        return redirect(
            url_for("login")
        )


    if session.get("role") != "manager":

        return redirect(
            url_for("index")
        )


    init_db()

    db = get_db()


    # =====================================================
    # FORM DATA
    # =====================================================

    week_name = request.form.get(
        "week_name",
        ""
    ).strip()


    period_name = request.form.get(
        "period_name",
        ""
    ).strip()


    note = request.form.get(
        "note",
        ""
    ).strip()


    try:

        reward_percent = int(
            request.form.get(
                "reward_percent",
                25
            )
        )

    except (
        ValueError,
        TypeError
    ):

        reward_percent = 25


    # =====================================================
    # VALIDATE
    # =====================================================

    if not week_name:

        return redirect(
            url_for("rewards")
        )
        
    
    # Chỉ cho phép 20%, 25%, 30%
    if reward_percent not in (20, 25, 30):
        reward_percent = 25


    if not period_name:

        period_name = (
            f"Phát thưởng {week_name}"
        )


    # =====================================================
    # KHÔNG CHỐT TRÙNG TUẦN
    # =====================================================

    existing = db.execute("""
        SELECT id
        FROM reward_periods
        WHERE week_name = ?
        LIMIT 1
    """, (
        week_name,
    )).fetchone()


    if existing:

        return redirect(
            url_for(
                "rewards",
                week=week_name,
                percent=reward_percent
            )
        )


    # =====================================================
    # TÍNH LẠI TRÊN SERVER
    # Không tin số tiền gửi từ browser
    # =====================================================

    reward_data = (
        calculate_reward_data(
            db,
            week_name,
            reward_percent
        )
    )


    if (
        reward_data[
            "total_points"
        ] <= 0
    ):

        return redirect(
            url_for(
                "rewards",
                week=week_name,
                percent=reward_percent
            )
        )


    if (
        reward_data[
            "reward_pool"
        ] <= 0
    ):

        return redirect(
            url_for(
                "rewards",
                week=week_name,
                percent=reward_percent
            )
        )


    closed_at = (
        datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    )


    closed_by = session.get(
        "staff_name",
        ""
    )


    # =====================================================
    # TRANSACTION
    # =====================================================

    try:

        cursor = db.execute("""
            INSERT INTO reward_periods (
                week_name,
                period_name,
                reward_percent,
                restaurant_revenue,
                reward_pool,
                total_points,
                total_staff,
                note,
                closed_by,
                closed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            week_name,
            period_name,
            reward_percent,

            reward_data[
                "restaurant_revenue"
            ],

            reward_data[
                "reward_pool"
            ],

            reward_data[
                "total_points"
            ],

            reward_data[
                "total_staff"
            ],

            note,
            closed_by,
            closed_at
        ))


        reward_period_id = (
            cursor.lastrowid
        )


        # =================================================
        # SNAPSHOT TỪNG NHÂN VIÊN
        # =================================================

        for staff in reward_data[
            "staff"
        ]:

            db.execute("""
                INSERT INTO reward_details (
                    reward_period_id,
                    staff_name,
                    points,
                    combos,
                    sub_combo,
                    restaurant_revenue,
                    reward_amount,
                    reward_ratio
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                reward_period_id,

                staff[
                    "name"
                ],

                staff[
                    "points"
                ],

                staff[
                    "combos"
                ],

                staff[
                    "sub_combo"
                ],

                staff[
                    "restaurant_revenue"
                ],

                staff[
                    "reward_amount"
                ],

                staff[
                    "reward_ratio"
                ]
            ))


        db.commit()


    except Exception:

        db.rollback()

        raise


    return redirect(
        url_for(
            "reward_history_detail",
            reward_id=
                reward_period_id
        )
    )
 
# =========================================================
# REWARD HISTORY DETAIL
# =========================================================

@app.route(
    "/rewards/history/<int:reward_id>"
)
def reward_history_detail(
    reward_id
):

    if "staff_name" not in session:

        return redirect(
            url_for("login")
        )


    if session.get("role") != "manager":

        return redirect(
            url_for("index")
        )


    init_db()

    db = get_db()


    period = db.execute("""
        SELECT *
        FROM reward_periods
        WHERE id = ?
    """, (
        reward_id,
    )).fetchone()


    if period is None:

        return redirect(
            url_for("rewards")
        )


    details = db.execute("""
        SELECT *
        FROM reward_details
        WHERE reward_period_id = ?
        ORDER BY
            points DESC,
            reward_amount DESC
    """, (
        reward_id,
    )).fetchall()


    return render_template(
        "reward_history_detail.html",

        period=period,
        details=details
    )

 
    

@app.route("/ranking")
def ranking():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    init_db()
    db = get_db()

    # Lấy danh sách tuần
    # =========================================
    # DANH SÁCH TUẦN
    # =========================================

    week_rows = db.execute("""
        SELECT DISTINCT week_name
        FROM orders
        WHERE week_name IS NOT NULL
        AND TRIM(week_name) != ''
    """).fetchall()

    weeks = [
        row["week_name"]
        for row in week_rows
    ]

    weeks = sorted(
        weeks,
        key=get_week_number
    )


    selected_week = request.args.get(
        "week",
        ""
    ).strip()

    if selected_week not in weeks:
        selected_week = weeks[-1] if weeks else ""

    ranking_data = []

    if selected_week:

        rows = db.execute("""
            SELECT *
            FROM orders
            WHERE week_name = ?
              AND paid = 1
        """, (selected_week,)).fetchall()

        staff_points = {}

        for row in rows:

            name = row["staff_name"]

            if name not in staff_points:
                staff_points[name] = {
                    "name": name,
                    "points": 0,
                    "combos": 0,
                    "sub_combo": 0,
                    "water": 0,
                    "bread": 0
                }

            combos = row["combos"] or 0
            sub_combo = row["sub_combo"] or 0
            water = row["water_single"] or 0
            bread_300 = row["small_bread"] or 0
            bread_400 = row["bread_400"] or 0
            bread_600 = row["bread_600"] or 0

            # Combo chính
            main_points = combos

            # Combo phụ
            sub_points = sub_combo

            # Điểm từ bánh + nước
            remaining_water = water

            combo_600 = min(
                bread_600 // 2,
                remaining_water // 2
            )

            remaining_water -= combo_600 * 2

            combo_400 = min(
                bread_400 // 3,
                remaining_water // 2
            )

            remaining_water -= combo_400 * 2

            combo_300 = min(
                bread_300 // 4,
                remaining_water // 4
            )

            points = (
                main_points
                + sub_points
                + combo_600
                + combo_400
                + combo_300
            )

            staff_points[name]["points"] += points
            staff_points[name]["combos"] += combos
            staff_points[name]["sub_combo"] += sub_combo
            staff_points[name]["water"] += water

            staff_points[name]["bread"] += (
                bread_300
                + bread_400
                + bread_600
            )

        ranking_data = sorted(
            staff_points.values(),
            key=lambda x: x["points"],
            reverse=True
        )

    return render_template(
        "ranking.html",
        ranking_data=ranking_data,
        weeks=weeks,
        selected_week=selected_week
    )
 

# =========================================================
# WEEKLY STAFF RECEIPT API
# =========================================================

@app.route("/ranking/receipt")
def ranking_receipt():

    if "staff_name" not in session:
        return jsonify({
            "success": False,
            "error": "Bạn chưa đăng nhập."
        }), 401

    staff_name = request.args.get("staff", "").strip()
    week_name = request.args.get("week", "").strip()

    if not staff_name or not week_name:
        return jsonify({
            "success": False,
            "error": "Thiếu thông tin nhân viên hoặc tuần."
        }), 400

    # Manager xem tất cả.
    # Nhân viên chỉ xem Receipt của mình.

    if not is_manager():
        if staff_name.casefold() != session.get(
            "staff_name", ""
        ).casefold():

            return jsonify({
                "success": False,
                "error": "Bạn không có quyền xem Receipt này."
            }), 403

    db = get_db()

    # =====================================================
    # SALES SUMMARY
    # =====================================================

    summary = db.execute("""
        SELECT
            COUNT(*) AS order_count,

            COALESCE(SUM(combos), 0) AS cb1,
            COALESCE(SUM(sub_combo), 0) AS cb2,

            COALESCE(SUM(water_single), 0) AS water,
            COALESCE(SUM(small_bread), 0) AS bread_300,
            COALESCE(SUM(bread_400), 0) AS bread_400,
            COALESCE(SUM(bread_600), 0) AS bread_600,

            COALESCE(SUM(staff_total), 0) AS total_sales,
            COALESCE(SUM(restaurant_total), 0) AS restaurant_share,
            COALESCE(SUM(profit), 0) AS employee_profit,

            COALESCE(
                SUM(business_discount_amount), 0
            ) AS discount

        FROM orders

        WHERE week_name = ?
          AND LOWER(staff_name) = LOWER(?)
          AND paid = 1

    """, (
        week_name,
        staff_name
    )).fetchone()

    if not summary["order_count"]:
        return jsonify({
            "success": False,
            "error": "Không tìm thấy dữ liệu Receipt."
        }), 404

    # =====================================================
    # EXISTING PAYMENT CALCULATION
    # =====================================================

    payment = get_effective_week_payment(
        db,
        staff_name,
        week_name
    )

    final_balance = payment["final_balance"]

    # =====================================================
    # SETTLEMENT
    # =====================================================

    settlement = db.execute("""
        SELECT
            amount,
            settled_at,
            settled_by

        FROM staff_settlements

        WHERE week_name = ?
          AND LOWER(staff_name) = LOWER(?)

        LIMIT 1

    """, (
        week_name,
        staff_name
    )).fetchone()

    settled_amount = (
        settlement["amount"]
        if settlement
        else 0
    )

    remaining_balance = (
        final_balance - settled_amount
    )

    # =====================================================
    # REWARD
    # =====================================================

    reward = db.execute("""
        SELECT
            COALESCE(
                SUM(rd.reward_amount), 0
            ) AS total_reward

        FROM reward_details rd

        JOIN reward_periods rp
            ON rp.id = rd.reward_period_id

        WHERE rp.week_name = ?
          AND LOWER(rd.staff_name) = LOWER(?)

    """, (
        week_name,
        staff_name
    )).fetchone()

    bonus = reward["total_reward"] or 0

    # =====================================================
    # WEEK DATE RANGE
    # =====================================================

    week_number = get_week_number(week_name)

    base_date = datetime(2026, 9, 28).date()
    base_week = 21

    start_date = base_date + timedelta(
        weeks=week_number - base_week
    )

    end_date = start_date + timedelta(days=6)

    current_date = vietnam_now().date()

    if current_date > end_date:
        week_status = "WEEK ENDED"
    elif current_date < start_date:
        week_status = "UPCOMING"
    else:
        week_status = "IN PROGRESS"

    # =====================================================
    # PAYMENT STATUS
    # =====================================================

    if remaining_balance == 0:

        payment_status = (
            "PAID" if settled_amount else "NO BALANCE DUE"
        )

    elif settled_amount != 0:

        payment_status = "PARTIALLY SETTLED / ADJUSTED"

    else:

        payment_status = "UNPAID"

    # =====================================================
    # RECEIPT ID
    # =====================================================

    staff_record = db.execute("""
        SELECT id, name
        FROM staff
        WHERE LOWER(name) = LOWER(?)
        LIMIT 1
    """, (staff_name,)).fetchone()

    if staff_record:

        receipt_id = (
            f"RC-W{week_number:02d}-"
            f"{staff_record['id']:04d}"
        )

        display_name = staff_record["name"]

    else:

        receipt_id = (
            f"RC-W{week_number:02d}-"
            f"{staff_name.upper()}"
        )

        display_name = staff_name

    # =====================================================
    # RETURN RECEIPT DATA
    # =====================================================

    return jsonify({

        "success": True,

        "restaurant": "RayCrest Restaurant",
        "receipt_id": receipt_id,
        "staff_name": display_name,

        "week_name": week_name,
        "week_number": week_number,

        "start_date": start_date.strftime("%m/%d/%Y"),
        "end_date": end_date.strftime("%m/%d/%Y"),

        "week_status": week_status,

        "updated_at": vietnam_now().strftime(
            "%m/%d/%Y %I:%M:%S %p"
        ),

        "sales": {

            "cb1": summary["cb1"],
            "cb2": summary["cb2"],

            "total_combos": (
                summary["cb1"] + summary["cb2"]
            ),

            "water": summary["water"],
            "bread_300": summary["bread_300"],
            "bread_400": summary["bread_400"],
            "bread_600": summary["bread_600"],

            "cash_combos": payment["cash_combos"],
            "bill_combos": payment["bill_combos"]

        },

        "finance": {

            "total_sales": summary["total_sales"],
            "discount": summary["discount"],

            "restaurant_share": summary["restaurant_share"],
            "employee_profit": summary["employee_profit"],

            "bonus": bonus,

            "total_earnings": (
                summary["employee_profit"] + bonus
            )

        },

        "settlement": {

            "final_balance": final_balance,
            "settled_amount": settled_amount,
            "remaining_balance": remaining_balance,

            "staff_to_restaurant": max(
                remaining_balance, 0
            ),

            "restaurant_to_staff": max(
                -remaining_balance, 0
            ),

            "amount_due": abs(remaining_balance),

            "payment_status": payment_status,

            "settled_at": (
                settlement["settled_at"]
                if settlement
                else None
            ),

            "settled_by": (
                settlement["settled_by"]
                if settlement
                else None
            )

        }

    })
 


# =========================================================
# WEEKLY STAFF SETTLEMENT
# =========================================================

def get_weekly_collection_data(db, week):

    staff_rows = db.execute("""
        SELECT MIN(staff_name) AS staff_name
        FROM orders
        WHERE week_name = ?
        AND paid = 1
        GROUP BY LOWER(staff_name)
    """, (week,)).fetchall()

    employees = []

    for row in staff_rows:

        staff = row["staff_name"]

        payment = get_effective_week_payment(
            db, staff, week
        )

        balance = payment["final_balance"]

        settlement = db.execute("""
            SELECT amount, settled_by, settled_at
            FROM staff_settlements
            WHERE week_name = ?
            AND LOWER(staff_name) = LOWER(?)
            LIMIT 1
        """, (week, staff)).fetchone()

        settled = (
            settlement["amount"] or 0
            if settlement else 0
        )

        remaining = balance - settled

        if balance <= 0 and remaining <= 0:
            continue

        total_due = max(balance, remaining, 0)

        collected = max(
            min(settled, total_due),
            0
        )

        employees.append({
            "name": staff,
            "total_due": total_due,
            "collected": collected,
            "remaining": max(remaining, 0),
            "is_paid": remaining == 0 and settled > 0,
            "settled_by": (
                settlement["settled_by"]
                if settlement else None
            ),
            "settled_at": (
                settlement["settled_at"]
                if settlement else None
            )
        })

    employees.sort(
        key=lambda item: (
            item["is_paid"],
            -item["remaining"],
            item["name"].lower()
        )
    )

    return {
        "success": True,
        "week": week,
        "employees": employees,
        "total_due": sum(
            item["total_due"] for item in employees
        ),
        "total_collected": sum(
            item["collected"] for item in employees
        ),
        "total_remaining": sum(
            item["remaining"] for item in employees
        ),
        "total_staff": len(employees),
        "paid_staff": sum(
            1 for item in employees
            if item["is_paid"]
        )
    }


@app.route("/statistics/settlements")
def statistics_settlements():

    if not is_manager():
        return jsonify({
            "success": False,
            "message": "Bạn không có quyền truy cập."
        }), 403

    week = request.args.get("week", "").strip()

    if not week:
        return jsonify({
            "success": False,
            "message": "Vui lòng chọn tuần."
        }), 400

    db = get_db()

    return jsonify(
        get_weekly_collection_data(db, week)
    )


@app.route(
    "/statistics/settlements/update",
    methods=["POST"]
)
def update_statistics_settlement():

    if not is_manager():
        return jsonify({
            "success": False,
            "message": "Bạn không có quyền thực hiện."
        }), 403

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "message": "Dữ liệu không hợp lệ."
        }), 400

    staff = data.get("staff", "")
    week = data.get("week", "")
    checked = data.get("checked")

    if (
        not isinstance(staff, str)
        or not isinstance(week, str)
        or not isinstance(checked, bool)
    ):
        return jsonify({
            "success": False,
            "message": "Dữ liệu không hợp lệ."
        }), 400

    staff = staff.strip()
    week = week.strip()

    if not staff or not week:
        return jsonify({
            "success": False,
            "message": "Thiếu thông tin nhân viên hoặc tuần."
        }), 400

    db = get_db()

    try:

        db.execute("BEGIN IMMEDIATE")

        employee = db.execute("""
            SELECT MIN(staff_name) AS staff_name
            FROM orders
            WHERE week_name = ?
            AND LOWER(staff_name) = LOWER(?)
            AND paid = 1
        """, (week, staff)).fetchone()

        if not employee or not employee["staff_name"]:
            db.rollback()

            return jsonify({
                "success": False,
                "message": "Không tìm thấy nhân viên."
            }), 404

        staff = employee["staff_name"]

        payment = get_effective_week_payment(
            db, staff, week
        )

        balance = payment["final_balance"]

        settlement = db.execute("""
            SELECT id, amount
            FROM staff_settlements
            WHERE week_name = ?
            AND LOWER(staff_name) = LOWER(?)
            LIMIT 1
        """, (week, staff)).fetchone()

        settled = (
            settlement["amount"] or 0
            if settlement else 0
        )

        remaining = balance - settled

        # Xác nhận đã thu tiền
        if checked:

            if remaining < 0:
                db.rollback()

                return jsonify({
                    "success": False,
                    "message": "Công nợ đã thay đổi."
                }), 409

            if remaining > 0:

                manager = session["staff_name"]

                settled_at = vietnam_now().strftime(
                    "%Y-%m-%d %H:%M:%S"
                )

                if settlement:

                    db.execute("""
                        UPDATE staff_settlements
                        SET amount = ?,
                            settled_by = ?,
                            settled_at = ?
                        WHERE id = ?
                    """, (
                        balance,
                        manager,
                        settled_at,
                        settlement["id"]
                    ))

                else:

                    db.execute("""
                        INSERT INTO staff_settlements (
                            staff_name,
                            week_name,
                            amount,
                            settled_by,
                            settled_at
                        )
                        VALUES (?, ?, ?, ?, ?)
                    """, (
                        staff,
                        week,
                        balance,
                        manager,
                        settled_at
                    ))

        # Hoàn tác xác nhận thu tiền
        else:

            if settlement and settled > 0:

                db.rollback()

                return jsonify({
                    "success": False,
                    "message": (
                        "Vui lòng kiểm tra và hoàn tác "
                        "thanh toán tại trang Bills."
                    )
                }), 409

        db.commit()

        return jsonify(
            get_weekly_collection_data(db, week)
        )

    except Exception:

        db.rollback()

        app.logger.exception(
            "Weekly settlement update failed"
        )

        return jsonify({
            "success": False,
            "message": "Không thể cập nhật công nợ."
        }), 500 
    
@app.route("/statistics")
def statistics():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    init_db()
    db = get_db()

    current_name = session.get("staff_name")
    is_manager = session.get("role") == "manager"

    # =========================================
    # DANH SÁCH TUẦN
    # =========================================

    if is_manager:
        week_rows = db.execute("""
            SELECT DISTINCT week_name
            FROM orders
            WHERE week_name IS NOT NULL
              AND TRIM(week_name) != ''
            ORDER BY week_name
        """).fetchall()
    else:
        week_rows = db.execute("""
            SELECT DISTINCT week_name
            FROM orders
            WHERE week_name IS NOT NULL
              AND TRIM(week_name) != ''
              AND LOWER(staff_name) = LOWER(?)
            ORDER BY week_name
        """, (current_name,)).fetchall()

    weeks = [row["week_name"] for row in week_rows]

    # Sắp xếp Tuần 1, Tuần 2, Tuần 3...
    weeks = sorted(
        weeks,
        key=get_week_number
    )

    # =========================================
    # TUẦN ĐANG CHỌN
    # =========================================

    selected_week = request.args.get("week", "").strip()

    if selected_week not in weeks:
        selected_week = weeks[-1] if weeks else ""

    # =========================================
    # LẤY ORDER
    # Chỉ bill đã thanh toán
    # =========================================

    orders = []

    if selected_week:

        if is_manager:

            orders = db.execute("""
                SELECT *
                FROM orders
                WHERE week_name = ?
                  AND paid = 1
                ORDER BY id ASC
            """, (selected_week,)).fetchall()

        else:

            orders = db.execute("""
                SELECT *
                FROM orders
                WHERE week_name = ?
                  AND paid = 1
                  AND LOWER(staff_name) = LOWER(?)
                ORDER BY id ASC
            """, (
                selected_week,
                current_name
            )).fetchall()

    # =========================================
    # TỔNG CỦA TUẦN
    # =========================================

    total_records = 0

    total_combos = 0
    total_sub_combo = 0

    total_water = 0

    total_bread_300 = 0
    total_bread_400 = 0
    total_bread_600 = 0

    # Chỉ manager sử dụng
    total_restaurant = 0
    total_profit = 0
    
    # Đối soát toàn nhà hàng
    total_collected = 0
    total_uncollected = 0

    total_staff_payable = 0
    total_staff_paid = 0
    total_staff_unpaid = 0

    # =========================================
    # 7 NGÀY
    # Python weekday:
    # Monday = 0
    # Sunday = 6
    # =========================================

    day_names = [
        "T2",
        "T3",
        "T4",
        "T5",
        "T6",
        "T7",
        "CN"
    ]

    daily_data = []

    for day_name in day_names:

        daily_data.append({
            "day": day_name,

            "total_records": 0,

            "total_combos": 0,
            "total_sub_combo": 0,

            "total_water_single": 0,

            "total_small_bread": 0,
            "total_bread_400": 0,
            "total_bread_600": 0,

            "total_restaurant": 0,
            "total_staff": 0,
            "total_profit": 0,

            "total_points": 0,
            "staff_sales": {}
        })

    # =========================================
    # ĐỌC ORDER
    # =========================================

    for order in orders:

        combos = order["combos"] or 0
        sub_combo = order["sub_combo"] or 0

        water = order["water_single"] or 0

        bread_300 = order["small_bread"] or 0
        bread_400 = order["bread_400"] or 0
        bread_600 = order["bread_600"] or 0

        # Tổng tuần
        total_records += 1

        total_combos += combos
        total_sub_combo += sub_combo

        total_water += water

        total_bread_300 += bread_300
        total_bread_400 += bread_400
        total_bread_600 += bread_600

        if is_manager:
            total_restaurant += (
                order["restaurant_total"] or 0
            )

            total_profit += (
                order["profit"] or 0
            )

        # =====================================
        # XÁC ĐỊNH NGÀY TỪ created_at
        # =====================================

        created_at = order["created_at"]

        if not created_at:
            continue

        try:

            order_date = datetime.strptime(
                created_at,
                "%Y-%m-%d %H:%M"
            )

        except (ValueError, TypeError):
            continue

        day_index = order_date.weekday()

        day = daily_data[day_index]

        # =====================================
        # CỘNG DỮ LIỆU NGÀY
        # =====================================

        day["total_records"] += 1

        day["total_combos"] += combos
        day["total_sub_combo"] += sub_combo
        
        # =====================================
        # NHÂN VIÊN BÁN TRONG NGÀY
        # =====================================

        if is_manager:

            staff_name = (
                order["staff_name"] or "Không rõ"
            ).strip()

            staff_combo_count = (
                combos + sub_combo
            )

            if staff_name not in day["staff_sales"]:

                day["staff_sales"][staff_name] = {
                    "name": staff_name,
                    "combos": 0
                }

            day["staff_sales"][staff_name]["combos"] += (
                staff_combo_count
            )
        

        day["total_water_single"] += water

        day["total_small_bread"] += bread_300
        day["total_bread_400"] += bread_400
        day["total_bread_600"] += bread_600

        day["total_restaurant"] += (
            order["restaurant_total"] or 0
        )

        day["total_staff"] += (
            order["staff_total"] or 0
        )

        day["total_profit"] += (
            order["profit"] or 0
        )

    # =========================================
    # TÍNH ĐIỂM CHO TỪNG NGÀY
    # =========================================

    for day in daily_data:

        point_result = (
            calculate_weekly_points_for_staff(day)
        )

        day["total_points"] = (
            point_result["total_points"]
        )
        
        
    # =========================================
    # TOP NHÂN VIÊN TỪNG NGÀY
    # Manager xem tối đa 5 người
    # =========================================

    for day in daily_data:

        if is_manager:

            staff_list = sorted(
                day["staff_sales"].values(),
                key=lambda staff: staff["combos"],
                reverse=True
            )

            day["staff_top"] = staff_list[:5]

            day["staff_extra_count"] = max(
                0,
                len(staff_list) - 5
            )

        else:

            day["staff_top"] = []
            day["staff_extra_count"] = 0

    # =========================================
    # TỔNG ĐIỂM TUẦN
    #
    # QUAN TRỌNG:
    # tính lại trên tổng tuần, không cộng điểm
    # từng ngày để tránh sai quy tắc ghép bánh/nước
    # =========================================

    week_point_data = {
        "total_combos": total_combos,
        "total_sub_combo": total_sub_combo,
        "total_water_single": total_water,
        "total_small_bread": total_bread_300,
        "total_bread_400": total_bread_400,
        "total_bread_600": total_bread_600
    }

    week_point_result = (
        calculate_weekly_points_for_staff(
            week_point_data
        )
    )

    total_points = (
        week_point_result["total_points"]
    )

    total_bread = (
        total_bread_300
        + total_bread_400
        + total_bread_600
    )
    
    
    
    # =========================================
    # ĐỐI SOÁT TOÀN NHÀ HÀNG
    # =========================================

    if is_manager and selected_week:

        staff_balances = db.execute("""
            SELECT
                o.staff_name,

                COALESCE(SUM(
                    CASE
                        WHEN COALESCE(o.payment_method, 'cash') = 'cash'
                        THEN o.restaurant_total
                        ELSE 0
                    END
                ), 0) AS cash_restaurant_due,

                COALESCE(SUM(
                    CASE
                        WHEN o.payment_method = 'bill'
                        THEN o.profit
                        ELSE 0
                    END
                ), 0) AS bill_staff_due

            FROM orders o

            WHERE o.week_name = ?
            AND o.paid = 1

            GROUP BY LOWER(o.staff_name)
        """, (selected_week,)).fetchall()

        # Tiền BILL đã vào nhà hàng ngay
        bill_restaurant_received = db.execute("""
            SELECT COALESCE(SUM(restaurant_total), 0) AS total
            FROM orders
            WHERE week_name = ?
            AND paid = 1
            AND payment_method = 'bill'
        """, (selected_week,)).fetchone()["total"] or 0

        total_collected = bill_restaurant_received

        for staff_row in staff_balances:

            staff_name = staff_row["staff_name"]

            cash_due = (
                staff_row["cash_restaurant_due"] or 0
            )

            staff_due = (
                staff_row["bill_staff_due"] or 0
            )

            payment = get_effective_week_payment(db, staff_name, selected_week)
            final_balance = payment["final_balance"]

            settlement = db.execute("""
                SELECT amount
                FROM staff_settlements
                WHERE week_name = ?
                AND LOWER(staff_name) = LOWER(?)
                LIMIT 1
            """, (
                selected_week,
                staff_name
            )).fetchone()

            settled_amount = (
                settlement["amount"]
                if settlement
                else 0
            )

            remaining_balance = (
                final_balance - settled_amount
            )

            # Nhân viên phải trả nhà hàng
            if final_balance > 0:

                collected_from_staff = max(
                    min(settled_amount, final_balance),
                    0
                )

                total_collected += collected_from_staff

                total_uncollected += max(
                    remaining_balance,
                    0
                )

            # Nhà hàng phải trả nhân viên
            elif final_balance < 0:

                payable = -final_balance

                paid_to_staff = max(
                    min(-settled_amount, payable),
                    0
                )

                total_staff_payable += payable
                total_staff_paid += paid_to_staff

                total_staff_unpaid += max(
                    -remaining_balance,
                    0
                )



    # =========================================
    # COST MANAGEMENT - MANAGER ONLY
    # =========================================

    cost_summary = None
    employee_summary = None

    if is_manager:

        cb2_unit_cost = calculate_cb2_unit_cost()

        total_cb2_cost = (
            total_sub_combo * cb2_unit_cost
        )

        cb2_revenue = (
            total_sub_combo * SUB_COMBO_RESTAURANT_PRICE
        )

        cb2_net_profit = (
            cb2_revenue - total_cb2_cost
        )

        cost_percentage = (
            total_cb2_cost / cb2_revenue * 100
            if cb2_revenue > 0
            else 0
        )

        profit_percentage = (
            cb2_net_profit / cb2_revenue * 100
            if cb2_revenue > 0
            else 0
        )

        cost_summary = {
            "cb1_quantity": total_combos,
            "cb1_configured": False,

            "cb2_quantity": total_sub_combo,
            "cb2_unit_cost": cb2_unit_cost,
            "cb2_total_cost": total_cb2_cost,

            "total_cost": total_cb2_cost,

            "cb2_revenue": cb2_revenue,
            "cb2_net_profit": cb2_net_profit,

            "cost_percentage": round(
                cost_percentage, 1
            ),

            "profit_percentage": round(
                profit_percentage, 1
            )
        }

        # Giá vốn từng ngày
        for day in daily_data:

            day_cb2 = day["total_sub_combo"]

            day["total_cost"] = (
                day_cb2 * cb2_unit_cost
            )

            day["cb2_revenue"] = (
                day_cb2 * SUB_COMBO_RESTAURANT_PRICE
            )

            day["cb2_net_profit"] = (
                day["cb2_revenue"]
                - day["total_cost"]
            )

    # =========================================
    # EMPLOYEE PERSONAL PERFORMANCE
    # =========================================

    else:

        employee_sales = sum(
            order["staff_total"] or 0
            for order in orders
        )

        employee_income = sum(
            order["profit"] or 0
            for order in orders
        )

        employee_bill_combos = sum(
            (order["combos"] or 0)
            + (order["sub_combo"] or 0)
            for order in orders
            if order["payment_method"] == "bill"
        )

        employee_total_combos = (
            total_combos + total_sub_combo
        )

        employee_summary = {
            "total_sales": employee_sales,

            "total_income": employee_income,

            "total_combos": employee_total_combos,

            "total_points": total_points,

            "bill_combos": employee_bill_combos,

            "average_daily_combos": round(
                employee_total_combos / 7,
                1
            ),

            "bill_percentage": round(
                employee_bill_combos
                / employee_total_combos * 100,
                1
            ) if employee_total_combos > 0 else 0
        }
    # =========================================
    # CHART
    # =========================================

    chart_labels = [
        day["day"]
        for day in daily_data
    ]

    chart_points = [
        day["total_points"]
        for day in daily_data
    ]

    chart_combos = [
        (
            day["total_combos"]
            + day["total_sub_combo"]
        )
        for day in daily_data
    ]

    # =========================================
    # RENDER
    # =========================================

    return render_template(
        "statistics.html",

        is_manager=is_manager,
        cost_summary=cost_summary,
        employee_summary=employee_summary,

        weeks=weeks,
        selected_week=selected_week,

        total_points=total_points,

        total_records=total_records,

        total_combos=total_combos,
        total_sub_combo=total_sub_combo,

        total_water=total_water,
        total_bread=total_bread,

        total_restaurant=(
            total_restaurant
            if is_manager
            else None
        ),

        total_profit=(
            total_profit
            if is_manager
            else None
        ),
        
        
        total_collected=(
            total_collected
            if is_manager
            else None
        ),

        total_uncollected=(
            total_uncollected
            if is_manager
            else None
        ),

        total_staff_payable=(
            total_staff_payable
            if is_manager
            else None
        ),

        total_staff_paid=(
            total_staff_paid
            if is_manager
            else None
        ),

        total_staff_unpaid=(
            total_staff_unpaid
            if is_manager
            else None
        ),
        

        daily_data=daily_data,

        chart_labels=chart_labels,
        chart_points=chart_points,
        chart_combos=chart_combos
    )
    
@app.route("/settings")
def settings():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    is_manager = session.get("role") == "manager"

    return render_template(
        "settings.html",
        is_manager=is_manager
    )
    

@app.route("/weeks")
def weeks():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    init_db()
    db = get_db()

    is_manager = session.get("role") == "manager"
    current_name = session.get("staff_name")

    # Manager xem toàn nhà hàng
    if is_manager:

        rows = db.execute("""
            SELECT
                week_name,
                COUNT(*) AS total_records,
                SUM(combos) AS total_combos,
                SUM(sub_combo) AS total_sub_combo,
                SUM(water_single) AS total_water,
                SUM(small_bread) AS total_small_bread,
                SUM(bread_400) AS total_bread_400,
                SUM(bread_600) AS total_bread_600,
                SUM(restaurant_total) AS total_income
            FROM orders
            WHERE paid = 1
              AND week_name IS NOT NULL
              AND TRIM(week_name) != ''
            GROUP BY week_name
        """).fetchall()

    # Staff chỉ xem thành tích của chính mình
    else:

        rows = db.execute("""
            SELECT
                week_name,
                COUNT(*) AS total_records,
                SUM(combos) AS total_combos,
                SUM(sub_combo) AS total_sub_combo,
                SUM(water_single) AS total_water,
                SUM(small_bread) AS total_small_bread,
                SUM(bread_400) AS total_bread_400,
                SUM(bread_600) AS total_bread_600,
                SUM(restaurant_total) AS total_income
            FROM orders
            WHERE paid = 1
              AND LOWER(staff_name) = LOWER(?)
              AND week_name IS NOT NULL
              AND TRIM(week_name) != ''
            GROUP BY week_name
        """, (current_name,)).fetchall()


    week_list = []

    for row in rows:

        data = {
            "week_name": row["week_name"],

            "total_records":
                row["total_records"] or 0,

            "total_combos":
                row["total_combos"] or 0,

            "total_sub_combo":
                row["total_sub_combo"] or 0,

            "total_water_single":
                row["total_water"] or 0,

            "total_small_bread":
                row["total_small_bread"] or 0,

            "total_bread_400":
                row["total_bread_400"] or 0,

            "total_bread_600":
                row["total_bread_600"] or 0,

            "total_income":
                row["total_income"] or 0
        }

        point_result = (
            calculate_weekly_points_for_staff(data)
        )

        data["total_points"] = (
            point_result["total_points"]
        )

        data["total_all_combos"] = (
            data["total_combos"]
            + data["total_sub_combo"]
        )

        week_list.append(data)


    week_list.sort(
        key=lambda x: get_week_number(
            x["week_name"]
        ),
        reverse=True
    )

    today = vietnam_now()

    # Monday
    week_start = today - timedelta(
        days=today.weekday()
    )

    # Sunday
    week_end = week_start + timedelta(days=6)

    current_week_start = week_start.strftime("%d/%m/%Y")
    current_week_end = week_end.strftime("%d/%m/%Y")


    return render_template(
        "weeks.html",
        week_list=week_list,
        is_manager=is_manager,
        current_week_start=current_week_start,
        current_week_end=current_week_end
    )

@app.route("/", methods=["GET", "POST"])
def login():
    init_db()
    db = get_db()

    error = None
    manager_login = False
    entered_name = ""
    position = ""

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        pin = request.form.get("pin", "").strip()

        staff = db.execute("""
            SELECT *
            FROM staff
            WHERE LOWER(name) = LOWER(?)
        """, (name,)).fetchone()

        # Không tìm thấy nhân viên
        if staff is None:
            error = "Không tìm thấy tên của bạn trong danh sách RayCrest."

        else:

            # ==========================
            # TÀI KHOẢN MANAGER
            # ==========================
            if staff["role"] == "manager":

                manager_login = True
                entered_name = staff["name"]
                position = staff["position"]

                # Chưa nhập PIN
                if not pin:
                    return render_template(
                        "login.html",
                        error=None,
                        manager_login=True,
                        entered_name=entered_name,
                        position=position
                    )

                # PIN sai
                if pin != str(MANAGER_PASSWORD):
                    return render_template(
                        "login.html",
                        error="Mã PIN quản lý không chính xác.",
                        manager_login=True,
                        entered_name=entered_name,
                        position=position
                    )

            # ==========================
            # LOGIN THÀNH CÔNG
            # ==========================
            session["staff_id"] = staff["id"]
            session["staff_name"] = staff["name"]
            session["position"] = staff["position"]
            session["role"] = staff["role"]

            return redirect(url_for("index"))

    return render_template(
        "login.html",
        error=error,
        manager_login=manager_login,
        entered_name=entered_name,
        position=position
    )
    
    
@app.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("login"))

# =========================================================
# BILL MANAGEMENT
# Manager: xem tất cả bill
# Staff: chỉ xem bill của chính mình
# =========================================================


def get_effective_week_payment(db, staff_name, week_name):

    summary = db.execute("""
        SELECT
            COALESCE(SUM(combos), 0) AS total_cb1,
            COALESCE(SUM(sub_combo), 0) AS total_cb2,
            COALESCE(SUM(COALESCE(combos, 0) + COALESCE(sub_combo, 0)), 0) AS total_combos,
            
            COALESCE(SUM(
                CASE
                    WHEN payment_method = 'bill'
                    THEN combos ELSE 0
                END
            ), 0) AS original_bill_cb1,

            COALESCE(SUM(
                CASE
                    WHEN payment_method = 'bill'
                    THEN sub_combo ELSE 0
                END
            ), 0) AS original_bill_cb2,

            COALESCE(SUM(
                CASE
                    WHEN payment_method = 'bill'
                    THEN COALESCE(combos, 0) + COALESCE(sub_combo, 0) ELSE 0
                END
            ), 0) AS original_bill_combos,

            COALESCE(SUM(
                CASE
                    WHEN COALESCE(payment_method, 'cash') = 'cash'
                    THEN restaurant_total ELSE 0
                END
            ), 0) AS original_cash_due,

            COALESCE(SUM(
                CASE
                    WHEN payment_method = 'bill'
                    THEN profit ELSE 0
                END
            ), 0) AS original_bill_due

        FROM orders
        WHERE week_name = ?
          AND LOWER(staff_name) = LOWER(?)
          AND paid = 1
    """, (week_name, staff_name)).fetchone()

    total = summary["total_combos"] or 0
    original_bill = summary["original_bill_combos"] or 0

    adjustment = db.execute("""
        SELECT *
        FROM staff_week_payment_adjustments
        WHERE week_name = ?
          AND LOWER(staff_name) = LOWER(?)
        LIMIT 1
    """, (week_name, staff_name)).fetchone()

    original_bill_cb1 = summary["original_bill_cb1"] or 0
    original_bill_cb2 = summary["original_bill_cb2"] or 0

    # Nếu đã có điều chỉnh riêng CB1 và CB2
    if adjustment and adjustment["bill_cb1"] is not None and adjustment["bill_cb2"] is not None:
        effective_bill_cb1 = adjustment["bill_cb1"]
        effective_bill_cb2 = adjustment["bill_cb2"]

    # Nếu là dữ liệu điều chỉnh cũ
    elif adjustment:
        # Giữ nguyên tổng Bill cũ, không cộng trùng CB2
        legacy_bill = adjustment["bill_combos"]

        # Chỉ dùng cách chia tạm để hiển thị.
        legacy_bill = max(0, min(legacy_bill, total))

        effective_bill_cb2 = min(
            original_bill_cb2,
            legacy_bill,
            summary["total_cb2"] or 0
        )

        effective_bill_cb1 = min(
            legacy_bill - effective_bill_cb2,
            summary["total_cb1"] or 0
        )
    # Nếu chưa có điều chỉnh
    else:
        effective_bill_cb1 = original_bill_cb1
        effective_bill_cb2 = original_bill_cb2

    effective_bill = effective_bill_cb1 + effective_bill_cb2
    effective_cash = total - effective_bill

    # Mỗi combo chuyển Cash -> Bill:
    # Giảm công nợ ròng 1000$
    difference = effective_bill - original_bill

    original_balance = (
        (summary["original_cash_due"] or 0)
        - (summary["original_bill_due"] or 0)
    )

    # Số CB1 được chuyển từ tiền mặt sang ghi Bill
    difference_cb1 = effective_bill_cb1 - original_bill_cb1

    # Số CB2 được chuyển từ tiền mặt sang ghi Bill
    difference_cb2 = effective_bill_cb2 - original_bill_cb2

    # CB1 = 1.000$, CB2 = 1.500$
    if adjustment and (
        adjustment["bill_cb1"] is None
        or adjustment["bill_cb2"] is None
    ):
        # Dữ liệu cũ: giữ nguyên cách tính công nợ trước đây
        final_balance = original_balance - difference * 1000
    else:
        # Dữ liệu mới: tính đúng giá riêng của CB1 và CB2
        final_balance = (
            original_balance
            - difference_cb1 * COMBO_STAFF_PRICE
            - difference_cb2 * SUB_COMBO_STAFF_PRICE
        )

    return {
        "total_combos": total,
        "total_cb1": summary["total_cb1"] or 0,
        "total_cb2": summary["total_cb2"] or 0,

        "original_bill_combos": original_bill,
        "original_bill_cb1": original_bill_cb1,
        "original_bill_cb2": original_bill_cb2,

        "bill_cb1": effective_bill_cb1,
        "bill_cb2": effective_bill_cb2,
        "bill_combos": effective_bill,
        "cash_combos": effective_cash,
        "difference": difference,
        "final_balance": final_balance,
        "has_adjustment": adjustment is not None
    }

@app.route("/bills")
def bills():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    init_db()
    db = get_db()

    is_manager = (
        session.get("role") == "manager"
    )

    current_staff = (
        session.get("staff_name", "")
        .strip()
    )

    # =========================================
    # FILTER
    # =========================================

    selected_week = request.args.get(
        "week",
        ""
    ).strip()

    selected_staff = request.args.get(
        "staff",
        ""
    ).strip()


    # =========================================
    # GET AVAILABLE WEEKS
    # Manager: tuần của toàn hệ thống
    # Staff: chỉ tuần mà staff đó có bill
    # =========================================

    if is_manager:

        week_rows = db.execute("""
            SELECT DISTINCT week_name
            FROM orders
            WHERE week_name IS NOT NULL
              AND TRIM(week_name) != ''
        """).fetchall()

    else:

        week_rows = db.execute("""
            SELECT DISTINCT week_name
            FROM orders
            WHERE week_name IS NOT NULL
              AND TRIM(week_name) != ''
              AND LOWER(staff_name) = LOWER(?)
        """, (
            current_staff,
        )).fetchall()


    available_weeks = [
        row["week_name"]
        for row in week_rows
    ]

    # Sắp xếp Tuần 20, Tuần 19, Tuần 18...
    available_weeks = sorted(
        available_weeks,
        key=get_week_number,
        reverse=True
    )



    # =========================================
    # DEFAULT TO NEWEST WEEK
    # =========================================

    if not selected_week and available_weeks:
        selected_week = available_weeks[0]
        
        
    # =========================================
    # STAFF LIST FOR MANAGER DROPDOWN
    # =========================================

    staff_list = []

    if is_manager and selected_week:
        staff_rows = db.execute("""
            SELECT DISTINCT staff_name
            FROM orders
            WHERE week_name = ?
            AND staff_name IS NOT NULL
            AND TRIM(staff_name) != ''
            ORDER BY staff_name COLLATE NOCASE
        """, (
            selected_week,
        )).fetchall()

        staff_list = [
            row["staff_name"]
            for row in staff_rows
        ]


    # =========================================
    # LOAD ONLY SELECTED WEEK
    # Không load toàn bộ database
    # =========================================

    orders = []

    if selected_week:

        query = """
            SELECT *
            FROM orders
            WHERE week_name = ?
        """

        params = [
            selected_week
        ]


        # Staff chỉ được xem bill của chính mình
        if not is_manager:

            query += """
                AND LOWER(staff_name) = LOWER(?)
            """

            params.append(
                current_staff
            )


        # Manager chọn chính xác nhân viên từ dropdown
        if is_manager and selected_staff:

            query += """
                AND LOWER(staff_name) = LOWER(?)
            """

            params.append(
                selected_staff
            )


        query += """
            ORDER BY id DESC
        """


        orders = db.execute(
            query,
            params
        ).fetchall()
        
    # ==========================================
    # STAFF WEEK SUMMARY
    # ==========================================

    staff_week_summary = {
        "combos": 0,
        "main_combos": 0,
        "original_bill_combos": 0,
        "has_adjustment": False,
        "restaurant_total": 0,
        "staff_total": 0,
        "profit": 0,
        "cash_combos": 0,
        "original_bill_cb1": 0,
        "original_bill_cb2": 0,

        "total_cb1": 0,
        "total_cb2": 0,
        "bill_cb1": 0,
        "bill_cb2": 0,

        "bill_combos": 0,
        "cash_restaurant_due": 0,
        "bill_staff_due": 0,
        "final_balance": 0,

        # Đối soát
        "settled_amount": 0,
        "remaining_balance": 0,
        "settled_at": None,
        "settled_by": None
    }

    summary_staff = (
        selected_staff
        if is_manager
        else current_staff
    )

    if selected_week and summary_staff:

        summary = db.execute("""
            SELECT
                COALESCE(SUM(combos), 0) +
                COALESCE(SUM(sub_combo), 0) AS combos,

                COALESCE(SUM(restaurant_total), 0) AS restaurant_total,

                COALESCE(SUM(staff_total), 0) AS staff_total,

                COALESCE(SUM(profit), 0) AS profit,
                
                COALESCE(SUM(
                    CASE
                        WHEN COALESCE(payment_method, 'cash') = 'cash'
                        THEN combos
                        ELSE 0
                    END
                ), 0) AS cash_combos,

                COALESCE(SUM(
                    CASE
                        WHEN payment_method = 'bill'
                        THEN combos
                        ELSE 0
                    END
                ), 0) AS bill_combos,

                COALESCE(SUM(
                    CASE
                        WHEN COALESCE(payment_method, 'cash') = 'cash'
                        THEN restaurant_total
                        ELSE 0
                    END
                ), 0) AS cash_restaurant_due,

                COALESCE(SUM(
                    CASE
                        WHEN payment_method = 'bill'
                        THEN profit
                        ELSE 0
                    END
                ), 0) AS bill_staff_due

            FROM orders

            WHERE week_name = ?
            AND LOWER(staff_name) = LOWER(?)
            AND paid = 1
        """, (
            selected_week,
            summary_staff
        )).fetchone()

        if summary:

            payment = get_effective_week_payment(
                db,
                summary_staff,
                selected_week
            )

            original_cash_due = (
                summary["cash_restaurant_due"] or 0
            )

            original_bill_due = (
                summary["bill_staff_due"] or 0
            )

            # Số combo đã chuyển từ Cash sang Bill
            difference_cb1 = payment["bill_cb1"] - payment["original_bill_cb1"]
            difference_cb2 = payment["bill_cb2"] - payment["original_bill_cb2"]

            cash_restaurant_due = (
                original_cash_due
                - difference_cb1 * COMBO_RESTAURANT_PRICE
                - difference_cb2 * SUB_COMBO_RESTAURANT_PRICE
            )

            bill_staff_due = (
                original_bill_due
                + difference_cb1 * (COMBO_STAFF_PRICE - COMBO_RESTAURANT_PRICE)
                + difference_cb2 * (SUB_COMBO_STAFF_PRICE - SUB_COMBO_RESTAURANT_PRICE)
            )

            final_balance = payment["final_balance"]
            
            settlement = db.execute("""
                SELECT amount, settled_at, settled_by
                FROM staff_settlements
                WHERE week_name = ?
                AND LOWER(staff_name) = LOWER(?)
                LIMIT 1
            """, (
                selected_week,
                summary_staff
            )).fetchone()

            settled_amount = (
                settlement["amount"]
                if settlement
                else 0
            )

            remaining_balance = (
                final_balance
                - settled_amount
            )

            staff_week_summary = {
                "combos": summary["combos"] or 0,
                "main_combos": payment["total_combos"],
                "original_bill_combos": payment["original_bill_combos"],
                "has_adjustment": payment["has_adjustment"],
                "restaurant_total": summary["restaurant_total"] or 0,
                "staff_total": summary["staff_total"] or 0,
                "original_bill_cb1": payment["original_bill_cb1"],
                "original_bill_cb2": payment["original_bill_cb2"],
                "profit": summary["profit"] or 0,
                "cash_restaurant_due": cash_restaurant_due,
                "cash_combos": payment["cash_combos"],
                "total_cb1": payment["total_cb1"],
                "total_cb2": payment["total_cb2"],
                "bill_cb1": payment["bill_cb1"],
                "bill_cb2": payment["bill_cb2"],
                "bill_combos": payment["bill_combos"],
                "bill_staff_due": bill_staff_due,
                "final_balance": final_balance,
                
                "settled_amount": settled_amount,
                "remaining_balance": remaining_balance,
                "settled_at": settlement["settled_at"] if settlement else None,
                "settled_by": settlement["settled_by"] if settlement else None
            }

     
    # =========================================
    # PAGE
    # =========================================

    return render_template(
        "bills.html",

        orders=orders,

        available_weeks=available_weeks,

        selected_week=selected_week,

        selected_staff=selected_staff,
        staff_list=staff_list,

        is_manager=is_manager,

        staff_week_summary=staff_week_summary
    )


@app.route("/bills/adjust-payment", methods=["POST"])
def adjust_week_payment():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("bills"))

    staff = request.form.get("staff", "").strip()
    week = request.form.get("week", "").strip()

    # Nhận số lượng CB1 và CB2 ghi Bill riêng biệt
    bill_cb1_input = request.form.get("bill_cb1", "").strip()
    bill_cb2_input = request.form.get("bill_cb2", "").strip()


    redirect_url = url_for(
        "bills",
        week=week,
        staff=staff
    )

    if not staff or not week:
        flash("Vui lòng chọn nhân viên và tuần.", "error")
        return redirect(redirect_url)

    try:
        # Biểu mẫu mới: nhập riêng CB1 và CB2
        if bill_cb1_input != "" and bill_cb2_input != "":
            new_bill_cb1 = int(bill_cb1_input)
            new_bill_cb2 = int(bill_cb2_input)

            if new_bill_cb1 < 0 or new_bill_cb2 < 0:
                raise ValueError("Số combo không được âm")

            new_bill = new_bill_cb1 + new_bill_cb2

        # Không cho điều chỉnh bằng biểu mẫu cũ
        else:
            flash(
                "Vui lòng nhập riêng số CB1 và CB2 ghi Bill.",
                "error"
            )
            return redirect(redirect_url)

    except (ValueError, TypeError):
        flash("Số CB1 hoặc CB2 ghi Bill không hợp lệ.", "error")
        return redirect(redirect_url)

    db = get_db()
    
    db.commit()

    try:
        
        db.execute("BEGIN IMMEDIATE")

        payment = get_effective_week_payment(
            db, staff, week
        )
        
        print(
            "[ADJUST BILL]",
            f"staff={staff}",
            f"week={week}",
            f"requested={new_bill}",
            f"total={payment['total_combos']}",
            f"original_bill={payment['original_bill_combos']}",
            f"effective_bill={payment['bill_combos']}",
            flush=True
        )

        total = payment["total_combos"]
        old_bill = payment["bill_combos"]

        total_cb1 = payment["total_cb1"]
        total_cb2 = payment["total_cb2"]

        if new_bill_cb1 > total_cb1 or new_bill_cb2 > total_cb2:
            db.rollback()
            flash(
                f"Số ghi Bill vượt quá số combo đã bán. "
                f"CB1 tối đa {total_cb1}, CB2 tối đa {total_cb2}.",
                "error"
            )
            return redirect(redirect_url)

        # ==========================================
        # KIỂM TRA BILL GỐC CÓ THAY ĐỔI KHÔNG
        # ==========================================

        existing_adjustment = db.execute("""
            SELECT
                original_total_combos,
                original_bill_combos
            FROM staff_week_payment_adjustments
            WHERE week_name = ?
              AND LOWER(staff_name) = LOWER(?)
            LIMIT 1
        """, (week, staff)).fetchone()

        if existing_adjustment:
            if (
                existing_adjustment["original_total_combos"] != total
                or
                existing_adjustment["original_bill_combos"]
                != payment["original_bill_combos"]
            ):
                print(
                    f"[BILL ADJUST] Dữ liệu gốc thay đổi: "
                    f"{staff} - {week}. "
                    f"Tiếp tục điều chỉnh theo dữ liệu hiện tại.",
                    flush=True
                )

        # ==========================================
        # KIỂM TRA BILL GIẢM GIÁ
        # ==========================================

        discounted_orders = db.execute("""
            SELECT COUNT(*) AS total
            FROM orders
            WHERE week_name = ?
              AND LOWER(staff_name) = LOWER(?)
              AND paid = 1
              AND (
                  COALESCE(business_discount_percent, 0) > 0
                  OR COALESCE(business_discount_amount, 0) > 0
              )
        """, (week, staff)).fetchone()["total"]

        if discounted_orders > 0:
            db.rollback()
            flash(
                "Tuần này có bill giảm giá. "
                "Chưa thể tự động điều chỉnh Ghi Bill "
                "vì cần tính riêng phần ưu đãi.",
                "error"
            )
            return redirect(redirect_url)

        # ==========================================
        # KIỂM TRA SỐ COMBO
        # ==========================================

        if total <= 0 or not (0 <= new_bill <= total):
            db.rollback()
            flash("Số Ghi Bill phải từ 0 đến tổng combo.", "error")
            return redirect(redirect_url)

        # Kiểm tra thay đổi riêng CB1 và CB2
        no_change = (
            new_bill_cb1 == payment["bill_cb1"]
            and new_bill_cb2 == payment["bill_cb2"]
        )

        if no_change:
            db.rollback()
            flash("Số Ghi Bill không thay đổi.", "info")
            return redirect(redirect_url)

        # Lưu số Ghi Bill hiệu lực
        db.execute("""
            INSERT INTO staff_week_payment_adjustments (
                staff_name,
                week_name,
                bill_combos,
                bill_cb1,
                bill_cb2,
                original_bill_combos,
                original_total_combos,
                updated_at,
                updated_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT(staff_name, week_name)
            DO UPDATE SET
                bill_combos = excluded.bill_combos,
                bill_cb1 = excluded.bill_cb1,
                bill_cb2 = excluded.bill_cb2,
                original_bill_combos = excluded.original_bill_combos,
                original_total_combos = excluded.original_total_combos,
                updated_at = excluded.updated_at,
                updated_by = excluded.updated_by
        """, (
            staff,
            week,
            new_bill,
            new_bill_cb1,
            new_bill_cb2,
            payment["original_bill_combos"],
            total,
            vietnam_now().strftime("%Y-%m-%d %H:%M:%S"),
            session.get("staff_name", "")
        ))

        # Lưu lịch sử từng lần thay đổi
        db.execute("""
            INSERT INTO payment_adjustment_history (
                staff_name,
                week_name,
                old_bill_combos,
                new_bill_combos,
                changed_at,
                old_bill_cb1,
                new_bill_cb1,
                old_bill_cb2,
                new_bill_cb2,
                changed_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            staff,
            week,
            old_bill,
            new_bill,
            vietnam_now().strftime("%Y-%m-%d %H:%M:%S"),
            payment["bill_cb1"],
            new_bill_cb1,
            payment["bill_cb2"],
            new_bill_cb2,
            session.get("staff_name", "")
        ))

        db.commit()

        flash(
            f"Đã điều chỉnh Ghi Bill của {staff}: "
            f"{old_bill} → {new_bill} combo.",
            "success"
        )

    except Exception:
        db.rollback()
        raise

    return redirect(redirect_url)


@app.route(
    "/bills/settle",
    methods=["POST"]
)
def settle_staff_bill():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    # Chỉ Manager được xác nhận
    if session.get("role") != "manager":
        return redirect(url_for("bills"))

    staff = request.form.get("staff", "").strip()
    week = request.form.get("week", "").strip()

    try:
        amount = int(request.form.get("amount", 0))
    except (ValueError, TypeError):
        amount = 0

    if not staff or not week or amount == 0:
        return redirect(
            url_for(
                "bills",
                week=week,
                staff=staff
            )
        )

    db = get_db()

    db.execute("""
        INSERT INTO staff_settlements (
            staff_name,
            week_name,
            amount,
            settled_at,
            settled_by
        )
        VALUES (?, ?, ?, ?, ?)

        ON CONFLICT(staff_name, week_name)
        DO UPDATE SET
            amount = staff_settlements.amount + excluded.amount,
            settled_at = excluded.settled_at,
            settled_by = excluded.settled_by
    """, (
        staff,
        week,
        amount,
        vietnam_now().strftime("%Y-%m-%d %H:%M:%S"),
        session.get("staff_name", "")
    ))

    db.commit()

    return redirect(
        url_for(
            "bills",
            week=week,
            staff=staff
        )
    )



@app.route(
    "/orders/<int:order_id>/delete",
    methods=["POST"]
)
def delete_order(order_id):

    # Chưa đăng nhập
    if "staff_name" not in session:
        return redirect(url_for("login"))

    # Chỉ Manager được xóa Bill
    if session.get("role") != "manager":
        return redirect(url_for("bills"))

    db = get_db()

    return_week = request.form.get(
        "return_week",
        ""
    ).strip()

    return_staff = request.form.get(
        "return_staff",
        ""
    ).strip()

    # Kiểm tra Bill tồn tại
    order = db.execute("""
        SELECT id
        FROM orders
        WHERE id = ?
        LIMIT 1
    """, (
        order_id,
    )).fetchone()

    if order:

        # Nếu Bill được tạo từ Discord
        # xóa luôn liên kết với message Discord
        db.execute("""
            DELETE FROM discord_imports
            WHERE order_id = ?
        """, (
            order_id,
        ))

        # Xóa Bill
        db.execute("""
            DELETE FROM orders
            WHERE id = ?
        """, (
            order_id,
        ))

        db.commit()

        print(
            f"[Bill] Đã xóa Bill #{order_id}",
            flush=True
        )

    return redirect(
        url_for(
            "bills",
            week=return_week,
            staff=return_staff
        )
    )


# =========================================================
# EDIT BILL
# Manager: sửa tất cả
# Staff: chỉ sửa bill của mình
# =========================================================

@app.route(
    "/orders/<int:order_id>/edit",
    methods=["POST"]
)
def edit_order(order_id):

    if "staff_name" not in session:
        return redirect(url_for("login"))

    db = get_db()

    # =========================================
    # FIND ORDER
    # =========================================

    order = db.execute("""
        SELECT *
        FROM orders
        WHERE id = ?
    """, (
        order_id,
    )).fetchone()

    if order is None:
        return redirect(
            url_for("bills")
        )
        

    # =========================================
    # PERMISSION
    # =========================================

    current_staff = (
        session.get(
            "staff_name",
            ""
        )
        .strip()
        .casefold()
    )

    order_staff = (
        str(
            order["staff_name"]
            or ""
        )
        .strip()
        .casefold()
    )

    is_manager = (
        session.get("role")
        == "manager"
    )

    # Staff chỉ sửa bill của chính mình
    if (
        not is_manager
        and current_staff != order_staff
    ):

        return redirect(
            url_for("bills")
        )

    # =========================================
    # WEEK
    # =========================================

    week_name = request.form.get(
        "week_name",
        ""
    ).strip()

    if not week_name:

        return redirect(
            url_for("bills")
        )

    if len(week_name) > 50:

        return redirect(
            url_for("bills")
        )

    # =========================================
    # QUANTITIES
    # =========================================

    try:

        combos = max(
            int(
                request.form.get(
                    "combos",
                    0
                )
            ),
            0
        )

        sub_combo = max(
            int(
                request.form.get(
                    "sub_combo",
                    0
                )
            ),
            0
        )

        water_single = max(
            int(
                request.form.get(
                    "water_single",
                    0
                )
            ),
            0
        )

        small_bread = max(
            int(
                request.form.get(
                    "small_bread",
                    0
                )
            ),
            0
        )

        bread_400 = max(
            int(
                request.form.get(
                    "bread_400",
                    0
                )
            ),
            0
        )

        bread_600 = max(
            int(
                request.form.get(
                    "bread_600",
                    0
                )
            ),
            0
        )

    except (ValueError, TypeError):

        return redirect(
            url_for("bills")
        )

    # =========================================
    # SAFETY LIMIT
    # =========================================

    quantities = [
        combos,
        sub_combo,
        water_single,
        small_bread,
        bread_400,
        bread_600
    ]

    if any(
        quantity > 100000
        for quantity in quantities
    ):

        return redirect(
            url_for("bills")
        )

    # =========================================
    # PAID
    # =========================================

    paid = (
        1
        if request.form.get("paid") == "1"
        else 0
    )

    # =========================================
    # PAYMENT METHOD
    # cash = nhân viên giữ tiền khách
    # bill = tiền khách vào ngân hàng nhà hàng
    # =========================================

    payment_method = request.form.get(
        "payment_method",
        "cash"
    ).strip().lower()
    
    if payment_method not in ("cash", "bill"):
        payment_method = "cash"

    # =========================================
    # RECALCULATE
    # =========================================

    result = calculate_order(
        combos,
        sub_combo,
        water_single,
        small_bread,
        bread_400,
        bread_600
    )
    
    # =========================================
    # KEEP EXISTING DISCOUNT
    # Khi sửa bill vẫn giữ discount cũ
    # =========================================

    discount_percent = int(
        order["business_discount_percent"] or 0
    )

    discount_type = (
        order["discount_type"] or ""
    )

    if discount_percent not in (0, 10, 15, 20):
        discount_percent = 0

    if discount_percent == 0:
        discount_type = ""
    elif discount_type not in ("internal", "business"):
        discount_type = "internal"


    # Giá khách trước discount
    original_customer_total = result["staff_total"]

    # Số tiền được giảm
    discount_amount = round(
        original_customer_total
        * discount_percent
        / 100
    )

    # =========================================
    # APPLY DISCOUNT
    # Nhà hàng chịu phần giảm giá
    # =========================================

    result["staff_total"] = max(
        original_customer_total
        - discount_amount,
        0
    )

    result["restaurant_total"] = max(
        result["restaurant_total"]
        - discount_amount,
        0
    )

    # Profit nhân viên giữ nguyên theo cơ chế discount
    result["profit"] = (
        result["staff_total"]
        - result["restaurant_total"]
    )

    # =========================================
    # UPDATE DATABASE
    # =========================================

    db.execute("""
        UPDATE orders

        SET
            week_name = ?,

            combos = ?,
            sub_combo = ?,

            water_single = ?,

            small_bread = ?,
            bread_400 = ?,
            bread_600 = ?,

            restaurant_total = ?,
            staff_total = ?,
            profit = ?,

            free_water = ?,
            combo_water = ?,
            
            business_discount_percent = ?,
            business_discount_amount = ?,
            discount_type = ?,
            
            payment_method = ?,
            paid = ?

        WHERE id = ?
    """, (

        week_name,

        combos,
        sub_combo,

        water_single,

        small_bread,
        bread_400,
        bread_600,

        result["restaurant_total"],
        result["staff_total"],
        result["profit"],

        result["free_water"],
        result["combo_water"],
                
        discount_percent,
        discount_amount,
        discount_type,
               
        payment_method,
        paid,

        order_id
    ))

    db.commit()

    # =========================================
    # RETURN TO SAME FILTER
    # =========================================

    return redirect(
        url_for(
            "bills",
            week=request.form.get(
                "return_week",
                ""
            ),
            staff=request.form.get(
                "return_staff",
                ""
            )
        )
    )


@app.route("/add", methods=["POST"])
def add_order():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    # =========================================
    # STAFF INFORMATION
    # =========================================

    staff_name = session.get("staff_name")

    week_name = request.form.get(
        "week_name",
        ""
    ).strip()

    if not week_name or len(week_name) > 50:

        flash(
            "Tuần thống kê không hợp lệ.",
            "error"
        )

        return redirect(url_for("data_entry"))


    # =========================================
    # SMART CHECKOUT QUANTITIES
    # =========================================

    MAX_QUANTITY = 1000000

    try:

        combos = int(
            request.form.get("combos", "0")
        )

        sub_combo = int(
            request.form.get("sub_combo", "0")
        )

        water_single = int(
            request.form.get("water_single", "0")
        )

        small_bread = int(
            request.form.get("small_bread", "0")
        )

        bread_400 = int(
            request.form.get("bread_400", "0")
        )

        bread_600 = int(
            request.form.get("bread_600", "0")
        )

    except (ValueError, TypeError):

        flash(
            "Số lượng sản phẩm không hợp lệ.",
            "error"
        )

        return redirect(url_for("data_entry"))


    quantities = [
        combos,
        sub_combo,
        water_single,
        small_bread,
        bread_400,
        bread_600
    ]


    # =========================================
    # VALIDATE QUANTITIES
    # =========================================

    if any(
        quantity < 0 or quantity > MAX_QUANTITY
        for quantity in quantities
    ):

        flash(
            "Số lượng sản phẩm vượt giới hạn cho phép.",
            "error"
        )

        return redirect(url_for("data_entry"))


    if sum(quantities) <= 0:

        flash(
            "Vui lòng chọn ít nhất một sản phẩm.",
            "error"
        )

        return redirect(url_for("data_entry"))


    # =========================================
    # PAYMENT METHOD
    # =========================================

    payment_method = request.form.get(
        "payment_method",
        "cash"
    )

    if payment_method not in ("cash", "bill"):

        flash(
            "Hình thức thanh toán không hợp lệ.",
            "error"
        )

        return redirect(url_for("data_entry"))


    paid = (
        1
        if request.form.get("paid") == "1"
        else 0
    )


    # =========================================
    # CALCULATE ORDER
    # =========================================

    result = calculate_order(
        combos,
        sub_combo,
        water_single,
        small_bread,
        bread_400,
        bread_600
    )


    # =========================================
    # CREATED TIME - VIETNAM
    # =========================================

    created_at = vietnam_now().strftime(
        "%Y-%m-%d %H:%M"
    )


    # =========================================
    # SAVE ORDER
    # =========================================

    db = get_db()

    try:

        db.execute("""
            INSERT INTO orders (
                staff_name,
                week_name,

                combos,
                sub_combo,
                water_single,
                small_bread,
                bread_400,
                bread_600,

                restaurant_total,
                staff_total,
                profit,

                free_water,
                combo_water,

                payment_method,

                bill_done,
                bill_note,

                paid,
                created_at
            )

            VALUES (
                ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?,
                ?,
                ?, ?,
                ?, ?
            )
        """, (

            staff_name,
            week_name,

            combos,
            sub_combo,
            water_single,
            small_bread,
            bread_400,
            bread_600,

            result["restaurant_total"],
            result["staff_total"],
            result["profit"],

            result["free_water"],
            result["combo_water"],

            payment_method,

            0,
            "",

            paid,
            created_at

        ))

        db.commit()

    except Exception:

        db.rollback()

        app.logger.exception(
            "[Smart Checkout] Lỗi lưu đơn hàng"
        )

        flash(
            "Không thể lưu đơn hàng. Vui lòng thử lại.",
            "error"
        )

        return redirect(url_for("data_entry"))


    # =========================================
    # SUCCESS
    # =========================================

    return redirect(url_for("data_entry"))


@app.route("/manager-cost", methods=["GET", "POST"])
def manager_cost():

    # ==============================
    # LOGIN / PERMISSION
    # ==============================

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("index"))

    init_db()
    db = get_db()


    # ==============================
    # MANAGER PASSWORD
    # ==============================

    if request.method == "POST":

        password = request.form.get(
            "password",
            ""
        )

        if password != str(MANAGER_PASSWORD):
            return "Sai password quản lý"

        g.manager_allowed = True


    # ==============================
    # GET AVAILABLE WEEKS
    # ==============================

    week_rows = db.execute("""
        SELECT DISTINCT week_name
        FROM orders
        WHERE week_name IS NOT NULL
          AND TRIM(week_name) != ''
    """).fetchall()

    weeks = [
        row["week_name"]
        for row in week_rows
    ]


    # Thêm những tuần có trong staff_advances
    advance_week_rows = db.execute("""
        SELECT DISTINCT week_name
        FROM staff_advances
        WHERE week_name IS NOT NULL
          AND TRIM(week_name) != ''
    """).fetchall()

    for row in advance_week_rows:

        if row["week_name"] not in weeks:
            weeks.append(
                row["week_name"]
            )


    # Nếu chưa có tuần
    if not weeks:
        weeks = ["Tuần 1"]


    # Sort Tuần 1, Tuần 2, Tuần 3...
    def week_sort_key(week):

        try:
            return int(
                "".join(
                    filter(str.isdigit, week)
                )
            )

        except (ValueError, TypeError):
            return 999999


    weeks.sort(
        key=week_sort_key
    )


    # ==============================
    # SELECTED WEEK
    # ==============================

    selected_week = request.args.get(
        "week"
    )

    if (
        not selected_week
        or selected_week not in weeks
    ):
        selected_week = weeks[-1]


    # ==============================
    # COST SETTINGS
    # ==============================

    costs = db.execute("""
        SELECT *
        FROM cost_settings
    """).fetchall()

    cost_dict = {
        row["item_name"]: row["cost"]
        for row in costs
    }


    # ==============================
    # ADVANCES - SELECTED WEEK ONLY
    # ==============================

    advances = db.execute("""
        SELECT *
        FROM staff_advances
        WHERE week_name = ?
        ORDER BY id DESC
    """, (
        selected_week,
    )).fetchall()


    # ==============================
    # PAID ORDERS - WEEK ONLY
    # ==============================

    orders = db.execute("""
        SELECT *
        FROM orders
        WHERE paid = 1
          AND week_name = ?
    """, (
        selected_week,
    )).fetchall()


    # ==============================
    # REVENUE / COST
    # ==============================

    total_revenue = 0
    total_cost = 0

    for order in orders:

        total_revenue += (
            order["restaurant_total"] or 0
        )

        total_cost += (
            (order["combos"] or 0)
            * cost_dict.get(
                "combo_3_2",
                0
            )
        )

        total_cost += (
            (order["sub_combo"] or 0)
            * cost_dict.get(
                "combo_4_4",
                0
            )
        )

        total_cost += (
            (order["water_single"] or 0)
            * cost_dict.get(
                "water",
                0
            )
        )

        total_cost += (
            (order["small_bread"] or 0)
            * cost_dict.get(
                "bread_300",
                0
            )
        )

        total_cost += (
            (order["bread_400"] or 0)
            * cost_dict.get(
                "bread_400",
                0
            )
        )

        total_cost += (
            (order["bread_600"] or 0)
            * cost_dict.get(
                "bread_600",
                0
            )
        )


    # ==============================
    # ADVANCE TOTAL
    # ==============================

    total_advance = sum(
        row["amount"] or 0
        for row in advances
    )


    # ==============================
    # REAL PROFIT
    # ==============================

    real_profit = (
        total_revenue
        - total_cost
        - total_advance
    )


    # ==============================
    # TEMPLATE
    # ==============================

    return render_template(
        "manager_cost.html",

        costs=costs,
        advances=advances,

        total_revenue=total_revenue,
        total_cost=total_cost,
        total_advance=total_advance,
        real_profit=real_profit,

        weeks=weeks,
        selected_week=selected_week
    )

@app.route("/toggle_paid/<int:order_id>", methods=["POST"])
def toggle_paid(order_id):

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if not is_manager():
        return redirect(url_for("index"))

    paid = 1 if request.form.get("paid") == "1" else 0

    db = get_db()

    db.execute("""
        UPDATE orders
        SET paid = ?
        WHERE id = ?
    """, (paid, order_id))

    db.commit()

    return redirect(url_for("index"))

    return redirect(url_for("index"))

@app.route("/update-cost", methods=["POST"])
def update_cost():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if not is_manager():
        return redirect(url_for("index"))

    db = get_db()

    for key, value in request.form.items():

        try:
            cost = int(value)
        except (ValueError, TypeError):
            continue

        db.execute("""
            UPDATE cost_settings
            SET cost = ?
            WHERE item_name = ?
        """, (cost, key))

    db.commit()

    return redirect(url_for("manager_cost"))


@app.route(
    "/add-advance",
    methods=["POST"]
)
def add_advance():

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if session.get("role") != "manager":
        return redirect(url_for("index"))

    db = get_db()

    staff_name = request.form.get(
        "staff_name",
        ""
    ).strip()

    ingredient = request.form.get(
        "ingredient",
        ""
    ).strip()

    week_name = request.form.get(
        "week_name",
        ""
    ).strip()

    try:
        amount = int(
            request.form.get(
                "amount",
                0
            )
        )

    except (ValueError, TypeError):
        amount = 0


    if (
        not staff_name
        or not ingredient
        or not week_name
        or amount <= 0
    ):
        return redirect(
            url_for(
                "manager_cost",
                week=week_name
            )
        )


    db.execute("""
        INSERT INTO staff_advances (
            staff_name,
            note,
            amount,
            week_name
        )
        VALUES (?, ?, ?, ?)
    """, (
        staff_name,
        ingredient,
        amount,
        week_name
    ))

    db.commit()


    return redirect(
        url_for(
            "manager_cost",
            week=week_name
        )
    )


@app.route("/delete-advance/<int:advance_id>", methods=["POST"])
def delete_advance(advance_id):

    if "staff_name" not in session:
        return redirect(url_for("login"))

    if not is_manager():
        return redirect(url_for("index"))

    db = get_db()

    db.execute("""
        DELETE FROM staff_advances
        WHERE id = ?
    """, (advance_id,))

    db.commit()

    return redirect(url_for("manager_cost"))



# ==================================================
# RAYCREST AI CHATBOT API
# ==================================================

@app.route("/api/chatbot", methods=["POST"])
def raycrest_chatbot_api():

    # Chỉ cho phép nhân viên đã đăng nhập
    if not session.get("staff_id"):
        return jsonify({
            "success": False,
            "error": "Bạn cần đăng nhập để sử dụng RayCrest AI."
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "error": "Dữ liệu không hợp lệ."
        }), 400

    message = data.get("message", "")
    history = data.get("history", [])

    if not isinstance(message, str):
        return jsonify({
            "success": False,
            "error": "Câu hỏi không hợp lệ."
        }), 400

    message = message.strip()

    if not message:
        return jsonify({
            "success": False,
            "error": "Vui lòng nhập câu hỏi."
        }), 400

    if len(message) > 1000:
        return jsonify({
            "success": False,
            "error": "Câu hỏi không được vượt quá 1000 ký tự."
        }), 400

    if not isinstance(history, list):
        history = []

    try:

        client = get_gemini_client()

        # Lịch sử trò chuyện
        contents = []

        # Chỉ sử dụng 10 tin nhắn gần nhất
        for item in history[-10:]:

            if not isinstance(item, dict):
                continue

            role = item.get("role")
            text = item.get("text", "")

            if role not in ("user", "model"):
                continue

            if not isinstance(text, str):
                continue

            text = text.strip()[:2000]

            if not text:
                continue

            contents.append(
                types.Content(
                    role=role,
                    parts=[
                        types.Part.from_text(text=text)
                    ]
                )
            )

        # Thêm câu hỏi mới
        contents.append(
            types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=message)
                ]
            )
        )

        # Gửi câu hỏi đến Gemini
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=build_system_instruction(),
                tools=CHATBOT_TOOLS,
                temperature=0.2,
                max_output_tokens=2048,
                automatic_function_calling=(
                    types.AutomaticFunctionCallingConfig(
                        maximum_remote_calls=5
                    )
                )
            )
        )

        answer = response.text

        if not answer:
            answer = (
                "Xin lỗi, RayCrest AI chưa thể "
                "trả lời câu hỏi này."
            )

        return jsonify({
            "success": True,
            "reply": answer
        })

    except Exception as e:

        app.logger.error(
            "RayCrest AI error: %s",
            type(e).__name__
        )

        return jsonify({
            "success": False,
            "error": (
                "RayCrest AI đang gặp sự cố. "
                "Vui lòng thử lại sau."
            )
        }), 500


if __name__ == "__main__":
    with app.app_context():
        init_db()

    app.run(debug=True)