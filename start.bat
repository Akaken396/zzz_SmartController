@echo off
setlocal
rem ZZZ Smart Controller 起動スクリプト (Windows)
rem ゲームが管理者権限で動いているため, 管理者でなければ自動で管理者として起動し直します.
cd /d "%~dp0"
set "ZZZ_BAT=%~f0"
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

rem ---- 管理者権限の確認 (無ければ管理者として起動し直す) ----------
net session >nul 2>nul
if errorlevel 1 (
  echo 管理者として起動し直します。「このアプリがデバイスに変更を加えることを許可しますか？」で「はい」を押してください。
  powershell -NoProfile -Command "Start-Process -FilePath $env:ZZZ_BAT -Verb RunAs"
  if errorlevel 1 (
    echo.
    echo [注意] 管理者として起動できませんでした。このまま続けますが, ゲームに操作が届かない可能性があります。
    echo.
    goto run
  )
  exit /b 0
)

:run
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
