import hashlib
import json
import os
import re
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError, Error as PlaywrightError
import requests

BASE = "https://in.bookmyshow.com/movies/hyderabad/avengers-doomsday-hdr-by-barco-hyderabad/buytickets/et00526396"
STATE = Path("bms_firefox_state.json")
DATES = ",".join(f"202612{d}" for d in range(17,25))

def send_alert(changes, current):
    now = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")
    rows = []
    bullets = []
    plain = ["BMS Alert: Avengers: Doomsday", now, "", "Changes Detected:"]
    for date, time in changes:
        label = datetime.strptime(date, "%Y%m%d").strftime("%a, %d %b %Y")
        url = f"{BASE}/{date}"
        bullets.append(f"<li>NEW: {label} — {time.upper()}</li>")
        plain.append(f"{label} | {time.upper()} | {url}")
    note = "Newly listed showtimes before 5 PM IST. Seat availability is not verified."
    plain.append(note)
    plain.extend(["", "Current Showtimes:", "Prasads Multiplex, Hyderabad | PCX HDR by BARCO"])
    for date, time in current:
        label = datetime.strptime(date, "%Y%m%d").strftime("%a, %d %b %Y")
        url = f"{BASE}/{date}"
        rows.append(f'<tr><td style="padding:8px;border-bottom:1px solid #ddd">{label}</td><td style="padding:8px;border-bottom:1px solid #ddd">{time.upper()}</td><td style="padding:8px;border-bottom:1px solid #ddd"><a href="{url}">BookMyShow</a></td></tr>')
        plain.append(f"{label} | {time.upper()} | {url}")
    plain.append("This is an automated alert from BMS Ticket Notifier.")
    html = f"""<!doctype html><html><body style="margin:0;padding:24px;font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#333;background:#fff">
    <h2 style="margin:0 0 4px;font-size:18px;color:#111">BMS Alert: Avengers: Doomsday</h2>
    <p style="margin:0 0 20px;font-size:13px;color:#666">{now}</p>
    <hr style="border:none;border-top:1px solid #ddd;margin:0 0 20px">
    <h3 style="font-size:15px;margin:0 0 8px">Changes Detected</h3>
    <ul style="padding-left:20px;line-height:1.6">{"".join(bullets)}</ul>
    <h3 style="font-size:15px;margin:20px 0 8px">Current Showtimes</h3>
    <p><b>Prasads Multiplex, Hyderabad</b><br>PCX HDR by BARCO</p>
    <table style="width:100%;border-collapse:collapse;font-size:13px"><tr style="background:#f5f5f5;text-align:left"><th style="padding:8px">Date</th><th>Time (IST)</th><th>Booking</th></tr>{"".join(rows)}</table>
    <p style="font-size:12px;color:#666">{note} Only dates verified in this run are shown.</p>
    <p style="margin:24px 0 0;font-size:12px;color:#999">This is an automated alert from BMS Ticket Notifier.</p>
    </body></html>"""
    response = requests.post("https://api.resend.com/emails", headers={"Authorization": "Bearer " + os.environ["RESEND_API_KEY"], "Idempotency-Key": "bms-" + hashlib.sha256(json.dumps(changes).encode()).hexdigest()}, json={"from": os.getenv("RESEND_FROM_EMAIL") or "onboarding@resend.dev", "to": [os.environ["RESEND_TO_EMAIL"]], "subject": f"Avengers: Doomsday | {len(changes)} new PCX shows before 5 PM", "html": html, "text": "\n".join(plain)}, timeout=20)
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
    current = []
    checked = 0
    incomplete = []
    with sync_playwright() as p:
        browser = p.firefox.launch()
        try:
            for date in dates:
                datetime.strptime(date, "%Y%m%d")
                page = browser.new_page()
                try:
                    response = page.goto(f"{BASE}/{date}", wait_until="domcontentloaded", timeout=45000)
                    if response and response.status in (401, 403, 429):
                        print(date, f"Access restricted (HTTP {response.status}); stopping checks.", flush=True)
                        incomplete.append(date)
                        break
                    if response and response.status in (404, 410):
                        print(date, "date page not found; preserving state")
                        incomplete.append(date)
                        continue
                    if not response or response.status >= 400:
                        status = response.status if response else None
                        print(date, f"Navigation failed (HTTP {status}); preserving state.", flush=True)
                        incomplete.append(date)
                        if status is None or status >= 500 or status in (408, 404, 410):
                            continue
                        break
                    page.wait_for_timeout(3000)
                    body = page.locator("body").inner_text(timeout=15000).lower()
                    actual_date = page.url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
                    print(date, "Final URL:", page.url, flush=True)
                    if actual_date != date:
                        print(date, "Date mismatch; ignoring redirected showtimes.", flush=True)
                        incomplete.append(date)
                        continue
                    if any(x in body for x in ("access denied", "verify you are human", "captcha", "request blocked", "forbidden")):
                        print(date, "Possible access restriction; stopping further page checks.", flush=True)
                        incomplete.append(date)
                        break
                    # Only use the verified theatre section, not footer mentions.
                    match = re.search(r"(?m)^prasads multiplex: hyderabad\s*$", body)
                    if not match:
                        print(date, "unverified theatre section; preserving state")
                        incomplete.append(date)
                        continue
                    section = body[match.end():].split("unable to find what you are looking for?")[0]
                    if "unable to find what you are looking for?" not in body[match.end():]:
                        print(date, "unverified section boundary; preserving state")
                        incomplete.append(date)
                        continue
                    times = sorted(set(re.findall(r"(?m)^\s*(\d{1,2}:\d{2}\s*[ap]m)\s*\n\s*pcx hdr by barco\s*$", section)))
                    if not times:
                        print(date, "no verified matching times; preserving state")
                        incomplete.append(date)
                        continue
                    checked += 1
                    print(date, times)
                    times = [datetime.strptime(re.sub(r"\s*([ap]m)$", r" \1", t).upper(), "%I:%M %p").strftime("%I:%M %p").lower() for t in times]
                    times = [t for t in times if datetime.strptime(t.upper(), "%I:%M %p").hour < 17]
                    print(date, "Eligible before 5 PM:", times, flush=True)
                    times.sort(key=lambda t: datetime.strptime(t.upper(), "%I:%M %p"))
                    for time in times:
                        current.append((date, time))
                        if time not in old.get(date, []):
                            changes.append((date, time))
                    new[date] = sorted(set(old.get(date, []) + times))
                except PlaywrightTimeoutError:
                    print(date, "Page timed out; continuing to next date.", flush=True)
                    incomplete.append(date)
                except PlaywrightError as exc:
                    print(date, f"Browser error ({type(exc).__name__}); stopping checks safely.", flush=True)
                    incomplete.append(date)
                    break
                finally:
                    page.close()
        finally:
            browser.close()
    if not checked:
        raise SystemExit("No verified showtime sections; state unchanged.")
    if changes:
        send_alert(changes, current)
    else:
        print("No new showtimes.")
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(new, indent=2, sort_keys=True) + "\n")
    temporary.replace(STATE)
    print(f"Coverage: {checked}/{len(dates)} dates verified; {len(changes)} new eligible shows.", flush=True)
    if incomplete:
        print("::warning::Incomplete date coverage: " + ", ".join(incomplete), flush=True)

if __name__ == "__main__":
    main()
