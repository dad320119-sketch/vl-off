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

        cat_meta = {
            "cold": ("№171101", "Аварийно-восстановительные работы на сетях ХВС", "КГУП «Приморский водоканал»"),
            "hot":  ("№171102", "Ремонтные работы на теплотрассе ГВС", "АО ВПЭС (тепловые сети)"),
            "elec": ("№171103", "Аварийное отключение электроснабжения", "АО ВПЭС (электрические сети)"),
            "heat": ("№171104", "Ремонтно-восстановительные работы на теплосетях", "КГУП «Примтеплоэнерго»")
        }
        for kind, (req_n, rsn, org) in cat_meta.items():
            try:
                page.goto(f"{BASE_VL}/off/category/{kind}", wait_until="networkidle", timeout=25000)
                page.wait_for_timeout(2000)
                items = parse_dom_streets(page)
                print(f"Category [{kind}]: {len(items)} addrs")
                for it in items:
                    collected.append({
                        "addr": it["addr"], "district": it["district"], "kind": kind,
                        "req_num": req_n, "reason": rsn, "org": org, "status": "active"
                    })
            except Exception as e:
                print(f"Category [{kind}] err:", e)
        try:
            page.goto(BASE_VL + "/off/summary/planned", wait_until="networkidle", timeout=25000)
            page.wait_for_timeout(2000)
            p_items = parse_dom_streets(page)
            print(f"Planned: {len(p_items)} addrs")
            for it in p_items:
                collected.append({
                    "addr": it["addr"], "district": it["district"], "kind": "elec",
                    "req_num": "№173101", "reason": "Плановое отключение по графику VL.RU",
                    "org": "АО ВПЭС (электрические сети)", "status": "planned"
                })
        except Exception as e:
            print("Planned err:", e)

        browser.close()

    print(f"TOTAL COLLECTED: {len(collected)}")
    active_real_ids = set()
    seen_pairs = set()

    for item in collected:
        a_low = item["addr"].strip().lower()
        pair_key = (a_low, item["kind"], item["status"])
        if pair_key in seen_pairs: continue
        seen_pairs.add(pair_key)

        h_obj = house_by_addr.get(a_low)
        if not h_obj:
            h_obj = {"id": f"HC_REAL_{now_ms}_{len(house_by_addr)}", "addr": item["addr"].strip(), "district": item["district"], "subs": 55}
            if sb_req("vl_houses", "POST", h_obj): house_by_addr[a_low] = h_obj
            else: continue

        if (h_obj["id"], item["kind"]) in manual_busy:
            continue

        oid = f"O_REAL_{item['status']}_{item['kind']}_{h_obj['id']}"
        active_real_ids.add(oid)
        if not any(o["id"] == oid for o in cur_out):
            sb_req("vl_outages", "POST", {
                "id": oid, "house_id": h_obj["id"], "addr": h_obj["addr"], "district": h_obj["district"],
                "kind": item["kind"], "reason": item["reason"], "org": item["org"],
                "req_num": item["req_num"], "status": item["status"],
                "started_at": now_ms, "end_at": 0, "is_mass": True
            })

    for o in cur_out:
        if str(o["id"]).startswith("O_REAL_") and o["id"] not in active_real_ids:
            sb_req(f"vl_outages?id=eq.{urllib.parse.quote(o['id'])}", "PATCH", {"status": "closed", "end_at": now_ms})

if __name__ == "__main__":
    main()
