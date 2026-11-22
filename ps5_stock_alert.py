#!/usr/bin/env python3
"""
PS5 stock alert for Amazon.in and Flipkart.

Checks the product pages listed in config.json (plus any new PS5 console
listings it discovers via Flipkart search) and alerts you the moment one
flips to "in stock" at or below your max price.

Alerts: macOS notification + sound, opens the product page, and optionally
pushes to your phone via the ntfy app (ntfy.sh).

Usage:
  python3 ps5_stock_alert.py              # check once (what launchd runs)
  python3 ps5_stock_alert.py --loop 300   # keep running, check every 300s
  python3 ps5_stock_alert.py --test       # send a test alert on every channel
  python3 ps5_stock_alert.py -v           # verbose: print every product status

Only uses the Python standard library + the system `curl`.
"""
from __future__ import annotations

import argparse
import html as htmllib
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
STATE_PATH = os.path.join(HERE, "state.json")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

IN_STOCK, OUT_OF_STOCK, BLOCKED, ERROR, UNKNOWN = (
    "IN_STOCK", "OUT_OF_STOCK", "BLOCKED", "ERROR", "UNKNOWN")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def load_json(path: str, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path: str, data) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def fetch(url: str, timeout: int = 30) -> tuple[int, str]:
    """GET a page with curl (ships with macOS). Returns (http_status, html)."""
    marker = "\n__HTTP_STATUS__:"
    cmd = [
        "curl", "-sL", "--compressed", "--max-time", str(timeout),
        "-A", UA,
        "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "-H", "Accept-Language: en-IN,en;q=0.9",
        "-w", marker + "%{http_code}",
        url,
    ]
    out = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
    body = out.stdout.decode("utf-8", errors="ignore")
    if marker not in body:
        raise RuntimeError(f"curl failed (exit {out.returncode}): "
                           f"{out.stderr.decode(errors='ignore').strip()[:200]}")
    html, _, code = body.rpartition(marker)
    return int(code or 0), html


def strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def to_int_price(s: str | None) -> int | None:
    if not s:
        return None
    digits = re.sub(r"[^\d.]", "", s).split(".")[0]
    return int(digits) if digits else None


def page_title(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    t = htmllib.unescape(strip_tags(m.group(1))) if m else ""
    t = re.sub(r"\s*:\s*Amazon\.in.*$", "", t)
    t = re.sub(r"\s*Price in India.*$", "", t)
    return t[:120]


# --------------------------------------------------------------------------- #
# Site parsers -> dict(status, price, title, detail)
# --------------------------------------------------------------------------- #
def check_amazon(url: str) -> dict:
    code, html = fetch(url)
    res = {"status": UNKNOWN, "price": None, "title": page_title(html), "detail": ""}

    if ("bm-verify" in html or "validateCaptcha" in html
            or "Type the characters you see" in html or code in (429, 503)):
        res.update(status=BLOCKED, detail=f"bot check / captcha (HTTP {code})")
        return res
    if code == 404:
        res.update(status=ERROR, detail="listing not found (404)")
        return res
    if code != 200 or len(html) < 20000:
        res.update(status=ERROR, detail=f"unexpected response (HTTP {code}, {len(html)} bytes)")
        return res

    m = re.search(r'id="corePriceDisplay_desktop_feature_div".*?a-price-whole">([\d,]+)', html, re.S) \
        or re.search(r'id="corePrice_feature_div".*?a-price-whole">([\d,]+)', html, re.S)
    res["price"] = to_int_price(m.group(1)) if m else None

    m = re.search(r'<div id="availability".*?</div>', html, re.S)
    avail = strip_tags(m.group(0)) if m else ""

    has_atc = bool(re.search(r'<input[^>]+id="add-to-cart-button"', html))
    has_buy_now = 'id="buy-now-button"' in html
    oos_box = 'id="outOfStock"' in html or "Currently unavailable" in avail

    if has_atc or has_buy_now:
        res.update(status=IN_STOCK, detail=avail or "Add to Cart available")
    elif oos_box:
        res.update(status=OUT_OF_STOCK, detail="Currently unavailable")
    elif "buybox-see-all-buying-choices" in html:
        # Only third-party offers - usually marked-up resellers. Treat as in
        # stock only if under the max price (checked by the caller).
        res.update(status=IN_STOCK, detail="Only via 'See All Buying Options' (other sellers)")
    else:
        res.update(status=UNKNOWN, detail=avail or "could not find stock markers")
    return res


def check_flipkart(url: str) -> dict:
    code, html = fetch(url)
    res = {"status": UNKNOWN, "price": None, "title": page_title(html), "detail": ""}

    if code in (403, 429, 503):
        res.update(status=BLOCKED, detail=f"HTTP {code}")
        return res
    if code != 200:
        res.update(status=ERROR, detail=f"HTTP {code}")
        return res
    m = re.search(r'"availabilityStatus"\s*:\s*"(\w+)"', html)
    av_status = m.group(1) if m else ""
    m = re.search(r'"availability"\s*:\s*"[^"]*schema\.org(?:/|\\u002f)(\w+)"', html)
    schema_av = m.group(1) if m else ""

    text = strip_tags(re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S))
    if not (av_status or schema_av) and ("Something went wrong" in text or len(text) < 600):
        # Flipkart shows "Something went wrong! E002" for dead/delisted items
        res.update(status=ERROR, detail="error page (E002) - listing may be delisted")
        return res

    m = re.search(r'"offers"\s*:\s*\{[^{}]*?"price"\s*:\s*"?([\d.]+)', html) \
        or re.search(r'"finalPrice"\s*:\s*\{[^{}]*?"value"\s*:\s*(\d+)', html)
    res["price"] = to_int_price(m.group(1)) if m else None

    text_oos = bool(re.search(r"\b(Sold Out|Coming Soon|Currently Unavailable)\b", text, re.I))

    if av_status == "IN_STOCK" or schema_av == "InStock":
        res.update(status=IN_STOCK, detail=f"{av_status or schema_av}")
    elif av_status or schema_av:
        res.update(status=OUT_OF_STOCK, detail=f"{av_status or schema_av}")
    elif text_oos or "Notify Me" in text:
        res.update(status=OUT_OF_STOCK, detail="Sold out / Notify Me")
    elif re.search(r"\b(Buy Now|Add to cart)\b", text, re.I):
        res.update(status=IN_STOCK, detail="Buy Now visible")
    else:
        res.update(status=UNKNOWN, detail="could not find stock markers")
    return res


def discover_flipkart(query: str, include: str, exclude: str, limit: int) -> list[dict]:
    """Find PS5 console listings via Flipkart search so new listings get watched too."""
    url = "https://www.flipkart.com/search?" + urllib.parse.urlencode({"q": query})
    code, html = fetch(url)
    if code != 200:
        log(f"  Flipkart discovery: HTTP {code}, skipping")
        return []
    found, seen = [], set()
    for slug, itm in re.findall(r'href="/([a-z0-9-]+)/p/(itm[0-9a-f]+)', html):
        if itm in seen:
            continue
        seen.add(itm)
        if re.search(include, slug) and not re.search(exclude, slug):
            found.append({
                "name": slug.replace("-", " ").title()[:80],
                "url": f"https://www.flipkart.com/{slug}/p/{itm}",
                "site": "flipkart",
                "discovered": True,
            })
        if len(found) >= limit:
            break
    return found


CHECKERS = {"amazon": check_amazon, "flipkart": check_flipkart}


def site_of(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc
    if "amazon." in host:
        return "amazon"
    if "flipkart." in host:
        return "flipkart"
    raise ValueError(f"Unsupported site: {url}")


def canon(url: str) -> str:
    """Stable key for a product URL (drops tracking params)."""
    p = urllib.parse.urlparse(url)
    m = re.search(r"/dp/([A-Z0-9]{10})", p.path)
    if m:
        return f"amazon:{m.group(1)}"
    m = re.search(r"/p/(itm[0-9a-f]+)", p.path)
    if m:
        return f"flipkart:{m.group(1)}"
    return url


# --------------------------------------------------------------------------- #
# Notifications
# --------------------------------------------------------------------------- #
def _osa_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def notify(cfg: dict, title: str, message: str, url: str | None = None,
           urgent: bool = True) -> None:
    n = cfg.get("notifications", {})

    if n.get("macos", True) and sys.platform == "darwin":
        sound = n.get("macos_sound", "Glass") if urgent else ""
        script = f'display notification "{_osa_escape(message)}" with title "{_osa_escape(title)}"'
        if sound:
            script += f' sound name "{_osa_escape(sound)}"'
        subprocess.run(["osascript", "-e", script], capture_output=True)
        if urgent and n.get("speak", False):
            subprocess.Popen(["say", "PS5 is in stock!"])
        if urgent and url and n.get("open_browser", True):
            subprocess.run(["open", url], capture_output=True)

    # Environment variables (e.g. GitHub Actions secrets) override config.json
    topic = (os.environ.get("NTFY_TOPIC") or n.get("ntfy_topic") or "").strip()
    if topic:
        server = (os.environ.get("NTFY_SERVER") or n.get("ntfy_server")
                  or "https://ntfy.sh").rstrip("/")
        req = urllib.request.Request(
            f"{server}/{urllib.parse.quote(topic)}",
            data=message.encode("utf-8"),
            headers={
                # HTTP headers must be latin-1; strip anything else (e.g. ₹)
                "Title": title.encode("ascii", "ignore").decode(),
                "Priority": "urgent" if urgent else "low",
                "Tags": "video_game,rotating_light" if urgent else "information_source",
                **({"Click": url} if url else {}),
            },
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=15).read()
        except Exception as e:  # noqa: BLE001
            log(f"  ntfy push failed: {e}")


# --------------------------------------------------------------------------- #
# Main check
# --------------------------------------------------------------------------- #
def run_once(cfg: dict, verbose: bool = False) -> None:
    state = load_json(STATE_PATH, {"products": {}})
    pstate = state.setdefault("products", {})
    default_max = cfg.get("max_price")
    remind_s = int(cfg.get("remind_every_minutes", 30)) * 60
    fail_alert_after = int(cfg.get("alert_if_failing_runs", 12))

    # PS5_SITES=flipkart limits a run to some sites (Amazon blocks GitHub's servers)
    sites = {s.strip() for s in os.environ.get("PS5_SITES", "amazon,flipkart").split(",") if s.strip()}

    products = []
    for p in cfg.get("products", []):
        if p.get("enabled", True) and site_of(p["url"]) in sites:
            products.append({**p, "site": site_of(p["url"])})

    disc = cfg.get("flipkart_discovery", {})
    if disc.get("enabled", True) and "flipkart" in sites:
        try:
            known = {canon(p["url"]) for p in products}
            for d in discover_flipkart(
                disc.get("query", "ps5 console"),
                disc.get("include_regex", r"^sony-.*(ps5|playstation-?5).*console"),
                disc.get("exclude_regex", r"controller|dualsense|cover|stand|skin|portal|drive|game-"),
                int(disc.get("max_listings", 8)),
            ):
                if canon(d["url"]) not in known:
                    products.append(d)
                    known.add(canon(d["url"]))
        except Exception as e:  # noqa: BLE001
            log(f"  Flipkart discovery failed: {e}")

    random.shuffle(products)
    now = time.time()
    summary = {IN_STOCK: 0, OUT_OF_STOCK: 0, BLOCKED: 0, ERROR: 0, UNKNOWN: 0}

    for i, p in enumerate(products):
        if i:
            time.sleep(random.uniform(2.0, 5.0))  # be polite, don't hammer the sites
        key = canon(p["url"])
        try:
            r = CHECKERS[p["site"]](p["url"])
        except Exception as e:  # noqa: BLE001
            r = {"status": ERROR, "price": None, "title": "", "detail": str(e)[:200]}

        name = p.get("name") or r.get("title") or key
        max_price = p.get("max_price", default_max)
        price = r.get("price")
        status = r["status"]

        # Ignore scalper pricing
        if status == IN_STOCK and max_price and price and price > max_price:
            r["detail"] += f" (price ₹{price:,} > max ₹{max_price:,}, ignored)"
            status = OUT_OF_STOCK

        summary[status] += 1
        prev = pstate.get(key, {})
        price_s = f"₹{price:,}" if price else "₹?"
        line = f"{p['site']:8} {status:12} {price_s:>9}  {name[:60]}  [{r['detail']}]"
        if verbose or status in (IN_STOCK, UNKNOWN):
            log(line)

        entry = {
            "name": name, "url": p["url"], "site": p["site"], "status": status,
            "price": price, "detail": r["detail"], "checked_at": now,
            "last_alert_at": prev.get("last_alert_at", 0),
            "in_stock_since": prev.get("in_stock_since"),
            "fail_count": 0,
        }

        if status == IN_STOCK:
            if prev.get("status") != IN_STOCK:
                entry["in_stock_since"] = now
            if prev.get("status") != IN_STOCK or now - prev.get("last_alert_at", 0) >= remind_s:
                site = "Amazon.in" if p["site"] == "amazon" else "Flipkart"
                notify(cfg, f"🎮 PS5 IN STOCK on {site}!",
                       f"{name} - {price_s}. {r['detail']}"[:230], url=p["url"])
                entry["last_alert_at"] = now
                log(f"  ALERT sent for {name}")
        else:
            entry["in_stock_since"] = None
            if status in (BLOCKED, ERROR):
                # keep the last good status so a blip doesn't count as a restock
                entry["status"] = prev.get("status", status)
                entry["fail_count"] = prev.get("fail_count", 0) + 1
                if (entry["fail_count"] == fail_alert_after
                        and not p.get("discovered")):
                    notify(cfg, "PS5 checker: can't read a page",
                           f"{name}: {r['detail']} for {fail_alert_after} runs in a row. "
                           "Check the URL in config.json.", url=p["url"], urgent=False)
        pstate[key] = entry

    summary_line = ("checked {n} listings: {i} in stock, {o} out of stock, {b} blocked, "
                    "{e} errors, {u} unknown").format(
        n=len(products), i=summary[IN_STOCK], o=summary[OUT_OF_STOCK],
        b=summary[BLOCKED], e=summary[ERROR], u=summary[UNKNOWN])

    # Once-a-day "still alive" ping (low priority, silent) so you know it's running
    hb_hour = cfg.get("daily_heartbeat_hour_ist")
    if hb_hour is not None:
        ist = datetime.now(timezone(timedelta(hours=5, minutes=30)))
        today = ist.strftime("%Y-%m-%d")
        if ist.hour >= int(hb_hour) and state.get("last_heartbeat") != today:
            notify(cfg, "PS5 checker: still watching", summary_line, urgent=False)
            state["last_heartbeat"] = today

    state["last_run"] = now
    save_json(STATE_PATH, state)
    log(summary_line)


def main() -> None:
    ap = argparse.ArgumentParser(description="PS5 stock alert for Amazon.in / Flipkart")
    ap.add_argument("--loop", type=int, metavar="SECONDS",
                    help="keep running and check every N seconds (min 120)")
    ap.add_argument("--test", action="store_true", help="send a test notification and exit")
    ap.add_argument("-v", "--verbose", action="store_true", help="print status of every listing")
    args = ap.parse_args()

    cfg = load_json(CONFIG_PATH, None)
    if cfg is None:
        sys.exit(f"Missing or invalid {CONFIG_PATH}")

    if args.test:
        notify(cfg, "🎮 PS5 stock alert test",
               "If you can see this, alerts are working.",
               url="https://www.amazon.in/dp/B0GNMKL3VP", urgent=True)
        log("test notification sent")
        return

    if args.loop:
        interval = max(120, args.loop)
        log(f"looping every ~{interval}s (Ctrl+C to stop)")
        while True:
            try:
                run_once(cfg, args.verbose)
            except Exception as e:  # noqa: BLE001
                log(f"run failed: {e}")
            time.sleep(interval + random.uniform(-15, 15))
            cfg = load_json(CONFIG_PATH, cfg)  # pick up config edits live
    else:
        run_once(cfg, args.verbose)


if __name__ == "__main__":
    main()
