"""УНП из строки названия («УНП ФП:», «УНП ФБ:») важнее шапочного.

Запрос владельца (вм07.pdf, вм03.pdf): при поиске УНП в приоритете
берём УНП, записанное в том же окне (строке), где и название
организации, — запись вида «УНП ФП:» или «УНП ФБ:»; именно оно
должно использоваться в разнесении выписки. Если такого УНП не
видно — действует прежнее правило («УНП:» из шапки операции).
"""

from decimal import Decimal

from oplata.models import AppData, Counterparty
from oplata.statement import parse_statement_text
from oplata.statement_match import TARGET_SUPPLIERS, classify


def text_fb():
    """Как в вм07: шапочный УНП один, налог платим по другому УНП."""

    return ("07.12.2026 911 1 Счет: BY51 AKBB 3600 5180 0018 7000 0000\n"
            "БИК: AKBBBY2X УНП: 500563252\n"
            "00101 1 036,42 0,00\n"
            "ГУ МФ ПО ГРОДНЕНСКОЙ ОБЛАСТИ\n"
            "Назначение платежа: ПОДОХОДНЫЙ НАЛОГ ИЗ ЗАРАБОТНОЙ ПЛАТЫ ЗА НОЯБРЬ 2026Г.\n"
            "УНП ФБ: 500105025\n"
            "Фактическая дата и время совершения операции: 07.12.2026 09:19:55\n")


def text_fp():
    """Как в вм03: назначение в две строки, приоритетный УНП после."""

    return ("03.12.2026 16059 1 Счет: BY51 AKBB 3600 5180 0018 7000 0000\n"
            "БИК: AKBBBY2X УНП: 500563252\n"
            "0,00 44,50\n"
            "ГЛАВНОЕ УПРАВЛЕНИЕ МФ РБ ПО ГРОДНЕНСКОЙ ОБЛАСТИ\n"
            "Назначение платежа: УНК8 СЕКТОР КУЛЬТУРЫ ДЕРЖАТЕЛЬ\n"
            "ДЛЯ БУМАГИ ДОГ.20/2026 ОТ 01.12.26Г.\n"
            "УНП ФП: 500068443\n"
            "Фактическая дата и время совершения операции: 03.12.2026 12:50:16\n")


def test_fb_unp_from_name_window_overrides_header():
    row = parse_statement_text(text_fb()).rows[0]
    assert row.unp == "500105025"  # приоритет — УНП ФБ, а не шапочный
    assert row.name == "ГУ МФ ПО ГРОДНЕНСКОЙ ОБЛАСТИ"
    assert row.outgoing == Decimal("1036.42")
    assert row.purpose.startswith("ПОДОХОДНЫЙ НАЛОГ")


def test_fp_unp_after_wrapped_purpose_overrides_header():
    row = parse_statement_text(text_fp()).rows[0]
    assert row.unp == "500068443"  # приоритет — УНП ФП
    assert row.name == "ГЛАВНОЕ УПРАВЛЕНИЕ МФ РБ ПО ГРОДНЕНСКОЙ ОБЛАСТИ"
    assert row.incoming == Decimal("44.50")


def test_without_priority_unp_header_rule_stays():
    """Без «УНП ФП/ФБ» — как раньше: УНП из шапки операции."""

    plain = text_fb().replace("УНП ФБ: 500105025\n", "")
    row = parse_statement_text(plain).rows[0]
    assert row.unp == "500563252"


def test_priority_unp_drives_distribution():
    """Разнос идёт по приоритетному УНП, а не по шапочному."""

    row = parse_statement_text(text_fb()).rows[0]
    data = AppData(suppliers=[
        Counterparty(name="ГУ МФ (налог)", unp="500105025", id="tax"),
        Counterparty(name="ГУ МФ (общий)", unp="500563252", id="main"),
    ])
    match = classify(row, data)
    assert match.target == TARGET_SUPPLIERS
    assert match.counterparty_id == "tax"  # налоговый УНП, не шапочный
