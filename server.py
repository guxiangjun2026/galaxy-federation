#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
星际联邦 Galaxy Federation —— 多人在线策略网页游戏服务端
零第三方依赖：http.server + sqlite3
功能：账号 / 资源产出 / 建筑 / 科技 / 舰队 / PVP 战斗 / 排行榜 / 联盟 / 战斗日志
"""
import os, json, time, hashlib, secrets, sqlite3, threading, random
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "galaxy.db")
WEB_DIR = os.path.join(BASE, "web")
LOCK = threading.Lock()

# ---------- 游戏配置 ----------
BUILDINGS = {
    "metal_mine":     {"name": "金属矿场",   "icon": "⛏️", "cost": {"metal": 100, "crystal": 50},   "mult": 1.5, "rate": {"metal": 100},  "desc": "每小时产出金属"},
    "crystal_mine":   {"name": "晶体矿场",   "icon": "💎", "cost": {"metal": 200, "crystal": 100}, "mult": 1.5, "rate": {"crystal": 60}, "desc": "每小时产出晶体"},
    "power_plant":    {"name": "发电站",     "icon": "⚡", "cost": {"metal": 150, "crystal": 100}, "mult": 1.5, "rate": {"energy": 80},  "desc": "每小时产出能源"},
    "command_center": {"name": "指挥中心",   "icon": "🏛️", "cost": {"metal": 500, "crystal": 300, "energy": 200}, "mult": 2.0, "desc": "主基地，提升整体实力"},
    "barracks":       {"name": "兵营",       "icon": "🪖", "cost": {"metal": 300, "crystal": 200}, "mult": 1.6, "desc": "训练舰队，等级决定可训兵种"},
    "lab":            {"name": "研究所",     "icon": "🔬", "cost": {"metal": 400, "crystal": 300, "energy": 100}, "mult": 1.8, "desc": "研究科技，等级决定科技上限"},
    "warehouse":      {"name": "仓库",       "icon": "📦", "cost": {"metal": 250, "crystal": 150}, "mult": 1.6, "desc": "提升资源存储上限与被掠夺保护"},
    "shield":         {"name": "护盾发生器", "icon": "🛡️", "cost": {"metal": 400, "crystal": 400, "energy": 200}, "mult": 1.8, "desc": "提升基地防御力"},
}
TECHS = {
    "mining":      {"name": "采矿技术", "icon": "⛏️", "cost": {"metal": 300, "crystal": 200, "energy": 100}, "mult": 1.8, "max": 20, "desc": "每级 +10% 资源产出"},
    "weapons":     {"name": "武器技术", "icon": "⚔️", "cost": {"metal": 400, "crystal": 300, "energy": 150}, "mult": 1.8, "max": 20, "desc": "每级 +10% 舰队攻击"},
    "armor":       {"name": "防御技术", "icon": "🧥", "cost": {"metal": 350, "crystal": 250, "energy": 150}, "mult": 1.8, "max": 20, "desc": "每级 +10% 舰队与基地防御"},
    "propulsion":  {"name": "推进技术", "icon": "🚀", "cost": {"metal": 300, "crystal": 300, "energy": 200}, "mult": 1.8, "max": 20, "desc": "每级 +8% 行进速度"},
    "energy_tech": {"name": "能源技术", "icon": "🔋", "cost": {"metal": 250, "crystal": 200, "energy": 250}, "mult": 1.8, "max": 20, "desc": "每级 +10% 能源产出"},
}
UNITS = {
    "scout":      {"name": "侦察舰", "icon": "🔭", "cost": {"metal": 100, "crystal": 50, "energy": 20},    "attack": 10,  "defense": 5,   "need": 1},
    "fighter":    {"name": "战斗机", "icon": "✈️", "cost": {"metal": 300, "crystal": 150, "energy": 80},   "attack": 45,  "defense": 25,  "need": 2},
    "cruiser":    {"name": "巡洋舰", "icon": "🛸", "cost": {"metal": 1000, "crystal": 600, "energy": 300}, "attack": 180, "defense": 120, "need": 4},
    "battleship": {"name": "战列舰", "icon": "🚀", "cost": {"metal": 4000, "crystal": 2500, "energy": 1200}, "attack": 700, "defense": 500, "need": 6},
}
RES = ("metal", "crystal", "energy")
RES_NAME = {"metal": "金属", "crystal": "晶体", "energy": "能源"}


# ---------- 数据库 ----------
def db():
    c = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    c = db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      username TEXT UNIQUE NOT NULL,
      pw TEXT NOT NULL,
      token TEXT UNIQUE NOT NULL,
      created REAL NOT NULL,
      last_tick REAL NOT NULL,
      metal REAL DEFAULT 3000, crystal REAL DEFAULT 2000, energy REAL DEFAULT 1500
    );
    CREATE TABLE IF NOT EXISTS buildings(user_id INTEGER, kind TEXT, level INTEGER DEFAULT 0, PRIMARY KEY(user_id,kind));
    CREATE TABLE IF NOT EXISTS techs(user_id INTEGER, kind TEXT, level INTEGER DEFAULT 0, PRIMARY KEY(user_id,kind));
    CREATE TABLE IF NOT EXISTS fleet(user_id INTEGER, kind TEXT, count INTEGER DEFAULT 0, PRIMARY KEY(user_id,kind));
    CREATE TABLE IF NOT EXISTS battles(
      id INTEGER PRIMARY KEY AUTOINCREMENT, attacker INTEGER, defender INTEGER,
      result TEXT, atk_name TEXT, def_name TEXT, atk_lost INTEGER, def_lost INTEGER,
      loot TEXT, detail TEXT, ts REAL
    );
    CREATE TABLE IF NOT EXISTS alliances(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
      leader INTEGER, descr TEXT DEFAULT '', created REAL
    );
    CREATE TABLE IF NOT EXISTS alliance_members(user_id INTEGER PRIMARY KEY, alliance_id INTEGER, role TEXT DEFAULT 'member');
    """)
    c.commit(); c.close()

def pw_hash(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100000).hex()
    return salt + "$" + h

def pw_check(pw, stored):
    try:
        salt, h = stored.split("$", 1)
        return pw_hash(pw, salt).split("$", 1)[1] == h
    except Exception:
        return False

def get_levels(c, table, uid):
    return {r["kind"]: r["level"] for r in c.execute("SELECT kind,level FROM %s WHERE user_id=?" % table, (uid,))}

def ensure_rows(c, uid):
    for t, kinds in (("buildings", BUILDINGS), ("techs", TECHS), ("fleet", UNITS)):
        for k in kinds:
            c.execute("INSERT OR IGNORE INTO %s(user_id,kind,level) VALUES(?,?,0)" % t if t != "fleet" else
                      "INSERT OR IGNORE INTO fleet(user_id,kind,count) VALUES(?,?,0)", (uid, k))

def rates(bl, tl):
    """每小时产出（含科技加成）"""
    mining = 1 + 0.10 * tl.get("mining", 0)
    energy = 1 + 0.10 * tl.get("energy_tech", 0)
    r = {"metal": 0.0, "crystal": 0.0, "energy": 0.0}
    for k, d in BUILDINGS.items():
        lv = bl.get(k, 0)
        if not lv or "rate" not in d: continue
        for res, base in d["rate"].items():
            bonus = energy if res == "energy" else mining
            r[res] += base * lv * bonus
    return r

def capacity(bl):
    return 5000 * (1.6 ** bl.get("warehouse", 0))

def tick(c, uid):
    """按流逝时间结算资源，返回本次是否发生结算"""
    row = c.execute("SELECT last_tick,metal,crystal,energy FROM users WHERE id=?", (uid,)).fetchone()
    if not row: return False
    now = time.time()
    dt = (now - row["last_tick"]) / 3600.0
    if dt <= 0: return False
    bl = get_levels(c, "buildings", uid); tl = get_levels(c, "techs", uid)
    r = rates(bl, tl); cap = capacity(bl)
    vals = []
    for res in RES:
        v = min(cap, row[res] + r[res] * dt)
        vals.append(v)
    c.execute("UPDATE users SET last_tick=?,metal=?,crystal=?,energy=? WHERE id=?", (now, *vals, uid))
    return True

def power_of(c, uid):
    bl = get_levels(c, "buildings", uid); tl = get_levels(c, "techs", uid)
    fl = {r["kind"]: r["count"] for r in c.execute("SELECT kind,count FROM fleet WHERE user_id=?", (uid,))}
    atk = sum(UNITS[k]["attack"] * n for k, n in fl.items()) * (1 + 0.10 * tl.get("weapons", 0))
    dfs = sum(UNITS[k]["defense"] * n for k, n in fl.items()) * (1 + 0.10 * tl.get("armor", 0))
    bld = sum(bl.values()) * 20 + bl.get("command_center", 0) * 100 + bl.get("shield", 0) * 150
    tech = sum(tl.values()) * 15
    return int(atk + dfs + bld + tech)

def cost_for(defn, level):
    return {res: int(round(defn["cost"][res] * (defn["mult"] ** level))) for res in defn["cost"]}

def affordable(have, cost):
    return all(have.get(r, 0) >= v for r, v in cost.items())

def pay(c, uid, cost):
    for r, v in cost.items():
        c.execute("UPDATE users SET %s=%s-%s WHERE id=?" % (r, r, v), (uid,))


# ---------- HTTP 处理 ----------
class Handler(BaseHTTPRequestHandler):
    server_version = "Galaxy/1.0"

    def log_message(self, fmt, *args):
        pass  # 静默，减少噪音

    def send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path, ctype):
        try:
            with open(path, "rb") as f: data = f.read()
        except FileNotFoundError:
            self.send_json({"err": "not_found"}, 404); return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except Exception:
            return {}

    def auth(self, c):
        q = parse_qs(urlparse(self.path).query)
        tok = (self.headers.get("Authorization", "").replace("Bearer ", "").strip()
               or q.get("token", [None])[0] or self.body().get("token"))
        if not tok: return None
        return c.execute("SELECT * FROM users WHERE token=?", (tok,)).fetchone()

    def do_GET(self):
        p = urlparse(self.path)
        path = p.path
        if path in ("/", "/index.html"):
            self.send_file(os.path.join(WEB_DIR, "index.html"), "text/html; charset=utf-8"); return
        if path == "/config":
            self.send_json({"buildings": BUILDINGS, "techs": TECHS, "units": UNITS,
                            "res_name": RES_NAME}); return
        if path.startswith("/api/"):
            self.api_get(path, parse_qs(p.query)); return
        self.send_json({"err": "not_found"}, 404)

    def do_POST(self):
        p = urlparse(self.path)
        if p.path.startswith("/api/"):
            self.api_post(p.path, self.body()); return
        self.send_json({"err": "not_found"}, 404)

    # ---- GET API ----
    def api_get(self, path, q):
        c = db()
        try:
            if path == "/api/state":
                u = self.auth(c)
                if not u: return self.send_json({"err": "unauthorized"}, 401)
                with LOCK:
                    tick(c, u["id"]); c.commit()
                    u = c.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
                    st = self.player_state(c, u)
                return self.send_json(st)
            if path == "/api/rank":
                with LOCK:
                    rows = c.execute("SELECT id,username FROM users").fetchall()
                    lst = sorted(({"name": r["username"], "power": power_of(c, r["id"])} for r in rows),
                                 key=lambda x: -x["power"])
                return self.send_json({"rank": lst[:50]})
            if path == "/api/players":
                u = self.auth(c)
                if not u: return self.send_json({"err": "unauthorized"}, 401)
                with LOCK:
                    rows = c.execute("SELECT id,username FROM users WHERE id<>?", (u["id"],)).fetchall()
                    lst = [{"id": r["id"], "name": r["username"], "power": power_of(c, r["id"])} for r in rows]
                return self.send_json({"players": sorted(lst, key=lambda x: -x["power"])})
            if path == "/api/battles":
                u = self.auth(c)
                if not u: return self.send_json({"err": "unauthorized"}, 401)
                rows = c.execute("SELECT * FROM battles WHERE attacker=? OR defender=? ORDER BY ts DESC LIMIT 50",
                                 (u["id"], u["id"])).fetchall()
                return self.send_json({"battles": [dict(r) for r in rows]})
            if path == "/api/alliances":
                with LOCK:
                    rows = c.execute("""SELECT a.id,a.name,a.descr,a.leader,u.username AS leader_name,
                                      (SELECT COUNT(*) FROM alliance_members m WHERE m.alliance_id=a.id) AS members
                                      FROM alliances a LEFT JOIN users u ON u.id=a.leader ORDER BY members DESC""").fetchall()
                return self.send_json({"alliances": [dict(r) for r in rows]})
            if path == "/api/alliance":
                u = self.auth(c)
                if not u: return self.send_json({"err": "unauthorized"}, 401)
                m = c.execute("SELECT alliance_id,role FROM alliance_members WHERE user_id=?", (u["id"],)).fetchone()
                if not m: return self.send_json({"alliance": None})
                a = c.execute("SELECT * FROM alliances WHERE id=?", (m["alliance_id"],)).fetchone()
                members = c.execute("""SELECT u.username,m.role FROM alliance_members m
                                       JOIN users u ON u.id=m.user_id WHERE m.alliance_id=?""",
                                    (m["alliance_id"],)).fetchall()
                return self.send_json({"alliance": dict(a) if a else None, "role": m["role"],
                                       "members": [dict(x) for x in members]})
            return self.send_json({"err": "not_found"}, 404)
        finally:
            c.close()

    def player_state(self, c, u):
        bl = get_levels(c, "buildings", u["id"])
        tl = get_levels(c, "techs", u["id"])
        fl = {r["kind"]: r["count"] for r in c.execute("SELECT kind,count FROM fleet WHERE user_id=?", (u["id"],))}
        m = c.execute("SELECT alliance_id FROM alliance_members WHERE user_id=?", (u["id"],)).fetchone()
        return {
            "user": {"id": u["id"], "username": u["username"], "token": u["token"], "created": u["created"]},
            "res": {r: int(u[r]) for r in RES},
            "rates": {r: round(v, 1) for r, v in rates(bl, tl).items()},
            "capacity": int(capacity(bl)),
            "buildings": bl, "techs": tl, "fleet": fl,
            "power": power_of(c, u["id"]),
            "alliance_id": m["alliance_id"] if m else None,
        }

    # ---- POST API ----
    def api_post(self, path, b):
        c = db()
        try:
            if path == "/api/register":
                name = str(b.get("username", "")).strip()
                pw = str(b.get("password", ""))
                if not (3 <= len(name) <= 20) or len(pw) < 4:
                    return self.send_json({"err": "用户名需3-20字符，密码至少4位"}, 400)
                with LOCK:
                    if c.execute("SELECT 1 FROM users WHERE username=?", (name,)).fetchone():
                        return self.send_json({"err": "用户名已存在"}, 400)
                    tok = secrets.token_hex(16); now = time.time()
                    try:
                        c.execute("INSERT INTO users(username,pw,token,created,last_tick) VALUES(?,?,?,?,?)",
                                  (name, pw_hash(pw), tok, now, now))
                        uid = c.execute("SELECT id FROM users WHERE username=?", (name,)).fetchone()["id"]
                        ensure_rows(c, uid)
                        # 初始：指挥中心/矿场/晶体矿/发电站各1级，保证有基础产出，避免卡死
                        c.execute("UPDATE buildings SET level=1 WHERE user_id=? AND kind IN ('command_center','metal_mine','crystal_mine','power_plant')", (uid,))
                        c.commit()
                    except sqlite3.IntegrityError:
                        return self.send_json({"err": "用户名已存在"}, 400)
                return self.send_json({"ok": True, "token": tok, "username": name})

            if path == "/api/login":
                name = str(b.get("username", "")).strip(); pw = str(b.get("password", ""))
                with LOCK:
                    u = c.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
                    if not u or not pw_check(pw, u["pw"]):
                        return self.send_json({"err": "用户名或密码错误"}, 401)
                return self.send_json({"ok": True, "token": u["token"], "username": name})

            u = self.auth(c)
            if not u: return self.send_json({"err": "unauthorized"}, 401)
            uid = u["id"]

            if path == "/api/build":
                kind = b.get("building")
                if kind not in BUILDINGS: return self.send_json({"err": "无效建筑"}, 400)
                defn = BUILDINGS[kind]
                with LOCK:
                    tick(c, uid)
                    lv = c.execute("SELECT level FROM buildings WHERE user_id=? AND kind=?", (uid, kind)).fetchone()["level"]
                    cmd = c.execute("SELECT level FROM buildings WHERE user_id=? AND kind='command_center'", (uid,)).fetchone()["level"]
                    if kind != "command_center" and lv >= cmd * 5:
                        return self.send_json({"err": "需先升级指挥中心"}, 400)
                    cost = cost_for(defn, lv)
                    have = {r: c.execute("SELECT %s FROM users WHERE id=?" % r, (uid,)).fetchone()[0] for r in RES}
                    if not affordable(have, cost): return self.send_json({"err": "资源不足", "cost": cost}, 400)
                    pay(c, uid, cost)
                    c.execute("UPDATE buildings SET level=level+1 WHERE user_id=? AND kind=?", (uid, kind))
                    c.commit()
                return self.send_json({"ok": True, "level": lv + 1})

            if path == "/api/tech":
                kind = b.get("tech")
                if kind not in TECHS: return self.send_json({"err": "无效科技"}, 400)
                defn = TECHS[kind]
                with LOCK:
                    tick(c, uid)
                    lv = c.execute("SELECT level FROM techs WHERE user_id=? AND kind=?", (uid, kind)).fetchone()["level"]
                    lab = c.execute("SELECT level FROM buildings WHERE user_id=? AND kind='lab'", (uid,)).fetchone()["level"]
                    if lab < 1: return self.send_json({"err": "需先建造研究所"}, 400)
                    if lv >= min(defn["max"], lab * 5): return self.send_json({"err": "需升级研究所或已达上限"}, 400)
                    cost = cost_for(defn, lv)
                    have = {r: c.execute("SELECT %s FROM users WHERE id=?" % r, (uid,)).fetchone()[0] for r in RES}
                    if not affordable(have, cost): return self.send_json({"err": "资源不足", "cost": cost}, 400)
                    pay(c, uid, cost)
                    c.execute("UPDATE techs SET level=level+1 WHERE user_id=? AND kind=?", (uid, kind))
                    c.commit()
                return self.send_json({"ok": True, "level": lv + 1})

            if path == "/api/train":
                kind = b.get("unit"); n = int(b.get("count", 1))
                if kind not in UNITS or n < 1 or n > 100: return self.send_json({"err": "参数错误"}, 400)
                defn = UNITS[kind]
                with LOCK:
                    tick(c, uid)
                    barracks = c.execute("SELECT level FROM buildings WHERE user_id=? AND kind='barracks'", (uid,)).fetchone()["level"]
                    if barracks < defn["need"]: return self.send_json({"err": "兵营等级不足(需%d级)" % defn["need"]}, 400)
                    cost = {r: v * n for r, v in defn["cost"].items()}
                    have = {r: c.execute("SELECT %s FROM users WHERE id=?" % r, (uid,)).fetchone()[0] for r in RES}
                    if not affordable(have, cost): return self.send_json({"err": "资源不足", "cost": cost}, 400)
                    pay(c, uid, cost)
                    c.execute("UPDATE fleet SET count=count+? WHERE user_id=? AND kind=?", (n, uid, kind))
                    c.commit()
                return self.send_json({"ok": True, "count": n})

            if path == "/api/attack":
                target = b.get("target")
                try: tid = int(target)
                except Exception: return self.send_json({"err": "目标无效"}, 400)
                if tid == uid: return self.send_json({"err": "不能攻击自己"}, 400)
                with LOCK:
                    tick(c, uid)
                    victim = c.execute("SELECT * FROM users WHERE id=?", (tid,)).fetchone()
                    if not victim: return self.send_json({"err": "目标不存在"}, 404)
                    # 冷却：10秒内不能重复攻击同一目标
                    last = c.execute("SELECT ts FROM battles WHERE attacker=? AND defender=? ORDER BY ts DESC LIMIT 1", (uid, tid)).fetchone()
                    if last and time.time() - last["ts"] < 10:
                        return self.send_json({"err": "目标冷却中，请稍后再战"}, 429)
                    atk_tl = get_levels(c, "techs", uid); def_tl = get_levels(c, "techs", tid)
                    atk_fl = {r["kind"]: r["count"] for r in c.execute("SELECT kind,count FROM fleet WHERE user_id=?", (uid,))}
                    def_fl = {r["kind"]: r["count"] for r in c.execute("SELECT kind,count FROM fleet WHERE user_id=?", (tid,))}
                    if sum(atk_fl.values()) < 1: return self.send_json({"err": "没有可出征的舰队"}, 400)
                    atk_p = sum(UNITS[k]["attack"] * n for k, n in atk_fl.items()) * (1 + 0.10 * atk_tl.get("weapons", 0))
                    def_p = (sum(UNITS[k]["defense"] * n for k, n in def_fl.items()) * (1 + 0.10 * def_tl.get("armor", 0))
                             + victim_shield(c, tid) * (1 + 0.10 * def_tl.get("armor", 0)))
                    atk_final = atk_p * random.uniform(0.85, 1.15)
                    def_final = def_p * random.uniform(0.90, 1.10)
                    win = atk_final > def_final
                    ratio = atk_final / max(1.0, def_final)
                    #  loss fraction
                    if win:
                        def_loss = min(0.95, max(0.15, 0.30 + 0.20 * (ratio - 1)))
                        atk_loss = min(0.40, max(0.05, 0.10 / ratio))
                    else:
                        atk_loss = min(0.95, max(0.20, 0.30 + 0.20 * (1/max(0.1, ratio)) - 0.20))
                        def_loss = min(0.40, max(0.05, 0.10 * ratio))
                    for who, loss in ((uid, atk_loss), (tid, def_loss)):
                        for k, n in (atk_fl if who == uid else def_fl).items():
                            if n > 0:
                                lost = int(round(n * loss))
                                c.execute("UPDATE fleet SET count=MAX(0,count-?) WHERE user_id=? AND kind=?", (lost, who, k))
                    # 战利品
                    loot = {}
                    if win:
                        vb = get_levels(c, "buildings", tid)
                        prot = min(0.6, 0.05 * vb.get("warehouse", 0))
                        for r in RES:
                            val = c.execute("SELECT %s FROM users WHERE id=?" % r, (tid,)).fetchone()[0]
                            take = int(val * 0.30 * (1 - prot))
                            take = min(take, int(val))
                            if take > 0:
                                c.execute("UPDATE users SET %s=%s-? WHERE id=?" % (r, r), (take, tid))
                                # 受己方仓库上限保护
                                mycap = capacity(get_levels(c, "buildings", uid))
                                cur = c.execute("SELECT %s FROM users WHERE id=?" % r, (uid,)).fetchone()[0]
                                add = min(take, max(0, int(mycap - cur)))
                                c.execute("UPDATE users SET %s=%s+? WHERE id=?" % (r, r), (add, uid))
                                loot[r] = add
                    detail = "攻击力 %d vs 防御力 %d，%s" % (int(atk_final), int(def_final), "进攻获胜" if win else "进攻失败")
                    c.execute("""INSERT INTO battles(attacker,defender,result,atk_name,def_name,atk_lost,def_lost,loot,detail,ts)
                                 VALUES(?,?,?,?,?,?,?,?,?,?)""",
                              (uid, tid, "win" if win else "lose", u["username"], victim["username"],
                               int(sum(atk_fl.values()) * atk_loss), int(sum(def_fl.values()) * def_loss),
                               json.dumps(loot, ensure_ascii=False), detail, time.time()))
                    c.commit()
                return self.send_json({"ok": True, "win": win, "detail": detail, "loot": loot,
                                       "atk_lost": int(sum(atk_fl.values()) * atk_loss),
                                       "def_lost": int(sum(def_fl.values()) * def_loss)})

            if path == "/api/alliance/create":
                name = str(b.get("name", "")).strip(); descr = str(b.get("descr", ""))[:100]
                if not (2 <= len(name) <= 24): return self.send_json({"err": "联盟名需2-24字符"}, 400)
                with LOCK:
                    if c.execute("SELECT 1 FROM alliance_members WHERE user_id=?", (uid,)).fetchone():
                        return self.send_json({"err": "你已在联盟中"}, 400)
                    try:
                        c.execute("INSERT INTO alliances(name,leader,descr,created) VALUES(?,?,?,?)",
                                  (name, uid, descr, time.time()))
                        aid = c.execute("SELECT id FROM alliances WHERE name=?", (name,)).fetchone()["id"]
                        c.execute("INSERT INTO alliance_members(user_id,alliance_id,role) VALUES(?,?,'leader')", (uid, aid))
                        c.commit()
                    except sqlite3.IntegrityError:
                        return self.send_json({"err": "联盟名已存在"}, 400)
                return self.send_json({"ok": True, "id": aid})

            if path == "/api/alliance/join":
                try: aid = int(b.get("id"))
                except Exception: return self.send_json({"err": "联盟无效"}, 400)
                with LOCK:
                    if c.execute("SELECT 1 FROM alliance_members WHERE user_id=?", (uid,)).fetchone():
                        return self.send_json({"err": "你已在联盟中"}, 400)
                    if not c.execute("SELECT 1 FROM alliances WHERE id=?", (aid,)).fetchone():
                        return self.send_json({"err": "联盟不存在"}, 404)
                    c.execute("INSERT INTO alliance_members(user_id,alliance_id,role) VALUES(?,?,'member')", (uid, aid))
                    c.commit()
                return self.send_json({"ok": True})

            if path == "/api/alliance/leave":
                with LOCK:
                    m = c.execute("SELECT alliance_id,role FROM alliance_members WHERE user_id=?", (uid,)).fetchone()
                    if not m: return self.send_json({"err": "你不在联盟中"}, 400)
                    if m["role"] == "leader":
                        others = c.execute("SELECT user_id FROM alliance_members WHERE alliance_id=? AND user_id<>?",
                                           (m["alliance_id"], uid)).fetchone()
                        c.execute("DELETE FROM alliances WHERE id=?", (m["alliance_id"],))
                        c.execute("DELETE FROM alliance_members WHERE alliance_id=?", (m["alliance_id"],))
                    else:
                        c.execute("DELETE FROM alliance_members WHERE user_id=?", (uid,))
                    c.commit()
                return self.send_json({"ok": True})

            return self.send_json({"err": "not_found"}, 404)
        finally:
            c.close()


def victim_shield(c, uid):
    bl = get_levels(c, "buildings", uid)
    return bl.get("shield", 0) * 150 + bl.get("command_center", 0) * 80


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", "8080"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print("Galaxy Federation running on 0.0.0.0:%d (db=%s)" % (port, DB_PATH), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
