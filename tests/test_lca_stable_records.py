"""The generated LCA records do not depend on the platform's last float digits (#446)."""

from chemeascode.domains.assessment.lca.report import _g, _stable, _stable_tree


def test_last_digit_noise_is_written_the_same():
    # the pairs macOS arm64 and Linux x86_64 wrote for the same plant
    assert _stable(15.163840324603898) == _stable(15.163840324603893) == 15.16384032
    assert _stable(0.8189838373020288) == _stable(0.8189838373021875) == 0.8189838373


def test_residue_is_written_as_zero():
    assert _g(1.11022e-16) == _g(0.0) == _g(-1.11022e-16) == "0"
    assert _stable(-2.2e-16) == 0.0
    assert _g(1.5e-9) == "1.5e-09"


def test_tree_rounds_floats_only():
    data = {"amount": 0.8189838373021875, "n": 3, "ok": True, "s": "1.0", "xs": [1e-17, 2.5]}
    expected = {"amount": 0.8189838373, "n": 3, "ok": True, "s": "1.0", "xs": [0.0, 2.5]}
    assert _stable_tree(data) == expected
