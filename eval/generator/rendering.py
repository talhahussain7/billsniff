"""PDF rendering for synthetic Invoices — the presentation layer only."""

from __future__ import annotations

from pathlib import Path

from weasyprint import HTML  # type: ignore[import-untyped]

BASE_CSS = """
  body { font-family: Helvetica, Arial, sans-serif; font-size: 11pt; color: #1a1a1a; }
  h1 { font-size: 16pt; margin-bottom: 0; }
  .meta { color: #555; margin-bottom: 24px; }
  table { width: 100%; border-collapse: collapse; margin-top: 16px; }
  th, td { padding: 6px 8px; text-align: right; border-bottom: 1px solid #ddd; }
  th:first-child, td:first-child { text-align: left; }
  th { border-bottom: 2px solid #333; }
  .totals { margin-top: 16px; width: 40%; margin-left: auto; }
  .totals td { border-bottom: none; }
  .totals tr.grand td { font-weight: bold; border-top: 2px solid #333; }
"""


def _vat_rows(invoice: dict, label: str = "VAT") -> str:
    return "".join(
        f"<tr><td>{label} {v['vat_percentage']}% of {v['base']}</td><td>{v['vat_amount']}</td></tr>"
        for v in invoice["stated_vat_breakdown"]
    )


def _wrap(body: str, css: str = BASE_CSS, page: str = "") -> bytes:
    html = f"""<html><head><meta charset="utf-8"><style>{page}{css}</style></head>
    <body>{body}</body></html>"""
    pdf: bytes = HTML(string=html).write_pdf()
    return pdf


def layout_standard(invoice: dict) -> bytes:
    """Plain portrait table in the vocabulary the fixture Invoices use."""
    rows = "".join(
        f"<tr><td>{ln['description']}</td><td>{ln['quantity']}</td>"
        f"<td>{ln['unit']}</td><td>{ln['unit_price']}</td>"
        f"<td>{ln['vat_percentage']}%</td><td>{ln['net_amount']}</td></tr>"
        for ln in invoice["lines"]
    )
    body = f"""
      <h1>{invoice["supplier_name"]}</h1>
      <div class="meta">
        Invoice {invoice["invoice_number"]} &middot; {invoice["invoice_date"]}
        &middot; Offer ref {invoice["offer_reference"]} &middot; {invoice["currency"]}
      </div>
      <div class="meta">Participants: {invoice["stated_participants"]}</div>
      <table>
        <thead><tr><th>Description</th><th>Qty</th><th>Unit</th><th>Unit price</th><th>VAT</th><th>Net</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
      <table class="totals">
        <tr><td>Subtotal (net)</td><td>{invoice["stated_subtotal_net"]}</td></tr>
        {_vat_rows(invoice)}
        <tr class="grand"><td>Total</td><td>{invoice["stated_total"]}</td></tr>
      </table>
    """
    return _wrap(body)


def layout_reordered(invoice: dict) -> bytes:
    """Columns reversed and relabelled."""
    rows = "".join(
        f"<tr><td>{ln['net_amount']}</td><td>{ln['vat_percentage']}%</td>"
        f"<td>{ln['unit_price']}</td><td>{ln['unit']}</td>"
        f"<td>{ln['quantity']}</td><td>{ln['description']}</td></tr>"
        for ln in invoice["lines"]
    )
    body = f"""
      <h1>{invoice["supplier_name"]} — Invoice</h1>
      <div class="meta">
        No. {invoice["invoice_number"]} &middot; {invoice["invoice_date"]}
        &middot; Ref {invoice["offer_reference"]} &middot; {invoice["currency"]} &middot; Participants: {invoice["stated_participants"]}
      </div>
      <table>
        <thead><tr><th>Amount</th><th>Tax</th><th>Rate</th><th>UoM</th><th>Qty</th><th>Item</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
      <table class="totals">
        <tr><td>Net total</td><td>{invoice["stated_subtotal_net"]}</td></tr>
        {_vat_rows(invoice, label="Tax")}
        <tr class="grand"><td>Amount due</td><td>{invoice["stated_total"]}</td></tr>
      </table>
    """
    return _wrap(body)


def layout_merged_unit(invoice: dict) -> bytes:
    """Quantity and unit merged into one cell ("15 pcs")."""
    rows = "".join(
        f"<tr><td>{ln['description']}</td><td>{ln['quantity']} {ln['unit']}</td>"
        f"<td>{ln['unit_price']}</td><td>{ln['vat_percentage']}%</td><td>{ln['net_amount']}</td></tr>"
        for ln in invoice["lines"]
    )
    body = f"""
      <h1>{invoice["supplier_name"]}</h1>
      <div class="meta">
        {invoice["invoice_number"]} &middot; {invoice["invoice_date"]} &middot; {invoice["offer_reference"]} &middot; {invoice["currency"]}
      </div>
      <div class="meta">Participants: {invoice["stated_participants"]}</div>
      <table>
        <thead><tr><th>Item</th><th>Quantity</th><th>Price/unit</th><th>VAT%</th><th>Line total</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
      <table class="totals">
        <tr><td>Total excl. VAT</td><td>{invoice["stated_subtotal_net"]}</td></tr>
        {_vat_rows(invoice, label="VAT")}
        <tr class="grand"><td>Total incl. VAT</td><td>{invoice["stated_total"]}</td></tr>
      </table>
    """
    return _wrap(body)


LANDSCAPE_CSS = (
    "@page { size: A4 landscape; margin: 20mm; }\n"
    + BASE_CSS
    + """
  .boxes { display: flex; gap: 40px; margin-bottom: 20px; }
  .box { border: 1px solid #ccc; padding: 10px 14px; }
  .box h3 { margin: 0 0 6px; font-size: 10pt; color: #888; text-transform: uppercase; }
"""
)


def layout_landscape(invoice: dict) -> bytes:
    """Landscape, boxed header fields — a common supplier format."""
    rows = "".join(
        f"<tr><td>{ln['description']}</td><td>{ln['quantity']}</td>"
        f"<td>{ln['unit']}</td><td>{ln['unit_price']}</td>"
        f"<td>{ln['vat_percentage']}%</td><td>{ln['net_amount']}</td></tr>"
        for ln in invoice["lines"]
    )
    body = f"""
      <h1>{invoice["supplier_name"]}</h1>
      <div class="boxes">
        <div class="box"><h3>Invoice</h3>{invoice["invoice_number"]}<br>{invoice["invoice_date"]}</div>
        <div class="box"><h3>Offer reference</h3>{invoice["offer_reference"]}</div>
        <div class="box"><h3>Event</h3>Participants: {invoice["stated_participants"]}</div>
        <div class="box"><h3>Currency</h3>{invoice["currency"]}</div>
      </div>
      <table>
        <thead><tr><th>Service</th><th>Qty</th><th>UoM</th><th>Unit cost</th><th>VAT %</th><th>Amount excl. VAT</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
      <table class="totals">
        <tr><td>Net</td><td>{invoice["stated_subtotal_net"]}</td></tr>
        {_vat_rows(invoice, label="VAT")}
        <tr class="grand"><td>Grand total</td><td>{invoice["stated_total"]}</td></tr>
      </table>
    """
    return _wrap(body, page=LANDSCAPE_CSS)


def _fancy_css(theme: str, theme_light: str) -> str:
    return (
        BASE_CSS
        + f"""
  body {{ font-family: Georgia, 'Times New Roman', serif; }}
  .letterhead {{ background: linear-gradient(135deg, {theme}, {theme_light}); color: #fff;
    padding: 24px 28px; border-radius: 8px 8px 0 0; }}
  .letterhead h1 {{ color: #fff; font-family: Helvetica, Arial, sans-serif; letter-spacing: 1px; }}
  .letterhead .tag {{ font-size: 9pt; opacity: 0.85; text-transform: uppercase; letter-spacing: 2px; }}
  .meta {{ background: #f4f6f8; padding: 14px 28px; border: 1px solid #dde3e8; border-top: none; }}
  table {{ margin-top: 0; }}
  th {{ background: #eef3f7; color: {theme}; }}
  .totals tr.grand td {{ color: {theme}; }}
  .fineprint {{ margin-top: 40px; font-size: 8pt; color: #999; border-top: 1px dashed #ccc; padding-top: 10px; }}
  .seal {{ float: right; border: 2px solid {theme}; color: {theme}; border-radius: 50%;
    width: 64px; height: 64px; display: flex; align-items: center; justify-content: center;
    font-size: 8pt; text-align: center; font-family: Helvetica, Arial, sans-serif; font-weight: bold; }}
"""
    )


FANCY_TAGLINES = [
    "Premium hospitality &amp; events",
    "Exceptional service, every occasion",
    "Bespoke event partners since 1998",
    "Luxury logistics for discerning clients",
]


def layout_fancy(invoice: dict) -> bytes:
    """Decorative letterhead with distractor fine print."""
    theme = invoice.get("theme", "#1b3a5c")
    theme_light = invoice.get("theme_light", "#2f6690")
    tagline = invoice.get("tagline", FANCY_TAGLINES[0])
    rows = "".join(
        f"<tr><td>{ln['description']}</td><td>{ln['quantity']}</td>"
        f"<td>{ln['unit']}</td><td>{ln['unit_price']}</td>"
        f"<td>{ln['vat_percentage']}%</td><td>{ln['net_amount']}</td></tr>"
        for ln in invoice["lines"]
    )
    initials = "".join(w[0] for w in invoice["supplier_name"].split()[:2]).upper()
    body = f"""
      <div class="letterhead">
        <div class="seal" style="background:#fff;">{initials}</div>
        <div class="tag">{tagline}</div>
        <h1>{invoice["supplier_name"]}</h1>
      </div>
      <div class="meta">
        Invoice {invoice["invoice_number"]} &middot; {invoice["invoice_date"]}
        &middot; Offer ref {invoice["offer_reference"]} &middot; {invoice["currency"]}
        &middot; Participants: {invoice["stated_participants"]}
      </div>
      <table>
        <thead><tr><th>Service description</th><th>Qty</th><th>Unit</th><th>Price</th><th>Tax %</th><th>Total</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
      <table class="totals">
        <tr><td>Net amount</td><td>{invoice["stated_subtotal_net"]}</td></tr>
        {_vat_rows(invoice, label="Tax")}
        <tr class="grand"><td>Total due</td><td>{invoice["stated_total"]}</td></tr>
      </table>
      <div class="fineprint">
        Thank you for choosing {invoice["supplier_name"]}. Payment due within 30 days of invoice date.
        Late payments accrue interest at the statutory rate. This document and its contents are
        confidential and intended solely for the addressee. All prices quoted are in
        {invoice["currency"]} and exclude items not listed above. E&amp;OE.
      </div>
    """
    return _wrap(body, css=_fancy_css(theme, theme_light))


FR_HEADERS = ("Description", "Qté", "Unité", "Prix unitaire", "TVA", "Net")


def layout_french(invoice: dict) -> bytes:
    """Non-English column headers and labels — same three oracle facts."""
    rows = "".join(
        f"<tr><td>{ln['description']}</td><td>{ln['quantity']}</td>"
        f"<td>{ln['unit']}</td><td>{ln['unit_price']}</td>"
        f"<td>{ln['vat_percentage']}%</td><td>{ln['net_amount']}</td></tr>"
        for ln in invoice["lines"]
    )
    head = "".join(f"<th>{h}</th>" for h in FR_HEADERS)
    body = f"""
      <h1>{invoice["supplier_name"]}</h1>
      <div class="meta">
        Facture {invoice["invoice_number"]} &middot; {invoice["invoice_date"]}
        &middot; Réf. offre {invoice["offer_reference"]} &middot; {invoice["currency"]}
      </div>
      <div class="meta">Participants : {invoice["stated_participants"]}</div>
      <table>
        <thead><tr>{head}</tr></thead>
        <tbody>{rows}</tbody>
      </table>
      <table class="totals">
        <tr><td>Sous-total (HT)</td><td>{invoice["stated_subtotal_net"]}</td></tr>
        {_vat_rows(invoice, label="TVA")}
        <tr class="grand"><td>Total TTC</td><td>{invoice["stated_total"]}</td></tr>
      </table>
    """
    return _wrap(body)


LAYOUTS = {
    "standard": layout_standard,
    "reordered": layout_reordered,
    "merged_unit": layout_merged_unit,
    "landscape": layout_landscape,
    "fancy": layout_fancy,
    "french": layout_french,
}


def render_invoice_pdf(invoice: dict, out_path: Path) -> None:
    """Render `invoice` with its declared layout and write the PDF to `out_path`."""
    layout = LAYOUTS[invoice.get("layout", "standard")]
    out_path.write_bytes(layout(invoice))


def build_budget(offer_id: str, currency: str, persons: int, lines: list[dict]) -> dict:
    """Assemble a Budget dict in the schema `ingest.budget.parse_budget` reads."""
    return {
        "schema_version": "2",
        "offer_id": offer_id,
        "currency": currency,
        "number_of_persons": persons,
        "lines": lines,
    }


def bl(line_id: str, name: str, qty: str, price: str, vat: str, supplier: str) -> dict:
    """One Budget Line dict; incl-VAT price derived from the excl-VAT price."""
    return {
        "consumer_line_id": line_id,
        "name": name,
        "offer_quantity": qty,
        "in_price_excl_vat": price,
        "in_price_incl_vat": str(round(float(price) * (1 + float(vat) / 100), 2)),
        "vat_percentage": vat,
        "supplier_name": supplier,
    }
