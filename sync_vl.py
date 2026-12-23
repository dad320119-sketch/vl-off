import os, re, json, time, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
from bs4 import BeautifulSoup

SB_URL = "https://supabase.co"
SB_KEY = "sb_publishable_xVz4crCzvH0vEXHH9YW_vg_5UTHQgjr"
VL_TZ = timezone(timedelta(hours=10))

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

def fetch_html(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36",
        "Accept-Language": "ru-RU,ru;q=0.9"
    })
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8", errors="ignore")

MONTHS_RU = {
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "май": 5, "июн": 6,
    "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12
}

def parse_vl_dt(text, is_end=False):
    now_vl = datetime.now(VL_TZ)
    m = re.search(r"(\d{1,2})\s+([а-яё]{3,})\.?\s*(?:с\s+|по\s+)?(\d{1,2}):(\d{2})", text.lower())
    if not m:
        m_t = re.search(r"(?:с|по|до)\s+(\d{1,2}):(\d{2})", text.lower())
        if m_t:
            dt = now_vl.replace(hour=int(m_t.group(1)), minute=int(m_t.group(2)), second=0, microsecond=0)
            return int(dt.timestamp() * 1000)
        return 0 if is_end else int(now_vl.timestamp() * 1000)
    day = int(m.group(1))
    mon_str = m.group(2)[:3]
    mon = MONTHS_RU.get(mon_str, now_vl.month)
    hh, mm = int(m.group(3)), int(m.group(4))
    yr = now_vl.year
    if not is_end and mon > now_vl.month + 2:
        yr -= 1
    elif is_end and mon < now_vl.month - 2:
        yr += 1
    try:
        dt = datetime(yr, mon, day, hh, mm, tzinfo=VL_TZ)
        return int(dt.timestamp() * 1000)
    except Exception:
        return 0 if is_end else int(now_vl.timestamp() * 1000)

def detect_kind(txt):
    t = txt.lower()
    if "холодн" in t: return "cold"
    if "горяч" in t: return "hot"
    if "электр" in t: return "elec"
    if "отоплен" in t: return "heat"
    return "cold"

def parse_req_page(req_num, status_mode):
    url = f"https://www.vl.ru{req_num}"
    html = fetch_html(url)
    soup = BeautifulSoup(html, "html.parser")
    full_txt = soup.get_text("\n", strip=True)

    h1 = soup.find(["h1", "h2"])
    kind = detect_kind(h1.get_text() if h1 else full_txt[:300])

    st_at = parse_vl_dt(full_txt, is_end=False)
    en_at = 0
    if "неизвестно" not in full_txt.lower():
        m_end = re.search(r"(?:по|до)\s+(\d{1,2}\s+[а-яё]{3,}\.?\s*\d{1,2}:\d{2}|\d{1,2}:\d{2})", full_txt.lower())
        if m_end:
            en_at = parse_vl_dt(m_end.group(0), is_end=True)

    reason = "Аварийно-восстановительные работы"
    org = "—"
    lines = [ln.strip() for ln in full_txt.split("\n") if ln.strip()]
    for idx, ln in enumerate(lines):
        if "диспетчер" in ln.lower() or "источник данных" in ln.lower():
            if idx >= 2 and len(lines[idx - 2]) > 8:
                reason = lines[idx - 2]
            if idx >= 1 and len(lines[idx - 1]) > 2:
                org = lines[idx - 1]
            break

    addrs = []
    cur_dist = "Ленинский район"
    for el in soup.find_all(["h3", "div", "p", "li"]):
        t = el.get_text(" ", strip=True)
        if el.name == "h3" and "район" in t.lower():
            cur_dist = re.sub(r"\(\d+\)", "", t).strip()
        elif el.name in ["div", "p", "li"] and len(t) < 220:
            links = el.find_all("a", href=re.compile(r"/off/house/"))
            if links:
                st_b = el.find("b")
                st_name = st_b.get_text(strip=True) if st_b else t.split(links[0].get_text(strip=True))[0].strip(" ,")
                if st_name:
                    for a_tag in links:
                        num = a_tag.get_text(strip=True)
                        if num:
                            addrs.append({"addr": f"{st_name} {num}".strip(), "district": cur_dist})
    return {
        "req_num": f"№{req_num}", "kind": kind, "status": status_mode,
        "started_at": st_at, "end_at": en_at, "reason": reason[:200], "org": org[:140], "addrs": addrs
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

    req_map = {}
    for path, mode in [("/off/summary/blackouts", "active"), ("/off/summary/planned", "planned")]:
        try:
            html = fetch_html("https://www.vl.ru" + path)
            for m in re.findall(r"/off/blackout/(\d+)", html):
                if m not in req_map:
                    req_map[m] = mode
        except Exception as e:
            print("Summary fetch err:", path, e)

    print("Found reqs:", req_map)
    hs_all = (sb_req("vl_houses?id=neq.CFG_MAIN&select=id,addr,district&limit=1000") or []) + \
             (sb_req("vl_houses?id=like.HC_*&select=id,addr,district&limit=1000") or [])
    house_by_addr = {str(h["addr"]).strip().lower(): h for h in hs_all if h.get("addr")}

    cur_out = sb_req("vl_outages?status=in.(active,planned)&select=id,house_id,addr,kind,req_num,status") or []
    manual_busy = {(o["house_id"], o["kind"]) for o in cur_out if not str(o["id"]).startswith("O_REAL_")}
    active_real_ids = set()

    for r_num, mode in list(req_map.items())[:25]:
        try:
            info = parse_req_page(r_num, mode)
            time.sleep(0.6)
        except Exception as e:
            print("Req parse err:", r_num, e)
            continue

        for item in info["addrs"]:
            a_low = item["addr"].lower()
            h_obj = house_by_addr.get(a_low)
            if not h_obj:
                h_obj = {"id": f"HC_REAL_{int(time.time()*1000)}_{len(house_by_addr)}", "addr": item["addr"], "district": item["district"], "subs": 55}
                res = sb_req("vl_houses", "POST", h_obj)
                if res:
                    house_by_addr[a_low] = h_obj
                else:
                    continue

            if (h_obj["id"], info["kind"]) in manual_busy:
                continue

            oid = f"O_REAL_{r_num}_{h_obj['id']}"
            active_real_ids.add(oid)
            payload = {
                "id": oid, "house_id": h_obj["id"], "addr": h_obj["addr"], "district": h_obj["district"],
                "kind": info["kind"], "reason": info["reason"], "org": info["org"],
                "req_num": info["req_num"], "status": info["status"],
                "started_at": info["started_at"], "end_at": info["end_at"],
                "is_mass": len(info["addrs"]) > 1
            }
            ex_row = next((o for o in cur_out if o["id"] == oid), None)
            if ex_row:
                sb_req(f"vl_outages?id=eq.{urllib.parse.quote(oid)}", "PATCH", {
                    "status": info["status"], "end_at": info["end_at"], "reason": info["reason"], "org": info["org"]
                })
            else:
                sb_req("vl_outages", "POST", payload)

    now_ms = int(time.time() * 1000)
    for o in cur_out:
        if str(o["id"]).startswith("O_REAL_") and o["id"] not in active_real_ids:
            sb_req(f"vl_outages?id=eq.{urllib.parse.quote(o['id'])}", "PATCH", {"status": "closed", "end_at": now_ms})

if __name__ == "__main__":
    main()
