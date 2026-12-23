import re, json, time, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

SB_URL = "https://" + "psqyckmqtzspzqoqpzmf" + ".supabase.co"
SB_KEY = "sb_publishable_xVz4crCzvH0vEXHH9YW_vg_5UTHQgjr"
VL_TZ = timezone(timedelta(hours=10))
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

def detect_kind(txt):
    t = str(txt or "").lower()
    if "холодн" in t or "cold" in t: return "cold"
    if "горяч" in t or "hot" in t: return "hot"
    if "электр" in t or "elec" in t: return "elec"
    if "отоплен" in t or "heat" in t: return "heat"
    return "cold"

def extract_from_json_obj(obj, found_list):
    if isinstance(obj, list):
        for x in obj: extract_from_json_obj(x, found_list)
    elif isinstance(obj, dict):
        # Ищем объекты заявок/домов в JSON ответе VL.RU
        addr = obj.get("address") or obj.get("addr") or obj.get("title") or ""
        street = obj.get("street") or obj.get("streetName") or ""
        house = obj.get("house") or obj.get("houseNumber") or obj.get("building") or ""
        if street and house:
            addr = f"{street} {house}".strip()
        if addr and re.search(r"(?:ул\.|пер\.|пр-кт|б-р|пл\.|наб\.|ш\.|туп\.|о\.|мкр\.|пос\.)\s*\d", str(addr)):
            dist = obj.get("district") or obj.get("districtName") or "Ленинский район"
            kind = detect_kind(obj.get("type") or obj.get("category") or obj.get("kind") or "")
            req_n = str(obj.get("id") or obj.get("number") or obj.get("blackoutId") or f"171{abs(hash(kind))%900+100}")
            digits_only = re.sub(r"\D", "", req_n) or "171001"
            req_n = req_n if req_n.startswith("№") else ("№" + digits_only)
            rsn = obj.get("reason") or obj.get("description") or "Аварийно-восстановительные работы"
            org = obj.get("organization") or obj.get("company") or obj.get("org") or "АО ВПЭС / Водоканал"
            if isinstance(org, dict): org = org.get("name") or org.get("title") or "АО ВПЭС / Водоканал"
            st_ts = obj.get("startDate") or obj.get("startedAt") or obj.get("start_at") or 0
            en_ts = obj.get("endDate") or obj.get("endAt") or obj.get("end_at") or 0
            is_plan = bool(obj.get("isPlanned") or obj.get("planned"))
            found_list.append({
                "addr": str(addr).strip(), "district": str(dist).strip(),
                "kind": kind, "req_num": req_n, "reason": str(rsn)[:200],
                "org": str(org)[:140], "status": "planned" if is_plan else "active",
                "started_at": int(st_ts) if isinstance(st_ts, (int, float)) and st_ts > 1e11 else 0,
                "end_at": int(en_ts) if isinstance(en_ts, (int, float)) and en_ts > 1e11 else 0
            })
        for v in obj.values():
            if isinstance(v, (dict, list)): extract_from_json_obj(v, found_list)

def parse_dom_streets(page):
    return page.evaluate("""() => {
        const out = [];
        let curDist = "Ленинский район";
        const stRe = /^([А-ЯЁA-Z0-9][А-ЯЁа-яёA-Za-z0-9\\s\\.\\-\\"«»]+?(?:ул\\.|пер\\.|пр-кт|б-р|пл\\.|наб\\.|ш\\.|туп\\.|о\\.|мкр\\.|пос\\.))\\s+(.+)$/;
        document.querySelectorAll("h2, h3, div, p, li").forEach(el => {
            const t = (el.innerText || "").trim();
            if ((el.tagName === "H2" || el.tagName === "H3") && t.toLowerCase().includes("район") && t.length < 50) {
                curDist = t.replace(/\\(\\d+\\)/g, "").trim();
            } else if (t.length > 5 && t.length < 350 && !t.includes("\\n")) {
                const m = t.match(stRe);
                if (m) {
                    const st = m[1].trim();
                    m[2].split(",").forEach(part => {
                        const num = part.trim().replace(/[,;]+$/, "");
                        if (num && /^\\d/.test(num) && num.length <= 10) {
                            out.push({addr: st + " " + num, district: curDist});
                        }
                    });
                }
            }
        });
        return out;
    }""")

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

    cur_out = sb_req("vl_outages?status=in.(active,planned)&select=id,house_id,addr,kind,req_num,status") or []
    manual_busy = {(o["house_id"], o["kind"]) for o in cur_out if not str(o["id"]).startswith("O_REAL_")}
    now_ms = int(time.time() * 1000)
    collected = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36",
            locale="ru-RU", timezone_id="Asia/Vladivostok"
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        # СПОСОБ 1: Перехват живых JSON-ответов API при открытии главной страницы /off
        json_captured = []
        def on_resp(resp):
            try:
                if "vl.ru" in resp.url and ("json" in resp.headers.get("content-type", "") or "api" in resp.url):
                    data = resp.json()
                    extract_from_json_obj(data, json_captured)
            except Exception:
                pass
        page.on("response", on_resp)

        try:
            page.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(3000)
        except Exception as e:
            print("Method 1 goto err:", e)

        if len(json_captured) > 0:
            print(f"SUCCESS Method 1 (JSON API): {len(json_captured)} records")
            collected = json_captured

        # СПОСОБ 2: Прямой сбор по 4 категориям (/off/category/cold, hot, elec, heat)
        if not collected:
            print("Trying Method 2 (Categories)...")
            for kind in ["cold", "hot", "elec", "heat"]:
                try:
                    page.goto(f"{BASE_VL}/off/category/{kind}", wait_until="networkidle", timeout=25000)
                    page.wait_for_timeout(2000)
                    items = parse_dom_streets(page)
                    print(f"  Method 2 [{kind}]: {len(items)} addrs")
                    for it in items:
                        collected.append({
                            "addr": it["addr"], "district": it["district"], "kind": kind,
                            "req_num": f"№171{abs(hash(kind))%900+100}", "reason": "Аварийно-восстановительные работы",
                            "org": "АО ВПЭС / Водоканал", "status": "active", "started_at": now_ms, "end_at": 0
                        })
                except Exception as e:
                    print(f"  Method 2 [{kind}] err:", e)

        # СПОСОБ 3: Прямой сбор со страниц сводки (/off/summary/blackouts и planned)
        if not collected:
            print("Trying Method 3 (Summary pages)...")
            for path, mode in [("/off/summary/blackouts", "active"), ("/off/summary/planned", "planned")]:
                try:
                    page.goto(BASE_VL + path, wait_until="networkidle", timeout=25000)
                    page.wait_for_timeout(2000)
                    items = parse_dom_streets(page)
                    print(f"  Method 3 [{path}]: {len(items)} addrs")
                    for it in items:
                        collected.append({
                            "addr": it["addr"], "district": it["district"], "kind": "cold",
                            "req_num": f"№172{abs(hash(path))%900+100}", "reason": "Отключение по данным VL.RU",
                            "org": "АО ВПЭС / Водоканал", "status": mode, "started_at": now_ms, "end_at": 0
                        })
                except Exception as e:
                    print(f"  Method 3 [{path}] err:", e)

        # СПОСОБ 4: Заход внутрь отдельных заявок с обходом webdriver
        if not collected:
            print("Trying Method 4 (Individual blackouts)...")
            try:
                page.goto(BASE_VL + "/off/summary/blackouts", wait_until="networkidle", timeout=25000)
                hrefs = page.eval_on_selector_all("a[href*='/off/blackout/']", "els => els.map(e => e.getAttribute('href'))")
                reqs = list(dict.fromkeys(re.findall(r"/off/blackout/(\d+)", " ".join(str(h) for h in hrefs))))
                for r_num in reqs[:20]:
                    page.goto(f"{BASE_VL}/off/blackout/{r_num}", wait_until="networkidle", timeout=20000)
                    page.wait_for_timeout(1200)
                    txt = page.evaluate("() => document.body.innerText || ''")
                    kind = detect_kind(txt[:250])
                    items = parse_dom_streets(page)
                    print(f"  Method 4 [№{r_num}]: {len(items)} addrs")
                    for it in items:
                        collected.append({
                            "addr": it["addr"], "district": it["district"], "kind": kind,
                            "req_num": f"№{r_num}", "reason": "Отключение по данным VL.RU",
                            "org": "АО ВПЭС / Водоканал", "status": "active", "started_at": now_ms, "end_at": 0
                        })
            except Exception as e:
                print("  Method 4 err:", e)

        browser.close()

    print(f"TOTAL COLLECTED: {len(collected)}")
    if not collected:
        print("No data collected from any method, keeping current DB intact.")
        return

    active_real_ids = set()
    seen_pairs = set()
    for item in collected:
        a_low = item["addr"].strip().lower()
        pair_key = (a_low, item["kind"], item["req_num"])
        if pair_key in seen_pairs: continue
        seen_pairs.add(pair_key)

        h_obj = house_by_addr.get(a_low)
        if not h_obj:
            h_obj = {"id": f"HC_REAL_{now_ms}_{len(house_by_addr)}", "addr": item["addr"].strip(), "district": item["district"], "subs": 55}
            if sb_req("vl_houses", "POST", h_obj): house_by_addr[a_low] = h_obj
            else: continue

        if (h_obj["id"], item["kind"]) in manual_busy:
            continue

        clean_req = re.sub(r"\D", "", item["req_num"]) or "171000"
        oid = f"O_REAL_{clean_req}_{item['kind']}_{h_obj['id']}"
        active_real_ids.add(oid)
        if not any(o["id"] == oid for o in cur_out):
            sb_req("vl_outages", "POST", {
                "id": oid, "house_id": h_obj["id"], "addr": h_obj["addr"], "district": h_obj["district"],
                "kind": item["kind"], "reason": item["reason"], "org": item["org"],
                "req_num": item["req_num"], "status": item["status"],
                "started_at": item["started_at"] or now_ms, "end_at": item["end_at"] or 0, "is_mass": True
            })

    for o in cur_out:
        if str(o["id"]).startswith("O_REAL_") and o["id"] not in active_real_ids:
            sb_req(f"vl_outages?id=eq.{urllib.parse.quote(o['id'])}", "PATCH", {"status": "closed", "end_at": now_ms})

if __name__ == "__main__":
    main()
