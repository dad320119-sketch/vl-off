import re, json, time, urllib.request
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

def find_samples(obj, samples, parent_keys=""):
    if isinstance(obj, list):
        for x in obj:
            find_samples(x, samples, parent_keys)
    elif isinstance(obj, dict):
        txt = json.dumps(obj, ensure_ascii=False)
        if re.search(r"(?:ул\.|пер\.|пр-кт|б-р|пл\.|наб\.|ш\.|туп\.|о\.|мкр\.|пос\.)", txt):
            if len(samples) < 3 and len(txt) < 1200:
                samples.append((parent_keys, obj))
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                find_samples(v, samples, f"{parent_keys}.{k}" if parent_keys else str(k))

def main():
    sb_req("vl_outages?id=like.O_REAL_*", "DELETE")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36",
            locale="ru-RU", timezone_id="Asia/Vladivostok"
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        samples = []
        def on_resp(resp):
            try:
                if "vl.ru" in resp.url and "json" in resp.headers.get("content-type", ""):
                    data = resp.json()
                    before = len(samples)
                    find_samples(data, samples)
                    if len(samples) > before:
                        print("API_URL:", resp.url)
            except Exception:
                pass

        page.on("response", on_resp)
        page.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(3000)
        browser.close()

    for idx, (path, obj) in enumerate(samples):
        print(f"JSON_SAMPLE_{idx} [{path}]:", json.dumps(obj, ensure_ascii=False)[:600])

if __name__ == "__main__":
    main()
