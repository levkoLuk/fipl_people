# ФИПЛХАБ — учебная база ФИПЛ НГУ

Каталог учебных материалов по семестрам и дисциплинам для студентов ФИПЛ НГУ.
Гости могут искать, читать и скачивать материалы. Участники с аккаунтом
`@g.nsu.ru` могут предлагать материалы и их редакции, вести профиль,
комментировать и отправлять обращения. Команда проверяет публикации и отвечает
на обращения в Django Admin.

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
$env:DJANGO_MEDIA_ROOT = Join-Path $PWD.Path '.tmp/demo/media'
& $python manage.py migrate --noinput
& $python manage.py init_roles
& $python manage.py seed_demo
# Для показа кабинета без Google, если служебной записи ещё нет:
# & $python manage.py createsuperuser --email demo-admin@example.invalid
& $python manage.py runserver 127.0.0.1:8765
```

Откройте [127.0.0.1:8765](http://127.0.0.1:8765/). `seed_demo` добавляет
12 помеченных примеров по четырём дисциплинам и безопасен при повторном запуске.
Это демонстрационный набор; состав реального семестра определяется учебными
материалами из Хаба.

### Сценарий показа

1. Главная → «1 семестр · демо» → «Введение в языкознание» → «Лекции» →
   «Звук и фонема · демо». Скачайте файл с конспектом. Затем введите `ФОНЕМА`
   в поиске и выберите семестр и дисциплину. В разделе «Люди» находится
   демонстрационный открытый профиль редакции.
2. Откройте кабинет через «Войти → Служебный вход для команды» и используйте
   созданную при запуске служебную запись.
   В «Моих материалах» создайте черновик с текстом или файлом, подтвердите право
   на распространение и отправьте на проверку.
3. В [списке редакций Django Admin](http://127.0.0.1:8765/admin/content/articleversion/)
   выберите статус «Ожидает проверки», отметьте редакцию и выполните
   «Опубликовать выбранные редакции». Она появится в гостевом каталоге, а
   в кабинете автора — уведомление.

## Документация

* [Схема базы данных](docs/database-schema.md) — таблицы, поля, связи,
  ограничения, индексы, версионирование, модерация, роли.
* [Общая ER-диаграмма](docs/diagrams/database-overview.mmd) — 17 прикладных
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
  content/              Article, ArticleVersion, FileAttachment, Comment, services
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
| `DJANGO_MEDIA_ROOT` | каталог аватаров и вложений | `<проект>/media` |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | подключение к PostgreSQL | `fiplpeople`, `fiplpeople`, пусто, `127.0.0.1`, `5432` |
| `POSTGRES_SSLMODE` | режим SSL | `prefer` |
| `MAX_ATTACHMENT_SIZE_BYTES` | предел размера файла | 209715200 |
| `ALLOWED_EMAIL_DOMAIN` | домен Google-аккаунтов | `g.nsu.ru` |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | данные OAuth-клиента Google | пусто |
| `DJANGO_ENV_FILE` | путь к файлу `.env` | `<проект>/.env` |

Путь к загруженному файлу доступен в настройках как `LOADED_ENV_FILE`
(`None`, если файла нет).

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

### Вход через Google

В Google Cloud Console создайте OAuth-клиент типа **Web application**.
Добавьте точный URI перенаправления: для демо
`http://127.0.0.1:8765/account/google/callback/`, для рабочего домена, например,
`https://fiplpeople.ru/account/google/callback/`. Укажите полученные ID и секрет
в окружении или локальном `.env`. Если приложение Google в режиме тестирования,
добавьте аккаунты участников показа в список тестовых пользователей.

Первый вход нового участника создаёт аккаунт с ролью `USER` без ручного
одобрения. Для сотрудника после первого входа назначьте `MODERATOR` или `ADMIN`
в разделе «Пользователи» панели. Для доступа к `/admin/` суперпользователь также
включает флаг `is_staff` («Статус персонала»).

Ветка `google-and-account-management` использует старый адрес
`/accounts/google/callback/` и ручное одобрение новых Google-аккаунтов
(`is_approved`). Если используете её OAuth-клиент, добавьте новый URI из этого
раздела. Миграции учётных записей у веток различаются: для запуска этой версии
используйте отдельную базу; перенос существующих пользователей и материалов
требует отдельной миграции данных.

## Команды

```bash
python manage.py check                        # проверка конфигурации
python manage.py makemigrations --check --dry-run
python manage.py migrate                      # применить миграции
python manage.py init_roles                   # синхронизировать роли и права
python manage.py createsuperuser              # администратор для входа в панель
python manage.py test                         # автотесты (PostgreSQL)
DJANGO_DB_ENGINE=sqlite python manage.py test # автотесты на SQLite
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
* нормализацию email и загрузку `.env`;
* «только просмотр» для журналов модерации и аудита.

## Административная панель

`/admin/` — управление каталогом, материалами, комментариями, жалобами,
обращениями и ролями.

Для входа по паролю откройте `/admin/` или выберите на сайте «Войти» →
«Служебный вход для команды»: второй путь после входа открывает личный кабинет.
Из панели кнопка «Открыть сайт» возвращает на главную с той же сессией. Чтобы
вернуться, выберите «Кабинет» → «Администрирование».

* статьи удаляются мягко (действия «Пометить как удалённые» / «Восстановить»);
* `ModerationEvent` и `AuditLog` доступны только для просмотра;
* статус редакции и комментария меняется действиями «Опубликовать»,
  «Отклонить», «Вернуть на исправление», «Скрыть»;
* `is_staff`, `is_superuser`, состав групп и чужие пароли может изменять только
   суперпользователь; обычный администратор назначает роли USER / MODERATOR /
   ADMIN, блокирует пользователей и управляет каталогом.

## Доступ для команды

**Отдельная копия демо для каждого.** Клонируйте ветку и выполните шаги из
[раздела «Запуск демо на Windows»](#запуск-демо-на-windows) из каталога `fipl_people`:

```sh
git clone --branch fiplhub-demo --single-branch https://github.com/levkoLuk/fipl_people.git
cd fipl_people
```

У каждого будут своя база, вложения и служебная запись. Адрес `127.0.0.1:8765`
открывает сервер на том компьютере, где запущена копия. В Git хранятся код и
команда создания примеров; `.env`, локальная база и созданные при запуске
вложения находятся на машине, где запущен сайт.

**Короткий просмотр по локальной сети.** Для показа гостевого каталога в одной
сети добавьте IPv4 компьютера с демо в `DJANGO_ALLOWED_HOSTS` и запустите
`runserver <этот-IPv4>:8765` вместо `runserver 127.0.0.1:8765`. Коллеги открывают
`http://<этот-IPv4>:8765/`; входящие подключения на порт 8765 должны быть
разрешены для этой сети.

**Один общий каталог и очередь модерации.** Разверните сайт на одном хосте с
HTTPS и общей PostgreSQL, с постоянным каталогом для загруженных файлов
(см. следующий раздел). Отправьте коллегам ссылку `https://<домен>/admin/`.
Для каждого сотрудника суперпользователь создаёт отдельную запись с паролем
или использует запись после её первого входа через Google. В разделе
«Пользователи» включает «Статус персонала» и добавляет группу `ADMIN` или
`MODERATOR`. Коллега с Google-аккаунтом сначала входит на самом сайте, затем
открывает административную панель из кабинета.

## Подготовка рабочей версии к сдаче

* Для одного полного семестра соберите список дисциплин и исходные файлы или
  выгрузку обсуждений Хаба. Создайте семестр, дисциплины и связи между ними в
  `/admin/`. Загрузите материалы через «Мои материалы», распределите их по
  типам и опубликуйте. Проверьте полноту по исходному списку и скачивание у гостя.
* На рабочем сервере используйте чистую PostgreSQL и отдельный `DJANGO_MEDIA_ROOT`.
  Задайте `DJANGO_DEBUG=false`, `DJANGO_SECRET_KEY`, рабочие `DJANGO_ALLOWED_HOSTS`,
  `DJANGO_CSRF_TRUSTED_ORIGINS` (с `https://`) и данные Google. Выполните `migrate`,
  `init_roles`, `collectstatic --noinput` и `check --deploy`.
* Запускайте `config.wsgi:application` через WSGI-сервер за HTTPS-прокси. Прокси
  должен выставлять `X-Forwarded-Proto` и раздавать собранную статику; файлы из
  `DJANGO_MEDIA_ROOT` доступны через маршруты Django с проверкой прав. Проверяйте
  восстановление базы и вложений из резервных копий.
