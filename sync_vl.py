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
    "cold_water":      ("cold", "Аварийно-восстановительные работы на сетях ХВС", "КГУП «Приморский водоканал»"),
    "hot_water":       ("hot",  "Ремонтные работы на теплотрассе ГВС", "АО ВПЭС (тепловые сети)"),
    "electricity":     ("elec", "Аварийное отключение электроснабжения", "АО ВПЭС (электрические сети)"),
    "heating":         ("heat", "Ремонтно-восстановительные работы на теплосетях", "КГУП «Примтеплоэнерго»"),
    "central_heating": ("heat", "Ремонтно-восстановительные работы на теплосетях", "КГУП «Примтеплоэнерго»")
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

    cur_out = sb_req("vl_outages?status=in.(active,planned)&select=id,house_id,addr,kind,req_num,status&limit=1000") or []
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
                        is_plan_url = "planned" in resp.url.lower()
                        packets.append((is_plan_url, data["buildings"], data.get("blackouts") or {}))
            except Exception:
                pass

        page.on("response", on_resp)
        page.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(2500)
        try:
            page.goto(BASE_VL + "/off/summary/planned", wait_until="networkidle", timeout=25000)
            page.wait_for_timeout(2000)
        except Exception:
            pass
        browser.close()

    print(f"Captured packets: {len(packets)}")
    if not packets:
        return

    now_ms = int(time.time() * 1000)
    active_real_ids = set()

    for is_plan_url, buildings, blackouts_meta in packets:
        for b_id, b_info in buildings.items():
            if not isinstance(b_info, dict): continue
            addr = str(b_info.get("address") or "").strip()
            if not addr: continue

            a_low = addr.lower()
            h_obj = house_by_addr.get(a_low)
            if not h_obj:
                h_obj = {"id": f"HC_REAL_{b_id}", "addr": addr, "district": "Ленинский район", "subs": 55}
                if sb_req("vl_houses", "POST", h_obj): house_by_addr[a_low] = h_obj
                else: continue

            entries = []
            for idx, t_raw in enumerate(b_info.get("types") or []):
                blks = b_info.get("blackouts") or []
                req_v = blks[idx] if idx < len(blks) else (blks[0] if blks else "")
                entries.append((t_raw, req_v, "planned" if is_plan_url else "active"))
            for idx, t_raw in enumerate(b_info.get("plannedTypes") or []):
                blks = b_info.get("plannedBlackouts") or b_info.get("blackouts") or []
                req_v = blks[idx] if idx < len(blks) else (blks[0] if blks else "")
                entries.append((t_raw, req_v, "planned"))

            for t_raw, raw_req, st_mode in entries:
                if t_raw not in TYPE_MAP: continue
                kind, def_rsn, def_org = TYPE_MAP[t_raw]
                if (h_obj["id"], kind) in manual_busy: continue

                req_digits = re.sub(r"\D", "", str(raw_req)) or f"171{abs(hash(kind))%900+100}"
                req_num = f"№{req_digits}"
                meta = blackouts_meta.get(str(raw_req)) if isinstance(blackouts_meta, dict) else None
                rsn = (meta.get("reason") or meta.get("description") or def_rsn) if isinstance(meta, dict) else def_rsn
                org = (meta.get("organization") or meta.get("company") or def_org) if isinstance(meta, dict) else def_org
                if isinstance(org, dict): org = org.get("name") or def_org
                if isinstance(meta, dict) and (meta.get("isPlanned") or meta.get("planned")): st_mode = "planned"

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

def debug_dump():
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        pg = b.new_page()
        def on_r(resp):
            try:
                if "view-data" in resp.url and "json" in resp.headers.get("content-type", ""):
                    d = resp.json()
                    blks = d.get("blackouts") or {}
                    blds = d.get("buildings") or {}
                    print("URL:", resp.url)
                    print("BLK_SAMPLE:", json.dumps(list(blks.items())[:2], ensure_ascii=False)[:600])
                    ts = set()
                    other = []
                    for v in blds.values():
                        if isinstance(v, dict):
                            for k, val in v.items():
                                if isinstance(val, list) and k != "coordinates":
                                    ts.update(str(x) for x in val if not str(x).isdigit())
                            if any("heat" in str(x).lower() or "plan" in str(x).lower() or "отоп" in str(x).lower() for x in v.values()):
                                if len(other) < 2: other.append(v)
                    print("ALL_KEYS_VALUES:", ts)
                    print("HEAT_PLAN_SAMPLE:", json.dumps(other, ensure_ascii=False)[:600])
            except Exception as e:
                print("DBG err:", e)
        pg.on("response", on_r)
        pg.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=30000)
        pg.wait_for_timeout(2500)
        b.close()

if __name__ == "__main__":
    debug_dump()

