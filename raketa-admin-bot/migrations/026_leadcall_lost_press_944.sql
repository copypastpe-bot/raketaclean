-- Автообзвон: потерянная «1» — звонок №944 (23.12.2026 15:52 МСК), по слову владельца 29.12 (Р-47).
-- Применяется обёрткой обновления сама (шаг «4. Миграции» в deploy/update.sh), а она
-- гоняет ВСЕ миграции на каждом выкате — правка срабатывает один раз: после неё итог
-- строки уже не `unknown`. Причина и порядок — как в 025_leadcall_lost_press_687.sql.
UPDATE adminbot.leadcall_calls
SET outcome = 'pressed_1', digit = '1', deal_status = 'queued', updated_at = now()
WHERE id = 944
  AND started_at >= '2026-12-23 15:52:00+03' AND started_at < '2026-12-23 15:53:00+03'
  AND status = 'done' AND outcome = 'unknown' AND answered
  AND deal_status IS NULL AND deal_id IS NULL AND NOT probe;
