"""Разнос поставщиков пишет «Приход» таблицы «Поставщики» (ADR-133).

Просьба пользователя (2026-12-08): «из выписки поставщики разносит
в столбец оплата а надо поступление — переделать только в таблице
поставщики». Сумма из выписки должна попадать в столбец «Приход»
недельной таблицы, а не в «Оплата»; прежние записи «Оплата» (до
ADR-133) снимаются при переразносе, чтобы одна сумма не стояла в
двух столбцах.
"""
from decimal import Decimal

from oplata.models import (
    AppData,
    Counterparty,
    KIND_INCOME,
    KIND_PAYMENT,
    Operation,
)
from oplata.statement_match import (
    Match,
    TARGET_SUPPLIERS,
    base_amount,
    write_target,
)


def _store() -> tuple[AppData, Counterparty]:
    data = AppData()
    supplier = Counterparty(name="Поставщик", unp="123456789")
    data.suppliers.append(supplier)
    return data, supplier


def test_supplier_write_goes_to_income_column():
    """Запись разноса — «Приход» (столбец «Приход», не «Оплата»)."""
    data, supplier = _store()
    write_target(
        data, TARGET_SUPPLIERS, supplier.id, "", "2026-10-27",
        Decimal("500"),
    )
    assert [
        (op.kind, op.amount)
        for op in data.operations
        if op.counterparty_id == supplier.id
    ] == [(KIND_INCOME, "500.00")]
    # «Уже в базе» читает тот же столбец, в который пишет разнос.
    match = Match(TARGET_SUPPLIERS, "", counterparty_id=supplier.id)
    assert base_amount(data, match, "2026-10-27") == Decimal("500.00")


def test_supplier_clear_removes_legacy_payment_too():
    """Снятие (переразнос) убирает и «Оплату» прежних версий."""
    data, supplier = _store()
    # До ADR-133 разнос писал поставщику «Оплату».
    data.operations.append(
        Operation(
            kind=KIND_PAYMENT,
            counterparty_id=supplier.id,
            date="2026-10-27",
            amount="300.00",
        )
    )
    write_target(data, TARGET_SUPPLIERS, supplier.id, "", "2026-10-27", None)
    assert [
        op for op in data.operations if op.counterparty_id == supplier.id
    ] == []


def test_supplier_income_write_keeps_manual_income_replacement():
    """Как и раньше: запись дня одного типа заменяется, а не складывается."""
    data, supplier = _store()
    write_target(
        data, TARGET_SUPPLIERS, supplier.id, "", "2026-10-27",
        Decimal("100"),
    )
    write_target(
        data, TARGET_SUPPLIERS, supplier.id, "", "2026-10-27",
        Decimal("250"),
    )
    assert [
        (op.kind, op.amount)
        for op in data.operations
        if op.counterparty_id == supplier.id
    ] == [(KIND_INCOME, "250.00")]
