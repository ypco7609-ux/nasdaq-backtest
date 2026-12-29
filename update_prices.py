#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""나스닥 포트폴리오 백테스트 · Yahoo Finance 조정종가 수집 스크립트

- 표준 라이브러리만 사용(pip 불필요, GitHub Actions 그대로 실행 가능).
- 13종목 Yahoo Finance 일봉(조정종가 adjclose, 종가 close, 배당 dividends)을 받아
  백테스트 HTML이 그대로 읽는 압축 형식(data/prices.json, schema nasdaq-backtest-prices-v1)으로 저장합니다.

data/prices.json 구조(HTML 내장 L8과 같은 모양):
{
  "schema": "nasdaq-backtest-prices-v1",
  "generated_at": "2026-12-29T14:30:00+09:00",
  "as_of": "2026-12-28",
  "source": "Yahoo Finance chart API (adjusted close, dividends)",
  "d0": "1993-01-29",          # 날짜 배열의 첫 날
  "gaps": "311113...",         # d0부터 하루씩 누적한 일수(각 글자 = 앞 날짜와의 차이 일수)
  "series": { "Qqq": {"s": 123, "a": [...], "c": [...], "dv": [[i, 금액], ...]}, ... },
  "meta":   { "TQQQ": ["TQQQ · 나스닥100 3배 레버리지", "2010-02-11", "2026-12-28", 54.01], ... }
}
  - a  = 조정종가(adjclose), c = 원 종가(배당 반영 종목 QQQI·JEPI·JEPQ만), dv = 배당(해당 종목 배열 인덱스, 1주당 금액)
  - s  = 날짜 배열에서 해당 종목 첫 봉의 위치(그 뒤로는 거래일이 연속)

사용 예:
  python3 update_prices.py                         # data/prices.json 갱신
  python3 update_prices.py --out data/prices.json --allow-partial
  python3 update_prices.py --dry-run               # 파일 쓰지 않고 요약만
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------- 설정
SYMBOLS = [
    "TQQQ", "QQQ", "QQQI", "JEPI", "JEPQ", "NVDA", "FNGU",
    "QLD", "SPY", "TLT", "SHY", "BIL", "GLD",
]
# 배당을 주식 수 기준으로 따로 계산하는 종목(HTML의 divSyms와 동일). 나머지는 조정종가에 배당이 녹아 있음.
DIV_SYMBOLS = ("QQQI", "JEPI", "JEPQ")
NAMES = {
    "TQQQ": "TQQQ · 나스닥100 3배 레버리지",
    "QQQ": "QQQ · 나스닥100",
    "QQQI": "QQQI · 나스닥100 커버드콜 월배당",
    "JEPI": "JEPI · S&P 500 커버드콜 월배당",
    "JEPQ": "JEPQ · 나스닥100 커버드콜 월배당",
    "NVDA": "NVDA · 엔비디아",
    "FNGU": "FNGU · FANG+ 3배 레버리지 ETN",
    "QLD": "QLD · 나스닥100 2배 레버리지",
    "SPY": "SPY · S&P 500",
    "TLT": "TLT · 미국 장기국채 (20년+)",
    "SHY": "SHY · 미국 단기국채 (1-3년)",
    "BIL": "BIL · 미국 초단기국채 (1-3개월)",
    "GLD": "GLD · 금",
}
YAHOO_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    "?period1=631152000&period2=9999999999&interval=1d&events=div,splits&includeAdjustedClose=true"
)
USER_AGENT = "Mozilla/5.0 (compatible; HatchSpace/1.0)"
KST = timezone(timedelta(hours=9))
SCHEMA = "nasdaq-backtest-prices-v1"


# ---------------------------------------------------------------- 날짜(뉴욕 거래일)
def _nth_sunday_utc(year: int, month: int, nth: int) -> datetime:
    d = datetime(year, month, 1, tzinfo=timezone.utc)
    # weekday(): 월=0 ... 일=6
    first_sun = 1 + (6 - d.weekday()) % 7
    return datetime(year, month, first_sun + 7 * (nth - 1), tzinfo=timezone.utc)


def ny_date(ts: float) -> str:
    """유닉스 타임스탬프 → 미국 동부(America/New_York) 날짜 문자열(YYYY-MM-DD). tzdata 없이 DST 규칙 계산."""
    dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
    y = dt.year
    # 미국 서머타임: 3월 두 번째 일요일 07:00 UTC ~ 11월 첫 번째 일요일 06:00 UTC
    start = _nth_sunday_utc(y, 3, 2) + timedelta(hours=7)
    end = _nth_sunday_utc(y, 11, 1) + timedelta(hours=6)
    offset = -4 if start <= dt < end else -5
    return (dt + timedelta(hours=offset)).strftime("%Y-%m-%d")


def _num(v) -> float:
    """HTML 내장 데이터와 같은 수준으로 반올림(유효숫자 6자리)."""
    return float(format(float(v), ".6g"))


# ---------------------------------------------------------------- Yahoo 수집
def fetch_chart(symbol: str, timeout: float = 25.0, retries: int = 2, sleep: float = 0.4) -> dict:
    """Yahoo Finance chart API에서 한 종목을 받아 {'dates','adj','close','dv'}로 돌려준다."""
    url = YAHOO_URL.format(symbol=symbol)
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as res:
                data = json.loads(res.read().decode("utf-8"))
            break
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(max(sleep, 0.5) * (attempt + 1) + 0.5)
                continue
            raise RuntimeError(f"{symbol}: Yahoo 요청 실패 ({exc})") from exc

    try:
        chart = data["chart"]
        if chart.get("error"):
            raise RuntimeError(f"{symbol}: Yahoo 오류 {chart['error']}")
        res = chart["result"][0]
        ts = res["timestamp"]
        quote = res["indicators"]["quote"][0]
        closes = quote.get("close") or []
        adj_block = (res["indicators"].get("adjclose") or [{}])[0]
        adjs = adj_block.get("adjclose") or []
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"{symbol}: Yahoo 응답 형식이 예상과 다릅니다 ({exc})") from exc

    dates, adj, close = [], [], []
    for i, t in enumerate(ts):
        a = adjs[i] if i < len(adjs) else None
        c = closes[i] if i < len(closes) else None
        if a is None or c is None:
            continue  # 거래 없는 날/불량 봉은 건너뜀
        d = ny_date(t)
        if dates and dates[-1] == d:
            adj[-1], close[-1] = a, c  # 같은 날짜가 두 번 오면 마지막 값 사용
            continue
        dates.append(d)
        adj.append(a)
        close.append(c)
    if len(dates) < 2:
        raise RuntimeError(f"{symbol}: 유효한 일봉이 2개 미만입니다")

    # 배당: 이벤트 날짜(뉴욕)에 해당하거나 그 다음 거래일 봉에 귀속(내장 데이터와 같은 방식)
    dv = {}
    events = (res.get("events") or {}).get("dividends") or {}
    for ev in events.values():
        try:
            amount = float(ev["amount"])
            edate = ny_date(ev["date"])
        except (KeyError, TypeError, ValueError):
            continue
        if amount <= 0:
            continue
        k = bisect.bisect_left(dates, edate)
        if k >= len(dates):
            continue
        dv[k] = dv.get(k, 0.0) + amount
    return {"dates": dates, "adj": adj, "close": close, "dv": dv, "source": symbol}


# ---------------------------------------------------------------- 압축 형식
def build_payload(charts: dict, generated_at: str | None = None) -> dict:
    """종목별 시계열(dict)을 HTML이 읽는 압축 형식으로 묶는다."""
    if not charts:
        raise ValueError("종목 데이터가 없습니다")
    all_dates = sorted(set().union(*[set(c["dates"]) for c in charts.values()]))
    index = {d: i for i, d in enumerate(all_dates)}
    gaps = []
    prev = datetime.strptime(all_dates[0], "%Y-%m-%d")
    for d in all_dates[1:]:
        cur = datetime.strptime(d, "%Y-%m-%d")
        gap = (cur - prev).days
        if gap < 1 or gap > 9:
            raise ValueError(f"거래일 간격이 이상합니다: {prev:%Y-%m-%d} → {d} ({gap}일)")
        gaps.append(str(gap))
        prev = cur

    series, meta = {}, {}
    for sym in SYMBOLS:
        if sym not in charts:
            continue
        c = charts[sym]
        s0 = index[c["dates"][0]]
        for i, d in enumerate(c["dates"]):
            if all_dates[s0 + i] != d:
                raise ValueError(f"{sym}: 날짜가 공통 달력과 어긋납니다 ({d})")
        entry = {"s": s0, "a": [_num(v) for v in c["adj"]]}
        if sym in DIV_SYMBOLS:
            entry["c"] = [_num(v) for v in c["close"]]
            entry["dv"] = [[int(k), _num(amt)] for k, amt in sorted(c["dv"].items()) if amt > 0]
        series[sym] = entry
        meta[sym] = [
            NAMES.get(sym, sym),
            c["dates"][0],
            c["dates"][-1],
            round(float(c["close"][-1]) + 1e-9, 2),
        ]
    as_of = max(m[2] for m in meta.values())
    return {
        "schema": SCHEMA,
        "generated_at": generated_at or datetime.now(KST).replace(microsecond=0).isoformat(),
        "as_of": as_of,
        "source": "Yahoo Finance chart API (adjusted close, dividends)",
        "d0": all_dates[0],
        "gaps": "".join(gaps),
        "series": series,
        "meta": meta,
    }


def charts_from_payload(payload: dict) -> dict:
    """기존 prices.json을 다시 charts 딕셔너리로 되돌린다(부분 실패 종목 보존용)."""
    d0 = datetime.strptime(payload["d0"], "%Y-%m-%d")
    dates = [payload["d0"]]
    cur = d0
    for ch in str(payload.get("gaps", "")):
        cur = cur + timedelta(days=int(ch))
        dates.append(cur.strftime("%Y-%m-%d"))
    out = {}
    for sym, entry in (payload.get("series") or {}).items():
        s0 = int(entry["s"])
        a = entry["a"]
        ds = dates[s0:s0 + len(a)]
        if len(ds) != len(a):
            continue
        dv = {int(k): float(v) for k, v in (entry.get("dv") or [])}
        close = entry.get("c") or a
        out[sym] = {"dates": ds, "adj": [float(v) for v in a], "close": [float(v) for v in close], "dv": dv}
    return out


# ---------------------------------------------------------------- main
def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Yahoo Finance 조정종가 → data/prices.json 갱신")
    ap.add_argument("--out", default="data/prices.json", help="출력 파일(기본 data/prices.json)")
    ap.add_argument("--symbols", default="", help="쉼표로 구분한 종목(생략 시 13종목 전체)")
    ap.add_argument("--sleep", type=float, default=0.4, help="종목 사이 대기(초)")
    ap.add_argument("--timeout", type=float, default=25.0, help="Yahoo 요청 시간제한(초)")
    ap.add_argument("--retries", type=int, default=2, help="Yahoo 실패 시 재시도 횟수")
    ap.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 요약만 출력")
    ap.add_argument("--allow-partial", action="store_true", help="일부 종목 실패 시 기존 파일의 해당 종목으로 메움")
    ap.add_argument("--quiet", action="store_true")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] or list(SYMBOLS)
    bad = [s for s in symbols if s not in SYMBOLS]
    if bad:
        print(f"[prices] 허용되지 않은 종목: {', '.join(bad)}", file=sys.stderr)
        return 2

    charts, failed = {}, []
    for i, sym in enumerate(symbols):
        try:
            charts[sym] = fetch_chart(sym, timeout=args.timeout, retries=args.retries, sleep=args.sleep)
            c = charts[sym]
            if not args.quiet:
                print(f"[prices] {sym:5s} {c['dates'][0]}~{c['dates'][-1]}  n={len(c['dates'])}  "
                      f"lastClose={c['close'][-1]:.2f}  divs={len(c['dv'])}")
        except Exception as exc:  # noqa: BLE001 - 실패 종목은 모아서 보고
            failed.append(sym)
            print(f"[prices] {sym}: 실패 - {exc}", file=sys.stderr)
        if i < len(symbols) - 1 and args.sleep > 0:
            time.sleep(args.sleep)

    if failed:
        if not args.allow_partial:
            print(f"[prices] 실패 종목 {len(failed)}개({', '.join(failed)}) - 파일을 쓰지 않습니다.", file=sys.stderr)
            return 1
        merged = charts_from_payload(json.load(open(args.out, encoding="utf-8"))) if os.path.exists(args.out) else {}
        for sym in failed:
            if sym in merged:
                charts[sym] = merged[sym]
                print(f"[prices] {sym}: 기존 파일 값으로 유지")
        still = [s for s in symbols if s not in charts]
        if still:
            print(f"[prices] 기존 파일에도 없어 채우지 못한 종목: {', '.join(still)}", file=sys.stderr)
            return 1

    try:
        payload = build_payload(charts)
    except Exception as exc:  # noqa: BLE001
        print(f"[prices] 조립 실패: {exc}", file=sys.stderr)
        return 1

    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    data = text.encode("utf-8")
    total_bars = sum(len(v["a"]) for v in payload["series"].values())
    print(f"[prices] as_of={payload['as_of']} symbols={len(payload['series'])} dates={len(payload['gaps']) + 1} "
          f"bars={total_bars} bytes={len(data)}")
    if args.dry_run:
        print("[prices] --dry-run: 파일을 쓰지 않았습니다")
        return 0

    out_path = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "wb") as f:
        f.write(data)
    os.replace(tmp_path, out_path)
    print(f"[prices] 저장: {args.out} ({len(data):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
