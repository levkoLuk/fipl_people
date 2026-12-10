# ФиПЛ.ХАБ — учебная база ФИПЛ НГУ

Каталог учебных материалов по семестрам и дисциплинам для студентов ФИПЛ НГУ.
Гости могут искать и читать материалы; скачивание вложений доступно участникам
с одобренным аккаунтом. Аккаунты `@g.nsu.ru` после первого входа через Google
ожидают одобрения модератора; после него участники могут предлагать материалы
и их редакции, вести профиль, комментировать и отправлять обращения. Команда
проверяет публикации, одобряет учётные записи и отвечает на обращения в Django
Admin и на сайте.


| Компонент | Версия |
|---|---|
| Python | 3.12 |
| Django | 5.2 LTS |
| PostgreSQL | 16 (целевая СУБД) |
| psycopg | 3 |
| Pillow | 12 |

## Запуск демо на Windows

В PowerShell из корня проекта, с Python 3.12:

```powershell
py -3.12 -m venv .venv   # только при первом запуске
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt

New-Item -ItemType Directory -Force '.tmp/demo' | Out-Null
$env:DJANGO_DEBUG = 'true'
$env:DJANGO_ALLOWED_HOSTS = '127.0.0.1,localhost'
$env:DJANGO_DB_ENGINE = 'sqlite'
$env:DJANGO_DB_NAME = Join-Path $PWD.Path '.tmp/demo/db.sqlite3'
$env:DJANGO_MEDIA_STORAGE = 'local'
$env:DJANGO_MEDIA_ROOT = Join-Path $PWD.Path '.tmp/demo/media'
& $python manage.py migrate --noinput
& $python manage.py init_roles
& $python manage.py seed_demo
# Для показа кабинета без Google, если служебной записи ещё нет:
# & $python manage.py createsuperuser --email demo-admin@example.invalid
& $python manage.py runserver 127.0.0.1:8765
```

Откройте [localhost:8765](http://localhost:8765/). `seed_demo` добавляет
12 помеченных примеров по четырём дисциплинам и безопасен при повторном запуске.
Это демонстрационный набор; состав реального семестра определяется учебными
материалами из Хаба.

### Сценарий показа

1. Главная → «1 семестр · демо» → «Введение в языкознание» → «Лекции» →
   «Звук и фонема · демо». Гость читает материал; скачивание доступно после
   входа и одобрения аккаунта. Затем введите `ФОНЕМА` в поиске и выберите
   семестр и дисциплину. В разделе «Люди» находится демонстрационный открытый
   профиль редакции.
2. Откройте кабинет через «Войти → Служебный вход для команды» и используйте
   созданную при запуске служебную запись.
   В «Моих материалах» создайте черновик с текстом или файлом, подтвердите право
   на распространение и отправьте на проверку.
3. В [списке редакций Django Admin](http://localhost:8765/admin/content/articleversion/)
   выберите статус «Ожидает проверки», отметьте редакцию и выполните
   «Опубликовать выбранные редакции». Она появится в гостевом каталоге, а
   в кабинете автора — уведомление.

## Документация

* [Схема базы данных](docs/database-schema.md) — таблицы, поля, связи,
  ограничения, индексы, версионирование, модерация, роли.
* [Общая ER-диаграмма](docs/diagrams/database-overview.mmd) — 19 прикладных
  моделей.
* Отдельные диаграммы: [accounts](docs/diagrams/accounts.mmd),
  [catalog](docs/diagrams/catalog.mmd), [content](docs/diagrams/content.mmd),
  [moderation](docs/diagrams/moderation.mmd),
  [notifications](docs/diagrams/notifications.mmd),
  [служебная схема Django](docs/diagrams/system.mmd).

Диаграммы оформлены в Mermaid ER и открываются в GitHub, VS Code, Obsidian и
[Mermaid Live Editor](https://mermaid.live). Их соответствие моделям проверяет
`python tools/verify_diagrams.py`.

## Структура проекта

```
manage.py
config/                 настройки, загрузчик .env, URL, WSGI/ASGI
apps/
  accounts/             User, ExternalAccount, Profile, ProfileLink, роли
  catalog/              Semester, Discipline, SemesterDiscipline, MaterialType
  content/              Article, ArticleVersion, FileAttachment, Comment, RAG, services
  moderation/           ModerationEvent, Report, FeedbackMessage, services
  notifications/        Notification, AuditLog
templates/              страницы каталога, материалов и личного кабинета
static/css/style.css    общие стили и адаптивная вёрстка
docs/
  database-schema.md    описание схемы БД
  diagrams/*.mmd        ER-диаграммы (Mermaid)
tools/
  verify_diagrams.py    сверка диаграмм с моделями
requirements.txt        зависимости
.env.example            пример переменных окружения
```

* [`apps/catalog/views.py`](apps/catalog/views.py) и [`search.py`](apps/catalog/search.py) —
  страницы семестров и дисциплин, поиск и фильтры.
* [`apps/content/views.py`](apps/content/views.py) — чтение опубликованных материалов,
  открытое скачивание и комментарии. [`author.py`](apps/content/author.py) —
  кабинет автора, черновики, история редакций и закрытые вложения.
* [`apps/content/admin.py`](apps/content/admin.py) и [`services.py`](apps/content/services.py) —
  действия модерации и переходы между статусами редакций и комментариев.
* [`apps/accounts/views.py`](apps/accounts/views.py) — кабинет, раздел «Люди» и
  видимость профилей; [`signin.py`](apps/accounts/signin.py) и [`google.py`](apps/accounts/google.py) —
  вход и привязка Google-аккаунтов. [`roles.py`](apps/accounts/roles.py) — права ролей.
* [`apps/moderation/views.py`](apps/moderation/views.py) и [`admin.py`](apps/moderation/admin.py) —
  формы жалоб и обращений, их обработка в панели.
* [`seed_demo.py`](apps/catalog/management/commands/seed_demo.py) — наполнение отдельной
  демонстрационной базы.

## Установка

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # Linux/macOS

pip install -r requirements.txt
```

### Переменные окружения

Настройки читаются из переменных окружения. Дополнительно поддерживается файл
**`.env`** в корне проекта: его загружает модуль `config/env.py` до чтения
настроек. Значения из настоящего окружения имеют приоритет, поэтому `.env`
удобен для локальной разработки, а на сервере переменные можно задавать
штатными средствами (systemd, docker compose).

```bash
cp .env.example .env    # Windows: copy .env.example .env
```

Минимальный набор:

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `DJANGO_SECRET_KEY` | секретный ключ | обязателен при `DEBUG=false` |
| `DJANGO_DEBUG` | режим отладки | `true` |
| `DJANGO_ALLOWED_HOSTS` | список хостов через запятую | `localhost,127.0.0.1` |
| `DJANGO_DB_ENGINE` | `postgresql` или `sqlite` | `postgresql` |
| `DJANGO_DB_NAME` | путь к базе SQLite | `<проект>/db.sqlite3` |
| `DJANGO_MEDIA_STORAGE` | `local` для демо и тестов, `yandex` для staging и production | `local` при `DJANGO_DEBUG=true`, иначе требуется явно |
| `DJANGO_MEDIA_ROOT` | каталог аватаров и вложений | `<проект>/media` |
| `YANDEX_STORAGE_PUBLIC_BUCKET`, `YANDEX_STORAGE_PRIVATE_BUCKET` | два разных бакета для статики/аватаров и вложений | обязательны в режиме `yandex` |
| `YANDEX_STORAGE_ACCESS_KEY_ID`, `YANDEX_STORAGE_SECRET_ACCESS_KEY` | статический ключ сервисного аккаунта для обоих бакетов | обязательны в режиме `yandex` |
| `YANDEX_STORAGE_REGION` | регион подписи SigV4 | `ru-central1` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | подключение к PostgreSQL | `fiplpeople`, `fiplpeople`, пусто, `127.0.0.1`, `5432` |
| `POSTGRES_SSLMODE` | режим SSL | `prefer` |
| `MAX_ATTACHMENT_SIZE_BYTES` | предел размера файла | 419430400 |
| `AI_ENABLED` | глобальный выключатель AI-подсказок | `true` |
| `AI_BASE_URL`, `AI_API_KEY` | OpenAI-совместимый endpoint и ключ | пусто (подсказки скрыты) |
| `AI_TEXT_MODEL`, `AI_VISION_MODEL` | модели описания и распознавания текста | пусто (подсказки скрыты) |
| `AI_VISION_BASE_URL`, `AI_VISION_API_KEY` | необязательные переопределения для vision-модели | пусто |
| `AI_TIMEOUT_SECONDS` | таймаут одного вызова модели | `30` |
| `AI_MAX_FILE_BYTES`, `AI_MAX_FILES` | предел размера одного файла и числа файлов | `419430400`, `10` |
| `AI_MAX_TEXT_CHARS`, `AI_MAX_VISION_PAGES`, `AI_MAX_SUMMARY_CHARS` | лимиты текста, страниц vision и описания | `20000`, `3`, `400` |
| `AI_LARGE_FILE_BYTES`, `AI_LARGE_FILE_SAMPLE_CHARS`, `AI_LARGE_FILE_SAMPLE_PAGES` | порог большого файла и размер выборки из него | `26214400`, `4000`, `3` |
| `AI_LARGE_FILE_READ_BYTES` | сколько байт читать из большого TXT/MD для выборки | `65536` |
| `ALLOWED_EMAIL_DOMAIN` | домен Google-аккаунтов | `g.nsu.ru` |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | данные OAuth-клиента Google | пусто |
| `DJANGO_ENV_FILE` | путь к файлу `.env` | `<проект>/.env` |
| `CHRISTMAS_THEME_START`, `CHRISTMAS_THEME_END` | период новогоднего оформления в формате `ММ-ДД`; пустое значение отключает | `12-15`, `01-14` |
| `FOOTER_VERSION_SOURCE` | версия в подвале: `off`, `git` (короткий SHA), `file` (значение из `version.txt`) или `auto` (`version.txt`, иначе короткий SHA) | `auto` |

Путь к загруженному файлу доступен в настройках как `LOADED_ENV_FILE`
(`None`, если файла нет).

### AI-подсказки описаний

Необязательная интеграция с OpenAI-совместимым провайдером. Когда заданы
`AI_BASE_URL`, `AI_API_KEY`, `AI_TEXT_MODEL` и `AI_VISION_MODEL`, на страницах
массовой загрузки и создания/редактирования материала появляется тумблер
«AI-подсказки» (включён по умолчанию, сбрасывается при каждой загрузке
страницы). После выбора файлов браузер отправляет их на
`POST /materials/ai/suggest/`, а полученное описание можно вставить в поле
«Содержание» одним нажатием; временная кнопка «Отменить вставку» возвращает
предыдущее значение.

* PDF с текстовым слоем, DOCX, PPTX, TXT, MD, RTF и ODT разбираются локально.
  Сканированные PDF-страницы и изображения (PNG, JPG, TIFF) отправляются
  vision-модели. Отдельный OCR-бинарник не используется.
* Модель пишет 2–3 предложения на русском языке без Markdown и HTML; готовый
  текст обрезается до `AI_MAX_SUMMARY_CHARS` (400 символов).
* Ограничения запроса: не более 400 МБ на файл (как у вложения), не более 10
  файлов, 20 000 извлечённых символов, 3 страницы/изображения для vision, 30
  секунд на вызов и около 60 секунд на весь запрос. Для файлов больше
  `AI_LARGE_FILE_BYTES` (25 МБ) в AI отправляется только выборка: несколько
  равномерно выбранных страниц/слайдов, до `AI_LARGE_FILE_SAMPLE_PAGES` (3)
  изображений и до `AI_LARGE_FILE_SAMPLE_CHARS` (4000) символов; из больших
  TXT/MD читается только начало файла. Суммарный размер запроса ограничивает
  прокси (`client_max_body_size`). Обработка синхронная, без очереди и воркера;
  файлы передаются дважды — на анализ и при обычной отправке формы.
* Тумблер — клиентский контроль приватности, а не граница доступа. Файлы
  уходят внешнему провайдеру, выбранному администратором, поэтому для
  конфиденциальных материалов его нужно выключить. Сервер дополнительно
  проверяет права, глобальный выключатель и лимиты.
* Квоты на пользователя нет: любой автор с правами на создание материалов
  может расходовать кредиты провайдера. Аварийное отключение —
  `AI_ENABLED=false`; при пустых значениях настройки тумблер и скрипт скрыты,
  а endpoint отвечает 503.
* Принятое ограничение: вставленный AI-текст неотличим от набранного вручную.
  При массовой загрузке с `publish_now` он может попасть в каталог без
  отдельной проверки модератором.

После изменения переменных выполните `collectstatic` и перезапустите Gunicorn.
Миграции не требуются.

### Семантический поиск (RAG)

Необязательная надстройка над поиском по ключевым словам. Для вошедших
пользователей запрос дополнительно сравнивается с эмбеддингами опубликованных
материалов; выдача объединяется по Reciprocal Rank Fusion. Гости продолжают
пользоваться прежним поиском по названию, тексту и дисциплине. Черновики,
редакции на проверке, архивные, отклонённые и удалённые материалы, а также
текст вложений в выдачу не попадают: каждый векторный запрос присоединяет
`ArticleVersion.public()`.

Требования:

* PostgreSQL с расширением `pgvector` (пакет `postgresql-16-pgvector` на
  Ubuntu 24.04) и выполненным один раз `CREATE EXTENSION vector;` от
  суперпользователя. Django-миграции расширение не создают;
* ключ провайдера (`AI_EMBEDDING_API_KEY` или общий `AI_API_KEY`), модель
  эмбеддингов и размерность `1536`. По умолчанию используется
  OpenAI-совместимый шлюз: `AI_EMBEDDING_API_STYLE=openai`,
  `AI_EMBEDDING_BASE_URL=https://<шлюз>/api/v1` (если не задан, берётся
  `AI_BASE_URL`), запрос `POST /embeddings` с заголовком
  `Authorization: Bearer`. Для прямого Gemini API задайте
  `AI_EMBEDDING_API_STYLE=gemini` и
  `AI_EMBEDDING_BASE_URL=https://generativelanguage.googleapis.com/v1beta`;
* `RAG_ENABLED=true` только после индексации корпуса.

Порядок включения:

```bash
# 1. Применить миграции (создаются пустые таблицы и HNSW-индекс).
python manage.py migrate --noinput

# 2. Проиндексировать опубликованные материалы. Команда идемпотентна,
#    поддерживает --limit, --version-id, --reindex, --prune, --dry-run и --sleep.
python manage.py index_materials --limit 100

# 3. Включить поиск и индексацию при публикации.
#    RAG_ENABLED=true в окружении, затем перезапустить Gunicorn.
```

После включения каждая публикация запускает ограниченную по времени
(`RAG_PUBLISH_BUDGET_SECONDS`) индексацию после коммита транзакции. Команда
`index_materials` догоняет всё, что осталось `partial`/`failed`, и удаляет
фрагменты непубличных редакций с `--prune`.

Перед релизом добавьте метки `content.0003_rag_chunks` и
`content.0004_chunk_embedding_hnsw` в `/etc/fiplhub/compatible-migrations.json`:
миграции аддитивны (новые таблицы и индекс), предыдущий релиз их игнорирует.

Для релиза одобрения учётных записей добавьте в policy метки
`accounts.0004_alter_user_options_user_approval_note_and_more` и
`notifications.0002_alter_auditlog_action`. После `migrate` обязательно
выполните `python manage.py init_roles`: без этого роль `MODERATOR` не получит
`accounts.view_user` и `accounts.approve_user`, очередь на сайте вернёт 403,
а действия в Admin будут скрыты. Автоматический deploy выполняет `init_roles`
только при первоначальном bootstrap.

* **Приватность.** Индексация отправляет текст и (при поддержке провайдера)
  изображения страниц PDF внешнему провайдеру эмбеддингов. Не включайте RAG
  для конфиденциальных материалов. В журналы приложения не попадают текст,
  изображения, эмбеддинги, поисковый запрос и ключ.
* **Изображения.** Прямой Gemini индексирует страницы PDF и изображения как
  картинки. При включённых эмбеддингах изображений каждая страница PDF
  индексируется дважды — по текстовому слою и как изображение страницы. Для
  OpenAI-совместимых шлюзов, которые обычно принимают только текст, по
  умолчанию (`AI_EMBEDDING_IMAGE_INPUT=skip`) PDF индексируются только по
  текстовому слою, а изображения без текста пропускаются. Если шлюз
  поддерживает мультимодальные эмбеддинги, задайте
  `AI_EMBEDDING_IMAGE_INPUT=data_url`.
* **Стоимость.** Ограниченная индексация при публикации и команда
  `index_materials` расходуют квоту провайдера; `RAG_ENABLED` не ограничивает
  стоимость явного запуска команды.
* **Аварийное отключение.** `RAG_ENABLED=false` выключает и семантический
  поиск, и индексацию при публикации без отката кода. Команда дозаполнения
  остаётся доступной.
* **Откат.** Таблицы аддитивны; старая версия кода их игнорирует. Не удаляйте
  расширение и таблицы при откате — сначала выключите `RAG_ENABLED`.
* **SQLite.** В демо и локальных тестах векторное поле хранится как текст,
  RAG выключен, поиск остаётся ключевым.
* **Совместимость шлюза.** Для `openai` передаются `dimensions` и
  `encoding_format`; `taskType` не отправляется, пока не задано
  `AI_EMBEDDING_SEND_TASK_TYPE=true` (тогда он маппится в `input_type`
  `search_query` / `search_document`). Если шлюз не принимает `dimensions`,
  задайте `AI_EMBEDDING_SEND_DIMENSIONS=false`. Для `gemini` отправляется
  нативный `taskType`; пустые `AI_EMBEDDING_TASK_*` отключают его.

### Сезонное оформление

Новогодний дизайн включается сервером по календарю проекта (`TIME_ZONE`) и не
затрагивает остальные месяцы. Даты задаются в `ММ-ДД` и повторяются каждый год;
диапазон может переходить через границу года. `config/theme.py` добавляет в шаблон
флаг `christmas_theme`, а `templates/base.html` при нём подключает
`static/css/christmas.css` и класс `theme-christmas` на `<body>`. После изменения
переменных окружения перезапустите приложение; в production выполните
`collectstatic`, чтобы новый CSS попал в опубликованную статику.

## Первоначальная настройка

```bash
# 1. Проверки
python manage.py check
python manage.py makemigrations --check --dry-run   # ожидается "No changes detected"

# 2. Схема базы данных
python manage.py migrate

# 3. Роли USER / MODERATOR / ADMIN (идемпотентно)
python manage.py init_roles
python manage.py init_roles --dry-run     # предварительный просмотр

# 4. Служебная учётная запись для /admin/ (пароль нужен только персоналу)
python manage.py createsuperuser

# 5. Запуск
python manage.py runserver
```

### Каталог 5-го семестра

После применения миграций выполните `python manage.py seed_semester5`, чтобы
добавить в каталог 12 дисциплин 5-го семестра. Команда сохраняет существующие
записи и может запускаться повторно.

### Вход через Google

В Google Cloud Console создайте OAuth-клиент типа **Web application**.
Добавьте точный URI перенаправления: для демо
`http://localhost:8765/account/google/callback/`, для рабочего домена, например,
`https://fiplpeople.ru/account/google/callback/`. Укажите полученные ID и секрет
в окружении или локальном `.env`. Если приложение Google в режиме тестирования,
добавьте аккаунты участников показа в список тестовых пользователей.

Google сверяет адрес перенаправления посимвольно: приложение строит его из
имени хоста, по которому открыт сайт. Поэтому открывайте демо по адресу
`http://localhost:8765/`, а не `http://127.0.0.1:8765/`, если в OAuth-клиенте
зарегистрирован вариант с `localhost`. Иначе Google покажет
«Error 400: redirect_uri_mismatch» и вход не начнётся.

Первый вход нового участника создаёт аккаунт в статусе `pending` без доступа к
скачиванию и участию в сообществе. Модератор одобряет заявку на странице
`/moderation/approvals/` или в Django Admin («Пользователи» → фильтр
«статус одобрения» → действие «Одобрить выбранные учётные записи»). После
одобрения участник получает роль `USER`, уведомление в кабинете и доступ к
каталогу, скачиванию, профилю и комментариям. Отклонение не блокирует вход:
пользователь видит причину решения, а заявку можно вернуть на одобрение.
Для сотрудника после одобрения назначьте `MODERATOR` или `ADMIN` в разделе
«Пользователи» панели. Для доступа к `/admin/` суперпользователь также
включает флаг `is_staff` («Статус персонала»).

Ветка `google-and-account-management` использует старый адрес
`/accounts/google/callback/` и поле `is_approved`. Если используете её
OAuth-клиент, добавьте новый URI из этого раздела. Миграции учётных записей у
веток различаются: для запуска этой версии используйте отдельную базу; перенос
существующих пользователей и материалов требует отдельной миграции данных.

## Команды

```bash
python manage.py check                        # проверка конфигурации
python manage.py makemigrations --check --dry-run
python manage.py migrate                      # применить миграции
python manage.py init_roles                   # синхронизировать роли и права
python manage.py createsuperuser              # администратор для входа в панель
python manage.py test                         # автотесты (PostgreSQL)
DJANGO_MEDIA_STORAGE=local DJANGO_DB_ENGINE=sqlite python manage.py test # автотесты на SQLite
python manage.py index_materials --limit 100  # дозаполнить индекс RAG (PostgreSQL)
python tools/verify_diagrams.py               # сверить ER-диаграммы с моделями
```

## Тесты

Тесты проверяют:

* связи и ограничения целостности, включая частичные уникальные индексы
  «одна опубликованная» и «одна ожидающая проверки редакция на статью»;
* сценарий версионирования статьи и конкурентную публикацию (блокировка
  родительской статьи, повторное чтение под блокировкой, атомарность);
* разграничение полномочий в административной панели (запрет выдачи
  `is_superuser`, запрет управления группами и чужих паролей);
* отсутствие повторных уведомлений по жалобам и обращениям;
* создание комментариев и ответов только в рамках одной статьи;
* ограничение размера файла и жизненный цикл файлов вложений;
* гостевой каталог, поиск по кириллице и видимость профилей;
* прохождение черновика, комментария и обращения через модерацию;
* проверку подписанного ID token, домена и привязки Google-аккаунта;
* одобрение учётных записей: pending-статус первого входа, блокировку страниц
  до решения, очереди в Admin и на сайте, уведомление и журнал действий;
* нормализацию email и загрузку `.env`;
* «только просмотр» для журналов модерации и аудита;
* семантический поиск: клиент эмбеддингов, идемпотентную индексацию,
  индексацию после публикации, команду `index_materials`, гибридное слияние
  и отсутствие утечек черновиков и вложений в гостевую выдачу.

## Административная панель

`/admin/` — управление каталогом, материалами, комментариями, жалобами,
обращениями и ролями.

Для входа по паролю откройте `/admin/` или выберите на сайте «Войти» →
«Служебный вход для команды»: второй путь после входа открывает личный кабинет.
Из панели кнопка «Открыть сайт» возвращает на главную с той же сессией. Чтобы
вернуться, выберите «Кабинет» → «Администрирование».

* статьи удаляются мягко (действия «Пометить как удалённые» / «Восстановить»);
* заявки на доступ одобряются на странице `/moderation/approvals/` (доступна
  ролям `MODERATOR` и `ADMIN`) или в списке «Пользователи» действиями
  «Одобрить», «Отклонить», «Вернуть на одобрение»;
* `ModerationEvent` и `AuditLog` доступны только для просмотра;
* статус редакции и комментария меняется действиями «Опубликовать»,
  «Отклонить», «Вернуть на исправление», «Скрыть»;
* `is_staff`, `is_superuser`, состав групп и чужие пароли может изменять только
   суперпользователь; обычный администратор назначает роли USER / MODERATOR /
   ADMIN, блокирует пользователей и управляет каталогом;
* связи «семестр — дисциплина» удобно отмечать в матрице «дисциплины × семестры»
   (кнопка «Массовое редактирование» на странице раздела): снятая отметка удаляет
   связь, только если на неё ещё нет материалов;
* горячие клавиши: `n` — добавить новый объект, `/` — поиск, `Alt + S` —
   сохранить (на форме добавления — сохранить и добавить ещё), `Alt + H` — на
   главную панели, `?` — справка.

## Доступ для команды

**Отдельная копия демо для каждого.** Клонируйте ветку и выполните шаги из
[раздела «Запуск демо на Windows»](#запуск-демо-на-windows) из каталога `fipl_people`:

```sh
git clone --branch fiplhub-demo --single-branch https://github.com/levkoLuk/fipl_people.git
cd fipl_people
```

У каждого будут своя база, вложения и служебная запись. Адрес `localhost:8765`
открывает сервер на том компьютере, где запущена копия. В Git хранятся код и
команда создания примеров; `.env`, локальная база и созданные при запуске
вложения находятся на машине, где запущен сайт.

**Короткий просмотр по локальной сети.** Для показа гостевого каталога в одной
сети добавьте IPv4 компьютера с демо в `DJANGO_ALLOWED_HOSTS` и запустите
`runserver <этот-IPv4>:8765` вместо `runserver 127.0.0.1:8765`. Коллеги открывают
`http://<этот-IPv4>:8765/`; входящие подключения на порт 8765 должны быть
разрешены для этой сети.

**Один общий каталог и очередь модерации.** Разверните сайт на одном хосте с
HTTPS, общей PostgreSQL и отдельными бакетами для статики/аватаров и вложений
(см. следующий раздел). Отправьте коллегам ссылку `https://<домен>/admin/`.
Для каждого сотрудника суперпользователь создаёт отдельную запись с паролем
или использует запись после её первого входа через Google. В разделе
«Пользователи» включает «Статус персонала» и добавляет группу `ADMIN` или
`MODERATOR`. Коллега с Google-аккаунтом сначала входит на самом сайте, затем
открывает административную панель из кабинета.

## Подготовка рабочей версии к сдаче

### VM и бакеты

На staging и production используйте PostgreSQL 16 (для новой установки —
чистую БД), `DJANGO_DEBUG=false`, `DJANGO_MEDIA_STORAGE=yandex`, стойкий
`DJANGO_SECRET_KEY`, рабочие `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`
(с `https://`) и данные Google. Зарегистрируйте точный callback
`https://<домен>/account/google/callback/`. Для каждого окружения создайте
два отдельных бакета в Yandex Object Storage. В публичном бакете включите
анонимный `GetObject` **только** для префикса `static/*`, используя политику
бакета; запретите публичный листинг и все другие префиксы, в том числе
`avatars/*`. Не включайте публичное чтение всего бакета: приватные аватары
должны оставаться закрытыми. Если политика с ограничением по префиксу недоступна,
не включайте это развёртывание до настройки отдельного CDN с таким ограничением.
Второй бакет целиком приватный и содержит вложения материалов. Их скачивание
доступно только вошедшим и одобренным пользователям; черновики доступны только автору и
персоналу. Сервисному аккаунту дайте доступ только к этим двум бакетам:
чтение и проверка метаданных объектов, запись (включая multipart),
отмена незавершённых multipart-загрузок и удаление объектов. Не давайте
приложению права менять ACL и политики бакета или удалять старые версии.
Ключи передавайте через защищённое окружение службы VM, не через Git или браузер.
Статика публикуется в `static/<полный SHA>/`, поэтому файлы предыдущих релизов
нельзя удалять до завершения срока их поддержки и возможности отката. При ручном
запуске с облачной статикой задайте `FIPLHUB_RELEASE_SHA` как полный SHA релиза.

```bash
python manage.py migrate --noinput
python manage.py init_roles
python manage.py collectstatic --noinput
python manage.py check --deploy --fail-level WARNING
```

Запускайте `config.wsgi:application` через WSGI-сервер за HTTPS-прокси. Прокси
должен заменять входящий `X-Forwarded-Proto` своим значением и раздавать только
собранную статику, не `/media/`. Django принимает файлы, а после авторизации
запроса на скачивание возвращает ссылку на объект с TTL 60 секунд. Кто получил
ссылку, может использовать её до истечения срока даже после изменения видимости.
Не записывайте `Location`, строки запроса Object Storage, тела запросов и секреты
в логи приложения или прокси; отключите отладочные логи SDK и кеширование
ответов маршрутов скачивания.

Для nginx задайте, например, `client_max_body_size 512m` (лимит **всего**
multipart-запроса, включая поля формы и служебные данные), `client_body_timeout
120s` и `proxy_read_timeout 300s`. Настройте таймаут WSGI-воркера не меньше
времени обработки большой загрузки и передачи в бакет. Проверьте под нагрузкой
и скорректируйте размеры и таймауты. Django ограничивает отдельное вложение до
200 МиБ, аватар до 5 МиБ. `FILE_UPLOAD_MAX_MEMORY_SIZE` определяет переход на
временный файл, а `DATA_UPLOAD_MAX_MEMORY_SIZE` не ограничивает сумму файлов.
Оставьте место для одновременно буферизуемых тел на прокси и для временных
файлов Django: при включённой буферизации это до двух копий запроса на VM,
умноженных на число одновременных загрузок.

### Перенос и восстановление

Включите версионирование и настройте срок хранения старых версий и удаление
незавершённых multipart-загрузок. Делайте резервные копии БД и проверяйте
восстановление БД вместе с версией набора объектов того же момента времени.
Сверяйте бакет и БД на предмет объектов без ссылок после ошибок записи или
очистки; удаляйте их только после проверки и вне окна активных загрузок.

Для чистой БД перенос не нужен, демонстрационные файлы не переносите. Для
существующих данных остановите запись, выгрузите уникальные непустые пути
`FileAttachment.file` и `Profile.avatar`. Скопируйте вложения в приватный бакет,
а аватары в публичный бакет под **теми же ключами** из `MEDIA_ROOT` или прежнего
бакета. Старые файлы оставьте на месте до завершения проверки и окна отката.
Сверьте наличие и содержимое независимым
SHA-256 локальных и скачанных байтов (multipart ETag не является контрольной
суммой файла). Устраните расхождения до переключения и сохраните исходные файлы.
Для отката на прежний релиз аватары должны снова находиться в его исходном
бакете; после возобновления записи сначала остановите запись и согласуйте
созданные, изменённые и удалённые аватары и вложения. Простой откат кода без
такого согласования приведёт к потере доступа к новым файлам.
До возобновления записи можно вернуться на `local`. После возобновления сначала
снова остановите запись и согласуйте новые, изменённые и удалённые объекты с БД;
простое переключение настройки приведёт к расхождениям.

### Проверка перед сдачей

1. Запустите тесты с `DJANGO_MEDIA_STORAGE=local` на SQLite и на отдельной
   PostgreSQL с выделенным `POSTGRES_TEST_DB`, чтобы выполнить тест блокировки.
2. На staging загрузите вложение и аватар через формы; проверьте содержимое
   бакета, скачивание после перезапуска и отказ для неподписанного URL. Проверьте
   правильные байты, имя файла и MIME-тип по подписанному GET, работу HEAD и отказ
   для той же ссылки после TTL. Проверьте 404 для сырого `/media/` и отсутствие
   секретов и подписанных ссылок в HTML и логах.
3. Через реальный прокси загрузите вложение почти 200 МиБ и несколько файлов
   с суммарным размером ниже лимита запроса. Проверьте отказ `413` для запроса
   больше лимита. Проверьте вход подходящих и неподходящих Google-аккаунтов.
4. Соберите перечень дисциплин полного семестра и исходные файлы или выгрузку
   Хаба. Подтвердите право распространения каждого материала, отметьте отсутствующие
   и несогласованные позиции. Создайте семестр и дисциплины в `/admin/`, добавьте
   материалы через «Мои материалы» и опубликуйте после проверки. Сверьте каталог с
   перечнем и выборочно скачайте материалы разных дисциплин и типов после входа.
5. На конечном HTTPS-хосте проверьте гостевой поиск и запрет гостевого скачивания, а также черновик,
   закрытое скачивание владельцем и модератором, отправку, публикацию и уведомление
   автору. Убедитесь, что гость и другой участник не скачивают черновик, а обычный
   участник не может модерировать.

## Развёртывание на Ubuntu 24.04

Ниже описана установка с nginx как публичным TLS edge. Сначала выполните её на
изолированном staging-хосте с отдельной БД PostgreSQL 16, отдельными OAuth- и
Yandex Object Storage credentials и двумя версионируемыми бакетами. Не
запускайте deployment из локального checkout или от имени приложения.

### Требования и защита

VM должна иметь публичные DNS A/AAAA записи на nginx, входящие TCP 80/443 и
исходящий доступ к GitHub, PostgreSQL backup target и используемым сервисам.
Установите Ubuntu 24.04, Python 3.12, PostgreSQL 16, nginx, Certbot, Git и
утилиты для управления службами и резервного копирования.
Production-окружение ставит исключительно зафиксированный production lock-файл;
не используйте плавающий `pip install -r requirements.txt`.

```bash
# One-time root package installation on Ubuntu 24.04.
apt-get update
apt-get install python3.12 python3.12-venv postgresql-16 postgresql-client-16 nginx certbot git curl sudo util-linux acl
```

Проверьте lock-файл в review и повторите установку на чистой Python 3.12 VM.
Релизы используют отдельную `.venv`. При подготовке каталог переименовывается
атомарно, поэтому запускайте пакеты через `.venv/bin/python -m …`.

Защитите `main`: требуйте все CI checks, review владельца кода, запретите
обход checks и ограничьте изменения workflow, `deploy/`, production lock-файла и
deployment документации CODEOWNERS review. GitHub production environment должен
разрешать только `main`; в PR jobs не передавайте production secrets. Убедитесь,
что успешный workflow для PR не запускает deploy, а production job зависит от
всех обязательных проверок. Используйте concurrency без отмены уже начатого
deploy. Доступ к VM давайте только выделенному SSH deploy identity с forced
command, без shell, PTY и forwarding; закрепите проверенный host key в CI.
Credential для чтения origin должен быть отдельным и read-only. Секреты
приложения храните вне releases в root-controlled `/etc/fiplhub/app.env` с
правами `0640`, группой `fiplhub`; `host.env` и migration policy доступны только
администраторам/deploy service. Не добавляйте в примеры реальные значения.

### Автоматическая установка скриптом

Для выделенной VM шаги администратора ниже можно выполнить одним скриптом
`deploy/bootstrap.sh` из проверенной копии устанавливаемого коммита. Скрипт
запускается от root, копирует проверенные файлы `deploy/` в фиксированные пути,
создаёт пользователей и каталоги, формирует `host.env`/`app.env`, роль и БД
PostgreSQL, bare-репозиторий, политику `bootstrap` для точного SHA, nginx + TLS,
CI-ключ `fipl-ci` и выполняет первый deploy. Секреты читаются только из файлов и
не передаются аргументами командной строки.

```bash
sudo bash deploy/bootstrap.sh --help
sudo bash deploy/bootstrap.sh --host app.example.invalid --email admin@example.invalid \
  --repo https://github.com/OWNER/REPOSITORY.git --env-file /root/fiplhub-app.env \
  --policy-labels /root/bootstrap-labels.txt
```

`--env-file` должен содержать production-значения (`DJANGO_DEBUG=false`,
`DJANGO_DB_ENGINE=postgresql`, `DJANGO_MEDIA_STORAGE=yandex`, PostgreSQL, два
разных бакета Yandex и их ключи). Без него `--generate-env` создаёт шаблон
`/etc/fiplhub/app.env` и останавливается до первого deploy. Для первого deploy
обязателен `--policy-labels` с проверенными метками из `showmigrations --plan`;
политика миграций не генерируется автоматически. Если каталог `--backup-dir`
ещё не смонтирован, скрипт создаёт loopback ext4-образ
`/var/lib/fiplhub-backup.img` (размер `--backup-size`, по умолчанию `10G`),
монтирует его и добавляет запись в `/etc/fstab`. Для отдельного тома смонтируйте
его заранее и передайте `--require-backup-mount`. `--sha` должен совпадать с HEAD
проверенной копии.

Скрипт не заменяет review, настройку бакетов и их политик, OAuth-клиента, защиту
`main`, ограничения GitHub Environment `production` и выпуск второго релиза для
rollback; `ENABLE_PRODUCTION_DEPLOY` он не включает. Скрипт предназначен только
для выделенного хоста, как и весь описанный ниже pipeline.

### Ручная установка администратора

Сначала проверьте изменения deployment scripts и service/nginx templates в
reviewed commit. Из этого commit вручную скопируйте проверенные файлы из
`deploy/` в `/usr/local/lib/fiplhub/`, systemd units в
`/etc/systemd/system/`, nginx snippets/vhosts в `/etc/nginx/` и Certbot hook в
`/etc/letsencrypt/renewal-hooks/deploy/`. Установите root-owned wrapper
`control.py` в `/usr/local/sbin/fiplhub-control`, права `0755 root:root`; не
исполняйте control/orchestration scripts из checkout и не давайте приложению
права на их изменение. Установите `deploy/sudoers` через `visudo -cf` и
создайте системных пользователей `fiplhub`, `fipl-deploy` и `fipl-ci`, каталоги
`/srv/fiplhub/{repo,releases}` и `/var/lib/fiplhub-deploy`, назначив минимально
нужные владельца/группу. Nginx должен читать только активные `staticfiles`;
приложение не получает права на release code или systemd units. Gunicorn
работает исключительно как `fiplhub`, deploy transaction как `fipl-deploy`,
никакой код проекта не исполняется от root.

Пример действий root после review исходников. Замените `/path/to/reviewed`
путём к отдельно проверенной копии точного commit; код checkout не исполняется
от root. Если пользователи/каталоги уже существуют, сначала сверяйте их права.

```bash
useradd --system --home-dir /var/lib/fiplhub --create-home --shell /usr/sbin/nologin fiplhub
useradd --system --home-dir /var/lib/fiplhub-deploy --create-home --shell /usr/sbin/nologin fipl-deploy
useradd --system --home-dir /var/lib/fiplhub-ci --create-home --shell /bin/sh fipl-ci
install -d -o root -g fiplhub -m 0750 /etc/fiplhub
install -d -o root -g root -m 0755 /usr/local/lib/fiplhub
install -d -o fipl-deploy -g fipl-deploy -m 0755 /srv/fiplhub /srv/fiplhub/releases
install -d -o fipl-deploy -g fipl-deploy -m 0700 /var/lib/fiplhub-deploy /var/lib/postgresql/fiplhub-backups
install -d -o fiplhub -g fiplhub -m 0700 /var/lib/fiplhub
install -d -o root -g root -m 0755 /var/lib/letsencrypt
install -o root -g root -m 0644 /path/to/reviewed/deploy/{entrypoint,migration_policy,classify_migrations,runtime,smoke,transaction}.py /usr/local/lib/fiplhub/
install -o root -g root -m 0755 /path/to/reviewed/deploy/control.py /usr/local/sbin/fiplhub-control
install -o root -g root -m 0644 /path/to/reviewed/deploy/systemd/*.service /etc/systemd/system/
install -d -o root -g root -m 0755 /etc/systemd/system/nginx.service.d
install -o root -g root -m 0644 /path/to/reviewed/deploy/systemd/nginx.service.d/fiplhub-recovery.conf /etc/systemd/system/nginx.service.d/
install -o root -g root -m 0750 /path/to/reviewed/deploy/certbot-renew-hook /etc/letsencrypt/renewal-hooks/deploy/fiplhub
visudo -cf /path/to/reviewed/deploy/sudoers
install -o root -g root -m 0440 /path/to/reviewed/deploy/sudoers /etc/sudoers.d/fiplhub
systemctl daemon-reload
```

`fipl-ci` требует рабочий shell для sshd forced command; запрет shell
обеспечивается restricted key. Никогда не добавляйте unrestricted keys/password
login этому пользователю. В SSH `authorized_keys` используйте `restrict` и
фиксированный `command="/usr/bin/python3.12 -I /usr/local/lib/fiplhub/entrypoint.py"`.
Ограничьте вход для `fipl-ci` аутентификацией только по ключу в `sshd_config`.
В GitHub Environment `production` задайте `DEPLOY_USER=fipl-ci`, `DEPLOY_HOST`,
секреты `DEPLOY_SSH_KEY` и `DEPLOY_KNOWN_HOSTS`. Не включайте required reviewers,
чтобы штатный deploy выполнялся автоматически после обязательных checks.
Проверьте отказ произвольных команд и все ограничения на staging до передачи
ключа CI. Для получения origin по SSH используйте отдельный read-only deploy key,
root-controlled `known_hosts` с проверенным GitHub host key и `StrictHostKeyChecking=yes`.
Создайте bare-репозиторий от имени deployment user. Для приватного origin
поместите ключ чтения в закрытый каталог `/var/lib/fiplhub-deploy` и настройте
`core.sshCommand` с абсолютными путями к ключу и `known_hosts`.

```bash
sudo -u fipl-deploy git init --bare /srv/fiplhub/repo
sudo -u fipl-deploy git -C /srv/fiplhub/repo remote add origin https://github.com/OWNER/REPOSITORY.git
```

Создайте `/etc/fiplhub/host.env` по `deploy/host.env.example`, задайте публичный
hostname и параметры репозитория/backup согласно установленной версии
orchestrator. Создайте root-owned
`/etc/fiplhub/compatible-migrations.json` по примеру. Каждый migration label
добавляется туда только после review доказательства совместимости с работающей
предыдущей версией; пустой список означает deny pending migrations. Явно
разрешите bootstrap и `init_roles` только при первоначальном создании production
БД: `bootstrap` связывает полный SHA со всеми метками из `showmigrations --plan`,
а `releases` связывает полный SHA с группами `compatible`, `expand`, `backfill`.
Для каждой записи используйте формат `app_label.migration_name`.

Deploy автоматически одобряет обратно совместимые (аддитивные) миграции —
`CreateModel`, `AddField`, `AddIndex`, `AddConstraint`, `AlterModelOptions`,
`AlterUniqueTogether`, `AlterIndexTogether` и `AlterField`, не меняющий
физические атрибуты колонки (тип, длина, null, unique, индекс, db_column).
Такие миграции записи в policy не требуют. Миграции, способные сломать работу
предыдущего релиза (`RemoveField`, `DeleteModel`, `RenameModel`/`RenameField`,
`RemoveIndex`/`RemoveConstraint`, `RunPython`/`RunSQL`, а также `AlterField`,
меняющий колонку), по-прежнему требуют явной записи в policy для точного SHA.
Настройте PostgreSQL credentials и все параметры приложения в
`/etc/fiplhub/app.env` по таблице переменных выше: `DJANGO_DEBUG=false`,
`DJANGO_DB_ENGINE=postgresql`, `DJANGO_MEDIA_STORAGE=yandex`, реальные hosts,
HTTPS CSRF origin, Google callback `/account/google/callback/`, приватный media
storage и стойкий secret key. Секреты никогда не передавайте в CLI, CI logs или
логи nginx.

После создания env файлов задайте `0640 root:fiplhub` для `app.env` и
`0640 root:fipl-deploy` для `host.env`/migration policy. Добавьте ACL
`setfacl -m u:fipl-deploy:rx /etc/fiplhub` и
`setfacl -m u:fipl-deploy:r /etc/fiplhub/app.env`, сохранив root владельцем.
Deploy service требует доступ к DB и storage secrets для manage/candidate;
приложение не должно читать deploy SSH keys/state. Release code readable для
`fiplhub`; nginx раздаёт только `staticfiles`. Файлы release не должны быть
writable приложению. Смонтируйте отдельно удерживаемое хранилище непосредственно
в backup каталог, проверяйте права
`0700`/dump `0600`, свободное место и репликацию вне этой VM. Если путь backup
меняется, обновите `ReadWritePaths` и `RequiresMountsFor` deploy unit.

Установите сначала HTTP bootstrap vhost из `deploy/nginx/` с фактическим
hostname, webroot `/var/lib/letsencrypt` и safe log format. Проверьте DNS,
firewall и `nginx -t`, затем получите сертификат через Certbot HTTP-01. Только
после успешной выдачи установите TLS vhost, включите/проверьте renewal timer,
поместите hook, проверьте `nginx -t`, reload nginx и выполните
`certbot renew --dry-run`. Если этот nginx не является публичным TLS edge или
HTTP-01 недоступен, остановитесь и настройте фактический edge отдельно.
Проверьте выбранную HSTS политику и её последствия для поддоменов/preload до
публичного включения.

```bash
# First install the rendered bootstrap vhost and 00-fiplhub-logging.conf.
nginx -t
systemctl reload nginx
certbot certonly --webroot -w /var/lib/letsencrypt -d app.example.invalid
# Now install the rendered TLS vhost and fiplhub-proxy.conf snippet.
nginx -t
systemctl reload nginx
systemctl enable --now certbot.timer
certbot renew --dry-run
```

Замените `app.example.invalid` действительным hostname до выполнения. Из-за
signed URLs шаблон отключает nginx error log этого vhost, где nginx может
сохранять полный request target; диагностируйте по safe access log, systemd и
явным health checks, не включая подробный request logging. При HTTP-01 port 80
должен оставаться открыт и после включения redirect. Выделите место на nginx
client-body temp и Django `/tmp` минимум под две копии aggregate 512 MiB request
на каждую одновременную загрузку, плюс запас; проверьте timeout и нагрузку.

Подготовьте и проверьте PostgreSQL backup target с отдельным ограниченным
доступом, шифрованием и независимым retention. До каждого DB-mutating шага
transaction обязан создать и проверить backup; ошибка backup блокирует миграцию.
Приложение/ролбек не должны автоматически восстанавливать dump поверх новых
записей. DB backup и версия объектов бакета восстанавливаются только как
отдельная согласованная операторская процедура.

### Первый запуск и эксплуатация

Проведите bootstrap deployment проверенного полного SHA и подтвердите HTTPS smoke.
Выполните второе проверенное обновление вручную, чтобы создать цель rollback.
Только после этого задайте переменную репозитория `ENABLE_PRODUCTION_DEPLOY=true`.
Не запускайте
`seed_demo` в production. Deployment/rollback сериализуются общей server-side
блокировкой systemd jobs. SSH ждёт результат до 23 минут; разрыв SSH не отменяет
принятое задание. Проверяйте результат и логи job через
`systemctl status`/`journalctl -u` соответствующего unit; отсутствие
`Result=success` означает незавершённую или ошибочную операцию, не запускайте
слепой повтор.

Root wrapper принимает только документированные действия `deploy <40-char
SHA>`, `rollback`, `recover`, `restart-app`, `stop-app`, `status deploy <SHA>`,
`status rollback` и `status recover`;
он вызывает фиксированные systemd units. Deploy SHA должен быть точным tip
защищённого `origin/main`; устаревшие или изменившиеся revisions отклоняются.
Recovery перед стартом приложения завершает незавершённое переключение; ручной
recovery проверяет состояние и не должен маскировать ошибку rollback. После
неудачи проверяйте точный активный SHA, состояние БД, alerts и логи; не
объявляйте восстановление успешным, если предыдущий app не отвечает. Ручной
rollback переключает только код и не откатывает БД или новые uploads.

```bash
# После проверки reviewed SHA и подготовки политики миграций.
sudo /usr/local/sbin/fiplhub-control deploy "$REVIEWED_SHA"
sudo systemctl enable fiplhub.service fiplhub-recover.service
sudo journalctl -u "fiplhub-deploy@$REVIEWED_SHA.service"
# При регрессии после promotion.
sudo /usr/local/sbin/fiplhub-control rollback
# После прерывания при работающей VM или восстановления селектора при boot.
sudo /usr/local/sbin/fiplhub-control recover
```

Контролируйте alerts для неуспешной транзакции/rollback, отсутствия ready
ответа, backup failure и скорого истечения TLS. Проверяйте журналы deploy и
rollback units с ограниченным доступом. Nginx access log содержит
нормализованный `$uri`, но не query string; не добавляйте `$request`,
`$request_uri`, `$args`, referer, upstream Location, подписанные URL или тела
запросов. Запрещены `/media/` напрямую, наружный доступ к Gunicorn и к readiness
endpoint; readiness доступен только loopback.

Pin/retry требуют административного решения после анализа причины. Сохраните
копию durable state, установите известный good release через manual rollback,
затем уберите `ENABLE_PRODUCTION_DEPLOY` для pin. Failed SHA
повторно не выпускается автоматически; не очищайте suppression/state во время
активной транзакции. Минимум active и previous known-good releases и все paths
из pending state сохраняются. После исправления продвигайте новый reviewed SHA,
снимайте pin и проверяйте первый unattended update. Не удаляйте pending state
вручную для обхода recovery.

При ротации сначала добавьте новый SSH public key с тем же forced command и
ограничениями, проверьте pinned host key из CI, переключите environment secret и
отзовите старый ключ. Repo read-only key меняйте отдельно. Для DB, OAuth и
storage credentials сначала проверьте новые credentials на staging, обновите
root-controlled env, перезапустите приложение и проверьте readiness/OAuth/media,
затем отзовите старые. Ротацию secret key/session policy согласуйте с требованием
совместимости rollback. Настройте внешнюю проверку HTTPS, expiry и alert routing
до включения unattended deploy; journald сам по себе не доставляет alert.

### Staging acceptance checklist

Зафиксируйте результаты и SHA каждого прогона; следующие проверки являются
требованиями до production, а не заявлением, что они уже выполнены:

1. Red CI/PR и ошибка любого required check не вызывают production deploy; только
   успешный push в protected `main` может передать полный SHA. Проверьте SSH
   host-key pin, forced command, отказ shell/forwarding и что production secrets
   отсутствуют в PR контексте.
2. Попробуйте устаревший SHA и SHA, который перестал быть tip `main`: сервер
   должен отказать до production mutation. Запустите одновременно два deploy и
   подтвердите сериализацию без отмены/перестановки заданий.
3. Прервите SSH после принятия systemd job: job обязан продолжиться, журналы и
   итоговое состояние должны быть доступны оператору. Инъецируйте ошибку fetch,
   candidate check/collectstatic, backup, pending migration policy и migrate;
   candidate не становится active. При DB partial migration проверьте live app
   и alert, не делая автоматический restore.
4. Прервите процесс в окне переключения active symlink и перезагрузите VM;
   подтвердите recovery до Gunicorn startup, точный сохранённый SHA и HTTPS
   readiness. Отдельно протестируйте recovery во время работающего хоста.
5. Заставьте post-switch HTTPS smoke провалиться: job обязан завершиться ошибкой,
   вернуть точный previous SHA, перезапустить и проверить его. Смоделируйте
   отсутствие previous release и отказ rollback: приложение не должно выдавать
   ложный успех, оператор получает alert. Проверьте ручной rollback и что он не
   удаляет новые DB writes/uploads.
6. На предыдущей схеме БД примените только явно allowlisted совместимую миграцию
   и проверьте работу старой и новой версий после неё. Непомеченная, destructive
   или incompatible миграция должна быть отклонена; разверните её только по
   отдельному maintenance/recovery плану.
7. Проверяйте валидный сертификат, hostname validation, renewal dry-run и hook;
   HTTPS smoke должен подтвердить точный commit, DB-backed home и байты
   известного static asset без redirect/cache. Проверьте readiness отказ при
   недоступной БД, отказ readiness с внешнего адреса, 404 для `/media/`,
   отсутствие query string и signed URL в access/error/journal logs.
8. В staging отдельно проверьте реальный Google OAuth callback, приватные
   загрузки/авторизацию скачивания, upload близкий к 200 MiB и отказ больше
   лимита. Перед production проверьте backup restore вместе с соответствующей
   версией объектов в отдельном rehearsal, не на рабочей базе.
