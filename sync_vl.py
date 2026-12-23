import json, urllib.request
from playwright.sync_api import sync_playwright

BASE_VL = "https://www." + "vl.ru"

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36",
            locale="ru-RU", timezone_id="Asia/Vladivostok"
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        urls = []
        def on_r(r):
            if "vl.ru/off/" in r.url and not r.url.endswith((".js", ".css", ".png", ".svg", ".woff2", ".jpg")):
                urls.append(r.url)
        page.on("response", on_r)

        page.goto(BASE_VL + "/off/", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(1500)

        inp = page.locator("input[type='text'], input[placeholder*='адрес' i]").first
        if inp.count() > 0:
            inp.fill("Монтажная 13")
            page.wait_for_timeout(1500)
            sug = page.locator("a[href*='/off/house/'], li:has-text('Монтажная'), div:has-text('Монтажная ул., 13')").last
            if sug.count() > 0:
                sug.click()
                page.wait_for_timeout(2500)

        print("CUR_URL:", page.url)
        print("HOUSE_URLS:", list(dict.fromkeys(urls)))
        print("HOUSE_TXT:", repr(page.evaluate("() => (document.body.innerText || '').slice(0, 700)")))
        browser.close()

if __name__ == "__main__":
    main()
