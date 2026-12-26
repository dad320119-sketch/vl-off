import os
import re
import json
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone, timedelta

FB_URL = "https://" + "playing-57d23-default-rtdb" + ".asia-southeast1.firebasedatabase.app"
VL_TZ = timezone(timedelta(hours=10))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://" + "www.vl.ru" + "/off/"
}

TYPE_MAP = {
    "water": ("cold", "Аварийно-ремонтные работы на сетях холодного водоснабжения"),
    "cold_water": ("cold", "Аварийно-ремонтные работы на сетях холодного водоснабжения"),
    "hot_water": ("hot", "Ремонтные работы на тепловых сетях и ГВС"),
    "heating": ("heat", "Ремонтные работы на магистральных тепловых сетях"),
    "electricity": ("elec", "Аварийно-восстановительные работы на электросетях"),
    "power": ("elec", "Аварийно-восстановительные работы на электросетях")
}

def fb_req(method, path, data=None, retries=4):
    clean_path = path.strip("/")
    url = f"{FB_URL}/{clean_path}.json" if clean_path else f"{FB_URL}/.json"
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except Exception as e:
            last_err = e
            print(f"[RETRY {attempt+1}/{retries}] {method} {clean_path}: {e}")
            time.sleep(2 + attempt * 2)
    raise last_err

def fb_get_list(table):
    res = fb_req("GET", table)
    if not res:
        return []
    if isinstance(res, dict):
        return [v for v in res.values() if isinstance(v, dict)]
    if isinstance(res, list):
        return [v for v in res if isinstance(v, dict)]
    return []

def clean_fb_key(raw_key):
    s = str(raw_key or "").strip()
    for ch in (".", "$", "#", "/", "[", "]"):
        s = s.replace(ch, "_")
    return s

def fb_upsert(table, rows, key_field="id"):
    if not rows:
        return
    patch_map = {}
    for r in rows:
        safe_k = clean_fb_key(r.get(key_field, ""))
        if safe_k:
            patch_map[safe_k] = r
    keys = list(patch_map.keys())
    for i in range(0, len(keys), 400):
        chunk = {k: patch_map[k] for k in keys[i:i+400]}
        fb_req("PATCH", table, chunk)

def fb_patch(table, row_id, data):
    safe_k = clean_fb_key(row_id)
    if safe_k:
        fb_req("PATCH", f"{table}/{safe_k}", data)

def parse_dt_vl(val, is_end=False):
    if not val:
        return None
    s = str(val).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", s):
        if "+" not in s and "Z" not in s:
            return s + "+10:00"
        return s
    now = datetime.now(VL_TZ)
    months = {
        "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
        "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12
    }
    m = re.search(r"(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?(?:[,\s]+(\d{1,2}):(\d{2}))?", s.lower())
    if m:
        day = int(m.group(1))
        mon = months.get(m.group(2))
        if mon:
            year = int(m.group(3)) if m.group(3) else now.year
            if not m.group(3) and mon < now.month - 6:
                year += 1
            hh = int(m.group(4)) if m.group(4) else (20 if is_end else 9)
            mm = int(m.group(5)) if m.group(5) else 0
            try:
                return datetime(year, mon, day, hh, mm, tzinfo=VL_TZ).isoformat()
            except Exception:
                pass
    m2 = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:[,\s]+(\d{1,2}):(\d{2}))?", s)
    if m2:
        day, mon, year = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        hh = int(m2.group(4)) if m2.group(4) else (20 if is_end else 9)
        mm = int(m2.group(5)) if m2.group(5) else 0
        try:
            return datetime(year, mon, day, hh, mm, tzinfo=VL_TZ).isoformat()
        except Exception:
            pass
    return None

def extract_org_reason(meta, kind, default_reason):
    if not isinstance(meta, dict):
        return ("Аварийная служба Владивостока", default_reason)
    text_blob = json.dumps(meta, ensure_ascii=False)
    org = (
        meta.get("organization") or meta.get("company") or meta.get("contractor")
        or meta.get("executor") or meta.get("provider") or meta.get("owner") or ""
    )
    if not org:
        for cand in [
            "МУПВ «ВПЭС»", "КГУП «Приморский водоканал»", "АО «ДГК»",
            "КГУП «Примтеплоэнерго»", "АО «Оборонэнерго»", "ДРСК"
        ]:
            short = cand.split("«")[-1].replace("»", "")
            if short.lower() in text_blob.lower():
                org = cand
                break
    if not org:
        if kind in ("cold", "hot"):
            org = "КГУП «Приморский водоканал»"
        elif kind == "heat":
            org = "АО «ДГК»"
        else:
            org = "МУПВ «ВПЭС»"
    reason = (
        meta.get("reason") or meta.get("description") or meta.get("title")
        or meta.get("comment") or meta.get("cause") or meta.get("workType") or ""
    )
    reason = re.sub(r"<[^>]+>", " ", str(reason)).strip()
    reason = re.sub(r"\s+", " ", reason)
    if len(reason) < 6:
        reason = default_reason
    return (org[:120], reason[:260])
def fetch_vl_data():
    base = "https://" + "www.vl.ru" + "/off"
    req = urllib.request.Request(base + "/", headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        html = resp.read().decode("utf-8", errors="ignore")

    for pat in [
        r"window\.(\w+INITIAL_STATE\w+)\s*=\s*(\{.*?\});\s*</script>",
        r"id=\"\w+NEXT_DATA\w+\"[^>]*>(\{.*?\})</script>",
        r"window\.(\w+NUXT\w+)\s*=\s*(\{.*?\});\s*</script>"
    ]:
        m = re.search(pat, html, re.S)
        if m:
            raw_json = m.group(2) if m.lastindex == 2 else m.group(1)
            try:
                return json.loads(raw_json)
            except Exception:
                pass

    for script_body in re.findall(r"<script[^>]*>(.*?)</script>", html, re.S):
        if "blackouts" in script_body or "houses" in script_body:
            for cand in re.findall(r"(\{.*\})", script_body, re.S):
                try:
                    return json.loads(cand)
                except Exception:
                    pass

    print("Warning: JSON state not found in HTML, html len =", len(html))
    return {"api_houses": []}

def normalize_street(raw_street):
    s = str(raw_street or "").strip()
    if not s:
        return ""
    if not any(x in s.lower() for x in ["ул.", "пр-т", "пер.", "бул.", "наб.", "шоссе", "остров", "п.", "с."]):
        s = f"{s} ул."
    return s

def main():
    print("Fetching VL.ru off data...")
    state = fetch_vl_data()

    existing_houses = fb_get_list("vl_houses")
    existing_map = {h.get("addr"): h for h in existing_houses if h.get("addr")}
    print(f"Loaded {len(existing_map)} existing houses from Firebase")

    existing_outages = fb_get_list("vl_outages")
    manual_locks = set()
    for o in existing_outages:
        if o.get("status") == "active" and str(o.get("id", "")).startswith("O_MAN_"):
            manual_locks.add((o.get("addr"), o.get("kind")))

    houses_to_upsert = []
    active_outages = []
    seen_outage_ids = set()
    raw_houses = []
    blackouts_meta = {}

    if "api_houses" in state:
        val = state.get("api_houses")
        raw_houses = val if isinstance(val, list) else val.get("items", [])
    else:
        def walk(obj):
            if isinstance(obj, dict):
                if "houses" in obj and isinstance(obj.get("houses"), (list, dict)):
                    h_val = obj.get("houses")
                    vals = h_val.values() if isinstance(h_val, dict) else h_val
                    raw_houses.extend(vals)
                if "blackouts" in obj and isinstance(obj.get("blackouts"), dict):
                    blackouts_meta.update(obj.get("blackouts"))
                for v in obj.values():
                    walk(v)
            elif isinstance(obj, list):
                for item in obj:
                    walk(item)
        walk(state)

    now_iso = datetime.now(VL_TZ).isoformat()

    for item in raw_houses:
        if not isinstance(item, dict):
            continue
        street = normalize_street(item.get("street") or item.get("streetName") or item.get("street_title"))
        num = str(item.get("number") or item.get("house") or item.get("houseNumber") or "").strip()
        if not street or not num:
            continue

        addr = f"{street}, {num}"
        district = str(item.get("district") or item.get("districtName") or "Владивосток").strip()
        lat = item.get("lat") or item.get("latitude")
        lon = item.get("lon") or item.get("lng") or item.get("longitude")

        if addr in existing_map:
            h_obj = existing_map.get(addr).copy()
            if lat and lon:
                h_obj["lat"] = float(lat)
                h_obj["lon"] = float(lon)
            if district and district != "Владивосток":
                h_obj["district"] = district
        else:
            new_id = f"H_VL_{abs(hash(addr)) % 10000000}"
            h_obj = {
                "id": new_id,
                "addr": addr,
                "district": district,
                "lat": float(lat) if lat else 43.1155,
                "lon": float(lon) if lon else 131.8855,
                "uk": str(item.get("uk") or item.get("managementCompany") or "Управляющая компания г. Владивостока"),
                "uk_phone": str(item.get("ukPhone") or "8 (423) 222-23-33"),
                "year": str(item.get("year") or "1985"),
                "floors": str(item.get("floors") or "9")
            }
            existing_map[addr] = h_obj

        houses_to_upsert.append(h_obj)
        blks = item.get("blackouts") or item.get("outages") or []
        types = item.get("blackoutTypes") or item.get("types") or []
        first_blk = next(iter(blks), None) if isinstance(blks, list) else None

        if isinstance(first_blk, dict):
            for b in blks:
                t_raw = str(b.get("type") or b.get("resource") or "").lower()
                if t_raw not in TYPE_MAP:
                    continue
                kind, def_rsn = TYPE_MAP.get(t_raw)
                if (addr, kind) in manual_locks:
                    continue
                req_num = str(b.get("id") or b.get("number") or f"№{abs(hash(addr + kind)) % 9000 + 1000}")
                if not req_num.startswith("№"):
                    req_num = f"№{req_num}"
                st_mode = "planned" if b.get("isPlanned") or b.get("planned") else "active"
                oid = f"O_REAL_{st_mode}_{abs(hash(req_num + addr + kind)) % 10000000}"
                if oid in seen_outage_ids:
                    continue
                seen_outage_ids.add(oid)
                org, reason = extract_org_reason(b, kind, def_rsn)
                s_at = parse_dt_vl(b.get("start") or b.get("started_at") or b.get("dateStart"), False) or now_iso
                e_at = parse_dt_vl(b.get("end") or b.get("end_at") or b.get("dateEnd"), True) or (datetime.now(VL_TZ) + timedelta(hours=6)).isoformat()
                active_outages.append({
                    "id": oid, "house_id": h_obj.get("id"), "addr": addr,
                    "district": h_obj.get("district", district), "kind": kind,
                    "status": st_mode, "org": org, "reason": reason,
                    "req_num": req_num, "started_at": s_at, "end_at": e_at
                })
        elif types:
            for t_raw in types:
                t_low = str(t_raw or "").lower()
                if t_raw in TYPE_MAP:
                    kind, def_rsn = TYPE_MAP.get(t_raw)
                elif any(w in t_low for w in ["elec", "power", "свет", "электр"]):
                    kind, def_rsn = "elec", "Аварийно-восстановительные работы на электросетях"
                else:
                    continue
                if (addr, kind) in manual_locks:
                    continue
                matched_req, matched_meta = "", None
                for r_id in blks:
                    m = blackouts_meta.get(str(r_id)) if isinstance(blackouts_meta, dict) else None
                    if isinstance(m, dict) and m.get("type") == t_raw:
                        matched_req, matched_meta = str(r_id), m
                        break
                if not matched_req and first_blk is not None:
                    matched_req = str(first_blk)
                    matched_meta = blackouts_meta.get(matched_req) if isinstance(blackouts_meta, dict) else None
                req_digits = re.sub(r"\D", "", matched_req) or f"171{abs(hash(kind))%900+100}"
                req_num = f"№{req_digits}"
                st_mode = "planned" if (isinstance(matched_meta, dict) and matched_meta.get("isPlanned")) else "active"
                oid = f"O_REAL_{st_mode}_{req_digits}_{kind}_{h_obj.get('id')}"
                if oid in seen_outage_ids:
                    continue
                seen_outage_ids.add(oid)
                org, reason = extract_org_reason(matched_meta, kind, def_rsn)
                s_at = parse_dt_vl((matched_meta or {}).get("start") or (matched_meta or {}).get("dateStart"), False) or now_iso
                e_at = parse_dt_vl((matched_meta or {}).get("end") or (matched_meta or {}).get("dateEnd"), True) or (datetime.now(VL_TZ) + timedelta(hours=6)).isoformat()
                active_outages.append({
                    "id": oid, "house_id": h_obj.get("id"), "addr": addr,
                    "district": h_obj.get("district", district), "kind": kind,
                    "status": st_mode, "org": org, "reason": reason,
                    "req_num": req_num, "started_at": s_at, "end_at": e_at
                })

    if houses_to_upsert:
        uniq_houses = list({h.get("id"): h for h in houses_to_upsert}.values())
        print(f"Upserting {len(uniq_houses)} houses to Firebase...")
        fb_upsert("vl_houses", uniq_houses)

    for old in existing_outages:
        oid = str(old.get("id", ""))
        if oid.startswith("O_REAL_") and old.get("status") in ("active", "planned") and oid not in seen_outage_ids:
            fb_patch("vl_outages", oid, {"status": "closed", "end_at": now_iso})

    if active_outages:
        print(f"Upserting {len(active_outages)} active/planned outages to Firebase...")
        fb_upsert("vl_outages", active_outages)

    print("Sync complete!")

main()
def fetch_vl_data():
    from playwright.sync_api import sync_playwright
    base = "https://" + "www.vl.ru" + "/off/"
    captured = {"houses": [], "blackouts": {}}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=HEADERS["User-Agent"],
            viewport={"width": 1280, "height": 800},
            locale="ru-RU"
        )
        page = context.new_page()

        def on_response(resp):
            try:
                if "json" in (resp.headers.get("content-type") or "") and "/off" in resp.url:
                    data = resp.json()
                    if isinstance(data, list):
                        captured["houses"].extend(data)
                    elif isinstance(data, dict):
                        if isinstance(data.get("houses"), list):
                            captured["houses"].extend(data["houses"])
                        if isinstance(data.get("items"), list):
                            captured["houses"].extend(data["items"])
                        if isinstance(data.get("blackouts"), dict):
                            captured["blackouts"].update(data["blackouts"])
            except Exception:
                pass

        page.on("response", on_response)
        page.goto(base, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(3000)

        state = page.evaluate("""() => {
            return window.__INITIAL_STATE__ || window.__NEXT_DATA__ || window.__NUXT__ || null;
        }""")
        browser.close()

    if state and isinstance(state, dict):
        return state
    if captured["houses"]:
        return {"houses": captured["houses"], "blackouts": captured["blackouts"]}
    print("Warning: Playwright got empty state")
    return {"api_houses": []}

