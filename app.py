import argparse
import os
import json
import logging
import random
import shutil
import subprocess
import sys
import threading
from collections import Counter
from datetime import datetime, timedelta
from functools import reduce
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_file
import pandas as pd
from PIL import Image

from caption_format import parse_line, phrases_of, render_caption, with_line
import comfyui
from draft import (ACTION, EXAMPLE_COUNT, REWRITE_INTRO, SAMPLE_COUNT, SENTENCE_EXAMPLE, SENTENCE_EXAMPLES, SPARSE_ACTION_LINES,
                   VIEW, WORD_SECTIONS, characters_note, clear_drafts, count_sentences, drop_character_overlaps,
                   drop_overlaps, fill_section, frequent_words, is_sparse, jpeg_of, keep_word_marks, keyless_sentences, match_section,
                   parse_caption, pick_random_samples, pick_tiered_samples, reference_words, system_prompt,
                   tidy_sentences, tidy_view, user_prompt, view_groups, written_skeleton)
from groups import blocked_by, clean_groups, drop_orphan_groups, group_of, label
import muse
from public_samples import SCENES
from subjects import (CAMERA_EMOJI, CAMERA_GROUPS, CANDIDATE_GROUPS, OTHERS, TARGETED, base_name, characters_of, display_names,
                      insert_position, name_for_new, pov_choices, pov_names, template_keys)
from marks import (ANY, AUTO, AUTO_COUNT, MANY, ONE, auto_marks_from_file, auto_marks_of, check_number, check_one, many_from_file,
                   many_numbers, many_text, mark_hits, marks_to_file, moved_mark_key, one_from_file, one_number, one_text,
                   renamed_mark_key, toggle_many)
from tokens import TOKEN_LIMIT, TokenCounter
from verbs import PRESENT, PROGRESSIVE, convert, count_forms, majority, survey
from words import (AUTO_KEYS, OVERLAY_KEYS, PART_STATE_KEYS, RENAMED_KEY, add_phrase, add_sentence, add_template_key, check_group_traits,
                   check_key, check_phrase, check_section_name, check_sentence, count_sentence_words, count_words, delete_group,
                   empty_shared, freeze, group_phrases, merge_key, move_named, move_phrases, move_registered, name_group,
                   names_effect_symbol, names_head_part, names_overlay, phrase_entries, register_phrases, register_words,
                   remove_phrase, remove_sentence, rename_phrase, rename_registered, rename_shared_key, replace_phrases,
                   replace_registered, replace_registered_sentences, replace_sentence_line, replace_sentences, sentence_entries,
                   set_choice, ungroup_phrases, unregister_phrases, unregister_words, word_entries)

# ログ設定
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# data_out / data_work の既定の置き場所（起動ディレクトリに依存させない）
APP_DIR = Path(__file__).resolve().parent

# 表の固定列（mark / marks はマーキング。キャプションには書き出さない）。それ以外の列は段落（大kind）で、値は入力の文字列
FIXED_COLUMNS = ['サムネイル', 'is_dead', 'mark', 'marks', 'edited_at']  # edited_at: 最後に書き換えた時刻（📍。無ければ空）
TABLE_FILE = 'table.json'  # data_out/<フォルダ名>/ 直下。画像 × 段落の入力
SHARED_FILE = 'shared.json'  # data_work/ 直下。共用辞書（freeze した語句・単語と確定タグ）
# data_work/直下。起動時に、顔と髪の部位の今の状態をlooksからheadへ移し終えたしるし（あれば、2回目からは移さない）
PART_STATES_FILE = 'part_states_moved'
# data_work/直下。起動時に、pictureのextraの画像の上に描いた物（吹き出し・文字・隠しなど）をoverlayへ移し終えたしるし
# （あれば、2回目からは移さない）
OVERLAYS_FILE = 'overlays_moved'
# data_work/直下。起動時に、pictureのextraの記号のエフェクト（ハート・星・キラキラ）をoverlayへ移し終えたしるし（あれば、2回目からは
# 移さない。0.6.18の移し替えを終えたデータにも効かせるため、OVERLAYS_FILEとは別にする）
EFFECT_SYMBOLS_FILE = 'effect_symbols_moved'
# data_work/直下。起動時に、pictureのextraの、同じ行の人物の段落と重なる語句を外し終えたしるし（あれば、2回目からは外さない）
EXTRA_OVERLAPS_FILE = 'extra_overlaps_dropped'
SDXL_DUMP = 'df_isflaged.dump'  # SDXL 版の表。これだけがあるフォルダは SDXL 版のプロジェクト
CAPTION_EXT = '.caption'  # 書き出すキャプションの拡張子（captions/<画像名>.caption）
# 下書きの答え（qwen/<画像名>.txt）の拡張子。画像フォルダの、画像と同じ名前のこの拡張子のファイルは、画像の削除でごみ箱へ移し、
# 改名で新しい名前にも写す（中は読まない）
HINT_EXT = '.txt'
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp'}  # 画像フォルダで、画像として読むファイルの拡張子
DRAFT_DIR = 'qwen'  # data_work/<フォルダ名>/ の下の、下書きの答え（Qwen・muse）の置き場（<画像名>.txt。右端の列の hint_by_qwen で見る。フォルダの名前は、今までの答えを読めるように qwen のまま）
# 押したボタン: 見本の選び方（markは同じマークの行を先に、randomはほかの行からランダム）と、答えの入れ方（overwriteは答えで
# 欄を上書きし、draftは答えをhint_by_qwenに残すだけ。あとで←applyで上書きする）。左から🔄🎲📝🪙
DRAFT_MODES = ('mark_overwrite', 'random_overwrite', 'mark_draft', 'random_draft')
LAST_EXT = '.last.json'  # qwen/<画像名>.last.json: 上書きで変わる前の入力と、前の下書きの記録（preview_lst。1つだけ）
FIXED_SECTIONS = ['picture', 'action']  # 固定の段落: どのプロジェクトにも必ずあり、外せない・改名できない
DEFAULT_SECTIONS = [*FIXED_SECTIONS, 'girl', 'guy']  # 新規プロジェクトの段落（dog などは必要なときに足す。空の段落は出力しない）
TOKENIZER_FILE = Path('tokenizer') / 'qwen3vl_tokenizer.json'  # data_work/ 配下
LOCAL_ADDRESSES = {'127.0.0.1', '::1'}  # フォルダを選ぶ窓は、このPCから開いたときだけ（窓はこのPCに出る）

# フォルダを選ぶ窓（別のプロセスで開く。引数は選び始めるフォルダ、出力は選んだフォルダ。やめたら空）
FOLDER_DIALOG = '\n'.join([
    'import sys, tkinter',
    'from tkinter import filedialog',
    'root = tkinter.Tk()',
    'root.withdraw()',
    "root.attributes('-topmost', True)",
    "path = filedialog.askdirectory(parent=root, title='画像フォルダを選ぶ', initialdir=sys.argv[1] or None, mustexist=True)",
    "print(path or '')",
])

# キャプションのトークン数（tokenizer.json は起動時に裏で取得する）
token_counter = TokenCounter()

def to_flag(value):
    """セル値を bool に揃える（欠損や bool 以外は False）"""
    return bool(value) if pd.api.types.is_bool(value) else False

def to_text(value):
    """セル値を文字列に揃える（欠損や文字列以外は空）"""
    return value if isinstance(value, str) else ''

def same_path(a, b):
    """同じディレクトリを指すか（Windows の大文字小文字・区切り文字の違いは無視）"""
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))

def trash(path):
    """ファイルを OS のごみ箱へ移す（画像削除。テストでは差し替えて、本物のごみ箱を使わない）。部品は使うときに読む
    （pull したあと uv sync の前に立ち上げ直したサーバーでも、ほかの機能は動くように）"""
    from send2trash import send2trash
    send2trash(str(path))

# フォルダの名前に使えない文字（Windows）
BAD_NAME_CHARS = '<>:"/\\|?*'

def check_project_name(name):
    """プロジェクトの新しい名前（画像フォルダ・data_out・data_work のフォルダ名になる）を検証する（前後の空白は除く）"""
    name = name.strip() if isinstance(name, str) else ''
    if not name:
        raise ValueError('新しい名前を入力してください')
    if name in ('.', '..') or name.endswith('.') or any(c in BAD_NAME_CHARS or ord(c) < 32 for c in name):
        raise ValueError(f'「{name}」はフォルダの名前に使えません（\\ / : * ? " < > | と、最後の「.」は使えません）')
    return name

def write_json(path, data):
    """JSON を書く（書きかけで壊れないよう、一時ファイルに書いてから置き換える）"""
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')
    os.replace(tmp, path)

def section_names(df):
    return [c for c in df.columns if c not in FIXED_COLUMNS]

def rewritten(df, belongs, rewrite):
    """表の、belongs(段落) が真の段落の入力を rewrite(段落, 入力) で書き換えた (前, 後)（その段落の列だけ。行の無い表は列も無し）"""
    sections = [s for s in section_names(df) if belongs(s)] if 'サムネイル' in df.columns else []
    before = df[sections].map(to_text)
    return before, pd.DataFrame({s: before[s].map(lambda text: rewrite(s, text)) for s in sections}, index=before.index, columns=sections)

def reordered_sentences(before, after):
    """actionの入力beforeを書き換えたafter: 変わっていれば、確定したときと同じく並べ直す（同じ文は1つに）"""
    return after if after == before else '\n'.join(dict.fromkeys(tidy_sentences(after.splitlines())))

def edit_units(section, text):
    """語句の操作の追加・削除で足す・消すもの (キー, 語句か文の並び, 文か)。actionのキーなしの文は、カンマで分けず1文ずつ
    （keyless_sentences。. ! ?で終わらない文には「.」を足す）。ほかはカンマで分けた語句"""
    key, phrases = parse_line(text)
    if key or base_name(section) != ACTION:
        return key, phrases, False
    return key, keyless_sentences(text.splitlines()), True

def with_fixed_sections(sections):
    """固定の段落を先頭に揃える（無ければ足す）"""
    return [*FIXED_SECTIONS, *(s for s in sections if s not in FIXED_SECTIONS)]

def scene_in_form(scene, target):
    """公開の例の場面 {段落: 入力} の action の文を、動詞の形 target にしたもの（target が無ければそのまま）"""
    if target is None or 'action' not in scene:
        return scene
    names = [s for s in scene if s not in FIXED_SECTIONS]
    subjects = tuple(sorted({*names, *map(base_name, names)}))
    lines = [(convert(line, subjects, target) or (line,))[0] for line in scene['action'].split('\n')]
    return {**scene, 'action': '\n'.join(lines)}

def section_texts(df):
    """表の全入力を (段落, 入力) で並べる"""
    sections = section_names(df)
    return [(s, to_text(r[s])) for r in df.to_dict('records') for s in sections]

def table_to_json(df, auto_marks):
    """表と単語のマークの設定を JSON にする（空の入力は書かない）"""
    sections = section_names(df)
    return {
        'sections': sections,
        'rows': [{'image': r['サムネイル'], 'is_dead': to_flag(r['is_dead']),
                  **marks_to_file(to_text(r['mark']), to_text(r['marks'])),
                  **({'edited_at': r['edited_at']} if to_text(r['edited_at']) else {}),
                  'texts': {s: r[s] for s in sections if to_text(r[s])}}
                 for r in df.to_dict('records')],
        'auto_marks': auto_marks,
    }

def table_from_json(data):
    sections = [check_section_name(s) for s in data['sections']]
    rows = [{'サムネイル': r['image'], 'is_dead': bool(r['is_dead']),
             'mark': one_from_file(r.get('mark')), 'marks': many_from_file(r.get('marks', '')),
             'edited_at': to_text(r.get('edited_at', '')),
             **{s: to_text(r['texts'].get(s, '')) for s in sections}}
            for r in data['rows']]
    return pd.DataFrame(rows, columns=FIXED_COLUMNS + sections)

def carried_row(name, is_dead, row, sections):
    """読み直した表の1行: 前の行 row（無ければ {}）の入力・マーク・書き換えた時刻を引き継ぐ"""
    return {'サムネイル': name, 'is_dead': is_dead,
            'mark': one_text(one_number(to_text(row.get('mark', '')))),
            'marks': many_text(many_numbers(to_text(row.get('marks', '')))),
            'edited_at': to_text(row.get('edited_at', '')),
            **{s: to_text(row.get(s, '')) for s in sections}}

def separated_names(alive, taken):
    """拡張子だけ違う画像（大文字小文字の違いも同じと見る。キャプション・同じ名前の.txt・下書きの答えは拡張子を除いた名前なので重なる）を
    分ける新しい名前: 名前順で先の1つはそのまま、ほかは名前に拡張子を足す（a.png → a_png.png。その名前も使っていれば a_png_2.png …）。
    taken: 画像のほかに使っている名前（表の行・サムネイル）。{元の名前: 新しい名前}"""
    used = {Path(n).stem.casefold() for n in [*alive, *taken]}
    kept, renamed = set(), {}
    for name in sorted(alive):
        path = Path(name)
        if path.stem.casefold() not in kept:
            kept.add(path.stem.casefold())
            continue
        base = stem = f"{path.stem}_{path.suffix[1:]}"
        number = 1
        while stem.casefold() in used:
            number += 1
            stem = f"{base}_{number}"
        used.add(stem.casefold())
        renamed[name] = f"{stem}{path.suffix}"
    return renamed

def read_auto_marks(path):
    """保存済みの単語のマークの設定（表が無い・設定が無い（0.4.4 まで）なら、どれも設定なし）"""
    data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    return auto_marks_from_file(data.get('auto_marks') if isinstance(data, dict) else None)

def read_table(path):
    """保存済みの表（無ければ空）。読めなければ例外にする（開いて保存すると上書きで消えるため）"""
    if not path.exists():
        return pd.DataFrame()
    try:
        return table_from_json(json.loads(path.read_text(encoding='utf-8')))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f'表を読めません: {path} ({e})') from e

def normalize_newlines(text):
    return text.replace('\r\n', '\n').replace('\r', '\n')

def read_hints(image_dir, image_names):
    """フォルダの、画像と同じ名前の.txt（下書きの答え）を読む。{画像名: 中身}"""
    paths = {name: image_dir / f"{Path(name).stem}{HINT_EXT}" for name in image_names}
    return {name: path.read_text(encoding='utf-8', errors='replace') for name, path in paths.items() if path.is_file()}

def read_last_states(folder, image_names):
    """フォルダの、画像と同じ名前の.last.json（preview_lst: 上書きで変わる前の入力と、前の下書きの記録
    {'texts': {段落: 入力}, 'drafts': {段落: 下書きで入れたもの}}）を読む。{画像名: 中身}（無い・壊れているものは読まない）"""
    states = {}
    for name in image_names:
        try:
            state = json.loads((folder / f"{Path(name).stem}{LAST_EXT}").read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(state, dict) and isinstance(state.get('texts'), dict):
            states[name] = state
    return states

def ask_directory(initial):
    """このPCでフォルダを選ぶ窓を開き、選んだフォルダのパスを返す（やめたら空）

    Tk は Flask のスレッドで動かさず、別のプロセスで開く。窓を開いている間、応答は待つ
    """
    result = subprocess.run([sys.executable, '-X', 'utf8', '-c', FOLDER_DIALOG, initial],
                            capture_output=True, text=True, encoding='utf-8', timeout=600)
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise RuntimeError(lines[-1] if lines else f'終了コード {result.returncode}')
    return result.stdout.strip()

def pairs_of(items):
    """画面から来た [{key, phrase}] を [(キー, 語句)] にする"""
    if not isinstance(items, list) or not all(isinstance(i, dict) and isinstance(i.get('phrase'), str) for i in items):
        raise ValueError('語句の指定が正しくありません')
    return [(check_key(i.get('key')), i['phrase']) for i in items]

def words_of(items):
    """画面から来た [単語] を確かめる"""
    if not isinstance(items, list) or not all(isinstance(w, str) and w for w in items):
        raise ValueError('単語の指定が正しくありません')
    return items

def read_shared(path):
    """共用辞書を読む（無い・壊れているときは既定の確定タグだけ。ファイルに無い確定タグの組は既定から補う。形の正しくない kind は除く）"""
    shared = empty_shared()
    if not path.exists():
        return shared
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        loaded = {key: data.get(key, value) if isinstance(data.get(key), type(value)) else value
                  for key, value in shared.items()}
        return {**loaded, 'templates': {**shared['templates'], **loaded['templates']}, 'groups': clean_groups(loaded['groups'])}
    except (OSError, ValueError, AttributeError) as e:
        logger.warning(f"Failed to load shared dictionary: {e}")
        return shared

class CaptionTool:
    def __init__(self, base_dir=None):
        # data_out / data_work の置き場所
        self.base_dir = Path(base_dir) if base_dir is not None else APP_DIR
        self.data_out_dir = self.base_dir / "data_out"
        self.data_work_dir = self.base_dir / "data_work"
        self.image_dir = None
        self.dir_name = None
        self.df = pd.DataFrame()
        self.auto_marks = [None] * AUTO_COUNT  # 単語のマークの設定（番号ごとに {section, key, phrase} か None。プロジェクトごと）
        self.saved_cache = {}  # 他プロジェクトの表: パス → (mtime, 段落, 語句の使用回数, 単語の使用回数, 文の使用回数)
        self.draft_hints = {}  # 画像名 → 下書きの答え（Qwen・muse。data_work/<フォルダ名>/qwen/ の同じ名前の .txt）
        self.last_states = {}  # 画像名 → preview_lst（上書きで変わる前の入力と、前の下書きの記録。qwen/<画像名>.last.json）
        self.renamed_images = {}  # 直近の読み込みで名前を変えた画像（拡張子だけ違う画像）: 元の名前 → 新しい名前
        self.rename_failed = []  # 直近の読み込みで名前を変えられなかった画像（'画像名: 理由'）
        self.shared = read_shared(self.data_work_dir / SHARED_FILE)
        self.last_error = ''  # 直近の失敗理由（API が画面へ返す）

    def fail(self, message):
        """失敗理由を残して False を返す"""
        self.last_error = message
        logger.warning(message)
        return False

    def resolve_image_dir(self, image_dir):
        """入力された画像ディレクトリを検証して絶対パスにする（前後の空白・引用符は除く）"""
        text = str(image_dir or '').strip().strip('"\'').strip()
        if not text:
            raise ValueError('画像ディレクトリのパスを入力してください')
        path = Path(text)
        if not path.is_dir():
            raise FileNotFoundError(f'画像ディレクトリが見つかりません: {path}')
        path = path.resolve()
        if not path.name:
            raise ValueError(f'ドライブ直下は読み込めません: {path}')
        return path

    def check_not_sdxl(self, target):
        """SDXL 版のプロジェクト（SDXL 版の表だけがあるフォルダ）は開かない。SDXL のキャプションを上書きしないため"""
        if (target / SDXL_DUMP).exists() and not (target / TABLE_FILE).exists():
            raise ValueError(f'「{target.name}」は SDXL 版のプロジェクトです。SDXL 版（sdxl ブランチ）で開いてください')

    def check_registered_path(self, tgt_path_file, image_dir):
        """同名プロジェクトが別ディレクトリに紐付いていないか確認する

        紐付け先が今もあれば別データとみなして拒否。無ければ（移動・改名した）紐付けを新しいパスへ更新する
        """
        if not tgt_path_file.exists():
            return
        registered = Path(tgt_path_file.read_text(encoding='utf-8').strip())
        if same_path(registered, image_dir):
            return
        if registered.is_dir():
            raise ValueError(f'プロジェクト「{image_dir.name}」は別のディレクトリに紐付いています: {registered}')
        tgt_path_file.write_text(str(image_dir), encoding='utf-8')
        logger.info(f"Updated tgt_path.txt: {registered} -> {image_dir}")

    def setup_directories(self, image_dir):
        """ディレクトリ構造をセットアップ（検証で例外になった場合は今のプロジェクトのまま）"""
        image_dir = self.resolve_image_dir(image_dir)
        target = self.data_out_dir / image_dir.name
        self.check_not_sdxl(target)
        read_table(target / TABLE_FILE)  # 読めない表は開かない
        self.check_registered_path(target / "tgt_path.txt", image_dir)

        self.image_dir = image_dir
        self.dir_name = self.image_dir.name

        # data_out構造作成
        self.data_out_target = target
        self.data_out_dir.mkdir(parents=True, exist_ok=True)
        self.data_out_target.mkdir(exist_ok=True)

        # data_work構造作成
        self.data_work_target = self.data_work_dir / self.dir_name
        self.data_work_dir.mkdir(parents=True, exist_ok=True)
        self.data_work_target.mkdir(exist_ok=True)

        # captions と captions_dead ディレクトリ作成
        self.captions_dir = self.data_out_target / "captions"
        self.captions_dead_dir = self.data_out_target / "captions_dead"
        self.captions_dir.mkdir(exist_ok=True)
        self.captions_dead_dir.mkdir(exist_ok=True)

        logger.info(f"Directories created: {self.data_out_target}, {self.data_work_target}")
        logger.info(f"Caption directories: {self.captions_dir}, {self.captions_dead_dir}")

    def rename_project(self, name):
        """プロジェクトの名前を変える: 画像フォルダ・data_out・data_work のフォルダ名を変えて開き直す（入力は保存済みのものを読む）。
        tgt_path.txt は、開き直すときに新しい画像フォルダへ書き直す（元の場所はもう無いので）。途中で改名できなければ、元の名前に戻す"""
        self.last_error = ''
        if self.image_dir is None:
            return self.fail('プロジェクトを開いてから改名してください')
        try:
            name = check_project_name(name)
        except ValueError as e:
            return self.fail(str(e))
        old = self.dir_name
        if name == old:
            return self.fail('今と同じ名前です')
        # 画像フォルダを先に（エクスプローラーで開いているなど、いちばん改名できないことが多い）
        moves = [(src, src.with_name(name)) for src in (self.image_dir, self.data_out_target, self.data_work_target)]
        taken = [dst for src, dst in moves if dst.exists() and not same_path(src, dst)]  # 大文字小文字だけの違いは同じフォルダ
        if taken:
            return self.fail(f'「{taken[0]}」が既にあるので改名できません')
        done = []
        try:
            for src, dst in moves:
                src.rename(dst)
                done.append((src, dst))
        except OSError as e:
            for src, dst in reversed(done):
                dst.rename(src)
            return self.fail(f'改名できませんでした（元の名前に戻しました）: {e}')
        logger.info(f"Renamed project: {old} -> {name}")
        try:
            self.setup_directories(moves[0][1])
            self.load_data()
        except Exception as e:
            return self.fail(f'改名しましたが、開き直せませんでした（既存プロジェクトから開いてください）: {e}')
        return True

    def load_data(self):
        """既存データを読み込み"""
        # tgt_path.txt作成
        tgt_path_file = self.data_out_target / "tgt_path.txt"
        if not tgt_path_file.exists():
            tgt_path_file.write_text(str(self.image_dir), encoding='utf-8')
            logger.info(f"Created tgt_path.txt: {self.image_dir}")

        # 保存済みの表と、単語のマークの設定
        self.df = read_table(self.data_out_target / TABLE_FILE)
        self.auto_marks = read_auto_marks(self.data_out_target / TABLE_FILE)

        # 画像ファイル存在チェックと dead/alive 状態管理
        self.manage_dead_alive_status()

        # 前に下書きで返った答えと、上書きで変わる前の入力（preview_lst）
        names = self.df['サムネイル'].tolist()
        self.draft_hints = read_hints(self.data_work_target / DRAFT_DIR, names)
        self.last_states = read_last_states(self.data_work_target / DRAFT_DIR, names)

        # 名前を変えた画像は、すぐ表とキャプションに残す（残さないと、次に読み込んだとき元の名前の行が削除済みになる）
        if self.renamed_images:
            self.save_data()

        logger.info(f"DataFrame created: {len(self.df)} rows, {len(self.df.columns)} columns")

    def other_table_paths(self):
        """保存済みの他プロジェクトの表のパス（今のプロジェクトは画面の表（未保存の入力を含む）を使うので除く）"""
        if not self.data_out_dir.exists():
            return []
        return [path for path in sorted(self.data_out_dir.glob(f'*/{TABLE_FILE}')) if path.parent.name != self.dir_name]

    def other_tables(self):
        """保存済みの他プロジェクトの (表のパス, 表)。読めない表は飛ばす"""
        tables = []
        for path in self.other_table_paths():
            try:
                tables.append((path, read_table(path)))
            except ValueError as e:
                logger.warning(str(e))
        return tables

    def saved_tables(self):
        """保存済みの他プロジェクトの (段落, 語句の使用回数, 単語の使用回数, 文の使用回数)。ファイルが変わらなければ読み直さない"""
        results = []
        for path in self.other_table_paths():
            mtime = path.stat().st_mtime_ns
            cached = self.saved_cache.get(path)
            if cached is None or cached[0] != mtime:
                try:
                    df = read_table(path)
                except ValueError as e:
                    logger.warning(str(e))
                    continue
                texts = section_texts(df)
                cached = (mtime, section_names(df), count_words(texts), count_sentence_words(texts), count_sentences(texts))
                self.saved_cache[path] = cached
            results.append(cached[1:])
        return results

    def usage_here(self):
        """開いているプロジェクト（画面の表。未保存の入力を含む）の (語句, 単語, キーの無い行の文) の使用回数"""
        if 'サムネイル' not in self.df.columns:
            return Counter(), Counter(), Counter()
        texts = section_texts(self.df)
        return count_words(texts), count_sentence_words(texts), count_sentences(texts)

    def usage_all(self):
        """使用中の (語句, 単語, キーの無い行の文) の使用回数（他プロジェクトの保存済みの表 + 今の表）"""
        counts = self.usage_here()
        for _, *saved in self.saved_tables():
            for count, more in zip(counts, saved):
                count.update(more)
        return counts

    def usage(self):
        """使用中の (語句, 単語) の使用回数（他プロジェクトの保存済みの表 + 今の表）"""
        return self.usage_all()[:2]

    def dictionary(self):
        """画面に渡す辞書（使用中 + 共用辞書の語句・単語、使用中のキーの無い行の文（actionの候補）、確定タグ、kind）。
        here は開いているプロジェクトでの使用回数"""
        (phrases, words, sentences), (here_phrases, here_words, here_sentences) = self.usage_all(), self.usage_here()
        return {'phrases': phrase_entries(phrases, self.shared, here_phrases), 'words': word_entries(words, self.shared, here_words),
                'sentences': sentence_entries(sentences, here_sentences),
                'templates': self.shared['templates'], 'groups': self.shared['groups'],
                'fixed_sections': FIXED_SECTIONS, 'default_sections': DEFAULT_SECTIONS, 'auto_keys': AUTO_KEYS}

    def save_shared(self):
        self.data_work_dir.mkdir(parents=True, exist_ok=True)
        write_json(self.data_work_dir / SHARED_FILE, self.shared)

    def reset_shared(self):
        """辞書を初期化: 共用辞書（登録した語句・単語・kind・確定タグの並び）を既定に戻す（入力はそのまま）。前の共用辞書は
        shared.json.bak に控える（ファイルが無ければ控えず、前からある控えもそのまま）。控えたかを返す（失敗は None）"""
        self.last_error = ''
        path, fresh = self.data_work_dir / SHARED_FILE, empty_shared()
        try:
            backed_up = path.exists()
            if backed_up:
                shutil.copy2(path, path.with_name(f'{SHARED_FILE}.bak'))
            self.data_work_dir.mkdir(parents=True, exist_ok=True)
            write_json(path, fresh)
        except OSError as e:
            self.fail(f'共用辞書を初期化できません: {e}')
            return None
        self.shared = fresh
        logger.info(f"Reset shared dictionary (backup: {backed_up})")
        return backed_up

    def update_shared(self, change):
        """共用辞書を change で作り直して保存する（検証の ValueError は失敗理由を残して False）"""
        self.last_error = ''
        try:
            shared = change(self.shared)
        except ValueError as e:
            return self.fail(str(e))
        self.shared = shared
        self.save_shared()
        return True

    def freeze_dictionary(self):
        """使用中の語句・単語を共用辞書に足して保存する。足した数を返す"""
        self.shared, added = freeze(self.shared, *self.usage())
        self.save_shared()
        logger.info(f"Froze dictionary: {added} entries added")
        return added

    def register_entries(self, pairs, words):
        """使っている「キー: 語句」・単語を、使っている段落すべてで共用辞書に入れる（入っているものはそのまま）"""
        def change(shared):
            wanted, wanted_words = set(pairs_of(pairs)), set(words_of(words))
            phrase_usage, word_usage = self.usage()
            known = {t[1:] for t in phrase_usage} | {(p['key'], p['phrase']) for p in shared['phrases']}
            known_words = {w for _, w in word_usage} | {w['word'] for w in shared['words']}
            unknown = [p for k, p in wanted if (k, p) not in known] + [w for w in wanted_words if w not in known_words]
            if unknown:
                raise ValueError(f'「{unknown[0]}」はどの画像でも使われていません')
            return register_words(register_phrases(shared, [t for t in phrase_usage if t[1:] in wanted]),
                                  [t for t in word_usage if t[1] in wanted_words])
        return self.update_shared(change)

    def add_entry(self, section, key, phrase):
        """新しい「キー: 語句」を、段落を決めて共用辞書に入れる（まだどこでも使っていない語句を手で足す）"""
        def change(shared):
            k = check_key(key)
            return register_phrases(shared, [(check_section_name(section), k, check_phrase(k, phrase))])
        return self.update_shared(change)

    def unregister_entries(self, pairs, words):
        """「キー: 語句」・単語を共用辞書から消す（どの段落のものも。入力はそのまま）"""
        return self.update_shared(lambda shared: unregister_words(unregister_phrases(shared, pairs_of(pairs)), words_of(words)))

    def rename_entry(self, key, old, new, in_project):
        """「key: old」を new にする（共用辞書と、in_project なら開いているプロジェクトの入力も）

        入力を置き換えた行の数を返す（失敗は None）。他のプロジェクトの表は変えない
        """
        self.last_error = ''
        try:
            key = check_key(key)
            new = check_phrase(key, new)
            if not isinstance(old, str) or not old:
                raise ValueError('改名する語句の指定が正しくありません')
            if new == old:
                raise ValueError('今と同じ名前です')
            if not isinstance(in_project, bool):
                raise ValueError('入力も置き換えるかの指定が正しくありません')
        except ValueError as e:
            self.fail(str(e))
            return None
        registered = any((p['key'], p['phrase']) == (key, old) for p in self.shared['phrases'])
        sections = section_names(self.df) if in_project and 'サムネイル' in self.df.columns else []
        before = self.df[sections].map(to_text)
        after = before.map(lambda text: rename_phrase(text, key, old, new))
        changed = int((before != after).any(axis=1).sum())
        if not registered and not changed:
            where = '共用辞書にも、開いているプロジェクトの入力にも' if in_project else '共用辞書に'
            self.fail(f'「{old}」は{where}ありません')
            return None
        if registered:
            self.shared = rename_registered(self.shared, key, old, new)
            self.save_shared()
        if changed:
            self.df[sections] = after
        logger.info(f"Renamed phrase: {key}: {old} -> {new} (rows: {changed})")
        return changed

    def move_phrases(self, section, src, dst, phrases, rows=None):
        """段落 section（A, B を除いた名前が同じ段落すべて）のキー src の語句 phrases を、キー dst へ移す

        開いているプロジェクトの全行（削除済みも。保存はまだ）、保存済みの他プロジェクトの全行（すぐ書き直す。前の表は table.json.bak に控える）と、
        共用辞書のその段落の語句を移す。{changed: 開いているプロジェクトで入力を変えた行の数, other_rows: 他プロジェクトで書き直した行の数,
        other_projects: 書き直した他プロジェクトの数} を返す（失敗はNone）。
        rows（行のindexの並び。帯の語句の操作で、全選択でないときに選んだ行）を渡すと、開いているプロジェクトのその行だけを移し、
        他プロジェクトと共用辞書は変えない（その行に語句が無ければ失敗）
        """
        self.last_error = ''
        try:
            base = check_section_name(section)
            src, dst = check_key(src), check_key(dst)
            if not src or not dst:
                raise ValueError('移す元と移す先のキーを選んでください')
            if src == dst:
                raise ValueError('移す先が同じキーです')
            if not isinstance(phrases, list) or not phrases:
                raise ValueError('移す語句を入力してください')
            phrases = [check_phrase(src, p) for p in phrases]
            if rows is not None and not self.are_rows(rows):
                raise ValueError('行の指定が正しくありません')
        except ValueError as e:
            self.fail(str(e))
            return None
        belongs = lambda s: base_name(s) == base
        move = lambda s, text: move_phrases(text, src, dst, phrases, template_keys(s, self.shared['templates'], FIXED_SECTIONS))
        if rows is not None:
            changed = self.rewrite_rows(rows, belongs, move)
            if not changed:
                self.fail(f'選んだ行の{base}の{src}に「{phrases[0]}」はありません')
                return None
            logger.info(f"Moved phrases in rows: {base}: {src} -> {dst} {phrases} (rows: {changed})")
            return {'changed': changed, 'other_rows': 0, 'other_projects': 0}
        registered = any(belongs(p['section']) and p['key'] == src and p['phrase'] in phrases for p in self.shared['phrases'])
        before, after = rewritten(self.df, belongs, move)
        changed = int((before != after).any(axis=1).sum())
        others = []
        for path, table in self.other_tables():
            old, new = rewritten(table, belongs, move)
            rows = (old != new).any(axis=1)
            if rows.any():
                table[list(new.columns)] = new
                others.append((path, table, rows))
        other_rows = sum(int(rows.sum()) for _, _, rows in others)
        if not registered and not changed and not other_rows:
            self.fail(f'{base} の {src} に「{phrases[0]}」はありません（どのプロジェクトにも共用辞書にも）')
            return None
        if registered:
            self.shared = move_registered(self.shared, belongs, src, dst, phrases)
            self.save_shared()
        if changed:
            self.df[list(after.columns)] = after
        for path, table, rows in others:
            self.rewrite_saved(path, table, rows)
        logger.info(f"Moved phrases: {base}: {src} -> {dst} {phrases} (rows: {changed}, other projects: {len(others)}, {other_rows} rows)")
        return {'changed': changed, 'other_rows': other_rows, 'other_projects': len(others)}

    def merge_renamed_key(self):
        """起動時: 前のキー face を今のキー head へまとめる（RENAMED_KEY。どの段落も）。共用辞書（確定タグの並び・語句・kind）と、
        保存済みの全プロジェクトの表・キャプション・単語のマークの設定（前の表は table.json.bak に控える）。face の無いものは書かない。
        書き直したプロジェクトの数を返す（書けなかったプロジェクトは飛ばす）"""
        src, dst = RENAMED_KEY
        shared = rename_shared_key(self.shared, src, dst)
        if shared != self.shared:
            self.shared = shared
            try:
                self.save_shared()
            except OSError as e:
                logger.warning(f"Failed to merge {src} into {dst} in the shared dictionary: {e}")
        merge = lambda s, text: merge_key(text, src, dst, template_keys(s, self.shared['templates'], FIXED_SECTIONS))
        projects = 0
        for path, table in self.other_tables():
            old, new = rewritten(table, lambda s: True, merge)
            rows = (old != new).any(axis=1)
            marks = read_auto_marks(path)
            renamed = renamed_mark_key(marks, src, dst)
            if not rows.any() and renamed == marks:
                continue
            table[list(new.columns)] = new
            try:
                self.rewrite_saved(path, table, rows, renamed)
            except OSError as e:
                logger.warning(f"Failed to merge {src} into {dst}: {path} ({e})")
                continue
            projects += 1
        logger.info(f"Merged key: {src} -> {dst} (projects: {projects})")
        return projects

    def move_head_part_states(self):
        """起動時に1回だけ: 確定タグにheadのある段落（girl・girl Bなど）のlooksの語句のうち、顔と髪の部位を名指しするもの
        （names_head_part。飾り・手・視線の語句は除く）をheadへ移す（PART_STATE_KEYS。0.6.14で部位の今の状態をheadにした）。
        移し方・しるし（PART_STATES_FILE）・返す数はmove_named_onceと同じ"""
        src, dst = PART_STATE_KEYS
        has_head = lambda s: dst in template_keys(s, self.shared['templates'], FIXED_SECTIONS)
        return self.move_named_once(PART_STATES_FILE, has_head, src, dst, names_head_part, self.shared, 'part states')

    def move_overlays(self):
        """起動時に1回だけ: 共用辞書の確定タグのpictureにoverlayを足し（extraの次に）、pictureのextraの語句のうち、画像の上に
        描いた物を名指しするもの（names_overlay。吹き出し・文字・効果音・隠しなど）をoverlayへ移す（OVERLAY_KEYS。0.6.18で、
        場面の物と画像の上に描いた物を分けた）。移し方・しるし（OVERLAYS_FILE）・返す数はmove_named_onceと同じ"""
        src, dst = OVERLAY_KEYS
        shared = add_template_key(self.shared, 'picture', src, dst)
        return self.move_named_once(OVERLAYS_FILE, lambda s: s == 'picture', src, dst, names_overlay, shared, 'overlays')

    def move_effect_symbols(self):
        """起動時に1回だけ: pictureのextraの語句のうち、記号として描いたハート・星・キラキラ（names_effect_symbol）をoverlayへ移す
        （OVERLAY_KEYS。0.6.25で、登場人物に見えていない記号の多くを画像の上に描いた物にした。確定タグのoverlayは、0.6.18の移し替え
        （move_overlays）で足してある）。移し方・しるし（EFFECT_SYMBOLS_FILE）・返す数はmove_named_onceと同じ"""
        src, dst = OVERLAY_KEYS
        return self.move_named_once(EFFECT_SYMBOLS_FILE, lambda s: s == 'picture', src, dst, names_effect_symbol, self.shared,
                                    'effect symbols')

    def drop_extra_character_overlaps(self):
        """起動時に1回だけ: 保存済みの全プロジェクトの表の、pictureのextraの語句のうち、同じ行の人物の段落（pictureとactionの
        ほか。elseも）の語句と重なるもの（drop_character_overlaps。語の形の違いは問わない）を外す（0.6.26で、人物の段落に書いた
        ことをextraでくり返した語句を外すようにした）。表とキャプションを書き直し（前の表はtable.json.bakに控える）、外すものの
        ないプロジェクトは書かない。共用辞書の語句は触らない。終えたらdata_workにしるし（EXTRA_OVERLAPS_FILE）を書き、2回目の
        起動からは何もしない。書き直したプロジェクトの数を返す（書けなかったものがあれば、しるしは書かず、次の起動でまた外す）"""
        done = self.data_work_dir / EXTRA_OVERLAPS_FILE
        if done.exists():
            return 0
        projects, failed = 0, False
        for path, table in self.other_tables():
            sections = section_names(table) if 'サムネイル' in table.columns else []
            if 'picture' not in sections:
                continue
            others = [s for s in sections if s not in FIXED_SECTIONS]
            before = table['picture'].map(to_text)
            after = pd.Series([drop_character_overlaps(text, [to_text(table.at[i, s]) for s in others])
                               for i, text in before.items()], index=before.index)
            rows = before != after
            if not rows.any():
                continue
            table['picture'] = after
            try:
                self.rewrite_saved(path, table, rows)
            except OSError as e:
                logger.warning(f"Failed to drop overlaps of picture extra with characters: {path} ({e})")
                failed = True
                continue
            projects += 1
        if not failed:
            try:
                done.parent.mkdir(parents=True, exist_ok=True)
                done.write_text('picture extra: dropped overlaps with characters\n', encoding='utf-8')
            except OSError as e:
                logger.warning(f"Failed to write {done}: {e}")
        logger.info(f"Dropped overlaps of picture extra with characters (projects: {projects})")
        return projects

    def move_named_once(self, done_name, belongs, src, dst, names, shared, label):
        """起動時に1回だけ: belongs(段落)が真の段落のキーsrcの語句のうち、names(語句)が真のものをdstへ移す。共用辞書（shared。
        確定タグを足したものなど）の語句と、保存済みの全プロジェクトの表・キャプション・単語のマークの設定（前の表は
        table.json.bakに控える）。移すものの無いプロジェクトは書かない。終えたらdata_workにしるし（done_name）を書き、2回目の
        起動からは何もしない（そのあとsrcに書いた語句は、書いたとおりに残す）。書き直したプロジェクトの数を返す（書けなかった
        ものがあれば、しるしは書かず、次の起動でまた移す）"""
        done = self.data_work_dir / done_name
        if done.exists():
            return 0
        phrases = [p['phrase'] for p in shared['phrases'] if belongs(p['section']) and p['key'] == src and names(p['phrase'])]
        shared = move_registered(shared, belongs, src, dst, phrases) if phrases else shared
        failed = False
        if shared != self.shared:
            self.shared = shared
            try:
                self.save_shared()
            except OSError as e:
                logger.warning(f"Failed to move {label} from {src} to {dst} in the shared dictionary: {e}")
                failed = True
        keys = lambda s: template_keys(s, self.shared['templates'], FIXED_SECTIONS)
        projects = 0
        for path, table in self.other_tables():
            old, new = rewritten(table, belongs, lambda s, text: move_named(text, src, dst, keys(s), names))
            rows = (old != new).any(axis=1)
            marks = read_auto_marks(path)
            moved = moved_mark_key(marks, belongs, src, dst, names)
            if not rows.any() and moved == marks:
                continue
            table[list(new.columns)] = new
            try:
                self.rewrite_saved(path, table, rows, moved)
            except OSError as e:
                logger.warning(f"Failed to move {label} from {src} to {dst}: {path} ({e})")
                failed = True
                continue
            projects += 1
        if not failed:
            try:
                done.parent.mkdir(parents=True, exist_ok=True)
                done.write_text(f'{src} -> {dst}\n', encoding='utf-8')
            except OSError as e:
                logger.warning(f"Failed to write {done}: {e}")
        logger.info(f"Moved {label}: {src} -> {dst} (projects: {projects})")
        return projects

    def are_rows(self, rows):
        """rowsが、開いているプロジェクトの行のindexの並び（1つ以上）か"""
        return isinstance(rows, list) and bool(rows) and all(self.is_row(r) for r in rows)

    def rewrite_rows(self, rows, belongs, rewrite):
        """開いているプロジェクトの行rows（帯の語句の操作で選んだ行）の、belongs(段落) が真の段落の入力をrewrite(段落, 入力) で
        書き換える（保存はまだ）。入力を変えた行の数を返す（変わる行が無ければ、何も書かない）"""
        before, after = rewritten(self.df.loc[list(dict.fromkeys(rows))], belongs, rewrite)
        changed = (before != after).any(axis=1)
        if changed.any():
            self.df.loc[after.index[changed], list(after.columns)] = after[changed]
        return int(changed.sum())

    def rewrite_saved(self, path, table, rows, auto_marks=None):
        """保存済みの他プロジェクトの表を書き直す（前の表は table.json.bak に控える）。rows（真の行）のキャプションも書き直す。
        auto_marks（単語のマークの設定）を渡さなければ、今の設定のまま"""
        auto_marks = read_auto_marks(path) if auto_marks is None else auto_marks
        shutil.copy2(path, path.with_name(f'{TABLE_FILE}.bak'))
        write_json(path, table_to_json(table, auto_marks))
        sections = section_names(table)
        for record in table[rows].to_dict('records'):
            folder = path.parent / ('captions_dead' if to_flag(record['is_dead']) else 'captions')
            folder.mkdir(exist_ok=True)
            caption_path = folder / f"{Path(record['サムネイル']).stem}{CAPTION_EXT}"
            caption_path.write_text(self.caption_of(record, sections), encoding='utf-8', newline='\n')

    def replace_phrases(self, section, key, phrases, new, rows=None):
        """段落 section（A, B を除いた名前が同じ段落すべて）のキー key の語句 phrases を、語句 new 1つにする（今ある語句でもよい）

        actionはキーなし（keyが空）の文を置き換える（replace_sentences: カンマで区切った語句の続きで比べるので、カンマの入った
        文の全体も、文のカンマの前までも置き換えられる。文末の「.」を外して比べ、行の「.」は残す）。置き換えた行の
        actionは、確定したときと同じく並べ直す（同じ文は1つに）。
        開いているプロジェクトの全行（削除済みも）と、共用辞書のその段落の語句を置き換える。入力を変えた行の数を返す（失敗はNone）。
        rows（行のindexの並び。帯の語句の操作で、全選択でないときに選んだ行）を渡すと、開いているプロジェクトのその行だけを
        置き換え、共用辞書は変えない（その行に語句が無ければ失敗）
        """
        self.last_error = ''
        try:
            base = check_section_name(section)
            key = check_key(key)
            sentences = base == ACTION and not key  # actionのキーなしの文（語句の操作では、置換だけ）
            if not key and not sentences:
                raise ValueError('置き換えるキーを選んでください')
            if not isinstance(phrases, list) or not phrases:
                raise ValueError('置き換える語句を入力してください')
            if not isinstance(new, str) or not new.strip():
                raise ValueError('置換後の語句を入力してください')
            check = check_sentence if sentences else (lambda p: check_phrase(key, p))
            new = check(new)
            phrases = [p for p in dict.fromkeys(map(check, phrases)) if p != new]
            if not phrases:
                raise ValueError('置換後の語句が今と同じです')
            if rows is not None and not self.are_rows(rows):
                raise ValueError('行の指定が正しくありません')
        except ValueError as e:
            self.fail(str(e))
            return None
        belongs = lambda s: base_name(s) == base
        if sentences:
            hit = lambda p: not p['key'] and replace_sentence_line(p['phrase'], phrases, new) != p['phrase']
            rewrite = lambda text: reordered_sentences(text, replace_sentences(text, phrases, new))
        else:
            hit = lambda p: p['key'] == key and p['phrase'] in phrases
            rewrite = lambda text: replace_phrases(text, key, phrases, new)
        if rows is not None:
            changed = self.rewrite_rows(rows, belongs, lambda s, text: rewrite(text))
            if not changed:
                self.fail(f'選んだ行の{f"{base}の{key}" if key else base}に「{phrases[0]}」はありません')
                return None
            logger.info(f"Replaced phrases in rows: {base}: {key}: {phrases} -> {new} (rows: {changed})")
            return changed
        registered = any(belongs(p['section']) and hit(p) for p in self.shared['phrases'])
        sections = [s for s in section_names(self.df) if belongs(s)] if 'サムネイル' in self.df.columns else []
        before = self.df[sections].map(to_text)
        after = before.map(rewrite)
        changed = int((before != after).any(axis=1).sum())
        if not registered and not changed:
            where = f'{base} の {key}' if key else base
            self.fail(f'{where} に「{phrases[0]}」はありません（開いているプロジェクトにも共用辞書にも）')
            return None
        if registered:
            self.shared = (replace_registered_sentences(self.shared, belongs, phrases, new) if sentences
                           else replace_registered(self.shared, belongs, key, phrases, new))
            self.save_shared()
        if changed:
            self.df[sections] = after
        logger.info(f"Replaced phrases: {base}: {key}: {phrases} -> {new} (rows: {changed})")
        return changed

    def verb_subjects(self):
        """文の主語になる名前: 人物などの段落（固定の段落と else を除く）の名前と、A, B を除いた名前"""
        names = [s for s in section_names(self.df) if s not in FIXED_SECTIONS and base_name(s) != OTHERS]
        return tuple(sorted({*names, *map(base_name, names)}))

    def action_lines(self):
        """削除済みでない行の action の文 [((行, 画像名), 文)]（表の順）"""
        if 'action' not in self.df.columns:
            return []
        return [((int(i), r['サムネイル']), line) for i, r in zip(self.df.index, self.df.to_dict('records'))
                if not to_flag(r['is_dead']) for line in to_text(r['action']).splitlines() if line.strip()]

    def verb_target(self):
        """action の文で多い方の動詞の形（verbs の PROGRESSIVE / PRESENT。同じ数・文が無ければ None）"""
        return majority(count_forms([line for _, line in self.action_lines()], self.verb_subjects()))

    def verb_forms(self, target=None):
        """action の文の動詞の形（is doing / does）を動詞ごとに数え、それぞれ多い方にそろえる案 {counts, verbs, changes}

        削除済みの行は除く。同じ数の動詞は target の形にする（無ければ案は無い。画面がどちらにするか聞く）。
        counts: 形ごとの数（全部の動詞）。verbs: [{verb, progressive, present, target}]（直す文のある動詞と、
        同じ数でまだ形の決まらない動詞。ABC 順）。changes: [{index, name, before, after, sure, verbs}]（文ごと。
        sure が False は、機械では迷う文。verbs はその文で変わる動詞）。target が違えば None
        """
        self.last_error = ''
        if target not in (None, PROGRESSIVE, PRESENT):
            self.fail(f'そろえる形が正しくありません: {target}')
            return None
        counts, targets, changes = survey(self.action_lines(), self.verb_subjects(), target)
        changed = {verb for *_, verbs in changes for verb in verbs}
        return {'counts': {form: sum(n[form] for n in counts.values()) for form in (PROGRESSIVE, PRESENT)},
                'verbs': [{'verb': verb, **counts[verb], 'target': targets[verb]} for verb in sorted(counts)
                          if targets[verb] is None or verb in changed],
                'changes': [{'index': index, 'name': name, 'before': before, 'after': after, 'sure': sure,
                             'verbs': list(verbs)} for (index, name), before, after, sure, verbs in changes]}

    def apply_verb_forms(self, changes):
        """verb_forms の案のうち選んだもの [{index, before, after}] を入れる（その文がまだあるときだけ）

        まとめて直すので、書き換えた時刻（📍）は付けない。入力を変えた行の数を返す（失敗は None）
        """
        self.last_error = ''
        valid = isinstance(changes, list) and all(
            isinstance(c, dict) and isinstance(c.get('index'), int) and isinstance(c.get('before'), str)
            and isinstance(c.get('after'), str) and '\n' not in c['after'] for c in changes)
        if not valid:
            self.fail('直す文の指定が正しくありません')
            return None
        swaps = {}
        for c in changes:
            if self.is_row(c['index']) and 'action' in self.df.columns:
                swaps.setdefault(c['index'], {})[c['before']] = c['after']
        changed = 0
        for index, pairs in swaps.items():
            text = to_text(self.df.at[index, 'action'])
            new = '\n'.join(pairs.get(line, line) for line in text.split('\n'))
            if new != text:
                self.df.at[index, 'action'] = new
                changed += 1
        logger.info(f"Unified verb forms (rows: {changed})")
        return changed

    def group(self, key, phrases, name='', affix='', exclusive=True):
        """同じキーの語句に kind を付与する（語句1つでもよい。共用辞書に無い語句は、使っている段落で入れる）。名前・前後の決まり
        （prefix / suffix）・排他制限を付けられる（名前を付けると、語句をほかの kind の一覧から移す。名前を付けなければ、語句の
        入っている kind に足し、その kind の名前と排他制限のまま）"""
        def change(shared):
            k = check_key(key)
            if not k:
                raise ValueError('キーのない文には kind を付与できません')
            named = self.check_kind_name(shared, *check_group_traits(name, affix, exclusive))
            if not isinstance(phrases, list) or not all(isinstance(p, str) for p in phrases):
                raise ValueError('語句の指定が正しくありません')
            wanted = list(dict.fromkeys(phrases))
            if not wanted:
                raise ValueError('kind を付与する語句を選んでください')
            phrase_usage, _ = self.usage()
            used = [t for t in phrase_usage if t[1] == k and t[2] in wanted]
            known = {t[2] for t in used} | {p['phrase'] for p in shared['phrases'] if p['key'] == k}
            unknown = [p for p in wanted if p not in known]
            if unknown:
                raise ValueError(f'「{k}: {unknown[0]}」は辞書にありません')
            return group_phrases(register_phrases(shared, used), k, wanted, *named)
        return self.update_shared(change)

    def name_group(self, key, phrase, name, affix, exclusive=True):
        """phrase（一覧か前後の決まりで仲間の語句）の入っている kind の名前・前後の決まり・排他制限を変える（名前が空白だけなら番号に戻す）"""
        def change(shared):
            k = check_key(key)
            named = self.check_kind_name(shared, *check_group_traits(name, affix, exclusive))
            if not isinstance(phrase, str) or group_of(shared['groups'], k, phrase) is None:
                raise ValueError('その語句には kind がありません')
            return name_group(shared, k, phrase, *named)
        return self.update_shared(change)

    def check_kind_name(self, shared, name, affix, exclusive):
        """前後の決まりの無い kind の名前は、キーと同じにできない（.looks はキー looks の kind になる）。(名前, 決まり, 排他制限) を返す"""
        phrase_usage, _ = self.usage()
        keys = ({k for keys in shared['templates'].values() for k in keys} | {t[1] for t in phrase_usage}
                | {p['key'] for p in shared['phrases']})
        if not affix and name.strip() in keys - {''}:
            raise ValueError(f'「.{name.strip()}」はキーと同じ名前なので、kind の名前に使えません（suffix か prefix にするか、ほかの名前に）')
        return name, affix, exclusive

    def ungroup(self, pairs):
        """語句を kind から外す（語句も前後の決まりも無くなった kind は消える）"""
        return self.update_shared(lambda shared: ungroup_phrases(shared, pairs_of(pairs)))

    def delete_group(self, key, name, affix):
        """キー・名前・前後の決まり（印）で決めた kind を消す（仲間の語句は辞書と入力にそのまま。仲間の語句が無い kind も消せる）"""
        def change(shared):
            k = check_key(key)
            if not isinstance(name, str) or not isinstance(affix, str):
                raise ValueError('kind の指定が正しくありません')
            kept = delete_group(shared, k, name, affix)
            if len(kept['groups']) == len(shared['groups']):
                raise ValueError('その kind はありません')
            return kept
        return self.update_shared(change)

    def drop_orphan_kinds(self):
        """起動時: 仲間の語句が1つも無い kind（一覧の語句も決まりに合う語句も、どの保存済みのプロジェクトでも使っておらず、共用辞書にも無い）
        を消して保存する。消した kind の印を返す"""
        phrase_usage, _ = self.usage()
        phrases = {(k, p) for _, k, p in phrase_usage} | {(p['key'], p['phrase']) for p in self.shared['phrases']}
        kept = drop_orphan_groups(self.shared['groups'], phrases)
        dropped = [label(g) for g in self.shared['groups'] if g not in kept]
        if dropped:
            self.shared = {**self.shared, 'groups': kept}
            self.save_shared()
            logger.info(f"Removed orphan kinds: {', '.join(dropped)}")
        return dropped

    def separate_same_stems(self, alive, taken):
        """拡張子だけ違う画像の名前を変える（separated_names）: 画像とサムネイルの名前を変え、画像と同じ名前の.txtは
        新しい名前にも写す。下書きの答えと、欄に入れた下書きの記録と、preview_lstは、どちらの画像のものか分からないので写さない。
        改名できなかった画像はそのまま。
        ({元の名前: 新しい名前}, ['画像名: 理由'])"""
        renamed, failed = {}, []
        for old, new in separated_names(alive, taken).items():
            moved = []
            try:
                for src, dst in [(self.image_dir / old, self.image_dir / new), (self.thumbnail_file(old), self.thumbnail_file(new))]:
                    if src.exists():
                        src.rename(dst)
                        moved.append((src, dst))
            except OSError as e:
                for src, dst in reversed(moved):
                    dst.rename(src)
                failed.append(f'{old}: {e}')
                continue
            renamed[old] = new
            logger.info(f"Renamed an image that differs only in extension: {old} -> {new}")
            hint, copied = (self.image_dir / f"{Path(name).stem}{HINT_EXT}" for name in (old, new))
            if hint.is_file() and not copied.exists():
                try:
                    shutil.copyfile(hint, copied)
                except OSError as e:
                    failed.append(f'{old}の.txt: {e}')
        return renamed, failed

    def manage_dead_alive_status(self):
        """表を作り直す: 元フォルダにある画像は生きている行、表やサムネイルにだけ残る画像は削除済みの行
        （入力・マーク・書き換えた時刻は前の行から引き継ぐ）。そのあとキャプションの txt を、生きている行は captions、
        削除済みの行は captions_dead へ移す（サムネイルは画面が表示するときに作る。読み込みを待たせないため）
        """
        alive = ({f.name for f in self.image_dir.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS}
                 if self.image_dir.exists() else set())
        # サムネイル（t_<画像名>）だけが残っている画像も、削除済みの行として出す
        thumbnails = ({f.name[2:] for f in self.data_work_target.iterdir()
                       if f.name.startswith('t_') and f.suffix.lower() in IMAGE_EXTENSIONS}
                      if self.data_work_target.exists() else set())
        # 画像名ごとの前の行（1回だけ引く。画像名が文字列でない行は捨てる）
        has_table = 'サムネイル' in self.df.columns
        existing = {}
        for record in self.df.to_dict('records') if has_table else []:
            if isinstance(record['サムネイル'], str):
                existing.setdefault(record['サムネイル'], record)
        # 拡張子だけ違う画像は、名前順で先の1つのほかの名前を変える（前の行・サムネイルも新しい名前へ）
        self.renamed_images, self.rename_failed = self.separate_same_stems(alive, set(existing) | thumbnails)
        for old, new in self.renamed_images.items():
            alive = (alive - {old}) | {new}
            if old in thumbnails:
                thumbnails = (thumbnails - {old}) | {new}
            if old in existing:
                existing[new] = existing.pop(old)
        # 段落: 保存済みの表があればその段落を保つ（外した人物などの段落を戻さない）。固定の段落は必ず先頭に置く
        # 新規プロジェクトは既定の段落（DEFAULT_SECTIONS）から始める
        sections = with_fixed_sections(section_names(self.df)) if has_table else list(DEFAULT_SECTIONS)
        names = sorted(set(existing) | alive | thumbnails)
        self.df = pd.DataFrame([carried_row(name, name not in alive, existing.get(name, {}), sections) for name in names],
                               columns=FIXED_COLUMNS + sections)
        for name in names:
            self.move_caption(name, name in alive)
        logger.info(f"Managed dead/alive status: {len(alive)} alive, {len(names) - len(alive)} dead, total: {len(names)}")

    def move_caption(self, image_name, alive):
        """キャプションの txt を、生きている行は captions_dead → captions、削除済みの行は captions → captions_dead へ移す
        （移す先にあれば置き換える。移す元が無ければ何もしない）
        """
        file_name = f"{Path(image_name).stem}{CAPTION_EXT}"
        src, dst = (self.captions_dead_dir, self.captions_dir) if alive else (self.captions_dir, self.captions_dead_dir)
        state = 'alive' if alive else 'dead'
        try:
            if (src / file_name).exists():
                (src / file_name).replace(dst / file_name)
                logger.info(f"Moved caption to {state}: {image_name}")
        except Exception as e:
            logger.error(f"Failed to move caption to {state} for {image_name}: {e}")

    def remove_dead(self):
        """削除済みの行を表から消して保存する（行番号は画面の行位置とそろうよう振り直す）。消した行の数を返す（失敗は False）

        その行のサムネイルも消す（残っていると、次の読み込みで削除済みの行として戻る）
        """
        self.last_error = ''
        if self.df.empty:
            return self.fail('データがありません')
        dead = self.df['is_dead'].map(to_flag).astype(bool)
        if not dead.any():
            return self.fail('削除済み画像がありません')
        for name in self.df.loc[dead, 'サムネイル']:
            self.thumbnail_file(name).unlink(missing_ok=True)
        before = len(self.df)
        self.df = self.df[~dead].reset_index(drop=True)
        removed = before - len(self.df)
        logger.info(f"Removed {removed} dead rows. Total rows: {before} -> {len(self.df)}")
        self.save_data()
        return removed

    def delete_images(self, names):
        """画像削除: 選んだ行の画像（と同じ名前の.txt）をOSのごみ箱へ移し、その行を削除済みにする（入力は残し、キャプションは
        captions_dead へ）。もう削除済みの行は飛ばす。{deleted: 移した画像, skipped: 飛ばした画像, failed: 移せなかったものと理由}
        を返す（何も移せなければ False）

        移す前にサムネイルを data_work に残す（削除済みの行に画像を出し、読み込み直しても削除済みの行として残すため）
        """
        self.last_error = ''
        if self.image_dir is None or self.df.empty:
            return self.fail('データがありません')
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
            return self.fail('画像を削除する行を選んでください')
        rows = {name: i for i, name in self.df['サムネイル'].items() if isinstance(name, str)}
        unknown = [n for n in names if n not in rows]
        if unknown:
            return self.fail(f'表に無い画像です: {unknown[0]}')
        wanted = list(dict.fromkeys(names))
        skipped = [n for n in wanted if to_flag(self.df.at[rows[n], 'is_dead'])]
        if len(skipped) == len(wanted):
            return self.fail('選んだ行は、どれも削除済みです')
        deleted, failed = [], []
        for name in (n for n in wanted if n not in skipped):
            image = self.image_dir / name
            try:
                if image.exists():
                    self.keep_thumbnail(image)
                    trash(image)
            except Exception as e:
                failed.append(f'{name}（{e}）')
                continue
            self.df.at[rows[name], 'is_dead'] = True
            self.move_caption(name, False)
            deleted.append(name)
            hint = image.with_name(f'{Path(name).stem}{HINT_EXT}')
            try:
                if hint.is_file():
                    trash(hint)
            except Exception as e:
                failed.append(f'{name}の.txt（{e}）')
        logger.info(f"Deleted images to the trash: {deleted} (skipped: {skipped}, failed: {failed})")
        if not deleted:
            return self.fail(f"ごみ箱へ移せませんでした: {'、'.join(failed)}")
        return {'deleted': deleted, 'skipped': skipped, 'failed': failed}

    def keep_thumbnail(self, image_path):
        """画像のサムネイルを data_work に残す（長辺 600px 以下の画像はサムネイルを作らないので、元画像の写しを置く）"""
        if self.create_thumbnail(image_path) == image_path:
            shutil.copy2(image_path, self.thumbnail_file(image_path.name))

    def thumbnail_file(self, image_name):
        """サムネイルのパス（生成済みかは問わない）"""
        return self.data_work_target / f"t_{image_name}"

    def is_known_image(self, image_name):
        """表に載っている画像か（画像配信はこれに限る）"""
        if self.image_dir is None or 'サムネイル' not in self.df.columns:
            return False
        return bool((self.df['サムネイル'] == image_name).any())

    def create_thumbnail(self, image_path):
        """サムネイル作成。表示に使うパスを返す

        サムネイルの mtime は元画像の mtime に揃えておき、一致しなければ（元画像を差し替えたら）作り直す
        """
        thumb_path = self.thumbnail_file(image_path.name)

        if not image_path.exists():
            # 元画像が無い（削除済み）: 残っているサムネイルを使う
            return thumb_path if thumb_path.exists() else image_path

        source_stat = image_path.stat()
        if thumb_path.exists() and thumb_path.stat().st_mtime_ns == source_stat.st_mtime_ns:
            return thumb_path

        try:
            with Image.open(image_path) as img:
                # サイズチェック
                width, height = img.size
                if max(width, height) <= 600:
                    # リサイズ不要、元ファイルパス返す（小さく差し替えられた画像の古いサムネイルは消す）
                    if thumb_path.exists():
                        thumb_path.unlink()
                    return image_path

                # リサイズ実行（同時に要求されても壊れないよう、一時ファイルに書いてから置き換える）
                img.thumbnail((600, 600), Image.Resampling.LANCZOS)
                tmp_path = thumb_path.with_name(f".tmp{threading.get_ident()}_{thumb_path.name}")
                img.save(tmp_path, quality=85)
                os.utime(tmp_path, ns=(source_stat.st_atime_ns, source_stat.st_mtime_ns))
                os.replace(tmp_path, thumb_path)
                logger.info(f"Created thumbnail: {thumb_path}")
                return thumb_path

        except Exception as e:
            logger.error(f"Failed to create thumbnail for {image_path}: {e}")
            return image_path

    def subjects(self):
        """人物などの段落（固定の段落以外）を表の並びで"""
        return [s for s in section_names(self.df) if s not in FIXED_SECTIONS]

    def add_section(self, name):
        """人物などの段落を足す（入力は空）。同じ名前があれば A, B, … を付け（今ある無印は A に改名）、その隣に置く。無ければ末尾"""
        self.last_error = ''
        if self.image_dir is None:
            return self.fail('先にプロジェクトを読み込んでください')
        try:
            name = check_section_name(name)
            if name in FIXED_SECTIONS:
                raise ValueError(f'「{name}」は固定の段落です')
            renames, name = name_for_new(name, self.subjects())
        except ValueError as e:
            return self.fail(str(e))
        if name in self.df.columns:
            return self.fail(f'段落「{name}」は既にあります')
        self.df = self.df.rename(columns=renames)
        self.df.insert(insert_position(name, list(self.df.columns)), name, '')
        logger.info(f"Added section: {name} (renamed: {renames})")
        return True

    def rename_section(self, old, new):
        """段落の名前を変える（入力はそのまま）。固定の段落は改名できない"""
        self.last_error = ''
        if old in FIXED_SECTIONS:
            return self.fail(f'「{old}」は固定の段落なので改名できません')
        if old not in section_names(self.df):
            return self.fail(f'段落「{old}」がありません')
        try:
            new = check_section_name(new)
        except ValueError as e:
            return self.fail(str(e))
        if new != old and new in self.df.columns:
            return self.fail(f'段落「{new}」は既にあります')
        self.df = self.df.rename(columns={old: new})
        logger.info(f"Renamed section: {old} -> {new}")
        return True

    def remove_section(self, name):
        """段落を表から外す（その段落の入力も消える）。固定の段落は外せない"""
        self.last_error = ''
        if name in FIXED_SECTIONS:
            return self.fail(f'「{name}」は固定の段落なので外せません')
        if name not in section_names(self.df):
            return self.fail(f'段落「{name}」がありません')
        self.df = self.df.drop(columns=[name])
        logger.info(f"Removed section: {name}")
        return True

    def is_row(self, row_index):
        return type(row_index) is int and row_index in self.df.index

    def update_text(self, row_index, section, text):
        """入力を書き換える（表にある行・段落に、文字列だけ書く）。中身が変われば、その行の書き換えた時刻を付ける"""
        if section not in section_names(self.df) or not self.is_row(row_index) or not isinstance(text, str):
            return False
        text = normalize_newlines(text)
        if text != to_text(self.df.at[row_index, section]):
            self.df.at[row_index, section] = text
            self.mark_edited(row_index)
        return True

    def mark_edited(self, row_index):
        """行の「最後に書き換えた時刻」を今にする（📍 続きへと、書き漏らし探しに使う。保存で table.json に書く）

        後で書いた行ほど大きくする（時計の刻みが粗くて前の記録と同じか前なら、前の記録の 1ms 後）
        """
        latest = max((to_text(t) for t in self.df['edited_at']), default='')
        now = datetime.now()
        stamp = max(now, datetime.fromisoformat(latest) + timedelta(milliseconds=1)) if latest else now
        self.df.at[row_index, 'edited_at'] = stamp.isoformat(timespec='milliseconds')

    def clear_rows(self, rows):
        """選んだ行の入力（キャプション）を、全部の段落で消す（⏹の右の🧹）。マークと書き換えた時刻はそのまま（複数行への
        ボタンは📍に数えない）。前の下書き（Qwen・museが欄に入れたもの）の記録も消す（残すと、あとで同じ語句を書いたとき、
        前の下書きと見なして消してしまう）。Qwen・museの答え（hint_by_qwen）は残す"""
        self.last_error = ''
        if not isinstance(rows, list) or not rows or not all(self.is_row(r) for r in rows):
            return self.fail('行の指定が正しくありません')
        sections = section_names(self.df)
        for row in dict.fromkeys(rows):
            for section in sections:
                self.df.at[row, section] = ''
            name = self.df.at[row, 'サムネイル']
            if self.drafts_file(name).is_file():
                self.save_drafts(name, {})
        logger.info(f"Cleared the captions of {len(set(rows))} rows")
        return True

    def edit_rows(self, rows, section, text, edit, edit_sentence):
        """複数行の段落に、入力1行分（キー: 語句, 語句）の語句をまとめて足す・消す（edit(入力, キー, 語句)）。actionのキーなしの
        文は、カンマで分けず1文ずつ（edit_sentence(入力, 文)。edit_units）"""
        self.last_error = ''
        if section not in section_names(self.df):
            return self.fail(f'段落「{section}」がありません')
        if not isinstance(rows, list) or not rows or not all(self.is_row(r) for r in rows):
            return self.fail('行の指定が正しくありません')
        key, units, sentences = edit_units(section, text if isinstance(text, str) else '')
        if not units:
            return self.fail('語句を入力してください')
        step = edit_sentence if sentences else (lambda current, phrase: edit(current, key, phrase))
        for r in dict.fromkeys(rows):
            self.df.at[r, section] = reduce(step, units, to_text(self.df.at[r, section]))
        return True

    def add_to_rows(self, rows, section, text):
        """語句の操作の追加で語句を足す。排他制限のkindの別の語句がある行には、その語句を足さない（actionのキーなしの文は、
        カンマで分けず1文を1行で足す。排他制限は無いので、いつも足す）

        足さなかった語句のある行の数を返す（失敗は None）
        """
        groups = self.shared['groups']

        def add(current, key, phrase):
            return current if blocked_by(groups, current, key, phrase) else add_phrase(current, key, phrase)

        if not self.edit_rows(rows, section, text, add, add_sentence):
            return None
        key, phrases, sentences = edit_units(section, text)

        def has_all(r):
            return sentences or set(phrases) <= {p for k, p in phrases_of(to_text(self.df.at[r, section])) if k == key}

        return sum(1 for r in dict.fromkeys(rows) if not has_all(r))

    def choose(self, rows, section, key, phrase, group, on):
        """ボタンでの選択: 複数行の段落の key の行に、group の語句を1つだけ置く（on でなければ group の語句を消す）"""
        self.last_error = ''
        if section not in section_names(self.df):
            return self.fail(f'段落「{section}」がありません')
        if not isinstance(rows, list) or not rows or not all(self.is_row(r) for r in rows):
            return self.fail('行の指定が正しくありません')
        valid_group = isinstance(group, list) and all(isinstance(p, str) and p for p in group)
        if not (isinstance(key, str) and key and valid_group and phrase in group and isinstance(on, bool)):
            return self.fail('選択の指定が正しくありません')
        for r in dict.fromkeys(rows):
            self.df.at[r, section] = set_choice(to_text(self.df.at[r, section]), key, phrase, group, on, TARGETED)
        return True

    def mark_rows(self, rows, column, change, check):
        """複数行のマークを書き換える（check でマークを検証してから）"""
        self.last_error = ''
        if not isinstance(rows, list) or not rows or not all(self.is_row(r) for r in rows):
            return self.fail('行の指定が正しくありません')
        try:
            check()
        except ValueError as e:
            return self.fail(str(e))
        for r in dict.fromkeys(rows):
            self.df.at[r, column] = change(to_text(self.df.at[r, column]))
        return True

    def set_mark(self, rows, mark):
        """排他のマーク（番号0〜11。Noneなら外す）を複数行に付ける"""
        return self.mark_rows(rows, 'mark', lambda _: one_text(mark), lambda: check_one(mark))

    def set_marks(self, rows, mark, on):
        """複数のマーク（番号0〜11）を複数行に付ける・外す"""
        def check():
            check_number(mark)
            if not isinstance(on, bool):
                raise ValueError('付けるか外すかの指定が正しくありません')
        return self.mark_rows(rows, 'marks', lambda marks: toggle_many(marks, mark, on), check)

    def clear_marks(self, column):
        """マークの列（mark / marks）を全行で消す"""
        self.last_error = ''
        if column not in ('mark', 'marks'):
            return self.fail(f'マークの列ではありません: {column}')
        if 'サムネイル' in self.df.columns:
            self.df[column] = ''
        return True

    def set_auto_mark(self, index, mark):
        """単語のマーク（番号0〜23）の設定を{section（A, Bを除いた段落の名前。anyはどの段落でも）, key（キーなしは空。anyは空）,
        phrase（*は何文字でも）}にする

        None なら外す。行には持たない（画面とサーバーが入力から付ける）。保存で table.json に書く。設定の一覧を返す（失敗は None）
        """
        self.last_error = ''
        try:
            check_number(index, AUTO_COUNT)
            if mark is not None:
                if not isinstance(mark, dict):
                    raise ValueError('単語のマークの設定が正しくありません')
                section = mark.get('section')
                if isinstance(section, str) and section.strip() == ANY:
                    # anyはどのキーの語句にも合わせるので、キーは空で持つ（anyは段落の名前に使えないので、名前の検証より先に）
                    mark = {'section': ANY, 'key': '', 'phrase': check_phrase('', mark.get('phrase'))}
                else:
                    key = check_key(mark.get('key'))
                    mark = {'section': check_section_name(section), 'key': key, 'phrase': check_phrase(key, mark.get('phrase'))}
        except ValueError as e:
            self.fail(str(e))
            return None
        self.auto_marks = [mark if i == index else m for i, m in enumerate(self.auto_marks)]
        return self.auto_marks

    def word_mark_phrase(self, mark):
        """単語のマークで行に入れる語句: * が無ければその語句。* があれば、合う語句（その段落（A, B も）のそのキー）のうち
        使用回数が最も多いもの（同数なら名前の順で先。候補の一覧と同じ並び。共用辞書だけの語句は 0 回）。無ければ None
        """
        if '*' not in mark['phrase']:
            return mark['phrase']

        def fits(section, key, phrase):
            return mark_hits(mark, section, key, phrase)

        usage, _ = self.usage()
        counts = Counter()
        for (section, key, phrase), n in usage.items():
            if fits(section, key, phrase):
                counts[phrase] += n
        for entry in self.shared['phrases']:
            if fits(entry['section'], entry['key'], entry['phrase']):
                counts[entry['phrase']] += 0
        return min(counts, key=lambda p: (-counts[p], p)) if counts else None

    def add_word_mark(self, rows, index):
        """行の①〜㉔を押す: 単語のマーク（番号index）の語句（word_mark_phrase）を、その段落のそのキーに足す（キーなしは文の行）

        入れる段落は、その段落（A, B を除いた名前）のうち、その行で入力のあるものが1つならそれ、ほかは表で先のもの
        （下書きの答えの当て方と同じ）。付いている行と、排他制限のkindの別の語句がある行には入れない。段落がanyなら入れない。
        1行だけに入れたときは、その行の書き換えとして時刻を付ける。(入れた語句, 入れなかった行の数) を返す（失敗は False）
        """
        self.last_error = ''
        try:
            check_number(index, AUTO_COUNT)
        except ValueError as e:
            return self.fail(str(e))
        if not isinstance(rows, list) or not rows or not all(self.is_row(r) for r in rows):
            return self.fail('行の指定が正しくありません')
        mark = self.auto_marks[index]
        if mark is None:
            return self.fail(f'{AUTO[index]} の語句が決まっていません（帯の {AUTO[index]} を右クリックで決めます）')
        if mark['section'] == ANY:
            return self.fail(f'{AUTO[index]}の段落はanyで、入れる段落が決まらないので、行には入れません')
        sections = section_names(self.df)
        if not any(base_name(s) == mark['section'] for s in sections):
            return self.fail(f'段落「{mark["section"]}」がありません')
        phrase = self.word_mark_phrase(mark)
        if phrase is None:
            return self.fail(f'{AUTO[index]} の語句（{mark["phrase"]}）に合う語句がまだありません')
        targets = list(dict.fromkeys(rows))
        put = []
        for r in targets:
            texts = {s: to_text(self.df.at[r, s]) for s in sections}
            section = match_section(mark['section'], sections, [s for s in sections if phrases_of(texts[s])])
            if index in auto_marks_of(texts, self.auto_marks) or blocked_by(self.shared['groups'], texts[section], mark['key'], phrase):
                continue
            self.df.at[r, section] = add_phrase(texts[section], mark['key'], phrase)
            put.append(r)
        if len(targets) == 1 and put:
            self.mark_edited(put[0])
        return phrase, len(targets) - len(put)

    def row_texts(self, record, sections):
        """キャプションに使う入力・characters・書き出す段落の名前 {段落: 名前}。picture に characters（入力のある人物の段落から）を入れる

        人物などの段落は、同じ名前（A, B を除く）で入力のある段落が1つなら、A, B を除いた名前で書き出す（guy A だけ → guy）
        """
        texts = {s: to_text(record[s]) for s in sections}
        present = [s for s in sections if s not in FIXED_SECTIONS and phrases_of(texts[s])]
        names = {**{s: s for s in sections}, **display_names(present)}
        characters = characters_of([(names[s], texts[s]) for s in present])
        keys = self.shared['templates'].get('picture', [])
        if 'picture' in texts and 'characters' in keys:
            texts['picture'] = with_line(texts['picture'], 'characters', characters, keys)
        return texts, characters, names

    def caption_of(self, record, sections):
        """1行のキャプション（書き出す文面）"""
        texts, _, names = self.row_texts(record, sections)
        return render_caption([(names[s], texts[s]) for s in sections])

    def row_view(self, index, record, sections):
        """画面に渡す1行（入力・characters・キャプション・トークン数・下書きの答え・preview_lstのキャプション）"""
        texts, characters, names = self.row_texts(record, sections)
        caption = render_caption([(names[s], texts[s]) for s in sections])
        return {'index': int(index), 'サムネイル': record['サムネイル'], 'is_dead': to_flag(record['is_dead']),
                'texts': {s: to_text(record[s]) for s in sections}, 'characters': characters,
                'draft_hint': self.draft_hints.get(record['サムネイル'], ''), 'last_caption': self.last_caption(record, sections),
                'mark': one_number(to_text(record['mark'])), 'marks': many_numbers(to_text(record['marks'])),
                'edited_at': to_text(record['edited_at']), 'caption': caption, 'tokens': token_counter.count(caption)}

    def last_caption(self, record, sections):
        """preview_lstに出すキャプション: 上書きで変わる前の入力（残していない段落は今の入力）のキャプション。残していなければNone
        （残したのが空の入力なら空の文字列。画面は←applyで空に戻せる）"""
        last = self.last_states.get(record['サムネイル'])
        if not last:
            return None
        return self.caption_of({**record, **{s: t for s, t in last['texts'].items() if s in sections}}, sections)

    def row_views(self, indexes):
        sections = section_names(self.df)
        return [self.row_view(i, self.df.loc[i].to_dict(), sections) for i in dict.fromkeys(indexes)]

    def save_draft_hint(self, image_name, text):
        """下書きの答え（Qwen・muse）を data_work/<フォルダ名>/qwen/<画像名>.txt に残す（同じ画像は上書き）"""
        folder = self.data_work_target / DRAFT_DIR
        folder.mkdir(exist_ok=True)
        (folder / f"{Path(image_name).stem}{HINT_EXT}").write_text(text, encoding='utf-8', newline='\n')
        self.draft_hints[image_name] = text

    def draft_fill(self, row_index, url, mode='mark_overwrite', drafter='comfyui'):
        """ComfyUI（drafterがcomfyui。--qwen。2段で）かmuse（drafterがmuse。--muse。1回で）に下書きさせる。modeが
        〜_overwrite（🔄🎲）なら答えで欄を上書きし（apply_answer）、〜_draft（📝🪙）なら答えをhint_by_qwenに残すだけ（あとで←apply）

        空でないキャプションの行をSAMPLE_COUNT（32）行選ぶ（その行と削除済みの行と、actionの行が空行を除いて2行以下の行は除く）。
        modeがmark_〜（🔄📝）なら、単語と複数のマークの両方を共有する行 → 単語だけ・複数だけを共有する行を同じ数ずつ →
        単語の残り → 複数の残り → 排他のマークが同じ行 → ほかの行の順にランダムに、random_〜（🎲🪙）ならほかの全部の行から
        ランダムに。選んだ行のうち、頼む文に近いEXAMPLE_COUNT（8）行を1段目の見本に、残りの行（WORD_ROW_COUNT（24）行）で
        よく使う語句を2段目に渡す。その行に書いてあるもの（前の下書きは除く）を入れたひな形も1段目に送る（どのボタンも答えで
        置き換えるので、そのまま残してとは頼まず、参考にして全部書き直すよう頼む）。museには、見本・よく使う語句・書いてある
        ものを1回の頼みにまとめ、頼む文の直前に、中身は画像からだけ書くという1文（muse.CONTENT_RULE）を足して送る。
        見本が足りなければ（0でも）、足りない分を公開の例（public_samples.SCENES）からランダムに補う（公開の例からは語句を
        数えない）。(画面に渡す1行, 入れた段落, 補った公開の例の数)を返す。
        行・画像の問題はValueError、ComfyUI・museの問題はOSError（繋がらない・時間切れ）かRuntimeError（実行の失敗）
        """
        if mode not in DRAFT_MODES:
            raise ValueError(f'見本の選び方が正しくありません: {mode}')
        if not self.is_row(row_index):
            raise ValueError('行がありません')
        sections = section_names(self.df)
        records = self.df.to_dict('records')
        position = list(self.df.index).index(row_index)
        name = records[position]['サムネイル']
        if to_flag(records[position]['is_dead']) or not (self.image_dir / name).is_file():
            raise ValueError(f'{name} は元の画像がありません')
        def usable(r):  # 見本にできる行: 削除済みでなく、actionが3行以上（2行以下の行は情報が少ないので見本にしない）
            return not to_flag(r['is_dead']) and not is_sparse(to_text(r.get(ACTION)))

        others = [(i, r) for i, r in enumerate(records) if i != position and usable(r)]
        captions = [(i, self.caption_of(r, sections)) for i, r in others]
        if mode.startswith('random_'):  # 🎲🪙
            picked = pick_random_samples([caption for _, caption in captions])
        else:  # 🔄📝（同じマークの行を先に）
            def marks_of(r):
                words = set(auto_marks_of({s: to_text(r[s]) for s in sections}, self.auto_marks))
                return words, to_text(r['mark']), set(many_numbers(to_text(r['marks'])))

            def rows_in(rows):
                return [(i, c) for i, c in captions if i in rows]

            words, one, many = marks_of(records[position])
            marks = {i: marks_of(r) for i, r in others}
            word = {i for i, _ in captions if words & marks[i][0]}  # 単語のマークを共有する行
            multi = {i for i, _ in captions if many & marks[i][2]}  # 複数のマークを共有する行
            same = {i for i, _ in captions if one and marks[i][1] == one}  # 排他のマークが同じ行
            # 単語と複数の両方 → 単語だけ・複数だけを同じ数ずつ → 単語の残り → 複数の残り → 排他 → ほかの行
            picked = pick_tiered_samples([[rows_in(word & multi)], [rows_in(word - multi), rows_in(multi - word)],
                                          [rows_in(word)], [rows_in(multi)], [rows_in(same)], [captions]])
        # 選んだ行は、頼む文に近いものほど後ろ。後ろの EXAMPLE_COUNT 行が見本、残りの行から語句を数える
        examples, rest = picked[-EXAMPLE_COUNT:], picked[:-EXAMPLE_COUNT]
        target = self.verb_target()  # action の文で多い方の動詞の形（文の例と、公開の例の文に使う）
        public = self.public_captions(EXAMPLE_COUNT - len(examples), target)  # 足りない分（頼む文から遠い前の方に置く）
        examples = [*public, *examples]
        keys = {s: template_keys(s, self.shared['templates'], FIXED_SECTIONS) for s in sections}
        # 送るのは押したときに書いてあるもの。入れるときは答えが来てから読み直す（待つ間に書いたものも残す）。
        # どのボタンも答えで置き換える（📝🪙はあとで←applyで）ので、「そのまま残して」とは頼まず、参考にして全部書き直すよう頼む
        written, note = self.written_and_note(self.own_texts(row_index, sections, name), sections, keys)
        example = SENTENCE_EXAMPLES.get(target, SENTENCE_EXAMPLE)  # 文の例は、多い方の動詞の形
        # picture の view は、ボタンと同じ組（🎥 と、👀 はプロジェクトの人物の段落の POV）から1つずつ選ばせ、答えも整える
        groups = view_groups(choice['phrase'] for choice in pov_choices(pov_names(self.subjects())))
        image = jpeg_of(self.image_dir / name)
        system = system_prompt([(s, keys[s]) for s in sections], example, groups)
        frequent = frequent_words(rest, {s: template_keys(s, self.shared['templates'], FIXED_SECTIONS) for s in WORD_SECTIONS})
        if drafter == 'muse':  # museには1回で頼む（よく使う語句も見本のあとに入れ、頼む文の直前に中身は画像からだけ書く1文を足す）
            answer = muse.generate(url, image, user_prompt(examples, written, note, frequent, muse.CONTENT_RULE, REWRITE_INTRO), system)
        else:  # ComfyUIには2段で頼む（1段目に見本と頼む文、2段目に1段目の思考とよく使う語句）
            answer = comfyui.generate(url, image, f"{self.dir_name}_{Path(name).stem}.jpg", user_prompt(examples, written, note, intro=REWRITE_INTRO),
                              system, frequent)
        self.save_draft_hint(name, answer)
        logger.info(f"{drafter} drafted {name} ({mode})")
        filled = self.apply_answer(row_index, answer) if mode.endswith('_overwrite') else []
        return self.row_views([row_index])[0], filled, len(public)

    def apply_answer(self, row_index, answer):
        """答えanswerで、その行の欄を上書きする（🔄🎲と、hint_by_qwenの←apply）。入れた段落を返す

        前の下書き（前に下書きで入れて、そのあと直していないもの）を消してから、答えにあるキーと文を、入力があっても置き換える
        （答えに無いキーは残し、外れる単語のマークの語句は足し直す）。欄が変われば、変わる前の入力と前の下書きの記録を
        preview_lstに残す（1つだけ）
        """
        sections = section_names(self.df)
        name = self.df.at[row_index, 'サムネイル']
        keys = {s: template_keys(s, self.shared['templates'], FIXED_SECTIONS) for s in sections}
        groups = view_groups(choice['phrase'] for choice in pov_choices(pov_names(self.subjects())))
        before = {s: to_text(self.df.at[row_index, s]) for s in sections}
        drafts = self.read_drafts(name)
        texts = {s: clear_drafts(before[s], drafts.get(s, {})) for s in sections}
        present = [s for s in sections if phrases_of(texts[s])]  # 答えのguy:は、この行で入力のあるguy（1つなら）に当てる
        # 答えを表の段落に当てる（表に無い段落は捨てる）。pictureのviewは、ボタンと同じく組ごとに1つ（どの組にも無い語句は
        # 捨てる）。actionの文は、1文ずつに分けて「.」で終え、昇順に並べる。pictureのextraには、キャプションのほかの所
        # （答えのほかの行と、この行の入力）と重なる語句を入れない
        matched = ((match_section(block, sections, present), lines) for block, lines in parse_caption(answer))
        blocks = drop_overlaps([(section, tidy_view(lines, groups) if section == VIEW[0]
                                 else tidy_sentences(lines) if section == ACTION else lines)
                                for section, lines in matched if section is not None], texts)
        added = {}
        for section, lines in blocks:
            texts[section], put = fill_section(texts[section], lines, keys[section], overwrite=True)
            drafted = added.setdefault(section, {'keys': {}, 'sentences': []})
            drafted['keys'].update(put['keys'])
            drafted['sentences'] += put['sentences']
        texts = keep_word_marks(before, texts, self.auto_marks, keys)
        changed = [s for s in sections if texts[s] != before[s]]
        if changed:
            self.save_last(name, {'texts': before, 'drafts': drafts})
        for section in changed:
            self.update_text(row_index, section, texts[section])
        added = {s: d for s, d in added.items() if d['keys'] or d['sentences']}
        self.save_drafts(name, added)
        logger.info(f"Applied the answer to {name}: {sorted(added)}")
        return [s for s in sections if s in added]

    def apply_last(self, row_index):
        """preview_lstの←apply: その行の欄を、上書きで変わる前の入力にそのまま戻し、前の下書きの記録も戻す。戻す前の入力と
        記録をpreview_lstに残す（押すたびに入れ替わる）。変わった段落を返す（preview_lstに無い段落は今のまま）"""
        sections = section_names(self.df)
        name = self.df.at[row_index, 'サムネイル']
        last = self.last_states.get(name)
        if not last:
            raise ValueError(f'{name}にはpreview_lstがありません')
        before = {s: to_text(self.df.at[row_index, s]) for s in sections}
        self.save_last(name, {'texts': before, 'drafts': self.read_drafts(name)})
        changed = [s for s in sections if s in last['texts'] and last['texts'][s] != before[s]]
        for section in changed:
            self.update_text(row_index, section, last['texts'][section])
        self.save_drafts(name, last.get('drafts') or {})
        logger.info(f"Brought back the fields before the overwrite: {name}: {changed}")
        return changed

    def apply_draft(self, row_index, source):
        """←apply: sourceがanswerならhint_by_qwenの答えで欄を上書きし（apply_answer）、lastならpreview_lstに戻す
        （apply_last）。(画面に渡す1行, 変わった段落)を返す。行・元の問題はValueError"""
        if source not in ('answer', 'last'):
            raise ValueError(f'←applyの元が正しくありません: {source}')
        if not self.is_row(row_index):
            raise ValueError('行がありません')
        name = self.df.at[row_index, 'サムネイル']
        if source == 'last':
            filled = self.apply_last(row_index)
        elif self.draft_hints.get(name):
            filled = self.apply_answer(row_index, self.draft_hints[name])
        else:
            raise ValueError(f'{name}には下書きの答えがありません')
        return self.row_views([row_index])[0], filled

    def save_last(self, image_name, state):
        """preview_lst（上書きで変わる前の入力と、前の下書きの記録）をdata_work/<フォルダ名>/qwen/<画像名>.last.jsonに残す
        （1つだけ。前のものは置き換える）"""
        path = self.data_work_target / DRAFT_DIR / f"{Path(image_name).stem}{LAST_EXT}"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')
        self.last_states[image_name] = state

    def own_texts(self, row_index, sections, image_name):
        """その行の入力から、前に下書きで入れて、そのあと直していないもの（前の下書き）を消したもの {段落: 入力}"""
        drafts = self.read_drafts(image_name)
        return {s: clear_drafts(to_text(self.df.at[row_index, s]), drafts.get(s, {})) for s in sections}

    def written_and_note(self, own, sections, keys):
        """送る「書いてあるもの」と、誰がいるかを伝える1文（own: 前の下書きを消した入力 {段落: 入力}）

        自分で書いた人物などの段落があれば、characters（1 girl など）を入れ、空の人物などの段落は送らない（誰がいるかは
        分かっているので、空の段落を埋めさせない）。無ければ今までどおり全部の段落を送り、1文は付けない
        """
        people = [s for s in sections if s not in FIXED_SECTIONS and phrases_of(own[s])]
        names = {**{s: s for s in sections}, **display_names(people)}
        characters = characters_of([(names[s], own[s]) for s in people])
        if not characters:
            return written_skeleton([(s, keys[s], own[s]) for s in sections]), ''
        picture_keys = keys.get('picture', [])
        texts = ({**own, 'picture': with_line(own['picture'], 'characters', characters, picture_keys)}
                 if 'characters' in picture_keys else own)
        shown = [s for s in sections if s in FIXED_SECTIONS or s in people]
        return (written_skeleton([(s, keys[s], texts[s]) for s in shown]),
                characters_note(characters, reference_words([(names[s], own[s]) for s in people])))

    def public_captions(self, count, target):
        """公開の例（public_samples.SCENES）からランダムに count 個のキャプション（足りなければある分だけ。0 以下なら []）

        action の文は s を省いた現在形で書いてあるので、target（プロジェクトで多い方の動詞の形）があればその形に直す
        """
        scenes = random.sample(list(SCENES.values()), max(0, min(count, len(SCENES))))
        return [self.caption_of(scene_in_form(scene, target), list(scene)) for scene in scenes]

    def drafts_file(self, image_name):
        """下書きで欄に入れたもの（前の下書き）の置き場: data_work/<フォルダ名>/qwen/<画像名>.json"""
        return self.data_work_target / DRAFT_DIR / f"{Path(image_name).stem}.json"

    def read_drafts(self, image_name):
        """前の下書き {段落: {'keys': {キー: 値}, 'sentences': [文]}}（無い・壊れているときは空）"""
        try:
            return json.loads(self.drafts_file(image_name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def save_drafts(self, image_name, drafts):
        path = self.drafts_file(image_name)
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(drafts, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')

    def save_data(self):
        """データ保存"""
        if self.image_dir is None:
            raise ValueError('先にプロジェクトを読み込んでください')

        # 保存前に重複チェック（行番号は画面の行位置と揃うよう振り直す）
        if not self.df.empty:
            original_len = len(self.df)
            self.df = self.df.drop_duplicates(subset=['サムネイル'], keep='first').reset_index(drop=True)
            if original_len != len(self.df):
                logger.warning(f"Removed {original_len - len(self.df)} duplicate rows before saving")

        # 表
        write_json(self.data_out_target / TABLE_FILE, table_to_json(self.df, self.auto_marks))

        # captionsディレクトリ作成
        self.captions_dir.mkdir(exist_ok=True)

        # txtファイル保存（改行は LF。削除済み画像は captions_dead へ）
        sections = section_names(self.df)
        for record in self.df.to_dict('records'):
            folder = self.captions_dead_dir if to_flag(record['is_dead']) else self.captions_dir
            caption_path = folder / f"{Path(record['サムネイル']).stem}{CAPTION_EXT}"
            caption_path.write_text(self.caption_of(record, sections), encoding='utf-8', newline='\n')

        logger.info(f"Data saved: {len(self.df)} rows, {len(sections)} sections")

# グローバルインスタンス
caption_tool = CaptionTool()

@app.route('/')
def index():
    return render_template('index.html')

def load_report():
    """読み込みで、拡張子だけ違う画像の名前を変えたもの（renamed: [[元の名前, 新しい名前]]）と、変えられなかったもの（rename_failed）"""
    return {'renamed': [list(pair) for pair in caption_tool.renamed_images.items()], 'rename_failed': caption_tool.rename_failed}

@app.route('/get_existing_projects')
def get_existing_projects():
    """既存プロジェクト一覧取得"""
    data_out_dir = caption_tool.data_out_dir

    if not data_out_dir.exists():
        return jsonify({'projects': []})

    projects = []
    for item in data_out_dir.iterdir():
        if item.is_dir():
            tgt_path_file = item / "tgt_path.txt"
            image_path = ""
            if tgt_path_file.exists():
                try:
                    image_path = tgt_path_file.read_text(encoding='utf-8').strip()
                except Exception as e:
                    logger.warning(f"Failed to read tgt_path.txt: {e}")

            projects.append({
                'name': item.name,
                'image_path': image_path
            })

    logger.info(f"Found {len(projects)} projects")
    return jsonify({'projects': projects})

@app.route('/load_existing_project', methods=['POST'])
def load_existing_project():
    """既存プロジェクト読み込み"""
    data = request.get_json()
    project_name = data.get('project_name')

    if not project_name:
        return jsonify({'success': False, 'message': 'Project name required'})

    # プロジェクト名は data_out 直下のフォルダ名だけ（../ 等で外を読ませない）
    if Path(project_name).name != project_name or project_name in ('.', '..'):
        return jsonify({'success': False, 'message': 'Invalid project name'})

    data_out_dir = caption_tool.data_out_dir / project_name
    tgt_path_file = data_out_dir / "tgt_path.txt"

    if not tgt_path_file.exists():
        return jsonify({'success': False, 'message': 'tgt_path.txt not found'})

    try:
        image_dir = tgt_path_file.read_text(encoding='utf-8').strip()
        caption_tool.setup_directories(image_dir)
        caption_tool.load_data()
        return jsonify({
            'success': True,
            'message': 'Project loaded successfully',
            'image_dir': image_dir,
            **load_report()
        })
    except Exception as e:
        logger.error(f"Failed to load existing project: {e}")
        return jsonify({'success': False, 'message': str(e)})

@app.route('/rename_project', methods=['POST'])
def rename_project():
    """プロジェクトの改名API（{name}）。image_dir: 改名した画像フォルダ、project_name: 新しい名前"""
    data = request.get_json() or {}
    if not caption_tool.rename_project(data.get('name')):
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'message': '', 'image_dir': str(caption_tool.image_dir),
                    'project_name': caption_tool.dir_name, **load_report()})

@app.route('/load_directory', methods=['POST'])
def load_directory():
    """ディレクトリ読み込み"""
    data = request.get_json()
    image_dir = data.get('image_dir')

    try:
        caption_tool.setup_directories(image_dir)
        caption_tool.load_data()
        return jsonify({'success': True, 'message': 'Directory loaded successfully', **load_report()})
    except Exception as e:
        logger.error(f"Failed to load directory: {e}")
        return jsonify({'success': False, 'message': str(e)})

@app.route('/choose_directory', methods=['POST'])
def choose_directory():
    """このPCでフォルダを選ぶ窓を開く（{initial}: 選び始めるフォルダ）。path: 選んだフォルダ（やめたら空）"""
    if request.remote_addr not in LOCAL_ADDRESSES:
        return jsonify({'success': False,
                        'message': 'フォルダを選ぶ窓は、このアプリを動かしている PC からだけ使えます。パスを入力してください'})
    data = request.get_json() or {}
    initial = data.get('initial').strip().strip('"\'') if isinstance(data.get('initial'), str) else ''
    try:
        path = ask_directory(initial if initial and Path(initial).is_dir() else '')
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        logger.error(f"Failed to open the folder dialog: {e}")
        return jsonify({'success': False, 'message': f'フォルダを選ぶ窓を開けません（{e}）。パスを入力してください'})
    return jsonify({'success': True, 'path': str(Path(path)) if path else ''})

@app.route('/get_table_data')
def get_table_data():
    """テーブルデータ取得

    sections: 段落の並び。data: 行ごとの {index, サムネイル, is_dead, texts, characters, caption, tokens}
    サムネイル列は画像ファイル名（URL はフロントで /thumbnail/<名前>, /image/<名前> を組み立てる）
    tokens はトークナイザーの準備ができるまで null。view_choices は view のボタン（🎥 の組と、人物ごとの 👀）
    others_section は確定タグを持たない段落（else）の名前。candidate_groups は語句の候補をまとめる名前の組（女性・男性）
    """
    df = caption_tool.df
    drafter, drafter_url = drafter_of(app.config)
    common = {'token_limit': TOKEN_LIMIT, 'templates': caption_tool.shared['templates'], 'fixed_sections': FIXED_SECTIONS,
              'auto_keys': AUTO_KEYS, 'others_section': OTHERS, 'candidate_groups': CANDIDATE_GROUPS,
              'view_choices': {'camera': CAMERA_GROUPS, 'camera_emoji': CAMERA_EMOJI, 'targeted': TARGETED,
                               'pov': pov_choices(pov_names(caption_tool.subjects()))},
              'mark_choices': {'one': ONE, 'many': MANY, 'auto': AUTO}, 'auto_marks': caption_tool.auto_marks,
              'can_draft': bool(drafter_url), 'drafter': drafter, 'draft_samples': SAMPLE_COUNT, 'draft_examples': EXAMPLE_COUNT,
              'draft_public': len(SCENES), 'draft_sparse_lines': SPARSE_ACTION_LINES}
    if 'サムネイル' not in df.columns:
        return jsonify({'sections': [], 'data': [], **common})

    sections = section_names(df)
    data = [caption_tool.row_view(index, record, sections) for index, record in zip(df.index, df.to_dict('records'), strict=True)]
    return jsonify({'sections': sections, 'data': data, **common})

@app.route('/thumbnail/<filename>')
def serve_thumbnail(filename):
    """サムネイル画像配信（filename は元画像名）。初めて表示するときに作る（元画像が更新されていれば作り直す）

    長辺 600px 以下の画像は元画像。元画像が消えた削除済み画像は、残っているサムネイル
    """
    if not caption_tool.is_known_image(filename):
        return "Image not found", 404

    path = caption_tool.create_thumbnail(caption_tool.image_dir / filename)
    if path.exists():
        return send_file(path.resolve())

    return "Image not found", 404

@app.route('/image/<filename>')
def serve_image(filename):
    """元画像配信（元画像が無い削除済み画像はサムネイル）"""
    if not caption_tool.is_known_image(filename):
        return "Image not found", 404

    for path in [caption_tool.image_dir / filename, caption_tool.thumbnail_file(filename)]:
        if path.exists():
            return send_file(path.resolve())

    return "Image not found", 404

@app.route('/get_dictionary')
def get_dictionary():
    """辞書（phrases: 語句、words: キーなしの文の単語、templates: 確定タグ、groups: kind）

    使用回数の多い順で、共用辞書だけのものは 0 回
    """
    return jsonify(caption_tool.dictionary())

def dictionary_result(success, message):
    """共用辞書を書き換える API の応答（成功なら新しい辞書も返す）"""
    if not success:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'message': message, 'dictionary': caption_tool.dictionary()})

@app.route('/register_entries', methods=['POST'])
def register_entries():
    """使っている語句・単語を共用辞書に入れる（{phrases: [{key, phrase}], words: [単語]}）"""
    data = request.get_json() or {}
    success = caption_tool.register_entries(data.get('phrases', []), data.get('words', []))
    return dictionary_result(success, '共用辞書に入れました')

@app.route('/add_entry', methods=['POST'])
def add_entry():
    """新しい語句を共用辞書に足す（{section, key, phrase}）"""
    data = request.get_json() or {}
    success = caption_tool.add_entry(data.get('section'), data.get('key'), data.get('phrase'))
    return dictionary_result(success, '共用辞書に足しました')

@app.route('/unregister_entries', methods=['POST'])
def unregister_entries():
    """語句・単語を共用辞書から消す（{phrases: [{key, phrase}], words: [単語]}）。入力はそのまま"""
    data = request.get_json() or {}
    success = caption_tool.unregister_entries(data.get('phrases', []), data.get('words', []))
    return dictionary_result(success, '共用辞書から消しました')

@app.route('/reset_shared', methods=['POST'])
def reset_shared():
    """辞書を初期化（辞書画面の帯の右端。0.7秒長押し）: 共用辞書を既定に戻す（入力はそのまま。前の共用辞書はshared.json.bak）"""
    backed_up = caption_tool.reset_shared()
    kept = '。前の共用辞書は shared.json.bak に控えました' if backed_up else ''
    return dictionary_result(backed_up is not None, f'共用辞書を初期化しました（入力はそのまま{kept}）')

@app.route('/rename_entry', methods=['POST'])
def rename_entry():
    """語句の改名（{key, old, new, in_project}）。changed: 開いているプロジェクトで入力を置き換えた行の数"""
    data = request.get_json() or {}
    changed = caption_tool.rename_entry(data.get('key'), data.get('old'), data.get('new'), data.get('in_project'))
    if changed is None:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'changed': changed, 'dictionary': caption_tool.dictionary()})


@app.route('/move_phrases', methods=['POST'])
def move_phrases_route():
    """語句の操作の移す（{section, from_key, to_key, phrases, rows?}）。changed: 開いているプロジェクトで入力を変えた行の数、
    other_rows・other_projects: 書き直した保存済みの他プロジェクトの行とプロジェクトの数。rows（選んだ行）を渡すと、
    開いているプロジェクトのその行だけを移し、辞書の代わりにrows: その行を返す"""
    data = request.get_json() or {}
    rows = data.get('rows')
    moved = caption_tool.move_phrases(data.get('section'), data.get('from_key'), data.get('to_key'), data.get('phrases'), rows)
    if moved is None:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    if rows is not None:
        return jsonify({'success': True, **moved, 'rows': caption_tool.row_views(rows)})
    return jsonify({'success': True, **moved, 'dictionary': caption_tool.dictionary()})


@app.route('/replace_phrases', methods=['POST'])
def replace_phrases_route():
    """キーの中で置き換える（帯の語句の操作の置換。actionはキーなし（keyが空）の文。{section, key, phrases, to_phrase, rows?}）。
    changed: 入力を変えた行の数。rows（選んだ行）を渡すと、開いているプロジェクトのその行だけを置き換え、辞書の代わりにrows: その行を返す"""
    data = request.get_json() or {}
    rows = data.get('rows')
    changed = caption_tool.replace_phrases(data.get('section'), data.get('key'), data.get('phrases'), data.get('to_phrase'), rows)
    if changed is None:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    if rows is not None:
        return jsonify({'success': True, 'changed': changed, 'rows': caption_tool.row_views(rows)})
    return jsonify({'success': True, 'changed': changed, 'dictionary': caption_tool.dictionary()})


@app.route('/verb_forms', methods=['POST'])
def verb_forms_route():
    """action の文の動詞の形（is doing / does）を動詞ごとに数え、そろえる案（{target?}: 同じ数の動詞の形。counts・verbs・changes）"""
    data = request.get_json() or {}
    forms = caption_tool.verb_forms(data.get('target'))
    if forms is None:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, **forms})

@app.route('/apply_verb_forms', methods=['POST'])
def apply_verb_forms_route():
    """verb_forms の案のうち選んだものを入れる（{changes: [{index, before, after}]}）。changed: 入力を変えた行の数"""
    data = request.get_json() or {}
    changed = caption_tool.apply_verb_forms(data.get('changes'))
    if changed is None:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'changed': changed})

@app.route('/group_phrases', methods=['POST'])
def group_phrases_api():
    """同じキーの語句に kind を付与する（{key, phrases, name, affix: prefix / suffix / 空, exclusive: 排他制限（無ければ真）}）"""
    data = request.get_json() or {}
    grouped = caption_tool.group(data.get('key'), data.get('phrases'), data.get('name'), data.get('affix'), data.get('exclusive'))
    return dictionary_result(grouped, 'kind を付与しました')

@app.route('/name_group', methods=['POST'])
def name_group_api():
    """kind の名前・前後の決まり・排他制限を変える（{key, phrase: 仲間の語句, name, affix: prefix / suffix / 空, exclusive}）"""
    data = request.get_json() or {}
    named = caption_tool.name_group(data.get('key'), data.get('phrase'), data.get('name'), data.get('affix'), data.get('exclusive'))
    return dictionary_result(named, 'kind を変えました')

@app.route('/ungroup_phrases', methods=['POST'])
def ungroup_phrases_api():
    """語句を kind から外す（{phrases: [{key, phrase}]}）"""
    data = request.get_json() or {}
    return dictionary_result(caption_tool.ungroup(data.get('phrases', [])), 'kind から外しました')

@app.route('/delete_group', methods=['POST'])
def delete_group_api():
    """kind を消す（{key, name, affix: prefix / suffix / 空}。仲間の語句は辞書と入力にそのまま）"""
    data = request.get_json() or {}
    return dictionary_result(caption_tool.delete_group(data.get('key'), data.get('name'), data.get('affix')), 'kind を消しました')

@app.route('/freeze', methods=['POST'])
def freeze_dictionary():
    """使用中の語句・単語を共用辞書に入れる"""
    try:
        added = caption_tool.freeze_dictionary()
        return jsonify({'success': True, 'added': added, 'message': f'共用辞書に {added} 件入れました'})
    except OSError as e:
        logger.error(f"Failed to freeze dictionary: {e}")
        return jsonify({'success': False, 'message': str(e)})

def drafter_of(config):
    """下書きを頼む先 (名前, 宛先): --museなら ('muse', museのサーバー)、--qwenなら ('comfyui', ComfyUI)、
    どちらも無ければ (None, None)"""
    if config.get('MUSE_URL'):
        return 'muse', config['MUSE_URL']
    if config.get('COMFYUI_URL'):
        return 'comfyui', config['COMFYUI_URL']
    return None, None

@app.route('/draft_fill', methods=['POST'])
def draft_fill():
    """🔄🎲📝🪙: Qwen（--qwen）かmuse（--muse）に下書きさせ、🔄🎲は答えで欄を上書きし、📝🪙は答えをhint_by_qwenに残すだけ
    （{row_index, mode: mark_overwrite（既定）/ random_overwrite / mark_draft / random_draft}。qwen版・muse版のときだけ）

    入れた段落と、行と、補った公開の例の数（public）を返す
    """
    drafter, url = drafter_of(app.config)
    if not url:
        return jsonify({'success': False, 'message': '下書きを頼む先がありません（--qwenか--museを付けて起動）'})
    data = request.get_json() or {}
    server = 'muse' if drafter == 'muse' else 'ComfyUI'
    try:
        row, filled, public = caption_tool.draft_fill(data.get('row_index'), url, data.get('mode', 'mark_overwrite'), drafter)
    except (ValueError, RuntimeError) as e:  # 行・画像の問題と、ComfyUI・museでの実行の失敗
        return jsonify({'success': False, 'message': str(e)})
    except TimeoutError as e:
        return jsonify({'success': False, 'message': f'{server}（{url}）の答えを待ちきれませんでした（{e}）'})
    except OSError as e:  # 繋がらない（URLError も含む）
        logger.error(f"Failed to reach {server} at {url}: {e}")
        start = 'muse startでサーバーを起動してください' if drafter == 'muse' else 'WSL で ComfyUI を起動してください'
        return jsonify({'success': False, 'message': f'{server}（{url}）に繋がりません。{start}（{e}）'})
    return jsonify({'success': True, 'row': row, 'filled': filled, 'public': public})

@app.route('/apply_draft', methods=['POST'])
def apply_draft():
    """←apply（{row_index, source: answer / last}）: answerはhint_by_qwenの答えで欄を上書きし（🔄と同じ入れ方）、lastは
    preview_lst（上書きで変わる前の入力）に戻す。どちらも、変わる前の入力をpreview_lstに残す。行と、変わった段落を返す"""
    data = request.get_json() or {}
    try:
        row, filled = caption_tool.apply_draft(data.get('row_index'), data.get('source'))
    except ValueError as e:
        return jsonify({'success': False, 'message': str(e)})
    return jsonify({'success': True, 'row': row, 'filled': filled})

@app.route('/update_text', methods=['POST'])
def update_text():
    """入力の更新（{row_index, section, text}）。更新後の characters・キャプション・トークン数・書き換えた時刻を返す"""
    data = request.get_json() or {}
    row_index = data.get('row_index')
    if not caption_tool.update_text(row_index, data.get('section'), data.get('text')):
        return jsonify({'success': False})
    row = caption_tool.row_views([row_index])[0]
    return jsonify({'success': True, 'characters': row['characters'], 'caption': row['caption'], 'tokens': row['tokens'],
                    'edited_at': row['edited_at']})

@app.route('/set_choice', methods=['POST'])
def set_choice_on_rows():
    """ボタンでの選択（{rows, section, key, phrase, group, on}）。group の語句は1つだけ残る

    1行だけに押したときは、その行の書き換えとして時刻を付ける（選んだ複数行へは、語句の操作と同じくまとめての作業なので付けない）
    """
    data = request.get_json() or {}
    rows = data.get('rows')
    if not caption_tool.choose(rows, data.get('section'), data.get('key'), data.get('phrase'), data.get('group'), data.get('on')):
        return jsonify({'success': False, 'message': caption_tool.last_error})
    if len(dict.fromkeys(rows)) == 1:
        caption_tool.mark_edited(rows[0])
    return jsonify({'success': True, 'rows': caption_tool.row_views(rows)})

@app.route('/set_mark', methods=['POST'])
def set_mark():
    """排他のマーク（{rows, mark}。markは番号0〜11（記号はmarks.pyのONE）、nullなら外す）"""
    data = request.get_json() or {}
    rows = data.get('rows')
    if not caption_tool.set_mark(rows, data.get('mark')):
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'rows': caption_tool.row_views(rows)})

@app.route('/set_marks', methods=['POST'])
def set_marks():
    """複数のマーク（{rows, mark, on}。markは番号0〜11（記号はmarks.pyのMANY））"""
    data = request.get_json() or {}
    rows = data.get('rows')
    if not caption_tool.set_marks(rows, data.get('mark'), data.get('on')):
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'rows': caption_tool.row_views(rows)})

@app.route('/clear_marks', methods=['POST'])
def clear_marks():
    """マークの列を全行で消す（{column}。mark か marks）"""
    data = request.get_json() or {}
    success = caption_tool.clear_marks(data.get('column'))
    return jsonify({'success': success, 'message': caption_tool.last_error})

@app.route('/set_auto_mark', methods=['POST'])
def set_auto_mark():
    """単語のマークの設定（{index: 0〜23, mark: {section（anyはどの段落でも）, key（キーなしは空）, phrase}かnull}）。プロジェクトごと
    （保存でtable.jsonに書く）
    """
    data = request.get_json() or {}
    marks = caption_tool.set_auto_mark(data.get('index'), data.get('mark'))
    if marks is None:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'auto_marks': marks})

@app.route('/add_word_mark', methods=['POST'])
def add_word_mark():
    """行の①〜㉔を押す（{rows, index}）: その番号の語句を行に入れる。入れた語句・入れなかった行の数と、行を返す"""
    data = request.get_json() or {}
    rows = data.get('rows')
    result = caption_tool.add_word_mark(rows, data.get('index'))
    if not result:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    phrase, skipped = result
    return jsonify({'success': True, 'rows': caption_tool.row_views(rows), 'phrase': phrase, 'skipped': skipped})

@app.route('/add_phrase', methods=['POST'])
def add_phrase_to_rows():
    """語句の操作の追加（選んだ複数行へ。{rows, section, text}。textは「キー: 語句, 語句」かキーなしの文）

    排他制限の kind の別の語句がある行には足さない（skipped: 足さなかった語句のある行の数）
    """
    data = request.get_json() or {}
    rows = data.get('rows')
    skipped = caption_tool.add_to_rows(rows, data.get('section'), data.get('text'))
    if skipped is None:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'rows': caption_tool.row_views(rows), 'skipped': skipped})

@app.route('/remove_phrase', methods=['POST'])
def remove_phrase_from_rows():
    """複数行から語句をまとめて消す（{rows, section, text}。actionのキーなしの文は、同じ文の行だけ消す）"""
    data = request.get_json() or {}
    rows = data.get('rows')
    if not caption_tool.edit_rows(rows, data.get('section'), data.get('text'), remove_phrase, remove_sentence):
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'rows': caption_tool.row_views(rows)})

@app.route('/clear_rows', methods=['POST'])
def clear_rows():
    """選んだ行の入力（キャプション）を、全部の段落でまとめて消す（{rows}。マークは残す。⏹の右の🧹）"""
    data = request.get_json() or {}
    rows = data.get('rows')
    if not caption_tool.clear_rows(rows):
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'rows': caption_tool.row_views(rows)})

@app.route('/add_section', methods=['POST'])
def add_section():
    """段落の追加API（{name}）"""
    data = request.get_json() or {}
    success = caption_tool.add_section(data.get('name'))
    return jsonify({'success': success, 'message': caption_tool.last_error})

@app.route('/rename_section', methods=['POST'])
def rename_section():
    """段落の改名API（{old, new}）"""
    data = request.get_json() or {}
    success = caption_tool.rename_section(data.get('old'), data.get('new'))
    return jsonify({'success': success, 'message': caption_tool.last_error})

@app.route('/remove_section', methods=['POST'])
def remove_section():
    """段落を表から外すAPI（{name}）"""
    data = request.get_json() or {}
    success = caption_tool.remove_section(data.get('name'))
    return jsonify({'success': success, 'message': caption_tool.last_error})

@app.route('/delete_images', methods=['POST'])
def delete_images():
    """画像削除: 選んだ行の画像を OS のごみ箱へ移し、その行を削除済みにする（入力は残す）"""
    data = request.get_json() or {}
    try:
        result = caption_tool.delete_images(data.get('names'))
    except Exception as e:
        logger.error(f"Failed to delete images: {e}")
        return jsonify({'success': False, 'message': str(e)})
    if not result:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    notes = ([f"削除済みの {len(result['skipped'])} 行は飛ばしました"] if result['skipped'] else []) + \
        ([f"ごみ箱へ移せなかったもの: {'、'.join(result['failed'])}"] if result['failed'] else [])
    message = '。'.join([f"{len(result['deleted'])} 枚の画像をごみ箱へ移しました（行は削除済み。入力は残ります）", *notes])
    return jsonify({'success': True, 'message': message, **result})

@app.route('/remove_all_dead', methods=['POST'])
def remove_all_dead():
    """削除済み画像に対応する表の行を完全に削除（あわせて保存）"""
    try:
        removed = caption_tool.remove_dead()
    except Exception as e:
        logger.error(f"Failed to remove dead images: {e}")
        return jsonify({'success': False, 'message': str(e)})
    if not removed:
        return jsonify({'success': False, 'message': caption_tool.last_error})
    return jsonify({'success': True, 'message': f'{removed}件の削除済み画像のデータを削除しました', 'removed_count': removed})

@app.route('/save_data', methods=['POST'])
def save_data():
    """データ保存API"""
    try:
        caption_tool.save_data()
        caption_tool.load_data()
        return jsonify({'success': True, 'message': 'Data saved successfully', **load_report()})
    except Exception as e:
        logger.error(f"Failed to save data: {e}")
        return jsonify({'success': False, 'message': str(e)})

def server_options(env):
    """起動設定（既定は 127.0.0.1 のみ。LAN へ公開するときは PICTAG_HOST=0.0.0.0）"""
    return {'host': env.get('PICTAG_HOST', '127.0.0.1'), 'port': 5000, 'debug': True}

def drafter_urls(argv):
    """起動の引数から、下書きを頼む先 {'COMFYUI_URL': ComfyUIの宛先, 'MUSE_URL': museの宛先}（付けていない方は None）。
    --qwenと--museはどちらか1つ。ComfyUIの宛先は--comfyui-url（既定は127.0.0.1:8189）、museは127.0.0.1:8001"""
    parser = argparse.ArgumentParser(description='pictag（Krea 2 の LoRA 学習用キャプション）')
    drafters = parser.add_mutually_exclusive_group()
    drafters.add_argument('--qwen', action='store_true', help='Qwen（ComfyUIのTextGenerate）に下書きを頼むボタン（🔄🎲📝🪙）を使う')
    drafters.add_argument('--muse', action='store_true',
                          help=f'muse（{muse.DEFAULT_URL}で動いているllama-server）に下書きを頼むボタン（🔄🎲📝🪙）を使う')
    parser.add_argument('--comfyui-url', default=comfyui.DEFAULT_URL, help=f'ComfyUI の宛先（既定は {comfyui.DEFAULT_URL}）')
    args = parser.parse_args(argv)
    return {'COMFYUI_URL': args.comfyui_url.rstrip('/') if args.qwen else None,
            'MUSE_URL': muse.DEFAULT_URL if args.muse else None}


def migrate_saved_data(tool):
    """起動したときに、前のデータを今の形にする: 前のキーfaceをheadへまとめ、顔と髪の部位の今の状態をlooksからheadへ、
    pictureのextraの画像の上に描いた物と記号のエフェクトをoverlayへ移し、extraの同じ行の人物の段落と重なる語句を外し（どれも
    1回だけ）、仲間の語句が1つも無いkind（オーファン）は消す"""
    tool.merge_renamed_key()
    tool.move_head_part_states()
    tool.move_overlays()
    tool.move_effect_symbols()
    tool.drop_extra_character_overlaps()
    tool.drop_orphan_kinds()


if __name__ == '__main__':
    app.config.update(drafter_urls(sys.argv[1:]))
    options = server_options(os.environ)
    # トークナイザーは裏で取得し、前のデータを今の形にする（migrate_saved_data）。debugのリローダーでは親プロセスでしない
    # （子プロセスと二重になるため）
    if not options['debug'] or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        token_counter.start_once(caption_tool.data_work_dir / TOKENIZER_FILE)
        migrate_saved_data(caption_tool)
    app.run(**options)
