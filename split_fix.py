"""액면분할·병합 자동 보정.

야후는 분할 직후 며칠 동안 과거 봉 일부만 수정주가로 바꾸고 나머지는 그대로 두는 경우가
있다(예: 2026-11 SOXX 3:1 분할 — 10/30 이전은 수정, 11/2~11/4는 미수정, 11/5부터 분할 후).
그러면 차트가 300% 급등 후 70% 폭락한 것처럼 보이고 모든 지표·신호가 틀어진다.

이 모듈은 저장 직전 데이터에서 "분할 비율만큼 벌어진 가격 단절"을 찾아 이전 봉들을
분할 후 기준으로 맞춘다. 야후가 데이터를 바로잡으면 단절이 사라지므로 아무것도 하지 않는다
(여러 번 돌려도 결과가 같음).

판정 기준
1) 야후 분할 기록(Ticker.splits)이 있는 경우: 그 날짜 ±20일 안에서 시가/전일종가가
   분할 비율(또는 그 역수)과 ±20% 이내로 맞는 단절을 보정한다.
2) 기록을 못 받은 경우: 2.6배 이상 단절이면서 표준 분할 비율(2,3,4,5,8,10,15,20,25,30,50
   및 역수)과 ±12% 이내로 맞을 때만 보정한다. 뉴스로 인한 2배 갭은 건드리지 않는다.
"""
import math

import pandas as pd

STD_RATIOS = [2, 3, 4, 5, 8, 10, 15, 20, 25, 30, 50]
PRICE_COLS = ("Open", "High", "Low", "Close")


def _known_splits(symbol):
    try:
        import yfinance as yf
        s = yf.Ticker(symbol).splits
        if s is None or len(s) == 0:
            return []
        out = []
        for d, r in s.items():
            r = float(r)
            if r > 0 and abs(r - 1) > 1e-6:
                out.append((pd.Timestamp(d).tz_localize(None).normalize(), r))
        return out
    except Exception:
        return []


def _match(g, c, ratios, tol):
    """g = 시가/전일종가, c = 종가/전일종가. 분할 후 가격 = 분할 전 / k 가 되는 k 반환."""
    best = None
    for k in ratios:
        err = abs(g * k - 1)
        if err < tol and abs(c * k - 1) < 0.4:
            if best is None or err < best[1]:
                best = (k, err)
    return best[0] if best else None


def fix_splits(df, symbol, known=None, log=print):
    """df: 날짜 인덱스, Open/High/Low/Close/Volume 열. 보정된 사본과 보정 내역을 반환."""
    if df is None or len(df) < 3 or not all(c in df.columns for c in PRICE_COLS):
        return df, []
    df = df.copy()
    if known is None:
        known = _known_splits(symbol)
    idx = pd.DatetimeIndex(df.index)
    idx = idx.tz_localize(None) if idx.tz is not None else idx
    fixes = []
    for _ in range(6):
        o = df["Open"].to_numpy(float)
        c = df["Close"].to_numpy(float)
        hit = None
        for i in range(1, len(df)):
            if not (c[i - 1] > 0 and o[i] > 0 and c[i] > 0):
                continue
            g, cr = o[i] / c[i - 1], c[i] / c[i - 1]
            if abs(math.log(g)) < math.log(1.6):
                continue
            k = None
            near = [r for d, r in known if abs((idx[i].normalize() - d).days) <= 20]
            if near:
                k = _match(g, cr, [x for r in near for x in (r, 1 / r)], 0.2)
            if k is None and abs(math.log(g)) >= math.log(2.6):
                k = _match(g, cr, STD_RATIOS + [1 / r for r in STD_RATIOS], 0.12)
            if k is not None:
                hit = (i, k)
                break
        if hit is None:
            break
        i, k = hit
        pos = df.index[:i]
        for col in PRICE_COLS:
            df.loc[pos, col] = df.loc[pos, col] / k
        if "Volume" in df.columns:
            df.loc[pos, "Volume"] = df.loc[pos, "Volume"] * k
        d = idx[i].date()
        desc = f"{d} 이전 봉 ÷{k:g}" if k >= 1 else f"{d} 이전 봉 ×{1 / k:g}"
        fixes.append(desc)
        log(f"  [분할 보정] {symbol}: {desc}")
    return df, fixes
