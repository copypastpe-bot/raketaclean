-- Предупреждение клиенту за 5 дней до сгорания бонусов — память рабочего бота
-- и договорённость с админ-ботом об отклике. ТЗ
-- docs/plans/2026-12-11-бонусы-предупреждение.md (задача 2, 2026-12-11; Р-15).
--
-- bonus_burn_warnings — кому и про какую дату сгорания уже написали. Пишет
-- только рабочий бот: ежедневная задача в 15:00 МСК заводит строку вместе
-- с письмом «🔥 Бонусы сгорают» в одной транзакции (ключ client_id + burn_date —
-- про одну дату второго письма нет, даже если бот перезапустили); ответ клиента
-- «1» или «стоп» отмечает строку. Админ-бот эту таблицу не читает.
--
-- client_id     — клиент (clients.id);
-- burn_date     — дата сгорания по Москве;
-- amount        — сколько сгорит в эту дату, как в письме (не больше карточки);
-- balance       — карточка клиента на момент письма («На счёте»);
-- outbox_id     — строка письма в notification_outbox;
-- responded_at / response_kind — когда и что ответил клиент: 'interest' («1»)
--                 или 'stop' (отказ от рассылок); пусто — не отвечал.
--
-- promo_callbacks (0015) — заявки на обратный звонок; теперь и по ответу «1» на
-- предупреждение. Пишет рабочий бот, читает админ-бот (SELECT на таблицы public),
-- по kind называет сделку и пишет примечание:
-- kind          — 'promo' (отклик на промо, как раньше) или 'burn_warning';
-- burn_amount / burn_date — сумма и дата сгорания из предупреждения
--                 (только у 'burn_warning').

CREATE TABLE IF NOT EXISTS bonus_burn_warnings (
    id            bigserial PRIMARY KEY,
    client_id     integer NOT NULL,
    burn_date     date NOT NULL,
    amount        integer NOT NULL,
    balance       integer NOT NULL,
    outbox_id     bigint,
    created_at    timestamptz NOT NULL DEFAULT now(),
    responded_at  timestamptz,
    response_kind text CHECK (response_kind IN ('interest', 'stop')),
    UNIQUE (client_id, burn_date)
);

ALTER TABLE promo_callbacks
    ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'promo'
        CHECK (kind IN ('promo', 'burn_warning'));
ALTER TABLE promo_callbacks
    ADD COLUMN IF NOT EXISTS burn_amount integer;
ALTER TABLE promo_callbacks
    ADD COLUMN IF NOT EXISTS burn_date date;
