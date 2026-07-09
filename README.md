# apple-refurbished-hunter

Apple 한국 리퍼비시 Mac 페이지([https://www.apple.com/kr/shop/refurbished/mac)를](https://www.apple.com/kr/shop/refurbished/mac)를) 25분마다 확인해서, 램/가격 조건에 맞는 제품이 새로 올라오면 Slack으로 알리는 봇입니다. 페이지에 내장된 `window.REFURB_GRID_BOOTSTRAP` JSON을 파싱하므로 브라우저 렌더링 없이 HTTP 요청 한 번으로 동작합니다.

두 가지 실행 모드가 있습니다.

## 모드 A — 봇 모드 (권장, Slack에서 설정 변경 가능)

`bot.py`가 상주 데몬으로 돌면서 주기 확인과 Slack 명령 수신을 모두 처리합니다. 봇에게 멘션하거나 DM으로 다음 명령을 보낼 수 있습니다: `설정`(현재 설정 보기), `램 64`(최소 램 변경), `가격 100만~300만`(가격 범위, `가격 ~250만`·`가격 150만~`·`가격 해제`도 가능), `확인`(즉시 확인), `도움말`.

### Slack 앱 만들기

1. [https://api.slack.com/apps](https://api.slack.com/apps) → Create New App → From scratch
2. **Socket Mode** 활성화 → App-Level Token 생성 (scope `connections:write`) → `xapp-...` 토큰 확보
3. **OAuth &amp; Permissions** → Bot Token Scopes에 `chat:write`, `app_mentions:read`, `im:history` 추가 → Install to Workspace → `xoxb-...` 토큰 확보
4. **Event Subscriptions** → Subscribe to bot events에 `app_mention`, `message.im` 추가
5. 알림 받을 채널에 봇 초대 (`/invite @봇이름`), 채널 ID 확인

토큰은 절대 저장소에 커밋하지 말고 `.env`에만 둡니다.

### Docker 배포 (권장)

```bash
cp .env.example .env   # 토큰/채널 채우기
docker compose up -d --build
docker compose logs -f   # 로그 확인
```

설정(`config.json`)과 알림 이력(`seen_products.json`)은 `./data/`에 볼륨 마운트되어 컨테이너를 재빌드해도 유지됩니다.

### 리눅스 직접 배포 (systemd)

```bash
sudo mkdir -p /opt/apple-refurbished-hunter
sudo cp bot.py refurb_watcher.py requirements.txt /opt/apple-refurbished-hunter/
cd /opt/apple-refurbished-hunter
sudo python3 -m venv venv && sudo venv/bin/pip install -r requirements.txt
sudo cp .env.example .env   # 토큰/채널 채우기
sudo cp refurb-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now refurb-bot.service
journalctl -u refurb-bot -f   # 로그 확인
```

## 모드 B — 단순 모드 (웹훅 + 타이머, Slack 앱 불필요)

Slack incoming webhook URL만 있으면 됩니다. 설정은 환경 변수로만 바꿉니다 (`MIN_MEMORY_GB`, `MIN_PRICE`, `MAX_PRICE`, 원 단위).

```bash
sudo cp refurb_watcher.py /opt/apple-refurbished-hunter/
sudo cp .env.example /opt/apple-refurbished-hunter/.env   # SLACK_WEBHOOK_URL 주석 해제
sudo cp refurb-watcher.service refurb-watcher.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now refurb-watcher.timer
```

cron을 선호하면 타이머 대신:

```cron
*/25 * * * * cd /opt/apple-refurbished-hunter && set -a && . ./.env && set +a && /usr/bin/python3 refurb_watcher.py >> watcher.log 2>&1
```

## 상태 파일

`seen_products.json`에 이미 알린 제품(part number)이 기록되어 재입고 시 중복 알림을 막습니다. 봇 모드의 설정 변경은 `config.json`에 저장되며 재시작해도 유지됩니다. 처음부터 다시 알림받으려면 `seen_products.json`을 삭제하면 됩니다.