import csv
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote
import requests

KST = timezone(timedelta(hours=9))
SERVICE_KEY = unquote(os.environ["DATA_GO_KR_KEY"].strip())
MOBILE_NO = "04012"      # 삼성2차아파트
ROUTE_ID = "200000119"   # 수원 7001번

STATION_URLS = [
    "https://apis.data.go.kr/6410000/busstationservice/v2/getBusStationListv2",
    "http://apis.data.go.kr/6410000/busstationservice/v2/getBusStationListv2",
]
ARRIVAL_URLS = [
    "https://apis.data.go.kr/6410000/busarrivalservice/v2/getBusArrivalListv2",
    "http://apis.data.go.kr/6410000/busarrivalservice/v2/getBusArrivalListv2",
]

RAW_CSV = Path("raw_7001.csv")
ARR_CSV = Path("arrivals_7001.csv")
RAW_HEADER = ["timestamp_kst", "plateNo1", "locationNo1", "predictTime1", "predictTimeSec1", "remainSeatCnt1", "stationNm1"]
ARR_HEADER = ["date", "arrival_est_kst", "plateNo", "last_locationNo", "remainSeatCnt", "last_stationNm"]


def ensure_header(path: Path, header: list[str]):
    if not path.exists():
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(header)


def append_row(path: Path, row: list):
    with path.open("a", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerow(row)


def get_json_with_retry(urls: list[str], params: dict, retries: int = 3) -> dict:
    last_err = None
    for attempt in range(1, retries + 1):
        for url in urls:
            try:
                r = requests.get(url, params=params, timeout=30)
                r.raise_for_status()
                return r.json()
            except Exception as e:
                last_err = e
                print(f"요청 실패 (시도 {attempt}/{retries}, {url.split(':')[0]}): {e}", flush=True)
        if attempt < retries:
            time.sleep(5)
    raise RuntimeError(f"모든 API 요청 실패: {last_err}")


def get_station_id() -> str:
    data = get_json_with_retry(
        STATION_URLS,
        {"serviceKey": SERVICE_KEY, "keyword": MOBILE_NO, "format": "json"},
    )
    items = data["response"]["msgBody"]["busStationList"]
    if isinstance(items, dict):
        items = [items]
    for st in items:
        if str(st.get("mobileNo", "")).strip() == MOBILE_NO:
            print(f"정류장 확인: {st.get('stationName')} (ID={st['stationId']})", flush=True)
            return str(st["stationId"])
    raise RuntimeError(f"정류장 번호 {MOBILE_NO}를 찾지 못했습니다.")


def fetch_7001(station_id: str) -> tuple[dict | None, list[str]]:
    data = get_json_with_retry(
        ARRIVAL_URLS,
        {"serviceKey": SERVICE_KEY, "stationId": station_id, "format": "json"},
    )
    body = data["response"].get("msgBody") or {}
    items = body.get("busArrivalList") or []
    if isinstance(items, dict):
        items = [items]
    found_routes = [f"{i.get('routeName')}({i.get('routeId')})" for i in items]
    for item in items:
        if str(item.get("routeId")) == ROUTE_ID or str(item.get("routeName", "")).strip() == "7001":
            return item, found_routes
    return None, found_routes


def main():
    ensure_header(RAW_CSV, RAW_HEADER)
    ensure_header(ARR_CSV, ARR_HEADER)

    station_id = get_station_id()
    now_kst = datetime.now(KST)
    end_kst = now_kst.replace(hour=9, minute=30, second=0, microsecond=0)
    if now_kst >= end_kst:
        max_loops = 3
        end_kst = now_kst + timedelta(minutes=10)
    else:
        max_loops = 999

    last_seen: dict[str, dict] = {}
    recorded_today: set[str] = set()

    for idx in range(max_loops):
        now = datetime.now(KST)
        if now > end_kst:
            break

        try:
            item, routes = fetch_7001(station_id)
            if item:
                plate = str(item.get("plateNo1") or "")
                loc = item.get("locationNo1")
                pred_min = item.get("predictTime1")
                pred_sec = item.get("predictTimeSec1")
                seats = item.get("remainSeatCnt1")
                st_nm = item.get("stationNm1") or ""

                append_row(
                    RAW_CSV,
                    [now.isoformat(timespec="seconds"), plate, loc, pred_min, pred_sec, seats, st_nm],
                )
                print(f"[{now:%H:%M:%S}] 7001 기록: 차량={plate}, {loc}전({pred_min}분), 잔여={seats}석", flush=True)

                for prev_plate, prev_data in list(last_seen.items()):
                    if prev_plate != plate and prev_plate not in recorded_today:
                        prev_loc = prev_data.get("locationNo1")
                        if prev_loc is not None and int(prev_loc) <= 2:
                            append_row(
                                ARR_CSV,
                                [
                                    now.strftime("%Y-%m-%d"),
                                    prev_data["ts"],
                                    prev_plate,
                                    prev_loc,
                                    prev_data["remainSeatCnt1"],
                                    prev_data["stationNm1"],
                                ],
                            )
                            recorded_today.add(prev_plate)

                if plate:
                    last_seen[plate] = {
                        "ts": now.isoformat(timespec="seconds"),
                        "locationNo1": loc,
                        "remainSeatCnt1": seats,
                        "stationNm1": st_nm,
                    }
            else:
                print(f"[{now:%H:%M:%S}] 7001 없음 (조회된 노선: {routes})", flush=True)
        except Exception as e:
            print(f"[{now:%H:%M:%S}] error: {e}", flush=True)

        if idx < max_loops - 1:
            time.sleep(60)


if __name__ == "__main__":
    main()
