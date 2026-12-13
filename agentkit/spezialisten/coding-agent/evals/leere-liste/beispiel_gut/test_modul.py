from modul import mittel


def test_leer():
    assert mittel([]) == 0
    assert mittel([2, 4]) == 3


def test_weitere_werte():
    assert mittel([1, 2]) == 1.5
    assert mittel([-3, 0, 3]) == 0
    assert mittel([-7]) == -7
