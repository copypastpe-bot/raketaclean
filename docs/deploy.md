# Деплой рабочего бота

Короткий runbook. Админ-бот едет по-другому — см. `raketa-admin-bot/docs/deploy.md` §9
(два шага: `rsync` плюс `sudo raketa-admin-bot-update`). Пути разные, шаги разные,
перепутать нельзя.

## Что где

- Репозиторий: `copypastpe-bot/raketaclean`, боевая ветка `main`.
- Сервер: `admin@91.200.150.68`, рабочая копия `/opt/telegram-bot`, служба
  `telegram-bot.service` (перезапуск разрешён без пароля).

## Права на схему adminbot (разовая установка)

Рабочий бот (роль `bot`) читает две таблицы связок админ-бота — оттуда он
дозаполняет у себя адрес заказа (задача 4 ТЗ «адреса до конца», ещё не сделана
на момент этой записи). Выполняется один раз от суперпользователя Postgres,
после того как в `raketa-admin-bot` накатана миграция 012 (см.
`raketa-admin-bot/docs/deploy.md` §4.1 — там же и эти же команды):

```sql
GRANT USAGE ON SCHEMA adminbot TO bot;
GRANT SELECT ON adminbot.amo_links, adminbot.cleaning_links TO bot;
```

Чтение только в эту сторону: правило «админ-бот в схему `public` не пишет»
эти команды не затрагивают и не ослабляют.

Проверка:

```bash
psql "$DSN_AS_BOT" -c "SELECT count(*) FROM adminbot.amo_links"
# ожидаемо: работает
psql "$DSN_AS_BOT" -c "UPDATE adminbot.amo_links SET status = 'x' WHERE false"
# ожидаемый ответ: ERROR: permission denied for table amo_links
```

## Обычный выезд

```bash
cd /opt/telegram-bot
git pull --ff-only origin main
git rev-parse --short HEAD          # запомнить: это новый боевой SHA
sudo systemctl restart telegram-bot.service
systemctl is-active telegram-bot.service
journalctl -u telegram-bot.service -n 20 --no-pager
```

В журнале должен быть чистый старт без трассировок. `git rev-parse --short HEAD`
на сервере обязан совпасть с локальным `main`.

## Миграции и их журнал

Если в выезде есть новый файл `app/migrations/NNNN_*.sql`, его накатывают до перезапуска,
от роли `bot`, и **сразу записывают в журнал** `public.schema_migrations` (задача 19
брифа 2026-09-18, журнал ведётся с 30.09). Строка подключения — из `.env`, не печатать:

```bash
cd /opt/telegram-bot
DSN="$(grep '^DB_DSN=' .env | cut -d= -f2-)"
psql "$DSN" -v ON_ERROR_STOP=1 -f app/migrations/NNNN_имя.sql
psql "$DSN" -c "INSERT INTO schema_migrations (name) VALUES ('NNNN_имя.sql') ON CONFLICT (name) DO NOTHING"
```

Миграция, которую бот накатывает сам при запуске (зеркало в `ensure_*`, как `0016` →
`cleaning/schema.py`), тоже записывается — той же второй командой после перезапуска.
Проверка, что журнал полон: последняя строка
`psql -d clients_db -Atc "SELECT max(name) FROM schema_migrations"` совпадает с последним
файлом в `app/migrations/`. Строки 0004–0016 дописаны задним числом 30.09: применение
проверено по базе, дата — по журналу сессий или коммиту файла, время условное.

Если на сервере ещё прописан старый адрес репозитория, перевести его один раз:

```bash
git remote set-url origin https://github.com/copypastpe-bot/raketaclean.git
```

## Выключатели (switches.env)

Динамические флаги в `/opt/telegram-bot/switches.env` (синтаксис: `КЛЮЧ=значение`, без кавычек):

- `AMOCRM_UNSORTED_CARDS`: `1` — карточки «Неразобранного» админам включены, `0` — выключены; рестарт рабочего бота по слову владельца.
- `AMOCRM_UNSORTED_MESSAGES`: `1` — карточки на сообщения тоже идут, `0` (по умолчанию, строки может не быть) — только на звонки: сообщение отмечается пропущенным, открытые дела по сообщениям бот закрывает видом «✅ Ответил». Действует только при `AMOCRM_UNSORTED_CARDS=1`. Решение владельца 2026-11-30: переписку ведёт другая служба.
- `CLIENT_QUIET_HOURS_ENABLED`: `1` (по умолчанию, строки может не быть) — с 20:00 до 10:00 МСК письма клиентам из очереди ждут 10:00, ответы на сообщение клиента идут сразу; `0` — тишина выключена (ТЗ `docs/plans/2026-10-13-quiet-hours.md`).
- `ORDER_CLOSE_REMINDER_ENABLED`: `1` — сторож проведения заказов пишет в рабочие чаты о записях календаря без заказа в боте, `0` (по умолчанию) — молчит (ТЗ `docs/plans/2026-10-13-order-close-reminder.md`).
- `STAFF_CHAT_ID`: id группы «Ракета чат сотрудников» (формат `-100…`) — второй чат сторожа; `0` — только «Заказы подтверждения».
- `CLEANING_OLYA_FOREMAN_ID`: id записи Оли в `cleaning_foremen`, на сервере `2` («Ольга»). Уборка, которую проводит админ с ответом «Оля», пишется на эту запись. Только число, без комментария в строке (systemd его не срезает); пусто или не число — админ не может выбрать «Оля», только «Дима» (ТЗ `docs/plans/2026-10-30-admin-cleaning-order.md`).

Другие выключатели и детали их установки — см. комментарии в самом файле.

## Откат

Вернуться на прежний SHA и перезапустить:

```bash
cd /opt/telegram-bot
git checkout <прежний SHA>
sudo systemctl restart telegram-bot.service
journalctl -u telegram-bot.service -n 20 --no-pager
```

Прежний SHA — тот, что был напечатан перед выкаткой. Ветка `feature/amo-exchange`
держится в репозитории как запасной путь отката.

## Сторож прокси

Телеграм с этого сервера доступен только через прокси Contabo. Сторож проверяет
канал по cron и путь свой не меняет:

```
cd /opt/telegram-bot && .venv/bin/python scripts/telegram_proxy_watchdog.py
```

Он живёт в той же рабочей копии, поэтому отдельной выкатки не требует: приехал код
рабочего бота — приехал и сторож. После деплоя убедиться, что ближайший проход
сторожа отработал.

## Резервные серверы имён

Служба имён (DNS) на сервере — `systemd-resolved`, серверы приходят от провайдера
по DHCP (85.193.93.193 и .194). 15.09.2026 они молчали 44 минуты, и оба бота писали
«нет связи с amoCRM» и «календарь недоступен», хотя сеть работала. Резервные серверы
(Яндекс 77.88.8.8 и Cloudflare 1.1.1.1) добавляются отдельным файлом netplan
`/etc/netplan/60-dns-backup.yaml`: провайдерские остаются, cloud-init этот файл не трогает.

Нужен sudo, поэтому с локальной машины, в своём терминале:

```bash
scp scripts/server_dns_backup.sh admin@91.200.150.68:/tmp/
ssh -t admin@91.200.150.68 'sudo bash /tmp/server_dns_backup.sh'
```

Скрипт применяет настройку через `netplan try`: если связь с сервером оборвётся,
через 120 секунд всё откатится само; если всё хорошо, нажать Enter. Посмотреть
состояние без изменений: `bash /tmp/server_dns_backup.sh --check` (sudo не нужен).
Откат: удалить файл и выполнить `sudo netplan apply`.

## Чего делать нельзя

- Деплоить с грязного дерева: сначала `git status --short` пуст, потом выкатка.
- Деплоить неотправленное: на сервер едет только то, что уже в `origin/main`.
- Деплоить админ-бота этим runbook: у него `rsync` и свой скрипт обновления.
