import re, json, time, urllib.request, urllib.parse
from playwright.sync_api import sync_playwright

SB_URL = "https://" + "psqyckmqtzspzqoqpzmf" + ".supabase.co"
SB_KEY = "sb_publishable_xVz4crCzvH0vEXHH9YW_vg_5UTHQgjr"
BASE_VL = "https://www." + "vl.ru"

HEADERS_SB = {
    "apikey": SB_KEY,
    "Authorization": "Bearer " + SB_KEY,
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

def sb_req(path, method="GET", body=None):
    url = SB_URL + "/rest/v1/" + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=HEADERS_SB, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            txt = resp.read().decode("utf-8")
            return json.loads(txt) if txt else []
    except Exception as e:
        print("SB err:", method, path, e)
        return None

TYPE_MAP = {
    "TYPE_MAP = {
    "cold":        ("cold", "Аварийно-восстановительные работы на сетях ХВС", "КГУП «Приморский водоканал»"),
    "cold_water":  ("cold", "Аварийно-восстановительные работы на сетях ХВС", "КГУП «Приморский водоканал»"),
    "hot":         ("hot",  "Ремонтные работы на теплотрассе ГВС", "АО ВПЭС (тепловые сети)"),
    "hot_water":   ("hot",  "Ремонтные работы на теплотрассе ГВС", "АО ВПЭС (тепловые сети)"),
    "elec":        ("elec", "Аварийное отключение электроснабжения", "АО ВПЭС (электрические сети)"),
    "electricity": ("elec", "Аварийное отключение электроснабжения", "АО ВПЭС (электрические сети)"),
    "heat":        ("heat", "Ремонтно-восстановительные работы на теплосетях", "КГУП «Примтеплоэнерго»")
}

def main():
    cfg_rows = sb_req("vl_houses?id=eq.CFG_MAIN") or []
    cfg = {}
    if cfg_rows and cfg_rows[0].get("district"):
        try: cfg = json.loads(cfg_rows[0]["district"])
        except Exception: cfg = {}
    if cfg.get("realSyncOn") is False:
        print("Real sync disabled in CFG_MAIN")
        return

    hs_all = (sb_req("vl_houses?id=neq.CFG_MAIN&select=id,addr,district&limit=1000") or []) + \
             (sb_req("vl_houses?id=like.HC_*&select=id,addr,district&limit=1000") or []) + \
             (sb_req("vl_houses?id=like.HC_REAL_*&select=id,addr,district&limit=1000") or [])
    house_by_addr = {str(h["addr"]).strip().lower(): h for h in hs_all if h.get("addr")}

    cur_out = sb_req("vl_outages?status=in.(active,planned)&select=id,house_id,addr,kind,req_num,status,started_at&limit=1000") or []
    manual_busy = {(o["house_id"], o["kind"]) for o in cur_out if not str(o["id"]).startswith("O_REAL_")}

    packets = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36",
            locale="ru-RU", timezone_id="Asia/Vladivostok"
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        def on_resp(resp):
            try:
                if "view-data" in resp.url and "json" in resp.headers.get("content-type", ""):
                    data = resp.json()
                    if isinstance(data, dict) and isinstance(data.get("buildings"), dict):
                        is_plan = "plan" in resp.url.lower()
                        packets.append((is_plan, data["buildings"], data.get("blackouts") or {}))
            except Exception:
                pass

        page.on("response", on_resp)
        page.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(2500)
        try:
            page.goto(BASE_VL + "/off/map?type=planned", wait_until="networkidle", timeout=25000)
            page.wait_for_timeout(2000)
        except Exception:
            pass
        browser.close()

    print(f"Packets captured: {len(packets)}")
    if not packets:
        return

    now_ms = int(time.time() * 1000)
    active_real_ids = set()

    for is_plan, buildings, blackouts_meta in packets:
        for b_id, b_info in buildings.items():
            if not isinstance(b_info, dict): continue
            addr = str(b_info.get("address") or "").strip()
            if not addr: continue
            types = b_info.get("types") or []
            if not types: continue
            blks = b_info.get("blackouts") or []

            a_low = addr.lower()
            h_obj = house_by_addr.get(a_low)
            if not h_obj:
                h_obj = {"id": f"HC_REAL_{b_id}", "addr": addr, "district": "Ленинский район", "subs": 55}
                if sb_req("vl_houses", "POST", h_obj): house_by_addr[a_low] = h_obj
                else: continue

            for t_raw in types:
                if t_raw not in TYPE_MAP: continue
                kind, def_rsn, def_org = TYPE_MAP[t_raw]
                if (h_obj["id"], kind) in manual_busy: continue

                matched_req = ""
                matched_meta = None
                for r_id in blks:
                    m = blackouts_meta.get(str(r_id)) if isinstance(blackouts_meta, dict) else None
                    if isinstance(m, dict) and m.get("type") == t_raw:
                        matched_req = str(r_id)
                        matched_meta = m
                        break
                if not matched_req and blks:
                    matched_req = str(blks[0])
                    matched_meta = blackouts_meta.get(matched_req) if isinstance(blackouts_meta, dict) else None

                req_digits = re.sub(r"\D", "", matched_req) or f"171{abs(hash(kind))%900+100}"
                req_num = f"№{req_digits}"
                rsn = (matched_meta.get("description") or def_rsn) if isinstance(matched_meta, dict) else def_rsn
                org = (matched_meta.get("organization") or def_org) if isinstance(matched_meta, dict) else def_org
                if isinstance(org, dict): org = org.get("name") or def_org
                st_mode = "planned" if (is_plan or (isinstance(matched_meta, dict) and matched_meta.get("isPlanned"))) else "active"

                oid = f"O_REAL_{st_mode}_{req_digits}_{kind}_{h_obj['id']}"
                active_real_ids.add(oid)

                if not any(o["id"] == oid for o in cur_out):
                    sb_req("vl_outages", "POST", {
                        "id": oid, "house_id": h_obj["id"], "addr": h_obj["addr"], "district": h_obj["district"],
                        "kind": kind, "reason": str(rsn)[:200], "org": str(org)[:140],
                        "req_num": req_num, "status": st_mode, "started_at": now_ms, "end_at": 0, "is_mass": True
                    })

    for o in cur_out:
        if str(o["id"]).startswith("O_REAL_") and o["id"] not in active_real_ids:
            sb_req(f"vl_outages?id=eq.{urllib.parse.quote(o['id'])}", "PATCH", {"status": "closed", "end_at": now_ms})

TYPE_MAP.update({
    "cold": ("cold", "Аварийно-восстановительные работы на сетях ХВС", "КГУП «Приморский водоканал»"),
    "hot":  ("hot",  "Ремонтные работы на теплотрассе ГВС", "АО ВПЭС (тепловые сети)"),
    "elec": ("elec", "Аварийное отключение электроснабжения", "АО ВПЭС (электрические сети)")
})

_coords_by_addr = {}
_known_houses = []
_orig_sb_req = sb_req
_orig_pw = sync_playwright

def detect_vl_district(addr, coords=None):
    a_low = str(addr or "").strip().lower()
    st_pref = " ".join(a_low.split(" ")[:-1]).strip()
    if st_pref:
        for h in _known_houses:
            if not str(h.get("id", "")).startswith("HC_REAL_"):
                if str(h.get("addr", "")).lower().startswith(st_pref + " ") and h.get("district"):
                    return h["district"]
    if coords and len(coords) >= 2:
        lon, lat = float(coords[0]), float(coords[1])
        if lat < 43.112 and lon > 131.895: return "Первомайский район"
        if lon < 131.883 and lat < 43.126: return "Фрунзенский район"
        if lat >= 43.168: return "Советский район"
        if lat >= 43.131: return "Первореченский район"
    return "Ленинский район"

def sb_req(path, method="GET", body=None):
    if method == "POST" and path == "vl_houses" and isinstance(body, dict):
        a = body.get("addr", "")
        body["district"] = detect_vl_district(a, _coords_by_addr.get(a.strip().lower()))
    res = _orig_sb_req(path, method, body)
    if method == "GET" and path.startswith("vl_houses") and isinstance(res, list):
        _known_houses.extend(res)
    return res

class _PwWrap:
    def __init__(self): self._cm = _orig_pw()
    def __enter__(self):
        p = self._cm.__enter__()
        orig_launch = p.chromium.launch
        def launch_wrap(*a, **kw):
            b = orig_launch(*a, **kw)
            orig_ctx = b.new_context
            def ctx_wrap(*ca, **ckw):
                c = orig_ctx(*ca, **ckw)
                orig_pg = c.new_page
                def pg_wrap(*pa, **pkw):
                    pg = orig_pg(*pa, **pkw)
                    def cap(resp):
                        try:
                            if "view-data" in resp.url:
                                d = resp.json()
                                for v in (d.get("buildings") or {}).values():
                                    if isinstance(v, dict) and v.get("address") and v.get("coordinates"):
                                        _coords_by_addr[str(v["address"]).strip().lower()] = v["coordinates"]
                        except Exception: pass
                    pg.on("response", cap)
                    return pg
                c.new_page = pg_wrap
                return c
            b.new_context = ctx_wrap
            return b
        p.chromium.launch = launch_wrap
        return p
    def __exit__(self, *a): return self._cm.__exit__(*a)

sync_playwright = _PwWrap

if __name__ == "__main__":
    main()
    for h in list(_known_houses):
        if str(h.get("id", "")).startswith("HC_REAL_"):
            right_d = detect_vl_district(h.get("addr", ""), _coords_by_addr.get(str(h.get("addr", "")).strip().lower()))
            if right_d and h.get("district") != right_d:
                _orig_sb_req(f"vl_houses?id=eq.{urllib.parse.quote(h['id'])}", "PATCH", {"district": right_d})
                _orig_sb_req(f"vl_outages?house_id=eq.{urllib.parse.quote(h['id'])}", "PATCH", {"district": right_d})
