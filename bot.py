#!/usr/bin/env python3
"""Apple 리퍼비시 Mac 감시 Slack 봇 (Socket Mode 상주 데몬).

- CHECK_INTERVAL_MIN(기본 25분)마다 리퍼 페이지를 확인하고,
  램/가격 조건에 맞는 신규 제품을 SLACK_CHANNEL로 알린다.
- 채널 멘션 또는 DM으로 램/가격 조건을 바꿀 수 있다:
    설정                현재 설정 보기
    램 64               최소 램 64GB로 설정
    가격 100만~300만     가격 범위 설정 ("만" 단위 지원, 원 단위 숫자도 가능)
    가격 ~250만          상한만 설정
    가격 150만~          하한만 설정
    가격 해제            가격 필터 제거
    확인                지금 바로 확인
    도움말              명령 안내

환경 변수:
  SLACK_BOT_TOKEN    (필수) xoxb- 봇 토큰
  SLACK_APP_TOKEN    (필수) xapp- 앱 레벨 토큰 (Socket Mode)
  SLACK_CHANNEL      (필수) 알림 보낼 채널 ID 또는 #채널명
  CHECK_INTERVAL_MIN (선택) 기본 25
  MIN_MEMORY_GB      (선택) 초기 기본값 48 (Slack 명령으로 변경 시 config.json에 저장)

설정은 스크립트 옆 config.json에, 알림 이력은 seen_products.json에 저장된다.
"""

import json
import os
import re
import sys
import threading

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

import refurb_watcher as watcher

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.environ.get("CONFIG_FILE", os.path.join(BASE_DIR, "config.json"))
CHECK_INTERVAL_SEC = int(os.environ.get("CHECK_INTERVAL_MIN", "25")) * 60
CHANNEL = os.environ["SLACK_CHANNEL"]

_lock = threading.Lock()


def load_config():
    defaults = {
        "min_memory_gb": int(os.environ.get("MIN_MEMORY_GB", "48")),
        "min_price": None,
        "max_price": None,
    }
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            defaults.update(json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return defaults


def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)


def fmt_price(v):
    return f"₩{v:,}" if v is not None else "제한 없음"


def config_summary(cfg):
    return (
        f"현재 설정 — 램 {cfg['min_memory_gb']}GB 이상, "
        f"가격 {fmt_price(cfg['min_price'])} ~ {fmt_price(cfg['max_price'])}, "
        f"확인 주기 {CHECK_INTERVAL_SEC // 60}분"
    )


def parse_won(text):
    """'300만', '2,990,000', '299만원' 같은 표현을 원 단위 정수로."""
    text = text.replace(",", "").replace("원", "").strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(만)?", text)
    if not m:
        return None
    value = float(m.group(1))
    if m.group(2):
        value *= 10_000
    return int(value)


def matches(tile, cfg):
    if watcher.memory_gb(tile) < cfg["min_memory_gb"]:
        return False
    price = watcher.price_krw(tile)
    if price is None:
        return True  # 가격 파싱 실패 시 놓치지 않도록 통과
    if cfg["min_price"] is not None and price < cfg["min_price"]:
        return False
    if cfg["max_price"] is not None and price > cfg["max_price"]:
        return False
    return True


def tile_line(tile):
    title = tile.get("title", "(제목 없음)")
    price = tile.get("price", {}).get("currentPrice", {}).get("amount", "?")
    mem = watcher.memory_gb(tile)
    url = "https://www.apple.com" + tile.get("productDetailsUrl", "").split("?")[0]
    return f"• <{url}|{title}>\n   램 {mem}GB · {price}"


def check_once(client, announce_empty=False):
    """페이지 확인 후 신규 매칭 제품을 채널에 알림. 반환: 상태 메시지."""
    with _lock:
        cfg = load_config()
        try:
            tiles = watcher.parse_tiles(watcher.fetch_page())
        except Exception as e:
            print(f"확인 실패: {e}", file=sys.stderr)
            return f"확인 실패: {e}"

        matched = [t for t in tiles if matches(t, cfg)]
        seen = watcher.load_seen()
        new = [t for t in matched if t.get("partNumber") not in seen]

        if new:
            client.chat_postMessage(
                channel=CHANNEL,
                text=(
                    f":apple: *리퍼비시 Mac 신규 입고 (램 {cfg['min_memory_gb']}GB+)*\n"
                    + "\n".join(tile_line(t) for t in new)
                ),
            )
            seen.update(t["partNumber"] for t in new)
            watcher.save_seen(seen)
        status = (
            f"전체 {len(tiles)}개 중 조건 일치 {len(matched)}개, 신규 알림 {len(new)}건"
        )
        print(status)
        if announce_empty and not new:
            return f"신규 없음 ({status})\n{config_summary(cfg)}"
        return status


def poll_loop(client):
    while True:
        check_once(client)
        threading.Event().wait(CHECK_INTERVAL_SEC)


HELP_TEXT = (
    "*사용법*\n"
    "`설정` — 현재 설정 보기\n"
    "`램 64` — 최소 램 설정 (GB)\n"
    "`가격 100만~300만` — 가격 범위 설정 (`가격 ~250만`, `가격 150만~` 도 가능)\n"
    "`가격 해제` — 가격 필터 제거\n"
    "`확인` — 지금 바로 페이지 확인\n"
)


def handle_command(text, client):
    text = re.sub(r"<@[A-Z0-9]+>", "", text).strip()  # 멘션 제거

    if text == "" or text in ("안녕", "하이", "hi", "hello"):
        return (
            ":wave: 안녕하세요! Apple 리퍼비시 Mac 헌터입니다.\n"
            f"{CHECK_INTERVAL_SEC // 60}분마다 "
            "<https://www.apple.com/kr/shop/refurbished/mac|리퍼비시 스토어>를 확인해서 "
            "조건에 맞는 제품이 새로 올라오면 알려드려요.\n"
            f"{config_summary(load_config())}\n\n"
            f"{HELP_TEXT}"
        )

    if text in ("도움말", "help", "?"):
        return HELP_TEXT

    if text in ("설정", "상태"):
        return config_summary(load_config())

    if text == "확인":
        return check_once(client, announce_empty=True)

    m = re.fullmatch(r"램\s*(\d+)\s*(?:gb)?", text, re.I)
    if m:
        cfg = load_config()
        cfg["min_memory_gb"] = int(m.group(1))
        save_config(cfg)
        return f"최소 램을 {cfg['min_memory_gb']}GB로 설정했습니다.\n{config_summary(cfg)}"

    if text in ("가격 해제", "가격해제"):
        cfg = load_config()
        cfg["min_price"] = cfg["max_price"] = None
        save_config(cfg)
        return f"가격 필터를 해제했습니다.\n{config_summary(cfg)}"

    m = re.fullmatch(r"가격\s*(\S*)\s*[~\-]\s*(\S*)", text)
    if m:
        lo = parse_won(m.group(1)) if m.group(1) else None
        hi = parse_won(m.group(2)) if m.group(2) else None
        if (m.group(1) and lo is None) or (m.group(2) and hi is None):
            return "가격을 이해하지 못했습니다. 예: `가격 100만~300만`, `가격 ~2500000`"
        if lo is not None and hi is not None and lo > hi:
            return "최소 가격이 최대 가격보다 큽니다."
        cfg = load_config()
        cfg["min_price"], cfg["max_price"] = lo, hi
        save_config(cfg)
        return f"가격 범위를 설정했습니다.\n{config_summary(cfg)}"

    return f"명령을 이해하지 못했습니다.\n{HELP_TEXT}"


app = App(token=os.environ["SLACK_BOT_TOKEN"])


@app.event("app_mention")
def on_mention(event, say, client):
    say(handle_command(event.get("text", ""), client))


@app.event("message")
def on_message(event, say, client):
    # DM만 처리 (봇 자신의 메시지/채널 일반 메시지는 무시)
    if event.get("channel_type") == "im" and not event.get("bot_id"):
        say(handle_command(event.get("text", ""), client))


def main():
    import logging

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    print(f"시작 — {config_summary(load_config())}")
    threading.Thread(target=poll_loop, args=(app.client,), daemon=True).start()
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()
