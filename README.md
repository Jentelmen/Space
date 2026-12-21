# SpaceMonitor

**SpaceMonitor** — модульное Python-приложение для сбора, хранения, статистического анализа, визуализации и мониторинга космических данных из открытых источников.

---

## Основные возможности

- **Два независимых парсера реальных источников данных**:
  - **NASA Open API**:
    - **NeoWs (Near Earth Object Web Service)** — околоземные астероиды, их размеры, опасность и события сближения с Землёй (с учётом лимита NASA на 7-дневный интервал и автоматическим разбиением диапазонов).
    - **APOD (Astronomy Picture of the Day)** — космические фотографии дня и их описания.
  - **Wikipedia HTML (`Timeline_of_spaceflight`)** — парсинг исторических и современных космических запусков на базе `requests` и `BeautifulSoup4` (с поддержкой `rowspan`/`colspan` и очисткой сносок).
- **Отказоустойчивый HTTP-слой**:
  - Обработка сетевых ошибок, таймаутов, HTTP-ошибок, некорректного JSON и HTML.
  - Повторные запросы с экспоненциальной паузой (`exponential backoff`) и строгим ограничением числа попыток.
  - Файловое JSON-кэширование с TTL (секретные ключи не попадают в кэш и логи).
  - Полная изоляция отказов: сбой одного источника фиксируется в `data_updates` и не прерывает обновление остальных.
- **Реляционная база данных SQLite + SQLAlchemy 2.0 + Alembic**:
  - 6 связанных таблиц: `sources`, `asteroids`, `approaches`, `launches`, `data_updates`, `apod_entries`.
  - Включённый контроль внешних ключей (`PRAGMA foreign_keys=ON`), ограничения уникальности, `CHECK`-ограничения и upsert без дубликатов.
- **Статистическая аналитика (`pandas`) и визуализация (`matplotlib`)**:
  - Анализ запусков по годам, сближений астероидов и минимальной дистанции до Земли.
  - Выявление статистических выбросов методом межквартильного размаха (**IQR**).
  - Расчёт **скользящего среднего** и формирование сводки.
  - Построение трёх графиков в `reports/`: столбчатая диаграмма запусков по годам, график дистанций астероидов до Земли и линейный график скользящего среднего.
- **Полноценный CLI (`argparse`)** — 10 независимых команд (`add-asteroid`, `update`, `asteroids`, `launches`, `analyze`, `report`, `export`, `notify`, `apod`, `schedule`).
- **Дополнительные возможности**:
  - Экспорт данных в **CSV** и **JSON**.
  - Автоматическое периодическое обновление по расписанию (`schedule`).
  - Уведомления о новых и пороговых сближениях астероидов через **Telegram Bot API**.
  - Контейнеризация через `Dockerfile` и `docker-compose.yml`.

---

## Используемые технологии

| Категория | Технологии |
|---|---|
| Язык | Python 3.11+ |
| HTTP и парсинг | `requests`, `beautifulsoup4`, `lxml` |
| БД и миграции | `SQLite`, `SQLAlchemy 2.0`, `Alembic` |
| Аналитика и графики | `pandas`, `matplotlib` |
| CLI и конфигурация | `argparse`, `PyYAML`, `python-dotenv`, `logging` |
| Автоматизация | `schedule`, Telegram Bot API |
| Тестирование | `pytest`, `pytest-cov`, `unittest.mock` |
| Контейнеризация | `Docker`, `Docker Compose` |

---

## Архитектура проекта

```mermaid
flowchart TD
    CLI["CLI (argparse)<br/>app/cli/commands.py"] --> Collector["DataCollectorService<br/>app/services/collector.py"]
    CLI --> Analyzer["SpaceAnalyzer (pandas)<br/>app/analytics/analyzer.py"]
    CLI --> Visualizer["SpaceVisualizer (matplotlib)<br/>app/analytics/visualizer.py"]
    CLI --> Exporter["DataExporterService<br/>app/services/exporter.py"]
    CLI --> Notifier["TelegramNotifier<br/>app/services/notifier.py"]
    CLI --> Scheduler["SpaceMonitorScheduler<br/>app/services/scheduler.py"]

    Scheduler --> Collector
    Scheduler --> Notifier

    Collector --> NasaParser["NasaParser<br/>NeoWs & APOD"]
    Collector --> WikiParser["WikipediaLaunchParser<br/>BeautifulSoup4"]

    NasaParser --> HttpClient["ResilientHttpClient<br/>Retries + Timeouts + FileCache"]
    WikiParser --> HttpClient

    HttpClient --> NASA["NASA API<br/>api.nasa.gov"]
    HttpClient --> Wiki["Wikipedia<br/>Timeline_of_spaceflight"]
    HttpClient --> Cache["data/cache/*.json"]

    Collector --> Repo["SpaceRepository (SQLAlchemy)"]
    Analyzer --> Repo
    Exporter --> Repo
    Notifier --> Repo

    Repo --> DB[("SQLite<br/>data/spacemonitor.db")]
    Alembic["Alembic Migrations"] --> DB

    Visualizer --> Charts["reports/*.png"]
    Exporter --> Exports["reports/*.csv / *.json"]
    Notifier --> Telegram["Telegram Bot API"]
```

### Структура каталогов

```text
SpaceMonitor/
├── app/
│   ├── __init__.py
│   ├── main.py                        # Точка входа (python -m app.main)
│   ├── config.py                      # Загрузка config.yaml и переменных окружения
│   ├── logging_config.py              # Настройка логирования (консоль + файл)
│   ├── parsers/
│   │   ├── __init__.py
│   │   ├── http_client.py             # HTTP-клиент, таймауты, ретраи, FileCache
│   │   ├── nasa_parser.py             # Парсер NASA NeoWs и NASA APOD
│   │   └── wikipedia_parser.py        # Парсер Wikipedia Timeline_of_spaceflight
│   ├── database/
│   │   ├── __init__.py
│   │   ├── connection.py              # Engine, PRAGMA foreign_keys=ON, SessionLocal
│   │   ├── models.py                  # 6 ORM-моделей SQLAlchemy
│   │   ├── repository.py              # Репозиторий CRUD/upsert без дублирования
│   │   └── migrations/                # Миграции Alembic
│   │       ├── env.py
│   │       ├── script.py.mako
│   │       └── versions/
│   │           └── 0001_initial_schema.py
│   ├── analytics/
│   │   ├── __init__.py
│   │   ├── analyzer.py                # Аналитика pandas, IQR, скользящее среднее
│   │   └── visualizer.py              # 3 графика matplotlib в reports/
│   ├── services/
│   │   ├── __init__.py
│   │   ├── collector.py               # Оркестратор сбора данных с изоляцией сбоев
│   │   ├── exporter.py                # Экспорт CSV / JSON
│   │   ├── notifier.py                # Фильтрация порогов и Telegram Bot API
│   │   └── scheduler.py               # Планировщик автоматических обновлений
│   └── cli/
│       ├── __init__.py
│       └── commands.py                # 10 независимых CLI-команд argparse
├── data/                              # База SQLite и файловый кэш
├── reports/                           # Графики PNG и файлы экспорта
├── tests/                             # 28 pytest-тестов (с mock и fixtures)
├── alembic.ini                        # Конфигурация Alembic
├── config.yaml                        # Конфигурация приложения
├── requirements.txt                   # Зависимости Python
├── .env.example                       # Шаблон переменных окружения
├── Dockerfile                         # Docker-образ приложения
├── docker-compose.yml                 # Сервисы CLI и планировщика
├── .gitignore
└── README.md
```

---

## Схема базы данных

```mermaid
erDiagram
    sources ||--o{ asteroids : "provides"
    sources ||--o{ launches : "provides"
    sources ||--o{ data_updates : "logs"
    sources ||--o{ apod_entries : "provides"
    asteroids ||--o{ approaches : "has"

    sources {
        int id PK
        string code UK
        string name
        string base_url
        string source_type
        datetime created_at
    }

    asteroids {
        int id PK
        int source_id FK
        string nasa_id UK
        string name
        float absolute_magnitude_h
        float diameter_min_km
        float diameter_max_km
        bool is_potentially_hazardous
        string nasa_jpl_url
    }

    approaches {
        int id PK
        int asteroid_id FK
        date close_approach_date
        string close_approach_datetime
        float relative_velocity_km_s
        float miss_distance_km
        float miss_distance_lunar
        string orbiting_body
        bool notified
    }

    launches {
        int id PK
        int source_id FK
        string mission_name
        date launch_date
        int launch_year
        string country
        string rocket
        string launch_site
        string outcome
        text notes
    }

    data_updates {
        int id PK
        int source_id FK
        datetime started_at
        datetime finished_at
        string status
        int records_fetched
        int records_saved
        text error_message
    }

    apod_entries {
        int id PK
        int source_id FK
        date apod_date UK
        string title
        text explanation
        string url
        string hdurl
        string media_type
        string copyright
    }
```

---

## Установка

1. Клонируйте или откройте каталог проекта `SpaceMonitor`:
   ```bash
   cd SpaceMonitor
   ```

2. Создайте и активируйте виртуальное окружение:
   - **Windows (PowerShell)**:
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     ```
   - **Linux / macOS**:
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```

3. Установите зависимости:
   ```bash
   pip install -r requirements.txt
   ```

4. Примените миграции базы данных Alembic:
   ```bash
   alembic upgrade head
   ```

---

## Настройка NASA API Key и Telegram

Секретные ключи **не хранятся в исходном коде**. Скопируйте `.env.example` в `.env`:

```bash
cp .env.example .env
```

Заполните переменные в `.env`:

```env
# Получите бесплатный ключ на https://api.nasa.gov/
# Для ознакомительного запуска подходит DEMO_KEY (ограничение: 30 запросов/час, 50/сутки)
NASA_API_KEY=DEMO_KEY

# Опционально: для отправки уведомлений в Telegram (создаётся через @BotFather)
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
```

---

## Примеры запуска CLI-команд

Все команды независимы и вызываются через `python -m app.main <command>`:

```bash
# 1. Обновить данные из всех источников (NASA NeoWs, NASA APOD, Wikipedia)
python -m app.main update --start-date 2025-05-01 --end-date 2025-05-05

# Обновить только выбранные источники без использования кэша
python -m app.main update --sources nasa_neows wikipedia_launches --no-cache

# 2. Добавить астероид и его сближение вручную
python -m app.main add-asteroid \
  --nasa-id 99942 \
  --name "99942 Apophis" \
  --diameter-min 0.31 \
  --diameter-max 0.37 \
  --hazardous \
  --approach-date 2029-04-13 \
  --distance-km 38012 \
  --velocity-km-s 7.42

# 3. Просмотреть астероиды (с фильтром опасных и минимального диаметра)
python -m app.main asteroids --limit 15
python -m app.main asteroids --hazardous --min-diameter 0.2

# 4. Просмотреть космические запуски
python -m app.main launches --limit 20
python -m app.main launches --start-year 1960 --end-year 1975 --country "Soviet Union"

# 5. Запустить статистическую аналитику (и сохранить JSON-сводку)
python -m app.main analyze --window 3 --iqr-multiplier 1.5 --output-json reports/summary.json

# 6. Построить 3 аналитических графика в папку reports/
python -m app.main report --window 3 --output-dir reports

# 7. Экспортировать данные в CSV или JSON
python -m app.main export --entity asteroids --format csv --output reports/asteroids.csv
python -m app.main export --entity launches --format json --start-year 1960 --output reports/launches.json
python -m app.main export --entity all --format json --output reports/

# 8. Проверить пороговые сближения и отправить уведомления
python -m app.main notify --max-distance-km 10000000 --only-hazardous --dry-run
python -m app.main notify --max-distance-km 10000000 --send-telegram

# 9. Просмотреть сохранённые фотографии дня NASA APOD
python -m app.main apod --limit 5

# 10. Запустить планировщик автоматического обновления данных
python -m app.main schedule --interval-minutes 60 --send-telegram

# 11. Запустить отдельный Backend REST API (FastAPI + CORS + логирование ошибок в logs/errors.log)
python -m app.main api --host 127.0.0.1 --port 8000

# 12. Запустить отдельный Frontend-сайт (независимый статический сервер)
python -m app.main frontend --host 127.0.0.1 --port 3000 --api-url http://127.0.0.1:8000 --open-browser
```

Для Windows в корне проекта доступны готовые `.bat`-файлы:
- `run_api.bat` — запуск **только Backend REST API** (`http://127.0.0.1:8000`, Swagger: `/docs`, лог ошибок: `logs/errors.log`).
- `run_frontend.bat` — запуск **только Frontend-сайта** (`http://127.0.0.1:3000`).
- `run_web.bat` — запуск обоих независимых сервисов сразу в двух окнах с открытием сайта в браузере.
- `run.bat` — интерактивное консольное меню со всеми командами.

### Логирование ошибок

Все ошибки записываются в выделенный ротируемый файл `logs/errors.log` (помимо общего `logs/spacemonitor.log`):
- ошибки парсеров и сетевых запросов (NASA API, Wikipedia);
- ошибки валидации (HTTP 422), ошибки HTTP (4xx/5xx) и необработанные исключения Backend API (HTTP 500 со стектрейсом и `error_id`);
- ошибки на стороне браузера (Frontend отправляет их в `POST /api/client-errors`).

Просмотреть последние ошибки можно в `logs/errors.log`, через `GET /api/errors` или во вкладке **«Уведомления и журнал ошибок»** на сайте.

---

## Пример аналитического отчёта и графиков

Команда `python -m app.main analyze` формирует сводку вида:

```text
================ АНАЛИТИЧЕСКАЯ СВОДКА SPACEMONITOR ================

[1] Космические запуски:
  Всего запусков в выборке: 42
  Охвачено лет: 6 (1957 - 2024)
  Среднее число запусков в год: 7.0
  Пиковый год: 2024 (25 запусков)
  Окно скользящего среднего: 3 г.
  Выбросы по годам (IQR): 1 (границы: 0.375 .. 7.375)
  Топ стран/операторов: United States: 30, Soviet Union: 12

[2] Сближения околоземных астероидов:
  Всего сближений: 5
  Уникальных астероидов: 5
  Потенциально опасных сближений: 2
  Минимальное расстояние до Земли: 380,000.00 км
  Среднее / медианное расстояние: 16,156,000.00 / 5,100,000.00 км
  Ближайший объект: Apophis-Test (NASA ID: 1001), дата: 2026-05-01, скорость: 12.5 км/с
  Выбросы по расстоянию (IQR): 1
===================================================================
```

Команда `python -m app.main report` сохраняет 3 отдельных графика в `reports/`:
1. `reports/launches_by_year.png` — столбчатая диаграмма частоты космических запусков по годам.
2. `reports/asteroid_distances.png` — график расстояний сближения астероидов до Земли с выделением PHA и ближайшего объекта.
3. `reports/launches_moving_average.png` — линейный график скользящего среднего количества запусков.

---

## Запуск тестов и проверка покрытия

Все тесты используют `mock` и `pytest fixtures` и не обращаются к внешним API:

```bash
pytest --cov=app --cov-report=term-missing -v
```

Тестовый набор содержит **28 тестов** и обеспечивает покрытие кода **> 85%** (при минимальном требовании 70%).

---

## Docker и Docker Compose

Сборка образа и разовое обновление данных:

```bash
docker compose build
docker compose run --rm spacemonitor update
docker compose run --rm spacemonitor analyze
docker compose run --rm spacemonitor report
```

Запуск автоматического планировщика обновлений в фоне:

```bash
docker compose --profile scheduler up -d spacemonitor-scheduler
```

Запуск тестов внутри Docker-контейнера:

```bash
docker compose run --rm --entrypoint pytest spacemonitor --cov=app --cov-report=term-missing -v
```
