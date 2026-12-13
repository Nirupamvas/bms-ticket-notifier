import json
import os
import re
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright
from main import send_email

BASE = "https://in.bookmyshow.com/movies/hyderabad/avengers-doomsday-hdr-by-barco-hyderabad/buytickets/et00526396"
STATE = Path("bms_firefox_state.json")
DATES = os.getenv("BMS_DATES", "").strip() or ",".join(f"202612{d}" for d in range(18,25))

def main():
    today = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y%m%d")
    dates = sorted(set(d.strip() for d in DATES.split(",") if d.strip() >= today))
    if not dates:
        print("No future configured dates.")
        return
    old = json.loads(STATE.read_text()) if STATE.exists() else {}
    new = dict(old)
    changes = []
    checked = 0
    with sync_playwright() as p:
        browser = p.firefox.launch()
        try:
            for date in dates:
                datetime.strptime(date, "%Y%m%d")
                page = browser.new_page()
                try:
                    response = page.goto(f"{BASE}/{date}", wait_until="domcontentloaded", timeout=45000)
                    if not response or response.status >= 400:
                        print(date, "Navigation failed; stopping further page checks without retry.", flush=True)
                        break
                    page.wait_for_timeout(3000)
                    body = page.locator("body").inner_text(timeout=15000).lower()
                    if any(x in body for x in ("access denied", "verify you are human", "captcha", "request blocked", "forbidden")):
                        print(date, "Possible access restriction; stopping further page checks.", flush=True)
                        break
                    # Only use the verified theatre section, not footer mentions.
                    match = re.search(r"(?m)^prasads multiplex: hyderabad\s*$", body)
                    if not match:
                        print(date, "unverified theatre section; preserving state")
                        continue
                    section = body[match.end():].split("unable to find what you are looking for?")[0]
                    if "unable to find what you are looking for?" not in body[match.end():]:
                        print(date, "unverified section boundary; preserving state")
                        continue
                    times = sorted(set(re.findall(r"(?m)^\s*(\d{1,2}:\d{2}\s*[ap]m)\s*\n\s*pcx hdr by barco\s*$", section)))
                    if not times:
                        print(date, "no verified matching times; preserving state")
                        continue
                    checked += 1
                    print(date, times)
                    for time in times:
                        if time not in old.get(date, []):
                            changes.append(f"{date}: {time.upper()} — PCX HDR by BARCO, Prasads Multiplex (listed; seat availability unverified). {BASE}/{date}")
                    new[date] = sorted(set(old.get(date, []) + times))
                finally:
                    page.close()
        finally:
            browser.close()
    if not checked:
        raise SystemExit("No verified showtime sections; state unchanged.")
    if changes:
        send_email("Avengers: Doomsday — newly detected showtimes", changes, [], {"name": "Avengers: Doomsday"})
    else:
        print("No new showtimes.")
    STATE.write_text(json.dumps(new, indent=2, sort_keys=True) + "\n")

if __name__ == "__main__":
    main()
