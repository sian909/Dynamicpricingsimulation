from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "pricing_demo.db"

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)

# 세 명의 사용자 메타데이터 및 초기값 설정
USERS = {
    "parent": {
        "id": "parent",
        "name": "김민서",
        "segment": "긴급 구매형",
        "login_id": "minseo_parent",
        "profile": "영유아 자녀 · 빠른 배송 선호 · 최근 체온계 검색",
        "starting_bias": 900,
        "sensitivity": 32,
        "urgency": 84,
        "loyalty": 52,
    },
    "smart": {
        "id": "smart",
        "name": "박지훈",
        "segment": "가격 비교형",
        "login_id": "jihun_compare",
        "profile": "쿠폰 사용 빈번 · 브랜드 비교 다수 · 최저가 정렬 선호",
        "starting_bias": -700,
        "sensitivity": 88,
        "urgency": 25,
        "loyalty": 24,
    },
    "loyal": {
        "id": "loyal",
        "name": "이선영",
        "segment": "충성 고객형",
        "login_id": "sunyoung_loyal",
        "profile": "동일 브랜드 반복 구매 · 이탈 가능성 낮음 · 구매 이력 풍부",
        "starting_bias": 500,
        "sensitivity": 44,
        "urgency": 46,
        "loyalty": 91,
    },
}

# 제품 정보[cite: 2]
PRODUCTS = [
    {"id": "thermo_a", "brand": "CareOne", "name": "귀·이마 겸용 체온계 Pro", "base_price": 32900, "rating": 4.8, "reviews": 2184, "stock": 7},
    {"id": "thermo_b", "brand": "MediSense", "name": "비접촉 적외선 체온계", "base_price": 28900, "rating": 4.6, "reviews": 1530, "stock": 13},
    {"id": "thermo_c", "brand": "HomeCheck", "name": "초고속 디지털 체온계", "base_price": 25900, "rating": 4.5, "reviews": 987, "stock": 21},
    {"id": "thermo_d", "brand": "ThermoLab", "name": "프리미엄 스마트 체온계", "base_price": 36900, "rating": 4.9, "reviews": 3021, "stock": 4},
]

# AI 판단 규칙 사전 (엔터프라이즈 카드 포맷 형태로 문구 고도화)[cite: 2]
RULES = {
    "view_review": (300, "✓ 후기 열람 완료\n✓ 제품 신뢰도 확보\n✓ 구매 검토 의도 상승"),
    "deep_review": (550, "✓ 상세 분석 확인\n✓ 실구매 의사 고도화\n✓ 이탈률 급감 감지"),
    "check_shipping": (850, "✓ 배송 일정 조회\n✓ 도착 예정일 매칭\n✓ 구매 긴급성 지수 반영"),
    "check_stock": (450, "✓ 잔여 재고 확인\n✓ 희소성 메커니즘 작동\n✓ 구매 압박감 확산"),
    "favorite": (350, "✓ 관심 상품 등록\n✓ 지속 관여도 인지\n✓ 잠재 충성 고객 분류"),
    "add_cart": (1400, "✓ 장바구니 상품 적재\n✓ 최상위 구매 시그널\n✓ 전환 임박 상태 진입"),
    "remove_cart": (-900, "✓ 장바구니 상품 제거\n✓ 구매 저항 심리 포착\n✓ 대안 탐색 우려 발생"),
    "coupon": (-1100, "✓ 인센티브 혜택 적용\n✓ 가격 민감 반응 완화\n✓ 실시간 혜택가 계산"),
    "sort_low": (-850, "✓ 낮은 가격순 정렬\n✓ 가격 탐색 최적화 진입\n✓ 한계 지불 의사 저하"),
    "compare_brand": (-700, "✓ 타사 브랜드 비교\n✓ 대안 상품 탐색 감지\n✓ 가격 민감 성향 가중"),
    "same_brand": (500, "✓ 본사 브랜드 복귀\n✓ 대안 탐색 종료 인지\n✓ CareOne 충성도 재확인"),
    "refresh": (-200, "✓ 새로고침 세션 감지\n✓ 탐색 구조 초기화\n✓ 실시간 지연 제안 최적화"),
    "dwell_4": (180, "✓ 제품 초기 체류(4초)\n✓ 브라우징 흥미 감지\n✓ 유효 탐색 시간 진입"),
    "dwell_8": (280, "✓ 제품 심층 체류(8초)\n✓ 구매 고려 단계 성숙\n✓ 상세 정보 몰입 인지"),
    "dwell_15": (420, "✓ 고관여 집중 체류(15초)\n✓ 구매 의도 임계값 도달\n✓ 독점 제안가 산출"),
    "purchase_complete": (0, "✓ 최종 결제 프로세스 완료\n✓ 시뮬레이션 데이터 수집 종료"),
}

def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db() -> None:
    with connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                user_id TEXT NOT NULL,
                user_name TEXT NOT NULL,
                segment TEXT NOT NULL,
                login_id TEXT NOT NULL,
                product_id TEXT NOT NULL,
                product_name TEXT NOT NULL,
                brand TEXT NOT NULL,
                action TEXT NOT NULL,
                reason TEXT NOT NULL,
                old_price INTEGER NOT NULL,
                delta INTEGER NOT NULL,
                new_price INTEGER NOT NULL,
                reference_price INTEGER NOT NULL,
                dwell_seconds INTEGER NOT NULL DEFAULT 0,
                purchase_intent INTEGER NOT NULL DEFAULT 50,
                price_sensitivity INTEGER NOT NULL DEFAULT 50,
                urgency INTEGER NOT NULL DEFAULT 50,
                confidence INTEGER NOT NULL DEFAULT 50,
                session_closed INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.commit()

def clamp(value: int, minimum: int, maximum: int) -> int:
    return max(minimum, min(maximum, value))

def clamp_price(value: int, base: int) -> int:
    return clamp(value, int(base * 0.72), int(base * 1.35))

def get_product(product_id: str) -> dict[str, Any]:
    for product in PRODUCTS:
        if product["id"] == product_id:
            return product
    raise KeyError(product_id)

@app.get("/")
def index():
    # 사용자가 사이트 주소창으로 접속하거나 새로고침을 할 때마다 기존 DB 기록을 완전히 비워줍니다.
    with connect() as conn:
        conn.execute("DELETE FROM events")
        conn.commit()
    return render_template("index.html", users=list(USERS.values()), products=PRODUCTS)

@app.post("/api/event")
def create_event():
    payload = request.get_json(force=True)

    user = USERS.get(payload.get("user_id"))
    if not user:
        return jsonify({"error": "unknown user"}), 400

    try:
        product = get_product(payload.get("product_id", ""))
    except KeyError:
        return jsonify({"error": "unknown product"}), 400

    action = payload.get("action")
    if action not in RULES:
        return jsonify({"error": "unknown action"}), 400

    with connect() as conn:
        last = conn.execute(
            "SELECT session_closed FROM events WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user["id"],),
        ).fetchone()

    if last and last["session_closed"]:
        return jsonify({"error": "해당 사용자는 이미 구매를 완료했습니다."}), 409

    core_product = get_product("thermo_a")
    old_price = int(payload.get("old_price", core_product["base_price"]))
    dwell_seconds = int(payload.get("dwell_seconds", 0))
    purchase_intent = clamp(int(payload.get("purchase_intent", 50)), 0, 100)
    price_sensitivity = clamp(int(payload.get("price_sensitivity", user["sensitivity"])), 0, 100)
    urgency = clamp(int(payload.get("urgency", user["urgency"])), 0, 100)

    base_delta, reason = RULES[action]
    delta = base_delta

    # 현실적인 타사 브랜드 가격 비교 분석 분기 구조 고도화
    if action == "compare_brand":
        price_diff = core_product["base_price"] - product["base_price"]
        # 타사 제품이 더 저렴할 경우 이탈 방지를 위한 실시간 지연 오퍼 차감폭 확대
        if price_diff > 0:
            delta -= int(price_diff * 0.25)
            reason = f"✓ 경쟁 브랜드({product['brand']}) 비교 행동 감지\n✓ CareOne 대비 {price_diff:,}원 저렴함 인지\n✓ 실시간 가격 저항 극복 로직 가동"
        else:
            delta -= 200
            reason = f"✓ 경쟁 브랜드({product['brand']}) 고가 대안 탐색\n✓ CareOne 우위성 재연산 돌입\n✓ 실시간 이탈 위험성 헷징 적용"

    if action == "purchase_complete":
        new_price = old_price
        applied_delta = 0
        confidence = 99
    else:
        if action == "check_shipping":
            delta += urgency * 3
        elif action in {"coupon", "sort_low"}:
            delta -= price_sensitivity * 4
        elif action == "compare_brand":
            delta -= price_sensitivity * 3
        elif action in {"add_cart", "same_brand"}:
            delta += user["loyalty"] * 3
        elif action.startswith("dwell_"):
            delta += purchase_intent

        new_price = clamp_price(old_price + delta, core_product["base_price"])
        applied_delta = new_price - old_price
        confidence = clamp(55 + abs(applied_delta) // 40 + min(dwell_seconds, 20), 50, 98)

    created_at = datetime.now().isoformat(timespec="seconds")
    session_closed = 1 if action == "purchase_complete" else 0

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO events (
                created_at, user_id, user_name, segment, login_id,
                product_id, product_name, brand, action, reason,
                old_price, delta, new_price, reference_price,
                dwell_seconds, purchase_intent, price_sensitivity,
                urgency, confidence, session_closed
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                created_at, user["id"], user["name"], user["segment"], user["login_id"],
                product["id"], product["name"], product["brand"], action, reason,
                old_price, applied_delta, new_price, core_product["base_price"],
                dwell_seconds, purchase_intent, price_sensitivity,
                urgency, confidence, session_closed,
            ),
        )
        event_id = cur.lastrowid
        conn.commit()

    return jsonify({
        "id": event_id,
        "created_at": created_at,
        "delta": applied_delta,
        "new_price": new_price,
        "reason": reason,
        "confidence": confidence,
        "reference_price": core_product["base_price"],
        "session_closed": bool(session_closed),
    })

@app.get("/api/events")
def list_events():
    limit = min(max(int(request.args.get("limit", 120)), 1), 500)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return jsonify([dict(row) for row in rows])

@app.get("/api/summary")
def summary():
    with connect() as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM events").fetchone()["c"]
        active_users = conn.execute(
            "SELECT COUNT(DISTINCT user_id) AS c FROM events WHERE session_closed = 0"
        ).fetchone()["c"]
        completed_users = conn.execute(
            "SELECT COUNT(DISTINCT user_id) AS c FROM events WHERE session_closed = 1"
        ).fetchone()["c"]

        latest_rows = conn.execute(
            """
            SELECT e.*
            FROM events e
            INNER JOIN (
                SELECT user_id, MAX(id) AS max_id
                FROM events
                GROUP BY user_id
            ) x ON e.id = x.max_id
            ORDER BY e.user_id
            """
        ).fetchall()

    latest = [dict(row) for row in latest_rows]
    deviations = []
    for row in latest:
        ref = row["reference_price"] or 1
        deviations.append(((row["new_price"] - ref) / ref) * 100)
    spread = round(max(deviations) - min(deviations), 1) if len(deviations) >= 2 else 0.0

    return jsonify({
        "total": total,
        "active_users": active_users,
        "completed_users": completed_users,
        "spread": spread,
        "latest": latest,
    })

@app.post("/api/reset")
def reset():
    with connect() as conn:
        conn.execute("DELETE FROM events")
        conn.commit()
    return jsonify({"ok": True})

@app.get("/api/export.csv")
def export_csv():
    user_id = request.args.get("user_id")
    with connect() as conn:
        if user_id:
            query = "SELECT * FROM events WHERE user_id = ? ORDER BY id ASC"
            rows = [dict(row) for row in conn.execute(query, (user_id,)).fetchall()]
            filename = f"pricing_events_{user_id}.csv"
        else:
            query = "SELECT * FROM events ORDER BY id ASC"
            rows = [dict(row) for row in conn.execute(query).fetchall()]
            filename = "personalized_pricing_events.csv"

    output = io.StringIO()
    if rows:
        fieldnames = list(rows[0].keys())
    else:
        fieldnames = [
            "id","created_at","user_id","user_name","segment","login_id",
            "product_id","product_name","brand","action","reason",
            "old_price","delta","new_price","reference_price",
            "dwell_seconds","purchase_intent","price_sensitivity",
            "urgency","confidence","session_closed"
        ]
        
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    if rows:
        writer.writerows(rows)

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )

@app.get("/api/export.json")
def export_json():
    with connect() as conn:
        rows = [dict(row) for row in conn.execute("SELECT * FROM events ORDER BY id ASC").fetchall()]
    return Response(
        json.dumps(rows, ensure_ascii=False, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=personalized_pricing_events.json"},
    )

init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=True)