"""피처 세트, 모델, 월 단위 Rolling Origin 평가, 학습 기간 정책 비교.

노트북의 4절(평가 설계)과 8절(드리프트와 재학습)에서 쓰는 함수를 모았다.
W 는 prepare_windows.make_windows() 가 돌려주는 1시간 윈도우 표다.
"""
import numpy as np
import pandas as pd
from scipy.stats import ks_2samp
from sklearn.decomposition import PCA
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.preprocessing import StandardScaler
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.tools.tools import add_constant

from config import SEED, CYCLE, RAWF, CYCLE_S


class ClipScaler(StandardScaler):
    """표준화한 뒤 ±5에서 자른다. 변동이 거의 없는 열이 극단값으로 커지는 것을 막는다."""
    def transform(self, X, copy=None):
        return np.clip(super().transform(X), -5, 5)


# ---------------------------------------------------------------- 피처와 모델
def vif_prune(X, thresh=10.0):
    Z = X.fillna(X.median()); Z = Z.loc[:, Z.std() > 0]; cols = list(Z.columns)
    while len(cols) > 2:
        M = add_constant(Z[cols])
        v = pd.Series([variance_inflation_factor(M.values, i) for i in range(1, M.shape[1])], index=cols)
        if v.max() < thresh:
            break
        cols.remove(v.idxmax())
    return cols


FEATSETS = {"RAW": RAWF, "CYCLE": CYCLE, "CYCLE_S": CYCLE_S, "ALL": RAWF + CYCLE,
            "LOAD1": ["load_ratio"], "COMP1": ["COMP_mean"]}


def feature_cols(fs, Wtr):
    if fs in FEATSETS:
        return FEATSETS[fs]
    if fs == "RAW_PCA":
        return RAWF
    if fs == "RAW_VIF":
        return vif_prune(Wtr[RAWF])
    raise ValueError(fs)


def get_clf(kind, C=1.0):
    if kind == "LR":
        return LogisticRegression(C=C, class_weight="balanced", max_iter=5000)
    return RandomForestClassifier(n_estimators=300, max_depth=6, min_samples_leaf=3,
                                  class_weight="balanced_subsample", random_state=SEED, n_jobs=-1)


def fit_predict(kind, fs, Wtr, ytr, Wte):
    cols = feature_cols(fs, Wtr)
    imp, sc = SimpleImputer(strategy="median"), ClipScaler()
    Xtr = sc.fit_transform(imp.fit_transform(Wtr[cols])); Xte = sc.transform(imp.transform(Wte[cols]))
    if fs == "RAW_PCA":
        pca = PCA(n_components=0.95, random_state=SEED); Xtr = pca.fit_transform(Xtr); Xte = pca.transform(Xte)
    return get_clf(kind).fit(Xtr, ytr).predict_proba(Xte)[:, 1], Xtr.shape[1]


# ---------------------------------------------------------------- 평가 지표
def evaluate(Wte, s, fpr=0.01, thr=None):
    """공식 라벨 기준 AUC/AP와, 정상 윈도우의 1%를 알람으로 허용하는 운영점에서의 탐지 결과."""
    s = np.asarray(s, float); y = Wte.y.values
    cand = ((Wte.y == 0) & (Wte.leaklike == 1)).values                              # 누출과 비슷한 미보고 구간
    clean = ((Wte.y == 0) & ~cand).values                                           # 확실한 정상
    o = {"n_pos": int(y.sum())}
    if y.sum() > 0:
        m = (y == 1) | clean
        o.update(AUC=roc_auc_score(y, s), AP=average_precision_score(y, s),
                 AUC_clean=roc_auc_score(y[m], s[m]), AP_clean=average_precision_score(y[m], s[m]))
    if thr is None:
        thr = np.quantile(s[clean], 1 - fpr)                                         # 사후 운영점(테스트 정상 기준)
    alarm = s > thr; o["fpr_real"] = alarm[clean].mean()
    o["TPR"] = alarm[y == 1].mean() if y.sum() else np.nan
    o.update(tp=int((alarm & (y == 1)).sum()), fn=int((~alarm & (y == 1)).sum()), fp=int((alarm & clean).sum()),
             tn=int((~alarm & clean).sum()), fp_cand=int((alarm & cand).sum()), n_cand=int(cand.sum()))
    o["cand_flag"] = alarm[cand].mean() if cand.sum() else np.nan
    sc_ = pd.Series(alarm, index=Wte.index); o["events"] = o["detected"] = 0; o["delays"] = []; o["early"] = []
    for k in sorted(Wte[Wte.y == 1].event.unique()):
        ev = Wte[(Wte.event == k) & (Wte.y == 1)]; t0 = ev.index.min(); o["events"] += 1
        inside = sc_[ev.index]                                                       # 공식 고장 윈도우 안의 알람만 탐지로 인정
        if inside.any():
            o["detected"] += 1; o["delays"].append((inside.index[inside.values][0] - t0) / pd.Timedelta("1h"))
        win = sc_[(sc_.index >= t0 - pd.Timedelta("24h")) & (sc_.index <= t0)]       # 시작 전 24시간 중 2개 이상 연속 알람
        run = (win & (win.shift(1, fill_value=False) | win.shift(-1, fill_value=False)))[win.index < t0]
        if run.any():
            o["early"].append((run.index[run.values][0] - t0) / pd.Timedelta("1h"))
    return o


def prf(r):
    tp, fn, fp, fpc = r.tp.sum(), r.fn.sum(), r.fp.sum(), r.fp_cand.sum()
    P = tp / (tp + fp) if tp + fp else np.nan; R = tp / (tp + fn) if tp + fn else np.nan
    return {"Precision": P, "Recall": R, "F1": 2 * P * R / (P + R) if P + R else np.nan,
            "Precision_all": tp / (tp + fp + fpc) if tp + fp + fpc else np.nan}


def summarize(recs):
    r = pd.DataFrame(recs); dl = [d for l in r.delays for d in l]; el = [d for l in r.early for d in l]
    return pd.Series({"AUC": r.AUC.mean(), "AP": r.AP.mean(), "AUC_clean": r.AUC_clean.mean(), "AP_clean": r.AP_clean.mean(),
                      "TPR@1%": r.TPR.mean(), "detected": f"{int(r.detected.sum())}/{int(r.events.sum())}",
                      "median_delay_h": np.median(dl) if dl else np.nan, "early_h": np.median(el) if el else np.nan,
                      "n_early": len(el), "cand_flag": r.cand_flag.mean(), "FPR_real": r.fpr_real.mean(), **prf(r)})


# ---------------------------------------------------------------- 월 단위 Rolling Origin
def get_months(W):
    return [m for m in sorted(W.month.unique()) if (W.month == m).sum() > 100]


def get_folds(months):
    return [(months[:i], months[i]) for i in range(3, len(months))]                 # 확장 윈도우, 월 단위


def run_cv(W, kind, fs, prep=None):
    months = get_months(W); recs = []
    for tr_m, te_m in get_folds(months):
        Wtr, Wte = W[W.month.isin(tr_m)], W[W.month == te_m]
        if Wte.y.sum() == 0:
            continue                                                                  # 8월은 고장이 없어 지표를 계산할 수 없다
        ytr = Wtr.y
        if prep:
            Wtr, ytr = prep(Wtr)
        s, _ = fit_predict(kind, fs, Wtr, ytr, Wte); o = evaluate(Wte, s); o["test"] = str(te_m); recs.append(o)
    return recs


# ---------------------------------------------------------------- 학습 라벨 정리와 드리프트
sus = lambda Wd: ((Wd.y == 0) & (Wd.leaklike == 1))
relabel = lambda Wd: (Wd, ((Wd.y == 1) | sus(Wd)).astype(int))                      # 의심 윈도우를 양성으로 다시 라벨링


def ks_vs(ref, cur, cols):
    return {c: ks_2samp(ref[c].dropna(), cur[c].dropna()).statistic
            for c in cols if cur[c].notna().sum() > 20 and ref[c].notna().sum() > 20}


def drift_score(Wref, Wcur, cols):
    """라벨 없이 계산 가능: 학습 구간 정상 윈도우 대비 KS 상위 5개 변수의 평균."""
    Wr = Wref[(Wref.y == 0) & (Wref.leaklike == 0)]; Wc = Wcur[(Wcur.leaklike == 0)]
    return float(np.mean(sorted(ks_vs(Wr, Wc, cols).values(), reverse=True)[:5]))


# ---------------------------------------------------------------- 학습 기간 정책
def run_policy(W, policy, fs, kind="RF", k=None, tau=0.5, prep=None):
    """테스트는 5·6·7월. 라벨은 직전 달까지 확보된다고 가정한다.

    static          2~4월로 한 번 학습하고 고정
    expanding       직전 달까지 전부 사용
    sliding         직전 k개월만 사용
    trigger_sliding 드리프트 점수가 tau를 넘을 때만 최근 1개월로 다시 학습
    drift_trigger   드리프트 점수가 tau를 넘을 때만 누적 데이터로 다시 학습
    """
    months = get_months(W); test_months = months[3:]
    recs, retrains, train_months = [], 0, months[:3]
    for m in test_months:
        prev = [x for x in months if x < m]; Wte = W[W.month == m]
        if policy == "static":
            tr = months[:3]
        elif policy == "expanding":
            tr = prev
        elif policy == "sliding":
            tr = prev[-k:]
        else:
            cols = feature_cols(fs, W[W.month.isin(train_months)])
            target = prev if policy == "drift_trigger" else prev[-1:]
            if drift_score(W[W.month.isin(train_months)], Wte, cols) > tau and train_months != target:
                train_months, retrains = target, retrains + 1
            tr = train_months
        if Wte.y.sum() == 0:
            continue
        Wtr = W[W.month.isin(tr)]
        if Wtr.y.sum() == 0:
            continue
        ytr = Wtr.y
        if prep:
            Wtr, ytr = prep(Wtr)
        s, _ = fit_predict(kind, fs, Wtr, ytr, Wte); recs.append(evaluate(Wte, s))
    out = summarize(recs)
    out["retrains"] = {"static": 0, "expanding": len(test_months), "sliding": len(test_months)}.get(policy, retrains)
    return out
