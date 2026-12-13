from modul import rabatt


def test_grenze():
    assert rabatt(100)
    assert not rabatt(99)
