"""Końcowa ocena zamrożonego modelu z Z5 i modelu bazowego na zbiorze testowym (Zadanie Z6).
Zbiór testowy (ml/podzial.json -> test_ids) jest oceniany jednokrotnie, bez dalszego strojenia.
Wyniki zapisywane są w kontrakcie ml/results.json.
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.dummy import DummyClassifier
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

ROOT = Path(__file__).resolve().parent.parent
ML_DIR = ROOT / "ml"

SEED = 42
N_RESAMPLES = 1000
ALPHA = 0.05


def metryki_klas(y_true, y_pred, klasy):
    cm = confusion_matrix(y_true, y_pred, labels=klasy)
    total = int(cm.sum())
    prec = precision_score(y_true, y_pred, labels=klasy, average=None, zero_division=0)
    rec = recall_score(y_true, y_pred, labels=klasy, average=None, zero_division=0)
    f1s = f1_score(y_true, y_pred, labels=klasy, average=None, zero_division=0)

    wynik = []
    for i, klasa in enumerate(klasy):
        tp = int(cm[i, i])
        fn = int(cm[i, :].sum() - tp)
        fp = int(cm[:, i].sum() - tp)
        tn = total - tp - fn - fp
        spec = tn / (tn + fp) if (tn + fp) > 0 else 0.0
        wynik.append({
            "class": klasa,
            "precision": round(float(prec[i]), 4),
            "recall": round(float(rec[i]), 4),
            "specificity": round(float(spec), 4),
            "f1": round(float(f1s[i]), 4),
            "support": int(tp + fn),
        })
    return wynik, cm


def bootstrap_macro_f1(y_true, y_pred, klasy, n_resamples=N_RESAMPLES, seed=SEED):
    rng = np.random.default_rng(seed)
    n = len(y_true)
    wyniki = np.empty(n_resamples, dtype=float)
    for i in range(n_resamples):
        idx = rng.integers(0, n, n)
        wyniki[i] = f1_score(y_true[idx], y_pred[idx], average="macro", labels=klasy, zero_division=0)
    low, high = np.percentile(wyniki, [2.5, 97.5])
    return round(float(low), 4), round(float(high), 4)


def paired_bootstrap_diff(y_true, pred_a, pred_b, klasy, n_resamples=N_RESAMPLES, seed=SEED):
    rng = np.random.default_rng(seed)
    n = len(y_true)
    roznice = np.empty(n_resamples, dtype=float)
    for i in range(n_resamples):
        idx = rng.integers(0, n, n)
        fa = f1_score(y_true[idx], pred_a[idx], average="macro", labels=klasy, zero_division=0)
        fb = f1_score(y_true[idx], pred_b[idx], average="macro", labels=klasy, zero_division=0)
        roznice[i] = fa - fb
    low, high = np.percentile(roznice, [2.5, 97.5])
    return round(float(low), 4), round(float(high), 4)


def main():
    podzial = json.loads((ML_DIR / "podzial.json").read_text(encoding="utf-8"))
    model_info = json.loads((ML_DIR / "model_info.json").read_text(encoding="utf-8"))
    df = pd.read_csv(ML_DIR / "dane.csv", encoding="utf-8")

    wejscia = podzial["cechy_wejsciowe"]
    cel = podzial["cel"]

    train_df = df[df["sample_id"].isin(podzial["train_ids"])].copy().reset_index(drop=True)
    test_df = df[df["sample_id"].isin(podzial["test_ids"])].copy().reset_index(drop=True)

    X_train, y_train = train_df[wejscia], train_df[cel]
    X_test, y_test = test_df[wejscia], test_df[cel].to_numpy()

    # 1. Zamrożony model z Z5 (bez ponownego dopasowania!)
    drzewo = joblib.load(ML_DIR / "model.joblib")
    klasy = list(drzewo.classes_)
    pred_drzewo = drzewo.predict(X_test)
    proba_drzewo = drzewo.predict_proba(X_test)

    # 2. Model bazowy dopasowany wyłącznie na treningu
    dummy = DummyClassifier(strategy="most_frequent")
    dummy.fit(X_train, y_train)
    pred_dummy = dummy.predict(X_test)
    proba_dummy = dummy.predict_proba(X_test)

    def ocen_model(nazwa, y_pred, y_proba, cv_f1=None):
        acc = float(accuracy_score(y_test, y_pred))
        bal = float(balanced_accuracy_score(y_test, y_pred))
        f1m = float(f1_score(y_test, y_pred, average="macro", labels=klasy, zero_division=0))
        auc_ovr = float(roc_auc_score(y_test, y_proba, multi_class="ovr", average="macro", labels=klasy))
        per_class, cm = metryki_klas(y_test, y_pred, klasy)
        ci_low, ci_high = bootstrap_macro_f1(y_test, y_pred, klasy)
        missing_reasons = {
            "expert_validation_accuracy": "Brak niezależnych etykiet eksperta; dane mają label_source='rule_engine'."
        }
        if cv_f1 is None:
            missing_reasons["cv_f1_macro"] = "Model bazowy DummyClassifier nie był strojony w walidacji krzyżowej Z5."
        return {
            "name": nazwa,
            "evaluation_set": "test",
            "metrics": {
                "accuracy": round(acc, 4),
                "balanced_accuracy": round(bal, 4),
                "f1_macro": round(f1m, 4),
                "roc_auc_ovr_macro": round(auc_ovr, 4),
                "cv_f1_macro": cv_f1,
                "expert_validation_accuracy": None,
            },
            "missing_reasons": missing_reasons,
            "per_class": per_class,
            "confusion_matrix": cm.tolist(),
            "confidence_intervals": {
                "f1_macro": {
                    "low": ci_low,
                    "high": ci_high,
                    "level": 0.95,
                    "n_resamples": N_RESAMPLES,
                    "seed": SEED,
                    "method": "percentile_bootstrap",
                }
            },
        }

    m_drzewo = ocen_model("drzewo", pred_drzewo, proba_drzewo, cv_f1=model_info["cv_macro_f1_srednia"])
    m_dummy = ocen_model("dummy", pred_dummy, proba_dummy, cv_f1=None)

    # 3. Sparowane porównanie: bootstrap różnicy + dokładny test McNemara
    diff_f1 = round(m_drzewo["metrics"]["f1_macro"] - m_dummy["metrics"]["f1_macro"], 4)
    diff_low, diff_high = paired_bootstrap_diff(y_test, pred_drzewo, pred_dummy, klasy)

    ok_a = pred_drzewo == y_test
    ok_b = pred_dummy == y_test
    a_cnt = int((ok_a & ok_b).sum())
    b_cnt = int((ok_a & ~ok_b).sum())
    c_cnt = int((~ok_a & ok_b).sum())
    d_cnt = int((~ok_a & ~ok_b).sum())
    p_val = 1.0 if (b_cnt + c_cnt == 0) else float(binomtest(b_cnt, b_cnt + c_cnt, p=0.5).pvalue)

    results = {
        "schema_version": "1.0",
        "project": "elite_dangerous_pip",
        "label_source": "rule_engine",
        "limitations": [
            "Etykiety pochodzą z własnego silnika regułowego (label_source='rule_engine'), więc wyniki mierzą wierność odtwarzania reguł, a nie ich trafność merytoryczną w grze (walidacja ekspercka).",
            "Brak szumu etykiet (szum=0.0) oraz deterministyczna natura reguł skutkują bardzo wysokimi wartościami metryk.",
            "Część klas w zbiorze testowym ma małą liczebność (np. PIP_2SYS_0ENG_4WEP: support=5, PIP_2SYS_1ENG_3WEP: support=6), co zwiększa zmienność estymacji ich metryk i szerokość przedziału ufności.",
            "Reguły krańcowe R16_KRAŃCOWA_TARCZA i R17_KRAŃCOWY_DYSTANS są przesłonięte w silniku przez wcześniejsze reguły R1/R2 oraz R5/R6 i nie występują w danych.",
        ],
        "split": {
            "file": "ml/podzial.json",
            "seed": podzial["metadane"]["seed"],
            "test_size": podzial["metadane"]["udzial_testu"],
            "grouped": True,
            "stratified": True,
            "n_train": int(len(train_df)),
            "n_test": int(len(test_df)),
        },
        "classes": klasy,
        "models": [m_drzewo, m_dummy],
        "comparisons": [
            {
                "model_a": "drzewo",
                "model_b": "dummy",
                "metric": "f1_macro",
                "difference": diff_f1,
                "confidence_interval": {
                    "low": diff_low,
                    "high": diff_high,
                    "level": 0.95,
                    "n_resamples": N_RESAMPLES,
                    "seed": SEED,
                    "method": "paired_percentile_bootstrap",
                },
                "test": {
                    "name": "exact_mcnemar",
                    "a": a_cnt,
                    "b": b_cnt,
                    "c": c_cnt,
                    "d": d_cnt,
                    "p_value": p_val,
                    "alpha": ALPHA,
                },
            }
        ],
    }

    out_path = ML_DIR / "results.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"=== OCENA KOŃCOWA NA ZBIORZE TESTOWYM (n = {len(test_df)}) ===")
    for m in results["models"]:
        met = m["metrics"]
        ci = m["confidence_intervals"]["f1_macro"]
        print(
            f"{m['name']:8s} | acc={met['accuracy']:.4f} | bal_acc={met['balanced_accuracy']:.4f} "
            f"| macro-F1={met['f1_macro']:.4f} (95% CI: [{ci['low']:.4f}, {ci['high']:.4f}]) "
            f"| AUC_OvR={met['roc_auc_ovr_macro']:.4f}"
        )
    comp = results["comparisons"][0]
    t = comp["test"]
    cci = comp["confidence_interval"]
    print(f"\nRóżnica macro-F1 (drzewo - dummy): {comp['difference']:.4f} (95% CI: [{cci['low']:.4f}, {cci['high']:.4f}])")
    print(f"McNemar: a={t['a']}, b={t['b']}, c={t['c']}, d={t['d']} | p={t['p_value']:.3e} (alpha={t['alpha']})")
    print(f"Zapisano: {out_path}")


if __name__ == "__main__":
    main()
