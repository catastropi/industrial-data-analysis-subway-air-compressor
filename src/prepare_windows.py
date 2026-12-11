"""원본 CSV(10초 간격 센서 기록)를 1시간 윈도우 특징표로 바꾼다.

순서
1. 운전 상태 정의: 정지(0) / 무부하(1) / 부하(2)
2. 1시간 윈도우별로 센서 요약값(RAW)과 운전 특징(CYCLE) 계산
3. 센서 값이 통째로 고정된 윈도우(frozen) 제외
4. 공식 고장 밖에서 누출과 비슷하게 움직인 윈도우에 leaklike 표시

실행:  python src/prepare_windows.py --csv MetroPT3_AirCompressor_.csv
"""
import argparse
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from config import ANALOG, DIGITAL, RAW, FAILURES, GAP_SEC, CYCLE, F32_COLS


def load_raw(csv_path):
    """CSV를 읽고 운전 상태와 고장 라벨을 붙인다."""
    df = pd.read_csv(csv_path, index_col=0, parse_dates=["timestamp"]).reset_index(drop=True)
    df[ANALOG] = df[ANALOG].astype("float32")
    df[DIGITAL] = df[DIGITAL].astype("int8")
    dt = df.timestamp.diff().dt.total_seconds()
    df["segment_id"] = (dt > GAP_SEC).cumsum().astype("int16")                      # 60초 이상 끊기면 새 구간
    # 0 정지(전류 0.5A 이하), 2 부하(COMP==0, 흡기밸브 열림), 1 무부하(나머지)
    df["state"] = np.where(df.Motor_current <= 0.5, 0, np.where(df.COMP == 0, 2, 1)).astype("int8")
    df["event"] = -1
    for k, (s, e) in enumerate(FAILURES):
        df.loc[df.timestamp.between(s, e), "event"] = k
    df["is_failure"] = (df.event >= 0).astype("int8")
    return df


def build_windows(df, freq="1h", min_cov_h=0.5):
    d = df.copy()
    first = d.segment_id != d.segment_id.shift()
    d["dt"] = d.timestamp.diff().dt.total_seconds(); d.loc[first, "dt"] = np.nan
    ps = d.groupby("segment_id").state.shift(1)                                   # 같은 구간 내 직전 상태
    d["is_start"] = ((d.state == 2) & ps.notna() & (ps != 2)).astype("int8")        # 부하 진입 이벤트
    dTP3 = d.groupby("segment_id").TP3.diff() / d.dt * 60                           # TP3 변화율 (bar/min)
    ok = (d.dt <= 15) & (ps == d.state)
    for s, nm in [(0, "r_off"), (1, "r_offl"), (2, "r_load")]:
        d[nm] = dTP3.where(ok & (d.state == s))
    d["oil_on"] = d.Oil_temperature.where(d.state > 0); d["mot_load"] = d.Motor_current.where(d.state == 2)
    for s, nm in [(0, "p_off"), (1, "p_offl"), (2, "p_load")]:
        d[nm] = (d.state == s).astype("float32")
    d["win"] = d.timestamp.dt.floor(freq)
    ep_start = (d.state == 2) & (ps != 2)
    d["ep"] = np.where(d.state == 2, ep_start.cumsum(), -1)                          # 부하 에피소드 번호
    inw = d[d.ep >= 0].groupby(["win", "ep"]).size() * 10                            # 윈도우 안에서 잘린 부하 구간 길이(초)
    ep_agg = inw.groupby(level="win").agg(load_len_mean="mean", load_len_max="max")
    g = d.groupby("win")
    W = pd.DataFrame({"n": g.size()}); W["cov_h"] = W.n * 10 / 3600
    for c in RAW:
        W[f"{c}_mean"] = g[c].mean(); W[f"{c}_std"] = g[c].std()
    cyc = pd.DataFrame({
        "load_ratio": g.p_load.mean(), "offload_ratio": g.p_offl.mean(), "off_ratio": g.p_off.mean(),
        "starts_per_h": g.is_start.sum() / W.cov_h,
        "tp3_rate_off": g.r_off.mean(), "tp3_rate_offload": g.r_offl.mean(), "tp3_rate_load": g.r_load.mean(),
        "tp3_range": g.TP3.max() - g.TP3.min(),
        "oil_on_mean": g.oil_on.mean(), "motor_load_mean": g.mot_load.mean()}).join(ep_agg)
    cyc[["load_len_mean", "load_len_max"]] = cyc[["load_len_mean", "load_len_max"]].fillna(0)   # 부하가 없던 윈도우는 0초
    rate_cols = ["tp3_rate_off", "tp3_rate_offload", "tp3_rate_load"]
    cyc[rate_cols] = cyc[rate_cols].fillna(0)                                         # 해당 상태가 없던 윈도우는 변화율 0
    W = W.join(cyc)
    W["fail_frac"] = g.is_failure.mean(); W["event"] = g.event.max()
    W = W[W.cov_h >= min_cov_h].copy()                                              # 커버리지 50% 미만 윈도우 제외
    W["y"] = (W.fail_frac >= .5).astype(int)
    W = W[(W.fail_frac == 0) | (W.fail_frac >= .5)].copy()                          # 고장 경계에 걸친 윈도우 제외
    W["month"] = W.index.to_period("M")
    return W


def drop_frozen(W):
    """TP3, 오일 온도, 모터 전류의 표준편차가 모두 정확히 0인 윈도우를 뺀다."""
    flat = (W.TP3_std == 0) & (W.Oil_temperature_std == 0) & (W.Motor_current_std == 0)
    return W[~flat].copy(), int(flat.sum())


def add_leaklike(W):
    """한 시간 동안 압축기가 거의 꺼지지 않고(정지 2% 미만) 부하 비율이 30%를 넘으면 1."""
    W = W.copy()
    W["leaklike"] = ((W.off_ratio < 0.02) & (W.load_ratio > 0.3)).astype(int)
    return W


def make_windows(csv_path):
    df = load_raw(csv_path)
    W = build_windows(df)
    W, n_frozen = drop_frozen(W)
    W = add_leaklike(W)
    return W, n_frozen


def read_windows(path):
    """저장해 둔 윈도우 표를 읽는다. float32였던 열은 float32로 되돌린다."""
    W = pd.read_csv(path, index_col="window_start", parse_dates=True)
    W[F32_COLS] = W[F32_COLS].astype("float32")
    W["month"] = W.index.to_period("M")
    return W


def find_csv(path):
    """CSV 경로가 없으면 같은 폴더의 zip(metropt_3_dataset.zip)에서 꺼낸다."""
    p = Path(path)
    if p.exists():
        return p
    z = p.parent / "metropt_3_dataset.zip"
    if z.exists():
        with zipfile.ZipFile(z) as zf:
            name = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
            zf.extract(name, p.parent)
        return p.parent / name
    raise FileNotFoundError(f"{path} 또는 {z} 를 찾을 수 없습니다")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True, help="MetroPT-3 원본 CSV 경로")
    ap.add_argument("--out", default="data/processed/metropt3_windows_1h.csv")
    a = ap.parse_args()
    W, n_frozen = make_windows(find_csv(a.csv))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    W.index.name = "window_start"
    W.to_csv(a.out)
    print(f"윈도우 {len(W)}개 (양성 {int(W.y.sum())}개), frozen 제외 {n_frozen}개 -> {a.out}")
