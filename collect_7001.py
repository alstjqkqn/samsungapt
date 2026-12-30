import csv
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests

KST = timezone(timedelta(hours=9))
SERVICE_KEY = os.environ["DATA_GO_KR_KEY"]
MOBILE_NO = "04012"      # 삼성2차아파트
ROUTE_ID = "200000119"   # 수원 7001번

STATION_URL = "https://apis.data.go.kr/6410000/busstationservice/v2/getBusStationListv2"
ARRIVAL_URL = "https://apis.data.go.kr/6410000/busarrivalservice/v2/getBusArrivalListv2"

RAW_CSV = Path("raw_7001.csv")
ARR_CSV = Path("arrivals_7001.csv")


def get_station_id() -> str:
    r = requests.get(
        STATION_URL,
        params={"serviceKey": SERVICE_KEY, "keyword": MOBILE_NO, "format": "json"},
        timeout=15,
    )
    r.raise_for_status()
    items = r.json()["response"]["msgBody"]["busStationList"]
    if isinstance(items, dict):
        items = [items]
    for st in items:
        if str(st.get("mobileNo", "")).strip() == MOBILE_NO:
            return str(st["stationId"])
    raise RuntimeError(f"정류장 번호 {MOBILE_NO}를 찾지 못했습니다.")


def fetch_7001(station_id: str) -> dict | None:
    r = requests.get(
        ARRIVAL_URL,
        params={"serviceKey": SERVICE_KEY, "stationId": station_id, "format": "json"},
        timeout=15,
    )
    r.raise_for_status()
    body = r.json()["response"].get("msgBody") or {}
    items = body.get("busArrivalList") or []
    if isinstance(items, dict):
        items = [items]
    for item in items:
        if str(item.get("routeId")) == ROUTE_ID:
            return item
    return None


def append_row(path: Path, header: list[str], row: list):
    exists = path.exists()
    with path.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if not exists:
            w.writerow(header)
        w.writerow(row)


def main():
    station_id = get_station_id()
    now_kst = datetime.now(KST)
    end_kst = now_kst.replace(hour=9, minute=30, second=0, microsecond=0)
    if now_kst >= end_kst:
        # 수동 테스트 실행 시 3회만 조회하고 종료
        max_loops = 3
        end_kst = now_kst + timedelta(minutes=10)
    else:
        max_loops = 999

    last_seen: dict[str, dict] = {}
    recorded_today: set[str] = set()

    for _ in range(max_loops):
        now = datetime.now(KST)
        if now > end_kst:
            break

        try:
            item = fetch_7001(station_id)
            if item:
                plate = str(item.get("plateNo1") or "")
                loc = item.get("locationNo1")
                pred_min = item.get("predictTime1")
                pred_sec = item.get("predictTimeSec1")
                seats = item.get("remainSeatCnt1")
                st_nm = item.get("stationNm1") or ""

                append_row(
                    RAW_CSV,
                    ["timestamp_kst", "plateNo1", "locationNo1", "predictTime1", "predictTimeSec1", "remainSeatCnt1", "stationNm1"],
                    [now.isoformat(timespec="seconds"), plate, loc, pred_min, pred_sec, seats, st_nm],
                )

                # 직전에 가까웠던 차량이 목록에서 사라졌거나(도착·통과) 더 먼 차량으로 바뀐 순간 기록
                for prev_plate, prev_data in list(last_seen.items()):
                    if prev_plate != plate and prev_plate not in recorded_today:
                        prev_loc = prev_data.get("locationNo1")
                        if prev_loc is not None and int(prev_loc) <= 2:
                            append_row(
                                ARR_CSV,
                                ["date", "arrival_est_kst", "plateNo", "last_locationNo", "remainSeatCnt", "last_stationNm"],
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
        except Exception as e:
            print(f"[{now.isoformat()}] error: {e}")

        time.sleep(60)


if __name__ == "__main__":
    main()
