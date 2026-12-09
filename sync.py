#!/usr/bin/env python3
"""인바디 최신 기록을 조회해 docs/data.json 에 합칩니다 (자동 실행용).

로그인 정보는 환경변수로만 받습니다. 파일·로그에 남기지 않습니다.
  INBODY_LOGIN_ID   인바디 앱에 등록한 휴대전화번호 (예: 010…)
  INBODY_PASSWORD   인바디 비밀번호
  INBODY_COUNTRY    선택, 기본 KR

종료 코드: 0 = 정상(변경 유무와 무관), 2 = 조회 실패.
로그는 공개될 수 있으므로 측정값·전화번호는 출력하지 않습니다.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from inbody_export import ExportError, InBodyClient

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "docs" / "data.json"
PAGE_SIZE = 100  # 서버가 한 번에 돌려주는 최신 기록 수. 과거 기록은 data.json 에 이미 있습니다.

# 웹페이지 필드 -> (API 묶음, API 필드). 기존 사이트 값과 99건 대조해 일치를 확인했습니다.
FIELDS = {
    "score": ("WC", "TOT_SCORE"), "bmr": ("WC", "BMR"), "weight": ("BCA", "WT"),
    "muscle": ("MFA", "SMM"), "fat": ("BCA", "BFM"), "bmi": ("MFA", "BMI"),
    "pbf": ("MFA", "PBF"), "whr": ("MFA", "WHR"), "visceral": ("WC", "VFL"),
    "water": ("BCA", "TBW"), "protein": ("BCA", "PROTEIN"), "mineral": ("BCA", "MINERAL"),
}


def number(raw) -> float | int | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return int(value) if value == int(value) else value


def to_record(raw: dict) -> dict | None:
    stamp = raw.get("DATETIMES")
    if not isinstance(stamp, str) or not re.fullmatch(r"\d{14}", stamp):
        return None
    try:
        measured = datetime.strptime(stamp, "%Y%m%d%H%M%S")
    except ValueError:
        return None
    record = {"measuredAt": measured.isoformat()}
    for name, (group, key) in FIELDS.items():
        block = raw.get(group)
        record[name] = number(block.get(key)) if isinstance(block, dict) else None
    if not record["weight"]:  # 체중이 없거나 0이면 유효한 측정이 아님
        return None
    return record


def fetch_latest(login_id: str, password: str, country: str) -> list[dict]:
    client = InBodyClient(country)
    try:
        client.resolve()
        client.login(login_id, password)
        last_error: ExportError | None = None
        for mode in ("true", "false"):
            try:
                return client.page(mode, 0, PAGE_SIZE)
            except ExportError as exc:
                last_error = exc
        raise last_error  # type: ignore[misc]
    finally:
        client.close()


def merge(existing: list[dict], fresh: list[dict]) -> tuple[list[dict], int, int]:
    by_time = {r["measuredAt"]: r for r in existing}
    added = updated = 0
    for record in fresh:
        old = by_time.get(record["measuredAt"])
        if old is None:
            added += 1
        elif old != record:
            updated += 1
        else:
            continue
        by_time[record["measuredAt"]] = record
    return [by_time[k] for k in sorted(by_time)], added, updated


def main() -> int:
    login_id = re.sub(r"[ ()-]", "", os.environ.get("INBODY_LOGIN_ID", ""))
    password = os.environ.get("INBODY_PASSWORD", "")
    country = os.environ.get("INBODY_COUNTRY", "KR").upper()
    if not login_id or not password:
        print("[NO_CREDENTIALS] INBODY_LOGIN_ID / INBODY_PASSWORD 환경변수가 필요합니다.")
        return 2

    current = json.loads(DATA_PATH.read_text(encoding="utf-8")) if DATA_PATH.exists() else {"records": []}
    try:
        raw = fetch_latest(login_id, password, country)
    except ExportError as exc:
        print(f"[{exc.code}] {exc}")
        return 2

    fresh = [r for r in map(to_record, raw) if r]
    if raw and not fresh:
        print("[MAPPING_FAILED] 기록은 받았지만 해석하지 못했습니다. API 구조가 바뀌었을 수 있습니다.")
        return 2

    records, added, updated = merge(current.get("records", []), fresh)
    print(f"조회 {len(raw)}건 / 새 기록 {added}건 / 수정 {updated}건 / 전체 {len(records)}건")
    if added or updated:
        payload = {"updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"), "records": records}
        DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
        DATA_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("data.json 을 갱신했습니다.")
    else:
        print("변경 없음.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
