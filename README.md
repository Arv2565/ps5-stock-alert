# PS5 stock alert (Amazon.in + Flipkart)

Checks PS5 console listings on Amazon.in and Flipkart every ~5 minutes **in the cloud
(GitHub Actions, free)** and pushes an urgent alert to your phone when one is in stock
at or below your max price. Your computer doesn't need to be on.

**On your phone you get:**
- 🚨 **Urgent alert** when a PS5 comes in stock. Tap it to open the product page.
  It repeats every 30 min while still in stock.
- ℹ️ **One quiet "still watching" ping each morning** (9 AM IST) so you know it's alive.
- ⚠️ **A warning** if a listing can't be read for ~1 hour (site blocked it, or the listing was removed).

## Setup (about 5 minutes)

### 1. Phone: install ntfy
1. Install the **ntfy** app ([iOS](https://apps.apple.com/app/ntfy/id1625396347) / [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy)).
2. Tap **+**, then subscribe to your private topic (the name in `NTFY_TOPIC`, e.g. `ps5-alert-xxxxxxxxxxxx`).
   Anyone who knows the topic name can read it, so keep it to yourself.
3. Android: open the topic's settings and allow it to bypass Do Not Disturb if you want
   restock alerts at night. iOS: allow notifications for ntfy.

### 2. GitHub: put this folder in a repo
1. Create a new **public** repository on github.com (public = unlimited free Actions minutes;
   a private repo's 2,000 free min/month runs out in about a week at this frequency).
   The code contains no secrets, since the topic name is stored as a secret.
2. Upload everything in this folder, including the hidden `.github/` folder.
3. Repo → **Settings → Secrets and variables → Actions → New repository secret**:
   `NTFY_TOPIC` = your topic name.
4. Repo → **Actions** tab → enable workflows if asked → **PS5 stock check** → **Run workflow**.
   Open the run log: you should see each listing with `OUT_OF_STOCK` / `IN_STOCK`.

From then on it runs by itself every ~5 minutes. A weekly "keepalive" empty commit
stops GitHub from pausing the schedule after 60 days of no repo activity.

## Changing what it watches

Edit `config.json` in the repo (on github.com, click the file → pencil icon):

| key | meaning |
|---|---|
| `max_price` | Ignore listings priced above this (filters reseller markups). Can be overridden per product. |
| `remind_every_minutes` | While something stays in stock, re-alert this often. |
| `daily_heartbeat_hour_ist` | Hour (IST) for the daily "still watching" ping. Set to `null` to turn it off. |
| `alert_if_failing_runs` | Warn after a listing fails to load this many runs in a row. |
| `products` | Amazon `/dp/ASIN` or Flipkart `/p/itm...` URLs to watch. |
| `flipkart_discovery` | Also searches Flipkart each run and watches any new Sony PS5 console listings. |

## Running on a Mac instead (optional)

```bash
NTFY_TOPIC=your-topic python3 ps5_stock_alert.py -v      # one check
NTFY_TOPIC=your-topic python3 ps5_stock_alert.py --test  # test alert to phone + Mac
./install.sh / ./uninstall.sh                            # every 5 min via launchd (Mac must be awake)
```
On a Mac it also shows a desktop notification and opens the product page.

## Notes
- GitHub's scheduler isn't exact: runs are every 5 min in theory, and sometimes 10–15 min apart at busy times.
- GitHub's servers are outside India. If Amazon or Flipkart start blocking them, listings show as
  `BLOCKED` in the run log and you get the ⚠️ warning. It never sends a false "in stock" alert.
- No `pip install` needed: it uses only the Python standard library and `curl`.
