#!/usr/bin/env python3
"""
Genereert een chronologische verjaardagskalender (januari t/m december)
vanuit een CSV-export van familieleden (puntkomma-gescheiden, UTF-8).
Overleden personen worden zowel op hun geboortedag (indien bekend) als op
hun overlijdensdag (indien bekend) opgenomen.
"""

import csv
import re
import sys
from datetime import date
from pathlib import Path

MAANDEN = [
    "", "Januari", "Februari", "Maart", "April", "Mei", "Juni",
    "Juli", "Augustus", "September", "Oktober", "November", "December",
]


def parse_datum(tekst: str) -> date | None:
    tekst = (tekst or "").strip()
    if not tekst:
        return None
    dag, maand, jaar = map(int, tekst.split("/"))
    return date(jaar, maand, dag)


def bereken_jaren(start: date, referentie: date) -> int:
    jaren = referentie.year - start.year
    if (referentie.month, referentie.day) < (start.month, start.day):
        jaren -= 1
    return jaren


def bepaal_onderwerp(csv_pad: Path, struiken: set[str]) -> str:
    # 1. Als alle rijen tot één en dezelfde struik behoren, gebruik die naam
    echte_struiken = {s for s in struiken if s and s != "Geen struik"}
    if len(echte_struiken) == 1 and len(struiken) == 1:
        return next(iter(echte_struiken))

    # 2. Anders afleiden uit de bestandsnaam:
    #    bijv. "memo Nonkel Cyriel-2026-12-26" -> "Nonkel Cyriel"
    naam = csv_pad.stem
    naam = re.sub(r"^memo[\s_-]+", "", naam, flags=re.IGNORECASE)
    naam = re.sub(r"[\s_-]+\d{4}-\d{2}-\d{2}$", "", naam)
    naam = naam.strip(" _-")
    return naam if naam else "Familie"


def maak_verjaardagskalender(csv_pad: Path, uitvoer_pad: Path, referentie: date | None = None) -> None:
    vandaag = referentie or date.today()
    items = []
    zonder_datum = []
    gevonden_struiken = set()

    with csv_pad.open(mode="r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        for rij in reader:
            voornaam = (rij.get("Voornaam") or "").strip()
            naam = (rij.get("Naam") or "").strip()
            volledige_naam = f"{voornaam} {naam}".strip()
            struik = (rij.get("Struik") or "").strip() or "Geen struik"
            gevonden_struiken.add(struik)
            overleden = (rij.get("Overleden") or "").strip().lower() == "ja"

            geb = parse_datum(rij.get("Geboortedatum", ""))
            sterf = parse_datum(rij.get("Sterfdatum", ""))

            if not overleden:
                if geb is None:
                    zonder_datum.append((volledige_naam, struik, False))
                    continue

                huidige_leeftijd = bereken_jaren(geb, vandaag)
                items.append({
                    "maand": geb.month,
                    "dag": geb.day,
                    "jaar": geb.year,
                    "type": "°",
                    "naam": volledige_naam,
                    "struik": struik,
                    "status": f"°{geb.year} ({huidige_leeftijd} jaar)",
                })
            else:
                if geb is None and sterf is None:
                    zonder_datum.append((volledige_naam, struik, True))
                    continue

                # 1. Vermelding op geboortedatum
                if geb is not None:
                    if sterf is not None:
                        leeftijd_bij_overlijden = bereken_jaren(geb, sterf)
                        jaren_geleden = bereken_jaren(sterf, vandaag)
                        status_geb = (
                            f"°{geb.year} – †{sterf.year} "
                            f"({leeftijd_bij_overlijden} jaar geworden, † {jaren_geleden} jaar geleden)"
                        )
                    else:
                        status_geb = f"°{geb.year} – † (sterfdatum onbekend)"

                    items.append({
                        "maand": geb.month,
                        "dag": geb.day,
                        "jaar": geb.year,
                        "type": "°",
                        "naam": volledige_naam,
                        "struik": struik,
                        "status": status_geb,
                    })

                # 2. Vermelding op sterfdatum
                if sterf is not None:
                    jaren_geleden = bereken_jaren(sterf, vandaag)
                    if geb is not None:
                        leeftijd_bij_overlijden = bereken_jaren(geb, sterf)
                        status_sterf = (
                            f"†{sterf.year} ({jaren_geleden} jaar geleden, "
                            f"°{geb.year}, {leeftijd_bij_overlijden} jaar geworden)"
                        )
                    else:
                        status_sterf = f"†{sterf.year} ({jaren_geleden} jaar geleden, geboortedatum onbekend)"

                    items.append({
                        "maand": sterf.month,
                        "dag": sterf.day,
                        "jaar": sterf.year,
                        "type": "†",
                        "naam": volledige_naam,
                        "struik": struik,
                        "status": status_sterf,
                    })

    items.sort(key=lambda x: (x["maand"], x["dag"], x["jaar"], x["type"], x["naam"]))

    toon_struik = len(gevonden_struiken) > 1
    onderwerp = bepaal_onderwerp(csv_pad, gevonden_struiken).upper()
    titel = f"VERJAARDAGSKALENDER & HERDENKINGEN {onderwerp} (stand op {vandaag.strftime('%d/%m/%Y')})"

    regels = [
        titel,
        "=" * len(titel),
        "",
    ]

    huidige_maand = None
    for item in items:
        if item["maand"] != huidige_maand:
            huidige_maand = item["maand"]
            regels.append(f"--- {MAANDEN[huidige_maand].upper()} ---")
        struik_tekst = f" [{item['struik']}]" if toon_struik else ""
        regels.append(
            f"{item['dag']:02d}/{item['maand']:02d}  {item['type']} {item['naam']}"
            f"{struik_tekst} — {item['status']}"
        )

    if zonder_datum:
        regels.extend(["", "--- ZONDER GEBOORTE- OF STERFDATUM ---"])
        for naam, struik, overleden in sorted(zonder_datum):
            struik_tekst = f" [{struik}]" if toon_struik else ""
            extra = " (†, data onbekend)" if overleden else ""
            regels.append(f"  {naam}{struik_tekst}{extra}")

    uitvoer_pad.write_text("\n".join(regels) + "\n", encoding="utf-8")
    print(f"Klaar! {len(items)} kalenderregels geschreven naar '{uitvoer_pad}'.")
    if zonder_datum:
        print(f"Let op: {len(zonder_datum)} personen zonder datum achteraan toegevoegd.")


if __name__ == "__main__":
    invoer = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("memo-familieleden-2026-12-26.csv")
    uitvoer = Path(sys.argv[2]) if len(sys.argv) > 2 else invoer.with_suffix(".txt")
    maak_verjaardagskalender(invoer, uitvoer)
