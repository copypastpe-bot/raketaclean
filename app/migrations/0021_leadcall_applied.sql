-- Автообзвон лидов с подарком 1000 бонусов: что рабочий бот уже сделал по итогу
-- звонка. ТЗ docs/plans/2026-12-12-автообзвон-лидов.md (задача 4, 2026-12-12;
-- Р-20 (1), (4)).
--
-- Админ-бот звонит лидам и пишет итог в adminbot.leadcall_calls; в схему public
-- ему писать нельзя. Рабочий бот раз в минуту читает итоги «1» и «2» и делает то,
-- что админ-боту нельзя: «1» — карточка клиента и 1000 бонусов, «2» — «стоп» лиду.
-- Строка здесь заводится в той же транзакции, что и само действие: повтор прохода
-- или перезапуск бота ничего не удваивает. Админ-бот читает таблицу для итога дня
-- (сколько бонусов начислено).
--
-- call_id    — id строки adminbot.leadcall_calls;
-- action     — 'bonus' (нажал «1»: карточка и бонусы), 'stop' («2»: стоп лиду
--              из leads), 'skip' («2», а лида в leads нет — только карточка-лид
--              или номер из заказа дня);
-- client_id  — карточка клиента, которой начислены бонусы (только у 'bonus');
-- applied_at — когда сделано;
-- note       — пояснение (у 'skip').

CREATE TABLE IF NOT EXISTS leadcall_applied (
    call_id     bigint PRIMARY KEY,
    action      text NOT NULL CHECK (action IN ('bonus', 'stop', 'skip')),
    client_id   bigint,
    applied_at  timestamptz NOT NULL DEFAULT now(),
    note        text
);

-- Право на чтение админ-боту, если роль есть (на тестовой базе её может не быть).
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'adminbot') THEN
    GRANT SELECT ON leadcall_applied TO adminbot;
  END IF;
END $$;
