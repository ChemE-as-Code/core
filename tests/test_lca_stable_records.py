"""The generated LCA records do not depend on the platform's last float digits (#446), and a
tiny but real number is not written as 0."""

import pytest

from chemeascode.domains.assessment.lca.balance import Closure
from chemeascode.domains.assessment.lca.net import net
from chemeascode.domains.assessment.lca.report import _g, _stable, _stable_tree


def test_last_digit_noise_is_written_the_same():
    # the pairs macOS arm64 and Linux x86_64 wrote for the same plant
    assert _stable(15.163840324603898) == _stable(15.163840324603893) == 15.16384032
    assert _stable(0.8189838373020288) == _stable(0.8189838373021875) == 0.8189838373


def test_tiny_real_numbers_are_kept():
    # PCDD/F from waste incineration: 2.8e-13 kg per kg of waste is an emission, not noise
    assert _stable(2.82753e-13) == 2.82753e-13
    assert _g(2.82753e-13) == "2.82753e-13"
    assert _g(1.5e-9) == "1.5e-09"
    assert _stable_tree({"amount": 3.919830000123e-09}) == {"amount": 3.91983e-09}


def test_negative_zero_is_written_as_zero():
    assert _g(-0.0) == _g(0.0) == "0"
    assert str(_stable(-0.0)) == "0.0"


def test_cancellation_residue_is_zero_where_the_sum_is_taken():
    # 0.1 + 0.2 - 0.3 leaves 5.55e-17: the residue of terms that cancel
    assert 0.1 + 0.2 - 0.3 != 0
    assert net([0.1, 0.2, -0.3]) == 0.0
    # product carbon minus its biogenic part (traced fraction 1 - 1 ulp): fossil carbon 0
    product = 0.6
    assert product - product * (1 - 2**-53) != 0
    assert net([product, -product * (1 - 2**-53)]) == 0.0
    assert _g(net([product, -product * (1 - 2**-53)])) == "0"


def test_a_real_net_is_kept_however_small():
    assert net([2.8e-13]) == 2.8e-13
    assert net([2.8e-13, 1.0e-14]) == pytest.approx(2.9e-13)
    assert net([1.0, -0.999999]) == 1.0 - 0.999999  # 1e-6 relative: a real difference
    assert net([]) == 0.0


def test_balance_residual_snaps_residue_only():
    assert Closure("C", 0.1 + 0.2, 0.3).residual == 0.0
    assert Closure("C", 0.1 + 0.2, 0.3).relative == 0.0
    assert Closure("C", 3e-13, 1e-13).residual == pytest.approx(2e-13)


def test_tree_rounds_floats_only():
    data = {"amount": 0.8189838373021875, "n": 3, "ok": True, "s": "1.0", "xs": [1e-17, 2.5]}
    expected = {"amount": 0.8189838373, "n": 3, "ok": True, "s": "1.0", "xs": [1e-17, 2.5]}
    assert _stable_tree(data) == expected
