# pictag

画像ごとのキャプションを書いて、Krea 2 の LoRA 学習用の txt に書き出すローカル Web アプリです。  
縦に画像、横に段落（picture / action / girl など）を並べた表で、段落ごとの入力欄に辞書の語句を引き出しながら書きます。

## 主な特徴
- 段落ごとの確定タグ（looks / clothes / body など）を空の欄にも出し、characters（1 girl + 1 guy など）は自動で作る
- 入力欄で、辞書からあいまい検索の候補（語句・単語）を出す。共用辞書と kind（2階のタグ）を管理できる
- 選んだ行への語句の操作（移動・置換・追加・削除）と、作業用のマーク（A〜L・★●▲■◆♥♣♠◇♡♧♤、決めた語句のある行に付く単語の①〜㉔）での絞り込み
- view のボタン（🎥 向き・高さ・ショットの大きさ、👀 POV）
- 右端の列に、書き出す文面のpreviewを出す（qwen版・muse版では、下書きの答えのhint_by_qwenと、上書きで変わる前の入力のpreview_lstも）
- 行ごとのトークン数と上限（507）
- action の文の動詞の形（is doing / does）を、一覧で確かめてから動詞ごとに多い方にそろえる
- qwen版（`--qwen`）ではQwen（ComfyUI）に、muse版（`--muse`）では動いているmuseに、下書きを頼める（答えで欄を上書きするか、答えを残してあとで入れる）

画面の操作と細かい動きは [docs/usage.md](docs/usage.md) にあります。

## 起動方法
[uv](https://docs.astral.sh/uv/) を使います（Python 3.12 以降。手元に無ければ uv が用意します）。

```bash
uv sync                 # 依存を入れる（初回と、依存が変わったとき）
uv run python app.py
```

ブラウザで [http://127.0.0.1:5000](http://127.0.0.1:5000) を開くと利用できます。  
LAN 内の他の機器から使う場合は `PICTAG_HOST=0.0.0.0 uv run python app.py` で起動します。  
qwen 版は `uv run python app.py --qwen` で起動します（ComfyUI を先に起動しておく。詳しくは [docs/usage.md](docs/usage.md#qwen-版qwen-で下書き)）。  
muse版は`uv run python app.py --muse`で起動します（museのサーバーを先に`muse start`で起動しておく。詳しくは[docs/usage.md](docs/usage.md#muse版museで下書き)）。

初回の起動時に、トークン数を数えるトークナイザー（約 7MB）を Hugging Face から取得します。取得できないときはトークン数が「—」になり、ほかの機能はそのまま使えます。

## 出力
保存すると、アプリのフォルダ配下に書き出します（`<フォルダ名>` は読み込んだ画像ディレクトリの名前）。

```
data_out/<フォルダ名>/captions/<画像名>.caption   # 学習用キャプション（拡張子を除いた画像名 + .caption。改行は LF）
data_out/<フォルダ名>/captions_dead/<画像名>.caption  # 元フォルダから消えた画像のキャプション
data_out/<フォルダ名>/table.json                  # 画像 × 段落の入力（マーク・行ごとの書き換えた時刻も）
data_out/<フォルダ名>/tgt_path.txt                # 画像ディレクトリの絶対パス
data_work/<フォルダ名>/                           # サムネイル
data_work/<フォルダ名>/qwen/<画像名>.txt           # Qwen・museの答え（🔄🎲📝🃏。右端の列のhint_by_qwen、muse版ではhint_by_museで見る）
data_work/<フォルダ名>/qwen/<画像名>.json          # Qwen・museが欄に入れたもの（押し直したときに置き換える下書き）
data_work/<フォルダ名>/qwen/<画像名>.last.json     # 🔄🎲・←applyで欄が変わる前の入力（右端の列のpreview_lst。1つだけ）
data_work/shared.json                            # 共用辞書（語句・単語、確定タグ、kind。全プロジェクト共通）
data_work/tokenizer/qwen3vl_tokenizer.json        # トークン数を数えるトークナイザー
```

キャプションは Krea 2 向けの構造化テキストです。段落ごとにまとめ、空の段落は出しません。キー付きの行では、末尾の語が同じ語句をまとめます（`long hair, black hair` → `long black hair`）。

```
action:
  - girl is standing.

girl:
  - looks: smile
  - head: long black hair
```

トークンの上限 507 は、musubi-tuner と Krea 公式の実装でキャプションに使える長さです。超えた分は末尾から黙って切られます。

SDXL 版のプロジェクト（`df_isflaged.dump` があるフォルダ）は開けません。SDXL 版は `sdxl` ブランチにあります。

## テスト
```bash
uv run pytest                 # すべて
uv run pytest -m "not e2e"    # ブラウザを使うテストを除く
```

`tests/e2e/` は、ブラウザ（インストール済みの Chrome / Edge）で画面を操作するテストです。

## ファイル構成
```
app.py             # Flask サーバー本体（表・保存・API）
caption_format.py  # 段落の入力 → キャプション
words.py           # 使用中の語句（辞書）、共用辞書の登録・削除・改名、選んだ行への語句の足し引き
groups.py          # kind（名前・前後の決まり・排他制限）
subjects.py        # 人物などの段落の自動命名、characters、view の選択肢
marks.py           # マーキング
tokens.py          # トークン数（Qwen3-VL のトークナイザー）
draft.py           # 下書き（🔄🎲📝🃏）の、頼む先に依らない部分: 送る文面、見本の選び方、答えの分け方と入れ方（qwen版・muse版で同じ）
comfyui.py         # qwen版の下書き: ComfyUI（TextGenerate。Qwen3.5 9B）に2段で頼む
muse.py            # muse版の下書き: 動いているmuse（llama-server）に、画像と文面を1回で送る
verbs.py           # action の文の動詞の形（is doing / does）を動詞ごとに数え、それぞれ多い方にそろえる（綴りは lemminflect）
public_samples.py  # 公開の見本（映画の有名なシーン 10 場面）。下書きの見本が足りないときに補う。テストの入力例にも使う
templates/         # index.html
static/            # control.js（画面制御）、dictionary.js（共用辞書の画面）、style.css
docs/usage.md      # 画面の操作と細かい動き
tests/             # pytest（e2e/ は Playwright。scenes.py は public_samples.py の場面をテストのプロジェクトに入れる）
```
