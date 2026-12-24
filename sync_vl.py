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

def detect_org(kind, reason_txt):
    r = str(reason_txt or "").lower()
    if "обслуживающую организацию" in r or "завоздушен" in r or "внутридом" in r or "бойлерн" in r or "стояк" in r:
        return "Управляющая организация (УК / ТСЖ)"
    if kind == "cold":
        return "КГУП «Приморский водоканал»"
    if kind == "elec":
        return "МУПВ ВПЭС (электрические сети)"
    if kind in ("hot", "heat"):
        return "МУПВ ВПЭС (тепловые сети)"
    return "—"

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
        browser.close()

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
            org = detect_org(kind, rsn)
            st_mode = "planned" if (isinstance(matched_meta, dict) and matched_meta.get("isPlanned")) else "active"

            oid = f"O_REAL_{st_mode}_{req_digits}_{kind}_{h_obj['id']}"
            active_real_ids.add(oid)
            ex_row = next((o for o in cur_out if o["id"] == oid), None)
            st_ts = ex_row["started_at"] if (ex_row and ex_row.get("started_at")) else now_ms

            sb_req("vl_outages", "POST", {
                "id": oid, "house_id": h_obj["id"], "addr": h_obj["addr"], "district": h_obj["district"],
                "kind": kind, "reason": str(rsn)[:200], "org": org,
                "req_num": req_num, "status": st_mode, "started_at": st_ts, "end_at": 0, "is_mass": True
            })

    for o in cur_out:
        if str(o["id"]).startswith("O_REAL_") and o["id"] not in active_real_ids:
            sb_req(f"vl_outages?id=eq.{urllib.parse.quote(o['id'])}", "PATCH", {"status": "closed", "end_at": now_ms})


from datetime import datetime, timezone, timedelta
VL_TZ = timezone(timedelta(hours=10))

def _norm_org(s):
    s = str(s or "").lower()
    s = re.sub(r'[«»"\'().,\-]', ' ', s)
    s = re.sub(r'\b(ооо|ао|оао|зао|пао|мупв|муп|кгуп|тсж|жск|фгбу|ип|ук|управляющая|компания|организация)\b', ' ', s)
    return re.sub(r'\s+', '', s).strip()

def _build_my_org_dict():
    orgs = {}
    cfg_rows = sb_req("vl_houses?id=eq.CFG_MAIN") or []
    if cfg_rows and cfg_rows[0].get("district"):
        try:
            c = json.loads(cfg_rows[0]["district"])
            for k in ("orgs", "ukList", "organizations", "companies"):
                if isinstance(c.get(k), list):
                    for item in c[k]:
                        name = item.get("name") if isinstance(item, dict) else str(item)
                        key = _norm_org(name)
                        if len(key) >= 3:
                            orgs[key] = name.strip()
        except Exception:
            pass
    past = sb_req("vl_outages?id=not.like.O_REAL_*&select=org&limit=1000") or []
    for row in past:
        name = str(row.get("org") or "").strip()
        if name and name not in ("—", "-"):
            key = _norm_org(name)
            if len(key) >= 3:
                orgs[key] = name
    return orgs

def _match_org_from_db(scraped_raw, my_orgs):
    raw = str(scraped_raw or "").strip()
    if not raw or raw in ("—", "-", "–", "нет", "не указана"):
        return "—"
    norm = _norm_org(raw)
    if len(norm) >= 3:
        prefix = norm[:4] if len(norm) >= 4 else norm[:3]
        for k, full_name in my_orgs.items():
            if k.startswith(prefix) or norm.startswith(k[:4]):
                return full_name
    if len(raw) >= 4 and not raw.isdigit():
        return raw[:140]
    return "—"

def _parse_end_ts(txt):
    s = str(txt or "")
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})", s)
    if m:
        dt = datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), int(m.group(4)), int(m.group(5)), tzinfo=VL_TZ)
        return int(dt.timestamp() * 1000)
    months = {"январ":1,"феврал":2,"март":3,"апрел":4,"ма":5,"июн":6,"июл":7,"август":8,"сентябр":9,"октябр":10,"ноябр":11,"декабр":12}
    m2 = re.search(r"(\d{1,2})\s+([а-яё]+)\s+(?:в\s+)?(\d{1,2}):(\d{2})", s.lower())
    if m2:
        day, mon_s, hh, mm = int(m2.group(1)), m2.group(2), int(m2.group(3)), int(m2.group(4))
        mon = next((v for k, v in months.items() if mon_s.startswith(k)), 0)
        if mon:
            now_vl = datetime.now(VL_TZ)
            dt = datetime(now_vl.year, mon, day, hh, mm, tzinfo=VL_TZ)
            return int(dt.timestamp() * 1000)
    return 0

def _peek_details_from_site(buildings):
    req_to_bid = {}
    for b_id, b_info in buildings.items():
        if not isinstance(b_info, dict): continue
        for r in (b_info.get("blackouts") or []):
            rs = re.sub(r"\D", "", str(r))
            if rs and rs not in req_to_bid:
                req_to_bid[rs] = str(b_id)
    if not req_to_bid:
        return {}

    peeked = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
            ctx = b.new_context(
                user_agent="Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36",
                locale="ru-RU", timezone_id="Asia/Vladivostok"
            )
            pg = ctx.new_page()
            pg.goto(BASE_VL + "/off/", wait_until="domcontentloaded", timeout=25000)
            pg.wait_for_timeout(1200)
            res = pg.evaluate("""async (pairs) => {
                const out = {};
                for (const [reqId, bid] of pairs.slice(0, 25)) {
                    for (const url of ['/off/house/' + bid, '/off/blackout/' + reqId]) {
                        try {
                            const r = await fetch(url);
                            if (!r.ok) continue;
                            const html = await r.text();
                            const doc = new DOMParser().parseFromString(html, 'text/html');
                            const fullTxt = doc.body.innerText || '';
                            const lines = fullTxt.split('\\n').map(s => s.trim()).filter(Boolean);
                            let orgVal = '', endTxt = '';
                            for (let i = 0; i < lines.length; i++) {
                                if (/^(Организация|Исполнитель|Управляющая|Обслуживающая)/i.test(lines[i])) {
                                    orgVal = lines[i].includes(':') ? lines[i].split(':').slice(1).join(':').trim() : (lines[i+1] || '');
                                } else if (!orgVal && /^(ООО|АО|МУП|КГУП|ТСЖ|ЖСК|ФГБУ|ПАО|ИП)\s+/i.test(lines[i]) && lines[i].length < 110) {
                                    orgVal = lines[i];
                                }
                                if (/(до\s+\d|окончан|возобновлен|завершен)/i.test(lines[i]) && /\d{1,2}:\d{2}/.test(lines[i])) {
                                    endTxt = lines[i];
                                }
                            }
                            if (!endTxt) {
                                const mEnd = fullTxt.match(/(?:до|окончание|возобновление)[^\n]{0,40}\d{1,2}:\d{2}/i);
                                if (mEnd) endTxt = mEnd[0];
                            }
                            if (orgVal || endTxt) {
                                out[reqId] = {org: orgVal, endTxt};
                                break;
                            }
                        } catch(e) {}
                    }
                }
                return out;
            }""", list(req_to_bid.items()))
            if isinstance(res, dict):
                peeked.update(res)
            b.close()
    except Exception as e:
        print("Peek details err:", e)
    return peeked

if __name__ == "__main__":
    # Запоминаем твои ручные правки на существующих O_REAL_ до запуска main()
    before_rows = sb_req("vl_outages?id=like.O_REAL_*&status=in.(active,planned)&select=id,house_id,req_num,org,started_at,end_at,reason&limit=1000") or []
    before_map = {r["id"]: r for r in before_rows}

    main()

    my_orgs = _build_my_org_dict()
    after_rows = sb_req("vl_outages?id=like.O_REAL_*&status=in.(active,planned)&select=id,house_id,req_num,org,started_at,end_at,reason&limit=1000") or []
    if after_rows:
        blds_fake = {}
        for o in after_rows:
            bid = str(o.get("house_id") or "").replace("HC_REAL_", "")
            rq = re.sub(r"\D", "", str(o.get("req_num") or ""))
            if bid.isdigit() and rq:
                blds_fake[bid] = {"blackouts": [rq]}
        peeked = _peek_details_from_site(blds_fake)
        print("Peeked details:", peeked)

        for o in after_rows:
            oid = o["id"]
            old = before_map.get(oid)
            patch_data = {}

            # Если заявка уже существовала до запуска — сохраняем твои ручные правки времени, причины и УК!
            if old:
                if old.get("started_at") and o.get("started_at") != old["started_at"]:
                    patch_data["started_at"] = old["started_at"]
                if old.get("reason") and o.get("reason") != old["reason"]:
                    patch_data["reason"] = old["reason"]
                if old.get("org") and old["org"] not in ("—", "-", "МУПВ ВПЭС (тепловые сети)", "МУПВ ВПЭС (электрические сети)", "КГУП «Приморский водоканал»"):
                    patch_data["org"] = old["org"]
                if old.get("end_at") and int(old["end_at"]) > 0:
                    patch_data["end_at"] = old["end_at"]

            rq = re.sub(r"\D", "", str(o.get("req_num") or ""))
            info = peeked.get(rq) or {}

            # Подставляем УК по первым 3-4 буквам из твоей базы, если она ещё не задана вручную
            if "org" not in patch_data:
                cur_org = (old.get("org") if old else o.get("org")) or "—"
                if not old or cur_org in ("—", "-", "МУПВ ВПЭС (тепловые сети)", "МУПВ ВПЭС (электрические сети)", "КГУП «Приморский водоканал»"):
                    matched_org = _match_org_from_db(info.get("org", ""), my_orgs)
                    if o.get("org") != matched_org:
                        patch_data["org"] = matched_org

            # Подставляем время окончания с сайта, если оно ещё 0
            if "end_at" not in patch_data and int(o.get("end_at") or 0) == 0:
                end_ms = _parse_end_ts(info.get("endTxt", ""))
                if end_ms > 0:
                    patch_data["end_at"] = end_ms

            if patch_data:
                sb_req(f"vl_outages?id=eq.{urllib.parse.quote(oid)}", "PATCH", patch_data)
def _peek_details_from_site(buildings):
    peeked = {}
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
            ctx = b.new_context(
                user_agent="Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36",
                locale="ru-RU", timezone_id="Asia/Vladivostok"
            )
            pg = ctx.new_page()
            pg.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            pg.goto(BASE_VL + "/off/summary/blackouts", wait_until="networkidle", timeout=30000)
            pg.wait_for_timeout(2000)
            lines = pg.evaluate("() => (document.body.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean)")
            print("=== [ОТЧЁТ СВОДКИ /off/summary/blackouts] ===")
            print("Всего строк на странице:", len(lines))
            print("Первые 15 строк:", lines[:15])

            for i, line in enumerate(lines):
                m_req = re.search(r"№(\d{4,})", line)
                if m_req:
                    rq = m_req.group(1)
                    org_cand = lines[i + 1] if i + 1 < len(lines) else ""
                    if re.search(r"\d+\s+адрес", org_cand):
                        org_cand = ""
                    time_line = ""
                    for back in range(max(0, i - 4), i):
                        if re.search(r"\d{1,2}:\d{2}", lines[back]):
                            time_line = lines[back]
                            break
                    end_part = time_line.split("—")[-1] if "—" in time_line else (time_line.split("-")[-1] if "-" in time_line else "")
                    peeked[rq] = {"org": org_cand, "endTxt": end_part, "fullTime": time_line}
                    print(f"Найдена №{rq} | УК на сайте: '{org_cand}' | Время: '{time_line}'")

            if not peeked:
                pg.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=30000)
                pg.wait_for_timeout(1500)
                links = pg.evaluate("() => Array.from(document.querySelectorAll('a')).map(a => a.getAttribute('href')).filter(h => h && h.includes('/off/'))")
                print("=== [Сводка пуста! Доступные ссылки на /off/] ===", list(dict.fromkeys(links))[:15])

            b.close()
    except Exception as e:
        print("=== [ОШИБКА ПРОВЕРКИ] ===", e)
    return peeked
_peek_details_from_site({})
if __name__ == "__main__":
    _my_orgs = _build_my_org_dict()
    _peeked = _peek_details_from_site({})
    _rows = sb_req("vl_outages?id=like.O_REAL_*&status=in.(active,planned)&select=id,req_num,org,started_at,end_at&limit=1000") or []
    for o in _rows:
        rq = re.sub(r"\D", "", str(o.get("req_num") or ""))
        info = _peeked.get(rq)
        if not info: continue
        upd = {}
        if (o.get("org") or "—") in ("—", "-"):
            m_org = _match_org_from_db(info.get("org", ""), _my_orgs)
            if m_org != "—": upd["org"] = m_org
        if int(o.get("end_at") or 0) == 0:
            end_ms = _parse_end_ts(info.get("endTxt", ""))
            if end_ms > 0: upd["end_at"] = end_ms
        if upd:
            sb_req(f"vl_outages?id=eq.{urllib.parse.quote(o['id'])}", "PATCH", upd)
if __name__ == "__main__":
    _peeked = _peek_details_from_site({})
    _rows = sb_req("vl_outages?id=like.O_REAL_*&status=in.(active,planned)&select=id,req_num,org,started_at,end_at&limit=1000") or []
    for o in _rows:
        rq = re.sub(r"\D", "", str(o.get("req_num") or ""))
        info = _peeked.get(rq)
        if not info: continue
        upd = {}

        raw_org = str(info.get("org") or "").strip()
        orig_org = "—" if raw_org in ("", "-", "–") else raw_org[:140]
        if (o.get("org") or "—") in ("—", "-", "МУПВ «ВПЭС»", "МУПВ ВПЭС (электрические сети)", "МУПВ ВПЭС (тепловые сети)") and o.get("org") != orig_org:
            upd["org"] = orig_org

        end_ms = _parse_end_ts(info.get("endTxt", ""))
        if end_ms > 0 and int(o.get("end_at") or 0) == 0:
            upd["end_at"] = end_ms

        if upd:
            sb_req(f"vl_outages?id=eq.{urllib.parse.quote(o['id'])}", "PATCH", upd)
