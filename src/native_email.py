"""Size budgets for the native email body, whose tables are never shortened to fit."""
import lxml.html
if __package__:
    from . import email_layout
else:
    import email_layout

# Gmail may shorten its inline view at these conservative margins. They are
# display hints only; an HTML backup is attached only when explicitly enabled.
CLIPPING_HTML_BYTES = 75000
CLIPPING_CANONICAL_BYTES = 90000
# Bound resource usage separately from a mail client's display threshold.
# Every US and Korean ETF needs about five megabytes; allow the lists to keep growing.
MAX_HTML_BYTES = 8000000
MAX_CANONICAL_BYTES = 10000000
MAX_STYLE_CHARACTERS = 8192

def _canonical_bytes(doc):
    """The size after a mail client has parsed the body and restored omitted end tags."""
    return len(lxml.html.tostring(doc, encoding="unicode").encode("utf-8"))

def clipping_risk(html):
    """Whether a mail client may clip the complete inline report's initial view."""
    return (len(html.encode("utf-8")) > CLIPPING_HTML_BYTES
            or _canonical_bytes(email_layout.parse_report(html)) > CLIPPING_CANONICAL_BYTES)

def validate_delivery_size(html):
    doc = email_layout.parse_report(html)
    size, canonical = len(html.encode("utf-8")), _canonical_bytes(doc)
    if size > MAX_HTML_BYTES or canonical > MAX_CANONICAL_BYTES:
        raise RuntimeError(f"Native body {size:,}/{canonical:,} bytes exceeds the delivery safety budget; never remove candidates")
    if sum(len(style.text_content()) for style in doc.iter("style")) >= MAX_STYLE_CHARACTERS:
        raise RuntimeError("Native CSS exceeds Gmail's style budget; never remove candidates")
    return size, canonical
