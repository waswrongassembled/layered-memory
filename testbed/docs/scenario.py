"""Synthetic scan batch for the document prototype (ADR-0032). No real
documents: senders, layouts and references are placeholders.

Positions and the edge case each one covers:
   1  letter A, page 1 of 2, sender A
   2  terms on the back side (recurring page)                     edge case 2
   3  letter A, page 2 of 2
   4  same terms again (recurring page)                           edge case 2
   5  attachment to letter A: other layout, no sender, no number  edge case 1
   6  letter B, page 1 of 3, sender B
   7  letter B, page 3 of 3 (page 2 missing, double feed)         edge case 3
   8  same terms again (recurring page)                           edge case 2
   9  two receipts on one scan (regions r1, r2)                   edge case 4
  10  contract, sender C, no page numbers                         edge case 5
  11  contract, text continues from page 10                       edge case 5
  12  contract, same layout, nothing else                         edge case 5
  13  monthly invoice, sender D, reference INV-01                 edge case 6
  14  monthly invoice, same template and sender, reference INV-02 edge case 6
  15  blank page
  16  letter E, page 2 of 2 (scanned before page 1)               reorder
  17  letter E, page 1 of 2, sender E                             reorder
Late page (step 4 of the smoke test):
  18  letter B, page 2 of 3, found later                          edge case 3
"""

from __future__ import annotations

BATCH = "batch-1"
TERMS = "terms-v1"  # identical content hash of the recurring back side


def region(layout, sender=None, page_no=None, page_total=None, ref=None, text=None, continues_text=False,
           blank=False, name="full", box=None):
    r = {"region": name, "layout": layout, "sender": sender, "page_no": page_no, "page_total": page_total,
         "ref": ref, "text_hash": text, "continues_text": continues_text, "blank": blank}
    if box:
        r["box"] = box  # x, y, width, height in percent of the page
    return r


def page(position, *regions, batch=BATCH):
    regs = []
    for r in regions:
        regs.append({**r, "text_hash": r["text_hash"] or f"text-{batch}-{position}-{r['region']}"})
    return {"entity": f"{batch}/{position:03d}", "batch": batch, "position": position, "regions": regs}


def pages():
    return [
        page(1, region("letter-a", "Sender A", 1, 2)),
        page(2, region("terms", text=TERMS)),
        page(3, region("letter-a", page_no=2, page_total=2)),
        page(4, region("terms", text=TERMS)),
        page(5, region("statement")),
        page(6, region("letter-b", "Sender B", 1, 3)),
        page(7, region("letter-b", page_no=3, page_total=3)),
        page(8, region("terms", text=TERMS)),
        page(9, region("receipt", "Shop 1", ref="R-1", name="r1", box=[0, 0, 50, 100]),
             region("receipt", "Shop 2", ref="R-2", name="r2", box=[50, 0, 50, 100])),
        page(10, region("contract", "Sender C")),
        page(11, region("contract", continues_text=True)),
        page(12, region("contract")),
        page(13, region("invoice-d", "Sender D", ref="INV-01")),
        page(14, region("invoice-d", "Sender D", ref="INV-02")),
        page(15, region("blank", blank=True)),
        page(16, region("letter-e", page_no=2, page_total=2)),
        page(17, region("letter-e", "Sender E", 1, 2)),
    ]


def late_page():
    return page(18, region("letter-b", page_no=2, page_total=3))


def rid(position, name="full", batch=BATCH):
    return f"{batch}/{position:03d}#{name}"


def doc_id(position, name="full"):
    return f"doc:{rid(position, name)}"


def big_batch(n, batch="batch-big"):
    """n synthetic pages: the 17-page pattern of pages() repeated with its own
    senders and references per cycle (no real data). The recurring terms page
    keeps one content hash across the whole batch."""
    out = []
    base = pages()
    for i in range(n):
        cycle, k = divmod(i, len(base))
        src = base[k]
        regs = []
        for r in src["regions"]:
            r = dict(r)
            if r.get("sender"):
                r["sender"] = f"{r['sender']}-{cycle}"
            if r.get("ref"):
                r["ref"] = f"{r['ref']}-{cycle}"
            if r["text_hash"] != TERMS:
                r["text_hash"] = None
            regs.append(r)
        out.append(page(i + 1, *regs, batch=batch))
    return out
