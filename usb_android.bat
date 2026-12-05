@echo off
setlocal
rem Android スマホを USB ケーブルで接続して使うための設定 (adb reverse).
rem 使い方は README.md の「USB で接続する (Android)」を見てください.
cd /d "%~dp0"
set "PORT=8765"

set "ADB="
if exist "platform-tools\adb.exe" set "ADB=platform-tools\adb.exe"
if not defined ADB where adb >nul 2>nul && set "ADB=adb"
if not defined ADB (
  echo [エラー] adb が見つかりません。
  echo   1. https://developer.android.com/tools/releases/platform-tools から
  echo      「SDK Platform-Tools for Windows」をダウンロード
  echo   2. 展開してできた platform-tools フォルダを, このファイルと同じ場所に置く
  echo   3. もう一度このファイルを実行
  pause
  exit /b 1
)

echo スマホを確認しています...
"%ADB%" start-server >nul 2>nul
"%ADB%" wait-for-device
"%ADB%" reverse tcp:%PORT% tcp:%PORT%
if errorlevel 1 (
  echo.
  echo [エラー] 設定できませんでした。
  echo   - スマホの「開発者向けオプション」で「USB デバッグ」をオンにしてください
  echo   - スマホに「USB デバッグを許可しますか？」と出たら「許可」してください
  echo   - ケーブルがデータ通信に対応しているか確認してください
  pause
  exit /b 1
)

echo.
echo 設定できました。
echo スマホのブラウザで, サーバーの画面に表示された
echo   http://localhost:%PORT%/?token=...
echo を開いてください (start.bat も起動しておいてください)。
echo ケーブルを抜き差ししたら, もう一度このファイルを実行してください。
pause
