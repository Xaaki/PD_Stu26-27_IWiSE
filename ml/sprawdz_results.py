"""Sprawdzenie struktury i kontraktu pliku ml/results.json (Zadanie Z6).
Uruchom: python ml/sprawdz_results.py ml/results.json
"""
import json
import sys
from pathlib import Path


def sprawdz(dane):
    bledy = []
    wymagane_glowne = [
        "schema_version", "project", "label_source", "limitations",
        "split", "classes", "models", "comparisons",
    ]
    for k in wymagane_glowne:
        if k not in dane:
            bledy.append(f"Brak wymaganego pola głównego: '{k}'")
    if bledy:
        return bledy

    if dane["schema_version"] != "1.0":
        bledy.append(f"Nieoczekiwana wersja schematu: {dane['schema_version']!r}")
    if not isinstance(dane["limitations"], list) or not dane["limitations"]:
        bledy.append("Pole 'limitations' musi być niepustą listą ograniczeń.")

    klasy = dane["classes"]
    n_klas = len(klasy)
    n_test = dane["split"]["n_test"]

    nazwy_modeli = set()
    for m in dane["models"]:
        nazwa = m.get("name", "?")
        nazwy_modeli.add(nazwa)
        if m.get("evaluation_set") != "test":
            bledy.append(f"Model '{nazwa}': evaluation_set != 'test'.")

        missing_reasons = m.get("missing_reasons", {})
        for met_k, met_v in m.get("metrics", {}).items():
            if met_v is None:
                if met_k not in missing_reasons or not missing_reasons[met_k]:
                    bledy.append(f"Model '{nazwa}': metryka '{met_k}' ma wartość null bez powodu w missing_reasons.")
            elif not (0.0 <= float(met_v) <= 1.0):
                bledy.append(f"Model '{nazwa}': metryka '{met_k}'={met_v} spoza przedziału [0, 1].")

        per_class = m.get("per_class", [])
        if [pc["class"] for pc in per_class] != klasy:
            bledy.append(f"Model '{nazwa}': kolejność klas w per_class nie zgadza się z 'classes'.")

        cm = m.get("confusion_matrix", [])
        if len(cm) != n_klas or any(len(w) != n_klas for w in cm):
            bledy.append(f"Model '{nazwa}': macierz pomyłek nie ma wymiaru {n_klas}x{n_klas}.")
        elif sum(sum(w) for w in cm) != n_test:
            bledy.append(f"Model '{nazwa}': suma macierzy pomyłek != n_test ({n_test}).")

        ci = m.get("confidence_intervals", {}).get("f1_macro")
        if not ci:
            bledy.append(f"Model '{nazwa}': brak przedziału ufności dla f1_macro.")
        else:
            if ci.get("n_resamples", 0) < 1000:
                bledy.append(f"Model '{nazwa}': n_resamples < 1000.")
            if not (0.0 <= ci["low"] <= ci["high"] <= 1.0):
                bledy.append(f"Model '{nazwa}': niepoprawny zakres CI [{ci['low']}, {ci['high']}].")

    for comp in dane["comparisons"]:
        if comp.get("model_a") not in nazwy_modeli or comp.get("model_b") not in nazwy_modeli:
            bledy.append("Porównanie odwołuje się do nieznanej nazwy modelu.")
        t = comp.get("test", {})
        if t.get("name") != "exact_mcnemar":
            bledy.append(f"Oczekiwano testu 'exact_mcnemar', otrzymano {t.get('name')!r}.")
        for pole in ("b", "c", "p_value"):
            if pole not in t:
                bledy.append(f"Brak pola '{pole}' w sekcji test.")

    return bledy


def main():
    sciezka = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "results.json"
    dane = json.loads(sciezka.read_text(encoding="utf-8"))
    bledy = sprawdz(dane)
    if bledy:
        print(f"BŁĘDY STRUKTURY ({len(bledy)}):")
        for b in bledy:
            print(" -", b)
        sys.exit(1)
    print(f"OK: {sciezka} zgodny ze schematem v{dane['schema_version']} "
          f"(modele: {', '.join(m['name'] for m in dane['models'])}, klasy: {len(dane['classes'])}, n_test: {dane['split']['n_test']}).")


if __name__ == "__main__":
    main()
