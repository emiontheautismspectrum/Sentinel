# UzSpace: обнаружение вырубки леса по снимкам Sentinel-2

Хакатон UzSpace, трек Deforestation Detection. Платформа принимает район (полигон) и два периода,
находит потерю леса между ними, считает площади в гектарах, определяет причину (пожар или вырубка),
готовит слои для карты и умеет следить за районами по расписанию с оповещениями.

В репозитории бэкенд (Go) и ML-часть (Python). Фронтенд делается отдельно по контракту
[`api/openapi.yaml`](api/openapi.yaml).

## Запуск одной командой

Нужен только Docker (Compose v2).

```bash
cp deploy/.env.example deploy/.env      # при желании впишите ключи (см. ниже)
docker compose -f deploy/docker-compose.yml up --build
```

Проверка: `curl localhost/api/health` вернёт `{"postgres":"ok","redis":"ok"}`.

При первом запуске в пустую базу автоматически загружаются **заранее посчитанные демо-районы**
(Наманган и Заамин) вместе со слоями карты, поэтому демо не зависит от интернета и Copernicus:

```bash
curl localhost/api/aois                                  # районы
curl -X POST localhost/api/analyses -H 'Content-Type: application/json' \
  -d '{"aoi_id":"<id района>","period_before":"2023-06-01/2023-08-31","period_after":"2024-06-01/2024-08-31"}'
# 200 и готовый результат; слои: http://localhost/layers/<job_id>/before_rgb.png
```

Отключить загрузку демо: `SEED_DEMO=false`.

## Ключи и настройки (`deploy/.env`)

| Переменная | Назначение |
|---|---|
| `OPENEO_AUTH_CLIENT_ID`, `OPENEO_AUTH_CLIENT_SECRET` | Copernicus Data Space (OIDC client credentials) для `source: copernicus`. Без них новые анализы по Copernicus завершатся ошибкой авторизации. Клиент: <https://shapps.dataspace.copernicus.eu/dashboard> |
| `FIRMS_MAP_KEY` | NASA FIRMS, активные пожары для поля `cause`. Без ключа `cause` остаётся `null` и в результате появляется предупреждение. Ключ: <https://firms.modaps.eosdis.nasa.gov/api/map_key/> |
| `ML_MODEL` | `threshold` (порог dNDVI, по умолчанию) или `rf` (Random Forest, нужен файл `ml/artifacts/rf_v1.joblib`, он большой и в git не хранится) |
| `ML_LOCAL_OFFSET` | `auto`, `0` или `-1000`: сдвиг отражательной способности в своих GeoTIFF (`source: local`) |
| `MAX_AREA_KM2` | максимальная площадь района, по умолчанию 100 (лимит ML-пайплайна) |
| `JOB_TIMEOUT` | сколько задача может быть в `running`, прежде чем её переведут в `failed`; по умолчанию 40 минут |
| `SEED_DEMO` | загружать демо-районы в пустую БД (по умолчанию `true`) |

Секреты хранятся только в `deploy/.env` (в git не попадает); в репозитории лежит `deploy/.env.example`.

## Архитектура

```
Frontend ─► Nginx ─┬─ /api/    ─► Go API ─┬─► PostgreSQL + PostGIS   (источник правды)
                   └─ /layers/ ─► файлы   └─► Redis (очередь задач) ─► ML worker (Python) ─► PostgreSQL
```

| Сервис | Роль |
|---|---|
| Go API (`backend/`) | запросы, валидация, задачи, результаты, кэш, планировщик мониторинга, сторож зависших задач, оповещения, миграции при старте |
| PostgreSQL + PostGIS | районы, задачи, результаты, полигоны, мониторы, оповещения |
| Redis | только очередь `jobs:analysis` с сообщением `{"job_id","type":"analysis"}` |
| ML worker (`ml/`) | берёт задачу из Redis, читает район и периоды из БД, запускает пайплайн, пишет результат в БД, слои в `/data/results/<job_id>/` |
| Nginx | `/api/` в Go, `/layers/` отдаёт PNG-слои |

Жизненный цикл задачи: `POST /api/analyses` → INSERT в `analysis_job` (`queued`) → `LPUSH` в Redis →
worker атомарно переводит `queued → running` → анализ → запись результата → `done` или `failed` с текстом ошибки.
Если такой же анализ (район, периоды, источник и модель) уже посчитан, API сразу возвращает его.

Подробнее: [`docs/architecture.md`](docs/architecture.md). Контракт API: [`api/openapi.yaml`](api/openapi.yaml).

## ML-пайплайн

Работа коллеги по ML, подробности в [`ml/README.md`](ml/README.md) и [`docs/validation.md`](docs/validation.md).
Sentinel-2 L2A (10 м) → маска облаков по SCL → медианный композит периода → индексы NDVI, NBR, NDMI →
маска леса ESA WorldCover 2021 → детекция потери (порог dNDVI или Random Forest) → полигоны с площадью в гектарах →
PNG-слои для карты. Метрики сравнения с Hansen Global Forest Change и обучение описаны в `docs/validation.md`.

Причина потери (`cause`) определяется в worker (`ml/firms.py`): если рядом с полигоном есть детекция пожара
NASA FIRMS (VIIRS) за период между снимками, то `fire`, иначе `logging`. Если FIRMS недоступен, `cause = null`.

## Ограничения (честно)

- Реальный анализ по Copernicus занимает 10–25 минут; для демо используются заранее посчитанные районы.
- Район не больше 100 км² и bbox не больше 200 км² (ограничение пайплайна).
- `became` (во что превратилась территория) пока всегда `null`; `GET /api/aois/{id}/timeseries` пока пустой.
- `confidence` это ранжирующая оценка внутри одного запуска, а не вероятность; у модели `threshold` она `null`.
- Причина `logging` означает «не пожар»: отдельной модели рубки/стройки нет.
- Свежие снимки (последние недели) могут не пройти проверку масштаба отражательной способности, тогда задача
  завершается `failed` с понятным текстом.
- Файл модели `rf_v1.joblib` (~41 МБ) не хранится в git.

## Тесты

```bash
cd backend && go vet ./... && go test ./...                 # Go
docker compose -f deploy/docker-compose.yml build worker
docker run --rm -v "$PWD/ml:/app/ml" -w /app/ml -e PYTHONPATH=/app/ml \
  deploy-worker python -m pytest -q tests                   # ML (без сети)
```

## Если контейнеры не выходят в интернет

Некоторые сети (например, раздача с телефона) блокируют NAT-трафик контейнеров. Тогда worker можно запустить в сети
хоста через локальный `deploy/docker-compose.override.yml` (в git не хранится): `network_mode: host` для `worker`
и публикация портов Postgres и Redis на `127.0.0.1`.

## Использование ИИ

Правила хакатона разрешают ИИ-инструменты; существенные сгенерированные части отмечены здесь.

- **Claude Code (Anthropic)** сгенерировал по архитектурному документу и проверил запусками: Go API (`backend/`),
  миграции, `docker-compose`, конфигурацию Nginx, `api/openapi.yaml`, обвязку ML worker (`ml/worker.py`, очередь и запись в БД),
  модуль определения причины по пожарам (`ml/firms.py`) и тесты к ним, этот README.
- **ML-пайплайн** (`ml/pipeline`, `ml/training`, `ml/tools`, модель `rf_v1`) написан отдельно коллегой. Укажите здесь,
  использовались ли ИИ-инструменты при его разработке.

## Команда

Бэкенд и инфраструктура: _заполните_. ML: _заполните_. Фронтенд: _заполните_.
