# Локальный GitLab для демонстрации CI/CD

## Быстрый старт

1. Запусти **Docker Desktop**
2. Запусти `start-gitlab.bat`
3. Открой http://localhost:8929  
   - логин: `root`  
   - пароль: покажет bat (или `/etc/gitlab/initial_root_password` в контейнере)
4. Создай **blank project** `albion-profit-calculator` (без README)
5. Запусти `register-runner.bat` (вставь token из Settings → CI/CD → Runners)
6. Запусти `push-to-local-gitlab.bat`
7. В проекте открой **Build → Pipelines** — должен пойти job `test`

## Остановка

```bat
cd gitlab
docker compose down
```

Данные GitLab сохраняются в Docker volumes (после `down` не пропадают).  
Полная очистка: `docker compose down -v`

## Что показать преподу

1. Браузер: http://localhost:8929
2. Файл `.gitlab-ci.yml` в корне проекта
3. Зелёный pipeline + лог job `test` (Postgres → pytest → smoke)
4. Вкладка Tests у job (JUnit)

## Порты

| Сервис | Порт |
|--------|------|
| GitLab UI | http://localhost:8929 |
| Git SSH  | localhost:2224 |

## Требования

- Docker Desktop с ≥6–8 GB RAM для GitLab CE
- Первый запуск: скачивание образов + инициализация 5–15 минут
