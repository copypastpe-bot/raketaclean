from adminbot.phone import normalize_phone, last10, mask_in_text

CASES = [
    ("89990000007", "9990000007"),
    ("+7 999 000‑00‑01", "9990000001"),          # юникод-дефисы
    ("Ирина\xa089990000002", "9990000002"),                  # nbsp перед номером
    ("Диван 3300₽\nСушка 40\n89990000003 Фания", "9990000003"),  # цены перед номером
    ("9990000004", "9990000004"),                            # 10 цифр с 9
    ("Матрас 160/1 2000₽ + 700₽", None),                     # телефона нет
    ("", None),
]


def test_last10():
    for raw, expected in CASES:
        assert last10(raw) == expected, raw


def test_normalize_plus7():
    assert normalize_phone("89990000007") == "+79990000007"
    assert normalize_phone("нет номера") is None              # НЕ возвращаем мусор (отличие от bot.py)


def test_mask_in_text():
    assert mask_in_text("Key (phone10)=(9991234567) already exists.") == \
        "Key (phone10)=(…4567) already exists."
    assert mask_in_text("звонок на +79991234567 и 79991234568") == "звонок на …4567 и …4568"
    assert mask_in_text("заказ 1407397, сумма 3300") == "заказ 1407397, сумма 3300"


def test_mask_in_text_separators():
    for raw in ("+7 999 000-00-07", "8(999)000-00-07", "+7 (999) 000 00 07",
                "79990000007", "9990000007"):
        out = mask_in_text(f"клиент {raw} не ответил")
        assert out == "клиент …0007 не ответил", (raw, out)


def test_mask_in_text_leaves_non_phones():
    for s in ("2026-12-12 15:00:00", "1407397", "line 115", "id 31751909"):
        assert mask_in_text(s) == s, s
