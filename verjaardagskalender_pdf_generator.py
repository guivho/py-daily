#!/usr/bin/env python3
"""
Genereert een chronologische verjaardagskalender & herdenkingslijst (januari t/m december)
als een overzichtelijk opgemaakt PDF-bestand vanuit een CSV-export van familieleden.

Vereist de bibliotheek 'reportlab' (eenmalig te installeren via: pip install reportlab).
"""

import csv
import re
import sys
from datetime import date
from pathlib import Path

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
except ImportError:
    print("Fout: de bibliotheek 'reportlab' is nog niet geïnstalleerd.")
    print("Installeer deze eenmalig via de opdrachtprompt met:")
    print("    pip install reportlab")
    sys.exit(1)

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
    echte_struiken = {s for s in struiken if s and s != "Geen struik"}
    if len(echte_struiken) == 1 and len(struiken) == 1:
        return next(iter(echte_struiken))

    naam = csv_pad.stem
    naam = re.sub(r"^memo[\s_-]+", "", naam, flags=re.IGNORECASE)
    naam = re.sub(r"[\s_-]+\d{4}-\d{2}-\d{2}$", "", naam)
    naam = naam.strip(" _-")
    return naam if naam else "Familie"


def escape_xml(tekst: str) -> str:
    return (
        tekst.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def teken_voettekst(canvas, doc, titel_kort: str) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#64748b"))
    breedte, _ = A4
    canvas.drawString(16 * mm, 11 * mm, titel_kort)
    canvas.drawRightString(breedte - 16 * mm, 11 * mm, f"Pagina {doc.page}")
    canvas.restoreState()


def maak_verjaardagskalender_pdf(
    csv_pad: Path, uitvoer_pad: Path, referentie: date | None = None
) -> None:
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
                        status_sterf = (
                            f"†{sterf.year} ({jaren_geleden} jaar geleden, geboortedatum onbekend)"
                        )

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
    hoofdtitel = f"VERJAARDAGSKALENDER & HERDENKINGEN {onderwerp}"
    subtitel = f"Stand op {vandaag.strftime('%d/%m/%Y')}  •  ° = geboortedag   † = overlijdensdag"

    # Kleurenpalet en stijlen
    kleur_primair = colors.HexColor("#1e3a5f")
    kleur_accent = colors.HexColor("#e2e8f0")
    kleur_zebra = colors.HexColor("#f8fafc")
    kleur_tekst = colors.HexColor("#0f172a")
    kleur_grijs = colors.HexColor("#475569")

    styles = getSampleStyleSheet()
    stijl_titel = ParagraphStyle(
        "KalenderTitel",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=kleur_primair,
        spaceAfter=2,
    )
    stijl_subtitel = ParagraphStyle(
        "KalenderSubtitel",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
        textColor=kleur_grijs,
        spaceAfter=10,
    )
    stijl_maand = ParagraphStyle(
        "MaandKop",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=colors.white,
    )
    stijl_cel = ParagraphStyle(
        "CelTekst",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.8,
        leading=11.5,
        textColor=kleur_tekst,
    )
    stijl_cel_datum = ParagraphStyle(
        "CelDatum",
        parent=stijl_cel,
        fontName="Helvetica-Bold",
    )

    doc = SimpleDocTemplate(
        str(uitvoer_pad),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=15 * mm,
        bottomMargin=16 * mm,
        title=hoofdtitel,
    )

    inhoud = [
        Paragraph(escape_xml(hoofdtitel), stijl_titel),
        Paragraph(escape_xml(subtitel), stijl_subtitel),
    ]

    # Groeperen per maand
    per_maand: dict[int, list[dict]] = {}
    for item in items:
        per_maand.setdefault(item["maand"], []).append(item)

    kolom_breedtes = (
        [15 * mm, 8 * mm, 50 * mm, 33 * mm, 72 * mm]
        if toon_struik
        else [15 * mm, 8 * mm, 64 * mm, 91 * mm]
    )

    for maand_nr in sorted(per_maand.keys()):
        maand_naam = MAANDEN[maand_nr].upper()
        maand_balk = Table(
            [[Paragraph(maand_naam, stijl_maand)]],
            colWidths=[sum(kolom_breedtes)],
        )
        maand_balk.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), kleur_primair),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ])
        )

        rijen = []
        for idx, item in enumerate(per_maand[maand_nr]):
            datum_str = f"{item['dag']:02d}/{item['maand']:02d}"
            type_str = item["type"]
            naam_str = escape_xml(item["naam"])
            status_str = escape_xml(item["status"])

            if item["type"] == "†":
                naam_str = f"<i>{naam_str}</i>"

            if toon_struik:
                struik_str = escape_xml(item["struik"])
                rijen.append([
                    Paragraph(datum_str, stijl_cel_datum),
                    Paragraph(type_str, stijl_cel),
                    Paragraph(naam_str, stijl_cel),
                    Paragraph(struik_str, stijl_cel),
                    Paragraph(status_str, stijl_cel),
                ])
            else:
                rijen.append([
                    Paragraph(datum_str, stijl_cel_datum),
                    Paragraph(type_str, stijl_cel),
                    Paragraph(naam_str, stijl_cel),
                    Paragraph(status_str, stijl_cel),
                ])

        tabel = Table(rijen, colWidths=kolom_breedtes)
        tabel_stijl = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, kleur_accent),
        ]
        for r_idx in range(1, len(rijen), 2):
            tabel_stijl.append(("BACKGROUND", (0, r_idx), (-1, r_idx), kleur_zebra))
        tabel.setStyle(TableStyle(tabel_stijl))

        # Houd maandbalk en eerste rij samen zodat een maandkop nooit onderaan een pagina wees staat
        if len(rijen) <= 18:
            inhoud.append(KeepTogether([maand_balk, tabel]))
        else:
            inhoud.append(maand_balk)
            inhoud.append(tabel)
        inhoud.append(Spacer(1, 5 * mm))

    if zonder_datum:
        kop_zonder = Table(
            [[Paragraph("ZONDER GEBOORTE- OF STERFDATUM", stijl_maand)]],
            colWidths=[sum(kolom_breedtes)],
        )
        kop_zonder.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), kleur_grijs),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ])
        )
        rijen_zonder = []
        for naam, struik, overleden in sorted(zonder_datum):
            naam_str = escape_xml(naam)
            if overleden:
                naam_str = f"<i>{naam_str}</i>"
            opm = "† (data onbekend)" if overleden else "geboortedatum onbekend"
            if toon_struik:
                rijen_zonder.append([
                    Paragraph("—", stijl_cel),
                    Paragraph("†" if overleden else " ", stijl_cel),
                    Paragraph(naam_str, stijl_cel),
                    Paragraph(escape_xml(struik), stijl_cel),
                    Paragraph(opm, stijl_cel),
                ])
            else:
                rijen_zonder.append([
                    Paragraph("—", stijl_cel),
                    Paragraph("†" if overleden else " ", stijl_cel),
                    Paragraph(naam_str, stijl_cel),
                    Paragraph(opm, stijl_cel),
                ])

        tabel_zonder = Table(rijen_zonder, colWidths=kolom_breedtes)
        tabel_zonder.setStyle(
            TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ("LINEBELOW", (0, 0), (-1, -1), 0.3, kleur_accent),
            ])
        )
        inhoud.append(KeepTogether([kop_zonder, tabel_zonder]))

    doc.build(
        inhoud,
        onFirstPage=lambda c, d: teken_voettekst(c, d, f"{hoofdtitel} ({vandaag.strftime('%d/%m/%Y')})"),
        onLaterPages=lambda c, d: teken_voettekst(c, d, f"{hoofdtitel} ({vandaag.strftime('%d/%m/%Y')})"),
    )
    print(f"Klaar! PDF aangemaakt: '{uitvoer_pad}' ({len(items)} kalenderregels).")


if __name__ == "__main__":
    invoer = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("memo-familieleden-2026-12-26.csv")
    uitvoer = Path(sys.argv[2]) if len(sys.argv) > 2 else invoer.with_suffix(".pdf")
    maak_verjaardagskalender_pdf(invoer, uitvoer)