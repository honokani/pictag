"""辞書（使用中の語句・共用辞書）と、入力への語句の足し引き

- 使用中の語句は全プロジェクトの入力から作る。新しい語句は使った時点で入り、どの画像からも消えたら消える
- 共用辞書（data_work/shared.json）は freeze や登録で語句を入れたもの。使われなくなっても残る。
  確定タグ（段落ごとのキーの並び）と kind（groups.py）も持つ。削除・改名は「キー: 語句」単位（どの段落のものも）。
  語句の操作の移す・置換は段落（A, Bも）単位
- キーなしの文（action など）は、文のほかに単語（girl / spread / girl's ...）も辞書に入れる
"""
import re
from collections import Counter
from functools import reduce

from caption_format import SENTENCE_END, parse_line, phrases_of, split_phrases, with_line
from groups import assigned, group_of, in_group, naming, normalize_groups
from marks import ANY

# 表の固定列と同じ名前と、単語のマークの「どの段落でも」（any）は、段落の名前に使えない
RESERVED_SECTIONS = {'サムネイル', 'is_dead', 'mark', 'marks', 'edited_at', ANY}

# 確定タグ: 段落ごとのキーの並び（空の欄にも出す）。段落の名前（A, B を除いた名前でも）の組が無い人物などの段落
# （guy / dog …）にはsubjectを使う。girlだけhead（顔と髪。変わらないものも、部位の今の状態（closed eyesなど）も。looksは人物全体の一時的なもの）をlooksの次に置く。
# pictureのextraはplaceに書かない場面の物、overlayは画像の上に描いた物（吹き出し・文字・隠し・ハートなどの記号など）
DEFAULT_TEMPLATES = {'picture': ['place', 'characters', 'vibes', 'view', 'extra', 'overlay'], 'subject': ['looks', 'clothes', 'body'],
                     'girl': ['looks', 'head', 'clothes', 'body']}
AUTO_KEYS = ['characters']  # 自動で作るキー（入力欄には出さない）
RENAMED_KEY = ('face', 'head')  # 前のキー → 今のキー（girl の face を head にした）。起動時に、どの段落の前のキーも今のキーへまとめる
# 顔と髪の部位の今の状態（closed eyesなど）を移す元 → 先（0.6.14でlooksからheadにした）。起動時に1回だけ、前のデータを移す
PART_STATE_KEYS = ('looks', 'head')
# 画像の上に描いた物（吹き出し・文字・隠しなど）を移す元 → 先（0.6.18でpictureのextraから分けた）。起動時に1回だけ、前のデータを移す
OVERLAY_KEYS = ('extra', 'overlay')

WORD = re.compile(r'[^\s,.;:!?"()\[\]]+')  # 単語（girl's のアポストロフィは残す）
# 顔と髪の部位の名前。headのある段落では、これを名指しする語句（closed eyes・open mouth・wet hair）は、部位の今の状態としてheadに書く
HEAD_PARTS = frozenset({'eye', 'eyes', 'eyebrow', 'eyebrows', 'eyelash', 'eyelashes', 'eyelid', 'eyelids', 'pupil', 'pupils',
                        'mouth', 'lip', 'lips', 'tooth', 'teeth', 'fang', 'fangs', 'tongue', 'cheek', 'cheeks', 'nose',
                        'ear', 'ears', 'hair', 'bangs'})
# 部位を名指ししてもheadに移さない語: 飾り（clothesに書く。blue hair tie）、手や腕（しぐさ。hand on cheek）、
# 視線（actionに書く。eye contact）
NOT_HEAD_STATES = frozenset({'tie', 'ties', 'ribbon', 'ribbons', 'clip', 'clips', 'band', 'bands', 'pin', 'pins', 'ornament',
                             'ornaments', 'bow', 'bows', 'scrunchie', 'scrunchies', 'flower', 'flowers', 'accessory',
                             'accessories', 'ring', 'rings', 'piercing', 'piercings', 'patch', 'hand', 'hands', 'finger',
                             'fingers', 'arm', 'arms', 'looking', 'contact', 'staring', 'gaze'})
# 画像の上に描いた物を名指しする語（names_overlay）: 吹き出し（speech・thoughtとbubble・balloonの両方。soap bubbles・hot air
# balloonは場面の物）、文字（末尾がtextで、場面の物に書いたもの（sign with text）でない）、字幕・擬音・透かし・署名、効果音
# （soundとeffect）、隠し（censorで始まる語。censored・mosaic censoring）
SPEECH_WORDS = frozenset({'speech', 'thought'})
BUBBLE_WORDS = frozenset({'bubble', 'bubbles', 'balloon', 'balloons'})
TEXT_WORDS = frozenset({'text', 'texts'})
PLACING_WORDS = frozenset({'on', 'with', 'in', 'of', 'at'})
OVERLAY_WORDS = frozenset({'subtitle', 'subtitles', 'onomatopoeia', 'sfx', 'watermark', 'watermarks', 'signature',
                           'signatures'})
EFFECT_WORDS = frozenset({'effect', 'effects'})
# 記号のエフェクト（names_effect_symbol）: 記号として描いたハート・星・キラキラ。記号の語が語句の終わりか、そのあとに場所・つなぎ・
# 記号の印の語（AROUND_WORDS・SYMBOL_MARKS）が続くとき、その語を語句の主（あるじ）とみる。主がハート・キラキラの語なら記号
# （pink hearts・hearts in the air・heart symbols）。星の語は夜空の星にも使うので、印（floating・effect・symbolなど）が付くときだけ
# （floating stars・star effect）。主でないもの（heart balloon・heart-shaped pillowなどの形の物）と、人物の部位（HEAD_PARTS）を
# 含む語句（sparkles in eyes。その人物の段落に書く）は除く。0.6.25で、登場人物に見えていない記号の多くを画像の上に描いた物にした
SYMBOL_WORDS = frozenset({'heart', 'hearts', 'star', 'stars', 'sparkle', 'sparkles'})
LONE_SYMBOL_WORDS = frozenset({'heart', 'hearts', 'sparkle', 'sparkles'})  # 主なら、それだけで記号
SYMBOL_MARKS = frozenset({'symbol', 'symbols', 'effect', 'effects', 'floating', 'spoken'})
AROUND_WORDS = frozenset({'in', 'on', 'at', 'around', 'above', 'over', 'behind', 'all', 'everywhere', 'and', 'or'})


def count_words(section_texts):
    """[(段落, 入力)] から (段落, キー, 語句) の使用回数を数える"""
    return Counter((section, key, phrase) for section, text in section_texts for key, phrase in phrases_of(text))


def sentence_words(text):
    """キーなしの文の単語"""
    return [word for key, phrase in phrases_of(text) if not key for word in WORD.findall(phrase)]


def count_sentence_words(section_texts):
    """[(段落, 入力)] から (段落, 単語) の使用回数を数える（キーなしの文だけ）"""
    return Counter((section, word) for section, text in section_texts for word in sentence_words(text))


def empty_shared():
    return {'templates': {name: list(keys) for name, keys in DEFAULT_TEMPLATES.items()}, 'phrases': [], 'words': [],
            'groups': []}


def phrase_id(entry):
    return (entry['section'], entry['key'], entry['phrase'])


def word_id(entry):
    return (entry['section'], entry['word'])


def phrase_entries(usage, shared, here=None):
    """使用中の語句と共用辞書の語句（使用回数の多い順。共用辞書だけの語句は 0 回）。here は開いているプロジェクトでの使用回数"""
    here = here or {}
    in_shared = {phrase_id(p) for p in shared['phrases']}
    return [{'section': s, 'key': k, 'phrase': p, 'count': usage.get((s, k, p), 0), 'here': here.get((s, k, p), 0),
             'shared': (s, k, p) in in_shared}
            for s, k, p in sorted(set(usage) | in_shared, key=lambda t: (-usage.get(t, 0), t))]


def word_entries(usage, shared, here=None):
    """使用中の単語と共用辞書の単語（使用回数の多い順。共用辞書だけの単語は 0 回）。here は開いているプロジェクトでの使用回数"""
    here = here or {}
    in_shared = {word_id(w) for w in shared['words']}
    return [{'section': s, 'word': w, 'count': usage.get((s, w), 0), 'here': here.get((s, w), 0), 'shared': (s, w) in in_shared}
            for s, w in sorted(set(usage) | in_shared, key=lambda t: (-usage.get(t, 0), t))]


def sentence_entries(usage, here=None):
    """使用中のキーの無い行の文（使用回数の多い順）。here は開いているプロジェクトでの使用回数"""
    here = here or {}
    return [{'section': s, 'sentence': t, 'count': n, 'here': here.get((s, t), 0)}
            for (s, t), n in sorted(usage.items(), key=lambda item: (-item[1], item[0]))]


def register_phrases(shared, entries):
    """(段落, キー, 語句) を共用辞書に足す（既にあるものは足さない）"""
    known = {phrase_id(p) for p in shared['phrases']}
    new = [t for t in dict.fromkeys(entries) if t not in known]
    return {**shared, 'phrases': [*shared['phrases'], *({'section': s, 'key': k, 'phrase': p} for s, k, p in new)]}


def register_words(shared, entries):
    """(段落, 単語) を共用辞書に足す（既にあるものは足さない）"""
    known = {word_id(w) for w in shared['words']}
    new = [t for t in dict.fromkeys(entries) if t not in known]
    return {**shared, 'words': [*shared['words'], *({'section': s, 'word': w} for s, w in new)]}


def freeze(shared, phrase_usage, word_usage):
    """使用中の語句・単語を共用辞書に足す（既にあるものは足さない）。(新しい共用辞書, 足した数) を返す"""
    frozen = register_words(register_phrases(shared, phrase_usage), word_usage)
    added = len(frozen['phrases']) - len(shared['phrases']) + len(frozen['words']) - len(shared['words'])
    return frozen, added


def ungroup_phrases(shared, pairs):
    """(キー, 語句) を kind から外す（語句も前後の決まりも無くなった kind は消える）"""
    out = set(pairs)
    groups = [{**g, 'phrases': [p for p in g['phrases'] if (g['key'], p) not in out]} for g in shared['groups']]
    return {**shared, 'groups': normalize_groups(groups)}


def group_phrases(shared, key, phrases, name='', affix='', exclusive=True):
    """同じキーの語句に kind を付与する（語句1つでもよい）。名前と前後の決まり（affix: prefix / suffix）があれば、名前で始まる /
    終わる同じキーの語句もいつも仲間にする。exclusive は排他制限。
    名前を付けて付与すると、語句をほかの kind の一覧から外して、この kind の一覧に入れる（一覧はほかの kind の前後の決まりより先なので、
    決まりで入っていた kind の仲間でなくなる。同じ印の kind があれば、それとまとめる）。
    名前を付けずに付与すると、選んだ語句のうち付与した語句（assigned）の kind に足す（ほかの語句も、ほかの kind の一覧から外して移す。
    決まりで入っていた kind とは1つにまとめない）。付与した語句が無ければ、語句の入っている kind（一覧か前後の決まりで）に足し、
    入っている kind も無ければ、名前の無い kind にする。どちらも、名前と排他制限は足した kind のまま"""
    groups = shared['groups']
    group = {'key': key, 'phrases': list(phrases), 'name': name, 'affix': affix, 'exclusive': exclusive}

    def leave(g):
        return {**g, 'phrases': [p for p in g['phrases'] if g['key'] != key or p not in phrases]}

    if naming(group):
        return {**shared, 'groups': normalize_groups([*map(leave, groups), group])}
    homes = ([g for g in groups if any(assigned(g, key, p) for p in phrases)]
             or [g for g in groups if any(in_group(groups, g, key, p) for p in phrases)])
    joined = [{**g, 'phrases': [*g['phrases'], *phrases]} if any(g is h for h in homes) else leave(g) for g in groups]
    return {**shared, 'groups': normalize_groups(joined if homes else [*groups, group])}


def name_group(shared, key, phrase, name, affix, exclusive=True):
    """phrase の入っている kind（一覧か前後の決まりで）の名前・前後の決まり・排他制限を変える（名前が空白だけなら番号に戻す。重なればまとめ直す）"""
    target = group_of(shared['groups'], key, phrase)
    renamed = [{'key': g['key'], 'phrases': g['phrases'], 'name': name, 'affix': affix, 'exclusive': exclusive} if g is target else g
               for g in shared['groups']]
    return {**shared, 'groups': normalize_groups(renamed)}


def delete_group(shared, key, name, affix):
    """キー・名前・前後の決まり（印）で決めた kind を消す（仲間の語句は辞書と入力にそのまま。仲間の語句が無い kind も消せる）"""
    wanted = naming({'name': name, 'affix': affix})
    return {**shared, 'groups': [g for g in shared['groups'] if not (g['key'] == key and naming(g) == wanted)]}


def unregister_phrases(shared, pairs):
    """(キー, 語句) を共用辞書から消す（どの段落のものも）。kind からも外す"""
    out = set(pairs)
    kept = [p for p in shared['phrases'] if (p['key'], p['phrase']) not in out]
    return ungroup_phrases({**shared, 'phrases': kept}, out)


def unregister_words(shared, words):
    """単語を共用辞書から消す（どの段落のものも）"""
    out = set(words)
    return {**shared, 'words': [w for w in shared['words'] if w['word'] not in out]}


def rename_registered(shared, key, old, new):
    """共用辞書の「key: old」を new にする（どの段落のものも。重なれば1つに）。kind の中の名前も変える"""
    def rename(phrase):
        return new if phrase == old else phrase

    phrases = [{**p, 'phrase': rename(p['phrase'])} if p['key'] == key else p for p in shared['phrases']]
    groups = [{**g, 'phrases': [rename(p) for p in g['phrases']]} if g['key'] == key else g for g in shared['groups']]
    return {**shared, 'phrases': list({phrase_id(p): p for p in phrases}.values()), 'groups': normalize_groups(groups)}


def rename_shared_key(shared, src, dst):
    """共用辞書のキー src を dst にする（どの段落も）: 確定タグの並び（dst もあれば src を外す）、「src: 語句」（重なれば1つに）、
    kind（同じキーで同じ印の kind は1つに）"""
    def renamed(keys):
        return list(dict.fromkeys(dst if k == src else k for k in keys))

    phrases = [{**p, 'key': dst} if p['key'] == src else p for p in shared['phrases']]
    groups = [{**g, 'key': dst} if g['key'] == src else g for g in shared['groups']]
    return {**shared, 'templates': {name: renamed(keys) for name, keys in shared['templates'].items()},
            'phrases': list({phrase_id(p): p for p in phrases}.values()),
            'groups': normalize_groups(groups) if groups != shared['groups'] else shared['groups']}


def add_template_key(shared, name, after, key):
    """共用辞書の確定タグの組nameにkeyを足す（afterの次に。afterが無ければ末尾。もうあるか、組が無ければ変えない）"""
    keys = shared['templates'].get(name)
    if keys is None or key in keys:
        return shared
    at = keys.index(after) + 1 if after in keys else len(keys)
    return {**shared, 'templates': {**shared['templates'], name: [*keys[:at], key, *keys[at:]]}}


def move_registered(shared, belongs, src, dst, phrases):
    """共用辞書の、belongs(段落) が真の段落の「src: 語句」（phrases）を「dst: 語句」にする（重なれば1つに）。kind はそのまま"""
    moving = set(phrases)

    def move(p):
        return {**p, 'key': dst} if belongs(p['section']) and p['key'] == src and p['phrase'] in moving else p

    return {**shared, 'phrases': list({phrase_id(p): p for p in map(move, shared['phrases'])}.values())}


def replace_registered(shared, belongs, key, olds, new):
    """共用辞書の、belongs(段落) が真の段落の「key: 語句」（olds）を「key: new」にする（重なれば1つに）。kind はそのまま"""
    replacing = set(olds)

    def replace(p):
        return {**p, 'phrase': new} if belongs(p['section']) and p['key'] == key and p['phrase'] in replacing else p

    return {**shared, 'phrases': list({phrase_id(p): p for p in map(replace, shared['phrases'])}.values())}


def replace_registered_sentences(shared, belongs, olds, new):
    """共用辞書の、belongs(段落)が真の段落のキーなしの語句を、replace_sentence_lineで置き換える（oldsとnewはカンマの入った文でも
    よい。共用辞書の語句は文をカンマで分けた語句なので、カンマの入った文になれば、カンマで分けた語句にする。重なれば1つに）。
    kindはそのまま"""
    def replace(p):
        if not belongs(p['section']) or p['key']:
            return [p]
        return [{**p, 'phrase': piece} for piece in split_phrases(replace_sentence_line(p['phrase'], olds, new))]

    return {**shared, 'phrases': list({phrase_id(q): q for p in shared['phrases'] for q in replace(p)}.values())}


def check_phrase(key, phrase, commas=False):
    """語句の前後の空白と頭の「.」を除いて検証する（「.」で始まるのは kind の名前。カンマ・改行は語句の区切り。
    キーなしの文の「:」はキーと読まれる）。commas（actionのキーなしの文。check_sentence）なら、カンマを使える"""
    phrase = re.sub(r'^\.+\s*', '', phrase.strip()) if isinstance(phrase, str) else ''
    if not phrase:
        raise ValueError('語句を入力してください')
    if '\n' in phrase or '\r' in phrase:
        raise ValueError('語句に改行は使えません')
    if ',' in phrase and not commas:
        raise ValueError('語句にカンマは使えません（語句の区切りになります）')
    if not key and ':' in phrase:
        raise ValueError('キーのない文に「:」は使えません（キーと読まれます）')
    return phrase


def check_key(key):
    """キー（空はキーなしの文）を検証する"""
    if not isinstance(key, str) or key != key.strip() or any(ch in key for ch in ',:\n\r'):
        raise ValueError('キーの指定が正しくありません')
    return key


def check_group_traits(name, affix, exclusive):
    """kind の名前（前後の空白もそのまま使う。空白だけなら番号）・前後の決まり（prefix / suffix / 空）・排他制限（真偽。無ければ真）を検証する"""
    name, affix = name or '', affix or ''
    if not isinstance(name, str) or any(ord(ch) < 32 for ch in name):
        raise ValueError('kind の名前に改行やタブは使えません')
    if len(name) > 40:
        raise ValueError('kind の名前は 40 文字までです')
    if affix not in ('', 'prefix', 'suffix'):
        raise ValueError('前後の決まりは prefix か suffix を選んでください')
    if exclusive is not None and not isinstance(exclusive, bool):
        raise ValueError('排他制限の指定が正しくありません')
    return name, affix, exclusive is not False


def render_input_line(key, phrases):
    """入力の1行に戻す（キーなしは語句をカンマでつなぐ）"""
    return f"{key}: {', '.join(phrases)}" if key else ', '.join(phrases)


def add_phrase(text, key, phrase):
    """入力に語句を足す。同じキーの行があればその末尾に、無ければ行を足す（既にあれば変えない）"""
    lines = text.rstrip().splitlines()
    parsed = [parse_line(line) for line in lines]
    if any(k == key and phrase in phrases for k, phrases in parsed):
        return text
    at = next((i for i, (k, _) in enumerate(parsed) if key and k == key), None)
    if at is None:
        return '\n'.join([*lines, render_input_line(key, [phrase])])
    return '\n'.join([*lines[:at], render_input_line(key, [*parsed[at][1], phrase]), *lines[at + 1:]])


def is_choice(phrase, member, targeted=()):
    """語句がボタンの語句 member にあたるか（targeted の語句は、後ろに対象の付いたもの（close-up face）も）"""
    return phrase == member or (member in targeted and phrase.startswith(f'{member} '))


def set_choice(text, key, phrase, group, on, targeted=()):
    """key の行に group の語句を1つだけ置く（on なら phrase にし、off なら group の語句を消す）

    targeted の語句は、後ろに対象の付いたもの（close-up face）も group の語句として消す
    """
    cleared = remove_matching(text, key, lambda p: any(is_choice(p, member, targeted) for member in group))
    return add_phrase(cleared, key, phrase) if on else cleared


def remove_matching(text, key, match):
    """入力の key の行から、match に合う語句を消す（語句が無くなった行は消す）"""
    def edit(line):
        k, phrases = parse_line(line)
        if k != key or not any(map(match, phrases)):
            return line
        rest = [p for p in phrases if not match(p)]
        return render_input_line(k, rest) if rest else None

    return '\n'.join(line for line in map(edit, text.splitlines()) if line is not None)


def remove_phrase(text, key, phrase):
    """入力から語句を消す（語句が無くなった行は消す）"""
    return remove_matching(text, key, lambda p: p == phrase)


def rename_phrase(text, key, old, new):
    """入力の key の行の語句 old を new にする（同じ行に new があれば1つに）"""
    def edit(line):
        k, phrases = parse_line(line)
        if k != key or old not in phrases:
            return line
        return render_input_line(k, list(dict.fromkeys(new if p == old else p for p in phrases)))

    return '\n'.join(map(edit, text.splitlines()))


def replace_phrases(text, key, olds, new):
    """入力の key の行の語句 olds を new 1つにする（同じ行に new があれば1つに）"""
    return reduce(lambda acc, old: rename_phrase(acc, key, old, new), olds, text)


def without_period(text):
    """文末の「.」を1つ外す（actionの文は確定すると「.」で終わる。control.jsのwithoutPeriodと同じ）"""
    return text.strip().removesuffix('.').strip()


def sentence_of(line):
    """キーなしの行の文を比べる形（カンマで区切った語句をカンマと空白1つでつなぎ直し、文末の「.」を外す。行頭の「- 」も外す。
    guy is standing ,with bicycle. → guy is standing, with bicycle）。キーのある行はNone"""
    key, phrases = parse_line(line)
    return None if key else without_period(', '.join(phrases))


def check_sentence(phrase):
    """actionのキーなしの文を検証し、比べる形（sentence_of）にする。カンマは文の中の区切りなので使える（ほかはcheck_phraseと同じ）"""
    sentence = sentence_of(check_phrase('', phrase, commas=True))
    if not sentence:
        raise ValueError('語句を入力してください')
    return sentence


def add_sentence(text, sentence):
    """入力に、キーなしの文を1行で足す（カンマで分けない。同じ文（sentence_ofで比べる）の行があれば変えない）"""
    lines = text.rstrip().splitlines()
    return text if sentence_of(sentence) in map(sentence_of, lines) else '\n'.join([*lines, sentence])


def remove_sentence(text, sentence):
    """入力から、キーなしの文と同じ文（sentence_ofで比べる）の行を消す（その文にカンマで続く文の行は残す）"""
    target = sentence_of(sentence)
    return '\n'.join(line for line in text.splitlines() if sentence_of(line) != target)


def replaced_runs(pieces, runs, new):
    """語句の並びpiecesの、runs（語句の続き。長い順）のどれかに合う所を、語句の並びnewにする（前から順に。置き換えた所の後ろから続ける）"""
    out, i = [], 0
    while i < len(pieces):
        run = next((r for r in runs if tuple(pieces[i:i + len(r)]) == r), None)
        out, i = (out + new, i + len(run)) if run else (out + [pieces[i]], i + 1)
    return out


def replace_sentence_line(line, olds, new):
    """キーなしの1行で、カンマで区切った語句の続き（1つ以上。文末の「.」を外して比べる）がolds（カンマの入った文でもよい）のどれか
    なら、new（カンマの入った文でもよい）にする（長く合う方が先）。同じ語句が重なれば1つに。行が「.」で終わっていれば、. ! ?で
    終わらない行に「.」を付ける。合わなければ行のまま"""
    key, phrases = parse_line(line)
    pieces = [without_period(p) for p in phrases]
    runs = sorted({tuple(split_phrases(without_period(old))) for old in olds}, key=len, reverse=True)
    out = pieces if key else replaced_runs(pieces, runs, split_phrases(new))
    if out == pieces:
        return line
    text = ', '.join(dict.fromkeys(out))
    return f'{text}.' if phrases[-1].endswith('.') and not text.endswith(SENTENCE_END) else text


def replace_sentences(text, olds, new):
    """入力のキーなしの行を、replace_sentence_lineで置き換える（oldsとnewはカンマの入った文でもよい。guy is standingは、
    guy is standing, with bicycle.のカンマの前も置き換える）"""
    return '\n'.join(replace_sentence_line(line, olds, new) for line in text.splitlines())


def move_phrases(text, src, dst, phrases, keys):
    """入力の src の行の語句 phrases を dst の行へ移す（dst にもうある語句は src から消すだけ。語句が無くなった src の行は消す）

    dst の行は1行にまとめ、確定タグのキー（keys）なら並びの位置に、ほかのキーなら今の行の位置（無ければ末尾）に置く。
    phrases が src の行に無ければ変えない
    """
    parsed = [(line, *parse_line(line)) for line in text.splitlines()]
    moving = [p for p in dict.fromkeys(phrases) if any(k == src and p in ps for _, k, ps in parsed)]
    if not moving:
        return text

    def without(line, key, ps):
        if key != src or not any(p in moving for p in ps):
            return [line]
        kept = [p for p in ps if p not in moving]
        return [render_input_line(src, kept)] if kept else []

    rest = [kept for line, k, ps in parsed for kept in without(line, k, ps)]
    value = ', '.join(dict.fromkeys([*(p for _, k, ps in parsed if k == dst for p in ps), *moving]))
    if dst in keys:
        return with_line('\n'.join(rest), dst, value, keys)
    at = next((i for i, line in enumerate(rest) if parse_line(line)[0] == dst), len(rest))
    others = [line for line in rest if parse_line(line)[0] != dst]
    return '\n'.join([*others[:at], f'{dst}: {value}', *others[at:]])


def merge_key(text, src, dst, keys):
    """入力の src の行の語句を全部 dst の行へまとめる（置き方は move_phrases と同じ。語句の無い src の行も消す。src の行が無ければ
    変えない）"""
    lines = text.splitlines()
    if not any(parse_line(line)[0] == src for line in lines):
        return text
    phrases = [p for line in lines for key, ps in [parse_line(line)] if key == src for p in ps]
    moved = move_phrases(text, src, dst, phrases, keys)
    return '\n'.join(line for line in moved.splitlines() if parse_line(line)[0] != src)


def names_head_part(phrase):
    """語句が顔と髪の部位（HEAD_PARTS）を名指しするか（飾り・手・視線の語（NOT_HEAD_STATES）を含むものは除く。大文字小文字は問わない）"""
    words = {w.lower() for w in WORD.findall(phrase)}
    return bool(words & HEAD_PARTS) and not words & NOT_HEAD_STATES


def names_effect_symbol(phrase):
    """語句が、記号として描いたハート・星・キラキラ（SYMBOL_WORDSなどの決まり）を名指しするか（人物の部位を含むものは除く。
    大文字小文字は問わない）"""
    words = [w.lower() for w in WORD.findall(phrase)]
    found = set(words)
    heads = {w for w, after in zip(words, [*words[1:], None])
             if w in SYMBOL_WORDS and (after is None or after in AROUND_WORDS or after in SYMBOL_MARKS)}
    return not found & HEAD_PARTS and (bool(heads & LONE_SYMBOL_WORDS) or (bool(heads) and bool(found & SYMBOL_MARKS)))


def names_overlay(phrase):
    """語句が画像の上に描いた物（吹き出し・文字・効果音・隠し・記号のエフェクトなど。OVERLAY_WORDSなどの決まり）を名指しするか
    （大文字小文字は問わない）"""
    words = [w.lower() for w in WORD.findall(phrase)]
    found = set(words)
    return any((bool(found & SPEECH_WORDS) and bool(found & BUBBLE_WORDS),
                bool(words) and words[-1] in TEXT_WORDS and not found & PLACING_WORDS,
                bool(found & OVERLAY_WORDS),
                'sound' in found and bool(found & EFFECT_WORDS),
                any(w.startswith('censor') for w in words),
                names_effect_symbol(phrase)))


def move_named(text, src, dst, keys, names):
    """入力のsrcの行の語句のうち、names(語句)が真のものをdstの行へ移す（置き方はmove_phrasesと同じ）"""
    phrases = [p for line in text.splitlines() for key, ps in [parse_line(line)] if key == src for p in ps if names(p)]
    return move_phrases(text, src, dst, phrases, keys)


def move_head_parts(text, src, dst, keys):
    """入力の src の行の語句のうち、顔と髪の部位を名指しするもの（names_head_part）を dst の行へ移す（置き方は move_phrases と同じ）"""
    return move_named(text, src, dst, keys, names_head_part)


def check_section_name(name):
    """段落の名前の前後の空白を除いて検証する"""
    name = name.strip() if isinstance(name, str) else ''
    if not name:
        raise ValueError('段落の名前を入力してください')
    if '\n' in name or '\r' in name:
        raise ValueError('段落の名前に改行は使えません')
    if ':' in name:
        raise ValueError('段落の名前に「:」は使えません')
    if name in RESERVED_SECTIONS:
        raise ValueError(f'「{name}」は段落の名前に使えません')
    return name
