# X230開発端末を起動する

X230のGentooで、開発サーバーのURLを全画面ブラウザから開きます。最初はTTYで一般ユーザーとしてログインし、ランチャーを手動で実行します。起動時のログインを自動化する前に、X230で画面と入力を確認します。

## 1. X230にファイルを置く

`x230-kiosk.tar.gz` をX230にコピーし、展開します。

```sh
tar -xzf x230-kiosk.tar.gz
cd x230-kiosk
```

`start-kiosk.sh` と `index.html` が同じディレクトリにあることを確認します。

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
emerge --ask --getbinpkg gui-wm/cage::guru sys-auth/seatd media-libs/mesa www-client/google-chrome media-fonts/ipaex
rc-update add seatd default
rc-service seatd start
```

`emerge` が別のUSEフラグ変更を求めた場合は、表示されたパッケージと変更内容を確認します。

## 3. 一般ユーザーで全画面を開く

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
```

X230本体で `Alt+F2` を押し、TTY2に一般ユーザーでログインします。グループの変更後にログインすることで、新しい所属グループが有効になります。次を実行します。

```sh
/opt/x230-kiosk/start-kiosk.sh
```

全画面で「X230 開発端末」と表示されます。X230から開けるWeb IDEのURLを入力します。Chromeのプロファイルは一般ユーザーの `~/.local/share/x230-kiosk/chrome` に保存されます。`XDG_DATA_HOME` を設定している場合は、そのディレクトリが使われます。

開発サーバーがデスクトップの `127.0.0.1:8080` で待ち受けているなら、一般ユーザーで先にトンネルを開けます。`user@desktop` は実際のSSH接続先に置き換えます。

```sh
ssh -fN -o ExitOnForwardFailure=yes -L 127.0.0.1:8080:127.0.0.1:8080 user@desktop
```

この場合、X230の画面に `http://127.0.0.1:8080` と入力します。

## 4. コンソールに戻る

`Ctrl+Alt+F1` でTTY1に戻ります。ブラウザ操作を再開するには `Alt+F2` でTTY2に切り替えます。ブラウザが先に閉じた場合は、起動したTTYに戻ります。

Cageの起動が止まった場合は、TTYのエラーと `id`、`rc-service seatd status` の結果を確認します。
