# Круг FR-12 (Р-32) — отчёт

Коммит: c3a2efe (на базе 23d3b44). Прогон: 77 passed, 29 subtests (до правки: 3 новых теста падали, 74 проходили).

- S1: помощник `names` внутри `_inbound_shape`: символы кроме букв/цифр/_/./- → `?`, 32 знака, до 20 имён + `…+N`; применён к ключам data, user, contact, channel. Тест test_shape_sanitizes_and_limits_names падал до правки.
- M1: test_shape_hides_phone_and_text проверяет `id=число из 4 цифр`, `phone=есть номер (11 цифр)`, нет «4242».
- M2: test_shape_known_channel (mock.patch.dict CHANNEL_UUID_TO_KIND) — проходил и до правки (код уже верен).
- M4: `_persist_user_id`: UPDATE client_channels заменён на INSERT ... ON CONFLICT DO UPDATE (телефон contact.phone, статус empty). Это общий блок для всех каналов с ключом, не только max2. Тест test_persist_user_id_max2_creates_row падал до правки.
- P1: `_inbound_phone_digits`: int→str, bool/не строка → None. Тест test_phone_as_number падал до правки (TypeError).
- Карта bot.py.map.md: номера строк пересчитаны (+8 / +12). Карта dispatcher: строки ниже `_persist_user_id` сдвинуты на +2 (отдельным коммитом).
