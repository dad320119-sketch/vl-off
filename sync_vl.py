import re, json, time, urllib.request, urllib.parse
from playwright.sync_api import sync_playwright

SB_URL = "https://" + "psqyckmqtzspzqoqpzmf" + ".supabase.co"
SB_KEY = "sb_publishable_xVz4crCzvH0vEXHH9YW_vg_5UTHQgjr"
BASE_VL = "https://www." + "vl.ru"

HEADERS_SB = {
    "apikey": SB_KEY,
    "Authorization": "Bearer " + SB_KEY,
    "Content-Type": "application/json",
    "Prefer": "resolution=merge-duplicates,return=representation"
}

def sb_req(path, method="GET", body=None):
    sep = "&" if "?" in path else "?"
    full_path = f"{path}{sep}on_conflict=id" if method == "POST" else path
    url = SB_URL + "/rest/v1/" + full_path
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
    "cold":        ("cold", "Аварийно-восстановительные работы на сетях ХВС"),
    "cold_water":  ("cold", "Аварийно-восстановительные работы на сетях ХВС"),
    "hot":         ("hot",  "Ремонтные работы на теплотрассе ГВС"),
    "hot_water":   ("hot",  "Ремонтные работы на теплотрассе ГВС"),
    "elec":        ("elec", "Аварийное отключение электроснабжения"),
    "electricity": ("elec", "Аварийное отключение электроснабжения"),
    "heat":        ("heat", "Ремонтно-восстановительные работы на теплосетях")
}

def detect_district(addr, coords, hs_all):
    a_low = str(addr or "").strip().lower()
    st_pref = " ".join(a_low.split(" ")[:-1]).strip()
    if st_pref:
        for h in hs_all:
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

def main():
    cfg_rows = sb_req("vl_houses?id=eq.CFG_MAIN") or []
    cfg = {}
    if cfg_rows and cfg_rows[0].get("district"):
        try: cfg = json.loads(cfg_rows[0]["district"])
        except Exception: cfg = {}
    if cfg.get("realSyncOn") is False:
        return

    hs_all = (sb_req("vl_houses?id=neq.CFG_MAIN&select=id,addr,district&limit=1000") or []) + \
             (sb_req("vl_houses?id=like.HC_*&select=id,addr,district&limit=1000") or []) + \
             (sb_req("vl_houses?id=like.HC_REAL_*&select=id,addr,district&limit=1000") or [])
    house_by_addr = {str(h["addr"]).strip().lower(): h for h in hs_all if h.get("addr")}

    cur_out = sb_req("vl_outages?status=in.(active,planned)&select=id,house_id,addr,kind,req_num,status,started_at,end_at&limit=1000") or []
    manual_busy = {(o["house_id"], o["kind"]) for o in cur_out if not str(o["id"]).startswith("O_REAL_")}

    buildings = {}
    blackouts_meta = {}
    org_by_req = {}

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
                    if isinstance(data, dict):
                        if isinstance(data.get("buildings"), dict): buildings.update(data["buildings"])
                        if isinstance(data.get("blackouts"), dict): blackouts_meta.update(data["blackouts"])
            except Exception:
                pass

        page.on("response", on_resp)
        page.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(2000)

        # Берём по 1 дому на каждую уникальную заявку и читаем её карточку /off/house/<b_id> для вытаскивания УК
        req_to_bid = {}
        for b_id, b_info in buildings.items():
            if not isinstance(b_info, dict): continue
            for r in (b_info.get("blackouts") or []):
                rs = re.sub(r"\D", "", str(r))
                if rs and rs not in req_to_bid:
                    req_to_bid[rs] = str(b_id)

        if req_to_bid:
            try:
                res_orgs = page.evaluate("""async (pairs) => {
                    const out = {};
                    for (const [reqId, bid] of pairs.slice(0, 30)) {
                        try {
                            const r = await fetch('/off/house/' + bid);
                            if (!r.ok) continue;
                            const html = await r.text();
                            const doc = new DOMParser().parseFromString(html, 'text/html');
                            const lines = (doc.body.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                            for (let i = 0; i < lines.length; i++) {
                                if (lines[i].includes('№' + reqId)) {
                                    for (let j = i + 1; j < Math.min(i + 5, lines.length); j++) {
                                        const cand = lines[j];
                                        if (/^(ООО|АО|МУП|КГУП|ТСЖ|ЖСК|ФГБУ|ПАО|ИП|Управляющая)/i.test(cand) && cand.length < 110) {
                                            out[reqId] = cand;
                                            break;
                                        }
                                    }
                                }
                            }
                        } catch(e) {}
                    }
                    return out;
                }""", list(req_to_bid.items()))
                if isinstance(res_orgs, dict):
                    org_by_req.update(res_orgs)
            except Exception as e:
                print("Org parse err:", e)

        browser.close()

    print(f"Buildings: {len(buildings)}, Orgs extracted: {len(org_by_req)} -> {org_by_req}")
    if not buildings:
        return

    now_ms = int(time.time() * 1000)
    active_real_ids = set()

    for b_id, b_info in buildings.items():
        if not isinstance(b_info, dict): continue
        addr = str(b_info.get("address") or "").strip()
        if not addr: continue
        types = b_info.get("types") or []
        if not types: continue
        blks = b_info.get("blackouts") or []

        a_low = addr.lower()
        right_d = detect_district(addr, b_info.get("coordinates"), hs_all)
        h_obj = house_by_addr.get(a_low)
        if not h_obj:
            h_obj = {"id": f"HC_REAL_{b_id}", "addr": addr, "district": right_d, "subs": 55}
            if sb_req("vl_houses", "POST", h_obj):
                house_by_addr[a_low] = h_obj
                hs_all.append(h_obj)
            else:
                continue
        elif str(h_obj.get("id", "")).startswith("HC_REAL_") and h_obj.get("district") != right_d:
            sb_req(f"vl_houses?id=eq.{urllib.parse.quote(h_obj['id'])}", "PATCH", {"district": right_d})
            h_obj["district"] = right_d

        for t_raw in types:
            if t_raw not in TYPE_MAP: continue
            kind, def_rsn = TYPE_MAP[t_raw]
            if (h_obj["id"], kind) in manual_busy: continue

            matched_req, matched_meta = "", None
            for r_id in blks:
                m = blackouts_meta.get(str(r_id)) if isinstance(blackouts_meta, dict) else None
                if isinstance(m, dict) and m.get("type") == t_raw:
                    matched_req, matched_meta = str(r_id), m
                    break
            if not matched_req and blks:
                matched_req = str(blks[0])
                matched_meta = blackouts_meta.get(matched_req) if isinstance(blackouts_meta, dict) else None

            req_digits = re.sub(r"\D", "", matched_req) or f"171{abs(hash(kind))%900+100}"
            req_num = f"№{req_digits}"
            rsn = (matched_meta.get("description") or def_rsn) if isinstance(matched_meta, dict) else def_rsn
            org = org_by_req.get(req_digits) or "—"
            st_mode = "planned" if (isinstance(matched_meta, dict) and matched_meta.get("isPlanned")) else "active"

            oid = f"O_REAL_{st_mode}_{req_digits}_{kind}_{h_obj['id']}"
            active_real_ids.add(oid)
            ex_row = next((o for o in cur_out if o["id"] == oid), None)
            st_ts = ex_row["started_at"] if (ex_row and ex_row.get("started_at")) else now_ms

            sb_req("vl_outages", "POST", {
                "id": oid, "house_id": h_obj["id"], "addr": h_obj["addr"], "district": h_obj["district"],
                "kind": kind, "reason": str(rsn)[:200], "org": str(org)[:140],
                "req_num": req_num, "status": st_mode, "started_at": st_ts, "end_at": 0, "is_mass": True
            })

    for o in cur_out:
        if str(o["id"]).startswith("O_REAL_") and o["id"] not in active_real_ids:
            sb_req(f"vl_outages?id=eq.{urllib.parse.quote(o['id'])}", "PATCH", {"status": "closed", "end_at": now_ms})

if __name__ == "__main__":
    main()
