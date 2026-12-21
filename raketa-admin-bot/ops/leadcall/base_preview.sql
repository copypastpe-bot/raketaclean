-- Отбор для автообзвона, шаг 2 из 3: подсчёт по базе бота, ничего не пишет (только временные таблицы).
-- Перед запуском заменить имя файла candidates-2024.tsv на нужный год.
-- Запуск: ssh timeweb 'psql -d clients_db -X -q' < raketa-admin-bot/ops/leadcall/base_preview.sql
\set ON_ERROR_STOP 1
\pset pager off
CREATE TEMP TABLE cand (phone10 text, contact_id bigint, closed date, price numeric);
\copy cand FROM '/home/admin/leadcall-clients/candidates-2024.tsv'
CREATE FUNCTION pg_temp.p10(x text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN d ~ '^[78][0-9]{10}$' THEN right(d, 10) WHEN d ~ '^9[0-9]{9}$' THEN d END
  FROM (SELECT regexp_replace(coalesce(x, ''), '[^0-9]', '', 'g') AS d) p $$;
CREATE TEMP TABLE blk AS
  SELECT phone10, 'звонили' AS why FROM adminbot.leadcall_calls WHERE status IN ('planned','dialing','waiting_history','done','failed')
  UNION ALL SELECT pg_temp.p10(x), 'стоп лида' FROM public.leads l, LATERAL (VALUES (l.phone), (l.name)) v(x) WHERE coalesce(l.promo_stop, false)
  UNION ALL SELECT pg_temp.p10(c.phone), 'отказ от промо' FROM public.clients c WHERE coalesce(c.promo_opt_out, false)
  UNION ALL SELECT pg_temp.p10(s.phone), 'сотрудник' FROM public.staff s
  UNION ALL SELECT pg_temp.p10(x), 'заказ в боте 2026' FROM public.orders o, LATERAL (VALUES (o.phone), (o.phone_digits)) v(x) WHERE o.created_at >= '2026-01-01'
  UNION ALL SELECT pg_temp.p10(c.phone), 'уборка в боте 2026' FROM public.cleaning_orders co JOIN public.clients c ON c.id = co.client_id
            WHERE co.deleted_at IS NULL AND co.happened_at >= '2026-01-01';
\echo === в файле | не мобильные | дубли номера
SELECT count(*), count(*) FILTER (WHERE phone10 !~ '^9[0-9]{9}$'), count(*) - count(DISTINCT phone10) FROM cand;
\echo === отсеяно по причинам (номер может попасть в несколько)
SELECT b.why, count(DISTINCT c.phone10) FROM cand c JOIN blk b ON b.phone10 = c.phone10 WHERE c.phone10 ~ '^9[0-9]{9}$' GROUP BY b.why ORDER BY 2 DESC;
CREATE TEMP TABLE fin AS SELECT DISTINCT ON (phone10) c.* FROM cand c
  WHERE phone10 ~ '^9[0-9]{9}$' AND NOT EXISTS (SELECT 1 FROM blk b WHERE b.phone10 = c.phone10)
  ORDER BY phone10, price DESC;
\echo === итог: всего | от 5000 | до 5000 | есть карточка в боте
SELECT count(*), count(*) FILTER (WHERE price >= 5000), count(*) FILTER (WHERE price < 5000),
       count(*) FILTER (WHERE EXISTS (SELECT 1 FROM public.clients k WHERE pg_temp.p10(k.phone) = fin.phone10)) FROM fin;
\echo === чеки: мин | медиана | средний | макс
SELECT min(price), percentile_cont(0.5) WITHIN GROUP (ORDER BY price), round(avg(price)), max(price) FROM fin;
\echo === в очереди №4 сейчас
SELECT count(*) FROM adminbot.leadcall_calls WHERE day_id = 9 AND status = 'planned';
