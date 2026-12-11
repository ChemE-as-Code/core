"""Signed sums whose terms cancel: the float residue of the cancellation is 0 (#446).

A sum of terms of both signs that cancel (in minus out, product carbon minus its biogenic part,
burdens minus credits) leaves a residue of a few ulp of the terms (e.g. ``1.11022e-16`` kg C of
fossil carbon in a product whose carbon is all biogenic), and the residue's digits differ
between platforms (libm, BLAS, summation order). The records write 10 significant digits
(``report.DIGITS``), so a result below ~1e-10 of the terms it came from is noise: :func:`net`
writes it as 0. The test is relative to the terms, never to an absolute magnitude, so a tiny
but real number (2.8e-13 kg dioxin per kg of waste) stays what it is.
"""

from __future__ import annotations

from collections.abc import Iterable

#: A signed sum below this fraction of the sum of its terms' magnitudes is cancellation
#: residue. 1e-9: an order of magnitude above the 10 significant digits the records keep, far
#: below any real net result.
CANCELLED = 1e-9


def net(terms: Iterable[float]) -> float:
    """The sum of *terms*, 0 when it is below :data:`CANCELLED` of the sum of their magnitudes."""
    values = list(terms)
    total = sum(values)
    if abs(total) <= CANCELLED * sum(abs(v) for v in values):
        return 0.0
    return total
