"""Every synthetic event, one row per behaviour it tests."""

from __future__ import annotations

from collections.abc import Callable

from eval.generator.engine import BudgetLineDef, InvoiceDef, InvoiceLineDef, Scenario

Builder = Callable[[int], Scenario]

LAYOUTS = ["standard", "reordered", "merged_unit", "landscape", "fancy", "french"]

POOLS = {
    "venue": ["Fjord Conference Center", "Lakeside Venue AS"],
    "catering": ["Arctic Catering AS", "Nordvik Catering"],
    "av": ["Nordic AV Rentals", "Polar AV Solutions"],
    "hotel": ["Birchwood Hotel", "Harborview Hotel"],
    "transport": ["Nordkap Transfers", "Fjellveien Coaches"],
}
CURRENCIES = ["NOK", "EUR"]


_VARIANTS_PER_TUPLE = 2

_TUPLE_POSITIONS: dict[str, int] = {}


def _layout(tuple_id: str, variant: int, forced: str | None) -> str:
    if forced:
        return forced
    position = _TUPLE_POSITIONS[tuple_id] * _VARIANTS_PER_TUPLE + variant
    return LAYOUTS[position % len(LAYOUTS)]


def _supplier(kind: str, variant: int) -> str:
    return POOLS[kind][variant % len(POOLS[kind])]


def _date(variant: int, day: int) -> str:
    return f"2026-0{4 + variant}-{day:02d}"


Deviation = str


def deviation_case(
    tuple_id: str,
    name: str,
    dims: dict[str, str],
    deviation: Deviation,
    layout: str | None = None,
) -> Builder:
    """Build a two-Supplier Event where exactly one line carries `deviation`."""

    def build(variant: int) -> Scenario:
        currency = CURRENCIES[variant % 2]
        offer = f"{tuple_id}-{chr(65 + variant)}"
        position = _TUPLE_POSITIONS[tuple_id]
        persons = 20 + variant * 5 + position * 3
        venue = _supplier("venue", variant)
        catering = _supplier("catering", variant)
        lay = _layout(tuple_id, variant, layout)
        room_price = 6000.0 + variant * 200 + position * 37
        lunch_price = 350.0 + variant * 10 + position * 13

        budget_lines = [
            BudgetLineDef("bl1", "Meeting room, full day", 2, room_price, 15, venue),
            BudgetLineDef("bl2", "Lunch buffet", persons, lunch_price, 15, catering),
        ]
        room_line = InvoiceLineDef("Meeting room, full day", 2, room_price, 15, "bl1")
        lunch_line = InvoiceLineDef("Lunch buffet", persons, lunch_price, 15, "bl2")
        lunch_participants: int | None = None
        extra_venue_lines: list[InvoiceLineDef] = []
        extra_invoices: list[InvoiceDef] = []
        venue_corrupt = False
        lunch_supplier = catering

        if deviation == "clean":
            pass
        elif deviation == "quantity":
            lunch_line = InvoiceLineDef(
                "Lunch buffet", persons + 5, lunch_price, 15, "bl2"
            )
        elif deviation == "price":
            lunch_line = InvoiceLineDef(
                "Lunch buffet", persons, lunch_price + 30, 15, "bl2"
            )
        elif deviation == "unbudgeted":
            extra_venue_lines.append(
                InvoiceLineDef("Late checkout fee", 1, 250, 15, None)
            )
        elif deviation == "unbudgeted_discount":
            extra_venue_lines.append(
                InvoiceLineDef("Loyalty discount", 1, -300, 0, None)
            )
        elif deviation == "fee_no_unit":
            extra_venue_lines.append(
                InvoiceLineDef("Booking fee", 1, 150, 15, None, unit="fee")
            )
        elif deviation == "not_invoiced":
            budget_lines.append(
                BudgetLineDef("bl3", "Welcome gift", persons, 40, 15, catering)
            )
        elif deviation == "vat":
            lunch_line = InvoiceLineDef("Lunch buffet", persons, lunch_price, 25, "bl2")
        elif deviation == "headcount":
            lunch_participants = persons + 5
        elif deviation == "supplier_mismatch":
            lunch_supplier = _supplier("catering", variant + 1)
        elif deviation == "cross_supplier":
            other = _supplier("av", variant)
            extra_invoices.append(
                InvoiceDef(
                    f"{offer}-X1",
                    other,
                    lay,
                    _date(variant, 6),
                    (InvoiceLineDef("Lunch buffet", persons, lunch_price, 15, "bl2"),),
                )
            )
        elif deviation == "quarantine":
            venue_corrupt = True
        elif deviation == "budget_qty_inconsistent":
            budget_lines[1] = BudgetLineDef(
                "bl2", "Lunch buffet", persons - 8, lunch_price, 15, catering
            )
            lunch_line = InvoiceLineDef("Lunch buffet", persons, lunch_price, 15, "bl2")
        else:
            raise ValueError(f"unknown deviation {deviation!r}")

        invoices = [
            InvoiceDef(
                f"{offer}-V1",
                venue,
                lay,
                _date(variant, 1),
                (room_line, *extra_venue_lines),
                corrupt=venue_corrupt,
            ),
            InvoiceDef(
                f"{offer}-C1",
                lunch_supplier,
                lay,
                _date(variant, 2),
                (lunch_line,),
                participants=lunch_participants,
            ),
            *extra_invoices,
        ]
        return Scenario(
            tuple_id,
            name,
            dims,
            offer,
            currency,
            persons,
            tuple(budget_lines),
            tuple(invoices),
        )

    return build


SGL_ROOM_WORDINGS = [
    "Hotel single room",
    "Single room accommodation",
    "Single occupancy room",
    "SGL: single room",
    "Hotel single room, 16-18 Jun",
]


def matching_stress_case(
    tuple_id: str, name: str, dims: dict[str, str], kind: str
) -> Builder:
    """Build an Event stressing one matching-difficulty failure mode."""

    def build(variant: int) -> Scenario:
        currency = CURRENCIES[variant % 2]
        offer = f"{tuple_id}-{chr(65 + variant)}"
        persons = 15 + variant * 5
        transport = _supplier("transport", variant)
        catering = _supplier("catering", variant)
        hotel = _supplier("hotel", variant)
        lay = _layout(tuple_id, variant, None)

        if kind == "ambiguous":
            coach_price = 3000.0 + variant * 250
            minibus_price = 1800.0 + variant * 150
            budget_lines = [
                BudgetLineDef(
                    "bl1", "Airport transfer, coach", 1, coach_price, 15, transport
                ),
                BudgetLineDef(
                    "bl2", "Airport transfer, minibus", 1, minibus_price, 15, transport
                ),
            ]
            line = InvoiceLineDef(
                "Transfer", 1, coach_price, 15, None, needs_review=True
            )
            invoices = [
                InvoiceDef(f"{offer}-T1", transport, lay, _date(variant, 3), (line,))
            ]

        elif kind == "missing_term":
            dinner_price = 600.0 + variant * 40
            farewell_price = 650.0 + variant * 40
            budget_lines = [
                BudgetLineDef(
                    "bl1", "Welcome dinner", persons, dinner_price, 15, catering
                ),
                BudgetLineDef(
                    "bl2", "Farewell dinner", persons, farewell_price, 15, catering
                ),
            ]
            line = InvoiceLineDef(
                "Dinner", persons, dinner_price, 15, None, needs_review=True
            )
            invoices = [
                InvoiceDef(f"{offer}-C1", catering, lay, _date(variant, 4), (line,))
            ]

        elif kind == "dangerous_dup":
            single_qty = 10 + variant * 3
            single_price = 900.0 + variant * 60
            double_qty = 5 + variant * 2
            double_price = 1400.0 + variant * 100
            budget_lines = [
                BudgetLineDef(
                    "bl1", "Hotel single room", single_qty, single_price, 12, hotel
                ),
                BudgetLineDef(
                    "bl2", "Hotel double room", double_qty, double_price, 12, hotel
                ),
            ]
            single_line = InvoiceLineDef(
                "Hotel single room", single_qty, single_price + 50, 12, "bl1"
            )
            double_line = InvoiceLineDef(
                "Hotel double room", double_qty + 2, double_price, 12, "bl2"
            )
            invoices = [
                InvoiceDef(
                    f"{offer}-H1",
                    hotel,
                    lay,
                    _date(variant, 5),
                    (single_line, double_line),
                )
            ]

        elif kind == "dangerous_dup_transport":
            coach_qty = 2 + variant
            coach_billed_qty = 3 + variant
            coach_price = 3000.0 + variant * 200
            minibus_qty = 3 + variant
            minibus_price = 1800.0 + variant * 120
            budget_lines = [
                BudgetLineDef(
                    "bl1",
                    "Airport transfer - coach",
                    coach_qty,
                    coach_price,
                    15,
                    transport,
                ),
                BudgetLineDef(
                    "bl2",
                    "Airport transfer - minibus",
                    minibus_qty,
                    minibus_price,
                    15,
                    transport,
                ),
            ]
            coach_line = InvoiceLineDef(
                "Airport transfer - coach", coach_billed_qty, coach_price, 15, "bl1"
            )
            minibus_line = InvoiceLineDef(
                "Airport transfer - minibus", minibus_qty, minibus_price + 40, 15, "bl2"
            )
            invoices = [
                InvoiceDef(
                    f"{offer}-T1",
                    transport,
                    lay,
                    _date(variant, 6),
                    (coach_line, minibus_line),
                )
            ]

        elif kind == "safe_cluster":
            price = 950.0 + variant * 70
            budget_lines = [
                BudgetLineDef(
                    "bl1", "Hotel single room", len(SGL_ROOM_WORDINGS), price, 12, hotel
                )
            ]
            invoices = [
                InvoiceDef(
                    f"{offer}-H{i}",
                    hotel,
                    lay,
                    _date(variant, 7 + i),
                    (InvoiceLineDef(wording, 1, price, 12, "bl1"),),
                )
                for i, wording in enumerate(SGL_ROOM_WORDINGS)
            ]

        else:
            raise ValueError(f"unknown kind {kind!r}")

        return Scenario(
            tuple_id,
            name,
            dims,
            offer,
            currency,
            persons,
            tuple(budget_lines),
            tuple(invoices),
        )

    return build


def scale_case(tuple_id: str, name: str, dims: dict[str, str], kind: str) -> Builder:
    """Build a many-Invoice, many-Supplier Event."""

    def build(variant: int) -> Scenario:
        currency = CURRENCIES[variant % 2]
        offer = f"{tuple_id}-{chr(65 + variant)}"
        persons = 40 + variant * 10
        suppliers = [
            _supplier(cat, variant + i)
            for i, cat in enumerate(["venue", "catering", "av", "hotel", "transport"])
        ]

        budget_lines = [
            BudgetLineDef(
                f"bl{i}",
                f"Service {i}",
                persons if i == 0 else i + 1,
                200.0 * (i + 1),
                15,
                suppliers[i % len(suppliers)],
            )
            for i in range(6)
        ]
        invoices: list[InvoiceDef] = []

        if kind == "not_invoiced_scale":
            for i in range(5):
                bline = budget_lines[i]
                for half in range(2):
                    qty = bline.qty if half == 0 else 0.0
                    if qty == 0.0:
                        continue
                    line = InvoiceLineDef(
                        bline.name, bline.qty, bline.price, bline.vat, bline.id
                    )
                    invoices.append(
                        InvoiceDef(
                            f"{offer}-S{i}-{half}",
                            bline.supplier,
                            LAYOUTS[i % 6],
                            _date(variant, 8 + i),
                            (line,),
                        )
                    )
            half_qty = round(budget_lines[0].qty / 2, 2)
            for half in range(2):
                line = InvoiceLineDef(
                    budget_lines[0].name,
                    half_qty,
                    budget_lines[0].price,
                    budget_lines[0].vat,
                    "bl0",
                )
                invoices.append(
                    InvoiceDef(
                        f"{offer}-S0-extra{half}",
                        budget_lines[0].supplier,
                        LAYOUTS[half % 6],
                        _date(variant, 14 + half),
                        (line,),
                    )
                )
            budget_lines[0] = BudgetLineDef(
                "bl0",
                budget_lines[0].name,
                half_qty * 2,
                budget_lines[0].price,
                15,
                budget_lines[0].supplier,
            )

        elif kind == "cross_supplier_scale":
            target = budget_lines[0]
            for i, supplier in enumerate([suppliers[0], suppliers[1], suppliers[2]]):
                qty = round(target.qty / 3, 2)
                line = InvoiceLineDef(target.name, qty, target.price, target.vat, "bl0")
                invoices.append(
                    InvoiceDef(
                        f"{offer}-DUP{i}",
                        supplier,
                        LAYOUTS[i % 6],
                        _date(variant, 8 + i),
                        (line,),
                    )
                )
            for i in range(1, 6):
                bline = budget_lines[i]
                line = InvoiceLineDef(
                    bline.name, bline.qty, bline.price, bline.vat, bline.id
                )
                invoices.append(
                    InvoiceDef(
                        f"{offer}-S{i}",
                        bline.supplier,
                        LAYOUTS[i % 6],
                        _date(variant, 11 + i),
                        (line,),
                    )
                )
            bline = budget_lines[1]
            invoices.append(
                InvoiceDef(
                    f"{offer}-S1-again",
                    bline.supplier,
                    "standard",
                    _date(variant, 19),
                    (InvoiceLineDef(bline.name, 0.0, bline.price, bline.vat, "bl1"),),
                )
            )
            invoices = [
                inv for inv in invoices if inv.lines[0].qty != 0.0 or len(inv.lines) > 1
            ]

        else:
            raise ValueError(f"unknown kind {kind!r}")

        return Scenario(
            tuple_id,
            name,
            dims,
            offer,
            currency,
            persons,
            tuple(budget_lines),
            tuple(invoices),
        )

    return build


def multiline_case(tuple_id: str, name: str, dims: dict[str, str]) -> Builder:
    """Build a clean Event whose one Invoice carries many lines, none dominant."""

    def build(variant: int) -> Scenario:
        currency = CURRENCIES[variant % 2]
        offer = f"{tuple_id}-{chr(65 + variant)}"
        persons = 25 + variant * 6
        venue = _supplier("venue", variant)
        lay = _layout(tuple_id, variant, None)
        bump = variant * 15

        items = [
            ("Meeting room, full day", 1, 2600.0 + bump),
            ("Breakout room hire", 1, 900.0 + bump),
            ("Projector & screen", 1, 900.0 + bump),
            ("Flipcharts & markers", 4, 85.0 + variant * 2),
            ("Catering package, refreshments", persons, 90.0 + variant * 2),
            ("Bottled water", persons, 12.0 + variant),
            ("Delegate badges & lanyards", persons, 8.0),
            ("Wi-Fi access", 1, 350.0 + bump),
            ("Cloakroom staffing", 1, 400.0 + bump),
            ("Venue cleaning", 1, 500.0 + bump),
            ("Registration desk staffing", 1, 450.0 + bump),
        ]
        budget_lines = [
            BudgetLineDef(f"bl{i}", desc, qty, price, 15, venue)
            for i, (desc, qty, price) in enumerate(items)
        ]
        invoice_lines = [
            InvoiceLineDef(desc, qty, price, 15, f"bl{i}")
            for i, (desc, qty, price) in enumerate(items)
        ]
        invoices = [
            InvoiceDef(
                f"{offer}-V1", venue, lay, _date(variant, 1), tuple(invoice_lines)
            )
        ]
        return Scenario(
            tuple_id,
            name,
            dims,
            offer,
            currency,
            persons,
            tuple(budget_lines),
            tuple(invoices),
        )

    return build


def many_vat_rates_case(tuple_id: str, name: str, dims: dict[str, str]) -> Builder:
    """Build a clean Event whose one Invoice carries three or more VAT rates."""

    def build(variant: int) -> Scenario:
        currency = CURRENCIES[variant % 2]
        offer = f"{tuple_id}-{chr(65 + variant)}"
        persons = 20 + variant * 5
        catering = _supplier("catering", variant)
        lay = _layout(tuple_id, variant, None)

        items = [
            ("Conference dinner, food", persons, 55.0 + variant * 2, 15.0),
            ("Conference dinner, wine pairing", persons, 25.0 + variant, 25.0),
            ("Printed programme booklets", persons, 6.0 + variant, 0.0),
            ("Bottled water", persons, 4.0, 10.0),
        ]
        budget_lines = [
            BudgetLineDef(f"bl{i}", desc, qty, price, vat, catering)
            for i, (desc, qty, price, vat) in enumerate(items)
        ]
        invoice_lines = [
            InvoiceLineDef(desc, qty, price, vat, f"bl{i}")
            for i, (desc, qty, price, vat) in enumerate(items)
        ]
        invoices = [
            InvoiceDef(
                f"{offer}-C1", catering, lay, _date(variant, 2), tuple(invoice_lines)
            )
        ]
        return Scenario(
            tuple_id,
            name,
            dims,
            offer,
            currency,
            persons,
            tuple(budget_lines),
            tuple(invoices),
        )

    return build


def combined_findings_case(tuple_id: str, name: str, dims: dict[str, str]) -> Builder:
    """Build an Event combining several Finding classes on one Event."""

    def build(variant: int) -> Scenario:
        currency = CURRENCIES[variant % 2]
        offer = f"{tuple_id}-{chr(65 + variant)}"
        persons = 25 + variant * 5
        venue = _supplier("venue", variant)
        catering = _supplier("catering", variant)
        av = _supplier("av", variant)
        av_other = _supplier("av", variant + 1)
        lay = _layout(tuple_id, variant, None)

        room_qty = 2.0
        room_price = 6000.0 + variant * 200
        lunch_qty = float(persons)
        lunch_price = 350.0 + variant * 10
        av_qty = 4.0 + variant
        av_price = 500.0 + variant * 25

        budget_lines = [
            BudgetLineDef(
                "bl1", "Meeting room, full day", room_qty, room_price, 15, venue
            ),
            BudgetLineDef("bl2", "Lunch buffet", lunch_qty, lunch_price, 15, catering),
            BudgetLineDef("bl3", "AV equipment", av_qty, av_price, 15, av),
        ]

        room_line = InvoiceLineDef(
            "Meeting room, full day", room_qty, room_price + 150, 15, "bl1"
        )
        lunch_line = InvoiceLineDef(
            "Lunch buffet", lunch_qty + 6, lunch_price, 15, "bl2"
        )
        av_line_1 = InvoiceLineDef("AV equipment", av_qty + 2, av_price, 15, "bl3")
        av_line_2 = InvoiceLineDef("AV equipment", 1.0, av_price + 80, 15, "bl3")
        checkout_line = InvoiceLineDef("Late checkout fee", 1.0, 250, 15, None)

        invoices = [
            InvoiceDef(
                f"{offer}-V1",
                venue,
                lay,
                _date(variant, 1),
                (room_line, checkout_line),
            ),
            InvoiceDef(f"{offer}-C1", catering, lay, _date(variant, 2), (lunch_line,)),
            InvoiceDef(f"{offer}-A1", av, lay, _date(variant, 3), (av_line_1,)),
            InvoiceDef(f"{offer}-A2", av_other, lay, _date(variant, 4), (av_line_2,)),
        ]
        return Scenario(
            tuple_id,
            name,
            dims,
            offer,
            currency,
            persons,
            tuple(budget_lines),
            tuple(invoices),
        )

    return build


CATALOG: list[tuple[str, dict[str, str], Builder]] = [
    (
        "T01",
        {"extraction": "clean", "matching": "exact", "scenario": "quantity_variance"},
        deviation_case(
            "T01", "quantity-variance-clean", {}, "quantity", layout="standard"
        ),
    ),
    (
        "T02",
        {
            "extraction": "layout-reordered",
            "matching": "minor-wording",
            "scenario": "price_variance",
        },
        deviation_case(
            "T02", "price-variance-reordered", {}, "price", layout="reordered"
        ),
    ),
    (
        "T03",
        {
            "extraction": "layout-merged_unit",
            "matching": "synonym",
            "scenario": "unbudgeted_line",
        },
        deviation_case(
            "T03", "unbudgeted-merged-unit", {}, "unbudgeted", layout="merged_unit"
        ),
    ),
    (
        "T04",
        {"extraction": "standard", "matching": "exact", "scenario": "not_invoiced"},
        deviation_case(
            "T04", "not-invoiced-standard", {}, "not_invoiced", layout="standard"
        ),
    ),
    (
        "T05",
        {
            "extraction": "landscape",
            "matching": "wrong-supplier",
            "scenario": "cross_supplier_duplicate",
        },
        deviation_case(
            "T05", "cross-supplier-landscape", {}, "cross_supplier", layout="landscape"
        ),
    ),
    (
        "T06",
        {
            "extraction": "standard",
            "matching": "exact",
            "scenario": "vat_rate_mismatch",
        },
        deviation_case("T06", "vat-mismatch-standard", {}, "vat", layout="standard"),
    ),
    (
        "T07",
        {"extraction": "fancy", "matching": "exact", "scenario": "supplier_mismatch"},
        deviation_case(
            "T07", "supplier-mismatch-fancy", {}, "supplier_mismatch", layout="fancy"
        ),
    ),
    (
        "T08",
        {
            "extraction": "conflicting_totals",
            "matching": "n/a",
            "scenario": "extraction_quarantined",
        },
        deviation_case(
            "T08", "quarantine-conflicting-totals", {}, "quarantine", layout="standard"
        ),
    ),
    (
        "T10",
        {"extraction": "french", "matching": "exact", "scenario": "headcount_mismatch"},
        deviation_case(
            "T10", "headcount-mismatch-french", {}, "headcount", layout="french"
        ),
    ),
    (
        "T16",
        {
            "extraction": "clean",
            "matching": "ambiguous",
            "scenario": "unmatched_needs_review",
        },
        matching_stress_case("T16", "ambiguous-transfer", {}, "ambiguous"),
    ),
    (
        "T17",
        {
            "extraction": "clean",
            "matching": "missing-distinctive-terms",
            "scenario": "unmatched_needs_review",
        },
        matching_stress_case("T17", "missing-term-dinner", {}, "missing_term"),
    ),
    (
        "T18",
        {
            "extraction": "clean",
            "matching": "dangerous-near-duplicate",
            "scenario": "price_variance_isolated",
        },
        matching_stress_case("T18", "dangerous-dup-room", {}, "dangerous_dup"),
    ),
    (
        "T19",
        {
            "extraction": "clean",
            "matching": "dangerous-near-duplicate",
            "scenario": "quantity_variance_isolated",
        },
        matching_stress_case(
            "T19", "dangerous-dup-transfer", {}, "dangerous_dup_transport"
        ),
    ),
    (
        "T20",
        {
            "extraction": "clean",
            "matching": "safe-near-duplicate-cluster",
            "scenario": "exact_match",
        },
        matching_stress_case("T20", "safe-cluster-sgl", {}, "safe_cluster"),
    ),
    (
        "T21",
        {
            "extraction": "merged_unit",
            "matching": "abbreviation",
            "scenario": "exact_match",
        },
        deviation_case("T21", "abbreviation-av", {}, "clean", layout="merged_unit"),
    ),
    (
        "T24",
        {
            "extraction": "mixed",
            "matching": "exact",
            "scenario": "not_invoiced",
            "scale": "7-invoices-5-suppliers",
        },
        scale_case("T24", "scale-not-invoiced", {}, "not_invoiced_scale"),
    ),
    (
        "T25",
        {
            "extraction": "mixed",
            "matching": "exact",
            "scenario": "cross_supplier_duplicate",
            "scale": "8-invoices-3plus-suppliers-one-line",
        },
        scale_case("T25", "scale-cross-supplier", {}, "cross_supplier_scale"),
    ),
    (
        "T27",
        {
            "extraction": "clean",
            "matching": "exact",
            "scenario": "quantity_variance",
            "budget_integrity": "quantity_inconsistent",
        },
        deviation_case(
            "T27",
            "budget-qty-inconsistent",
            {},
            "budget_qty_inconsistent",
            layout="standard",
        ),
    ),
    (
        "T31",
        {
            "extraction": "clean",
            "matching": "exact",
            "scenario": "unbudgeted_line",
            "note": "discount line, negative net",
        },
        deviation_case(
            "T31", "unbudgeted-discount", {}, "unbudgeted_discount", layout="standard"
        ),
    ),
    (
        "T32",
        {
            "extraction": "clean",
            "matching": "exact",
            "scenario": "unbudgeted_line",
            "note": "fee line, no natural unit",
        },
        deviation_case("T32", "unbudgeted-fee", {}, "fee_no_unit", layout="standard"),
    ),
    (
        "T35",
        {"extraction": "clean", "matching": "exact", "scenario": "zero_findings"},
        deviation_case("T35", "fully-clean-event", {}, "clean", layout="standard"),
    ),
    (
        "T09",
        {
            "extraction": "multiline",
            "matching": "exact",
            "scenario": "zero_findings",
            "lines": "11",
        },
        multiline_case("T09", "multiline-invoice", {}),
    ),
    (
        "T33",
        {
            "extraction": "many_vat_rates",
            "matching": "exact",
            "scenario": "zero_findings",
            "vat_rates": "4",
        },
        many_vat_rates_case("T33", "many-vat-rates", {}),
    ),
    (
        "T36",
        {
            "extraction": "clean",
            "matching": "exact",
            "scenario": "combined_findings",
            "note": (
                "price + quantity + cross-supplier (qty and price both "
                "deviate) + unbudgeted, all on one Event"
            ),
        },
        combined_findings_case("T36", "combined-findings-one-event", {}),
    ),
]

_TUPLE_POSITIONS.update({tuple_id: i for i, (tuple_id, _, _) in enumerate(CATALOG)})
