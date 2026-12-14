-- Автообзвон лидов с подарком 1000 бонусов: заказы дня, строки звонков, итоги дня.
-- Применяется обёрткой обновления сама (шаг «4. Миграции» в deploy/update.sh);
-- повторный запуск безопасен.
--
-- Зачем. Обзвон на день запускает агент на сервере по слову владельца: вставляет
-- строку в `leadcall_days` (сколько и каких лидов, метка кампании). Админ-бот
-- разбирает её в список `leadcall_calls`, звонит по одному номеру, пишет итог
-- звонка. Рабочий бот читает итоги и пишет то, что админ-боту нельзя (карточка
-- клиента, бонусы, «стоп» лида), — поэтому ему право на чтение.
--
-- ТЗ docs/plans/2026-12-12-автообзвон-лидов.md, задача 1.

-- Заказ дня.
--   kind    — fresh (свежие, с самых новых) | old (старые, случайно) |
--             phones (ровно номера из `phones`, 10 цифр);
--   count   — сколько номеров (для phones не нужен — берётся весь список);
--   label   — метка кампании, она же название сделки («Автообзвон — 1 — лиды»);
--   status  — new → planned (строки звонков записаны) → stopped (заказ остановлен
--             сбоями АТС, Р-22/Р-24: его planned вернулись в список) | rehearsed
--             (репетиция, строк нет) | failed (разбор не удался, текст в last_error).
CREATE TABLE IF NOT EXISTS adminbot.leadcall_days (
    id             bigserial PRIMARY KEY,
    created_at     timestamptz NOT NULL DEFAULT now(),
    kind           text NOT NULL CHECK (kind IN ('fresh', 'old', 'phones')),
    count          int NOT NULL,
    label          text NOT NULL,
    phones         text[],
    status         text NOT NULL DEFAULT 'new'
                   CHECK (status IN ('new', 'planned', 'rehearsed', 'failed', 'stopped')),
    planned_count  int,
    last_error     text,
    processed_at   timestamptz
);

-- Строка звонка: один номер из заказа дня.
--   source       — leads (таблица лидов) | card (карточка-лид) | both | manual (заказ phones);
--   status       — planned | dialing | waiting_history | done | not_reached | failed;
--   outcome      — pressed_1 | pressed_2 | answered | no_answer | unknown;
--   deal_status  — queued | created | failed (сделка по нажавшему «1»);
--   metka_status — done | no_contact | failed (1000 в «Бонусных баллах» amoCRM).
CREATE TABLE IF NOT EXISTS adminbot.leadcall_calls (
    id               bigserial PRIMARY KEY,
    day_id           bigint NOT NULL REFERENCES adminbot.leadcall_days (id),
    phone10          text NOT NULL,
    source           text,
    lead_id          bigint,
    client_id        bigint,
    lead_name        text,
    status           text NOT NULL DEFAULT 'planned'
                     CHECK (status IN ('planned', 'dialing', 'waiting_history', 'done',
                                       'not_reached', 'failed')),
    informer_id      text,
    started_at       timestamptz,
    finished_at      timestamptz,
    answered         boolean,
    digit            text,
    outcome          text,
    deal_status      text,
    deal_id          bigint,
    deal_created_at  timestamptz,
    metka_status     text,
    last_error       text,
    updated_at       timestamptz NOT NULL DEFAULT now()
);

-- Один звонок на номер за всю кампанию — держит база, а не код. Номер, до
-- которого день не дошёл (not_reached), остаётся доступен будущим заказам.
-- Миграция 024 заменяет этот индекс на `uq_leadcall_calls_phone_called` (свои
-- правила: пробные строки и новые статусы номер не держат). Обёртка обновления
-- гоняет все миграции на каждом выкате, поэтому после 024 старый индекс здесь
-- не строится: дубли, которые разрешает 024, уронили бы его построение и выкат.
DO $$
BEGIN
    IF to_regclass('adminbot.uq_leadcall_calls_phone_called') IS NULL THEN
        CREATE UNIQUE INDEX IF NOT EXISTS uq_leadcall_calls_phone
            ON adminbot.leadcall_calls (phone10) WHERE status <> 'not_reached';
    END IF;
END$$;
CREATE INDEX IF NOT EXISTS idx_leadcall_calls_day
    ON adminbot.leadcall_calls (day_id, status);

-- Итог дня владельцу: отправлен ли за этот день.
CREATE TABLE IF NOT EXISTS adminbot.leadcall_reports (
    day      date PRIMARY KEY,
    sent_at  timestamptz
);

-- Права, если роли есть (на тестовой базе их может не быть): рабочему боту —
-- читать итоги; роли admin — вставлять заказ дня из psql (агент на сервере).
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bot') THEN
    GRANT SELECT ON adminbot.leadcall_calls, adminbot.leadcall_days TO bot;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'admin') THEN
    GRANT SELECT, INSERT ON adminbot.leadcall_days TO admin;
    GRANT USAGE ON SEQUENCE adminbot.leadcall_days_id_seq TO admin;
  END IF;
END $$;
