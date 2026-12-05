@echo off
rem ZZZ Smart Controller 起動スクリプト (Windows)
rem ゲームが管理者権限で動いている場合は, このファイルを右クリック →「管理者として実行」してください.
chcp 65001 > nul
cd /d "%~dp0"
if not exist .venv (
  echo 初回セットアップ中...
  py -3 -m venv .venv || python -m venv .venv
  call .venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
) else (
  call .venv\Scripts\activate.bat
)
python server\zzz_controller.py %*
pause
