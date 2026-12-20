# M7 · At home

> 🖥️ **라이브 데모 (샘플 데이터):** https://gunnerhugh.github.io/m7-dashboard/  

### 공개 사이트 (실데이터 · 30분 자동 갱신)
- https://gunnerhugh.github.io/m7-dashboard/ 는 GitHub Actions(`.github/workflows/public-data.yml`)가 **30분마다** 날씨·스포츠·전시·클럽 로고를 새로 수집해 배포합니다(GitHub 사정으로 몇 분 늦을 수 있음).
- 스포츠 구독 주소는 저장소 비밀값 `SPORTS_CALENDARS`(JSON 배열, `config.json`의 `sports_calendars`와 같은 형식)에만 있고 코드·사이트에는 없습니다. 서울 열린데이터 개인 키가 있으면 비밀값 `SEOUL_API_KEY`로 넣으세요.
- **개인 캘린더는 공개 사이트에 올리지 않습니다.** HOME 화면은 예시 데이터이며 실제 기기를 제어하지 않습니다. 샘플 화면은 `?demo=1`.
- 비밀값 갱신: `python3 -c "import json;print(json.dumps(json.load(open('config.json'))['sports_calendars'],ensure_ascii=False))" | gh secret set SPORTS_CALENDARS`
> GitHub Pages에서는 자동으로 PUBLIC DEMO 모드가 켜져 예시 데이터만 표시하며 실제 기기는 제어하지 않습니다. 실제 운용은 아래처럼 Mac mini에서 `./start.sh`로 실행합니다(`http://127.0.0.1:8000`).

구형 Intel Mac mini + Samsung M7용 로컬 대시보드입니다. 프론트엔드는 `index.html` 하나, 백엔드는 Python 표준 라이브러리뿐입니다. React/Node/Electron/Docker/npm/pip 설치가 필요하지 않습니다. 로컬 시스템 글꼴을 사용하며 외부 이미지·폰트·JS 라이브러리를 불러오지 않습니다.

## 처음 실행

Python **3.9 이상**과 해당 macOS에서 실행 가능한 Chrome이 필요합니다. macOS에 Python 3가 반드시 기본 제공되는 것은 아닙니다. Python 런타임이 없다면 먼저 설치해야 하며, 추가 Python 패키지는 설치하지 않습니다. macOS 시스템 IANA 시간대 DB를 사용합니다.

저장소를 Mac의 로컬 폴더(클라우드 동기화 폴더 제외 권장)에 받고 터미널에서 실행합니다.

```bash
git clone https://github.com/GunnerHugh/m7-dashboard.git
cd m7-dashboard
cp config.example.json config.json
chmod 600 config.json
# 텍스트 편집기로 config.json을 수정한 뒤:
chmod +x start.sh
./start.sh
```

`start.sh`는 config.json이 없으면 예제 설정을 복사합니다. 토큰이 빈 상태에서는 HOME을 Mock으로 체험할 수 있습니다. 기상 수집 전에는 빈 상태 안내와 로컬 샘플 전시가 표시됩니다. 실제 일정이나 날씨를 샘플 값으로 속여 표시하지 않습니다. Finder 원클릭이 필요하면 `cp start.sh start.command && chmod +x start.command` 후 같은 폴더의 `start.command`를 실행하세요.

Chrome 경로가 다르면 `CHROME_BIN="/경로/Google Chrome" ./start.sh`, Python이 별도 경로라면 `PYTHON_BIN="/경로/python3" ./start.sh`로 지정합니다. 시스템 Chrome과 분리된 `.run/chrome-profile`을 사용합니다.

수동 실행 / 문제 진단:

```bash
python3 fetch_data.py          # 한 번 수집; 실패 시 종료 코드 1
python3 fetch_data.py --loop   # 기본 900초 주기
python3 server.py             # 별도 터미널
# Chrome에서 http://127.0.0.1:8000 열기
python3 -m unittest discover -s tests -v
```

`python3 -m http.server`는 사용하지 마세요. 이 프로젝트 서버는 정적 파일을 허용 목록으로 제한하여 `config.json`, Python 소스와 로그를 제공하지 않습니다.

## 바로 쓰는 기능 (v1.2)

- **캘린더 바로 연결:** 상단 `APPLE CALENDAR` 배지 또는 캘린더 카드의 `＋ 캘린더 연결`을 누르면 연결 창이 열립니다. iPhone/Mac 캘린더에서 **공개 캘린더 링크**(webcal://…)를 복사해 붙여 넣고 `연결하기`를 누르면 주소를 검사한 뒤 `config.json`에 저장하고 즉시 일정을 불러옵니다. 스포츠·팀 구독 주소(.ics)는 종류를 `스포츠 경기`로 고릅니다. 연결된 목록에서 `연결 해제`(두 번 누름)도 할 수 있습니다. 화면과 API 응답에는 주소 전체가 아닌 호스트명만 표시됩니다.
- **두 지역 날씨:** 기본 `구로구 개봉동`·`수원 광교`. 지역마다 현재 기온·어제 대비·체감·강수확률, 어제/오늘 24시간 곡선, **지금부터 3시간 간격 6개 시간대** 예보를 보여 줍니다. `config.json`의 `weather_locations`에서 이름·좌표를 바꿀 수 있습니다.
- **실시간 갱신:** 수집기는 날씨를 `weather_refresh_seconds`(기본 300초)마다, 캘린더·전시는 `refresh_seconds`(기본 900초)마다 가져옵니다. 화면은 60초마다 새 데이터를 확인합니다. Open-Meteo 현재값 자체는 15분 단위 모델 값입니다.
- **눌러서 업데이트:** 상단 날씨 요약 배지나 날씨 카드의 `↻ 업데이트`를 누르면 서버가 즉시 날씨를 다시 받아 화면을 갱신합니다(15초 내 연타는 직전 결과 재사용).
- **최근 미술 전시 (실데이터):** [서울 열린데이터광장](https://data.seoul.go.kr) `culturalEventInfo`(분류 `전시/미술`)에서 현재 진행 중인 전시(기간 6일 이상, 종료 전, 7일 내 개막 포함)를 최근 개막순으로 4건 표시합니다. 포스터는 `thumbs/`에 작은 JPEG로 저장해(macOS `sips`) 로컬로 보여 줍니다. 기본 `sample` 키는 **최대 5건만** 조회되어 조건에 맞는 전시가 3건 이하일 수 있습니다. 데이터광장 회원가입 → **인증키 신청**(무료, 즉시)으로 받은 키를 `config.json`의 `seoul_api_key`에 넣으면 최대 300건 중에서 고릅니다. API가 실패하면 직전 목록을 유지하고, 결과가 없으면 `exhibitions.json` 샘플로 돌아갑니다(`exhibition_source: "local"`로 샘플 고정 가능).
- **클럽 로고 자동 수집:** 다가오는 경기의 팀명으로 [TheSportsDB](https://www.thesportsdb.com) 무료 API(키 `123`)를 조회해 **배경이 투명한 PNG 엠블럼**을 `logos/t-*.png`로 받아 둡니다. 팀명이 정확히 일치할 때만 사용하고(오매칭 방지), 못 찾은 팀은 7일 뒤 재시도하며 그동안 컬러 이니셜 배지를 표시합니다. 무료 한도(분당 30회) 때문에 한 번에 8팀씩 천천히 채웁니다. 로고는 각 구단의 상표이므로 공개 저장소에는 포함하지 않습니다(.gitignore).
- **리그 이름 표시:** 스포츠 행의 왼쪽 배지는 구독 캘린더 이름이 아니라 경기의 **대회명**입니다(LA LIGA, PREMIER LEAGUE, SERIE A, BUNDESLIGA, CHAMPIONS LEAGUE, COPA DEL REY 등). 일정 제목·설명에서 찾고, 없으면 `sports_calendars[].league` 기본값을 씁니다. 여러 피드에 같은 경기가 있으면 한 번만 표시합니다.
- **유리 블러 기본 ON:** 투명한 유리판 + 22px 프로스트 블러 + 상단 반사광 + 밝은 테두리로 실제 유리 질감을 냅니다. 카드 뒤 정적 컬러 블롭이 비쳐 보이도록 했습니다. 구형 Intel GPU에서 팬 소음이 커지면 화면 하단 `유리 블러 ON`을 눌러 끄세요(선택은 브라우저에 저장).

## 화면과 수집

- **커서 자동 숨김:** 대시보드·HOME·야간 시계 모두에서 마우스 움직임이 60초 없으면 커서를 숨깁니다. 마우스를 다시 움직이면 즉시 나타나고 60초를 다시 셉니다. 버튼 위의 손 모양 커서도 숨겨지며, 클릭 기능은 유지됩니다. 웹페이지 내부에 적용되므로 키오스크 밖의 브라우저 주소창이나 운영체제 커서는 제어하지 않습니다.
- **야간 시계 모드:** 매일 KST **22:00~05:59**에는 검은 배경(`#000`)에 어두운 회색(`#303030`)의 `HH:MM` 시계만 표시하고, **06:00**에 대시보드로 돌아옵니다. 기존 Auto/Light/Dark 테마와 별도로 동작합니다.
- **시계를 눌러 전환:** 대시보드의 시계를 누르면 야간 모드로, 야간 시계를 누르면 대시보드로 전환됩니다. 키보드 Tab → Enter/Space도 가능합니다. 낮에도 수동 진입할 수 있습니다. 수동 선택은 다음 06:00 또는 22:00까지 유지하며, 그 경계에서 자동 시간표를 다시 적용합니다. 자정을 지나도 수동 선택은 유지되고, 저장 공간이 허용되면 새로고침 후에도 유지됩니다.
- 야간 모드에서는 초를 표시하지 않고 분마다 시계를 갱신합니다. 브라우저의 데이터·홈 상태 주기 조회를 쉬며 5분마다 시계를 1~2px 이동합니다. 모드 종료 시 데이터를 다시 읽습니다. Python 수집기와 caffeinate는 계속 실행됩니다. 이는 화면 표시·브라우저 작업량을 줄이는 모드이며, 모니터 백라이트 밝기나 하드웨어 절전 설정 자체를 변경하지는 않습니다.
- KST 07:00~18:59 Light, 나머지 Dark. Auto/Light/Dark 선택은 브라우저에 저장됩니다. 시스템 시간대와 무관하게 KST를 사용합니다.
- CSS 반투명 그라데이션·정적 배경·상단 1px 하이라이트로 유리를 표현합니다. 유리 블러 기본 ON(22px), 하단 토글로 끌 수 있습니다. 애니메이션/WebGL/외부 폰트 없음. 시계만 매초 갱신하며 화면을 숨기면 폴링을 쉬고 복귀할 때 재개합니다.
- 날씨 기본 위치는 **구로구 개봉동(37.4936, 126.8556)**과 **수원 광교(37.2885, 127.0512)** 근삿값입니다. `weather_locations`에서 바꿀 수 있습니다. Open-Meteo `past_days=1`, KST, 섭씨를 사용합니다. 어제 대비는 **오늘과 어제 동일 정시의 모델 기온** 차이입니다. 그래프의 과거값은 관측소 실측이라고 보장하지 않는 모델 자료입니다. 현재 기온과 비교에 쓴 정시 기온은 다를 수 있습니다.
- 우산 판단은 오늘 현재 정시부터 23시까지의 최대 강수확률 **40% 이상**입니다. 이는 이 프로젝트의 UI 판단 기준입니다. 09/12/15/18/21시 예보는 당일 기준입니다.
- 수집 기본 900초, 브라우저 JSON 확인 60초, HOME 표시 시 25초 폴링. 서버 상태 캐시는 config 값에 관계없이 15~30초로 제한합니다. 성공한 명령 뒤에는 캐시를 무효화합니다. SmartThings의 상태 반영은 지연될 수 있어, 접수 응답만으로 ON 상태를 가정하지 않습니다.
- 수집은 **항목별 캐시 폴백**입니다. `data.json`은 임시 파일 + `os.replace`로 원자적으로 교체되며, 실패한 항목(날씨/개인 캘린더/스포츠/전시)은 직전 `data.json`의 값을 그대로 이어받습니다. 캘린더는 **ICS URL 단위로** 격리되어, 한 피드가 실패해도 다른 피드는 최신화되고 실패한 피드의 이전 일정만 유지됩니다. 날씨를 새로 받지 못했고 이전 날씨 캐시도 없으면 `data.json`을 건드리지 않습니다(첫 실행 실패 시 기존 파일 바이트 보존). `fetch_status.json`에 실패 항목과 마지막 시도 시각을 기록하며, 민감한 URL·예외 메시지·토큰은 기록하지 않습니다.
- 마지막 성공이 2회 갱신 주기(최소 30분)를 넘기거나 수집 오류가 있으면 CACHED/갱신 대기를 표시합니다. `APPLE CALENDAR SYNCED`는 ICS 다운로드 완료를 뜻하며 Apple 계정 양방향 동기화가 아닙니다.

## iCloud / 스포츠 .ics 주소

1. iCloud.com의 캘린더 또는 iPhone 캘린더 목록에서 공유할 **iCloud 캘린더**의 정보/공유 메뉴를 엽니다.
2. **공개 캘린더**를 켜고 링크를 복사합니다. 공개 링크를 가진 사람은 일정을 읽을 수 있으므로 민감한 일정이 없는 별도 캘린더 사용을 권합니다.
3. `config.json` → `personal_calendars` 배열의 `url`에 `webcal://...` 또는 `https://...` 주소를 넣습니다. 서버에서 webcal을 HTTPS로 바꿉니다. `name`과 `color`도 지정할 수 있습니다.
4. 스포츠는 `sports_calendars`의 리그별 `url`에 **원래 구독 공급자의 ICS URL**을 넣습니다. Apple Calendar에 구독되어 있다는 사실만으로 이 서버가 주소를 자동 발견하지 않습니다. Mac 캘린더의 구독 정보/정보 가져오기 또는 공급자 페이지에서 주소를 확인하세요. 일반 공유 웹페이지 URL은 ICS가 아닙니다.

개인 일정은 당월 1일부터 앞으로 62일까지 로드하며 종료 전 일정 최대 5건을 보여 줍니다. 종료 시각이 없는 시간 일정은 시작 시각을 지난 뒤 목록에서 제외됩니다. 스포츠는 현재부터 정확히 14일 미만 범위의 경기 시작 시각을 KST로 정렬하여 5건 표시합니다. 14일 내 경기 없음만으로 비시즌임을 확정할 수 없어 화면에 **비시즌 또는 미등록**으로 안내합니다. URL을 비운 리그는 **미연동**입니다.

ICS 지원 범위: UTF-8, 줄 접기, 텍스트 escape, UTC(`Z`)/IANA `TZID`/floating time(기본 KST), 종일 날짜, 배타적 DTEND, 양의 주/일/시/분/초 DURATION, 다일 일정, UID/SEQUENCE 중복 갱신, 취소, 개별 RECURRENCE-ID 변경, RDATE/EXDATE. 반복은 DAILY/WEEKLY/MONTHLY/YEARLY + INTERVAL/COUNT/UNTIL/BYMONTH/BYMONTHDAY/WKST, DAILY/WEEKLY의 일반 BYDAY를 지원합니다. 서수 BYDAY(예: -1SU), 월/년 BYDAY, BYSETPOS, EXRULE, PERIOD RDATE, THISANDFUTURE, 여러 RRULE, 사용자 정의 VTIMEZONE만 존재하는 비-IANA TZID는 지원하지 않습니다. 수집기는 이런 **해당 일정(VEVENT)만 건너뛰고** 같은 피드의 나머지 일정은 정상 표시합니다(건너뛴 개수는 `data.json`의 `sources[].skipped`). 완전한 RFC 5545 엔진은 아닙니다. 공급자가 구체적 개별 경기 VEVENT를 내보내는 피드가 가장 적합합니다.

## 전시와 로고

`exhibitions.json`의 4건은 **실재 전시가 아닌 가상 샘플**입니다. 전시명·장소·종료일을 교체하세요. 종료일은 `YYYY-MM-DD`, `sample`은 실제 자료로 교체했을 때 false, `image`는 빈 문자열 또는 `logos/art-example.png`입니다. 이미지는 선택 사항이며 실패 시 기하학 그라데이션이 남습니다. 종료한 전시는 D-day 대신 종료로 표시합니다. 향후 공공 API는 `fetch_data.py`의 `fetch_exhibitions()`만 교체할 수 있습니다.

팀 로고는 `logos/`의 소문자 영문·숫자·하이픈·밑줄 파일명 PNG/SVG를 권장합니다. `index.html`의 `TEAM_LOGOS`에서 **ICS 제목에 나오는 정확한 팀명**을 매핑합니다.

```javascript
'Tottenham Hotspur': {file:'tottenham.svg', color:'#8b9fce', initials:'TOT'}
```

`Team A vs Team B`, `v`, `@`, 공백으로 둘러싼 `-`/`–`를 기준으로 두 팀을 분리합니다. 다른 공급자 표기는 `renderSports()`의 분리 규칙을 맞춰 주세요. 매핑 또는 파일이 없으면 컬러 이니셜 원형 배지를 표시합니다. 로고 저작권/사용 권한은 제공자가 확인해야 하며 기본 배포물에는 타사 로고를 포함하지 않습니다.

## SmartThings + Xiaomi Home

이 프로젝트는 SmartThings REST v1만 호출합니다. Xiaomi Home 기기가 이미 SmartThings에 노출되어 있다는 사용자 전제에 따릅니다. 실제 계정·지역·모델에서 연동 가능 여부와 노출 capability는 SmartThings 앱/API로 확인해야 합니다. Apple HomeKit 및 Xiaomi 클라우드 API는 직접 호출하지 않습니다.

1. [SmartThings 토큰 페이지](https://account.smartthings.com/tokens)에 Samsung 계정으로 로그인 → Generate new token.
2. 기기 목록/상태 읽기(`r:devices:*`)와 기기 실행(`x:devices:*`) 권한을 선택하고 토큰을 생성합니다.
3. 토큰을 `config.json`의 `smartthings_token`에 입력합니다. 이 파일은 공개 파일 목록에서 제외되며 프론트엔드 응답에도 토큰을 넣지 않습니다.
4. 기기 ID와 capability를 조회합니다. 아래 명령은 토큰을 명령 기록에 직접 남기지 않도록 대화형으로 입력받습니다.

```bash
read -r -s -p "SmartThings PAT: " ST_TOKEN; printf '\n'
curl -sS -H "Authorization: Bearer $ST_TOKEN" \
  https://api.smartthings.com/v1/devices
# 반환된 deviceId를 아래에 넣습니다.
DEVICE_ID="실제-deviceId"
curl -sS -H "Authorization: Bearer $ST_TOKEN" \
  "https://api.smartthings.com/v1/devices/$DEVICE_ID/status"
curl -sS -H "Authorization: Bearer $ST_TOKEN" \
  "https://api.smartthings.com/v1/devices/$DEVICE_ID"
unset ST_TOKEN
```

위 입력 예시는 Bash용입니다. macOS 기본 zsh에서는 먼저 `bash`를 실행하세요. `home_devices`의 demo ID를 실제 ID로 교체하고 name/room/type/component/capabilities를 맞춥니다. 현재 제어 가능한 capability는 `switch`의 on/off, `thermostatCoolingSetpoint`의 setCoolingSetpoint입니다. 에어컨의 온도 단위는 C여야 UI 버튼이 활성화됩니다. `temperature_min/max`를 실제 제품 범위에 맞춥니다. 특정 기기가 다른 capability만 제공하면 별도 어댑터 구현이 필요합니다.

**24시간 상시 운용과 PAT 만료:** 공식 문서상 신규 PAT 유효기간은 24시간입니다(확인 2026-12-20). 이 구현은 요청한 PAT 설정 방식이며 자동 토큰 재발급/OAuth 인증 흐름을 포함하지 않습니다. 토큰을 갱신해 config.json을 저장하면 다음 요청에서 다시 읽습니다. 무인 장기 홈 제어에는 별도 SmartThings Service Integration/OAuth 갱신 설계가 필요합니다. PAT 만료 시 날씨/달력은 계속 동작하고 HOME에는 HTTP 401 등의 오류가 표시됩니다. 설정된 토큰의 네트워크 오류를 Mock 성공으로 숨기지 않습니다.

API 예시(로컬 서버):

```bash
curl http://127.0.0.1:8000/api/home/devices
curl -X POST http://127.0.0.1:8000/api/home/command \
  -H 'Content-Type: application/json' -H 'X-M7-Request: 1' \
  -d '{"deviceId":"demo-light","capability":"switch","command":"on","arguments":[]}'
```

토큰 없는 상태에서만 Mock 상태를 메모리에 유지하며 재시작하면 초기화됩니다. 실제 명령은 등록된 deviceId와 허용 capability/명령/온도 범위만 전달합니다. 네트워크 실패 시 기존 상태가 있으면 stale로 유지하고 제어 버튼을 비활성화합니다.

## 바인딩 / 로컬 보호

기본 `127.0.0.1:8000`. 변경은 `server.host/port`에서 설정하고 재시작합니다. IPv4 기준입니다. LAN 접속을 꼭 쓰려면 host를 `0.0.0.0`, `allowed_hosts`에 접속할 `맥IP:포트`를 추가합니다. 이 서버는 별도 사용자 인증/TLS를 제공하지 않으므로 신뢰하는 로컬 PC 용도입니다. 인터넷 포트포워딩 대상으로 사용하지 마세요. 로컬 구성이 가장 적합합니다. 공개 ICS URL 역시 비밀로 취급하세요.

Host/Origin 확인과 JSON 전용 요청 헤더로 다른 웹사이트의 브라우저 요청을 차단합니다. 허용 정적 파일 외에는 404이며 폴더 목록도 없습니다. 프로젝트 폴더·logos에 민감한 파일로 향하는 심볼릭 링크를 만들지 마세요.

## 24시간 운용 / 종료 / 재시작

- `start.sh`가 수집기와 서버를 실행하고 `caffeinate -dimsu`로 Chrome을 감쌉니다. idle display/system/disk 및 AC 전원 시 시스템 sleep을 억제합니다. 전원 버튼·수동 잠자기·OS 로그아웃·정전까지 막는 기능은 아닙니다.
- Screen Wake Lock은 지원 브라우저에서만 적용하고 화면 복귀 시 재요청합니다. localhost는 허용될 수 있으나 LAN HTTP에서는 미지원/거절될 수 있습니다. OS 유지에는 caffeinate를 병행합니다.
- 5분마다 컨테이너를 1~2px 이동합니다. 번인 위험을 줄이는 보조 수단이며 완전 방지를 보장하지 않습니다. M7 자체 절전 타이머·자동 전원 끄기와 입력 신호 설정도 실제 기기에서 확인하세요.
- 종료는 실행 터미널에서 **Ctrl+C** 또는 전용 Chrome **Command+Q**. trap으로 이 실행기가 시작한 서버/수집기와 키오스크 자식을 정리합니다. 일반 Chrome 프로필은 사용하지 않습니다.
- 다시 `./start.sh`로 시작합니다. 강제 종료/정전으로 잠금이 남으면 `.run/launcher.lock/pid`의 PID를 확인하고 `ps -p PID`로 실행기가 없는지 확인한 후 `rm .run/launcher.lock/pid && rmdir .run/launcher.lock`로 해당 잠금만 해제합니다. 살아 있는 프로세스가 있으면 먼저 종료하세요.
- 로그는 `.run/fetch.log`, `.run/server.log`. 원인을 확인한 뒤 필요 시 종료 상태에서 로그를 비울 수 있습니다. 부팅 자동 실행은 이 배포물에 등록하지 않습니다.
- 기본 GPU 가속을 억지로 끄지 않습니다. `--disable-gpu`는 오히려 CPU 부하를 늘릴 수 있습니다. 1920×1080 출력·적절한 밝기·블러 OFF부터 실제 온도와 팬 소음을 확인하세요.

## 근거와 검토

- [Open-Meteo Forecast API](https://open-meteo.com/en/docs): `past_days`, current/hourly 필드, 기상 모델 자료.
- [Apple 공개 캘린더 공유](https://support.apple.com/en-am/guide/icloud/mm6b1a9479/icloud): 공개 캘린더 링크 복사.
- [SmartThings 인증과 권한](https://developer.smartthings.com/docs/getting-started/authorization-and-permissions): PAT 유효기간·Service Integration.
- [SmartThings Quick Start](https://developer.smartthings.com/docs/getting-started/quickstart): 토큰 발급·API 요청·장기 연동 인증.

대상 하드웨어에서 확인할 항목: 실제 Mac/macOS/Chrome/Python 조합의 실행, M7 전체 화면 배치와 발열·소음, 실제 ICS 공급자의 반복 규칙, 실제 기기 capability·단위·응답, PAT 갱신 또는 장기 OAuth 전환 방침.
