-- Автообзвон: таблица «кому звоним» — кампании с предложением, очередь без сгорания,
-- дни «не звоним», пауза всего робота.
-- Применяется обёрткой обновления сама (шаг «4. Миграции» в deploy/update.sh), а она
-- гоняет ВСЕ миграции на каждом выкате — поэтому каждый шаг здесь безопасен для
-- повторного запуска.
--
-- Зачем. Заказ дня (`leadcall_days`) становится порцией номеров внутри кампании
-- (`leadcall_campaigns`). Кампания несёт предложение: запись, число бонусов, срок
-- бонусов, «звоним до». Админ-бот берёт из неё запись, число метки, название сделки
-- и текст примечания; рабочий бот — бонусы и срок (ему право на чтение). Строки
-- звонков (`leadcall_calls`) — те же, плюс статусы `skipped` (пропуск проверкой перед
-- звонком, причина в `skip_reason`: staff, opt_out, stop, ordered), `removed` (кампания
-- снята), `expired` (прошла дата «звоним до»). Уже звонённые номера и дубли порции строк
-- не получают — их число только в `leadcall_days.skipped_count`.
-- Пробная кампания (`probe`) звонит только на номер владельца и в запрет повторного
-- звонка не входит. Агент на сервере ведёт всё командами ниже.
--
-- Команды агента (psql под `admin`, по слову владельца):
--
--   Новая кампания (пробная — то же с `probe = true`):
--     INSERT INTO adminbot.leadcall_campaigns
--         (name, audio, bonus, bonus_expires_at, call_until)
--     VALUES ('Автообзвон — 3 — клиенты', 'raketa-1000_v3.wav', 1000,
--             '2027-01-15 23:59:59+03', '2026-12-31')
--     RETURNING id;
--     name — название сделки в amoCRM; audio — имя файла в /opt/raketa-admin-bot/audio/.
--
--   Порция номеров в кампанию (kind: fresh — свежие лиды, old — старые, phones — ровно
--   список из 10 цифр; count — сколько номеров, для phones — длина списка):
--     INSERT INTO adminbot.leadcall_days (campaign_id, kind, count)
--     VALUES (<id кампании>, 'fresh', 100);
--     INSERT INTO adminbot.leadcall_days (campaign_id, kind, count, phones)
--     VALUES (<id кампании>, 'phones', 2, ARRAY['9990000001', '9990000002']);
--
--   Снять кампанию:
--     UPDATE adminbot.leadcall_campaigns SET status = 'stopped', stopped_at = now()
--     WHERE id = <id кампании> AND status = 'active';
--
--   Снять паузу робота:
--     UPDATE adminbot.leadcall_pauses SET resumed_at = now() WHERE resumed_at IS NULL;
--
--   День «не звоним» — добавить / убрать:
--     INSERT INTO adminbot.leadcall_skip_days (day, note)
--     VALUES ('2027-02-23', 'праздник') ON CONFLICT DO NOTHING;
--     DELETE FROM adminbot.leadcall_skip_days WHERE day = '2027-02-23';
--
--   Посмотреть таблицу обзвона:
--     SELECT * FROM adminbot.leadcall_table WHERE campaign = '<название>' ORDER BY call_id;
--
-- ТЗ docs/plans/2026-12-14-таблица-обзвона.md, задача 1; решение владельца Р-29.

-- Кампания — предложение, по которому звоним.
--   status — active | stopped (снята агентом по слову владельца, `stopped_at`).
-- Пределы бонусов и сроков в базе не держатся — их проверяет код перед порцией.
CREATE TABLE IF NOT EXISTS adminbot.leadcall_campaigns (
    id                bigserial PRIMARY KEY,
    created_at        timestamptz NOT NULL DEFAULT now(),
    name              text NOT NULL UNIQUE,
    audio             text NOT NULL,
    bonus             int NOT NULL,
    bonus_expires_at  timestamptz NOT NULL,
    call_until        date NOT NULL,
    probe             boolean NOT NULL DEFAULT false,
    status            text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'stopped')),
    stopped_at        timestamptz
);

-- Дни «не звоним»: в эти даты (МСК) новый звонок не начинается.
-- С самого начала — новогодние праздники, 31.12.2026–08.01.2027 включительно. Засев —
-- только вместе с созданием таблицы: миграция идёт на каждом выкате, и день, убранный
-- агентом по слову владельца, не должен вернуться.
DO $$
BEGIN
    IF to_regclass('adminbot.leadcall_skip_days') IS NULL THEN
        CREATE TABLE adminbot.leadcall_skip_days (
            day   date PRIMARY KEY,
            note  text
        );
        INSERT INTO adminbot.leadcall_skip_days (day, note)
        SELECT d::date, 'новогодние праздники'
        FROM generate_series(date '2026-12-31', date '2027-01-08', interval '1 day') AS d;
    END IF;
END$$;

-- Пауза всего робота (Р-29): ставит робот по стоп-крану, снимает агент по слову
-- владельца. Активная — строка с `resumed_at IS NULL`, такая не больше одной.
CREATE TABLE IF NOT EXISTS adminbot.leadcall_pauses (
    id          bigserial PRIMARY KEY,
    paused_at   timestamptz NOT NULL DEFAULT now(),
    reason      text NOT NULL,
    resumed_at  timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_leadcall_pauses_active
    ON adminbot.leadcall_pauses ((true)) WHERE resumed_at IS NULL;

-- Порция: кампания и сколько номеров пропущено (уже звонили, дубли). Метка у новых
-- порций не нужна — название берётся из кампании.
ALTER TABLE adminbot.leadcall_days
    ADD COLUMN IF NOT EXISTS campaign_id bigint REFERENCES adminbot.leadcall_campaigns (id),
    ADD COLUMN IF NOT EXISTS skipped_count int NOT NULL DEFAULT 0,
    ALTER COLUMN label SET DEFAULT '';

-- Строка звонка: пробная ли и почему не поставлена в очередь.
ALTER TABLE adminbot.leadcall_calls
    ADD COLUMN IF NOT EXISTS probe boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS skip_reason text;

-- Статусы строки: + skipped | removed | expired. Имя проверки — из базы (миграция 023
-- задала её без имени, Postgres назвал `leadcall_calls_status_check`). Меняем, только
-- если новых статусов в ней ещё нет; DROP без IF EXISTS — другое имя на сервере
-- остановит выкат, а не оставит старую проверку молча.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'adminbot.leadcall_calls'::regclass
          AND conname = 'leadcall_calls_status_check'
          AND pg_get_constraintdef(oid) LIKE '%expired%'
    ) THEN
        ALTER TABLE adminbot.leadcall_calls
            DROP CONSTRAINT leadcall_calls_status_check,
            ADD CONSTRAINT leadcall_calls_status_check
                CHECK (status IN ('planned', 'dialing', 'waiting_history', 'done', 'not_reached',
                                  'failed', 'skipped', 'removed', 'expired'));
    END IF;
END$$;

-- Запрет повторного звонка (Р-29): «звонили» — обычные строки в этих статусах.
-- Не держат номер: not_reached (старые), skipped, removed, expired и пробные строки.
DROP INDEX IF EXISTS adminbot.uq_leadcall_calls_phone;
CREATE UNIQUE INDEX IF NOT EXISTS uq_leadcall_calls_phone_called
    ON adminbot.leadcall_calls (phone10)
    WHERE status IN ('planned', 'dialing', 'waiting_history', 'done', 'failed') AND NOT probe;

-- Перенос декабря: заказам без кампании. Предложение — декабрьское: запись
-- raketa-1000_v3.wav, 1000 бонусов до 15.01.2027 23:59 МСК (loyalty/leadcall.py),
-- «звоним до» 31.12.2026 (в записи — «до конца декабря»).
-- Проба владельца 13.12 (Р-27) — заказ №2 на один номер — в отдельную пробную кампанию.
INSERT INTO adminbot.leadcall_campaigns
    (name, audio, bonus, bonus_expires_at, call_until, probe)
SELECT 'Проба владельца 13.12', 'raketa-1000_v3.wav', 1000,
       '2027-01-15 23:59:59+03', '2026-12-31', true
WHERE EXISTS (SELECT 1 FROM adminbot.leadcall_days
              WHERE id = 2 AND kind = 'phones' AND count = 1 AND campaign_id IS NULL)
ON CONFLICT (name) DO NOTHING;

-- Остальным — кампания на каждую разную метку.
INSERT INTO adminbot.leadcall_campaigns
    (name, audio, bonus, bonus_expires_at, call_until)
SELECT DISTINCT label, 'raketa-1000_v3.wav', 1000, '2027-01-15 23:59:59+03'::timestamptz,
       '2026-12-31'::date
FROM adminbot.leadcall_days
WHERE campaign_id IS NULL AND NOT (id = 2 AND kind = 'phones' AND count = 1)
ON CONFLICT (name) DO NOTHING;

UPDATE adminbot.leadcall_calls
SET probe = true, updated_at = now()
WHERE day_id IN (SELECT id FROM adminbot.leadcall_days
                 WHERE id = 2 AND kind = 'phones' AND count = 1 AND campaign_id IS NULL);

UPDATE adminbot.leadcall_days d
SET campaign_id = c.id
FROM adminbot.leadcall_campaigns c
WHERE d.campaign_id IS NULL AND d.id = 2 AND d.kind = 'phones' AND d.count = 1
  AND c.name = 'Проба владельца 13.12';

UPDATE adminbot.leadcall_days d
SET campaign_id = c.id
FROM adminbot.leadcall_campaigns c
WHERE d.campaign_id IS NULL AND c.name = d.label;

ALTER TABLE adminbot.leadcall_days ALTER COLUMN campaign_id SET NOT NULL;

-- «Таблица обзвона» для агента: строка звонка, её кампания, порция и реакция.
CREATE OR REPLACE VIEW adminbot.leadcall_table AS
SELECT c.id                 AS call_id,
       c.phone10,
       k.id                 AS campaign_id,
       k.name               AS campaign,
       k.audio,
       k.bonus,
       k.bonus_expires_at,
       k.call_until,
       k.probe,
       d.id                 AS day_id,
       d.created_at         AS queued_at,
       c.status,
       c.skip_reason,
       c.started_at,
       c.answered,
       c.digit,
       c.outcome,
       c.deal_id,
       c.metka_status
FROM adminbot.leadcall_calls c
JOIN adminbot.leadcall_days d ON d.id = c.day_id
JOIN adminbot.leadcall_campaigns k ON k.id = d.campaign_id;

-- Права, если роли есть (на тестовой базе их может не быть): рабочему боту — читать
-- кампании (бонусы и срок); роли admin (агент на сервере) — заводить и снимать
-- кампании, вести дни «не звоним», снимать паузу, читать таблицу обзвона. Права admin
-- на `leadcall_days` — из миграции 023, без изменений.
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bot') THEN
    GRANT SELECT ON adminbot.leadcall_campaigns TO bot;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'admin') THEN
    GRANT SELECT, INSERT ON adminbot.leadcall_campaigns TO admin;
    GRANT USAGE ON SEQUENCE adminbot.leadcall_campaigns_id_seq TO admin;
    GRANT UPDATE (status, stopped_at) ON adminbot.leadcall_campaigns TO admin;
    GRANT SELECT, INSERT, DELETE ON adminbot.leadcall_skip_days TO admin;
    GRANT SELECT, UPDATE (resumed_at) ON adminbot.leadcall_pauses TO admin;
    GRANT SELECT ON adminbot.leadcall_table TO admin;
  END IF;
END $$;
