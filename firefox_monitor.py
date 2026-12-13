import json
import os
import re
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright
import requests

BASE = "https://in.bookmyshow.com/movies/hyderabad/avengers-doomsday-hdr-by-barco-hyderabad/buytickets/et00526396"
STATE = Path("bms_firefox_state.json")
DATES = ",".join(f"202612{d}" for d in range(17,25))

def send_alert(changes):
    now = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")
    rows = []
    plain = ["Avengers: Doomsday | Prasads Multiplex | PCX HDR by BARCO", now, ""]
    for date, time in changes:
        label = datetime.strptime(date, "%Y%m%d").strftime("%a, %d %b %Y")
        url = f"{BASE}/{date}"
        rows.append(f'<tr><td style="padding:12px">{label}</td><td style="padding:12px"><b>{time.upper()}</b></td><td style="padding:12px"><a href="{url}">BookMyShow</a></td></tr>')
        plain.append(f"{label} | {time.upper()} | {url}")
    note = "Newly listed showtimes before 5 PM IST. Seat availability is not verified."
    plain.append(note)
    html = f'<div style="font-family:Arial,sans-serif;max-width:640px"><h2>Avengers: Doomsday</h2><p>Prasads Multiplex, Hyderabad<br>PCX HDR by BARCO</p><h3>{len(changes)} new showtime(s) before 5 PM</h3><p>{now}</p><table style="border-collapse:collapse;width:100%"><tr style="background:#eee"><th>Date</th><th>Showtime (IST)</th><th>Booking</th></tr>{"".join(rows)}</table><p>{note}</p></div>'
    response = requests.post("https://api.resend.com/emails", headers={"Authorization": "Bearer " + os.environ["RESEND_API_KEY"]}, json={"from": os.getenv("RESEND_FROM_EMAIL") or "onboarding@resend.dev", "to": [os.environ["RESEND_TO_EMAIL"]], "subject": f"Avengers: Doomsday | {len(changes)} new PCX shows before 5 PM", "html": html, "text": "\n".join(plain)}, timeout=20)
    response.raise_for_status()
    print("Email sent successfully.")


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
                    if response and response.status in (404, 410):
                        print(date, "date page not found; preserving state")
                        continue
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
                    times = [t for t in times if datetime.strptime(t.upper(), "%I:%M %p").hour < 17]
                    times.sort(key=lambda t: datetime.strptime(t.upper(), "%I:%M %p"))
                    for time in times:
                        if time not in old.get(date, []):
                            changes.append((date, time))
                    new[date] = sorted(set(old.get(date, []) + times))
                finally:
                    page.close()
        finally:
            browser.close()
    if not checked:
        raise SystemExit("No verified showtime sections; state unchanged.")
    if changes:
        send_alert(changes)
    else:
        print("No new showtimes.")
    STATE.write_text(json.dumps(new, indent=2, sort_keys=True) + "\n")

if __name__ == "__main__":
    main()
