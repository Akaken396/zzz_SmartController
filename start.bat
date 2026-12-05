@echo off
setlocal
rem ZZZ Smart Controller 起動スクリプト (Windows)
rem ゲームが管理者権限で動いているため, このファイルは右クリック →「管理者として実行」してください.
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

rem ---- Python を探す ----------------------------------------------
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY python3 -c "import sys" >nul 2>nul && set "PY=python3"
if not defined PY (
  echo.
  echo [エラー] Python が見つかりません。
  echo   https://www.python.org/downloads/ から Python をインストールしてください。
  echo   インストール画面の最初で「Add python.exe to PATH」に必ずチェックを入れてください。
  echo   インストール後, このファイルをもう一度実行してください。
  echo.
  pause
  exit /b 1
)

rem ---- 管理者権限の確認 ---------------------------------------------
net session >nul 2>nul
if errorlevel 1 (
  echo [注意] 管理者として実行されていません。
  echo   ゲームに入力が届かない場合は, start.bat を右クリック →「管理者として実行」してください。
  echo.
)

echo 使用する Python:
%PY% --version
echo.

%PY% server\zzz_controller.py %*
if errorlevel 1 (
  echo.
  echo [エラー] サーバーが異常終了しました。上に表示されたメッセージを確認してください。
  echo   解決しない場合は, このウィンドウの内容をそのまま伝えてください。
)
echo.
pause
