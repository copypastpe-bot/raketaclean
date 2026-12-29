-- Автообзвон: 17 номеров, до которых звонок не дошёл из-за сбоев АТС, — снова в очередь,
-- по слову владельца 29.12 (Р-48). Сбои: 20.12 13:07–13:26 и 29.12 11:17–11:28 — номер
-- …7523 сбрасывал исходящие за 0–1 с; 27.12 17:33 – 28.12 10:15 — АТС не набирала;
-- 29.12 11:29–11:33 — АТС не создала звонок. Телефоны не звонили ни разу.
-- Применяется обёрткой обновления сама (шаг «4. Миграции» в deploy/update.sh), а она
-- гоняет ВСЕ миграции на каждом выкате. Срабатывает один раз: у строки в очереди
-- `started_at` пуст, у позвонённой заново — позже границы ниже.
-- Порции старые, поэтому эти номера пойдут первыми; проверки перед звонком — как у всех.
UPDATE adminbot.leadcall_calls
SET status = 'planned', informer_id = NULL, started_at = NULL, finished_at = NULL,
    answered = NULL, digit = NULL, outcome = NULL, last_error = NULL, updated_at = now()
WHERE (id BETWEEN 594 AND 598 OR id BETWEEN 1383 AND 1385 OR id BETWEEN 1550 AND 1558)
  AND started_at >= '2026-12-20 13:00:00+03' AND started_at < '2026-12-29 11:34:00+03'
  AND (status = 'failed' OR (status = 'done' AND outcome IN ('no_answer', 'unknown')))
  AND answered IS NOT TRUE AND deal_id IS NULL AND deal_status IS NULL AND NOT probe;
