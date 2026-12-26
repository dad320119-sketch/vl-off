import re, json, time, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

FB_URL = "https://" + "playing-57d23-default-rtdb" + ".asia-southeast1.firebasedatabase.app"
BASE_VL = "https://www." + "vl.ru"
VL_TZ = timezone(timedelta(hours=10))

def clean_fb_key(raw_key):
    s = str(raw_key or "").strip()
    for ch in (".", "$", "#", "/", "[", "]"):
        s = s.replace(ch, "_")
    return s

def fb_req(method, path, data=None, retries=4):
    clean_path = path.strip("/")
    url = f"{FB_URL}/{clean_path}.json" if clean_path else f"{FB_URL}/.json"
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                txt = resp.read().decode("utf-8")
                return json.loads(txt) if txt else None
        except Exception as e:
            print("FB err:", method, path, e)
            time.sleep(1.5 + attempt)
    return None

def fb_get_list(table):
    res = fb_req("GET", table)
    if not res:
        return []
    if isinstance(res, dict):
        return [v for v in res.values() if isinstance(v, dict)]
    if isinstance(res, list):
        return [v for v in res if isinstance(v, dict)]
    return []

def fb_upsert(table, rows):
    if not rows:
        return
    patch_map = {}
    for r in rows:
        k = clean_fb_key(r.get("id", ""))
        if k:
            patch_map[k] = r
    keys = list(patch_map.keys())
    for i in range(0, len(keys), 400):
        fb_req("PATCH", table, {k: patch_map[k] for k in keys[i:i+400]})

TYPE_MAP = {
    "cold":        ("cold", "Аварийно-восстановительные работы на сетях ХВС"),
    "cold_water":  ("cold", "Аварийно-восстановительные работы на сетях ХВС"),
    "hot":         ("hot",  "Ремонтные работы на теплотрассе ГВС"),
    "hot_water":   ("hot",  "Ремонтные работы на теплотрассе ГВС"),
    "elec":        ("elec", "Аварийное отключение электроснабжения"),
    "electricity": ("elec", "Аварийное отключение электроснабжения"),
    "heat":        ("heat", "Ремонтно-восстановительные работы на теплосетях")
}

def parse_vl_ts(txt):
    s = str(txt or "").strip()
    if not s:
        return 0
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})[,\s]+(\d{1,2}):(\d{2})", s)
    if m:
        dt = datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), int(m.group(4)), int(m.group(5)), tzinfo=VL_TZ)
        return int(dt.timestamp() * 1000)
    months = {"янв":1,"фев":2,"мар":3,"апр":4,"мая":5,"май":5,"июн":6,"июл":7,"авг":8,"сен":9,"окт":10,"ноя":11,"дек":12}
    m2 = re.search(r"(\d{1,2})\s+([а-яё]{3,})[.,\s]+(?:в\s+)?(\d{1,2}):(\d{2})", s.lower())
    if m2:
        day, mon_s, hh, mm = int(m2.group(1)), m2.group(2)[:3], int(m2.group(3)), int(m2.group(4))
        mon = months.get(mon_s, 0)
        if mon:
            now_vl = datetime.now(VL_TZ)
            dt = datetime(now_vl.year, mon, day, hh, mm, tzinfo=VL_TZ)
            return int(dt.timestamp() * 1000)
    return 0

def parse_time_range(line):
    s = str(line or "")
    parts = re.split(r"\s*[—–\-]\s*", s)
    st_ms = parse_vl_ts(parts[0]) if len(parts) >= 1 else 0
    en_ms = parse_vl_ts(parts[1]) if len(parts) >= 2 else 0
    return st_ms, en_ms

def build_my_orgs(cfg, past_out):
    orgs = {}
    for k in ("orgs", "ukList", "organizations", "companies", "customUks"):
        if isinstance(cfg.get(k), list):
            for item in cfg[k]:
                name = (item.get("name") if isinstance(item, dict) else str(item)).strip()
                clean = re.sub(r'[^а-яёa-z0-9]', '', name.lower())
                if len(clean) >= 3: orgs[clean] = name
    for r in past_out:
        if not str(r.get("id", "")).startswith("O_REAL_"):
            name = str(r.get("org") or "").strip()
            if name and name not in ("—", "-"):
                clean = re.sub(r'[^а-яёa-z0-9]', '', name.lower())
                if len(clean) >= 3: orgs[clean] = name
    return orgs

def resolve_org(raw_site, my_orgs):
    raw = str(raw_site or "").strip()
    if raw in ("", "-", "–", "нет", "не указана"):
        return "—"
    clean = re.sub(r'[^а-яёa-z0-9]', '', raw.lower())
    if clean in my_orgs:
        return my_orgs[clean]
    return raw[:140]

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
    cfg = fb_req("GET", "vl_cfg") or {}
    if not isinstance(cfg, dict):
        cfg = {}
    if cfg.get("realSyncOn") is False:
        return

    hs_all = fb_get_list("vl_houses")
    house_by_addr = {str(h["addr"]).strip().lower(): h for h in hs_all if h.get("addr")}

    all_out = fb_get_list("vl_outages")
    my_orgs = build_my_orgs(cfg, all_out)
    cur_out = [o for o in all_out if o.get("status") in ("active", "planned")]
    cur_by_id = {o["id"]: o for o in cur_out if o.get("id")}
    manual_busy = {(o.get("house_id"), o.get("kind")) for o in cur_out if not str(o.get("id", "")).startswith("O_REAL_")}

    buildings = {}
    blackouts_meta = {}
    summary_info = {}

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
        page.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=35000)
        page.wait_for_timeout(3500)
        active_b_cnt = sum(1 for v in buildings.values() if isinstance(v, dict) and v.get("types"))
        if cur_out and active_b_cnt < 5:
            print(f"VL.RU отдал неполный пакет ({active_b_cnt} против {len(cur_out)} в базе) — пропускаем, чтобы не удалять данные!")
            browser.close()
            return
        cur_sig = json.dumps(sorted([
            (k, sorted(v.get("types") or []), sorted(str(x) for x in (v.get("blackouts") or [])))
            for k, v in buildings.items() if isinstance(v, dict) and v.get("types")
        ]), ensure_ascii=False)
        if cur_sig == cfg.get("last_vl_sig"):
            print("VL.RU: изменений нет, пропускаем лишний парсинг и запись!")
            scrape_vl_house_complaints(page, buildings, house_by_addr, cfg)
            browser.close()
            return
        fb_req("PATCH", "vl_cfg", {"last_vl_sig": cur_sig})
        page.goto(BASE_VL + "/off/summary/blackouts", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(1500)
        lines = page.evaluate("() => (document.body.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean)")
        for i, line in enumerate(lines):
            m_req = re.search(r"№(\d{4,})", line)
            if m_req:
                rq = m_req.group(1)
                org_cand = lines[i + 1] if i + 1 < len(lines) else ""
                if re.search(r"\d+\s+адрес", org_cand): org_cand = ""
                time_line = ""
                for back in range(max(0, i - 4), i):
                    if re.search(r"\d{1,2}:\d{2}", lines[back]):
                        time_line = lines[back]
                        break
                st_ms, en_ms = parse_time_range(time_line)
                summary_info[rq] = {"org": org_cand, "st_ms": st_ms, "en_ms": en_ms}

     scrape_vl_house_complaints(page, buildings, house_by_addr, cfg)
     browser.close()


    if not buildings:
        print("VL.RU: buildings пуст")
        return

    now_ms = int(time.time() * 1000)
    active_real_ids = set()
    new_houses = []
    upsert_outages = []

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
            house_by_addr[a_low] = h_obj
            new_houses.append(h_obj)

        all_t = list(types)
        for r_id in blks:
            m_tmp = blackouts_meta.get(str(r_id)) if isinstance(blackouts_meta, dict) else None
            if isinstance(m_tmp, dict) and m_tmp.get("type") and m_tmp.get("type") not in all_t:
                all_t.append(m_tmp.get("type"))
        for t_raw in all_t:
            t_low = str(t_raw or "").lower()
            if t_raw in TYPE_MAP:
                kind, def_rsn = TYPE_MAP[t_raw]
            elif any(w in t_low for w in ("el", "power", "light", "свет", "электр")):
                kind, def_rsn = "elec", "Аварийное погашение на сети электроснабжения"
            else:
                continue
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
            st_mode = "planned" if (isinstance(matched_meta, dict) and matched_meta.get("isPlanned")) else "active"
            oid = f"O_REAL_{st_mode}_{req_digits}_{kind}_{h_obj['id']}"
            active_real_ids.add(oid)

            s_info = summary_info.get(req_digits) or {}
            site_rsn = (matched_meta.get("description") or def_rsn) if isinstance(matched_meta, dict) else def_rsn
            site_org = resolve_org(s_info.get("org", ""), my_orgs)
            site_st = s_info.get("st_ms") or now_ms
            site_en = s_info.get("en_ms") or 0

            ex = cur_by_id.get(oid)
            if ex:
                final_st = ex.get("started_at") if int(ex.get("started_at") or 0) > 0 else site_st
                final_en = ex.get("end_at") if int(ex.get("end_at") or 0) > 0 else site_en
                final_rsn = ex.get("reason") or str(site_rsn)[:200]
                ex_org = str(ex.get("org") or "—")
                final_org = site_org if ex_org in ("—", "-", "МУПВ «ВПЭС»", "МУПВ ВПЭС (электрические сети)", "МУПВ ВПЭС (тепловые сети)") else ex_org
            else:
                final_st, final_en, final_rsn, final_org = site_st, site_en, str(site_rsn)[:200], site_org

            upsert_outages.append({
                "id": oid, "house_id": h_obj["id"], "addr": h_obj["addr"], "district": h_obj["district"],
                "kind": kind, "reason": final_rsn, "org": final_org,
                "req_num": req_num, "status": st_mode, "started_at": final_st, "end_at": final_en, "is_mass": True
            })

    if new_houses:
        fb_upsert("vl_houses", new_houses)
    if upsert_outages:
        fb_upsert("vl_outages", upsert_outages)

    stale_ids = [o["id"] for o in cur_out if str(o.get("id", "")).startswith("O_REAL_") and o.get("id") not in active_real_ids]
    if stale_ids:
        patch_closed = {clean_fb_key(sid) + "/status": "closed" for sid in stale_ids}
        fb_req("PATCH", "vl_outages", patch_closed)

    print(f"Sync done in 1 batch: {len(upsert_outages)} active outages, {len(summary_info)} summary cards.")

def sync_real_complaints(buildings, house_by_addr, cfg):
    seen = cfg.get("vl_complaints_seen") if isinstance(cfg.get("vl_complaints_seen"), dict) else {}
    now_iso = datetime.now(VL_TZ).isoformat()
    new_reps = {}
    changed = False

    for b_id, b_info in buildings.items():
        if not isinstance(b_info, dict):
            continue
        addr = str(b_info.get("address") or "").strip()
        if not addr:
            continue
        h_obj = house_by_addr.get(addr.lower())
        hid = h_obj["id"] if h_obj else f"HC_REAL_{b_id}"
        cmps = b_info.get("complaints") or b_info.get("messages") or b_info.get("reports") or {}
        if not isinstance(cmps, dict):
            continue

        for t_raw, cnt_raw in cmps.items():
            try:
                cnt = int(cnt_raw or 0)
            except Exception:
                continue
            if cnt <= 0:
                continue
            kind_pair = TYPE_MAP.get(str(t_raw).lower())
            if not kind_pair:
                continue
            kind = "el" if kind_pair[0] == "elec" else kind_pair[0]
            s_key = clean_fb_key(f"{addr}_{kind}")
            prev = int(seen.get(s_key) or 0)
            if cnt > prev:
                diff = min(cnt - prev, 10)
                for i in range(diff):
                    rid = f"R_VL_{int(time.time()*1000)}_{s_key}_{i}"
                    new_reps[rid] = {
                        "id": rid, "house_id": hid, "addr": addr, "kind": kind,
                        "user_name": "@vl_resident", "text": "Сообщение об отключении с VL.ru",
                        "status": "new", "created_at": now_iso
                    }
                seen[s_key] = cnt
                changed = True
            elif cnt < prev:
                seen[s_key] = cnt
                changed = True

    if new_reps:
        fb_req("PATCH", "vl_reports", new_reps)
        print(f"Synced {len(new_reps)} real complaints from VL.ru")
    if changed:
        fb_req("PATCH", "vl_cfg", {"vl_complaints_seen": seen})
        def scrape_vl_house_complaints(page, buildings, house_by_addr, cfg):
    seen = cfg.get("vl_complaints_seen") if isinstance(cfg.get("vl_complaints_seen"), dict) else {}
    now_iso = datetime.now(VL_TZ).isoformat()
    new_reps = {}
    changed = False

    targets = []
    for b_id, b_info in list(buildings.items())[:25]:
        if isinstance(b_info, dict) and b_info.get("slug"):
            targets.append((b_id, b_info.get("address", ""), b_info["slug"]))
    if not targets:
        return

    sec_map = {"холодная вода": "cold", "горячая вода": "hot", "электричество": "el", "отопление": "heat"}
    for b_id, addr, slug in targets:
        try:
            page.goto(f"{BASE_VL}/off/{slug}", wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(800)
            txt = page.evaluate("() => document.body.innerText || ''")
            cur_kind = None
            for line in [x.strip() for x in txt.split("\n") if x.strip()]:
                low = line.lower()
                if low in sec_map:
                    cur_kind = sec_map[low]
                    continue
                if cur_kind and "по соседству" not in low:
                    m = re.search(r"(\d+)\s+сообщени[еяй],\s*что\s+нет", low)
                    if m:
                        cnt = int(m.group(1))
                        s_key = clean_fb_key(f"{addr}_{cur_kind}")
                        prev = int(seen.get(s_key) or 0)
                        if cnt > prev:
                            h_obj = house_by_addr.get(addr.lower())
                            hid = h_obj["id"] if h_obj else f"HC_REAL_{b_id}"
                            for i in range(min(cnt - prev, 10)):
                                rid = f"R_VL_{int(time.time()*1000)}_{s_key}_{i}"
                                new_reps[rid] = {
                                    "id": rid, "house_id": hid, "addr": addr, "kind": cur_kind,
                                    "user_name": "@vl_resident", "text": "Сообщение об отключении с VL.ru",
                                    "status": "new", "created_at": now_iso
                                }
                            seen[s_key] = cnt
                            changed = True
                        elif cnt < prev:
                            seen[s_key] = cnt
                            changed = True
        except Exception:
            pass

    if new_reps:
        fb_req("PATCH", "vl_reports", new_reps)
        print(f"Scraped {len(new_reps)} house complaints from VL.ru")
    if changed:
        fb_req("PATCH", "vl_cfg", {"vl_complaints_seen": seen})

if __name__ == "__main__":
    main()
