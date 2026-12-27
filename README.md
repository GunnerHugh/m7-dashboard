# M7 Dashboard

> 🖥️ **공개 사이트 (실데이터):** https://gunnerhugh.github.io/m7-dashboard/ · 샘플 화면은 `?demo=1`

### 공개 사이트 (실데이터 · 30분 자동 갱신)
- https://gunnerhugh.github.io/m7-dashboard/ 는 GitHub Actions(`.github/workflows/public-data.yml`)가 **30분마다** 날씨·스포츠·전시·클럽 로고를 새로 수집해 배포합니다(GitHub 사정으로 몇 분 늦을 수 있음).
- 스포츠 구독 주소는 저장소 비밀값 `SPORTS_CALENDARS`(JSON 배열, `config.json`의 `sports_calendars`와 같은 형식)에만 있고 코드·사이트에는 없습니다. 서울 열린데이터 개인 키가 있으면 비밀값 `SEOUL_API_KEY`로 넣으세요.
- **내 일정(개인 캘린더)은 비밀번호로 암호화해서만 올립니다.** 비밀값 두 개를 넣으면 다음 갱신부터 잠긴 일정이 올라갑니다.
  ```bash
  gh secret set PERSONAL_CALENDARS -R GunnerHugh/m7-dashboard   # 공개 캘린더 링크(webcal://…) 붙여넣기, 여러 개면 줄바꿈
  gh secret set CALENDAR_PASSWORD -R GunnerHugh/m7-dashboard    # 잠금 비밀번호(화면에 표시되지 않음)
  gh workflow run public-data.yml -R GunnerHugh/m7-dashboard     # 바로 갱신(선택)
  ```
  사이트에서 상단 캘린더 배지 → 비밀번호 입력 → **잠금 해제**. 그 브라우저에만 기억되며 **잠그기**로 지울 수 있습니다. 암호화는 PBKDF2-SHA256(21만 회) + HMAC-SHA256 방식이고 비밀번호 없이는 일정 제목·시간을 볼 수 없습니다. 길고 추측하기 어려운 비밀번호를 쓰세요.
- 비밀값 갱신: `python3 -c "import json;print(json.dumps(json.load(open('config.json'))['sports_calendars'],ensure_ascii=False))" | gh secret set SPORTS_CALENDARS`
> 실제 운용은 Mac mini에서 `./start.sh`로 실행합니다(`http://127.0.0.1:8000`).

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

`start.sh`는 config.json이 없으면 예제 설정을 복사합니다. 기상 수집 전에는 빈 상태 안내와 로컬 샘플 전시가 표시됩니다. 실제 일정이나 날씨를 샘플 값으로 속여 표시하지 않습니다. Finder 원클릭이 필요하면 `cp start.sh start.command && chmod +x start.command` 후 같은 폴더의 `start.command`를 실행하세요.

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
- **AFC 챔피언스리그 엘리트·2:** 구독 캘린더가 없어 ESPN 공개 일정(`SPORTS_LEAGUES`, `config.json`의 `sports_leagues`로 변경 가능, `[]`이면 끔)에서 14일 이내 경기를 가져옵니다. 경기가 5개를 넘으면 12초마다 다음 5경기로 넘어갑니다.
- **K리그·KBO 일정:** 키움·두산·FC 서울·수원 삼성 경기만 K리그·KBO 공식 홈페이지 일정에서 가져옵니다. 응원팀은 `fetch_data.py`의 `MY_KOREAN_CLUBS`(또는 `config.json`의 `korean_clubs`, 이름은 `KOREAN_CLUBS`의 영문 키)로 바꿉니다.
- **K리그·KBO 로고:** `KOREAN_CLUBS`의 K리그 29개·KBO 10개 구단 로고를 미리 받아 두고, 한글·영문·줄임 팀명(예: `두산`, `두산 베어스`)에 모두 연결합니다.
- **클럽 로고 자동 수집:** 다가오는 경기의 팀명으로 [TheSportsDB](https://www.thesportsdb.com) 무료 API(키 `123`)를 조회해 **배경이 투명한 PNG 엠블럼**을 `logos/t-*.png`로 받아 둡니다. 팀명이 정확히 일치할 때만 사용하고(오매칭 방지), 일시적인 조회 오류는 다음 갱신 때 바로, DB에 없는 팀은 하루 뒤 재시도하며 그동안 컬러 이니셜 배지를 표시합니다. 무료 한도(분당 30회) 때문에 한 번에 8팀씩 천천히 채웁니다. 로고는 각 구단의 상표이므로 공개 저장소에는 포함하지 않습니다(.gitignore).
- **공휴일 · 달 이동:** 대한민국 공휴일(대체공휴일 포함)을 Google 공개 공휴일 캘린더에서 받아 빨간 글씨와 작은 이름으로 표시합니다(기념일은 제외, 일요일도 빨간색). 달력 제목 옆 ‹ › 로 이전·다음 달을 보고, **이번 달** 버튼이나 2분 뒤 자동으로 이번 달로 돌아옵니다. 내 일정은 지난달 1일부터 약 6개월 뒤까지 불러옵니다.
- **리그 이름 표시:** 스포츠 행의 왼쪽 배지는 구독 캘린더 이름이 아니라 경기의 **대회명**입니다(LA LIGA, PREMIER LEAGUE, SERIE A, BUNDESLIGA, CHAMPIONS LEAGUE, COPA DEL REY 등). 일정 제목·설명에서 찾고, 없으면 `sports_calendars[].league` 기본값을 씁니다. 여러 피드에 같은 경기가 있으면 한 번만 표시합니다.
- **디자인:** 흑백 + 민트 한 색. 날씨 칸만 민트 면(다크에서는 검정 바탕에 민트 숫자)이고 나머지는 굵은 상단 선과 얇은 구분선으로 나눕니다. 유리·그라데이션·이모지 아이콘 없이 선 아이콘과 큰 숫자로 구성합니다. 시스템에 Pretendard가 있으면 우선 사용합니다.

## 화면과 수집

- **커서 자동 숨김:** 대시보드·야간 시계 모두에서 마우스 움직임이 60초 없으면 커서를 숨깁니다. 마우스를 다시 움직이면 즉시 나타나고 60초를 다시 셉니다. 버튼 위의 손 모양 커서도 숨겨지며, 클릭 기능은 유지됩니다. 웹페이지 내부에 적용되므로 키오스크 밖의 브라우저 주소창이나 운영체제 커서는 제어하지 않습니다.
- **새 버전 자동 새로고침:** 화면이 10분마다 페이지의 새 버전을 확인하고, 바뀌었으면 스스로 새로고침합니다. 절전(시계) 화면이거나 캘린더 창이 열려 있으면 미루고, 같은 버전으로는 30분 안에 두 번 새로고침하지 않습니다.
- **슈퍼 절전 모드:** 매일 KST **22:00~05:59**에는 검은 배경에 어두운 `HH:MM` 시계만 표시하고, 데이터 조회와 화면 갱신을 모두 쉽니다(시계만 1분마다 갱신). **06:00**에 대시보드로 돌아옵니다.
- **시계를 눌러 전환:** 절전 시간에 시계를 누르면 대시보드가 **5분간** 보였다가 다시 시계로 돌아갑니다. 낮에 시계를 누르면 22:00까지(또는 다시 누를 때까지) 시계만 표시합니다. 키보드 Tab → Enter/Space도 가능합니다.
- 야간 모드에서는 초를 표시하지 않고 분마다 시계를 갱신합니다. 브라우저의 데이터 주기 조회를 쉬며 5분마다 시계를 1~2px 이동합니다. 모드 종료 시 데이터를 다시 읽습니다. Python 수집기와 caffeinate는 계속 실행됩니다. 이는 화면 표시·브라우저 작업량을 줄이는 모드이며, 모니터 백라이트 밝기나 하드웨어 절전 설정 자체를 변경하지는 않습니다.
- **목록 디자인 기준:** 전시·경기·일정 목록은 [Apple HIG](https://developer.apple.com/design/human-interface-guidelines/lists-and-tables)와 [Material 3 Lists](https://m3.material.io/components/lists/guidelines)를 따릅니다. 이미지·로고는 줄 맨 앞, 제목 아래 보조 정보, 시각·D-day는 오른쪽 끝. 1920×1080에서 제목 24px·보조 19px, 명암비 4.5:1 이상, 버튼 영역 48px 이상.
- **목록 넘김 멈춤:** 마우스를 올리거나 키보드로 고르는 동안에는 자동으로 넘어가지 않고, 60초간 입력이 없으면 다시 넘어갑니다. 전시는 방향키로 이동합니다.
- **페이지 배분:** 전시(최대 4개)와 경기(최대 5개)는 페이지마다 개수 차이가 1개를 넘지 않게 나눕니다(예: 16경기 → 4·4·4·4).
- **오늘·새벽 경기:** 오늘 남은 경기와 다음 날 07:00 전 경기는 민트색 줄과 큰 시각, `오늘`/`오늘 새벽`/`내일 새벽` 표시로 강조합니다.
- **AUTO 테마:** 매일 그날의 서울 일출·일몰 시각을 계산해(내장 계산, 오차 1~2분) 일출~일몰은 Light, 일몰~다음 일출은 Dark로 바뀝니다. 기기의 시스템 라이트/다크 설정은 따르지 않습니다. AUTO 버튼에 마우스를 올리면 오늘 시각이 보입니다. Light/Dark를 직접 누르면 그 테마로 고정되고, Auto를 누르면 돌아옵니다.
- 블러·그라데이션·WebGL·상시 애니메이션이 없어 구형 Mac mini GPU 부담이 작습니다.
- 날씨 기본 위치는 **구로구 개봉동(37.4936, 126.8556)**과 **수원 광교(37.2885, 127.0512)** 근삿값입니다. `weather_locations`에서 바꿀 수 있습니다. Open-Meteo `past_days=1`, KST, 섭씨를 사용합니다. 어제 대비는 **오늘과 어제 동일 정시의 모델 기온** 차이입니다. 그래프의 과거값은 관측소 실측이라고 보장하지 않는 모델 자료입니다. 현재 기온과 비교에 쓴 정시 기온은 다를 수 있습니다.
- 우산 판단은 오늘 현재 정시부터 23시까지의 최대 강수확률 **40% 이상**입니다. 이는 이 프로젝트의 UI 판단 기준입니다. 09/12/15/18/21시 예보는 당일 기준입니다.
- 수집 기본 900초, 브라우저 JSON 확인 60초.
- 수집은 **항목별 캐시 폴백**입니다. `data.json`은 임시 파일 + `os.replace`로 원자적으로 교체되며, 실패한 항목(날씨/개인 캘린더/스포츠/전시)은 직전 `data.json`의 값을 그대로 이어받습니다. 캘린더는 **ICS URL 단위로** 격리되어, 한 피드가 실패해도 다른 피드는 최신화되고 실패한 피드의 이전 일정만 유지됩니다. 날씨를 새로 받지 못했고 이전 날씨 캐시도 없으면 `data.json`을 건드리지 않습니다(첫 실행 실패 시 기존 파일 바이트 보존). `fetch_status.json`에 실패 항목과 마지막 시도 시각을 기록하며, 민감한 URL·예외 메시지·토큰은 기록하지 않습니다.
- 마지막 성공이 2회 갱신 주기(최소 30분)를 넘기거나 수집 오류가 있으면 CACHED/갱신 대기를 표시합니다. `APPLE CALENDAR SYNCED`는 ICS 다운로드 완료를 뜻하며 Apple 계정 양방향 동기화가 아닙니다.

## iCloud / 스포츠 .ics 주소

1. iCloud.com의 캘린더 또는 iPhone 캘린더 목록에서 공유할 **iCloud 캘린더**의 정보/공유 메뉴를 엽니다.
2. **공개 캘린더**를 켜고 링크를 복사합니다. 공개 링크를 가진 사람은 일정을 읽을 수 있으므로 민감한 일정이 없는 별도 캘린더 사용을 권합니다.
3. `config.json` → `personal_calendars` 배열의 `url`에 `webcal://...` 또는 `https://...` 주소를 넣습니다. 서버에서 webcal을 HTTPS로 바꿉니다. `name`과 `color`도 지정할 수 있습니다.
4. 스포츠는 `sports_calendars`의 리그별 `url`에 **원래 구독 공급자의 ICS URL**을 넣습니다. Apple Calendar에 구독되어 있다는 사실만으로 이 서버가 주소를 자동 발견하지 않습니다. Mac 캘린더의 구독 정보/정보 가져오기 또는 공급자 페이지에서 주소를 확인하세요. 일반 공유 웹페이지 URL은 ICS가 아닙니다.

개인 일정은 당월 1일부터 앞으로 62일까지 로드하며 종료 전 일정 최대 5건을 보여 줍니다. 종료 시각이 없는 시간 일정은 시작 시각을 지난 뒤 목록에서 제외됩니다. 스포츠는 현재부터 정확히 14일 미만 범위의 경기 시작 시각을 KST로 정렬하여 5건 표시합니다. 14일 내 경기 없음만으로 비시즌임을 확정할 수 없어 화면에 **비시즌 또는 미등록**으로 안내합니다. URL을 비운 리그는 **미연동**입니다.

ICS 지원 범위: UTF-8, 줄 접기, 텍스트 escape, UTC(`Z`)/IANA `TZID`/floating time(기본 KST), 종일 날짜, 배타적 DTEND, 양의 주/일/시/분/초 DURATION, 다일 일정, UID/SEQUENCE 중복 갱신, 취소, 개별 RECURRENCE-ID 변경, RDATE/EXDATE. 반복은 DAILY/WEEKLY/MONTHLY/YEARLY + INTERVAL/COUNT/UNTIL/BYMONTH/BYMONTHDAY/WKST, DAILY/WEEKLY의 일반 BYDAY를 지원합니다. 서수 BYDAY(예: -1SU), 월/년 BYDAY, BYSETPOS, EXRULE, PERIOD RDATE, THISANDFUTURE, 여러 RRULE, 사용자 정의 VTIMEZONE만 존재하는 비-IANA TZID는 지원하지 않습니다. 수집기는 이런 **해당 일정(VEVENT)만 건너뛰고** 같은 피드의 나머지 일정은 정상 표시합니다(건너뛴 개수는 `data.json`의 `sources[].skipped`). 완전한 RFC 5545 엔진은 아닙니다. 공급자가 구체적 개별 경기 VEVENT를 내보내는 피드가 가장 적합합니다.

## 전시 정보

미술관·갤러리 사이트에서 **현재 전시**를 직접 읽어 옵니다(API 키 불필요). 6시간마다 한 번만 읽고, 어떤 사이트가 응답하지 않으면 그 곳의 마지막 정상 목록을 유지합니다.

| id | 곳 | 방식 |
|---|---|---|
| `mmca` | 국립현대미술관 (서울·과천·덕수궁·청주) | 전시 목록 JSON |
| `nmk` | 국립중앙박물관 | 현재 전시 페이지 |
| `leeum` / `hoam` | 리움미술관 / 호암미술관 | 전시 목록 JSON |
| `sehwa` | 세화미술관 | 현재·예정 전시 페이지 |
| `kukje` | 국제갤러리 | 전시 페이지 |
| `pompidou` | 퐁피두센터 한화 | 현재 전시 페이지 |
| `apma` | 아모레퍼시픽미술관 | 전시 소개 글(전시별 1건에서 기간 확인) |
| `paradise` | 파라다이스시티 아트스페이스 | 전시소개 화면에 연결된 현재 전시 페이지 |
| `myart` | 마이아트뮤지엄 원그로브점(마곡) | 공식 홈페이지(mamuone.com) 현재전시·예정전시. 삼성점은 읽을 수 있는 홈페이지가 없어 제외 |
| (자동) | 서울 열린데이터광장 전시/미술 | `seoul_api_key` (기본 `sample`은 5건) |
| (자동) | `exhibitions_manual.json` | 목록을 공개하지 않는 곳(더현대 ALT.1, 마이아트뮤지엄 등)을 직접 입력 |

- 끝난 전시, 1주일 넘게 남은 예정 전시, 하루짜리 행사, 18개월이 넘는 상설 전시는 뺍니다. **마감이 가까운 순**으로 4개씩 보여 주고 12초마다 다음 장으로 넘어갑니다(‹ › 로 직접 넘김). 항목을 누르면 해당 미술관 페이지가 열립니다.
- `exhibition_venues`로 읽을 곳을 고르고, `exhibition_refresh_seconds`로 주기를 바꿉니다.
- `exhibitions_manual.json` 형식: `[{"title": "전시명", "museum": "장소", "start": "2026-11-21", "end": "2027-03-01", "link": "https://..."}]`. 날짜가 지나면 자동으로 빠집니다.
- 사이트 구조가 바뀌면 해당 곳만 0건이 되고 나머지는 그대로 나옵니다.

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
- 기본 GPU 가속을 억지로 끄지 않습니다. `--disable-gpu`는 오히려 CPU 부하를 늘릴 수 있습니다. 1920×1080 출력·적절한 밝기에서 실제 온도와 팬 소음을 확인하세요.

## 근거와 검토

- [Open-Meteo Forecast API](https://open-meteo.com/en/docs): `past_days`, current/hourly 필드, 기상 모델 자료.
- [Apple 공개 캘린더 공유](https://support.apple.com/en-am/guide/icloud/mm6b1a9479/icloud): 공개 캘린더 링크 복사.

대상 하드웨어에서 확인할 항목: 실제 Mac/macOS/Chrome/Python 조합의 실행, M7 전체 화면 배치와 발열·소음, 실제 ICS 공급자의 반복 규칙.
