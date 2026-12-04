"""One off check of which free data sources answer from GitHub's runners (research)."""
import requests
URLS = ["https://www.sec.gov/files/company_tickers.json", "https://data.sec.gov/submissions/CIK0000320193.json",
        "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"]
UAS = ["alpaca-bot research joanchillon@users.noreply.github.com", "Joan Chillon joanchillon@users.noreply.github.com",
       "Mozilla/5.0 (research; contact joanchillon@users.noreply.github.com)"]
for u in URLS:
    for ua in UAS:
        try:
            r = requests.get(u, headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}, timeout=30)
            print(r.status_code, len(r.content), ua[:30], u, r.text[:120].replace("\n", " "), flush=True)
        except Exception as e:
            print("ERR", u, e)
j = requests.get(URLS[1], headers={"User-Agent": UAS[1]}, timeout=30)
try:
    rec = j.json()["filings"]["recent"]
    print([a for a, f, i in zip(rec["acceptanceDateTime"], rec["form"], rec["items"]) if "2.02" in i][:8])
except Exception as e:
    print("parse", e)
