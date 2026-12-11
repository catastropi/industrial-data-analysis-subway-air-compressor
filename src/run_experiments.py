"""발표에서 쓴 핵심 비교 두 가지를 LR과 RF로 다시 돌린다.

1. 입력 표현 비교: 센서 요약(RAW, RAW_VIF) vs 운전 흐름(CYCLE_S), expanding 고정
2. 학습 기간 비교: static / expanding / sliding 1개월 / sliding 2개월 (공식 라벨, 정리한 라벨)

실행 (윈도우 표가 이미 있을 때):
    python src/run_experiments.py --windows data/processed/metropt3_windows_1h.csv
원본 CSV에서 바로 시작하려면:
    python src/run_experiments.py --csv MetroPT3_AirCompressor_.csv
"""
import argparse
import warnings
from pathlib import Path

import pandas as pd

from evaluation import run_policy, relabel
from prepare_windows import make_windows, find_csv, read_windows

warnings.filterwarnings("ignore")

POLICIES = [("static (Feb-Apr)", dict(policy="static")), ("expanding", dict(policy="expanding")),
            ("sliding k=1", dict(policy="sliding", k=1)), ("sliding k=2", dict(policy="sliding", k=2))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", help="prepare_windows.py 가 만든 CSV")
    ap.add_argument("--csv", help="원본 CSV (windows 가 없을 때)")
    ap.add_argument("--out", default="results")
    ap.add_argument("--skip-policy", action="store_true", help="입력 표현 비교만 실행")
    a = ap.parse_args()
    if a.windows:
        W = read_windows(a.windows)
    elif a.csv:
        W, _ = make_windows(find_csv(a.csv))
    else:
        ap.error("--windows 또는 --csv 가 필요합니다")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)

    rep = {}
    for kind in ["LR", "RF"]:
        for fs in ["RAW", "RAW_VIF", "CYCLE_S"]:
            r = run_policy(W, "expanding", fs, kind=kind)
            rep[(kind, fs)] = {"AUC": float(r["AUC"]), "AP": float(r["AP"]), "detected": r["detected"]}
    rep = pd.DataFrame(rep).T.round(3); rep.index.names = ["모델", "피처"]
    print("\n[입력 표현 비교] expanding, 5·6·7월 평균")
    print(rep.AP.unstack("피처")[["RAW", "RAW_VIF", "CYCLE_S"]].astype(float))
    rep.to_csv(out / "input_representation.csv")

    if a.skip_policy:
        return
    rows = []
    for kind in ["LR", "RF"]:
        for fs in ["RAW_VIF", "CYCLE_S"]:
            for lab, prep in [("official", None), ("relabeled", relabel)]:
                row = {"모델": kind, "피처": fs, "라벨": lab}
                for name, kw in POLICIES:
                    row[name] = float(run_policy(W, fs=fs, kind=kind, prep=prep, **kw)["AP"])
                rows.append(row)
    P = pd.DataFrame(rows).set_index(["라벨", "모델", "피처"]).round(3)
    P["최소~최대 폭"] = (P.max(axis=1) - P.min(axis=1)).round(3)
    print("\n[학습 기간 비교] AP")
    print(P)
    P.to_csv(out / "policy_ap.csv")


if __name__ == "__main__":
    main()
