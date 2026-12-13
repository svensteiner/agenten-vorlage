from modul import rabatt


def test_grenze():
    assert rabatt(100)
    assert not rabatt(99)


def test_weitere_werte():
    assert rabatt(101) is True
    assert rabatt(1000) is True
    assert rabatt(99.99) is False
    assert rabatt(0) is False
