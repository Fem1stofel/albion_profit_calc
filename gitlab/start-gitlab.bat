@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Local GitLab for Albion Profit Calculator
set "LOG=%~dp0start-gitlab.log"

echo ====================================================== > "%LOG%"
echo   Local GitLab CI/CD  %DATE% %TIME% >> "%LOG%"
echo ====================================================== >> "%LOG%"

echo ======================================================
echo   Локальный GitLab CI/CD
echo ======================================================
echo.
echo Лог: %LOG%
echo.

where docker >nul 2>&1
if errorlevel 1 (
  echo [!] Docker не найден. Установи Docker Desktop.
  echo [!] Docker не найден. >> "%LOG%"
  pause
  exit /b 1
)

echo [..] Проверяю Docker...
echo [..] Проверяю Docker... >> "%LOG%"
docker info >nul 2>&1
if errorlevel 1 (
  echo [..] Docker не запущен. Пробую открыть Docker Desktop...
  echo [..] Стартую Docker Desktop... >> "%LOG%"
  if exist "%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe" (
    start "" "%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe"
  ) else if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
    start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
  )
  echo [..] Жду готовности Docker (до ~2 мин)...
  set /a _i=0
  :wait_docker
  timeout /t 3 /nobreak >nul
  docker info >nul 2>&1
  if not errorlevel 1 goto docker_ok
  set /a _i+=1
  echo     ...Docker ещё не готов (%_i%/40)
  if %_i% geq 40 (
    echo [!] Docker так и не поднялся. Открой Docker Desktop, дождись зелёного статуса и запусти батник снова.
    echo [!] Docker timeout >> "%LOG%"
    pause
    exit /b 1
  )
  goto wait_docker
)

:docker_ok
echo [OK] Docker готов.
echo [OK] Docker готов. >> "%LOG%"
echo [..] Поднимаю GitLab + Runner (первый раз качает образы — долго, окно НЕ закрывай)...
echo [..] docker compose up -d >> "%LOG%"
docker compose up -d >> "%LOG%" 2>&1
if errorlevel 1 (
  echo [!] Ошибка docker compose up — смотри start-gitlab.log
  type "%LOG%"
  pause
  exit /b 1
)

echo.
echo [..] Жду GitLab на http://localhost:8929 (первый старт 3–10 мин)...
set /a _j=0
:wait_gitlab
timeout /t 10 /nobreak >nul
curl -fsS http://localhost:8929/users/sign_in >nul 2>&1
if not errorlevel 1 goto gitlab_ok
set /a _j+=1
if %_j% geq 60 (
  echo [!] GitLab ещё не ответил. Логи:
  docker compose logs --tail 40 gitlab
  echo [!] GitLab timeout >> "%LOG%"
  pause
  exit /b 1
)
echo     ...ещё ждём (%_j%/60)
goto wait_gitlab

:gitlab_ok
echo.
echo ======================================================
echo  [OK] GitLab готов
echo  URL:  http://localhost:8929
echo ======================================================
echo.
echo  Логин: root
echo  Пароль (начальный):
docker exec albion-gitlab grep "Password:" /etc/gitlab/initial_root_password 2>nul
echo.
echo  Дальше: создай проект -^> register-runner.bat -^> push-to-local-gitlab.bat -^> Build/Pipelines
echo [OK] GitLab ready >> "%LOG%"
start http://localhost:8929
pause
