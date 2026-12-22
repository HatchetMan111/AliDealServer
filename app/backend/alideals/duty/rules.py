"""Gespeicherte Zollregeln und Deutschland-Seed (Stand Dezember 2026)."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from ..db import now_iso

# Schätzsätze für die gängigsten AliExpress-Warenarten. Sie ersetzen keine
# verbindliche HS-/TARIC-Einstufung und sind im UI änderbar.
DE_CATEGORIES: list[dict[str, Any]] = [
    {
        "code": "other",
        "label": "Sonstiges",
        "keywords": "",
        "duty_rate": 6.0,
        "vat_rate": 19.0,
    },
    {
        "code": "electronics",
        "label": "Elektronik / Computer",
        "keywords": "handy smartphone tablet laptop notebook computer pc kopfhörer headphone earbuds "
        "lautsprecher speaker kamera camera monitor bildschirm tastatur keyboard maus mouse "
        "powerbank ssd festplatte usb-hub",
        "duty_rate": 0.0,
        "vat_rate": 19.0,
    },
    {
        "code": "accessories",
        "label": "Kabel, Ladegeräte & Zubehör",
        "keywords": "kabel cable ladegerät charger netzteil adapter hülle case tasche bag "
        "halterung mount ständer stand",
        "duty_rate": 3.3,
        "vat_rate": 19.0,
    },
    {
        "code": "clothing",
        "label": "Bekleidung",
        "keywords": "shirt t-shirt hemd hose pants jeans jacke jacket pullover hoodie kapuzenpullover "
        "kleid dress socken socks unterwäsche wäsche mantel",
        "duty_rate": 12.0,
        "vat_rate": 19.0,
    },
    {
        "code": "shoes",
        "label": "Schuhe",
        "keywords": "schuhe shoes sneaker turnschuhe stiefel boots sandalen hausschuhe",
        "duty_rate": 12.0,
        "vat_rate": 19.0,
    },
    {
        "code": "toys",
        "label": "Spielzeug & Modellbau",
        "keywords": "spielzeug toy puzzle puppe doll figur modell model basteln plüschtier "
        "ferngesteuert rc",
        "duty_rate": 4.7,
        "vat_rate": 19.0,
    },
    {
        "code": "home",
        "label": "Haushalt, Küche & Möbel",
        "keywords": "küche kitchen tisch table stuhl chair lampe lamp leuchte aufbewahrung storage "
        "deko decor bett matratze vorhang teppich",
        "duty_rate": 6.0,
        "vat_rate": 19.0,
    },
    {
        "code": "tools",
        "label": "Werkzeug & Garten",
        "keywords": "werkzeug tool bohrer drill schraubendreher screwdriver zange wagenheber "
        "schleifgerät garten garden",
        "duty_rate": 4.0,
        "vat_rate": 19.0,
    },
    {
        "code": "cosmetics",
        "label": "Kosmetik & Pflege",
        "keywords": "cosmetic kosmetik makeup lippenstift lipstick parfüm perfume creme cream "
        "haarpflege shampoo pflege",
        "duty_rate": 5.0,
        "vat_rate": 19.0,
    },
    {
        "code": "jewelry",
        "label": "Schmuck & Uhren",
        "keywords": "schmuck jewelry kette necklace ring ohrringe earrings armband uhr watch",
        "duty_rate": 4.0,
        "vat_rate": 19.0,
    },
    {
        "code": "books",
        "label": "Bücher & Papierwaren",
        "keywords": "buch bücher book roman novel notizbuch heft",
        "duty_rate": 0.0,
        "vat_rate": 7.0,
    },
    {
        "code": "food",
        "label": "Lebensmittel & Getränke",
        "keywords": "lebensmittel food snack tee tea kaffee coffee gewürz sauce süßigkeit",
        "duty_rate": 5.0,
        "vat_rate": 7.0,
    },
]

DE_RULES: list[dict[str, Any]] = [
    {
        "valid_from": "2020-07-01",
        "valid_to": "2026-06-30",
        "name": "Alte Regelung (bis 30.06.2026)",
        "threshold": 150.0,
        "low_flat_duty_per_category": 0.0,
        "low_handling_per_category": 0.0,
        "high_handling_per_category": 0.0,
        "vat_standard": 19.0,
        "vat_reduced": 7.0,
        "ioss_threshold": 150.0,
        "source_url": "https://www.zoll.de/",
        "notes": "Bis 30.06.2026: unter 150 € kein Zoll, nur Einfuhrumsatzsteuer. "
        "Darüber prozentualer Zoll nach Warenart.",
    },
    {
        "valid_from": "2026-07-01",
        "valid_to": "2026-10-31",
        "name": "Kleinpaket-Zoll ab 01.07.2026",
        "threshold": 150.0,
        "low_flat_duty_per_category": 3.0,
        "low_handling_per_category": 0.0,
        "high_handling_per_category": 0.0,
        "vat_standard": 19.0,
        "vat_reduced": 7.0,
        "ioss_threshold": 150.0,
        "source_url": "https://www.test.de/Zollrechner-Zoll-und-Steuern-bei-Online-Bestellungen-im-Ausland-1504289-0/",
        "notes": "Seit 01.07.2026: pauschal 3 € Zoll je Warenart bei Sendungen bis 150 €.",
    },
    {
        "valid_from": "2026-11-01",
        "valid_to": None,
        "name": "Kleinpaket-Zoll + Bearbeitung ab 01.11.2026",
        "threshold": 150.0,
        "low_flat_duty_per_category": 3.0,
        "low_handling_per_category": 2.0,
        "high_handling_per_category": 2.0,
        "vat_standard": 19.0,
        "vat_reduced": 7.0,
        "ioss_threshold": 150.0,
        "source_url": "https://www.test.de/Zollrechner-Zoll-und-Steuern-bei-Online-Bestellungen-im-Ausland-1504289-0/",
        "notes": "Seit November 2026 zusätzlich 2 € Bearbeitungsgebühr je Warenart im Paket "
        "(unabhängig vom Sendungswert); unter 150 € also 5 € je Warenart.",
    },
]


def ensure_duty_seed(conn: sqlite3.Connection) -> None:
    """Legt das DE-Profil und die Regeln nur an, wenn sie fehlen."""
    row = conn.execute("SELECT id FROM duty_profiles WHERE country='DE'").fetchone()
    if row is not None:
        return
    cur = conn.execute(
        "INSERT INTO duty_profiles(country, name, currency, is_default) VALUES('DE', ?, 'EUR', 1)",
        ("Deutschland",),
    )
    profile_id = int(cur.lastrowid)
    for rule in DE_RULES:
        conn.execute(
            """INSERT INTO duty_rules(
                profile_id, valid_from, valid_to, name, threshold,
                low_flat_duty_per_category, low_handling_per_category,
                high_handling_per_category, vat_standard, vat_reduced,
                ioss_threshold, source_url, notes
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                profile_id,
                rule["valid_from"],
                rule["valid_to"],
                rule["name"],
                rule["threshold"],
                rule["low_flat_duty_per_category"],
                rule["low_handling_per_category"],
                rule["high_handling_per_category"],
                rule["vat_standard"],
                rule["vat_reduced"],
                rule["ioss_threshold"],
                rule["source_url"],
                rule["notes"],
            ),
        )
    for cat in DE_CATEGORIES:
        conn.execute(
            """INSERT INTO duty_categories(
                profile_id, code, label, keywords, duty_rate, vat_rate, is_system
            ) VALUES(?, ?, ?, ?, ?, ?, 1)""",
            (
                profile_id,
                cat["code"],
                cat["label"],
                cat["keywords"],
                cat["duty_rate"],
                cat["vat_rate"],
            ),
        )


def seed_duty_categories_for_new_profile(
    conn: sqlite3.Connection, profile_id: int
) -> None:
    for cat in DE_CATEGORIES:
        conn.execute(
            """INSERT OR IGNORE INTO duty_categories(
                profile_id, code, label, keywords, duty_rate, vat_rate, is_system
            ) VALUES(?, ?, ?, ?, ?, ?, 0)""",
            (
                profile_id,
                cat["code"],
                cat["label"],
                cat["keywords"],
                cat["duty_rate"],
                cat["vat_rate"],
            ),
        )


def today() -> date:
    return date.today()


__all__ = ["DE_CATEGORIES", "DE_RULES", "ensure_duty_seed", "today"]
