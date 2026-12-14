@echo off
chcp 65001 >nul
cd /d "%~dp0.."
title Push project to local GitLab

echo ======================================================
echo   Push проекта в локальный GitLab
echo ======================================================
echo.
echo Создай пустой проект в GitLab (без README):
echo   http://localhost:8929  -^> New project -^> Create blank project
echo   Имя: albion-profit-calculator
echo.
set /p GLUSER=Имя пользователя GitLab (для root обычно root или твой username): 
if "%GLUSER%"=="" set GLUSER=root
set /p PROJ=Имя проекта [albion-profit-calculator]: 
if "%PROJ%"=="" set PROJ=albion-profit-calculator

set REMOTE=http://localhost:8929/%GLUSER%/%PROJ%.git
echo.
echo Remote: %REMOTE%
echo.

rem Git Credential Manager блокирует plain HTTP к GitLab — разрешаем только localhost
git config --global credential.http://localhost:8929.allowUnsafeHttpBasicAuth true

git remote remove gitlab-local 2>nul
git remote add gitlab-local %REMOTE%

echo [..] Если git попросит логин/пароль:
echo     user: root
echo     pass: пароль из initial_root_password / тот что задал
echo.

git push -u gitlab-local HEAD:main
if errorlevel 1 (
  echo.
  echo [!] Push не удался. Проверь что проект создан и GitLab открыт.
  pause
  exit /b 1
)

echo.
echo [OK] Код запушен.
echo Открой проект -^> Build -^> Pipelines
start http://localhost:8929/%GLUSER%/%PROJ%/-/pipelines
pause
