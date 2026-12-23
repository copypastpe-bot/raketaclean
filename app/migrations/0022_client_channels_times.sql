-- Где клиент писал последним: время по каждому мессенджеру клиента.
-- ТЗ docs/plans/2026-12-23-где-писал-клиент.md (задача 2, 2026-12-23; Р-42).
--
-- last_inbound_at — когда клиент в последний раз написал из этого мессенджера;
-- closed_at       — когда мессенджер закрылся: 'dead' («не подключён») или
--                   'unavailable' из-за зависания письма. Не очищается никогда:
--                   сообщение старше этого времени мессенджер не возвращает.
--
-- Таблицу заводит бот при старте (ensure_client_channels_schema), колонки там же.

ALTER TABLE client_channels ADD COLUMN IF NOT EXISTS last_inbound_at timestamptz;
ALTER TABLE client_channels ADD COLUMN IF NOT EXISTS closed_at timestamptz;

-- Закрытые сейчас: время закрытия — из прежних отметок. «Слишком много попыток»
-- (образцы — как в _fetch_client_channel_rows) закрытием не считается. Первая буква
-- «слишком» опущена: LOWER меняет русские буквы не при всякой локали базы.
UPDATE client_channels
SET closed_at = GREATEST(dead_set_at, unavailable_set_at)
WHERE status IN ('dead', 'unavailable')
  AND closed_at IS NULL
  AND LOWER(COALESCE(last_error_code, '')) NOT LIKE ALL (ARRAY[
      '%лишком много попыток%', '%too many requests%', '%rate_limit%'
  ]);
