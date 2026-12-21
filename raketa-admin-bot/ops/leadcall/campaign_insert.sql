-- Отбор для автообзвона, шаг 3 из 3: новая кампания и одна порция номеров (крупные чеки первыми,
-- внутри — свежие заказы). Пишет в схему adminbot — только по слову владельца.
-- Перед запуском заменить: имя файла candidates-2024.tsv, название кампании (= название сделки
-- в amoCRM), запись, бонус, срок бонусов, «звоним до». Порция встаёт в очередь за более старыми.
-- Запуск: ssh timeweb 'psql -d clients_db -X -q' < raketa-admin-bot/ops/leadcall/campaign_insert.sql
\set ON_ERROR_STOP 1
\pset pager off
CREATE TEMP TABLE cand (phone10 text, contact_id bigint, closed date, price numeric);
\copy cand FROM '/home/admin/leadcall-clients/candidates-2024.tsv'
CREATE FUNCTION pg_temp.p10(x text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN d ~ '^[78][0-9]{10}$' THEN right(d, 10) WHEN d ~ '^9[0-9]{9}$' THEN d END
  FROM (SELECT regexp_replace(coalesce(x, ''), '[^0-9]', '', 'g') AS d) p $$;
CREATE TEMP TABLE blk AS
  SELECT phone10 FROM adminbot.leadcall_calls WHERE status IN ('planned','dialing','waiting_history','done','failed')
  UNION ALL SELECT pg_temp.p10(x) FROM public.leads l, LATERAL (VALUES (l.phone), (l.name)) v(x) WHERE coalesce(l.promo_stop, false)
  UNION ALL SELECT pg_temp.p10(c.phone) FROM public.clients c WHERE coalesce(c.promo_opt_out, false)
  UNION ALL SELECT pg_temp.p10(s.phone) FROM public.staff s
  UNION ALL SELECT pg_temp.p10(x) FROM public.orders o, LATERAL (VALUES (o.phone), (o.phone_digits)) v(x) WHERE o.created_at >= '2026-01-01'
  UNION ALL SELECT pg_temp.p10(c.phone) FROM public.cleaning_orders co JOIN public.clients c ON c.id = co.client_id
            WHERE co.deleted_at IS NULL AND co.happened_at >= '2026-01-01';
CREATE TEMP TABLE fin AS SELECT DISTINCT ON (phone10) c.* FROM cand c
  WHERE phone10 ~ '^9[0-9]{9}$' AND NOT EXISTS (SELECT 1 FROM blk b WHERE b.phone10 = c.phone10)
  ORDER BY phone10, price DESC;
CREATE TEMP TABLE pick AS
  SELECT row_number() OVER (ORDER BY (price >= 5000) DESC, closed DESC, phone10) AS ord, phone10, closed, price FROM fin;
\echo === порция: всего | от 5000 | до 5000 | первые все от 5000
SELECT count(*), count(*) FILTER (WHERE price >= 5000), count(*) FILTER (WHERE price < 5000),
       bool_and(price >= 5000) FILTER (WHERE ord <= (SELECT count(*) FROM pick WHERE price >= 5000)) FROM pick;
BEGIN;
WITH c AS (
  INSERT INTO adminbot.leadcall_campaigns (name, audio, bonus, bonus_expires_at, call_until)
  VALUES ('Автообзвон 5 - 2024', 'raketa-1000-rub.wav', 1000, '2027-01-15 23:59:59+03', '2026-12-31')
  RETURNING id)
INSERT INTO adminbot.leadcall_days (campaign_id, kind, count, phones)
SELECT c.id, 'phones', (SELECT count(*) FROM pick), (SELECT array_agg(phone10 ORDER BY ord) FROM pick) FROM c
RETURNING id AS batch_id, campaign_id, count;
COMMIT;
