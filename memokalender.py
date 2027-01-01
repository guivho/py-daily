#!/usr/bin/env python3
"""
memokalender.py

Genereert een chronologische verjaardagskalender (januari t/m december)
vanuit een CSV-export van familieleden (puntkomma-gescheiden, UTF-8).

Ondersteunde uitvoerformaten (-f / --format):
  - p, pdf         : Opgemaakt A4-PDF-overzicht (standaard, vereist 'reportlab')
  - t, txt, text   : Platte tekst (.txt)
  - g, google      : iCalendar (.ics) geoptimaliseerd voor Google Calendar (vaste bestandsnaam zonder datum)
  - i, iphone      : iCalendar (.ics) geoptimaliseerd voor Apple Agenda (vaste bestandsnaam zonder datum)
"""

import argparse
import csv
import re
import sys
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

MAANDEN = [
    "", "Januari", "Februari", "Maart", "April", "Mei", "Juni",
    "Juli", "Augustus", "September", "Oktober", "November", "December",
]

FORMAAT_ALIASSEN = {
    "p": "pdf",
    "pdf": "pdf",
    "t": "txt",
    "txt": "txt",
    "text": "txt",
    "g": "google",
    "google": "google",
    "i": "iphone",
    "iphone": "iphone",
}


def parse_formaat(waarde: str) -> str:
    sleutel = waarde.strip().lower()
    if sleutel in FORMAAT_ALIASSEN:
        return FORMAAT_ALIASSEN[sleutel]
    raise argparse.ArgumentTypeError(
        f"ongeldig formaat '{waarde}'. Kies uit: p/pdf, t/txt/text, g/google, i/iphone."
    )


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


def kort_struik(struik: str) -> str:
    s = (struik or "").strip()
    if not s or s == "Geen struik":
        return ""
    for prefix in ("Nonkel ", "Tante "):
        if s.startswith(prefix):
            return s[len(prefix):].strip()
    return s


def bepaal_onderwerp(csv_pad: Path, struiken: set[str]) -> str:
    echte_struiken = {s for s in struiken if s and s != "Geen struik"}
    if len(echte_struiken) == 1 and len(struiken) == 1:
        return kort_struik(next(iter(echte_struiken)))

    naam = csv_pad.stem
    naam = re.sub(r"^memo[\s_-]+", "", naam, flags=re.IGNORECASE)
    naam = re.sub(r"[\s_-]+\d{4}-\d{2}-\d{2}$", "", naam)
    naam = naam.strip(" _-")
    return naam.capitalize() if naam.islower() else (naam or "Familie")


def is_aangetrouwde_partner(
    rij: dict,
    partner_rij: dict,
    v: str,
    m: str,
    kinderen_per_ouder: dict[str, list[str]],
) -> bool:
    """
    Bepaalt of `rij` de aangetrouwde partner is van `partner_rij`
    wanneer beiden dezelfde (Schoon)vader en (Schoon)moeder in de CSV hebben.
    """
    fn1 = (rij.get("Naam") or "").strip().lower()
    fn2 = (partner_rij.get("Naam") or "").strip().lower()
    v_fn = " ".join(v.split()[1:]).lower() if v else ""
    m_fn = " ".join(m.split()[1:]).lower() if m else ""

    # 1. Bloedverwant draagt doorgaans de familienaam van vader, moeder of 'Van Hoecke'
    m1 = fn1 in (v_fn, m_fn, "van hoecke") and bool(fn1)
    m2 = fn2 in (v_fn, m_fn, "van hoecke") and bool(fn2)
    if m1 != m2:
        return not m1

    vn1 = f"{(rij.get('Voornaam') or '').strip()} {(rij.get('Naam') or '').strip()}".strip()
    vn2 = f"{(partner_rij.get('Voornaam') or '').strip()} {(partner_rij.get('Naam') or '').strip()}".strip()

    # 2. Meerdere partners (bijv. hertrouwd familielid)
    p1_list = [p.strip() for p in (rij.get("Partners") or "").split(",") if p.strip()]
    p2_list = [p.strip() for p in (partner_rij.get("Partners") or "").split(",") if p.strip()]
    if len(p1_list) != len(p2_list):
        return len(p1_list) < len(p2_list)

    # 3. E-mailadres bevat de naam van de bloedverwant
    mail1 = (rij.get("E-mailadres") or "").strip().lower()
    mail2 = (partner_rij.get("E-mailadres") or "").strip().lower()
    voor1 = (rij.get("Voornaam") or "").strip().lower()
    voor2 = (partner_rij.get("Voornaam") or "").strip().lower()
    if mail1 and not mail2 and voor2 and voor2 in mail1 and voor1 not in mail1:
        return True
    if mail2 and not mail1 and voor1 and voor1 in mail2 and voor2 not in mail2:
        return True

    # 4. Zelf ouder van kinderen in de CSV
    k1 = set(kinderen_per_ouder.get(vn1, []))
    k2 = set(kinderen_per_ouder.get(vn2, []))
    if k1 != k2:
        return len(k1) < len(k2)

    # 5. Later aangemaakt record-ID in de stamboom is doorgaans de aangetrouwde partner
    id1 = (rij.get("Id") or "").strip()
    id2 = (partner_rij.get("Id") or "").strip()
    if id1 and id2 and id1 != id2:
        return id1 > id2

    return False


def bouw_spoor(
    rij: dict,
    personen_op_naam: dict[str, list[dict]],
    kinderen_per_ouder: dict[str, list[str]],
) -> str:
    """
    Reconstrueert het afstammingspoor vanaf de struik tot aan de ouders,
    bijv.: 'Cyriel; Hugo & Denise; partner van Karin Van Hoecke'.
    """
    struik_vol = (rij.get("Struik") or "").strip()
    korte_struik = kort_struik(struik_vol)

    def zoek_persoon(naam: str) -> dict | None:
        kandidaten = personen_op_naam.get(naam, [])
        if not kandidaten:
            return None
        for k in kandidaten:
            if (k.get("Struik") or "").strip() == struik_vol:
                return k
        return kandidaten[0]

    def voornaam_van(volledige_naam: str, persoon_rij: dict | None) -> str:
        if persoon_rij is not None:
            vn = (persoon_rij.get("Voornaam") or "").strip()
            if vn:
                return vn
        return volledige_naam.split()[0] if volledige_naam else ""

    keten = []
    bezocht = {rij.get("Id") or id(rij)}
    huidige = rij
    aangetrouwd_partner = ""

    vader0 = (rij.get("(Schoon)vader") or "").strip()
    moeder0 = (rij.get("(Schoon)moeder") or "").strip()
    partners0 = (rij.get("Partners") or "").strip()

    if partners0:
        eerste_partner = partners0.split(",")[0].strip()
        partner_rij = zoek_persoon(eerste_partner)
        if not vader0 and not moeder0 and partner_rij is not None:
            aangetrouwd_partner = partners0
            huidige = partner_rij
            bezocht.add(partner_rij.get("Id") or id(partner_rij))
        elif partner_rij is not None:
            pv = (partner_rij.get("(Schoon)vader") or "").strip()
            pm = (partner_rij.get("(Schoon)moeder") or "").strip()
            if (vader0, moeder0) == (pv, pm) and is_aangetrouwde_partner(
                rij, partner_rij, vader0, moeder0, kinderen_per_ouder
            ):
                aangetrouwd_partner = partners0
                huidige = partner_rij
                bezocht.add(partner_rij.get("Id") or id(partner_rij))

    stam_naam = korte_struik.rstrip(" *").lower()

    while True:
        vader = (huidige.get("(Schoon)vader") or "").strip()
        moeder = (huidige.get("(Schoon)moeder") or "").strip()
        if not vader and not moeder:
            break

        v_persoon = zoek_persoon(vader) if vader else None
        m_persoon = zoek_persoon(moeder) if moeder else None

        v_naam_weergave = vader
        m_naam_weergave = moeder
        if vader and not moeder and v_persoon is not None:
            p_partners = (v_persoon.get("Partners") or "").strip()
            if p_partners:
                m_naam_weergave = p_partners.split(",")[0].strip()
                m_persoon = zoek_persoon(m_naam_weergave)
        elif moeder and not vader and m_persoon is not None:
            p_partners = (m_persoon.get("Partners") or "").strip()
            if p_partners:
                v_naam_weergave = p_partners.split(",")[0].strip()
                v_persoon = zoek_persoon(v_naam_weergave)

        v_voornaam = voornaam_van(v_naam_weergave, v_persoon)
        m_voornaam = voornaam_van(m_naam_weergave, m_persoon)

        if v_voornaam and m_voornaam:
            ouder_paar = f"{v_voornaam} & {m_voornaam}"
        else:
            ouder_paar = v_voornaam or m_voornaam

        volgende = None
        for p in (v_persoon, m_persoon):
            if p is not None:
                p_id = p.get("Id") or id(p)
                if p_id not in bezocht:
                    p_v = (p.get("(Schoon)vader") or "").strip()
                    p_m = (p.get("(Schoon)moeder") or "").strip()
                    if p_v or p_m:
                        volgende = p
                        break

        is_grootouders = (v_voornaam == "Edmond" and m_voornaam == "Leonie")
        is_stam_paar = False
        if stam_naam:
            for p in (v_persoon, m_persoon):
                if p is not None:
                    p_vn = (p.get("Voornaam") or "").strip().lower()
                    p_fn = (p.get("Naam") or "").strip().lower()
                    p_v = (p.get("(Schoon)vader") or "").strip()
                    p_m = (p.get("(Schoon)moeder") or "").strip()
                    if (
                        p_vn == stam_naam
                        and p_fn == "van hoecke"
                        and p_v == "Edmond Van Hoecke"
                        and p_m == "Leonie De Wever"
                    ):
                        is_stam_paar = True
                        break

        if not is_grootouders and not is_stam_paar and ouder_paar:
            keten.append(ouder_paar)

        if volgende is None:
            break
        bezocht.add(volgende.get("Id") or id(volgende))
        huidige = volgende

    keten.reverse()
    delen = [korte_struik] if korte_struik else []
    delen.extend(keten)
    if aangetrouwd_partner:
        delen.append(f"partner van {aangetrouwd_partner}")
    return "; ".join(delen)


def lees_familie_data(csv_pad: Path, vandaag: date) -> tuple[list[dict], list[tuple], set[str]]:
    items = []
    zonder_datum = []
    gevonden_struiken = set()

    with csv_pad.open(mode="r", encoding="utf-8-sig", newline="") as f:
        rijen = list(csv.DictReader(f, delimiter=";"))

    personen_op_naam: dict[str, list[dict]] = {}
    kinderen_per_ouder: dict[str, list[str]] = {}
    for rij in rijen:
        vn = f"{(rij.get('Voornaam') or '').strip()} {(rij.get('Naam') or '').strip()}".strip()
        personen_op_naam.setdefault(vn, []).append(rij)
        for col in ("(Schoon)vader", "(Schoon)moeder"):
            o = (rij.get(col) or "").strip()
            if o:
                kinderen_per_ouder.setdefault(o, []).append(vn)

    dit_jaar = vandaag.year

    for rij in rijen:
        persoon_id = (rij.get("Id") or "").strip()
        voornaam = (rij.get("Voornaam") or "").strip()
        naam = (rij.get("Naam") or "").strip()
        volledige_naam = f"{voornaam} {naam}".strip()
        struik_raw = (rij.get("Struik") or "").strip() or "Geen struik"
        gevonden_struiken.add(struik_raw)
        spoor = bouw_spoor(rij, personen_op_naam, kinderen_per_ouder)
        overleden = (rij.get("Overleden") or "").strip().lower() == "ja"

        geb = parse_datum(rij.get("Geboortedatum", ""))
        sterf = parse_datum(rij.get("Sterfdatum", ""))

        if not overleden:
            if geb is None:
                zonder_datum.append((volledige_naam, spoor, False))
                continue

            leeftijd_dit_jaar = dit_jaar - geb.year
            al_geweest = (vandaag.month, vandaag.day) > (geb.month, geb.day)
            if (vandaag.month, vandaag.day) == (geb.month, geb.day):
                leeftijd_zin = f"wordt vandaag {leeftijd_dit_jaar} jaar"
            elif al_geweest:
                leeftijd_zin = f"werd {leeftijd_dit_jaar} jaar in {dit_jaar}"
            else:
                leeftijd_zin = f"wordt {leeftijd_dit_jaar} jaar in {dit_jaar}"

            items.append({
                "id": persoon_id,
                "maand": geb.month,
                "dag": geb.day,
                "jaar": geb.year,
                "sterfjaar": None,
                "type": "°",
                "categorie": "verjaardag",
                "naam": volledige_naam,
                "spoor": spoor,
                "overleden": False,
                "status_statisch": f"°{geb.year} ({leeftijd_zin})",
                "status_ics": f"Wordt {leeftijd_dit_jaar} in {dit_jaar}",
            })
        else:
            if geb is None and sterf is None:
                zonder_datum.append((volledige_naam, spoor, True))
                continue

            if geb is not None:
                if sterf is not None:
                    leeftijd_bij_overlijden = bereken_jaren(geb, sterf)
                    jaren_geleden = dit_jaar - sterf.year
                    status_geb_statisch = (
                        f"°{geb.year} – †{sterf.year} "
                        f"({leeftijd_bij_overlijden} jaar geworden, † {jaren_geleden} jaar geleden in {dit_jaar})"
                    )
                    status_geb_ics = f"†{sterf.strftime('%d/%m/%Y')}, †{leeftijd_bij_overlijden} jaar"
                else:
                    status_geb_statisch = f"°{geb.year} – † (sterfdatum onbekend)"
                    status_geb_ics = "†onbekend"

                items.append({
                    "id": persoon_id,
                    "maand": geb.month,
                    "dag": geb.day,
                    "jaar": geb.year,
                    "sterfjaar": sterf.year if sterf else None,
                    "type": "°",
                    "categorie": "geboorte_overleden",
                    "naam": volledige_naam,
                    "spoor": spoor,
                    "overleden": True,
                    "status_statisch": status_geb_statisch,
                    "status_ics": status_geb_ics,
                })

            if sterf is not None:
                jaren_geleden = dit_jaar - sterf.year
                if geb is not None:
                    leeftijd_bij_overlijden = bereken_jaren(geb, sterf)
                    status_sterf_statisch = (
                        f"†{sterf.year} ({jaren_geleden} jaar geleden in {dit_jaar}, "
                        f"°{geb.year}, {leeftijd_bij_overlijden} jaar geworden)"
                    )
                    status_sterf_ics = f"°{geb.strftime('%d/%m/%Y')}, †{leeftijd_bij_overlijden} jaar"
                else:
                    status_sterf_statisch = (
                        f"†{sterf.year} ({jaren_geleden} jaar geleden in {dit_jaar}, geboortedatum onbekend)"
                    )
                    status_sterf_ics = "°onbekend"

                items.append({
                    "id": persoon_id,
                    "maand": sterf.month,
                    "dag": sterf.day,
                    "jaar": sterf.year,
                    "sterfjaar": sterf.year,
                    "type": "†",
                    "categorie": "overlijden",
                    "naam": volledige_naam,
                    "spoor": spoor,
                    "overleden": True,
                    "status_statisch": status_sterf_statisch,
                    "status_ics": status_sterf_ics,
                })

    items.sort(key=lambda x: (x["maand"], x["dag"], x["jaar"], x["type"], x["naam"]))
    return items, zonder_datum, gevonden_struiken


# ---------------------------------------------------------------------------
# TXT-UITVOER
# ---------------------------------------------------------------------------
def schrijf_txt(
    items: list[dict],
    zonder_datum: list[tuple],
    uitvoer_pad: Path,
    onderwerp: str,
    toon_spoor: bool,
    vandaag: date,
) -> None:
    titel = f"{onderwerp.upper()} — VERJAARDAGSKALENDER & HERDENKINGEN ({vandaag.year})"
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
        spoor_tekst = f" [{item['spoor']}]" if (toon_spoor and item["spoor"]) else ""
        regels.append(
            f"{item['dag']:02d}/{item['maand']:02d}  {item['type']} {item['naam']}"
            f"{spoor_tekst} — {item['status_statisch']}"
        )

    if zonder_datum:
        regels.extend(["", "--- ZONDER GEBOORTE- OF STERFDATUM ---"])
        for naam, spoor, overleden in sorted(zonder_datum):
            spoor_tekst = f" [{spoor}]" if (toon_spoor and spoor) else ""
            extra = " (†, data onbekend)" if overleden else ""
            regels.append(f"  {naam}{spoor_tekst}{extra}")

    uitvoer_pad.write_text("\n".join(regels) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# PDF-UITVOER
# ---------------------------------------------------------------------------
def schrijf_pdf(
    items: list[dict],
    zonder_datum: list[tuple],
    uitvoer_pad: Path,
    onderwerp: str,
    toon_spoor: bool,
    vandaag: date,
) -> None:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:
        raise SystemExit(
            "Fout: 'reportlab' is niet geïnstalleerd. Installeer met: pip install reportlab"
        ) from exc

    doc = SimpleDocTemplate(
        str(uitvoer_pad),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=16 * mm,
        bottomMargin=18 * mm,
        title=f"{onderwerp} — Verjaardagskalender & Herdenkingen ({vandaag.year})",
    )

    styles = getSampleStyleSheet()
    titel_stijl = ParagraphStyle(
        "Titel",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        textColor=colors.HexColor("#1B365D"),
        spaceAfter=2 * mm,
    )
    subtitel_stijl = ParagraphStyle(
        "Subtitel",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        textColor=colors.HexColor("#555555"),
        spaceAfter=6 * mm,
    )
    maand_stijl = ParagraphStyle(
        "Maand",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        textColor=colors.white,
        leftIndent=2 * mm,
    )
    cel_stijl = ParagraphStyle(
        "Cel",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#222222"),
    )
    cel_overleden_stijl = ParagraphStyle(
        "CelOverleden",
        parent=cel_stijl,
        fontName="Helvetica-Oblique",
        textColor=colors.HexColor("#555555"),
    )

    elementen = [
        Paragraph(f"{onderwerp.upper()} — VERJAARDAGSKALENDER &amp; HERDENKINGEN ({vandaag.year})", titel_stijl),
        Paragraph(
            f"Opgemaakt op {vandaag.strftime('%d/%m/%Y')} — {len(items)} kalendervermeldingen",
            subtitel_stijl,
        ),
    ]

    per_maand: dict[int, list[dict]] = {}
    for item in items:
        per_maand.setdefault(item["maand"], []).append(item)

    col_widths = [13 * mm, 6 * mm, 42 * mm, 52 * mm, 67 * mm] if toon_spoor else [14 * mm, 7 * mm, 55 * mm, 104 * mm]

    for maand_nr in sorted(per_maand.keys()):
        maand_titel = Table(
            [[Paragraph(MAANDEN[maand_nr].upper(), maand_stijl)]],
            colWidths=[180 * mm],
        )
        maand_titel.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#1B365D")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elementen.append(maand_titel)

        rijen = []
        for item in per_maand[maand_nr]:
            stijl = cel_overleden_stijl if item["overleden"] else cel_stijl
            datum_str = f"{item['dag']:02d}/{item['maand']:02d}"
            if toon_spoor:
                rijen.append([
                    Paragraph(datum_str, stijl),
                    Paragraph(item["type"], stijl),
                    Paragraph(item["naam"], stijl),
                    Paragraph(item["spoor"], stijl),
                    Paragraph(item["status_statisch"], stijl),
                ])
            else:
                rijen.append([
                    Paragraph(datum_str, stijl),
                    Paragraph(item["type"], stijl),
                    Paragraph(item["naam"], stijl),
                    Paragraph(item["status_statisch"], stijl),
                ])

        tabel = Table(rijen, colWidths=col_widths)
        tabel.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#F4F6F9")]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDE2E8")),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]))
        elementen.append(tabel)
        elementen.append(Spacer(1, 5 * mm))

    if zonder_datum:
        header_zd = Table(
            [[Paragraph("ZONDER GEBOORTE- OF STERFDATUM", maand_stijl)]],
            colWidths=[180 * mm],
        )
        header_zd.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#6C757D")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        elementen.append(header_zd)

        zd_rijen = []
        for naam, spoor, overleden in sorted(zonder_datum):
            stijl = cel_overleden_stijl if overleden else cel_stijl
            extra = " (†, data onbekend)" if overleden else ""
            if toon_spoor:
                zd_rijen.append([Paragraph(f"{naam}{extra}", stijl), Paragraph(spoor, stijl)])
            else:
                zd_rijen.append([Paragraph(f"{naam}{extra}", stijl)])

        zd_tabel = Table(zd_rijen, colWidths=[95 * mm, 85 * mm] if toon_spoor else [180 * mm])
        zd_tabel.setStyle(TableStyle([
            ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor("#F4F6F9")]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDE2E8")),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ]))
        elementen.append(zd_tabel)

    def voettekst(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(15 * mm, 10 * mm, f"{onderwerp} — Familiekalender {vandaag.year}")
        canvas.drawRightString(195 * mm, 10 * mm, f"Pagina {doc_obj.page}")
        canvas.restoreState()

    doc.build(elementen, onFirstPage=voettekst, onLaterPages=voettekst)


# ---------------------------------------------------------------------------
# ICALENDAR (.ICS) UITVOER VOOR GOOGLE CALENDAR & IPHONE (APPLE AGENDA)
# ---------------------------------------------------------------------------
def ics_escape(tekst: str) -> str:
    schoon = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", tekst)
    return (
        schoon.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
    )


def fold_ics_line(regel: str) -> str:
    """Vouwt lange regels volgens RFC 5545 (max 75 octets) zonder escape-paren of UTF-8 te breken."""
    if len(regel.encode("utf-8")) <= 75:
        return regel
    delen = []
    huidig = ""
    for teken in regel:
        limiet = 75 if not delen else 74
        test = huidig + teken
        if len(test.encode("utf-8")) > limiet:
            if huidig.endswith("\\") and not huidig.endswith("\\\\"):
                delen.append(huidig[:-1])
                huidig = " \\" + teken
            else:
                delen.append(huidig)
                huidig = " " + teken
        else:
            huidig = test
    if huidig:
        delen.append(huidig)
    return "\r\n".join(delen)


def schrijf_ics(
    items: list[dict],
    uitvoer_pad: Path,
    onderwerp: str,
    toon_spoor: bool,
    vandaag: date,
    target: str,  # "google" of "iphone"
) -> None:
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    cal_naam = f"{onderwerp} — Verjaardagen & Herdenkingen"

    regels = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Familiekalender//Verjaardagskalender NL//NL",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{ics_escape(cal_naam)}",
        "X-WR-TIMEZONE:Europe/Brussels",
    ]

    for item in items:
        maand = item["maand"]
        dag = item["dag"]
        jaar = item["jaar"]
        naam = item["naam"]
        spoor = item["spoor"]

        korte_tak = spoor.split(";")[0].strip() if spoor else ""
        tak_in_titel = f" [{korte_tak}]" if (toon_spoor and korte_tak) else ""

        start_jaar = vandaag.year
        is_schrikkel = (start_jaar % 4 == 0 and (start_jaar % 100 != 0 or start_jaar % 400 == 0))
        start_dag = 28 if (maand == 2 and dag == 29 and not is_schrikkel) else dag

        dtstart = f"{start_jaar:04d}{maand:02d}{start_dag:02d}"
        eind_datum = date.fromordinal(date(start_jaar, maand, start_dag).toordinal() + 1)
        dtend = eind_datum.strftime("%Y%m%d")

        if maand == 2 and dag == 29:
            rrule = "RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1"
        else:
            rrule = f"RRULE:FREQ=YEARLY;BYMONTH={maand};BYMONTHDAY={dag}"

        titel = f"{jaar}{item['type']}{naam}{tak_in_titel}"

        beschrijving_regels = [item["status_ics"]]
        if spoor:
            beschrijving_regels.append(f"Spoor: {spoor}")
        beschrijving = "\n".join(beschrijving_regels)

        persoon_sleutel = item["id"] or f"{naam}-{spoor}"
        uid = (
            f"{uuid.uuid5(uuid.NAMESPACE_DNS, f'{persoon_sleutel}-{item['categorie']}-{jaar}-{maand}-{dag}')}"
            "@familiekalender"
        )

        regels.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;VALUE=DATE:{dtstart}",
            f"DTEND;VALUE=DATE:{dtend}",
            rrule,
            f"SUMMARY:{ics_escape(titel)}",
            f"DESCRIPTION:{ics_escape(beschrijving)}",
            "TRANSP:TRANSPARENT",
            "STATUS:CONFIRMED",
        ])

        if target == "iphone":
            if item["categorie"] == "verjaardag":
                regels.append("X-APPLE-SPECIAL-DAY:BIRTHDAY")
                regels.append(f"X-APPLE-BIRTH-YEAR:{jaar}")
            regels.extend([
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{ics_escape(titel)}",
                "TRIGGER;VALUE=DURATION:PT9H",
                "END:VALARM",
            ])

        regels.append("END:VEVENT")

    regels.append("END:VCALENDAR")

    inhoud = "\r\n".join(fold_ics_line(r) for r in regels) + "\r\n"
    uitvoer_pad.write_text(inhoud, encoding="utf-8", newline="")


# ---------------------------------------------------------------------------
# HOOFDPROGRAMMA
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(
        prog="memokalender.py",
        description="Genereer een verjaardagskalender vanuit een CSV-export.",
        epilog=(
            "voorbeelden:\n"
            "  python memokalender.py \"memo Nonkel Cyriel-2026-12-26.csv\"\n"
            "  python memokalender.py \"memo Nonkel Cyriel-2026-12-26.csv\" -f t\n"
            "  python memokalender.py \"memo Nonkel Cyriel-2026-12-26.csv\" -f g\n"
            "  python memokalender.py \"memo Nonkel Cyriel-2026-12-26.csv\" -f i"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "csv_bestand",
        help="Pad naar het invoer-CSV-bestand",
    )
    parser.add_argument(
        "uitvoer_bestand",
        nargs="?",
        default=None,
        help="Optioneel pad naar het uitvoerbestand",
    )
    parser.add_argument(
        "-f", "--format",
        type=parse_formaat,
        default=None,
        metavar="FORMAAT",
        help="Uitvoerformaat: p/pdf (standaard), t/txt/text, g/google (.ics), i/iphone (.ics)",
    )

    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    args = parser.parse_args()

    invoer = Path(args.csv_bestand)
    if not invoer.exists():
        raise SystemExit(f"Fout: bestand '{invoer}' niet gevonden.")

    if args.format is not None:
        doelformaat = args.format
    elif args.uitvoer_bestand and Path(args.uitvoer_bestand).suffix.lower() == ".txt":
        doelformaat = "txt"
    else:
        doelformaat = "pdf"

    vandaag = date.today()
    items, zonder_datum, gevonden_struiken = lees_familie_data(invoer, vandaag)
    toon_spoor = len(gevonden_struiken) > 1
    onderwerp = bepaal_onderwerp(invoer, gevonden_struiken)

    if args.uitvoer_bestand:
        uitvoer = Path(args.uitvoer_bestand)
    elif doelformaat in ("pdf", "txt"):
        uitvoer = invoer.with_suffix(f".{doelformaat}")
    else:
        uitvoer = invoer.with_name(f"{onderwerp}-{doelformaat}.ics")

    if doelformaat == "pdf":
        schrijf_pdf(items, zonder_datum, uitvoer, onderwerp, toon_spoor, vandaag)
    elif doelformaat == "txt":
        schrijf_txt(items, zonder_datum, uitvoer, onderwerp, toon_spoor, vandaag)
    else:
        schrijf_ics(items, uitvoer, onderwerp, toon_spoor, vandaag, target=doelformaat)

    print(f"Klaar! {len(items)} kalenderitems geschreven naar '{uitvoer}' (formaat: {doelformaat}).")
    if zonder_datum and doelformaat in ("google", "iphone"):
        print(f"Opmerking: {len(zonder_datum)} personen zonder datum zijn niet in het .ics-bestand opgenomen.")


if __name__ == "__main__":
    main()
