# Albion Profit Calculator

Калькулятор выгодных торговых маршрутов между городами и Черным рынком в Albion Online.

---

## Быстрый запуск

На Windows: `start.bat`  
Скрипт поднимет `.venv`, зависимости, проверит PostgreSQL и запустит сервер.

- UI: http://localhost:8000  
- Swagger: http://localhost:8000/docs  

---

## Что умеет

- **Маршруты** — арбитраж из кэша БД (листинг: купил по sell-min → выставил по sell-min в другом городе)
- **Поиск предмета** — живой запрос к Albion Data API + серверный поиск по каталогу
- **Сканирование** — фоновый проход всего каталога (~12k), обычно **3–6 минут**

---

## База данных

Нужен PostgreSQL (локально или `docker compose`).  
`init_db.py` создаёт/апгрейдит БД:

- idempotent `init.sql` (locations, items, market_orders, price_history, scan_jobs, индексы, views)
- SQL из `migrations/*.sql` через `albion.schema_migrations`
- сид каталога из `data/items.json.gz` (`name` / `name_en` / tier / enchant)

```bash
python init_db.py
python init_db.py --force-seed   # принудительно обновить каталог
```

Скопируйте `.env.example` → `.env` и поправьте пароль:

```env
DB_HOST=localhost
DB_PORT=5432
DB_NAME=albion_profit
DB_USER=postgres
DB_PASSWORD=change_me
```

---

## Структура

```
main.py                 # точка входа
albion_profit/
  config.py             # настройки из .env
  db.py                 # пул соединений
  catalog.py            # каталог предметов
  profit.py             # формулы
  albion_client.py      # HTTP к Albion Data
  scan.py               # фоновый быстрый скан
  routes.py             # /api/*
  app.py                # FastAPI + lifespan
```

---

## Тесты

```bash
pytest test_main.py -v
```

Нужна доступная PostgreSQL с теми же `DB_*`.

---

## CI/CD (GitLab)

`.gitlab-ci.yml`: Postgres service → `init_db.py` → pytest + JUnit → smoke import.

### Локальный GitLab в браузере

Папка `gitlab/`:

1. `gitlab\start-gitlab.bat` → http://localhost:8929 (логин `root`)
2. Создать blank-проект
3. `gitlab\register-runner.bat`
4. `gitlab\push-to-local-gitlab.bat`
5. В проекте: **Build → Pipelines**

Подробнее: `gitlab/README.md`

---

## Стек

Python 3.11+, FastAPI, Uvicorn, PostgreSQL, psycopg2, Pytest, GitLab CI
