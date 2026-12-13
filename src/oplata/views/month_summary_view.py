"""Общее окно сводки «по месяцам, кварталам и году» (v0.32.0).

Окно одно, данных два: оплат и поступлений. Всё, кроме источника
строк, совпадает — таблица, выбор года, ширины колонок, — поэтому
общий класс лежит здесь, а ``PaymentsSummaryDialog`` и
``IncomingSummaryDialog`` задают только заголовок и расчёт.

Раскладка колонок (просьба пользователя v0.32.0):

* колонка «Вид» — **узкая**, ровно по названию, без растяжки;
* в «Сводке оплат» вторая колонка — **«НДС»** (ставка вида,
  v0.34.0), тоже узкая, по содержимому;
* все числовые колонки (12 месяцев, 4 квартала, «Год») делят
  оставшуюся ширину **поровну**; v0.34.0: последняя колонка
  называется «Год», раньше — «Всего за год»; v0.77.0: в «Сводке
  оплат» они на 30 % шире (``WIDE_NUMBER_COLUMNS``), таблица
  прокручивается по горизонтали, а первые колонки закреплены
  (``FROZEN_COLUMNS``);
* минимальная ширина числовой колонки — 92 px: на узком экране
  появляется горизонтальная прокрутка, а не обрезанные цифры.

v0.34.0: в «Сводке оплат» рядом с «Текущий год» стоит кнопка
**«Без НДС»** — переключатель показа сумм за минусом НДС: зелёная
кнопка — оплаты с НДС (как сейчас), красная — суммы без НДС
(240 при ставке 20 % показываются как 200; ставка 0 или пустая —
сумма не меняется).
"""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import calc, styles
from ..dates import fmt_money_plain, fmt_vat_rate
from ..storage import BASE_TITLES, DataStore

_MONEY_ALIGN = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
# Числовой колонке хватает места на «1 000 000,00».
MIN_NUMBER_COLUMN = 92
# v0.77.0: месяцы, кварталы и «Год» в «Сводке оплат» на 30 % шире
# своей растянутой доли — в прежнюю ширину «1 000 000,00» влезал, но
# читался впритык. Таблица становится шире окна и прокручивается по
# горизонтали; первые колонки закреплены, поэтому вид оплаты виден
# всегда. v0.89.18: закрепление переделано («таблица наезжает одна на
# другую», скрин 4 пользователя) — вместо накладки-поверхности две
# таблицы рядом: левая с текстовыми колонками, правая с числами;
# прокрутка по вертикали синхронная, горизонтальная у каждой своя.
NUMBER_WIDTH_SCALE = 1.3
# Год выбирается в окне: от условного начала ведения базы до далёкого
# будущего — чтобы год можно было и нажать, и вписать руками.
MIN_YEAR = 2000
MAX_YEAR = 2100
# v0.34.0: последняя колонка — итог за год; раньше она называлась
# «Всего за год», пользователь просил сократить до «Год».
YEAR_COLUMN_TITLE = "Год"
# v0.76.0: колонка «Примечание» — подпись вида оплаты из его карточки
# (как в блоке «Оплата»). Показываем её рядом с названием, чтобы вид
# было проще узнать, когда названия похожи.
NOTE_COLUMN_TITLE = "Примечание"
# Кнопка-переключатель «Без НДС»: зелёная — суммы с НДС (как ввели),
# красная — суммы за минусом НДС.
_VAT_BUTTON_BASE = (
    "color:#fff;border:none;border-radius:8px;padding:7px 16px;font-weight:700"
)
_VAT_WITH = f"QPushButton{{background:{styles.GREEN};{_VAT_BUTTON_BASE}}}"
_VAT_WITHOUT = f"QPushButton{{background:{styles.RED};{_VAT_BUTTON_BASE}}}"


class MonthSummaryDialog(QDialog):
    """Окно сводки: строки — виды, столбцы — месяцы, кварталы, год."""

    # Заголовок окна, слово в подписи («Оплаты за … год») и подпись
    # первой колонки.
    TITLE = ""
    PERIOD_WORD = ""
    KIND_COLUMN_TITLE = ""
    # v0.34.0: колонка «НДС» и кнопка «Без НДС» — только в «Сводке
    # оплат»: у поступлений ставки НДС нет.
    SHOW_VAT = False
    # v0.76.0: колонка «Примечание» — только в «Сводке оплат»: у
    # поступлений своих видов нет, а значит, и примечаний.
    SHOW_NOTE = False
    # v0.77.0: числовые колонки шире своей доли на NUMBER_WIDTH_SCALE
    # — только в «Сводке оплат» (просьба пользователя).
    WIDE_NUMBER_COLUMNS = False
    # v0.77.0: сколько левых колонок закреплено (не уезжают при
    # горизонтальной прокрутке). Ноль — без закрепления.
    FROZEN_COLUMNS = 0

    def __init__(
        self,
        store: DataStore,
        on_date: date,
        parent: QDialog | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        # Базу показываем в заголовке: таблица считается по активной
        # базе, а их две — МИР и КОРЕЛИЧИ.
        self.base_title = BASE_TITLES.get(store.base_key, "")
        self.setWindowTitle(
            f"{self.TITLE} — {self.base_title}" if self.base_title else self.TITLE
        )
        # v0.32.0: окно раскрывается на весь экран — 18 колонок на
        # обычном окне не помещались. Размер оставлен запасным: если
        # система не применит развёрнутое состояние, окно не будет
        # мелким.
        self.resize(1400, 760)
        self.setWindowState(Qt.WindowState.WindowMaximized)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        title = QLabel(self.TITLE)
        title.setStyleSheet(f"font-weight:800;font-size:{styles.fs(16)}px")
        root.addWidget(title)

        # --- выбор года ---
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Год"))
        self.year_spin = QSpinBox()
        self.year_spin.setRange(MIN_YEAR, MAX_YEAR)
        self.year_spin.setValue(on_date.year)
        self.year_spin.setFixedWidth(110)
        bar.addWidget(self.year_spin)
        this_year = QPushButton("Текущий год")
        this_year.clicked.connect(self.go_this_year)
        bar.addWidget(this_year)
        if self.SHOW_VAT:
            # v0.34.0: «Без НДС» — переключатель: зелёная (с НДС,
            # как ввели) / красная (суммы за минусом НДС).
            self.without_vat_button = QPushButton("Без НДС")
            self.without_vat_button.setCheckable(True)
            self.without_vat_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.without_vat_button.setToolTip(
                "Зелёная — оплаты с НДС; красная — суммы за минусом НДС"
            )
            self.without_vat_button.toggled.connect(self._apply_vat_style)
            self.without_vat_button.toggled.connect(lambda *_: self.refresh())
            self._apply_vat_style()
            bar.addWidget(self.without_vat_button)
        bar.addStretch(1)
        root.addLayout(bar)

        self.period_label = QLabel("")
        self.period_label.setStyleSheet(f"color:{styles.MUTED}")
        root.addWidget(self.period_label)

        # --- таблица: вид, 12 месяцев, 4 квартала, всего ---
        self.headers = self._headers()
        self.table = QTableWidget(0, len(self.headers))
        # v0.26.5: без фокуса — без рамки на нажатой ячейке.
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setHorizontalHeaderLabels(self.headers)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.table.setStyleSheet(
            "QTableWidget{"
            f"background:#fffdf8;border:1px solid {styles.BORDER};"
            "border-radius:8px;"
            f"gridline-color:{styles.TABLE_GRID}}}"
            + styles.WIDE_SCROLLBAR
        )
        # v0.89.18: закреплённые колонки — отдельная слева таблица
        # (вместо накладки поверх основной: накладка «наезжала» на
        # строки и «уезжала» вместе с прокруткой — скрин 4).
        self.frozen_table: QTableWidget | None = None
        if self.FROZEN_COLUMNS:
            self.table.setVerticalScrollMode(
                QAbstractItemView.ScrollMode.ScrollPerPixel
            )
            # Основная таблица отдаёт текстовые колонки влево: в ней
            # остаются только числа (месяцы, кварталы, «Год»).
            self.table.setColumnCount(len(self.headers) - self.text_columns)
            self.table.setHorizontalHeaderLabels(self.headers[self.text_columns:])
            self.frozen_table = self._build_frozen_table()
            self.table.installEventFilter(self)
            self.frozen_table.installEventFilter(self)
            row = QHBoxLayout()
            row.setSpacing(0)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(self.frozen_table)
            row.addWidget(self.table, stretch=1)
            holder = QWidget()
            holder.setLayout(row)
            root.addWidget(holder, stretch=1)
            # Колесо над левыми колонками листает основную таблицу
            # (eventFilter), а вертикальная прокрутка синхронизируется
            # в обе стороны — обе таблицы с одинаковыми высотами строк.
            self.table.verticalScrollBar().valueChanged.connect(
                self._sync_frozen_scroll
            )
            self.frozen_table.verticalScrollBar().valueChanged.connect(
                self._sync_main_scroll
            )
            # Правка ширины колонки мышью двигает и саму таблицу.
            self.frozen_table.horizontalHeader().sectionResized.connect(
                self._sync_frozen_min
            )
        else:
            root.addWidget(self.table, stretch=1)
        self._setup_columns()

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_button = QPushButton("Закрыть")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

        # Год меняет таблицу сразу.
        self.year_spin.valueChanged.connect(lambda *_: self.refresh())
        self.refresh()

    # ------------------------------------------------------------------ вид
    def _headers(self) -> list[str]:
        # v0.34.0: в «Сводке оплат» вторая колонка — «НДС»; итоговая
        # колонка называется «Год».
        return (
            [self.KIND_COLUMN_TITLE]
            + (["НДС"] if self.SHOW_VAT else [])
            + ([NOTE_COLUMN_TITLE] if self.SHOW_NOTE else [])
            + list(calc.MONTH_TITLES)
            + list(calc.QUARTER_TITLES)
            + [YEAR_COLUMN_TITLE]
        )

    @property
    def text_columns(self) -> int:
        """Сколько первых колонок текстовые: вид, НДС, примечание."""

        return 1 + int(self.SHOW_VAT) + int(self.SHOW_NOTE)

    def _setup_columns(self) -> None:
        """Числовые колонки делят ширину поровну.

        v0.34.0: в «Сводке оплат» колонка «НДС» — по содержимому
        (ставка короткая). v0.89.18: при закреплении текстовые колонки
        живут в левой таблице — в основной только числа, все поровну.
        """

        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(MIN_NUMBER_COLUMN)
        if self.frozen_table is not None:
            for column in range(self.table.columnCount()):
                header.setSectionResizeMode(
                    column, QHeaderView.ResizeMode.Stretch
                )
            return
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        # Текстовые колонки — название, ставка НДС и примечание — по
        # содержимому; числовые делят остаток поровну.
        text_columns = 1 + int(self.SHOW_VAT) + int(self.SHOW_NOTE)
        for column in range(1, text_columns):
            header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        for column in range(text_columns, len(self.headers)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)

    # --------------------------------------------------- закреплённые колонки
    def _build_frozen_table(self) -> QTableWidget:
        """Левая таблица с текстовыми колонками (v0.89.18).

        Раньше закрепление делалось накладкой поверх основной таблицы
        (``FrozenColumns``): строки «наезжали» друг на друга, а названия
        «уезжали» при прокрутке (скрин 4 пользователя). Теперь это
        отдельная таблица рядом: геометрия не считается вручную,
        выравнивание — по одинаковым высотам строк и шапок.
        """

        count = min(self.FROZEN_COLUMNS, self.text_columns)
        view = QTableWidget(0, count)
        view.setHorizontalHeaderLabels(self.headers[:count])
        view.verticalHeader().setVisible(False)
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setStyleSheet(self.table.styleSheet())
        header = view.horizontalHeader()
        header.setMinimumSectionSize(MIN_NUMBER_COLUMN)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        return view

    def _refit_frozen(self) -> None:
        """Подогнать левую таблицу под содержимое и разрешить правку.

        После отзывов на v0.89.18: ширина таблицы бралась из
        ``sizeHint`` (256 px и не рос) — названия обрезались,
        «Примечание» и «НДС» не влезали, колонку нельзя было
        раздвинуть. Теперь ширина = содержимому (но не уже уже
        заданной вручную), колонки тянутся мышью, а таблица растёт
        вместе с ними. Прокрутка основной таблицы при перезаполнении
        возвращается к началу — «январь» снова первый.
        """

        frozen = self.frozen_table
        if frozen is None:
            return
        header = frozen.horizontalHeader()
        widths = [
            frozen.columnWidth(column) for column in range(frozen.columnCount())
        ]
        frozen.resizeColumnsToContents()
        for column, old in enumerate(widths):
            if frozen.columnWidth(column) < old:
                frozen.setColumnWidth(column, old)
        for column in range(frozen.columnCount()):
            header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.Interactive
            )
        self._sync_frozen_min()
        self.table.horizontalScrollBar().setValue(0)

    def _sync_frozen_min(self, *_args) -> None:
        """Минимальная ширина левой таблицы — её колонки целиком.

        Работает и когда пользователь тащит границу колонки: ширина
        меняется → минимум обновляется → виджет растёт или сжимается.
        """

        frozen = self.frozen_table
        if frozen is None:
            return
        width = frozen.horizontalHeader().length()
        if width and frozen.minimumWidth() != width:
            frozen.setMinimumWidth(width)
        frozen.updateGeometry()

    def _sync_frozen_scroll(self, value: int) -> None:
        """Прокрутка основной таблицы → левая та же (пиксели в пиксели)."""

        if self.frozen_table is None:
            return
        bar = self.frozen_table.verticalScrollBar()
        if bar.value() != value:
            bar.setValue(value)

    def _sync_main_scroll(self, value: int) -> None:
        """Колесо над левой таблицей крутит основную (фильтр событий)."""

        bar = self.table.verticalScrollBar()
        if bar.value() != value:
            bar.setValue(value)

    # ------------------------------------------------------------------ НДС
    @property
    def without_vat(self) -> bool:
        """Показывать суммы за минусом НДС (v0.34.0)."""

        return bool(
            self.SHOW_VAT and getattr(self, "without_vat_button", None)
            and self.without_vat_button.isChecked()
        )

    def _apply_vat_style(self) -> None:
        """Зелёная кнопка — с НДС, красная — без НДС (v0.34.0)."""

        button = getattr(self, "without_vat_button", None)
        if button is None:
            return
        button.setStyleSheet(
            _VAT_WITHOUT if button.isChecked() else _VAT_WITH
        )

    # ------------------------------------------------------------------ год
    def current_year(self) -> int:
        return int(self.year_spin.value())

    def set_year(self, year: int) -> None:
        self.year_spin.setValue(year)

    def go_this_year(self) -> None:
        self.set_year(date.today().year)

    # ------------------------------------------------------------- расчёты
    def summary(self) -> calc.PaymentsSummary:  # pragma: no cover - переопределяется
        raise NotImplementedError

    def refresh(self) -> None:
        summary = self.summary()
        period = f"{self.PERIOD_WORD} за {summary.year} год"
        self.period_label.setText(
            f"{period} · база {self.base_title}" if self.base_title else period
        )

        # v0.34.0: «Без НДС» — показываем суммы за минусом НДС по
        # ставке вида (240 при 20 % -> 200; ставка 0 — без изменений).
        lines = [
            calc.row_without_vat(line) if self.without_vat else line
            for line in summary.rows
        ]
        # Строка «Всего» — сумма показанных строк: если из части сумм
        # НДС вычтен, итог считается по тем же цифрам, что в таблице.
        totals = [calc.ZERO] * 12
        for line in lines:
            for index, amount in enumerate(line.months):
                totals[index] += amount
        rows = list(lines) + [calc.payments_row(calc.TOTAL_ROW_TITLE, totals)]
        table = self.table
        frozen = self.frozen_table
        table.setRowCount(len(rows))
        if frozen is not None:
            frozen.setRowCount(len(rows))
        # Текст — название, (в «Сводке оплат») ставка НДС и примечание
        # вида (v0.76.0); при закреплении он живёт в левой таблице,
        # числа — в основной, у каждой таблицы свои колонки с нуля.
        for row, line in enumerate(rows):
            bold = row == len(rows) - 1  # строка «Всего»
            texts: list[object] = [line.name]
            if self.SHOW_VAT:
                texts.append(fmt_vat_rate(line.vat_rate))
            if self.SHOW_NOTE:
                texts.append(getattr(line, "note", "") or "")
            numbers: list[object] = (
                list(line.months) + list(line.quarters) + [line.total]
            )

            def make_item(value: object, money: bool) -> QTableWidgetItem:
                item = QTableWidgetItem(
                    _money(value) if money else str(value)
                )
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                if money:
                    item.setTextAlignment(_MONEY_ALIGN)
                if bold:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                return item

            if frozen is not None:
                for column, value in enumerate(texts):
                    frozen.setItem(row, column, make_item(value, money=False))
                for column, amount in enumerate(numbers):
                    table.setItem(row, column, make_item(amount, money=True))
            else:
                values = texts + numbers
                text_columns = self.text_columns
                for column, amount in enumerate(values):
                    table.setItem(
                        row,
                        column,
                        make_item(amount, money=column >= text_columns),
                    )
        # Ширины пересчитываем после каждого заполнения: строк становится
        # то больше, то меньше; левую таблицу подгоняем под названия.
        self._apply_number_widths()
        self._refit_frozen()


    def _apply_number_widths(self) -> None:
        """Числовые колонки — на 30 % шире своей доли (v0.77.0).

        Доля считается от того места, которое осталось после
        текстовых колонок: сколько пришлось бы на колонку при
        растяжке, столько и берём, но с надбавкой. Таблица от этого
        выходит за край окна — появляется горизонтальная прокрутка.
        """

        if not self.WIDE_NUMBER_COLUMNS:
            return
        table = self.table
        header = table.horizontalHeader()
        if self.frozen_table is not None:
            # Текст живёт в левой таблице: в основной только числа,
            # место под них — вся её ширина.
            numeric = list(range(table.columnCount()))
            taken = 0
        else:
            numeric = list(range(self.text_columns, len(self.headers)))
            taken = sum(
                table.columnWidth(column)
                for column in range(self.text_columns)
            )
        if not numeric:
            return
        free = table.viewport().width() - taken
        if free <= 0:
            return  # окно ещё не отрисовано — применим следующим разом
        # Надбавка считается от той ширины, которую колонка реально
        # занимает сейчас, — а это не всегда доля: на узком экране
        # колонка упирается в минимум (MIN_NUMBER_COLUMN), и прирост
        # надо отсчитывать от него, иначе колонка не изменится.
        current = max(free // len(numeric), MIN_NUMBER_COLUMN)
        width = max(int(round(current * NUMBER_WIDTH_SCALE)), MIN_NUMBER_COLUMN)
        # Без этого последняя колонка («Год») сама растягивается до
        # края: QTableView по умолчанию держит stretchLastSection
        # включённым, и таблица никогда не выходит за край окна, —
        # а значит, прибавка к ширине осталась бы только на бумаге.
        header.setStretchLastSection(False)
        for column in numeric:
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            table.setColumnWidth(column, width)

    def showEvent(self, event):  # noqa: N802 - имя из Qt
        """Пересчитать ширины, когда окно уже показано.

        v0.89.18: при первом показе размер окна становится настоящим
        позже, чем строится раскладка, — числовые колонки пересчитываем
        ещё раз, когда окно увидит пользователь.
        """

        super().showEvent(event)
        QTimer.singleShot(0, self._apply_number_widths)

    def eventFilter(self, watched, event):  # noqa: N802 - имя из Qt
        """Колесо над левыми колонками и ширины при изменении таблицы."""

        if (
            watched is self.frozen_table
            and event.type() == QEvent.Type.Wheel
        ):
            # Левая таблица без своей полосы: колесо отдаём ей —
            # значение уйдёт в основную таблицу через _sync_main_scroll.
            bar = self.frozen_table.verticalScrollBar()
            delta = event.angleDelta().y()
            if delta:
                bar.setValue(bar.value() - delta)
            return True
        if watched is self.table and event.type() == QEvent.Type.Resize:
            self._apply_number_widths()
        return super().eventFilter(watched, event)


def _money(amount: object) -> str:
    """Сумма в виде текста; ноль показываем пустым (таблица читается)."""

    return fmt_money_plain(amount) if amount else ""
