@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Register GitLab Runner

echo ======================================================
echo   Регистрация GitLab Runner
echo ======================================================
echo.
echo 1. Открой http://localhost:8929
echo 2. Войди как root
echo 3. Admin Area (иконка гаечного ключа) -^> CI/CD -^> Runners
echo    ИЛИ в проекте: Settings -^> CI/CD -^> Runners -^> New project runner
echo 4. Создай runner, скопируй registration token
echo.
set /p TOKEN=Вставь token сюда: 
if "%TOKEN%"=="" (
  echo [!] Token пустой
  pause
  exit /b 1
)

echo.
echo [..] Регистрирую runner...
docker exec -i albion-gitlab-runner gitlab-runner register ^
  --non-interactive ^
  --url "http://host.docker.internal:8929" ^
  --token "%TOKEN%" ^
  --executor "docker" ^
  --docker-image "python:3.12-slim" ^
  --docker-privileged=false ^
  --docker-volumes "/var/run/docker.sock:/var/run/docker.sock" ^
  --docker-network-mode "bridge" ^
  --name "local-docker-runner"

if errorlevel 1 (
  echo.
  echo [!] Регистрация не удалась.
  echo     Нужен token вида glrt-... со страницы Create runner (не старый registration token).
  pause
  exit /b 1
)

echo.
echo [OK] Runner зарегистрирован. Перезапускаю...
docker restart albion-gitlab-runner
echo [OK] Готово. Проверь в GitLab: Runners должен быть Online (зелёный).
pause
