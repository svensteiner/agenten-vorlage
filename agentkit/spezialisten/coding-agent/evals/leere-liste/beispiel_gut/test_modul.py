from modul import mittel


def test_leer():
    assert mittel([]) == 0
    assert mittel([2, 4]) == 3
