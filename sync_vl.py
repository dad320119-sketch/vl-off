import re, json, time, random, urllib.request, urllib.parse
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
                if len(clean) >= 3:
                    orgs[clean] = name
    for r in past_out:
        if not str(r.get("id", "")).startswith("O_REAL_"):
            name = str(r.get("org") or "").strip()
            if name and name not in ("—", "-"):
                clean = re.sub(r'[^а-яёa-z0-9]', '', name.lower())
                if len(clean) >= 3:
                    orgs[clean] = name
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

def save_new_orgs_to_cfg(upsert_outages):
    cfg = fb_req("GET", "vl_cfg") or {}
    cur_uks = cfg.get("customUks") if isinstance(cfg.get("customUks"), list) else []
    base_set = {"МУПВ «ВПЭС»", "КГУП «Приморский водоканал»", "АО «ДГК»", "КГУП «Примтеплоэнерго»", "АО «Оборонэнерго»", "ДРСК", "—", "-"}
    known = set(cur_uks) | base_set
    added = False
    for o in upsert_outages:
        org = str(o.get("org") or "").strip()
        if org and org not in known:
            cur_uks.append(org)
            known.add(org)
            added = True
    if added:
        fb_req("PATCH", "vl_cfg", {"customUks": cur_uks})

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
        if not buildings:
            print("VL.RU отдал пустой пакет — пропускаем!")
            browser.close()
            return
        cur_sig = json.dumps(sorted([
            (k, sorted(v.get("types") or []), sorted(str(x) for x in (v.get("blackouts") or [])))
            for k, v in buildings.items() if isinstance(v, dict) and v.get("types")
        ]), ensure_ascii=False)
        if cur_sig != cfg.get("last_vl_sig"):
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

            now_ms = int(time.time() * 1000)
            active_real_ids = set()
            new_houses = []
            upsert_outages = []

            for b_id, b_info in buildings.items():
                if not isinstance(b_info, dict): continue
                addr = str(b_info.get("address") or "").strip()
                if not addr: continue
                types = b_info.get("types") or []
                blks = b_info.get("blackouts") or []
                if not types or not blks: continue

                a_low = addr.lower()
                right_d = detect_district(addr, b_info.get("coordinates"), hs_all)
                h_obj = house_by_addr.get(a_low)
                if not h_obj:
                    h_obj = {"id": f"HC_REAL_{b_id}", "addr": addr, "district": right_d, "subs": 55, "coords": b_info.get("coordinates")}
                    house_by_addr[a_low] = h_obj
                    new_houses.append(h_obj)
                elif b_info.get("coordinates") and not h_obj.get("coords"):
                    h_obj["coords"] = b_info.get("coordinates")
                    new_houses.append(h_obj)

                for t_raw in list(dict.fromkeys(types)):
                    if t_raw not in TYPE_MAP: continue
                    kind, def_rsn = TYPE_MAP[t_raw]
                    if (h_obj["id"], kind) in manual_busy: continue

                    matched_req, matched_meta = "", None
                    for r_id in blks:
                        m = blackouts_meta.get(str(r_id)) if isinstance(blackouts_meta, dict) else None
                        if isinstance(m, dict) and TYPE_MAP.get(m.get("type"), ("", ""))[0] == kind:
                            matched_req, matched_meta = str(r_id), m
                            break
                    if not matched_req:
                        continue

                    req_digits = re.sub(r"\D", "", matched_req)
                    if not req_digits: continue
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
            req_ids = sorted({re.sub(r"\D", "", str(r.get("req_num") or "")) for r in upsert_outages if r.get("req_num")})
            req_details = {}
            for rq in req_ids[:15]:
                try:
                    page.goto(f"{BASE_VL}/off/blackout/{rq}", wait_until="domcontentloaded", timeout=15000)
                    page.wait_for_timeout(700)
                    lns = page.evaluate("() => (document.body.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean)")
                    src_val, uk_val = "", ""
                    for idx, ln in enumerate(lns):
                        if ln.lower() == "источник данных" and idx + 1 < len(lns):
                            src_val = lns[idx + 1]
                        if "требуется обращение" in ln.lower() and idx + 1 < len(lns):
                            uk_val = lns[idx + 1]
                    req_details[rq] = {"source": src_val, "uk": uk_val}
                except Exception:
                    pass

            extra_orgs = []
            for r in upsert_outages:
                rq = re.sub(r"\D", "", str(r.get("req_num") or ""))
                det = req_details.get(rq) or {}
                if det.get("uk"):
                    r["org"] = det["uk"]
                    extra_orgs.append({"org": det["uk"]})
                if det.get("source"):
                    r["source"] = det["source"]
                    extra_orgs.append({"org": det["source"]})

            if new_houses:
                fb_upsert("vl_houses", new_houses)
            if upsert_outages:
                fb_upsert("vl_outages", upsert_outages)
                save_new_orgs_to_cfg(upsert_outages + extra_orgs)

            stale_ids = [o["id"] for o in cur_out if str(o.get("id", "")).startswith("O_REAL_") and o.get("id") not in active_real_ids]
            if stale_ids:
                patch_closed = {clean_fb_key(sid) + "/status": "closed" for sid in stale_ids}
                fb_req("PATCH", "vl_outages", patch_closed)

            print(f"Sync done: {len(upsert_outages)} outages, {len(summary_info)} summary cards.")
        else:
            print("VL.RU: изменений по отключениям нет.")
        browser.close()

def sync_house_passports(total_limit=25):
    hs_all = fb_get_list("vl_houses")
    act_addrs = {str(o.get("addr") or "").strip().lower() for o in fb_get_list("vl_outages") if o.get("status") in ("active", "planned")}
    need_sync = [h for h in hs_all if not h.get("has_cold")]
    if not need_sync:
        return

    with_out = [h for h in need_sync if str(h.get("addr") or "").strip().lower() in act_addrs]
    without_out = [h for h in need_sync if str(h.get("addr") or "").strip().lower() not in act_addrs]
    random.shuffle(with_out)
    random.shuffle(without_out)

    picked = with_out[:random.randint(5, 10)]
    picked.extend(without_out[:max(0, total_limit - len(picked))])
    if not picked:
        return

    updated = []
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True)
        pg = br.new_page()
        for h in picked:
            try:
                hid = str(h.get("id") or "")
                m = re.search(r"HC_REAL_(\d+)", hid)
                b_id = m.group(1) if m else ""
                if not b_id:
                    q = urllib.parse.quote(str(h.get("addr") or ""))
                    res_json = pg.evaluate(f"async () => {{ const r = await fetch('{BASE_VL}/off/search-buildings?query={q}'); return r.ok ? await r.json() : null; }}")
                    if isinstance(res_json, list) and res_json:
                        b_id = str(res_json[0].get("id") or "")
                    elif isinstance(res_json, dict) and res_json.get("buildings"):
                        first_b = next(iter(res_json["buildings"].values()), {})
                        b_id = str(first_b.get("id") or "")
                if not b_id:
                    continue

                pg.goto(f"{BASE_VL}/off/b/info/{b_id}", wait_until="domcontentloaded", timeout=15000)
                pg.wait_for_timeout(800)
                txt = pg.evaluate("() => document.body.innerText || ''")
                patch = {"info_loaded": True}

                m_zip = re.search(r"Почтовый индекс\s+(\d{6})", txt)
                if m_zip and not h.get("zip"): patch["zip"] = m_zip.group(1)
                m_yr = re.search(r"Ввод в эксплуатацию\s+(\d{4})", txt)
                if m_yr and not h.get("year"): patch["year"] = m_yr.group(1)
                m_mat = re.search(r"Материал стен\s+([^\n]+)", txt)
                if m_mat and not h.get("material"): patch["material"] = m_mat.group(1).strip()
                m_fl = re.search(r"Количество этажей\s+(\d+)", txt)
                if m_fl and not h.get("floors"): patch["floors"] = m_fl.group(1)
                m_ent = re.search(r"Количество подъездов\s+(\d+)", txt)
                if m_ent and not h.get("entrances"): patch["entrances"] = m_ent.group(1)
                m_area = re.search(r"Общая площадь МКД[^\n]*?([\d.,]+)", txt)
                if m_area: patch["area"] = m_area.group(1).strip()
                m_uk = re.search(r"Управляющая компания\s+([^\n]+)", txt)
                if m_uk and (not h.get("uk") or h.get("uk") in ("—", "УК г. Владивостока")):
                    patch["uk"] = m_uk.group(1).strip()
                m_heat = re.search(r"Центральное отопление\s+(подключено|не подключено)", txt, re.I)
                if m_heat: patch["has_heat"] = m_heat.group(1).lower()
                m_hot = re.search(r"Горячее водоснабжение\s+(подключено|не подключено)", txt, re.I)
                if m_hot: patch["has_hot"] = m_hot.group(1).lower()
                m_cold = re.search(r"Холодное водоснабжение\s+(подключено|не подключено)", txt, re.I)
                if m_cold: patch["has_cold"] = m_cold.group(1).lower()

                h.update(patch)
                updated.append(h)
            except Exception:
                pass
        br.close()

    if updated:
        fb_upsert("vl_houses", updated)
        print(f"Passports synced: {len(updated)} houses.")

def sync_house_passports(total_limit=25):
    hs_all = fb_get_list("vl_houses")
    uks_all = fb_get_list("vl_uks")
    uk_by_id = {str(u.get("id") or ""): u for u in uks_all if u.get("id")}
    act_addrs = {str(o.get("addr") or "").strip().lower() for o in fb_get_list("vl_outages") if o.get("status") in ("active", "planned")}
    need_sync = [h for h in hs_all if not h.get("has_cold") or not h.get("rooms_area")]
    if not need_sync:
        return

    with_out = [h for h in need_sync if str(h.get("addr") or "").strip().lower() in act_addrs]
    without_out = [h for h in need_sync if str(h.get("addr") or "").strip().lower() not in act_addrs]
    random.shuffle(with_out)
    random.shuffle(without_out)

    picked = with_out[:random.randint(5, 10)]
    picked.extend(without_out[:max(0, total_limit - len(picked))])
    if not picked:
        return

    updated_hs = []
    updated_uks = []
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True)
        pg = br.new_page()
        for h in picked:
            try:
                hid = str(h.get("id") or "")
                m = re.search(r"HC_REAL_(\d+)", hid)
                b_id = m.group(1) if m else ""
                if not b_id:
                    q = urllib.parse.quote(str(h.get("addr") or ""))
                    res_json = pg.evaluate(f"async () => {{ const r = await fetch('{BASE_VL}/off/search-buildings?query={q}'); return r.ok ? await r.json() : null; }}")
                    if isinstance(res_json, list) and res_json:
                        b_id = str(res_json[0].get("id") or "")
                    elif isinstance(res_json, dict) and res_json.get("buildings"):
                        first_b = next(iter(res_json["buildings"].values()), {})
                        b_id = str(first_b.get("id") or "")
                if not b_id:
                    continue

                pg.goto(f"{BASE_VL}/off/b/info/{b_id}", wait_until="domcontentloaded", timeout=15000)
                pg.wait_for_timeout(800)
                txt = pg.evaluate("() => document.body.innerText || ''")
                uk_href = pg.evaluate("() => { const a = document.querySelector('a[href*=\"/off/management/\"]'); return a ? a.getAttribute('href') : ''; }")
                patch = {"info_loaded": True}

                m_zip = re.search(r"Почтовый индекс\s+(\d{6})", txt)
                if m_zip and not h.get("zip"): patch["zip"] = m_zip.group(1)
                m_yr = re.search(r"Ввод в эксплуатацию\s+(\d{4})", txt)
                if m_yr and not h.get("year"): patch["year"] = m_yr.group(1)
                m_mat = re.search(r"Материал стен\s+([^\n]+)", txt)
                if m_mat and not h.get("material"): patch["material"] = m_mat.group(1).strip()
                m_fl = re.search(r"Количество этажей\s+(\d+)", txt)
                if m_fl and not h.get("floors"): patch["floors"] = m_fl.group(1)
                m_ent = re.search(r"Количество подъездов\s+(\d+)", txt)
                if m_ent and not h.get("entrances"): patch["entrances"] = m_ent.group(1)
                m_area = re.search(r"Общая площадь МКД[^\n]*?([\d.,]+)", txt)
                if m_area: patch["area"] = m_area.group(1).strip()
                m_rarea = re.search(r"Площадь помещений МКД[^\n]*?([\d.,]+)", txt)
                if m_rarea: patch["rooms_area"] = m_rarea.group(1).strip()
                m_uk = re.search(r"Управляющая компания\s+([^\n]+)", txt)
                if m_uk and (not h.get("uk") or h.get("uk") in ("—", "УК г. Владивостока")):
                    patch["uk"] = m_uk.group(1).strip()
                m_heat = re.search(r"Центральное отопление\s+(подключено|не подключено)", txt, re.I)
                if m_heat: patch["has_heat"] = m_heat.group(1).lower()
                m_hot = re.search(r"Горячее водоснабжение\s+(подключено|не подключено)", txt, re.I)
                if m_hot: patch["has_hot"] = m_hot.group(1).lower()
                m_cold = re.search(r"Холодное водоснабжение\s+(подключено|не подключено)", txt, re.I)
                if m_cold: patch["has_cold"] = m_cold.group(1).lower()

                m_ukid = re.search(r"/off/management/([^/?#]+)", uk_href or "")
                uk_id = f"UK_{m_ukid.group(1)}" if m_ukid else ""
                if uk_id:
                    patch["uk_id"] = uk_id

                h.update(patch)
                updated_hs.append(h)

                if uk_id and uk_id not in uk_by_id:
                    pg.goto(f"{BASE_VL}{uk_href}", wait_until="domcontentloaded", timeout=15000)
                    pg.wait_for_timeout(800)
                    utxt = pg.evaluate("() => document.body.innerText || ''")
                    uk_name = h.get("uk") or "Управляющая организация"
                    m_dir = re.search(r"руководитель\s+([^\n]+)", utxt, re.I)
                    m_adr = re.search(r"адрес\s+([^\n]+)", utxt, re.I)
                    m_wrk = re.search(r"время работы\s+([\s\S]*?)(?=\n(?:контакты|e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                    m_cnt = re.search(r"контакты\s+([\s\S]*?)(?=\n(?:e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                    uk_obj = {
                        "id": uk_id,
                        "name": uk_name,
                        "director": m_dir.group(1).strip() if m_dir else "—",
                        "address": m_adr.group(1).strip() if m_adr else "—",
                        "hours": re.sub(r"\n+", "\n", m_wrk.group(1)).strip() if m_wrk else "—",
                        "contacts": re.sub(r"\n+", "\n", m_cnt.group(1)).strip() if m_cnt else (h.get("uk_phone") or "—")
                    }
                    uk_by_id[uk_id] = uk_obj
                    updated_uks.append(uk_obj)
            except Exception:
                pass
        br.close()

    if updated_hs:
        fb_upsert("vl_houses", updated_hs)
    if updated_uks:
        fb_upsert("vl_uks", updated_uks)
    print(f"Passports synced: {len(updated_hs)} houses, {len(updated_uks)} UKs.")

def sync_house_passports(total_limit=25):
    hs_all = fb_get_list("vl_houses")
    uks_all = fb_get_list("vl_uks")
    uk_by_id = {str(u.get("id") or ""): u for u in uks_all if u.get("id")}
    act_addrs = {str(o.get("addr") or "").strip().lower() for o in fb_get_list("vl_outages") if o.get("status") in ("active", "planned")}
    need_sync = [h for h in hs_all if not h.get("has_cold") or not h.get("uk_id")]
    if not need_sync:
        return

    with_out = [h for h in need_sync if str(h.get("addr") or "").strip().lower() in act_addrs]
    without_out = [h for h in need_sync if str(h.get("addr") or "").strip().lower() not in act_addrs]
    random.shuffle(with_out)
    random.shuffle(without_out)

    picked = with_out[:random.randint(5, 10)]
    picked.extend(without_out[:max(0, total_limit - len(picked))])
    if not picked:
        return

    updated_hs = []
    updated_uks = []
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True)
        pg = br.new_page()
        for h in picked:
            try:
                hid = str(h.get("id") or "")
                m = re.search(r"HC_REAL_(\d+)", hid)
                b_id = m.group(1) if m else ""
                if not b_id:
                    q = urllib.parse.quote(str(h.get("addr") or ""))
                    res_json = pg.evaluate(f"async () => {{ const r = await fetch('{BASE_VL}/off/search-buildings?query={q}'); return r.ok ? await r.json() : null; }}")
                    if isinstance(res_json, list) and res_json:
                        b_id = str(res_json[0].get("id") or "")
                    elif isinstance(res_json, dict) and res_json.get("buildings"):
                        first_b = next(iter(res_json["buildings"].values()), {})
                        b_id = str(first_b.get("id") or "")
                if not b_id:
                    continue

                pg.goto(f"{BASE_VL}/off/b/info/{b_id}", wait_until="domcontentloaded", timeout=15000)
                pg.wait_for_timeout(800)
                txt = pg.evaluate("() => document.body.innerText || ''")
                uk_href = pg.evaluate("() => { const a = document.querySelector('a[href*=\"management-company/\"]'); return a ? a.getAttribute('href') : ''; }")
                patch = {"info_loaded": True}

                m_zip = re.search(r"Почтовый индекс\s+(\d{6})", txt)
                if m_zip and not h.get("zip"): patch["zip"] = m_zip.group(1)
                m_yr = re.search(r"Ввод в эксплуатацию\s+(\d{4})", txt)
                if m_yr and not h.get("year"): patch["year"] = m_yr.group(1)
                m_mat = re.search(r"Материал стен\s+([^\n]+)", txt)
                if m_mat and not h.get("material"): patch["material"] = m_mat.group(1).strip()
                m_fl = re.search(r"Количество этажей\s+(\d+)", txt)
                if m_fl and not h.get("floors"): patch["floors"] = m_fl.group(1)
                m_ent = re.search(r"Количество подъездов\s+(\d+)", txt)
                if m_ent and not h.get("entrances"): patch["entrances"] = m_ent.group(1)
                m_area = re.search(r"Общая площадь МКД[^\n]*?([\d.,]+)", txt)
                if m_area: patch["area"] = m_area.group(1).strip()
                m_rarea = re.search(r"Площадь помещений МКД[^\n]*?([\d.,]+)", txt)
                if m_rarea: patch["rooms_area"] = m_rarea.group(1).strip()
                m_uk = re.search(r"Управляющая компания\s+([^\n]+)", txt)
                if m_uk and (not h.get("uk") or h.get("uk") in ("—", "УК г. Владивостока")):
                    patch["uk"] = m_uk.group(1).strip()
                m_heat = re.search(r"Центральное отопление\s+(подключено|не подключено)", txt, re.I)
                if m_heat: patch["has_heat"] = m_heat.group(1).lower()
                m_hot = re.search(r"Горячее водоснабжение\s+(подключено|не подключено)", txt, re.I)
                if m_hot: patch["has_hot"] = m_hot.group(1).lower()
                m_cold = re.search(r"Холодное водоснабжение\s+(подключено|не подключено)", txt, re.I)
                if m_cold: patch["has_cold"] = m_cold.group(1).lower()

                m_ukid = re.search(r"management-company/(\d+)", uk_href or "")
                uk_id = f"UK_{m_ukid.group(1)}" if m_ukid else ""
                if uk_id:
                    patch["uk_id"] = uk_id

                h.update(patch)
                updated_hs.append(h)

                if uk_id and uk_id not in uk_by_id:
                    full_uk_url = uk_href if uk_href.startswith("http") else (BASE_VL + (uk_href if uk_href.startswith("/") else "/off/" + uk_href))
                    pg.goto(full_uk_url, wait_until="domcontentloaded", timeout=15000)
                    pg.wait_for_timeout(800)
                    utxt = pg.evaluate("() => document.body.innerText || ''")
                    uk_name = h.get("uk") or "Управляющая организация"
                    m_dir = re.search(r"руководитель\s+([^\n]+)", utxt, re.I)
                    m_adr = re.search(r"адрес\s+([^\n]+)", utxt, re.I)
                    m_wrk = re.search(r"время работы\s+([\s\S]*?)(?=\n(?:контакты|e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                    m_cnt = re.search(r"контакты\s+([\s\S]*?)(?=\n(?:e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                    uk_obj = {
                        "id": uk_id,
                        "name": uk_name,
                        "director": m_dir.group(1).strip() if m_dir else "—",
                        "address": m_adr.group(1).strip() if m_adr else "—",
                        "hours": re.sub(r"\n+", "\n", m_wrk.group(1)).strip() if m_wrk else "—",
                        "contacts": re.sub(r"\n+", "\n", m_cnt.group(1)).strip() if m_cnt else (h.get("uk_phone") or "—")
                    }
                    uk_by_id[uk_id] = uk_obj
                    updated_uks.append(uk_obj)
            except Exception:
                pass
        br.close()

    if updated_hs:
        fb_upsert("vl_houses", updated_hs)
    if updated_uks:
        fb_upsert("vl_uks", updated_uks)
    print(f"Passports synced: {len(updated_hs)} houses, {len(updated_uks)} UKs.")

def sync_house_passports(total_limit=25):
    hs_all = fb_get_list("vl_houses")
    uks_all = fb_get_list("vl_uks")
    uk_by_id = {str(u.get("id") or ""): u for u in uks_all if u.get("id")}
    act_addrs = {str(o.get("addr") or "").strip().lower() for o in fb_get_list("vl_outages") if o.get("status") in ("active", "planned")}
    need_sync = [h for h in hs_all if not h.get("info_loaded")]
    if not need_sync:
        return

    with_out = [h for h in need_sync if str(h.get("addr") or "").strip().lower() in act_addrs]
    without_out = [h for h in need_sync if str(h.get("addr") or "").strip().lower() not in act_addrs]
    random.shuffle(with_out)
    random.shuffle(without_out)

    picked = with_out[:random.randint(5, 10)]
    picked.extend(without_out[:max(0, total_limit - len(picked))])
    if not picked:
        return

    updated_hs = []
    updated_uks = []
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True)
        pg = br.new_page()
        for h in picked:
            try:
                hid = str(h.get("id") or "")
                m = re.search(r"HC_REAL_(\d+)", hid)
                b_id = m.group(1) if m else ""
                if not b_id:
                    q = urllib.parse.quote(str(h.get("addr") or ""))
                    res_json = pg.evaluate(f"async () => {{ const r = await fetch('{BASE_VL}/off/search-buildings?query={q}'); return r.ok ? await r.json() : null; }}")
                    if isinstance(res_json, list) and res_json:
                        b_id = str(res_json[0].get("id") or "")
                    elif isinstance(res_json, dict) and res_json.get("buildings"):
                        first_b = next(iter(res_json["buildings"].values()), {})
                        b_id = str(first_b.get("id") or "")

                patch = {"info_loaded": True}
                if b_id:
                    pg.goto(f"{BASE_VL}/off/b/info/{b_id}", wait_until="domcontentloaded", timeout=15000)
                    pg.wait_for_timeout(800)
                    txt = pg.evaluate("() => document.body.innerText || ''")
                    uk_href = pg.evaluate("() => { const a = document.querySelector('a[href*=\"management-company/\"]'); return a ? a.getAttribute('href') : ''; }")

                    m_zip = re.search(r"Почтовый индекс\s+(\d{6})", txt)
                    if m_zip and not h.get("zip"): patch["zip"] = m_zip.group(1)
                    m_yr = re.search(r"Ввод в эксплуатацию\s+(\d{4})", txt)
                    if m_yr and not h.get("year"): patch["year"] = m_yr.group(1)
                    m_mat = re.search(r"Материал стен\s+([^\n]+)", txt)
                    if m_mat and not h.get("material"): patch["material"] = m_mat.group(1).strip()
                    m_fl = re.search(r"Количество этажей\s+(\d+)", txt)
                    if m_fl and not h.get("floors"): patch["floors"] = m_fl.group(1)
                    m_ent = re.search(r"Количество подъездов\s+(\d+)", txt)
                    if m_ent and not h.get("entrances"): patch["entrances"] = m_ent.group(1)
                    m_area = re.search(r"Общая площадь МКД[^\n]*?([\d.,]+)", txt)
                    if m_area: patch["area"] = m_area.group(1).strip()
                    m_rarea = re.search(r"Площадь помещений МКД[^\n]*?([\d.,]+)", txt)
                    if m_rarea: patch["rooms_area"] = m_rarea.group(1).strip()
                    m_uk = re.search(r"Управляющая компания\s+([^\n]+)", txt)
                    if m_uk and (not h.get("uk") or h.get("uk") in ("—", "УК г. Владивостока")):
                        patch["uk"] = m_uk.group(1).strip()
                    m_heat = re.search(r"Центральное отопление\s+(подключено|не подключено)", txt, re.I)
                    if m_heat: patch["has_heat"] = m_heat.group(1).lower()
                    m_hot = re.search(r"Горячее водоснабжение\s+(подключено|не подключено)", txt, re.I)
                    if m_hot: patch["has_hot"] = m_hot.group(1).lower()
                    m_cold = re.search(r"Холодное водоснабжение\s+(подключено|не подключено)", txt, re.I)
                    if m_cold: patch["has_cold"] = m_cold.group(1).lower()

                    m_ukid = re.search(r"management-company/(\d+)", uk_href or "")
                    uk_id = f"UK_{m_ukid.group(1)}" if m_ukid else ""
                    if uk_id:
                        patch["uk_id"] = uk_id

                    if uk_id and uk_id not in uk_by_id:
                        full_uk_url = uk_href if uk_href.startswith("http") else (BASE_VL + (uk_href if uk_href.startswith("/") else "/off/" + uk_href))
                        pg.goto(full_uk_url, wait_until="domcontentloaded", timeout=15000)
                        pg.wait_for_timeout(800)
                        utxt = pg.evaluate("() => document.body.innerText || ''")
                        uk_name = patch.get("uk") or h.get("uk") or "Управляющая организация"
                        m_dir = re.search(r"руководитель\s+([^\n]+)", utxt, re.I)
                        m_adr = re.search(r"адрес\s+([^\n]+)", utxt, re.I)
                        m_wrk = re.search(r"время работы\s+([\s\S]*?)(?=\n(?:контакты|e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                        m_cnt = re.search(r"контакты\s+([\s\S]*?)(?=\n(?:e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                        uk_obj = {
                            "id": uk_id,
                            "name": uk_name,
                            "director": m_dir.group(1).strip() if m_dir else "—",
                            "address": m_adr.group(1).strip() if m_adr else "—",
                            "hours": re.sub(r"\n+", "\n", m_wrk.group(1)).strip() if m_wrk else "—",
                            "contacts": re.sub(r"\n+", "\n", m_cnt.group(1)).strip() if m_cnt else (h.get("uk_phone") or "—")
                        }
                        uk_by_id[uk_id] = uk_obj
                        updated_uks.append(uk_obj)

                h.update(patch)
                updated_hs.append(h)
            except Exception:
                pass
        br.close()

    if updated_hs:
        fb_upsert("vl_houses", updated_hs)
    if updated_uks:
        fb_upsert("vl_uks", updated_uks)
    print(f"Passports synced: {len(updated_hs)} houses, {len(updated_uks)} UKs.")

def sync_house_passports(total_limit=25):
    hs_all = fb_get_list("vl_houses")
    uks_all = fb_get_list("vl_uks")
    uk_by_id = {str(u.get("id") or ""): u for u in uks_all if u.get("id")}
    act_addrs = {str(o.get("addr") or "").strip().lower() for o in fb_get_list("vl_outages") if o.get("status") in ("active", "planned")}
    if not hs_all:
        return

    now_ts = int(time.time())
    never_loaded = [h for h in hs_all if not h.get("info_loaded")]
    already_loaded = [h for h in hs_all if h.get("info_loaded")]

    never_with_out = [h for h in never_loaded if str(h.get("addr") or "").strip().lower() in act_addrs]
    never_no_out = [h for h in never_loaded if str(h.get("addr") or "").strip().lower() not in act_addrs]
    random.shuffle(never_with_out)
    random.shuffle(never_no_out)

    already_loaded.sort(key=lambda x: int(x.get("passport_updated_at") or 0))

    picked = []
    picked.extend(never_with_out[:10])
    picked.extend(never_no_out[:max(0, total_limit - len(picked))])
    if len(picked) < total_limit:
        picked.extend(already_loaded[:total_limit - len(picked)])

    if not picked:
        return

    updated_hs = []
    updated_uks = []
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True)
        pg = br.new_page()
        for h in picked:
            try:
                hid = str(h.get("id") or "")
                m = re.search(r"HC_REAL_(\d+)", hid)
                b_id = m.group(1) if m else ""
                if not b_id:
                    q = urllib.parse.quote(str(h.get("addr") or ""))
                    res_json = pg.evaluate(f"async () => {{ const r = await fetch('{BASE_VL}/off/search-buildings?query={q}'); return r.ok ? await r.json() : null; }}")
                    if isinstance(res_json, list) and res_json:
                        b_id = str(res_json[0].get("id") or "")
                    elif isinstance(res_json, dict) and res_json.get("buildings"):
                        first_b = next(iter(res_json["buildings"].values()), {})
                        b_id = str(first_b.get("id") or "")

                patch = {"info_loaded": True, "passport_updated_at": now_ts}
                if b_id:
                    pg.goto(f"{BASE_VL}/off/b/info/{b_id}", wait_until="domcontentloaded", timeout=15000)
                    pg.wait_for_timeout(800)
                    txt = pg.evaluate("() => document.body.innerText || ''")
                    uk_href = pg.evaluate("() => { const a = document.querySelector('a[href*=\"management-company/\"]'); return a ? a.getAttribute('href') : ''; }")

                    m_zip = re.search(r"Почтовый индекс\s+(\d{6})", txt)
                    if m_zip: patch["zip"] = m_zip.group(1)
                    m_yr = re.search(r"Ввод в эксплуатацию\s+(\d{4})", txt)
                    if m_yr: patch["year"] = m_yr.group(1)
                    m_mat = re.search(r"Материал стен\s+([^\n]+)", txt)
                    if m_mat: patch["material"] = m_mat.group(1).strip()
                    m_fl = re.search(r"Количество этажей\s+(\d+)", txt)
                    if m_fl: patch["floors"] = m_fl.group(1)
                    m_ent = re.search(r"Количество подъездов\s+(\d+)", txt)
                    if m_ent: patch["entrances"] = m_ent.group(1)
                    m_area = re.search(r"Общая площадь МКД[^\n]*?([\d.,]+)", txt)
                    if m_area: patch["area"] = m_area.group(1).strip()
                    m_rarea = re.search(r"Площадь помещений МКД[^\n]*?([\d.,]+)", txt)
                    if m_rarea: patch["rooms_area"] = m_rarea.group(1).strip()
                    m_uk = re.search(r"Управляющая компания\s+([^\n]+)", txt)
                    if m_uk: patch["uk"] = m_uk.group(1).strip()
                    m_heat = re.search(r"Центральное отопление\s+(подключено|не подключено)", txt, re.I)
                    if m_heat: patch["has_heat"] = m_heat.group(1).lower()
                    m_hot = re.search(r"Горячее водоснабжение\s+(подключено|не подключено)", txt, re.I)
                    if m_hot: patch["has_hot"] = m_hot.group(1).lower()
                    m_cold = re.search(r"Холодное водоснабжение\s+(подключено|не подключено)", txt, re.I)
                    if m_cold: patch["has_cold"] = m_cold.group(1).lower()

                    m_ukid = re.search(r"management-company/(\d+)", uk_href or "")
                    uk_id = f"UK_{m_ukid.group(1)}" if m_ukid else ""
                    if uk_id:
                        patch["uk_id"] = uk_id

                    cur_uk = uk_by_id.get(uk_id)
                    uk_stale = (not cur_uk) or (now_ts - int(cur_uk.get("updated_at") or 0) > 7 * 86400)
                    if uk_id and uk_stale:
                        full_uk_url = uk_href if uk_href.startswith("http") else (BASE_VL + (uk_href if uk_href.startswith("/") else "/off/" + uk_href))
                        pg.goto(full_uk_url, wait_until="domcontentloaded", timeout=15000)
                        pg.wait_for_timeout(800)
                        utxt = pg.evaluate("() => document.body.innerText || ''")
                        uk_name = patch.get("uk") or h.get("uk") or "Управляющая организация"
                        m_dir = re.search(r"руководитель\s+([^\n]+)", utxt, re.I)
                        m_adr = re.search(r"адрес\s+([^\n]+)", utxt, re.I)
                        m_wrk = re.search(r"время работы\s+([\s\S]*?)(?=\n(?:контакты|e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                        m_cnt = re.search(r"контакты\s+([\s\S]*?)(?=\n(?:e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                        uk_obj = {
                            "id": uk_id,
                            "name": uk_name,
                            "director": m_dir.group(1).strip() if m_dir else "—",
                            "address": m_adr.group(1).strip() if m_adr else "—",
                            "hours": re.sub(r"\n+", "\n", m_wrk.group(1)).strip() if m_wrk else "—",
                            "contacts": re.sub(r"\n+", "\n", m_cnt.group(1)).strip() if m_cnt else (h.get("uk_phone") or "—"),
                            "updated_at": now_ts
                        }
                        uk_by_id[uk_id] = uk_obj
                        updated_uks.append(uk_obj)

                h.update(patch)
                updated_hs.append(h)
            except Exception:
                pass
        br.close()

    if updated_hs:
        fb_upsert("vl_houses", updated_hs)
    if updated_uks:
        fb_upsert("vl_uks", updated_uks)
    print(f"Passports synced: {len(updated_hs)} houses, {len(updated_uks)} UKs.")

def sync_house_passports(total_limit=25):
    hs_all = fb_get_list("vl_houses")
    uks_all = fb_get_list("vl_uks")
    uk_by_id = {str(u.get("id") or ""): u for u in uks_all if u.get("id")}
    act_addrs = {str(o.get("addr") or "").strip().lower() for o in fb_get_list("vl_outages") if o.get("status") in ("active", "planned")}
    if not hs_all:
        return

    now_ts = int(time.time())
    never_loaded = [
        h for h in hs_all
        if not h.get("info_loaded") or (str(h.get("id") or "").startswith("H_MAN_") and not h.get("area") and h.get("uk") in ("", "—", "УК г. Владивостока"))
    ]
    never_ids = {str(h.get("id") or "") for h in never_loaded}
    already_loaded = [h for h in hs_all if str(h.get("id") or "") not in never_ids]

    never_with_out = [h for h in never_loaded if str(h.get("addr") or "").strip().lower() in act_addrs]
    never_no_out = [h for h in never_loaded if str(h.get("addr") or "").strip().lower() not in act_addrs]
    random.shuffle(never_with_out)
    random.shuffle(never_no_out)
    already_loaded.sort(key=lambda x: int(x.get("passport_updated_at") or 0))

    picked = []
    picked.extend(never_with_out[:10])
    picked.extend(never_no_out[:max(0, total_limit - len(picked))])
    if len(picked) < total_limit:
        picked.extend(already_loaded[:total_limit - len(picked)])

    if not picked:
        return

    updated_hs = []
    updated_uks = []
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True)
        pg = br.new_page()
        pg.goto(BASE_VL + "/off/", wait_until="domcontentloaded", timeout=25000)
        for h in picked:
            try:
                hid = str(h.get("id") or "")
                m = re.search(r"HC_REAL_(\d+)", hid)
                b_id = m.group(1) if m else ""
                if not b_id:
                    q = urllib.parse.quote(str(h.get("addr") or ""))
                    res_json = pg.evaluate(f"async () => {{ const r = await fetch('{BASE_VL}/off/search-buildings?query={q}'); return r.ok ? await r.json() : null; }}")
                    if isinstance(res_json, list) and res_json:
                        b_id = str(res_json[0].get("id") or "")
                    elif isinstance(res_json, dict) and res_json.get("buildings"):
                        first_b = next(iter(res_json["buildings"].values()), {})
                        b_id = str(first_b.get("id") or "")

                patch = {"info_loaded": True, "passport_updated_at": now_ts}
                if b_id:
                    pg.goto(f"{BASE_VL}/off/b/info/{b_id}", wait_until="domcontentloaded", timeout=15000)
                    pg.wait_for_timeout(800)
                    txt = pg.evaluate("() => document.body.innerText || ''")
                    uk_href = pg.evaluate("() => { const a = document.querySelector('a[href*=\"management-company/\"]'); return a ? a.getAttribute('href') : ''; }")

                    m_zip = re.search(r"Почтовый индекс\s+(\d{6})", txt)
                    if m_zip: patch["zip"] = m_zip.group(1)
                    m_yr = re.search(r"Ввод в эксплуатацию\s+(\d{4})", txt)
                    if m_yr: patch["year"] = m_yr.group(1)
                    m_mat = re.search(r"Материал стен\s+([^\n]+)", txt)
                    if m_mat: patch["material"] = m_mat.group(1).strip()
                    m_fl = re.search(r"Количество этажей\s+(\d+)", txt)
                    if m_fl: patch["floors"] = m_fl.group(1)
                    m_ent = re.search(r"Количество подъездов\s+(\d+)", txt)
                    if m_ent: patch["entrances"] = m_ent.group(1)
                    m_area = re.search(r"Общая площадь МКД[^\n]*?([\d.,]+)", txt)
                    if m_area: patch["area"] = m_area.group(1).strip()
                    m_rarea = re.search(r"Площадь помещений МКД[^\n]*?([\d.,]+)", txt)
                    if m_rarea: patch["rooms_area"] = m_rarea.group(1).strip()
                    m_uk = re.search(r"Управляющая компания\s+([^\n]+)", txt)
                    if m_uk: patch["uk"] = m_uk.group(1).strip()
                    m_heat = re.search(r"Центральное отопление\s+(подключено|не подключено)", txt, re.I)
                    if m_heat: patch["has_heat"] = m_heat.group(1).lower()
                    m_hot = re.search(r"Горячее водоснабжение\s+(подключено|не подключено)", txt, re.I)
                    if m_hot: patch["has_hot"] = m_hot.group(1).lower()
                    m_cold = re.search(r"Холодное водоснабжение\s+(подключено|не подключено)", txt, re.I)
                    if m_cold: patch["has_cold"] = m_cold.group(1).lower()

                    m_ukid = re.search(r"management-company/(\d+)", uk_href or "")
                    uk_id = f"UK_{m_ukid.group(1)}" if m_ukid else ""
                    if uk_id:
                        patch["uk_id"] = uk_id

                    cur_uk = uk_by_id.get(uk_id)
                    uk_stale = (not cur_uk) or (now_ts - int(cur_uk.get("updated_at") or 0) > 7 * 86400)
                    if uk_id and uk_stale:
                        full_uk_url = uk_href if uk_href.startswith("http") else (BASE_VL + (uk_href if uk_href.startswith("/") else "/off/" + uk_href))
                        pg.goto(full_uk_url, wait_until="domcontentloaded", timeout=15000)
                        pg.wait_for_timeout(800)
                        utxt = pg.evaluate("() => document.body.innerText || ''")
                        uk_name = patch.get("uk") or h.get("uk") or "Управляющая организация"
                        m_dir = re.search(r"руководитель\s+([^\n]+)", utxt, re.I)
                        m_adr = re.search(r"адрес\s+([^\n]+)", utxt, re.I)
                        m_wrk = re.search(r"время работы\s+([\s\S]*?)(?=\n(?:контакты|e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                        m_cnt = re.search(r"контакты\s+([\s\S]*?)(?=\n(?:e-mail|сайт|что-то добавить|обслуживает))", utxt, re.I)
                        uk_obj = {
                            "id": uk_id,
                            "name": uk_name,
                            "director": m_dir.group(1).strip() if m_dir else "—",
                            "address": m_adr.group(1).strip() if m_adr else "—",
                            "hours": re.sub(r"\n+", "\n", m_wrk.group(1)).strip() if m_wrk else "—",
                            "contacts": re.sub(r"\n+", "\n", m_cnt.group(1)).strip() if m_cnt else (h.get("uk_phone") or "—"),
                            "updated_at": now_ts
                        }
                        uk_by_id[uk_id] = uk_obj
                        updated_uks.append(uk_obj)

                h.update(patch)
                updated_hs.append(h)
            except Exception:
                pass
        br.close()

    if updated_hs:
        fb_upsert("vl_houses", updated_hs)
    if updated_uks:
        fb_upsert("vl_uks", updated_uks)
    print(f"Passports synced: {len(updated_hs)} houses, {len(updated_uks)} UKs.")

if __name__ == "__main__":
    main()
    sync_house_passports(25)


