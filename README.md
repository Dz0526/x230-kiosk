# X230 ホーム

ThinkPad X230のGentooで、標準のCageまたはロック対応のSwayからChromeを起動します。画面いっぱいにブラウザを表示し、タブ、アドレスバー、戻るボタンを使えます。ホームの背景とアイコンは端末内に置いてあります。

## 自動起動とLAN更新

一度設定すると、電源を入れたときにTTY1で `dev` に自動ログインしてホームを開きます。Gentooの起動メッセージは残ります。**本体を操作できる人は、パスワードなしでブラウザのログイン済みアカウントも使えます。** 個人専用の端末で使ってください。

前提はOpenRCとSysVinitのGentoo、既にCageとChromeを手動起動できるBashユーザー `dev`、Python 3.11以降です。未設定の場合は下記「1」〜「3」で手動起動を確認してから進みます。SSHやX230用のGitHub認証情報は不要です。

### メインPCで配信を用意する

Omarchyでこのリポジトリを `~/Work/x230-kiosk` に置きます。別の場所なら `deploy/x230-publisher.service` の `WorkingDirectory` を合わせます。Python 3、Git、Node.js、OpenSSL 3を使用します。LANのIPv4アドレスはDHCP予約などで固定します。

```sh
cd ~/Work/x230-kiosk
python3 -B deploy/desktop.py init 192.168.11.11/24
install -Dm644 deploy/x230-publisher.service ~/.config/systemd/user/x230-publisher.service
systemctl --user daemon-reload
systemctl --user enable --now x230-publisher.service
```

`init` は初回のみ実行します。現在の作業ツリーからホームの初版を、ローカルの `main` から本体用ファイルを作り、初期設定用URLとSHA-256を表示します。URLは24時間有効です。再発行するときは `python3 -B deploy/desktop.py setup` を使います。旧URLは無効になります。設定用ファイルには更新先が入るので公開しないでください。

配信サービスはメインPCのユーザーセッションで動き、指定したLANのアドレスとサブネットに限定します。TCP 53317番を使います。LocalSendなどが同じポートを使うときは `systemctl --user stop x230-publisher` で一時停止し、利用後に `systemctl --user start x230-publisher` で再開できます。鍵と配信データは `~/.local/share/x230-publisher/` にあります。秘密鍵をX230にコピーする必要はありません。

### X230で一度だけ設定する

作業を保存し、コンソールからrootで実行します。初回は自己署名証明書のため、以下の `URL` にメインPCに表示されたHTTPSのURLを指定し、**展開前に必ずメインPCのSHA-256と全桁照合**してください。

```sh
cd /root
wget --no-check-certificate -O setup.tgz URL
sha256sum setup.tgz
```

一致した場合だけ次へ進みます。

```sh
tar --no-same-owner -xzf setup.tgz && sh x230-setup/install.sh
```

`Ready.` が出たら `reboot` します。自動起動用のファイルは `/usr/local/lib/x230-kiosk/` に置きます。既存の `/opt/x230-kiosk` とChromeプロファイルは残します。

- [OpenRCの標準的なinittab](https://github.com/OpenRC/openrc/blob/master/support/sysvinit/inittab) を想定しています。インストーラーはTTY1と復旧用TTY2の設定を確認して、初回の `/etc/inittab` を `/usr/local/lib/x230-kiosk/inittab.original` に保存します。対応していない構成では書き換えを中止します。
- 通常起動時だけ、TTY1の [agetty](https://man7.org/linux/man-pages/man8/agetty.8.html) に `--autologin dev` を渡します。`/etc/profile.d/zz-x230-kiosk.sh` がTTY1の `dev` でのみセッションを起動します。Chrome終了時は通常のログイン画面に戻り、TTY1で再度 `dev` にログインすると再開します。
- **コンソールは `Ctrl+Alt+F2`** です。ホームに戻るときは `Alt+F1` を押します。自動ログインをやめるときはTTY2でrootになり、`/usr/local/lib/x230-kiosk/install.sh disable` を実行してから再起動します。TTY1の変更を元に戻し、専用のログインフックを削除します。

### クイック設定・画面ロック・Wi-Fi

ホームの時計か、右上のスライダーのアイコンを押します。電池、明るさ、音量、ミュート、壁紙、表示モード、更新、電源をまとめて操作できます。既存の明るさや電源の機能にはそれぞれの初回設定が必要です。戻る矢印と `Esc` で一つ前に戻れます。

**初回だけ、以下の順で設定します。**

1. メインPCと同じLANにつなぎ、ホームの更新メニューで「今すぐ確認」を押します。本体設定の自動更新に登録済みなら、ホームと本体設定の受信が終わってから作業を保存して再起動します。Cageのままでも更新後はWi-Fiの状態や音量を確認できます。
2. X230で `Ctrl+Alt+F2` を押し、`dev` とパスワードでログインできることを確認して `exit` します。パスワード未設定なら先にrootで `passwd dev` を使います。パスワードはX230に直接入力します。
3. TTY2でrootになり、以下を実行します。本体設定の自動更新に未登録の場合は、下記のセットアップ版を使います。

```sh
cd /usr/local/lib/x230-kiosk
sh install.sh desktop
```

未登録の場合はメインPCで `python3 -B deploy/desktop.py setup` を実行し、X230のrootで次の `URL` を表示されたURLに置き換えます。先にホームを更新しておきます。

```sh
cd /root
wget --ca-certificate=/usr/local/lib/x230-kiosk/server.crt -O desktop.tgz URL &&
  tar --no-same-owner -xzf desktop.tgz &&
  sh x230-setup/install.sh desktop
```

不足していればPortageで [Sway](https://packages.gentoo.org/packages/gui-wm/sway)、[swaylock（PAM有効）](https://packages.gentoo.org/packages/gui-apps/swaylock)、[foot](https://packages.gentoo.org/packages/gui-terms/foot)、alsa-utilsの導入を確認します。`Desktop enabled.` が出たら、作業を保存して再起動します。既存のChromeプロファイルは引き継ぎます。新しいsudo権限は追加しません。

古いインストーラーで `gui-apps/foot` が見つからない場合は、[Gentooのカテゴリ移動](https://github.com/gentoo/gentoo/blob/master/profiles/updates/4Q-2026)に対応した本体設定を受信し、再起動してから `sh /usr/local/lib/x230-kiosk/install.sh desktop` を再実行します。修正版はX230のリポジトリに合わせて `gui-terms/foot` と旧カテゴリを選び分けます。

- **画面ロック** はクイック設定の「画面ロック」か `Super+L`（Windowsキー＋L）です。紫の画面で **devのパスワードを入力してEnter** を押します。最初に手動で解除を試してください。タブを閉じても解除できません。ChromeとAndroidは `Alt+Tab` で切り替えます。
- **蓋を閉じたとき** は下記の `x230-lid` 導入済みの場合に限り、[swaylockのロック完了通知](https://man.archlinux.org/man/swaylock.1)を受け取ってからスリープします。閉じてもロックを確認できない場合や、Chrome終了後でセッションがない場合はスリープを見送ります。バッグに入れる前にスリープを確認してください。ロック対象はTTY1のSwayセッションです。TTY2などのコンソールはログアウトしておきます。**再起動後の自動ログインはそのまま**です。
- **Wi-Fi** は接続中のSSID、電波強度、暗号化方式を表示します。「再検索」で周辺を探し、接続先を押します。必要なパスワードは [nmcli](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/nmcli.html) の別ウィンドウで入力します。ブラウザやメインPCには渡しません。「詳細設定」は既存の `nmtui` を開きます。接続後は「再検索」で確認します。Wi-FiをオフにするとLAN配信やSSHも切れます。操作できないときは `dev` で `nmcli general permissions` を確認してください。権限設定を自動で緩めることはありません。
- **音量** はPipeWireの `wpctl` が使える場合は既定出力、それ以外はALSAのMasterを操作します。Swayでは本体の音量＋・−とミュートキーも使えます。音量が「—」のときは `dev` で `wpctl get-volume @DEFAULT_AUDIO_SINK@` または `amixer sget Master` を確認します。
- **元に戻す** には、TTY2のrootから `sh /usr/local/lib/x230-kiosk/install.sh disable-desktop` を実行して再起動します。Cageに戻り、ロックも無効になります。パッケージとChromeのデータは残ります。

### Androidアプリ（Waydroid、実機検証前）

Androidは追加機能です。ホームや本体の更新だけではインストールしません。Swayでの画面ロックとWi-Fiを確認した後、まずTTY2のrootで次を実行します。診断だけで設定は変わりません。

```sh
cd /usr/local/lib/x230-kiosk
sh install.sh android-check
```

[Gentoo GURUのWaydroid](https://gitweb.gentoo.org/repo/proj/guru.git/tree/app-containers/waydroid) を想定しています。Android Binder IPC、binderfs、memfd、PSI、nftablesなどのカーネル機能、LXCや音声サービスなどの依存関係とディスク空き容量を確認します。診断は主な項目の確認に限ります。Binderが未検出なら稼働中のカーネルとモジュールを先に確認します。カーネルの変更や再構築は行いません。

導入するときは、AC電源と安定したネットワークにつなぎ、同じディレクトリで次を実行します。

```sh
sh install.sh android
```

以前のインストーラーで `dev-python/gbinder` が `masked by: ~amd64 keyword` になった場合は、ホームの更新メニューで「今すぐ確認」を押します。「本体設定」に「再起動で反映」と表示されたら再起動し、TTY2のrootで `sh /usr/local/lib/x230-kiosk/install.sh android` を再実行します。前回作成された `x230-waydroid` はそのまま使えます。

Waydroidが未導入の場合、インストーラーは次の設定を `/etc/portage/` に追加してから、`emerge --ask --getbinpkg` で導入内容を確認します。同名のファイルに別の設定があれば上書きせず停止します。インストールを中止しても追加した設定は残ります。

- `package.accept_keywords/x230-waydroid` で `app-containers/waydroid ~amd64` を許可します。`x230-waydroid-deps` でGURUの `dev-python/gbinder`、`dev-libs/gbinder`、`dev-libs/libglibutil` にも `~amd64` を許可します。
- `package.use/x230-waydroid` でGTK 3の `introspection wayland` とLXCに必要なlibcapの `static-libs` を有効にします。
- 音声サーバーとして使えるPipeWireもPulseAudioデーモンも未導入の場合だけ、`package.use/x230-waydroid-audio` でlibpulseの `X` とalsa-pluginsの `pulseaudio` を有効にします。

初期化されていなければ `waydroid init -s VANILLA` でGoogle Playなしのイメージを取得します。OpenRCの `waydroid` サービスを起動・自動起動に登録します。Androidのユーザーセッションはホームから必要なときだけ起動します。

1. rootからログアウトして `Alt+F1` で戻り、「クイック設定」→「Android」→「Android を開く」を押します。初回は少し待ち、`Alt+Tab` でChromeに戻って「再確認」を押します。
2. [Waydroidが対応するAPK](https://docs.waydro.id/usage/install-and-run-android-applications) を信頼できる配布元から `dev` の `~/Downloads` または `~/ダウンロード` に保存します。X230はx86_64です。ARM専用やGoogle Play開発者サービスが必要なアプリは動作しないことがあります。
3. Android起動中に「APK を追加」を押し、ファイル名と提供元を確認して「インストール」を押します。選択した通常ファイルだけをローカルのWaydroidへ渡します。リンクや選択後に差し替わったファイルは拒否します。インストールの成否は「再確認」またはAndroid内で確認します。
4. アプリ一覧から起動します。作業を保存して「停止」を2回押すとAndroidセッションを終了します。サービス自体の自動起動を戻すにはTTY2のrootで `sh /usr/local/lib/x230-kiosk/install.sh disable-android` を実行して再起動します。この設定で追加した自動起動だけが解除され、Androidのデータとパッケージは残ります。

### Webターミナルを使う

自動起動版のホーム右上から「ターミナル」→「X230」を選ぶと、新しいタブで本体の `dev` のシェルが開きます。ローカルではネット接続もSSHサーバーも不要です。**本体に触れる人は `dev` としてコマンドを実行できます。** 自動ログインと同じ信頼範囲です。端末を共有する場合は有効にしないでください。

初回だけ、メインPCで `python3 -B deploy/desktop.py setup` を実行します。X230で `Ctrl+Alt+F2` を押し、rootで次の `URL` を表示されたセットアップURLに置き換えて実行します。

```sh
cd /root
wget --ca-certificate=/usr/local/lib/x230-kiosk/server.crt -O terminal.tgz URL &&
  tar --no-same-owner -xzf terminal.tgz &&
  sh x230-setup/install.sh terminal
```

[ttyd](https://github.com/tsl0922/ttyd) と [tmux](https://github.com/tmux/tmux/wiki) が揃っていなければ、Portageがインストール内容を確認します。`ttyd` 未導入時は [Gentooの依存関係](https://github.com/gentoo/gentoo/tree/master/www-apps/ttyd) に合わせて `/etc/portage/package.accept_keywords/x230-terminal` に `www-apps/ttyd ~amd64`、`/etc/portage/package.use/x230-terminal` に `net-libs/libwebsockets libuv ssl` を追加します。同名・別内容のファイルがあれば停止します。パッケージの確認を中止した場合も、この設定は残ります。

`Terminal enabled.` を確認したら、rootからログアウトし、作業を保存して再起動するか、Chromeを終了してTTY1で `dev` にログインし直します。既に有効な明るさ機能も更新します。**OpenRCでttydを起動する必要はありません。**

- 接続先ごとにセッション番号1〜4を使えます。タブを閉じても作業は続き、ホームから同じ接続先と番号を選ぶと戻れます。複数タブで同じ番号を開くと同じ画面を共有します。シェルの終了は `exit` です。再起動でセッションは終了します。
- URLは一度だけ有効です。再読み込みやスリープ後に切断されたらホームから開き直します。TTY2の `dev` からも `tmux -L x230 ls`、`tmux -L x230 attach -t local-1` で確認、再接続できます。
- リモート接続は任意です。X230の `dev` の `~/.ssh/config` に `Host omarchy` または `Host macbook` を個別に書き、実際の `HostName` と `User` を設定します。SSHクライアントと明示した別名があるときだけ対応するボタンが有効になります。初回は接続先のホスト鍵を照合してください。ネットワーク切断時も作業を残す場合は接続先でもtmuxを使います。
- ターミナルは専用のログインキーでホームを確認し、30秒で失効する使い切りの起動リンクを発行します。接続には専用のCookieと一致するOriginが必要です。受付は `127.0.0.1` 限定です。ttydは必要なときだけ専用のUNIXソケットで起動します。sudo権限は追加しません。
- 無効にするには、必要な作業を保存し、rootで `/usr/local/lib/x230-kiosk/install.sh disable-terminal` を実行して再起動します。パッケージやPortage設定は残ります。

### 蓋を閉じたときだけスリープする

X230の蓋が開いた状態から閉じた状態に変わり、0.5秒後も閉じているときにスリープします。AC接続時もバッテリー使用時も同じです。標準のCage構成ではChromeを閉じているときやコンソールでも動きます。Sway構成では上記のロック完了が必要です。放置時間、電源ボタン、ブラウザからの操作はスリープの条件に含めません。蓋を閉じたまま起動・復帰した場合は、一度開いて再び閉じるまで待ちます。

メインPCで `python3 -B deploy/desktop.py setup` を実行します。X230で `Ctrl+Alt+F2` を押し、rootで次を実行します。`URL` は表示された新しいセットアップURLに置き換えます。

```sh
cd /root
wget --ca-certificate=/usr/local/lib/x230-kiosk/server.crt -O lid.tgz URL &&
  tar --no-same-owner -xzf lid.tgz &&
  sh x230-setup/install.sh lid
```

`Lid suspend enabled.` が出たら、その場で有効です。次回からはOpenRCが起動します。rootのコンソールでは `exit` でログアウトし、`Alt+F1` でホームに戻ります。初回は作業を保存してから蓋を閉じ、スリープに入ったことを確認してください。開いても復帰しなければ電源ボタンを短く押してください。**復帰時に画面はロックされません。**

自動更新版のホームは、復帰後に電源などのメニューがすぐ閉じてしまうのを防ぐため、操作が止まると一度だけ再読み込みします。ホームが非表示の間、検索欄にフォーカスや文字がある間、メニューを開いている間は保留します。[時計の進み方の差](https://developer.mozilla.org/en-US/docs/Web/API/Performance/now#ticking_during_sleep)で復帰を推定するため、時刻が大きく進む補正でも再読み込みすることがあります。症状が残る場合はホームで `Ctrl+R` を押してください。

サービスは専用の[蓋スイッチ](https://docs.kernel.org/firmware-guide/acpi/acpi-lid.html)だけを監視します。[Linuxのスリープ状態](https://docs.kernel.org/admin-guide/pm/sleep-states.html)はカーネルの `mem` 設定を使い、非対応なら `freeze` を使います。休止状態への切り替えや、既存の電源管理の変更は行いません。ほかに蓋を扱うサービスがある場合は二重に設定しないでください。

- 状態確認はrootで `rc-service x230-lid status`、センサーと対応モードの確認は `python3 -I /usr/local/lib/x230-kiosk/lid.py --check` です。確認だけではスリープしません。
- 機能を解除するにはrootで `/usr/local/lib/x230-kiosk/install.sh disable-lid` を実行します。サービスを停止し、自動起動と専用ファイルを削除します。

### 内蔵画面の明るさを変える

ホーム右上の太陽マークを押し、スライダー、左右の矢印キー、または「−」「＋」で調整します。変更は内蔵画面にすぐ反映され、ほかのタブに移っても有効です。`Esc` で閉じます。隣の白黒の丸でホームのライト・ダークを切り替えます。

初回はメインPCで `python3 -B deploy/desktop.py setup` を実行します。X230で `Ctrl+Alt+F2` を押し、rootで次の `URL` を表示されたアドレスに置き換えて実行します。

```sh
cd /root
wget --ca-certificate=/usr/local/lib/x230-kiosk/server.crt -O light.tgz URL &&
  tar --no-same-owner -xzf light.tgz &&
  sh x230-setup/install.sh brightness
```

`Brightness enabled.` が表示されたら、作業を保存して本体を再起動します。更新ボタンの設定も同時に行います。電源メニューの設定は維持されます。sudoの追加は不要です。

「バッテリー使用時に自動で暗くする」は初期状態ではオフです。オンにすると、電源を抜いたときやバッテリー駆動で起動したときに、35%を超える明るさだけを約35%に下げます。AC接続に戻すか設定をオフにすると元に戻ります。手動で変更した明るさはそのまま残します。給電状態はオンの間だけ約10秒ごとに確認します。設定は `dev` の次回ログインにも引き継ぎます。

- [Linuxのバックライト](https://docs.kernel.org/gpu/backlight.html)のうち `intel_backlight`、`acpi_video0`、`thinkpad_screen` の順で最初に見つかった機器を使います。ホームでは5〜100%に制限し、機器の段階に合わせて丸めます。設定画面を開いたときは値を読み取るだけです。
- [udevルール](https://man7.org/linux/man-pages/man7/udev.7.html)で対象機器の `brightness` 属性の所有者を `dev` にします。`dev` で動くほかのプログラムもこの属性に書き込めます。ホームからの変更は本体のTTY1が表示されているときだけ、ログインごとの専用キーで受け付けます。
- 調整できない場合は、X230で `ls -l /sys/class/backlight/*/brightness` を実行し、機器名と所有者を確認してください。解除はrootで `/usr/local/lib/x230-kiosk/install.sh disable-brightness` を実行して再起動します。

### バッテリー残量と充電状態

ホーム右上の電池マークに残量を表示します。充電中は緑の稲妻が付き、充電が完了すると「充電完了」に変わります。バッテリー使用中は残量20%以下でオレンジ、10%以下で赤になります。残量が分からない場合は「—%」と表示します。

LANでこの機能を受け取ったら、起動スクリプトの更新を反映するため、一度だけChromeを終了してTTY1で `dev` に再ログインするか、本体を再起動してください。追加のパッケージや電源権限は不要です。

自動起動版は `dev` の権限で [Linuxの電源情報](https://docs.kernel.org/power/power_supply_class.html) を読みます。`/sys/class/power_supply/BAT*` のうち、装着されていて残量を読み取れる最初のバッテリーを使用します。残量と状態は端末内でのみ扱います。本体とホームでそれぞれ10秒ごとに確認するため、表示まで約20秒かかる場合があります。ホームが非表示の間は、残量表示、時計、復帰検知、ホームの版確認のタイマーを止めます。手動起動版ではChromeから残量を取得できる場合に表示します。メインPCでは `bash tests/test_battery.sh` で模擬バッテリーを使った読み取りと終了時の後片付けを検証できます。

### 電池・電源、起動時間、Gentoo更新を有効にする

自動起動版の電池マークから「X230 システム」を開きます。初回はメインPCで `python3 -B deploy/desktop.py setup` を実行し、X230の `Ctrl+Alt+F2` でrootにログインします。下記の `URL` を発行されたアドレスに置き換えてください。

```sh
cd "$(mktemp -d)" &&
  wget --ca-certificate=/usr/local/lib/x230-kiosk/server.crt -O system.tgz URL &&
  tar --no-same-owner -xzf system.tgz &&
  sh x230-setup/install.sh system
```

不足していれば `app-admin/sudo` と [TLP 1.9以降](https://github.com/gentoo/gentoo/tree/master/sys-power/tlp) の導入内容が表示されます。内容を確認して承認します。新規のTLPには `/etc/portage/package.use/x230-system` で `-ppd -rdw` を指定し、OpenRCのdefaultに登録します。別の電源管理サービスが動いている場合は先に構成を確認してください。**「System controls enabled.」が出たら、作業を保存して一度再起動します。** ホームの受信だけではroot用のプログラムは更新されません。

解除はTTY2のrootで `/usr/local/lib/x230-kiosk/install.sh disable-system` を実行し、再起動します。専用のsudoersとコマンド、本機能が追加したTLP設定と自動起動登録を取り除きます。既存の自動起動登録、インストール済みパッケージ、PortageのUSE設定、更新ログとバックアップは残ります。

#### 電池と電源モード

- **消費電力**と推定残り時間は放電時の目安です。健康度は満充電容量を設計容量で割った値です。電荷量しか報告しない機種では電圧からWhを概算し、不明な値は「—」で示します。
- **60秒の平均**で用途を選んで「計測開始」を押し、KindleやT3 Codeのタブに移ります。10秒ごとに6回測り、直近6件をログアウトまで保持します。用途は自分で付けるラベルです。閲覧履歴やタブの情報は収集しません。比較時は画面輝度と作業内容を揃えてください。
- **自動**は [TLPの自動選択](https://linrunner.de/tlp/usage/tlp.html) に戻します。新規セットアップではAC接続で高性能、電池で標準です。省電力ではTurbo Boostを無効にし、対応する `intel_pstate` の性能上限を60%にします。既存のTLPにはこの設定を追加しません。`tlp-stat -m` で現在のモード、`tlp-stat -p` でCPUの設定を確認できます。
- **読書**は省電力に切り替え、明るさ調整が設定済みなら25%を超える画面を一度だけ約25%に下げます。モードを戻した後の明るさは太陽マークで調整します。
- BAT0で開始・停止しきい値を読み取れる場合だけ、充電開始75%・上限80%と満充電を選べます。TLPの一時変更です。再起動や設定の再適用後は表示で確認してください。

#### 起動時間とカーネル

「起動」はカーネル起動から最初のホーム描画までの目安と前回との差です。BIOSの時間は含みません。前回の作業タブを復元した場合は、自分でホームを開くまでの時間も含まれます。初回の導入や手動再ログイン直後は長く出ることがあるため、通常の再起動同士で比較します。同じ起動中にタブを開き直しても記録は変わりません。電源メニューはログイン時のPythonプロセスで動き、LAN更新の初回確認は描画後または6秒後に開始します。

カーネルを試す場合は、稼働中の設定が `/proc/config.gz` または `/boot/config-$(uname -r)` から読めることと、対応する未ビルドのLinuxソースが必要です。Webターミナルなどで **dev** として実行します。

```sh
x230-kernel
```

標準のソースは `/usr/src/linux`、変更する場合は `KERNEL_SRC=/path/to/linux x230-kernel` とします。[Kbuildの別ディレクトリビルド](https://docs.kernel.org/kbuild/kbuild.html) を使い、`~/x230-kernel.XXXXXXXX/` に元の設定、試験用の `.config`、`config.diff` を作成します。Intelのアイドル制御と周波数制御、サスペンド、実行中の設定の読み出しを有効にし、対応する場合はLZ4圧縮を選びます。変更内容を確認してから、同じソースで `x230-kernel --build` を実行すると、新しい作業用ディレクトリで設定を再生成し、`-j2` でイメージとモジュールをビルドします。ビルドには `bc` など通常のカーネルビルド用ツールが必要です。試験用の接尾辞は `-x230-test` です。インストールやブートローダー変更は行いません。実機で試す際は現行カーネルと起動項目を必ず残してください。

#### Gentooの更新と中断時の確認

1. 「OS 更新」→「更新を確認」で `emerge --sync` と [Portageの更新シミュレーション](https://dev.gentoo.org/~zmedico/portage/doc/man/emerge.1.html) を実行します。更新ボタンからも開けます。同期にはX230からリポジトリへの接続が必要です。設定済みのバイナリ配信元を使い、`@world` のバイナリ件数、要ビルド件数、Chromeとカーネル関連の候補を表示します。
2. **ACを接続し、蓋を開けたまま**、TTY2のrootで `eselect news read` を確認し、`/usr/local/sbin/x230-os apply` を実行します。Portageが依存関係を再計算します。最終的な一覧、特にカーネルやブート関連の変更を確認してから承認します。設定変更の自動承認、不要パッケージ削除、自動再起動はありません。
3. 完了後は必要に応じて `dispatch-conf` で設定差分、`emerge --pretend @preserved-rebuild` で再ビルド候補を確認します。適用前の `/etc/portage` とworld関連ファイルは直近1回分を `/var/lib/x230-os/before-apply.tgz` に保存します。インストール済みのパッケージやディスク全体を復元する機能はありません。
4. 中断時はrootで `x230-os status`、確認ログ `/var/lib/x230-os/last.log` と適用ログ `/var/log/emerge.log` を調べます。適用中の問題を解決してから、Portageに再開情報がある場合は `emerge --resume --ask` で内容を確認します。再度「更新を確認」で状態を取り直せます。

ホームの操作はログインごとの専用キーで確認します。TTY1表示中の `dev` に限り、固定の電源モード・充電操作と更新確認をsudoで許可します。Webターミナルの `dev` もこの範囲で操作できます。更新の適用はroot端末でのみ行えます。メインPCでのパッケージビルドやGentoo本体の自動配信は含みません。

### ホームからシャットダウン・再起動する

ホーム右上の電源マークを押し、「シャットダウン」か「再起動」を選びます。作業を保存したことを確認して、赤いボタンを押すと実行します。確認中は `Esc` で取り消せます。外部サイトを開いているときは先に `Alt+Home` で戻ります。

**初回だけX230側で権限の設定が必要です。** 自動起動版を使い、メインPCで `python3 -B deploy/desktop.py setup` を実行して新しいセットアップURLを取得します。X230で `Ctrl+Alt+F2` を押し、rootで以下を実行します。`URL` を表示されたアドレスに置き換えてください。初回セットアップの直後で新しい `x230-setup` を展開済みなら、ダウンロードと展開は省けます。

```sh
cd /root
wget --ca-certificate=/usr/local/lib/x230-kiosk/server.crt -O power.tgz URL &&
  tar --no-same-owner -xzf power.tgz
command -v sudo || emerge --ask --getbinpkg app-admin/sudo
sh x230-setup/install.sh power
```

`Power menu enabled.` が表示されたら、更新済みのホームで使えます。起動スクリプトも更新されるので、作業を保存して一度再起動してください。以前の版を使用中なら、メインPCと同じLANに接続して更新を受け取ってから再起動します。次からはオフラインでも使えます。

- この設定で `dev` は [SysVinitのshutdown](https://manpages.debian.org/testing/sysvinit-core/shutdown.8.en.html) の `-h -P now` と `-r now` をパスワードなしで実行できます。[sudoers](https://man7.org/linux/man-pages/man5/sudoers.5.html) の専用ルールを追加するため、`dev` で動くほかのプログラムにもこの2つの権限が及びます。
- 電源操作の受付はX230のTTY1で `dev` のセッションが動いている間だけです。端末内のループバックに限定し、セッションごとに生成したキーと、操作時にTTY1が表示されていることを確認します。メインPCの配信サーバーには電源を操作する機能はありません。
- 電源機能だけを解除するには、X230のrootで `/usr/local/lib/x230-kiosk/install.sh disable-power` を実行します。専用の権限と電源用プログラムが削除されます。自動起動の解除時にも削除されます。

### ホームから更新する

ホーム右上の電源マークの左にある回転矢印を押します。**「今すぐ確認」** でメインPCに接続し、新しい版があればダウンロードします。確認時刻は今回のログイン中に最後に通信と検証が成功した時刻です。メニューを閉じても更新は続きます。

- **緑** は最新、または新しいホームの受信完了です。「ホームを再読み込み」でこのタブだけに反映できます。検索欄に入力がある間は再読み込みを保留します。
- **青** は確認、ダウンロード、検証のいずれかが進行中です。別のタブから確認しても同じ処理の状態を表示します。
- **オレンジ** は起動スクリプトの変更が反映待ちです。作業を保存してから、電源メニューを設定済みなら「再起動して更新」を押し、確認画面で「再起動」を選びます。X230本体が再起動します。Chromeを終了してTTY1で `dev` にログインし直しても反映できます。
- **赤** は更新失敗です。今のホームを使いながら、メインPCやWi-Fiの状態を確認して「もう一度確認」を押せます。自動でも1分後に再試行します。

**以前から自動起動版を使っている場合のみ**、更新ボタンを有効にするため、本体の更新プログラムを一度入れ替えます。メインPCで `python3 -B deploy/desktop.py setup` を実行し、X230のTTY2でrootになり、下記の `URL` を新しいセットアップURLに置き換えます。

```sh
cd /root
wget --ca-certificate=/usr/local/lib/x230-kiosk/server.crt -O update.tgz URL &&
  tar --no-same-owner -xzf update.tgz &&
  sh x230-setup/install.sh updates
```

`Update menu enabled.` と表示されたら、作業を保存し、Chromeを終了してTTY1で `dev` に再ログインするか、本体を再起動します。配信元の証明書、接続先、自動ログイン、既存の電源権限は維持します。更新の確認と受信にはsudoは不要です。電源操作も設定するときは、この同じセットアップ一式で上記の電源設定を行えます。

ホームからの確認要求は、X230内のループバックでログインごとのキーを使って受け付けます。更新用のキーで電源は操作できません。手動起動版や初回設定前のホームでは更新状況を表示できません。

### 本体設定もLANで自動更新する

**初回だけX230のroot端末で登録します。** 自動起動版に追加する機能です。受信用ブラウザの設定だけでは起動時の本体更新を登録できません。X230にはPython 3.11以降とOpenSSL 3が必要です。

1. メインPCで配信プログラムを更新したら `systemctl --user restart x230-publisher` を実行し、`python3 -B deploy/desktop.py setup` で新しいURLを発行します。
2. X230の `Ctrl+Alt+F2` でrootにログインし、次の `URL` を発行したアドレスに置き換えます。

```sh
cd "$(mktemp -d)" &&
  wget --ca-certificate=/usr/local/lib/x230-kiosk/server.crt -O auto.tgz URL &&
  tar --no-same-owner -xzf auto.tgz
```

3. 電池の詳細やTLPを初めて有効にする場合は、同じ場所で先に `sh x230-setup/install.sh system` を実行します。既に設定済みなら省略できます。次のコマンドで署名用公開鍵を登録し、現在有効な機能を署名済みの版に揃えます。

```sh
sh x230-setup/install.sh auto
```

4. `Device updates enabled.` が出たら作業を保存して一度再起動します。以降はホーム右上の更新マーク → 「本体設定」で確認できます。**「再起動で反映」と出たら、都合のよいときに再起動してください。** タブは自動で閉じません。

#### 配信と適用の流れ

- メインPCはローカルの `main` を約30秒ごとに確認します。本体用の対象ファイルが変わったときだけ、コミットから取り出して構文を検査し、[OpenSSLのEd25519署名](https://docs.openssl.org/3.0/man1/openssl-pkeyutl/#ed25519-and-ed448-algorithms)を付けます。未コミットの変更を配信する `desktop.py publish` はホーム専用です。
- X230の `dev` がホームと一緒に約5分ごとに確認します。「今すぐ確認」でも取得できます。専用証明書で配信先を確認し、署名を検証してから `/var/lib/x230-device/inbox/` に保存します。本体用のsudo権限は追加しません。
- 次回起動時、OpenRCの `x230-device` がネット接続を待たず、保存済みのデータをrootで再検証します。署名の不一致、以前の版の再送、対象外の名前、シンボリックリンク、登録後に手で変更された対象ファイルは拒否します。適用前に旧ファイルを保存し、書き込み中に中断した場合は次回起動時に復元して一時停止します。
- 対象はログイン後の更新処理、クイック設定と画面ロックを含むセッション共通部、ローカルの管理スクリプトと、有効な電源・明るさ・蓋・ターミナル・システム情報・OS管理・試験用カーネルの各プログラムです。専用のバックライトルール、蓋のOpenRC設定、専用TLP設定も既存のものだけ更新します。新しい機能の初回有効化、パッケージ追加、sudoers、自動ログイン、署名検証プログラムと鍵の変更には個別の設定が必要です。Gentooのパッケージ更新とカーネルのインストールは自動実行しません。
- **メインPCのローカル `main` へ取り込む内容は、X230でrootとして動く可能性があります。** 取り込む前に確認してください。秘密鍵 `~/.local/share/x230-publisher/device.key` はメインPCで保護し、安全な場所にバックアップします。秘密鍵は初回設定用アーカイブにも配信ファイルにも含めません。登録済みの公開鍵と異なる鍵への自動切り替えは行いません。

#### 本体設定の復旧

TTY2のrootで必要な操作だけ実行します。ホームの版を戻す操作とは独立しています。

```sh
x230-device status     # 適用済みの版、停止状態、直近のエラー
x230-device pause      # 受信と起動時の適用を一時停止
x230-device rollback   # 直前に変更したファイルを復元し、自動更新を停止
x230-device resume     # 再開。受信済みの版も次回の起動で適用対象になる
```

起動後に不具合が分かった場合は `rollback` 後に再起動します。戻せるのは直近の変更1回分です。修正版を配信してから `resume` を実行し、再起動前にホームの「今すぐ確認」で受信した版を確認してください。本体更新の登録を外すときは `/usr/local/lib/x230-kiosk/install.sh disable-auto` を実行します。現在の設定、登録した公開鍵、復旧データは残ります。

### ホームの配信と復旧

1. メインPCのローカル `main` に `index.html`、`assets/`、`start-kiosk.sh` の変更をコミットします。配信サービスは約30秒ごとに確認し、構成ファイルとシェル、JavaScriptの構文を確認してから配信します。GitHubへのpushは不要です。未コミットの版を意図的に配信する場合のみ `python3 -B deploy/desktop.py publish` を実行します。
2. X230は手元の版で起動し、起動時に一度、その後5分ごとに裏で確認します。失敗時は1分後に再試行します。専用の証明書で[HTTPS接続先を確認](https://docs.python.org/3/library/ssl.html#ssl.PROTOCOL_TLS_CLIENT)し、受信データのSHA-256と内容を確認してから `~/.local/share/x230-kiosk/current` を切り替えます。新しい起動スクリプトは次回起動時に `dev` の権限で実行されるため、配信元の変更は信頼できるものだけにします。
3. ホーム表示中は30秒ごとに手元の版を確認します。入力やダイアログの操作がなく30秒以上経つとホームだけ再読み込みします。すぐに反映したいときはホームで `Ctrl+R` を押します。作業中の外部サイトやChrome自体は再起動しません。

ホーム配信の対象はホームのファイルとランチャーです。Gentoo、Chrome本体、ログイン設定は対象外です。配信側のプログラムを変更したら `systemctl --user restart x230-publisher` で読み直します。本体設定の自動更新を有効にすると、対象のプログラムは次の再起動時に更新されます。自動更新の対象外の設定変更には、新しいセットアップ一式を使います。

TTY2の `dev` で次のコマンドが使えます。

```sh
k=/usr/local/lib/x230-kiosk/kiosk.py
"$k" status      # 現在の版と自動更新の状態
"$k" update      # 今すぐ確認
"$k" rollback    # 前の版に戻し、自動更新を一時停止
"$k" resume      # 更新を再開し、今すぐ確認
tail ~/.local/share/x230-kiosk/session.log
```

通信に失敗したらX230の時計、メインPCのIP、`journalctl --user -u x230-publisher` を確認します。メインPCでは `python3 -B -m unittest discover -s tests` でホームと本体の配信、署名検証、中断時の復旧を、`bash tests/test_boot.sh` でBubblewrap内の起動設定を検証できます。後者は実機のGPUやログイン処理の検証を含みません。

Node.jsから `playwright` を読み込めてGoogle Chromeがインストールされていれば、`node --test tests/test_dialogs.cjs` でメニュー操作と復帰時の再読み込みを検証できます。一時プロファイルでスリープ時の時計の差を模擬します。

`python3 -B tests/system_ui.py` では模擬バッテリーと模擬更新候補で、電池表示、読書モード、起動計測、OS更新画面を確認できます。実機への電源操作やパッケージ変更は行いません。

さらにttydとtmuxが使える環境では、一般ユーザーで `python3 -B tests/terminal_ui.py` を実行すると、一時ホームでChromeからシェル入力、再接続、模擬SSH、明るさの自動調整を確認できます。

`python3 -B tests/quick_ui.py` では模擬Wi-Fi、音量、画面ロック、AndroidとAPK選択をChromeで確認します。実際の無線設定やアプリは変更しません。

## 手動起動で旧版を更新する場合

作業を保存してChromeを終了します。旧版で終了できない場合は、`Ctrl+Alt+F1` でTTY1に戻り、次の手順のあとに再起動します。

配布用の `home.tgz` は `x230-kiosk/` 以下にホームと起動スクリプトを収録しています。ダウンロードしたディレクトリで `sha256sum home.tgz` の結果を配布時の値と照合し、一致したらrootで展開します。

```sh
tar -xzf home.tgz -C /opt
```

以前と同じ一般ユーザーでログインし、`/opt/x230-kiosk/start-kiosk.sh` を実行します。既存のChromeプロファイルやPortageの設定はそのまま使えます。

## 1. X230にファイルを置く

`x230-kiosk.tar.gz` をX230にコピーし、展開します。

```sh
tar -xzf x230-kiosk.tar.gz
cd x230-kiosk
```

`start-kiosk.sh`、`index.html`、`assets/` が同じディレクトリにあることを確認します。

## 2. パッケージを入れる

この節はrootで実行します。ここではGentooの `package.use` と `package.license` がディレクトリの構成を使います。

CageはGentooのコミュニティリポジトリ [GURU](https://wiki.gentoo.org/wiki/Project:GURU) にあります。GURUを登録します。

```sh
emerge --ask --getbinpkg app-eselect/eselect-repository dev-vcs/git
eselect repository enable guru
emaint sync -r guru
```

展開したディレクトリで、Intel向けMesaとseatdの設定を置きます。Cageのみ `~amd64` を許可します。

```sh
install -Dm644 portage/package.use /etc/portage/package.use/x230-kiosk
install -Dm644 portage/package.accept_keywords /etc/portage/package.accept_keywords/x230-kiosk
```

Google Chromeの利用条件は `less /var/db/repos/gentoo/licenses/google-chrome` で確認できます。受け入れる場合は、専用ファイルに次の指定を入れます。

```sh
mkdir -p /etc/portage/package.license
printf '%s\n' 'www-client/google-chrome google-chrome' > /etc/portage/package.license/x230-kiosk
```

画面を出すCage、画面と入力デバイスへのアクセスを扱うseatd、Chrome、日本語フォントを入れます。

```sh
emerge --ask --getbinpkg gui-wm/cage::guru sys-auth/seatd media-libs/mesa sys-apps/dbus www-client/google-chrome media-fonts/ipaex
rc-update add seatd default
rc-service seatd start
```

`emerge` が別のUSEフラグ変更を求めた場合は、表示されたパッケージと変更内容を確認します。

## 3. 一般ユーザーでホームを開く

既存の一般ユーザーを使う場合は、`dev` をユーザー名に置き換えて `usermod` を実行します。rootしか使っていない場合は、先にユーザーを作ります。

```sh
useradd -m -s /bin/bash dev
passwd dev
```

起動する一般ユーザーを `seat` グループに追加します。

```sh
usermod -aG seat dev
```

展開したディレクトリで、ランチャーと画面を全ユーザーから読める場所に置きます。

```sh
install -Dm755 start-kiosk.sh /opt/x230-kiosk/start-kiosk.sh
install -Dm644 index.html /opt/x230-kiosk/index.html
install -Dm644 -t /opt/x230-kiosk/assets assets/*
```

X230本体で `Alt+F2` を押し、TTY2に一般ユーザーでログインします。グループの変更後にログインすることで、新しい所属グループが有効になります。次を実行します。

```sh
/opt/x230-kiosk/start-kiosk.sh
```

## 4. ホームの使い方

起動時に開くタブは[Chromeの「起動時」設定](https://support.google.com/chrome/answer/95314?hl=ja)に従います。「前回開いていたページを開く」を選ぶと、復元したタブにランチャーがホームを追加することはありません。作業中のページだけを復元したいときは、ホームのタブを閉じてから終了してください。「新しいタブページを開く」を選ぶとX230ホームで起動します。

- アプリをクリックするか、ホームで各タイルの数字キーを押すと同じタブで開きます。別のタブで開くには `Ctrl` を押しながらクリックします。
- `Ctrl+T` またはタブバーの「＋」で、新しいタブにX230ホームを開きます。LAN更新で受け取ったら、作業を保存して「再起動して更新」を選んでください。Chromeを完全に終了し、TTY1で `dev` にログインし直しても反映できます。
- `Alt+←` で戻り、`Alt+→` で進みます。`Alt+Home` でどのページからでもホームに戻れます。`F11` で全画面の表示を切り替えます。
- `/` で検索欄に移動します。検索語を送信するとGoogleで検索します。開発サーバーのアドレスには `http://` または `https://` を付けてください。パスワードや接続トークンは入力しないでください。
- 右上の風景ボタンでGentooの壁紙と富士山のドット絵を切り替えます。太陽・月ボタンでそれぞれのライトモードとダークモードを選べます。

### 新しいタブがChromeの標準画面になる場合

まず `Alt+Home` でX230ホームに戻り、更新メニューの「今すぐ確認」を押します。起動スクリプトの変更は再起動後に反映されます。それでも標準画面になる場合は、`chrome://extensions` で新しいタブを変更する拡張機能、`chrome://policy` で `NewTabPageLocation` の有無を確認してください。自動起動版では `grep 'X230 new tab' ~/.local/share/x230-kiosk/session.log` で今回の起動時に設定を変更したか、見送った理由を確認できます。設定が既に正しい場合は出力されません。

ランチャーは起動前に、専用データ内の通常プロファイル（`Default` と `Profile 数字`）の[新しいタブの設定](https://github.com/chromium/chromium/blob/main/chrome/common/pref_names.h) `newtab_page_location_override` を確認します。未設定・空欄・Chrome標準のURLならX230ホームに戻し、独自のURLと起動時のタブ復元設定は維持します。既存の設定を初めて変更する前に、同じフォルダに `Preferences.before-x230-tabs` を保存します。[Chromeのロック](https://github.com/chromium/chromium/blob/main/chrome/browser/process_singleton_posix.cc)が残っているときは、そのPCの該当プロセスが既に終了していると確認できた場合だけ設定を変更します。ランチャーはロックを削除しません。

### ログイン

右上の「ログイン」からGoogle、Amazon.co.jp、T3 Codeの公式サイトを開き、各サイトで認証します。[Kindle for Web](https://read.amazon.co.jp/) は日本のAmazonアカウントを使います。[T3 Code](https://app.t3.codes/) はメインPCのT3 Connectと同じアカウントでログインします。接続中はメインPCとT3 Codeのサーバーを起動しておきます。[T3 Codeのリモート接続ガイド](https://github.com/pingdotgg/t3code/blob/main/docs/user/remote-access.md)

次回も同じLinuxユーザーで起動すると、Chromeが同じプロファイルのCookieとサイトデータを使います。セッションの有効期限や各サイトの設定によっては再ログインが必要です。ホームはパスワードを受け取らず、壁紙と表示モードの選択だけを保存します。

プロファイルは `~/.local/share/x230-kiosk/chrome` に保存されます。`XDG_DATA_HOME` を設定した場合は `$XDG_DATA_HOME/x230-kiosk/chrome` が使われます。ログイン状態をほかの人と共有しないよう、専用ユーザーで運用してください。

### Web IDEを開く

開発サーバーがデスクトップの `127.0.0.1:8080` で待ち受けているなら、一般ユーザーで先にトンネルを開けます。`user@desktop` は実際のSSH接続先に置き換えます。

```sh
ssh -fN -o ExitOnForwardFailure=yes -L 127.0.0.1:8080:127.0.0.1:8080 user@desktop
```

この場合、X230の画面に `http://127.0.0.1:8080` と入力します。

## 5. 手動起動からコンソールに戻る

`Ctrl+Alt+F1` でTTY1に戻ります。ブラウザ操作を再開するには `Alt+F2` でTTY2に切り替えます。ブラウザが先に閉じた場合は、起動したTTYに戻ります。

Cageの起動が止まった場合は、TTYのエラーと `id`、`rc-service seatd status` の結果を確認します。

## 画像

壁紙と読書アイコンはこのホーム用に制作しました。紫の壁紙には、[Gentooのシンボル](https://www.gentoo.org/inside-gentoo/artwork/gentoo-logo.html)（© Gentoo Foundation and Lennart Andre Rolland、[CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/)）を重ねて表示しています。Googleのアイコンは[Googleのプロダクトアイコン](https://developers.google.com/workspace/drive/api/guides/branding)、T3 Codeのアイコンは[公式Webアプリ](https://app.t3.codes/apple-touch-icon.png)のものです。
