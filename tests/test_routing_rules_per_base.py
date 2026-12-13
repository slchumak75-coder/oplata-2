"""Правила разноса — свои у каждой базы (ADR-135).

Запрос владельца: «У Мир и Кореличи свой индивидуальный, не связанный
друг с другом набор правил разноса сумм; у одного может быть 5, у
другого 10 — они не унифицируются». Общий файл v0.89.14
(routing-rules.json) при первом запуске один раз переносится в обе
базы и выходит из обращения: удалённое в КОРЕЛИЧАХ правило после
переключений МИР ↔ КОРЕЛИЧИ не возвращается.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from decimal import Decimal

from oplata.models import AppData, Counterparty, RoutingRule
from oplata.routing_shared import FILE_NAME
from oplata.statement import StatementRow
from oplata.statement_match import (
    TARGET_NEW_PAYMENT,
    TARGET_SUPPLIERS,
    classify,
)
from oplata.storage import BASE_KORELICHI, BASE_MIR, DataStore


def setup_bases(tmp_path):
    mir = AppData()
    kor = AppData()
    person_m = Counterparty(name="Тест", unp="123456789", note="основной", id="mir-id")
    person_k = Counterparty(name="Тест", unp="123456789", note="основной", id="kor-id")
    mir.suppliers = [person_m]
    kor.suppliers = [person_k, Counterparty(name="Другая", unp="123456789", id="other")]
    mir.routing_rules = [RoutingRule(unp="123456789", words=["договор"], target="suppliers", counterparty_id="mir-id")]
    kor.routing_rules = [RoutingRule(unp="123456789", words=["ДОГОВОР"], target="suppliers", counterparty_id="other")]
    for name, data in (("data.json", mir), ("data-korelichi.json", kor)):
        (tmp_path / name).write_text(json.dumps(data.to_dict(), ensure_ascii=False), encoding="utf-8")
    return mir, kor


def write_shared_file(tmp_path, rules):
    payload = {"version": 1, "rules": [asdict(rule) for rule in rules]}
    (tmp_path / FILE_NAME).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def test_legacy_shared_rules_flow_into_both_bases(tmp_path):
    """Общий файл v0.89.14 один раз переносится в обе базы (ADR-135)."""

    setup_bases(tmp_path)
    extra = RoutingRule(
        unp="100325912", words=["комиссия"], target="other_payment",
        payment_name="Услуги банка",
    )
    write_shared_file(tmp_path, [extra])
    (tmp_path / "routing-rules.initialized").write_text("1\n", encoding="utf-8")

    store = DataStore(base_key=BASE_MIR)
    mir_words = [rule.words for rule in store.data.routing_rules]
    assert ["договор"] in mir_words    # своё правило базы сохранилось
    assert ["комиссия"] in mir_words    # общее перенеслось
    on_disk = json.loads((tmp_path / "data.json").read_text(encoding="utf-8"))
    assert ["комиссия"] in [r["words"] for r in on_disk["routing_rules"]]

    assert store.switch_base(BASE_KORELICHI)
    kor_words = [rule.words for rule in store.data.routing_rules]
    assert ["ДОГОВОР"] in kor_words
    assert ["комиссия"] in kor_words
    on_disk = json.loads(
        (tmp_path / "data-korelichi.json").read_text(encoding="utf-8")
    )
    assert ["комиссия"] in [r["words"] for r in on_disk["routing_rules"]]

    # Общий файл убран из обращения; без него старые версии
    # пересоберут его из баз (маркер initialized убран).
    assert not (tmp_path / FILE_NAME).exists()
    assert (tmp_path / "routing-rules.superseded.json").is_file()
    assert (tmp_path / "routing-rules.per-base").is_file()
    assert not (tmp_path / "routing-rules.initialized").exists()


def test_deleted_rules_stay_deleted_after_switching(tmp_path):
    """Жалоба: «в КОРЕЛИЧАХ удаляю правила, а после переключений
    МИР ↔ КОРЕЛИЧИ они опять подтягиваются как в МИР»."""

    setup_bases(tmp_path)
    store = DataStore(base_key=BASE_KORELICHI)
    # В КОРЕЛИЧАХ удалили все правила; в МИР — свои, остаются.
    store.save_routing_rules([])
    for _ in range(3):
        assert store.switch_base(BASE_MIR)
        assert store.switch_base(BASE_KORELICHI)
    assert store.data.routing_rules == []
    assert store.switch_base(BASE_MIR)
    assert [rule.words for rule in store.data.routing_rules] == [["договор"]]


def test_returned_shared_file_cannot_resurrect_rules(tmp_path):
    """Файл v0.89.14, вернувшийся из синхронизации, не оживляет правила."""

    setup_bases(tmp_path)
    store = DataStore(base_key=BASE_KORELICHI)
    store.save_routing_rules([])
    # «Старый» общий файл снова в папке (например, вернула синхронизация).
    write_shared_file(tmp_path, [RoutingRule(
        unp="123456789", words=["ДОГОВОР"], target="suppliers",
        counterparty_id="other",
    )])
    again = DataStore(base_key=BASE_KORELICHI)
    assert again.data.routing_rules == []
    # Файл не тронут: старые версии читают его как раньше.
    assert (tmp_path / FILE_NAME).is_file()
    # И в МИР правила не подтянулись.
    assert again.switch_base(BASE_MIR)
    assert [rule.words for rule in again.data.routing_rules] == [["договор"]]


def test_corrupt_shared_file_does_not_break_bases(tmp_path):
    """Битый общий файл не мешает базам: правила читаются из них самих."""

    setup_bases(tmp_path)
    (tmp_path / FILE_NAME).write_text("{", encoding="utf-8")
    store = DataStore(base_key=BASE_MIR)
    assert [rule.words for rule in store.data.routing_rules] == [["договор"]]
    assert store.reload()
    assert store.switch_base(BASE_KORELICHI)
    assert store.data.routing_rules[0].words == ["ДОГОВОР"]


def test_missing_shared_file_is_normal(tmp_path):
    """Без общего файла ничего не блокируется: правила в самих базах."""

    setup_bases(tmp_path)
    store = DataStore(base_key=BASE_MIR)
    assert store.routing_is_current()
    assert store.reload()
    assert store.switch_base(BASE_KORELICHI)
    assert store.data.routing_rules[0].words == ["ДОГОВОР"]


def test_rule_survives_card_rename_via_id(tmp_path):
    """Снимок устарел (карточку переименовали) — правило работает по ID.

    В v0.89.9 правила сопоставлялись по ID и переживали переименование
    карточки; правило хранится в своей базе и ID не теряет.
    """

    setup_bases(tmp_path)
    store = DataStore(base_key=BASE_MIR)
    # Карточку переименовали ПОСЛЕ сохранения правила.
    store.data.suppliers[0].name = "ГУ МФ (обновлено)"
    row = StatementRow(date="01.01.2026", unp="123456789", name="Тест",
                       purpose="договор", outgoing=Decimal("12"))
    match = classify(row, store.data)
    assert match.target == TARGET_SUPPLIERS
    assert match.counterparty_id == "mir-id"


def test_other_payment_rule_survives_rows_without_unp():
    """Правило по виду оплаты работает, если у строк вида не задан УНП.

    В v0.89.14 правило требовало, чтобы УНП у ВСЕХ строк вида совпадал
    с УНП правила, — одна старая строка без УНП («пустая строка = не
    задан», v0.55) убивала разнос комиссии банка. В v0.89.9 проверки
    не было: вид оплаты узнаётся по названию.
    """

    from oplata.models import OUTGOING, add_other_payment
    from oplata.statement_match import match_by_rule

    data = AppData()
    # Старая строка без УНП и строка с УНП правила — как в реальной базе.
    add_other_payment(data, "Услуги банка", "2026-11-06", OUTGOING)
    add_other_payment(data, "Услуги банка", "2026-12-01", OUTGOING,
                      unp="100325912")
    rule = RoutingRule(
        unp="100325912",
        words=["перечисление денежных средств"],
        target="other_payment",
        payment_name="Услуги банка",
        card_unp="100325912",
    )
    match = match_by_rule(rule, data)
    assert match is not None
    assert match.payment_name == "Услуги банка"

    # И вид, у которого УНП не задан вовсе, — тоже подходит.
    only_empty = AppData()
    add_other_payment(only_empty, "Услуги банка", "2026-11-06", OUTGOING)
    assert match_by_rule(rule, only_empty) is not None


def test_ambiguous_and_absent_cards_never_distribute(tmp_path):
    """Нет карточки или их несколько — автоматический разнос запрещён.

    Правило живёт в своей базе (ADR-135): смотрим только карточки
    КОРЕЛИЧИЙ, без подглядывания в МИР.
    """

    setup_bases(tmp_path)
    store = DataStore(base_key=BASE_KORELICHI)
    row = StatementRow(date="01.01.2026", unp="123456789", name="Тест",
                       purpose="договор", outgoing=Decimal("12"))
    rule = store.data.routing_rules[0]
    # 1) ID карточки в этой базе нет → строка остаётся до ручного выбора.
    rule.counterparty_id = "нет-такого-id"
    rule.card_name = None
    assert classify(row, store.data).target == TARGET_NEW_PAYMENT
    # 2) Снимок совпадает с двумя одинаковыми карточками → неоднозначность.
    rule.counterparty_id = None
    rule.card_name, rule.card_unp, rule.card_note = "Тест", "123456789", "основной"
    store.data.suppliers.append(
        Counterparty(name="Тест", unp="123456789", note="основной")
    )
    assert classify(row, store.data).target == TARGET_NEW_PAYMENT
    # 3) Осталась одна подходящая карточка → правило работает.
    store.data.suppliers = store.data.suppliers[:2]
    assert classify(row, store.data).target == TARGET_SUPPLIERS
