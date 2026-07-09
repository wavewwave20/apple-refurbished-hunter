#!/usr/bin/env python3
"""Apple 리퍼비시 Mac 감시 봇.

https://www.apple.com/kr/shop/refurbished/mac 페이지에 내장된
window.REFURB_GRID_BOOTSTRAP JSON을 파싱해서, 램(tsMemorySize)이
MIN_MEMORY_GB 이상인 제품이 새로 올라오면 Slack 웹훅으로 알린다.

한 번 실행하고 종료하는 구조라 cron / systemd timer로 주기 실행한다.
이미 알린 제품은 state 파일(part number 기준)에 기록해 중복 알림을 막는다.

환경 변수:
  SLACK_WEBHOOK_URL  (필수) Slack incoming webhook URL
  MIN_MEMORY_GB      (선택) 기본 48
  MIN_PRICE          (선택) 최소 가격(원). 미설정 시 하한 없음
  MAX_PRICE          (선택) 최대 가격(원). 미설정 시 상한 없음
  STATE_FILE         (선택) 기본: 스크립트 옆 seen_products.json
"""

import json
import os
import re
import sys
import urllib.request

PAGE_URL = "https://www.apple.com/kr/shop/refurbished/mac"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
MIN_MEMORY_GB = int(os.environ.get("MIN_MEMORY_GB", "48"))
MIN_PRICE = int(os.environ["MIN_PRICE"]) if os.environ.get("MIN_PRICE") else None
MAX_PRICE = int(os.environ["MAX_PRICE"]) if os.environ.get("MAX_PRICE") else None
STATE_FILE = os.environ.get(
    "STATE_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen_products.json"),
)


def fetch_page():
    req = urllib.request.Request(PAGE_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def parse_tiles(html):
    m = re.search(
        r"window\.REFURB_GRID_BOOTSTRAP\s*=\s*(\{.*?\});?\s*</script>", html, re.S
    )
    if not m:
        raise RuntimeError("REFURB_GRID_BOOTSTRAP JSON을 찾지 못했습니다 (페이지 구조 변경?)")
    return json.loads(m.group(1)).get("tiles", [])


def memory_gb(tile):
    raw = tile.get("filters", {}).get("dimensions", {}).get("tsMemorySize", "")
    m = re.match(r"(\d+)gb", str(raw).lower())
    return int(m.group(1)) if m else 0


def price_krw(tile):
    raw = tile.get("price", {}).get("currentPrice", {}).get("raw_amount", "")
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return None


def in_price_range(tile):
    price = price_krw(tile)
    if price is None:
        return True  # 가격 파싱 실패 시 놓치지 않도록 통과시킨다
    if MIN_PRICE is not None and price < MIN_PRICE:
        return False
    if MAX_PRICE is not None and price > MAX_PRICE:
        return False
    return True


def load_seen():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def save_seen(seen):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False, indent=1)


def notify_slack(webhook_url, tiles):
    lines = []
    for t in tiles:
        title = t.get("title", "(제목 없음)")
        price = t.get("price", {}).get("currentPrice", {}).get("amount", "?")
        mem = memory_gb(t)
        url = "https://www.apple.com" + t.get("productDetailsUrl", "").split("?")[0]
        lines.append(f"• <{url}|{title}>\n   램 {mem}GB · {price}")
    payload = {
        "text": (
            f":apple: *리퍼비시 Mac 신규 입고 ({MIN_MEMORY_GB}GB+ 램)*\n"
            + "\n".join(lines)
        )
    }
    req = urllib.request.Request(
        webhook_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Slack 웹훅 실패: HTTP {resp.status}")


def main():
    webhook_url = os.environ.get("SLACK_WEBHOOK_URL")
    if not webhook_url:
        print("SLACK_WEBHOOK_URL 환경 변수가 없습니다.", file=sys.stderr)
        return 2

    tiles = parse_tiles(fetch_page())
    matched = [
        t for t in tiles if memory_gb(t) >= MIN_MEMORY_GB and in_price_range(t)
    ]

    seen = load_seen()
    new = [t for t in matched if t.get("partNumber") not in seen]

    if new:
        notify_slack(webhook_url, new)
        seen.update(t["partNumber"] for t in new)
        save_seen(seen)
        print(f"알림 전송: {len(new)}건")
    else:
        print(f"신규 없음 (전체 {len(tiles)}개 중 {MIN_MEMORY_GB}GB+ {len(matched)}개, 모두 기알림)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
