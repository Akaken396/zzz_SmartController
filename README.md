# ZZZ Smart Controller

PC 版『ゼンレスゾーンゼロ』を、**スマホ版のようなタッチ操作**で遊ぶためのツールです。
PC でサーバーを起動し、同じ Wi-Fi に接続したスマートフォンのブラウザで画面を開くとコントローラーになります。
スマホにアプリをインストールする必要はありません。

```
[スマホのブラウザ] --(Wi-Fi / WebSocket)--> [PC のサーバー] --(キーボード・マウス or 仮想パッド)--> [ZZZ]
```

> 非公式のファンメイドツールです。ゲームのファイルやメモリには一切触れず、OS の標準入力 (SendInput) か
> 仮想コントローラーとして入力を送るだけです。

## 画面構成 (スマホ版ライク)

| 場所 | 操作 |
|---|---|
| 左半分 | 移動スティック (触れた位置に出現・8 方向 / パッドならアナログ) |
| 右半分の何もない所 | ドラッグでカメラ回転 |
| 大きな丸ボタン | 通常攻撃 (長押し可) |
| 回避 / 特殊 / 終結 | 回避・特殊スキル・終結スキル |
| ⇤ / ⇥ | 前 / 次のキャラへ交代 (支援もこれで発動) |
| ◎ / F | ロックオン / 調べる |
| 左上 | メニュー・マップ (「歩く」「追加1/2」は編集画面で表示可) |
| 上部の ⚙ | **レイアウト編集**: ボタンをドラッグで移動、サイズ・表示・不透明度・カメラ感度などを変更 (スマホに保存) |
| 上部の ⛶ | 全画面 + 横向き固定 (Android Chrome) |

複数の指で同時に操作できます (移動しながら攻撃、攻撃しながらカメラ操作など)。

## セットアップ (Windows)

1. [Python 3.10 以上](https://www.python.org/downloads/) をインストール (「Add python.exe to PATH」にチェック)
2. このリポジトリをダウンロードして展開
3. `start.bat` を **右クリック →「管理者として実行」**
   - 初回は自動で仮想環境を作り依存パッケージを入れます
   - ZZZ は管理者権限で動いているため、サーバーも管理者で実行しないと入力が届きません
4. 表示された URL (`http://192.168.x.x:8765/?token=...`) をスマホで開く (QR コードも表示されます)
   - 初回は Windows ファイアウォールの許可ダイアログで「プライベートネットワーク」を許可
5. ZZZ のウィンドウをクリックしてアクティブにして遊ぶ

手動で起動する場合:

```bash
pip install -r requirements.txt
```

```bash
python server/zzz_controller.py
```

### スマホ側のおすすめ

- **Android (Chrome)**: ⛶ ボタンで全画面化。メニューの「ホーム画面に追加」でアプリのように起動できます
- **iPhone (Safari)**: 全画面 API が使えないため、共有 →「ホーム画面に追加」してから起動すると全画面になります
- 画面の自動回転をオンにして横向きで使ってください

## 設定 (`config.json`)

| 項目 | 説明 |
|---|---|
| `backend` | `keyboard` (既定・ドライバ不要) / `gamepad` (仮想 Xbox コントローラー) / `dummy` (入力を送らず確認だけ) |
| `port` | 待ち受けポート (既定 8765) |
| `require_token` / `token` | 接続用トークン。空なら起動ごとにランダム生成。固定したい場合は文字列を入れる |
| `camera.mouse_sensitivity` | ドラッグ 1px あたりのマウス移動量 (keyboard 時) |
| `camera.stick_sensitivity` | ドラッグ速度→右スティック倒し量の係数 (gamepad 時) |
| `camera.invert_y` | カメラ上下反転 |
| `keyboard.actions` | ボタン → キーの割り当て |
| `gamepad.actions` | ボタン → パッドボタンの割り当て |

スマホ側のカメラ感度 (⚙ 内) はこれに掛け算されます。

### キー割り当ての既定値

ゲーム内のキー設定を変えている場合や、既定値が合わない場合は `config.json` を書き換えてください。

| アクション | keyboard | gamepad |
|---|---|---|
| 移動 | W A S D | 左スティック |
| カメラ | マウス移動 | 右スティック |
| attack (通常攻撃) | `mouse_left` | X |
| dodge (回避) | `shift` | A |
| special (特殊スキル) | `e` | Y |
| ultimate (終結スキル) | `q` | RT |
| switch_next / switch_prev | `space` / `c` | RB / LB |
| interact (調べる) | `f` | B |
| lock_on | `mouse_middle` | RS |
| menu / map | `esc` / `m` | START / BACK |

※ gamepad の割り当ては暫定です。ゲーム内のコントローラー設定画面で確認して合わせてください。

使えるキー名: `a`〜`z`, `0`〜`9`, `f1`〜`f12`, `space`, `shift`, `ctrl`, `alt`, `tab`, `esc`, `enter`,
`up`/`down`/`left`/`right`, `mouse_left`/`mouse_right`/`mouse_middle`/`mouse_x1`/`mouse_x2`, `wheel_up`/`wheel_down`。
パッド: `A B X Y LB RB LT RT LS RS START BACK UP DOWN LEFT RIGHT`。

### 仮想コントローラーモード

```bash
pip install vgamepad
```

(ViGEmBus ドライバのインストーラーが起動します) その後 `config.json` の `backend` を `gamepad` にします。
スティックがアナログになり、ゲーム内のボタン表示もパッド用になります。

## トラブルシューティング

- **スマホから開けない**: PC とスマホが同じ Wi-Fi か、ファイアウォールでポート 8765 が許可されているか確認。
  ゲストネットワークや「AP アイソレーション」が有効なルーターでは端末同士が通信できません
- **ボタンを押しても反応しない**: サーバーを管理者として実行しているか / ZZZ のウィンドウがアクティブか確認。
  ログに `SendInput failed` が出ていれば権限不足です
- **カメラが速すぎる / 遅すぎる**: ⚙ のカメラ感度、または `camera.mouse_sensitivity` を調整
- **キーが押しっぱなしになった**: 通信が 1.5 秒途絶えるか、スマホの画面を閉じると自動で全て離します
- **動作確認だけしたい**: `python server/zzz_controller.py --backend dummy -v` で受信した操作がログに表示されます

## 構成

```
server/zzz_controller.py  サーバー本体 (HTTP + WebSocket)
server/backends.py        入力バックエンド (SendInput / vgamepad / dummy)
web/                      スマホ用コントローラー画面 (HTML/CSS/JS)
config.json               設定
start.bat                 Windows 用起動スクリプト
```

## セキュリティ

同じネットワーク上の誰でもアクセスできないよう、URL に含まれるトークンが一致する接続だけを受け付けます。
公共の Wi-Fi では使わないでください。
