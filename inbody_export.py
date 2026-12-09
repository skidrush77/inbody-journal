#!/usr/bin/env python3
"""Personal InBody export, Python 3.10+, standard library only.

Protocol reference: rwestergren/inbody-api-mcp, commit
f87f2b3693d602a9b0ff74f48a3118bbdfd13ca6 (MIT; see THIRD_PARTY_LICENSE.txt).
Home-device flag support is experimental; compare output with the InBody app.
"""

from __future__ import annotations

import argparse
import csv
import getpass
import gzip
import hashlib
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "0.1.0"
SOURCE_COMMIT = "f87f2b3693d602a9b0ff74f48a3118bbdfd13ca6"
COMMON_BASE = "https://appapicommon.lookinbody.com"
COUNTRY_PATH = "/CommonAPI/GetCountryInfoV2"
LOGIN_PATH = "/V2/Main/GetLoginWithSyncDataPartV2"
COUNT_PATH = "/V2/InBody/GetInBodyDataTotalCount"
SCANS_PATH = "/V2/InBody/GetInBodyData"
FULL_SYNC = "1990-01-01 11:11:11"
ENVELOPE = {
    "Language": "en", "LogCode": "", "AppType": "Android",
    "OSVersion": "14", "PhoneModel": "Google Pixel 6 Pro",
    "RegAppType": "InBody", "AppVersion": "2.8.31_914",
}
SENSITIVE_KEYS = {
    "token", "refreshtoken", "accesstoken", "authtoken", "authorization",
    "password", "loginpw", "loginpassword", "secret", "cookie", "setcookie",
}


class ExportError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def scrub_auth(value: Any) -> Any:
    """Keep measurements intact; never export named authentication fields."""
    if isinstance(value, dict):
        return {
            k: scrub_auth(v) for k, v in value.items()
            if re.sub(r"[^a-z]", "", k.lower()) not in SENSITIVE_KEYS
        }
    if isinstance(value, list):
        return [scrub_auth(v) for v in value]
    return value


def shape(value: Any, depth: int = 0) -> Any:
    """Diagnostic schema only: no response values, IDs or tokens."""
    if depth >= 5:
        return type(value).__name__
    if isinstance(value, dict):
        return {k: shape(v, depth + 1) for k, v in list(value.items())[:80]}
    if isinstance(value, list):
        return {"type": "array", "sample_schema": shape(value[0], depth + 1) if value else None}
    return type(value).__name__


def trusted_base(raw: str) -> str:
    try:
        u = urllib.parse.urlsplit(raw)
        valid = (
            u.scheme == "https" and u.hostname is not None
            and u.hostname.lower().endswith(".lookinbody.com")
            and u.port in (None, 443) and not u.username and not u.password
            and not u.query and not u.fragment
            and u.path.rstrip("/").lower() in ("", "/v2")
        )
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise ExportError("UNTRUSTED_HOST", "서버 주소 형식이 예상과 다릅니다. 로그인 정보를 보내지 않고 중단합니다.")
    return "https://" + u.hostname.lower()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Transport:
    def __init__(self, timeout: float = 30):
        self.timeout = timeout
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ssl.create_default_context()), NoRedirect()
        )

    def post(self, base: str, path: str, payload: dict, token: str | None = None) -> dict:
        base = trusted_base(base)
        if path not in {COUNTRY_PATH, LOGIN_PATH, COUNT_PATH, SCANS_PATH}:
            raise ExportError("INVALID_ENDPOINT", "지원하지 않는 조회 경로입니다.")
        headers = {
            "User-Agent": "okhttp/4.12.0", "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8", "Accept-Encoding": "identity",
        }
        if token:
            headers["Authorization"] = "Bearer " + token
            headers["User-Agent"] = "Dalvik/2.1.0 (Linux; U; Android 14; Pixel 6 Pro Build/AP2A.240905.003.F1)"
        request = urllib.request.Request(
            base + path, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(16 * 1024 * 1024 + 1)
                if len(raw) > 16 * 1024 * 1024:
                    raise ExportError("RESPONSE_TOO_LARGE", "응답이 너무 큽니다. page-size를 줄여 다시 실행하세요.")
                if response.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                result = json.loads(raw.decode("utf-8-sig"))
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            if code in (401, 403):
                message = "인증 또는 접근이 거절되었습니다. 앱 로그인과 계정 상태를 확인하세요."
            elif code == 429:
                message = "서버가 요청 횟수를 제한했습니다. 잠시 후 다시 실행하세요."
            elif 300 <= code < 400:
                message = "서버가 다른 주소로 이동을 요청했습니다. 로그인 정보 보호를 위해 중단합니다."
            else:
                message = "인바디 서버 요청이 실패했습니다. 비공식 API가 변경되었을 수 있습니다."
            raise ExportError(f"HTTP_{code}", message) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            raise ExportError("NETWORK_ERROR", "서버에 연결하지 못했습니다. 인터넷 연결을 확인하세요.") from None
        except (ValueError, UnicodeError, EOFError):
            raise ExportError("INVALID_JSON", "서버 응답이 예상한 JSON 형식이 아닙니다.") from None
        if not isinstance(result, dict):
            raise ExportError("UNEXPECTED_RESPONSE", "서버 응답 구조가 예상과 다릅니다.")
        return result


def require_success(data: dict, *, login: bool = False) -> None:
    if data.get("IsSuccess") is True:
        return
    # Do not print arbitrary server messages: they may echo credentials or PII.
    msg = str(data.get("ErrorMsg", "")).lower()
    if login and "emptydata" in msg:
        raise ExportError("LOGIN_EMPTY_DATA", "로그인 정보를 찾지 못했습니다. 앱에 등록된 전화번호·비밀번호·국가를 확인하세요.")
    if any(word in msg for word in ("token", "auth", "expire")):
        raise ExportError("AUTH_REJECTED", "로그인 세션이 거절되었습니다. 앱 로그인 상태를 확인한 뒤 다시 실행하세요.")
    if "emptydata" in msg:
        raise ExportError("API_EMPTY_DATA", "서버가 EmptyData를 반환했습니다. 기록이 없다는 뜻인지 API 호환 문제인지 확인이 필요합니다.")
    raise ExportError("LOGIN_REJECTED" if login else "API_REJECTED", "서버가 요청을 거절했습니다. 계정 또는 API 호환성 확인이 필요합니다.")


class InBodyClient:
    def __init__(self, country: str = "KR", transport: Any = None):
        self.country = country.upper()
        self.transport = transport or Transport()
        self.base: str | None = None
        self.country_number: str | None = None
        self.uid: str | None = None
        self.token: str | None = None
        self.response_shapes: dict = {}

    def envelope(self, **extra: Any) -> dict:
        return {**ENVELOPE, "CountryCode": self.country_number or "", **extra}

    def resolve(self) -> str:
        data = self.transport.post(COMMON_BASE, COUNTRY_PATH, self.envelope(SyncDatetime=FULL_SYNC))
        require_success(data)
        rows = data.get("Data")
        if not isinstance(rows, list):
            raise ExportError("COUNTRY_SCHEMA", "국가별 서버 목록 구조가 변경되었습니다.")
        row = next((r for r in rows if isinstance(r, dict) and r.get("Type") == "API"
                    and str(r.get("Code2", "")).upper() == self.country), None)
        if not row:
            raise ExportError("COUNTRY_NOT_FOUND", "선택한 국가의 API 서버를 찾지 못했습니다.")
        self.base = trusted_base(row.get("Domain", ""))
        number = str(row.get("Number", ""))
        if not number.isdigit():
            raise ExportError("COUNTRY_SCHEMA", "서버의 국가번호 형식이 예상과 다릅니다.")
        self.country_number = number
        return self.base

    def login(self, login_id: str, password: str) -> None:
        if not self.base:
            self.resolve()
        payload = self.envelope(
            AuthProvider="", AuthProviderID="", AuthToken="", CustomKey="",
            DeviceType="Pixel 6 Pro 14", LoginID=login_id, LoginPW=password,
            Type="Login", SyncDatetime=FULL_SYNC, SyncDatetimeBasalMedical=FULL_SYNC,
            SyncDatetimeCardiac=FULL_SYNC, SyncDatetimeExercise=FULL_SYNC,
            SyncDatetimeInBody=FULL_SYNC, SyncDatetimeNutrition=FULL_SYNC, SyncDatetimeSleep=FULL_SYNC,
            SyncType="Main;InBody;Exercise;Nutrition;Sleep;EasyTrainning;BasalMedical;",
        )
        data = self.transport.post(self.base, LOGIN_PATH, payload)
        self.response_shapes["login"] = shape(data)
        require_success(data, login=True)
        profile = data.get("Data")
        token = data.get("Token")
        uid = profile.get("UID") if isinstance(profile, dict) else None
        if not isinstance(token, str) or not token or uid in (None, ""):
            raise ExportError("LOGIN_SCHEMA", "로그인은 응답했지만 세션 구조가 예상과 다릅니다.")
        self.token = token
        self.uid = str(uid)
        # No raw login response, refresh token, password or profile is persisted.

    def request(self, path: str, home: str, **extra: Any) -> dict:
        if not self.token or not self.uid:
            raise ExportError("NOT_LOGGED_IN", "로그인이 필요합니다.")
        data = self.transport.post(self.base, path, self.envelope(UseInBodyHomeDevice=home, **extra), self.token)
        self.response_shapes[f"{path}:{home}"] = shape(data)
        require_success(data)
        return data

    def count(self, home: str) -> int | None:
        data = self.request(COUNT_PATH, home, UID=self.uid, SyncDatetimeInBody=FULL_SYNC).get("Data")
        if not isinstance(data, dict) or "InBodyDataCount" not in data:
            return None
        try:
            value = int(data["InBodyDataCount"])
            return value if value >= 0 else None
        except (ValueError, TypeError):
            return None

    def page(self, home: str, index: int, size: int) -> list[dict]:
        data = self.request(
            SCANS_PATH, home, uid=self.uid, syncDatetime=FULL_SYNC,
            NumberPerData=str(size), CurrentIndex=str(index), Language="en-US",
        ).get("Data")
        if data is None:
            return []
        if not isinstance(data, list) or any(not isinstance(r, dict) for r in data):
            raise ExportError("SCAN_SCHEMA", "측정 기록 구조가 예상과 다릅니다. diagnostic.json으로 형식을 확인해야 합니다.")
        return data

    def close(self) -> None:
        self.uid = None
        self.token = None


def record_hash(record: dict) -> str:
    return hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def collect(client: InBodyClient, report: dict, records: list[dict], args: argparse.Namespace, progress=print) -> None:
    modes = ("true", "false") if args.home_mode == "auto" else (args.home_mode,)
    hashes: set[str] = set()
    count_optional_errors = {"HTTP_404", "API_REJECTED", "API_EMPTY_DATA"}
    for mode in modes:
        result = {"home_flag": mode, "status": "in_progress", "fetched_rows": 0, "pages": 0, "reported_count": None}
        report["queries"].append(result)
        try:
            try:
                result["reported_count"] = client.count(mode)
            except ExportError as exc:
                if exc.code not in count_optional_errors:
                    raise
                result["count_error_code"] = exc.code
            offset = 0
            mode_hashes: set[str] = set()
            page_hashes: set[str] = set()
            for _ in range(args.max_pages):
                if args.delay:
                    time.sleep(args.delay)
                batch = client.page(mode, offset, args.page_size)
                result["pages"] += 1
                if not batch:
                    result["status"] = "exhausted"
                    break
                cleaned = [scrub_auth(row) for row in batch]
                batch_hash = record_hash({"page": cleaned})
                if batch_hash in page_hashes:
                    raise ExportError("REPEATED_PAGE", "서버가 같은 페이지를 반복 반환했습니다. 전체 기록 수집 완료로 처리하지 않습니다.")
                page_hashes.add(batch_hash)
                keys = [record_hash(row) for row in cleaned]
                if all(key in mode_hashes for key in keys):
                    raise ExportError("NO_PAGING_PROGRESS", "새 기록 없이 페이지가 반복되었습니다. 페이지 방식 확인이 필요합니다.")
                for key, row in zip(keys, cleaned):
                    mode_hashes.add(key)
                    if key not in hashes:
                        hashes.add(key)
                        records.append(row)
                result["fetched_rows"] += len(batch)
                result["unique_rows"] = len(mode_hashes)
                offset += len(batch)
                progress(f"  home={mode}: {result['fetched_rows']}개 응답 / 총 {len(records)}개 고유 기록")
                # Do not stop on a short page: the server may cap page sizes.
            else:
                raise ExportError("PAGE_LIMIT", "조회 페이지 제한에 도달했습니다. 부분 결과를 저장합니다.")
            expected = result["reported_count"]
            if expected is not None and len(mode_hashes) != expected:
                raise ExportError("COUNT_MISMATCH", "서버가 알린 기록 수와 실제 조회 수가 다릅니다. 누락 여부를 확인해야 합니다.")
        except ExportError as exc:
            result["status"] = "failed"
            result["error_code"] = exc.code
            if args.home_mode == "auto" and exc.code in {"HTTP_404", "API_REJECTED", "API_EMPTY_DATA", "SCAN_SCHEMA"}:
                progress(f"  home={mode}: [{exc.code}] — 다음 조회 방식도 확인합니다.")
                continue
            raise
    if any(item["status"] == "failed" for item in report["queries"]):
        raise ExportError("MODE_FAILED", "일부 조회 방식이 실패했습니다. 가져온 기록은 저장하지만 전체 추출 완료로 처리하지 않습니다.")


def flatten(record: dict, prefix: str = "") -> dict:
    """JSON Pointer column names avoid collisions between nested/literal keys."""
    out = {}
    for key, value in record.items():
        escaped = key.replace("~", "~0").replace("/", "~1")
        path = prefix + "/" + escaped
        if isinstance(value, dict) and value:
            out.update(flatten(value, path))
        elif isinstance(value, (list, dict)):
            out[path] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        else:
            out[path] = value
    return out


def excel_safe(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    stripped = value.lstrip()
    numeric = re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", stripped)
    if value.startswith(("\t", "\n", "\r")) or (stripped.startswith(("=", "+", "-", "@")) and not numeric):
        return "'" + value
    return value


def measured_at(raw: Any) -> str:
    if not isinstance(raw, str):
        return "" if raw is None else str(raw)
    if re.fullmatch(r"\d{14}", raw):
        try:
            return datetime.strptime(raw, "%Y%m%d%H%M%S").isoformat(sep=" ")
        except ValueError:
            pass
    return raw


def summary(record: dict, number: int) -> dict:
    bca = record.get("BCA") if isinstance(record.get("BCA"), dict) else {}
    mfa = record.get("MFA") if isinstance(record.get("MFA"), dict) else {}
    return {
        "record_no": number, "measurement_datetime": measured_at(record.get("DATETIMES")),
        "weight_kg": bca.get("WT"), "skeletal_muscle_mass_kg": mfa.get("SMM"),
        "body_fat_percent": mfa.get("PBF"), "body_fat_mass_kg": bca.get("BFM"),
        "bmi": mfa.get("BMI"), "total_body_water_kg": bca.get("TBW"),
        "equipment": bca.get("EQUIP"),
    }


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow([excel_safe(key) for key in fields])
        for row in rows:
            writer.writerow([excel_safe(row.get(key)) for key in fields])


def save(output: Path, records: list[dict], report: dict) -> None:
    report["finished_at_utc"] = utc_now()
    report["exported_unique_records"] = len(records)
    report["record_schema"] = shape(records[0]) if records else None
    report["summary_rows_with_weight"] = sum(summary(r, 0)["weight_kg"] is not None for r in records)
    write_json(output / "measurements.json", {
        "export_version": VERSION, "status": report["status"],
        "home_compatibility": "unverified_compare_with_app", "records": records,
    })
    all_rows = [flatten(r) for r in records]
    fields = sorted({k for row in all_rows for k in row}) or ["/DATETIMES"]
    write_csv(output / "all_fields.csv", all_rows, fields)
    summaries = [summary(r, n) for n, r in enumerate(records, 1)]
    write_csv(output / "summary.csv", summaries, list(summary({}, 0)))
    write_json(output / "diagnostic.json", report)
    lines = [
        f"실행 상태: {report['status']}", f"저장한 고유 기록: {len(records)}개",
        f"오류 코드: {report.get('error_code', '없음')}", "",
        "measurements.json: 조회된 측정값 구조 보존, 인증 필드 제외",
        "all_fields.csv: 모든 측정 필드를 펼친 CSV (엑셀용 UTF-8 BOM)",
        "summary.csv: 공개 코드에서 확인한 BCA/MFA 필드의 주요 지표",
        "diagnostic.json: 오류 코드·건수·응답 구조; 로그인 정보와 측정값은 제외", "",
        "가정용 true 옵션 및 국내 계정 호환성은 실계정 확인이 필요합니다.",
        "조회가 끝났어도 앱의 최신/최초 측정일과 기록 수를 비교하세요.",
        "요약 CSV가 비어 있고 원본에 값이 있다면 가정용 데이터 구조에 맞춘 매핑이 필요합니다.",
        "시각은 원문 기준이며 시간대/단위를 추정하거나 누락값을 계산하지 않습니다.",
        "동일한 응답 레코드만 중복 제거합니다. 수정본은 별도 행으로 남을 수 있습니다.",
    ]
    if report.get("demo"):
        lines.insert(0, "이 폴더는 가상의 데모 데이터입니다. 실제 측정값이 아닙니다.")
    (output / "RESULT.txt").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def create_output(root: Path, demo: bool) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    result = root / (("DEMO_" if demo else "inbody_") + stamp)
    result.mkdir(mode=0o700)
    return result


def read_credentials(country: str) -> tuple[str, str]:
    login_id = input("인바디 앱에 등록한 휴대전화번호 (국가번호 제외): ").strip()
    if not re.fullmatch(r"[0-9 ()-]+", login_id):
        raise ExportError("LOGIN_ID_FORMAT", "전화번호를 숫자로 입력하세요. 이메일과 +국가번호는 사용하지 않습니다.")
    login_id = re.sub(r"[ ()-]", "", login_id)
    if country == "KR" and not re.fullmatch(r"01\d{8,9}", login_id):
        raise ExportError("LOGIN_ID_FORMAT", "한국 휴대전화번호를 010…처럼 입력하세요. 번호를 자동으로 바꾸지는 않습니다.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            password = getpass.getpass("인바디 비밀번호 (입력해도 화면에 표시되지 않습니다): ")
        except getpass.GetPassWarning:
            raise ExportError("NO_SECURE_INPUT", "비밀번호를 숨길 수 있는 터미널에서 실행하세요. Windows 실행 파일을 더블클릭하면 됩니다.") from None
    if not password:
        raise ExportError("EMPTY_PASSWORD", "비밀번호가 비어 있습니다.")
    return login_id, password


def demo_records() -> list[dict]:
    return [{
        "DATETIMES": stamp, "BCA": {"WT": weight, "BFM": fat, "TBW": water, "EQUIP": "DEMO_ONLY"},
        "MFA": {"BMI": bmi, "PBF": pbf, "SMM": muscle}, "IMP": {"demo_only": True},
    } for stamp, weight, fat, water, bmi, pbf, muscle in [
        ("20260901080000", 82.0, 18.0, 46.8, 25.3, 22.0, 35.5),
        ("20260915080000", 81.5, 17.5, 46.8, 25.2, 21.5, 35.6),
    ]]


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="인바디 개인 측정 기록 추출 — 비공식 API / 국내 가정용 호환성 확인용")
    p.add_argument("--country", default="KR", help="계정 등록 국가 ISO 코드, 기본 KR")
    p.add_argument("--home-mode", choices=("auto", "true", "false"), default="auto", help="auto: true와 원본 코드의 false를 순서대로 조회")
    p.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "exports", help="결과 폴더의 상위 경로")
    p.add_argument("--page-size", type=int, default=100)
    p.add_argument("--max-pages", type=int, default=1000, help="조회 방식별 최대 페이지 수")
    p.add_argument("--delay", type=float, default=0.4, help="페이지 요청 간 대기 초")
    p.add_argument("--demo", action="store_true", help="가상 데이터로 저장 기능 확인, 서버 접속 없음")
    p.add_argument("--check-server", action="store_true", help="국가별 서버 주소만 확인, 로그인 없음")
    p.add_argument("--version", action="version", version=VERSION)
    return p


def main(argv: list[str] | None = None) -> int:
    p = parser()
    args = p.parse_args(argv)
    args.country = args.country.upper()
    if not re.fullmatch(r"[A-Z]{2}", args.country):
        p.error("country는 KR 같은 영문 두 글자입니다.")
    if not 1 <= args.page_size <= 500 or not 1 <= args.max_pages <= 10000 or not 0 <= args.delay <= 10:
        p.error("page-size: 1~500, max-pages: 1~10000, delay: 0~10")
    if args.demo and args.check_server:
        p.error("demo와 check-server는 함께 사용하지 않습니다.")
    client = InBodyClient(args.country)
    if args.check_server:
        try:
            print(f"{args.country} 서버: {client.resolve()}")
            print("국가 서버 확인만 완료했습니다. 로그인과 측정값 조회는 검증하지 않았습니다.")
            return 0
        except ExportError as exc:
            print(f"[{exc.code}] {exc}")
            return 1
    output = create_output(args.output, args.demo)
    report = {
        "program_version": VERSION, "source_commit": SOURCE_COMMIT,
        "started_at_utc": utc_now(), "country": args.country,
        "status": "in_progress", "home_mode": args.home_mode,
        "home_compatibility": "unverified_compare_with_app", "queries": [], "demo": args.demo,
    }
    records: list[dict] = []
    exit_code = 0
    try:
        if args.demo:
            records = demo_records()
            report["status"] = "demo_only"
        else:
            print("인바디 기록 추출 0.1 — 비공식 API / 가정용 호환성 확인용")
            print("먼저 휴대폰 인바디 앱에서 최신 기록 동기화를 완료하세요.")
            print("비밀번호는 이번 실행에만 사용하며 파일에 저장하지 않습니다.\n")
            client.resolve()
            report["api_host"] = client.base
            login_id, password = read_credentials(args.country)
            try:
                client.login(login_id, password)
            finally:
                del login_id, password
            print("로그인 완료. 기록을 조회합니다.")
            collect(client, report, records, args)
            if not records:
                raise ExportError("NO_RECORDS", "조회된 기록이 0개입니다. 앱 동기화 또는 가정용 API 호환성을 확인해야 합니다.")
            report["status"] = "api_queries_exhausted_verify_in_app"
    except ExportError as exc:
        report["status"] = "partial" if records else "failed"
        report["error_code"] = exc.code
        print(f"\n[{exc.code}] {exc}")
        exit_code = 2
    except (KeyboardInterrupt, EOFError):
        report["status"] = "interrupted"
        report["error_code"] = "CANCELLED"
        print("\n중단했습니다. 지금까지 조회한 결과를 저장합니다.")
        exit_code = 130
    finally:
        report["response_schemas"] = client.response_shapes
        client.close()
        save(output, records, report)
    print(f"\n저장 위치: {output.resolve()}")
    print(f"저장한 고유 기록: {len(records)}개 / 상태: {report['status']}")
    if exit_code:
        print("전체 추출 완료가 아닙니다. 오류 코드와 diagnostic.json을 확인하세요.")
    elif args.demo:
        print("데모 저장을 확인했습니다. 실제 계정/API 테스트는 수행하지 않았습니다.")
    else:
        print("앱과 최신/최초 측정일·기록 수를 비교하세요. 가정용 전체 이력 지원은 별도 확인이 필요합니다.")
    return exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except OSError:
        print("[FILE_ERROR] 결과 파일을 저장하지 못했습니다. 폴더 권한과 디스크 공간을 확인하세요.", file=sys.stderr)
        raise SystemExit(1)
