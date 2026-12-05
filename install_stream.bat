@echo off
setlocal
rem 映像配信 (PC の画面をスマホに映す機能) に必要なライブラリをインストールします.
cd /d "%~dp0"

set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY python3 -c "import sys" >nul 2>nul && set "PY=python3"
if not defined PY (
  echo [エラー] Python が見つかりません。先に Python をインストールしてください。
  pause
  exit /b 1
)

echo [1/2] 必須ライブラリ (mss, Pillow) をインストールします...
%PY% -m pip install --upgrade mss Pillow
if errorlevel 1 (
  echo.
  echo [エラー] インストールに失敗しました。上のメッセージを確認してください。
  echo   インターネットに接続されているか確認してください。
  pause
  exit /b 1
)

echo.
echo [2/2] 高速化ライブラリ (dxcam, simplejpeg, av) をインストールします...
%PY% -m pip install --upgrade numpy simplejpeg dxcam av
if errorlevel 1 (
  echo.
  echo [注意] 高速化ライブラリは入りませんでした。映像配信は使えますが少し重くなります。
)

echo.
echo 完了しました。start.bat を実行するとスマホに PC の映像が映ります。
pause
