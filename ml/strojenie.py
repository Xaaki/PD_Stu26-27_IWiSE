"""Strojenie drzewa decyzyjnego, walidacja krzyżowa, raport OOF, ROC i zamrożenie modelu (Zadanie Z5).
Wszystkie obliczenia wykonywane są wyłącznie na zbiorze treningowym (ml/podzial.json -> train_ids).
Zbiór testowy pozostaje zamknięty do Z6.
"""
import json
from pathlib import Path

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.metrics import (
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold, cross_val_predict, cross_validate
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeClassifier

ROOT = Path(__file__).resolve().parent.parent
ML_DIR = ROOT / "ml"
BAZA_PATH = ROOT / "wiedza" / "moja_dziedzina.json"

SEED = 42
N_SPLITS = 5


def zbuduj_pipeline(symb):
    kod = ColumnTransformer(
        [("sym", OneHotEncoder(handle_unknown="ignore", sparse_output=False), symb)],
        remainder="passthrough",
    )
    return Pipeline([
        ("kod", kod),
        ("drzewo", DecisionTreeClassifier(criterion="gini", random_state=SEED)),
    ])


def main():
    baza = json.loads(BAZA_PATH.read_text(encoding="utf-8"))
    podzial = json.loads((ML_DIR / "podzial.json").read_text(encoding="utf-8"))
    df = pd.read_csv(ML_DIR / "dane.csv", encoding="utf-8")

    # Wyłącznie zbiór treningowy — zbiór testowy pozostaje nieużywany do Z6
    train_df = df[df["sample_id"].isin(podzial["train_ids"])].copy().reset_index(drop=True)

    wejscia = podzial["cechy_wejsciowe"]
    cel = podzial["cel"]
    symb = [n for n in wejscia if baza["atrybuty"][n]["typ"] == "wybor"]

    X_train = train_df[wejscia]
    y_train = train_df[cel]
    grupy = train_df[wejscia].astype(str).agg("|".join, axis=1)

    cv = StratifiedGroupKFold(n_splits=N_SPLITS, shuffle=True, random_state=SEED)
    splity = list(cv.split(X_train, y_train, grupy))

    pipe = zbuduj_pipeline(symb)
    param_grid = {
        "drzewo__max_depth": [3, 4, 5, 6, None],
        "drzewo__min_samples_leaf": [1, 3, 5],
    }

    szukaj = GridSearchCV(
        estimator=pipe,
        param_grid=param_grid,
        scoring="f1_macro",
        cv=splity,
        return_train_score=True,
        refit=True,
        n_jobs=1,
    )
    szukaj.fit(X_train, y_train)

    # Zapis wyników CV do ml/wyniki_cv.csv
    cv_df = pd.DataFrame({
        "max_depth": [str(p["drzewo__max_depth"]) for p in szukaj.cv_results_["params"]],
        "min_samples_leaf": [p["drzewo__min_samples_leaf"] for p in szukaj.cv_results_["params"]],
        "macro_f1_trening": np.round(szukaj.cv_results_["mean_train_score"], 4),
        "macro_f1_trening_sd": np.round(szukaj.cv_results_["std_train_score"], 4),
        "macro_f1_cv": np.round(szukaj.cv_results_["mean_test_score"], 4),
        "macro_f1_cv_sd": np.round(szukaj.cv_results_["std_test_score"], 4),
        "rank": szukaj.cv_results_["rank_test_score"],
    }).sort_values(["rank", "min_samples_leaf", "max_depth"]).reset_index(drop=True)
    cv_df.to_csv(ML_DIR / "wyniki_cv.csv", index=False, encoding="utf-8")

    best_model = szukaj.best_estimator_
    best_params = szukaj.best_params_
    best_idx = szukaj.best_index_
    best_cv_mean = float(szukaj.cv_results_["mean_test_score"][best_idx])
    best_cv_std = float(szukaj.cv_results_["std_test_score"][best_idx])
    best_train_mean = float(szukaj.cv_results_["mean_train_score"][best_idx])
    klasy = list(best_model.classes_)

    # Predykcje out-of-fold (OOF) na zbiorze treningowym
    oof_est = clone(best_model)
    y_oof = cross_val_predict(oof_est, X_train, y_train, cv=splity, method="predict")
    proba_oof = cross_val_predict(oof_est, X_train, y_train, cv=splity, method="predict_proba")

    oof_macro_f1 = float(f1_score(y_train, y_oof, average="macro"))
    oof_bal_acc = float(balanced_accuracy_score(y_train, y_oof))
    raport_dict = classification_report(y_train, y_oof, labels=klasy, output_dict=True, zero_division=0)
    macierz = confusion_matrix(y_train, y_oof, labels=klasy)

    # Wykres głębokości drzewa (ml/glebokosc.png) dla wybranego min_samples_leaf
    best_leaf = best_params["drzewo__min_samples_leaf"]
    glebokosci = [1, 2, 3, 4, 5, 6, 8, 10]
    train_means, cv_means, cv_stds = [], [], []
    for d in glebokosci:
        est_d = zbuduj_pipeline(symb)
        est_d.set_params(drzewo__max_depth=d, drzewo__min_samples_leaf=best_leaf)
        res = cross_validate(est_d, X_train, y_train, cv=splity, scoring="f1_macro", return_train_score=True)
        train_means.append(float(np.mean(res["train_score"])))
        cv_means.append(float(np.mean(res["test_score"])))
        cv_stds.append(float(np.std(res["test_score"])))

    fig, ax = plt.subplots(figsize=(8, 5), dpi=160)
    ax.plot(glebokosci, train_means, marker="o", label="Trening (macro-F1)", linewidth=2)
    ax.errorbar(glebokosci, cv_means, yerr=cv_stds, marker="s", capsize=4, label="Walidacja CV 5-fold (macro-F1 ± sd)", linewidth=2)
    ax.set_xlabel("Maksymalna głębokość drzewa (max_depth)")
    ax.set_ylabel("macro-F1")
    ax.set_title(f"Wpływ głębokości drzewa na macro-F1 (min_samples_leaf={best_leaf})")
    ax.set_xticks(glebokosci)
    ax.set_ylim(0.0, 1.05)
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="lower right")
    fig.tight_layout()
    fig.savefig(ML_DIR / "glebokosc.png", dpi=160)
    plt.close(fig)

    # Wybór najsłabszej klasy z OOF (najniższe F1) do wykresu ROC OvR
    klasa_roc = min(klasy, key=lambda k: (raport_dict[k]["f1-score"], raport_dict[k]["support"]))
    idx_roc = klasy.index(klasa_roc)
    y_bin = (y_train.values == klasa_roc).astype(int)
    scores_roc = proba_oof[:, idx_roc]
    fpr, tpr, _ = roc_curve(y_bin, scores_roc)
    auc_roc = float(roc_auc_score(y_bin, scores_roc))
    support_roc = int(y_bin.sum())

    fig, ax = plt.subplots(figsize=(7, 5), dpi=160)
    ax.plot(fpr, tpr, linewidth=2, label=f"ROC {klasa_roc} (AUC = {auc_roc:.4f})")
    ax.plot([0, 1], [0, 1], linestyle="--", color="gray", label="Model losowy (AUC = 0.5000)")
    ax.set_xlabel("Odsetek fałszywych alarmów (FPR)")
    ax.set_ylabel("Czułość (TPR)")
    ax.set_title(f"Krzywa ROC (OvR) — klasa: {klasa_roc} (support={support_roc}, CV OOF)")
    ax.set_xlim(-0.02, 1.02)
    ax.set_ylim(-0.02, 1.02)
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(loc="lower right")
    fig.tight_layout()
    fig.savefig(ML_DIR / "roc.png", dpi=160)
    plt.close(fig)

    # Zamrożenie modelu i metadanych
    joblib.dump(best_model, ML_DIR / "model.joblib")

    drzewo_step = best_model.named_steps["drzewo"]
    model_info = {
        "metryka_wyboru": "f1_macro",
        "schemat_walidacji": f"StratifiedGroupKFold(n_splits={N_SPLITS}, shuffle=True, random_state={SEED})",
        "najlepsze_parametry": {
            "criterion": "gini",
            "max_depth": best_params["drzewo__max_depth"],
            "min_samples_leaf": best_params["drzewo__min_samples_leaf"],
            "random_state": SEED,
        },
        "rzeczywista_glebokosc": int(drzewo_step.get_depth()),
        "liczba_lisci": int(drzewo_step.get_n_leaves()),
        "cv_macro_f1_srednia": round(best_cv_mean, 4),
        "cv_macro_f1_odch": round(best_cv_std, 4),
        "trening_macro_f1_srednia": round(best_train_mean, 4),
        "oof_macro_f1": round(oof_macro_f1, 4),
        "oof_balanced_accuracy": round(oof_bal_acc, 4),
        "liczba_przykladow_treningowych": int(len(train_df)),
        "klasy": klasy,
        "roc": {
            "klasa_dodatnia": klasa_roc,
            "strategia": "one-vs-rest",
            "support": support_roc,
            "zbior": "CV out-of-fold (trening)",
            "auc": round(auc_roc, 4),
        },
        "raport_klas_oof": {
            k: {
                "precision": round(float(raport_dict[k]["precision"]), 4),
                "recall": round(float(raport_dict[k]["recall"]), 4),
                "f1": round(float(raport_dict[k]["f1-score"]), 4),
                "support": int(raport_dict[k]["support"]),
            }
            for k in klasy
        },
        "macierz_pomylek_oof": macierz.tolist(),
    }
    (ML_DIR / "model_info.json").write_text(json.dumps(model_info, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== WYNIKI CV (top 8) ===")
    print(cv_df.head(8).to_string(index=False))
    print(f"\nWybrany model: {model_info['najlepsze_parametry']}")
    print(f"Głębokość: {model_info['rzeczywista_glebokosc']} | Liście: {model_info['liczba_lisci']}")
    print(f"CV macro-F1: {best_cv_mean:.4f} ± {best_cv_std:.4f}")
    print(f"OOF macro-F1: {oof_macro_f1:.4f} | OOF balanced accuracy: {oof_bal_acc:.4f}")
    print(f"ROC OvR klasa: {klasa_roc} (support={support_roc}) -> AUC = {auc_roc:.4f}")
    print("\n=== RAPORT KLAS OOF ===")
    print(classification_report(y_train, y_oof, labels=klasy, digits=4, zero_division=0))


if __name__ == "__main__":
    main()
