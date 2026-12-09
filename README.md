# 인바디 개인 기록 추출기 0.1

인바디 앱에 동기화된 본인 측정 기록을 비공식 API로 조회해 JSON과 CSV로 저장합니다.
한국 계정(KR)을 기본으로 사용하며, Python 3.10 이상이면 추가 패키지 설치가 필요 없습니다.

**현재 상태: 프로그램의 오프라인 검증을 마친 첫 실행용 버전입니다. 사용자 계정의 로그인,
한국 가정용 기기 기록 조회, 전체 과거 이력 포함 여부는 실제 계정에서 확인해야 합니다.**
실제 측정값을 추출했다고 주장하는 배포물이 아닙니다.

## Windows에서 시작

1. ZIP 파일을 다운로드한 뒤 **압축을 모두 풀어주세요**.
2. 휴대폰 인바디 앱을 열어 최신 측정 기록까지 동기화합니다.
3. 압축을 푼 폴더에서 `run_windows.bat`를 더블클릭합니다.
4. 앱에 등록한 휴대전화번호를 `01012345678` 같은 형식으로 입력합니다.
   이 번호는 형식 설명용 예시입니다. 본인 번호를 입력하세요.
5. 인바디 비밀번호를 입력하고 Enter를 누릅니다. 입력 중 글자가 표시되지 않는 것이 정상입니다.
6. 같은 폴더 아래 `exports/inbody_실행시각/`에 결과가 저장됩니다.

Python을 찾을 수 없다는 안내가 나오면 https://www.python.org/downloads/windows/ 에서
Python 3.10 이상을 설치한 뒤 다시 실행합니다. 설치 화면에 **Add python.exe to PATH**가
있으면 선택하세요. 프로그램은 Python을 자동 다운로드하거나 설치하지 않습니다.

카카오·애플 등 간편 로그인만 사용하는 계정은 이 버전의 전화번호/비밀번호 방식으로
접속하지 못할 수 있습니다. 인바디 계정 비밀번호와 삼성 계정 비밀번호를 혼동하지 마세요.
비밀번호를 채팅에 보내거나 코드에 적어둘 필요가 없습니다.

## 결과 파일

| 파일 | 내용 |
|---|---|
| `measurements.json` | API로 조회된 측정 레코드의 구조와 값을 보존합니다. 인증 필드가 있으면 제외합니다. |
| `all_fields.csv` | 알려지지 않은 가정용 필드를 포함해 모든 측정 필드를 열로 펼칩니다. 배열은 JSON 문자열로 보존합니다. |
| `summary.csv` | 공개 코드에서 확인된 주요 지표를 날짜별 한 행으로 제공합니다. |
| `diagnostic.json` | 실행 상태, 조회 건수, 오류 코드, 응답 필드 구조만 저장합니다. 로그인 정보나 측정값은 저장하지 않습니다. |
| `RESULT.txt` | 실행 결과와 확인할 사항입니다. |

CSV는 Excel에서 한국어가 깨지지 않도록 UTF-8 BOM으로 저장합니다.
CSV의 수식처럼 보이는 문자열은 실행되지 않도록 앞에 작은따옴표를 붙입니다.
정확한 원문 값은 JSON에서 확인할 수 있습니다. Excel이 날짜·숫자 모양 문자열을
자동 변환할 수 있으므로 원본 보관에는 JSON을 사용하세요.

이 프로그램에서 말하는 원본은 **서버가 돌려준 측정 기록**입니다. 장비 내부의 미제공 신호나
앱에 업로드되지 않은 기록까지 복원하지는 못합니다. 임피던스 등도 서버가 반환할 때만 포함됩니다.

## 처음 실행한 뒤 확인

- 인바디 앱의 최신 측정값과 결과 파일의 최신 날짜·값이 같은지 확인합니다.
- 가장 오래된 날짜와 전체 기록 수를 비교합니다.
- `summary.csv`가 비어 있어도 `measurements.json`이나 `all_fields.csv`에는 가정용 측정값이
  들어 있을 수 있습니다. 이 경우 가정용 필드명을 확인해 요약 매핑을 추가해야 합니다.
- `status=partial`, `failed`, `interrupted`라면 **전체 추출 완료가 아닙니다**.
- `api_queries_exhausted_verify_in_app`는 요청한 API 목록 조회를 끝냈다는 뜻입니다.
  앱의 모든 과거 이력이 제공되었다는 보장은 아닙니다.

문제가 생기면 화면의 **오류 코드와 `diagnostic.json`**을 알려주세요.
비밀번호나 인증 토큰은 필요하지 않습니다. JSON/CSV 측정 파일은 본인의 건강정보가 포함되므로
내용 분석을 원할 때만 공유하세요.

## 가정용 처리 방식과 한계

참고 프로젝트는 `UseInBodyHomeDevice="false"`로 고정되어 있습니다.
이 버전은 기본 `auto` 모드에서 같은 조회 경로에 `"true"`, `"false"`를 순서대로 적용합니다.
`true`를 가정용 옵션으로 해석한 것은 **매개변수 이름에 근거한 구현 가정**이며,
국내 가정용 기록의 별도 API가 필요한지는 아직 확인되지 않았습니다.
서버가 이 옵션을 무시하거나 다른 데이터 구조를 반환할 수도 있습니다.

두 조회 결과의 **내용이 완전히 같은 레코드만** 합칩니다. 날짜만으로 중복을 지우지 않으므로,
같은 시각에 측정한 기록이나 변경된 레코드가 보존됩니다. 두 모드가 서로 다른 형식으로
같은 측정을 반환하면 별도 행으로 남습니다.

페이지 크기보다 적게 반환되더라도 다음 페이지를 확인합니다. 빈 페이지까지 조회하며,
반복 페이지·건수 불일치·요청 제한은 오류로 알리고 이미 수집한 값을 부분 결과로 저장합니다.
조회 도중 새 측정이 추가되면 페이지 위치가 달라질 수 있으므로 측정하지 않는 시간에 실행하세요.

## 주요 지표 매핑

요약값은 계산하지 않고 아래 원문 필드만 사용합니다. 없으면 빈칸입니다.
가정용 기기에 따라 다른 구조나 단위를 사용할 수 있으므로 앱과 대조해야 합니다.

| CSV 열 | API 필드 | 의미 |
|---|---|---|
| measurement_datetime | DATETIMES | 측정 시각. 14자리 날짜만 보기 좋게 변환, 시간대 변환 없음 |
| weight_kg | BCA.WT | 체중 |
| skeletal_muscle_mass_kg | MFA.SMM | 골격근량 |
| body_fat_percent | MFA.PBF | 체지방률 |
| body_fat_mass_kg | BCA.BFM | 체지방량 |
| bmi | MFA.BMI | BMI |
| total_body_water_kg | BCA.TBW | 체수분량 |
| equipment | BCA.EQUIP | 측정 기기 정보 |

## 터미널 실행 (Windows / macOS)

Windows:

```powershell
py -3 inbody_export.py
```

macOS에서 Python 3.10 이상을 설치했다면:

```bash
python3 inbody_export.py
```

가상 데이터만으로 파일 저장 확인 (서버 접속 없음):

```powershell
py -3 inbody_export.py --demo
```

국가 서버 주소만 확인 (계정 입력·로그인 없음):

```powershell
py -3 inbody_export.py --check-server
```

원본 코드의 조회 방식만 사용:

```powershell
py -3 inbody_export.py --home-mode false
```

가정용 옵션만 사용:

```powershell
py -3 inbody_export.py --home-mode true
```

다른 국가에서 등록한 계정은 `--country US`처럼 지정합니다. KR이 계정 등록 국가여야 합니다.
비밀번호 명령줄 인자는 제공하지 않습니다. 매번 숨김 입력으로 받습니다.
재실행할 때마다 새 결과 폴더가 생기며 이전 결과를 덮어쓰지 않습니다.
수동 추출기(`inbody_export.py`)에는 자동 예약 실행이나 비밀번호 저장 기능이 없습니다.

## 자동 게시 (1시간마다)

`sync.py`가 인바디 최신 기록을 조회해 `docs/data.json`에 합치고, `docs/index.html`이 그 파일을 읽어 보여줍니다.
GitHub Actions(`.github/workflows/sync.yml`)가 매시간 `sync.py`를 실행하고, 새 기록이 있을 때만 커밋해 GitHub Pages에 게시합니다.

1. GitHub에 저장소를 만들고 이 폴더를 올립니다. `exports/`는 `.gitignore`로 제외됩니다(계정 식별자 포함, 올리면 안 됨).
2. 저장소 Settings → Secrets and variables → Actions 에 `INBODY_LOGIN_ID`(휴대전화번호), `INBODY_PASSWORD`를 등록합니다.
3. Settings → Pages → Deploy from a branch → `main` / `/docs` 로 설정합니다.
4. Actions 탭 → "InBody 자동 동기화" → Run workflow 로 첫 실행을 확인합니다.

측정 후 휴대폰 인바디 앱이 서버로 동기화를 마쳐야 조회됩니다. 웹페이지에는 측정 시각과 12개 지표만 올라갑니다.

## 자주 보는 오류

| 코드 | 의미와 다음 행동 |
|---|---|
| LOGIN_EMPTY_DATA / LOGIN_REJECTED | 전화번호·비밀번호·국가 또는 앱 로그인 방식 확인 |
| HTTP_401 / HTTP_403 / AUTH_REJECTED | 인증·접근 거절. 앱에서 로그인 가능한지 확인 |
| NO_RECORDS | 조회 기록 0개. 앱 동기화·가정용 API 호환성 확인 |
| SCAN_SCHEMA / LOGIN_SCHEMA | 응답 구조 변경. diagnostic.json을 이용해 코드 수정 필요 |
| MODE_FAILED | true/false 중 일부 조회 실패. 부분 결과가 있더라도 전체 완료 아님 |
| REPEATED_PAGE / NO_PAGING_PROGRESS | 서버 페이지 처리가 예상과 다름. 부분 결과 보존 |
| COUNT_MISMATCH | 서버 안내 건수와 모은 고유 기록 수가 다름 |
| PAGE_LIMIT | 최대 페이지 도달. 필요시 `--max-pages 2000`처럼 조정 |
| HTTP_429 | 요청 제한. 기다린 뒤 다시 시도 |
| NETWORK_ERROR | 네트워크·서버 연결 확인 |
| UNTRUSTED_HOST | 예상 밖 서버 주소. 자격증명을 보내지 않고 종료 |

## 구현 및 검증

- Python 표준 라이브러리만 사용합니다. MCP 서버나 별도 클라우드 서비스는 설치하지 않습니다.
- 공개 코드에서 확인한 국가 서버 조회·로그인·건수·측정값 조회 경로만 호출합니다.
- 로그인 후 얻은 본인의 UID만 사용합니다. 다른 계정 ID를 입력하는 기능은 없습니다.
- 비밀번호·토큰은 로그/파일에 저장하지 않습니다. 토큰은 실행 중 메모리에서만 사용합니다.
- HTTPS 인증서를 검증하고 `*.lookinbody.com` 주소만 허용합니다. 로그인 요청의 리디렉션은 따르지 않습니다.
- 단위 테스트는 가상 응답으로 페이지 누락 방지, 중복 처리, 오류/부분 저장, 비밀정보 제외,
  CSV 수식 방지, 서버 주소 검사를 검증합니다. 실계정 호환성을 증명하는 테스트는 아닙니다.
- 테스트: `py -3 -m unittest discover -s tests -v` (macOS: `python3`로 대체)
- 한국 국가 서버 조회는 실제 응답으로 확인했습니다: `https://appapikrv3.lookinbody.com`.
  이 확인에는 계정 정보가 필요하지 않으며, 로그인·측정 기록 조회 성공을 뜻하지 않습니다.

참고 프로젝트: https://github.com/rwestergren/inbody-api-mcp

참고 커밋: `f87f2b3693d602a9b0ff74f48a3118bbdfd13ca6`

작성일: 2026-09-29. 원본 저작권·MIT 사용 조건은 `THIRD_PARTY_LICENSE.txt`에 포함했습니다.
