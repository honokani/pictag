"""Qwen（ComfyUI の TextGenerate。Qwen3.5 9B に、テキストエンコーダーの LoRA を当てる）で、空の欄を下書きする

- 2段で頼む。1段目は思考オンで考えさせ、その思考を2段目（思考オフ）に渡してキャプションを書かせる。
  どちらの段にも、同じシステムプロンプト（指示文と、段落・確定タグの空のひな形）と、その行の画像を送る
- 温度は、考える1段目を0.9に上げ、答えを書く2段目は0.6にする。ほかの値はComfyUIの既定で、シードは頼むたびに引き直す
- 行の選び方: キャプションのある行を32行（🤖 は上にある行から近い順、🔖・🔄 は同じマークの行を先にランダム、
  🎲 はほかの行からランダム）。そのうち頼む文にいちばん近い8行を見本に、残りの24行からよく使う語句を数える
- 1段目に送るもの: 見本（キャプション8個。足りなければ、足りない分を公開の例（public_samples.SCENES）で補う）と、
  その行に書いてあるもの（前に Qwen が入れて、そのあと直していない下書きは除く）を入れたひな形（何か書いてあるときだけ）
- 2段目に送るもの: 1段目の思考（下書きだという見出しを付ける）と、残りの行でよく使う語句（picture・action・girl・guy ごとに多い順に 10 個まで）と、
  最後に、下書きを画像と照らして、見えるものだけを属するキーに1回だけ書くよう頼む文
- 答えのキャプションを段落と行に分け、値の無いキーと、文の無い段落にだけ入れる（書いてあるものは変えない）。
  🔄 は答えにあるキーと文を、書いてあっても置き換える（外れる単語のマークの語句は残す）
- ComfyUI の呼び方は pj_loratrain（loratrain/backends.py）と同じ。ComfyUI の起動・停止はしない（起動しておいたものに乗るだけ）
- muse（--muse。muse.py）に頼むときも、同じシステムプロンプトと文面を使う（1回で頼むので、よく使う語句は見本のあとに入れる）
"""
import io
import json
import random
import re
import time
import urllib.request
import uuid
from collections import Counter

from PIL import Image

from caption_format import SENTENCE_END, parse_line, parse_lines, phrases_of, render_line, with_line
from marks import auto_marks_of, matches_pattern
from subjects import CAMERA_GROUPS, FEMALE, MALE, OTHERS, TARGETED, base_name
from verbs import PRESENT, PROGRESSIVE
from words import AUTO_KEYS

DEFAULT_URL = 'http://127.0.0.1:8189'
CLIP = 'qwen3.5_9b_int8_convrot.safetensors'  # Qwen3.5 9B
CLIP_TYPE = 'moss_image'  # CLIPLoader の type
TE_LORA = 'te/qwen35-9b-expanding_rank4_fp32.safetensors'  # テキストエンコーダーに当てる LoRA
TE_LORA_STRENGTH = 1.0
EXAMPLE_COUNT = 8   # 1段目に渡す見本の数
WORD_ROW_COUNT = 24  # 見本のほかに選び、よく使う語句を数える行の数
SAMPLE_COUNT = EXAMPLE_COUNT + WORD_ROW_COUNT  # 選ぶ行の数（空でないキャプション。頼む文に近いEXAMPLE_COUNT行が見本）
SPARSE_ACTION_LINES = 2  # actionの行（空行を除く）がこの数以下の行は、情報が少ないので見本にしない（語句も数えない）
WORD_SECTIONS = ['picture', 'action', 'girl', 'guy']  # 語句を数える段落（人物は A, B を除いた名前でまとめる）
WORD_COUNT = 10     # 段落ごとに2段目に渡す語句の数（多い順）
THINK_LENGTH = 1536  # 1段目（思考）の長さの上限（トークン。思考が途中で切れないように）
MAX_LENGTH = 700    # 2段目（答え）の長さの上限（トークン。キャプションの上限 507 に余裕を足す）
THINK_TEMPERATURE = 0.9   # 1段目（思考）の温度（考えている間だけ上げる）
ANSWER_TEMPERATURE = 0.6  # 2段目（答え）の温度
# 温度のほかに渡す値は、ComfyUIの既定（画面でSampling Modeをonにしたときと同じ）
SAMPLING = {'top_k': 64, 'top_p': 0.95, 'min_p': 0.05, 'repetition_penalty': 1.05, 'presence_penalty': 0.0}
SEED_LIMIT = 2 ** 64  # シードは0〜これ未満（TextGenerateの上限0xffffffffffffffffまで）
IMAGE_SIDE = 1024   # 送る画像の長辺（画像のトークン数を抑える）
UPLOAD_FOLDER = 'pictag'  # ComfyUI の input/ の下に置く（同じ画像は上書きする）
TIMEOUT = 300       # 答えを待つ時間（秒。段ごと）

INSTRUCTIONS = ("You write training captions for an image generation model. Describe the image in exactly this structured "
                "format, with short comma-separated English phrases as values (lines without a key are one short sentence). "
                "Put only actions in action (what the characters are doing, including their posture and gaze, "
                "and how they interact). "
                "Expressions, appearance and clothing belong to each character's section, never to action. "
                "Within a character's section, looks is only for temporary states such as expression; "
                "face, clothes and body are only for permanent features. "
                "Match the vocabulary and level of detail of the example captions. Leave out sections and keys that do not "
                "apply. Output only the caption.")
# 指示文のあとに置く断り（何行かは、もう正しく書けているかもしれない）
CAUTION = 'caution: It is possible that some parts (a few lines) have been filled in correctly.'
# よく使う語句の一覧の頭と、表せなければ縛られずに書いてよいという断り（Qwenは2段目で1段目の思考のあとに、museは見本のあとに足す）
WORDS_INTRO = 'Words often used in other captions of the same set:'
WORDS_NOTE = ('Use these words when they fit the image. If they cannot express something in the image, '
              'do not be bound by them and describe it in your own words.')
# 2段目で、1段目の思考の前に付ける見出しと、最後に付ける頼み方。思考は温度を上げて考えた下書きなので、推測・くり返し・
# 違うキーの語句が混じる。画像と照らし、見えるものだけを、属するキーに1回だけ書かせる（温度のことは書かず、してほしい
# ことを書く。「書くな」と頼むと軒並み no で返すので、書くものを頼む）
DRAFT_INTRO = ('Draft notes written while looking at this image (they may include guesses, repeated phrases and phrases '
               'under the wrong key):')
DRAFT_TASK = ('Write the caption from the draft notes. Check each phrase against the image, keep only what you can see, '
              'put it under the key it belongs to, and use it only once.')
# その行に書いてあるもの（written_skeleton）を送るときの頼み方
WRITTEN_INTRO = ("Part of the caption for this image is already written. Keep what is written as it is, and fill in the empty "
                 "parts by looking at the image:")
# 🔄（答えで置き換える）で書いてあるものを送るときの頼み方（そのまま残してとは頼まず、参考にして全部書き直させる）
REWRITE_INTRO = ("Part of the caption for this image is already written. Use what is written as a reference, and rewrite the "
                 "whole caption by looking at the image:")
# 人物が分かるとき（その行に書いてあるとき）に頼む文の直前で伝える、誰がいるかと、その人物を指す語（縛らずに、事実と使う語を伝える）
CHARACTERS_NOTE = 'The characters in this image: {characters}. Use these words for them: {words}.'
# キーの無い段落に添える、書くものと書き方の例（elseは人物でない主役だけを、主役ごとにキーで書く。ほかは短い文）。
# elseは名前だけだと「そのほか」と読まれ、物（window: large glass pane）まで入るので、人物でない主役だけと書く
KEYLESS_EXAMPLES = {OTHERS: '(only main characters that are not people, such as an animal or a monster; '
                            'e.g. dog: brown fur, sitting)'}
# pictureのextra。ひな形に書くもの（KEY_NOTES）を添え、答えからは、キャプションのほかの所と重なる語句を外す（drop_overlaps）
EXTRA = ('picture', 'extra')
# ひな形のキーの行に添える、そのキーに書くもの（段落, キー）→ 説明。pictureのextraは名前だけだと「おまけ」と読まれ、
# 人物の服や見た目（white socks・muscular warrior）まで入るので、placeに書かない目に付く物で、人物のことは書かないと添える
KEY_NOTES = {EXTRA: ('(other notable things that place does not name, such as speech bubbles, text or objects; '
                     'nothing about the characters)')}
# 人物の段落（pictureのほかで確定タグのある段落）のキーに添える、書くもの: looksは一時的なもの（表情）、
# face・clothes・bodyは普遍的なもの（smileはlooks、hair tieはclothes、dark skinはbody）。looksにdark skinのような
# 普遍的なものが入るので、キーごとに書く（指示文にも書く）。視線（guy is looking at viewer.）は姿勢と同じくactionの文に
# 書くので、looksにもactionへと添える（looksに視線を書くと頼んでいたときは、何度頼んでもlooksに入った）
CHARACTER_KEY_NOTES = {'looks': '(temporary states only, such as expression; gaze such as looking at viewer goes to action)',
                       'face': '(permanent features of the face only; a smile goes to looks)',
                       'clothes': '(what the character always wears, including accessories such as a hair tie)',
                       'body': '(permanent features of the body, such as dark skin)'}
# 文の例は、プロジェクトの action の文で多い方の動詞の形に合わせる（形が分からない・同じ数なら進行形）
SENTENCE_EXAMPLES = {PROGRESSIVE: '(e.g. girl is running.)', PRESENT: '(e.g. girl runs.)'}
SENTENCE_EXAMPLE = SENTENCE_EXAMPLES[PROGRESSIVE]
# ボタンの組から選ぶ欄（段落, キー）: picture の view。ひな形に組ごとに1つ選ぶよう書き、答えも組ごとに1つに整え、語句は数えない
VIEW = ('picture', 'view')
# 答えの文を、1文ずつに分けて「.」で終え、昇順に並べる段落（tidy_sentences。手で書いた文も、確定するときに同じに整える）
ACTION = 'action'
# Qwen がたまに「値が無い」の意味で返す語（人のいない画像の looks: nan、action: none、ごくまれに non presented など）。
# タグが無いものとして入れない（大文字・小文字、前後の括弧と文末の . は is_tag がそろえてから比べる）
NO_TAGS = {'none', 'nan', 'non presented', 'nothing', 'n/a', 'not applicable', 'unknown'}
# 「無い」を言っているだけの答え（指示文で書くなと頼むと、かえって軒並み no で返すことがあったので、入れるときに捨てる）:
# no + あいまいな語 + 物（no extra elements・no other details）か、no + あいまいな語 + そのキーの名前（view: no specific view）。
# あいまいな語の付かない、見て分かる「無い」（no shoes・no glasses・no clothes）は残す
VAGUE = r'(?:specific|particular|other|additional|extra|notable|special|distinct)'
VAGUE_THINGS = re.compile(rf'no(?: {VAGUE})* (?:element|detail|feature|object|item|thing)s?')


# ---- 送る文面 ----

def skeleton(sections, sentence_example=SENTENCE_EXAMPLE, view=''):
    """[(段落, 確定タグのキー)]から、値を書かないひな形を作る。キーの無い段落には書くものと書き方の例を、pictureのextraには
    書くもの（KEY_NOTES）を、人物の段落のキーには書くもの（CHARACTER_KEY_NOTES）を添え、pictureのviewには
    選び方view（view_rule。渡したときだけ）を書く"""
    def line(name, key):
        if (name, key) == VIEW:
            note = view
        elif name == VIEW[0]:  # picture
            note = KEY_NOTES.get((name, key), '')
        else:  # pictureのほかで確定タグのある段落は、人物の段落
            note = CHARACTER_KEY_NOTES.get(key, '')
        return f'  - {key}: {note}' if note else f'  - {key}:'

    def block(name, keys):
        lines = [line(name, key) for key in keys] or [f'  - {KEYLESS_EXAMPLES.get(base_name(name), sentence_example)}']
        return '\n'.join([f'{name}:', *lines])

    return '\n\n'.join(block(name, keys) for name, keys in sections)


def view_groups(povs):
    """picture の view の組（ボタンと同じ）: 🎥 の向き・高さ・大きさと、👀 の POV（povs: third-person POV と人物ごとの POV）"""
    return [*CAMERA_GROUPS, list(povs)]


def view_rule(groups):
    """ひな形の view の行に書く選び方: 組ごとに1つ（(one from each group: [a | b], [c | d])）"""
    listed = ', '.join('[' + ' | '.join(group) + ']' for group in groups)
    return f'(one from each group: {listed})'


def written_skeleton(sections):
    """[(段落, 確定タグのキー, 入力)] から、書いてある語句を入れたひな形を作る（何も書いていなければ ''）

    確定タグのキーはその並びで（同じキーの行はまとめる。値の無いキーは空のまま）、ほかのキーと文は書いた順に後ろへ
    """
    def block(name, keys, text):
        lines = parse_lines(text)
        values = {key: [phrase for k, phrases in lines if k == key for phrase in phrases] for key in keys}
        rows = [render_line(key, values[key]) if values[key] else f'{key}:' for key in keys]
        rest = [render_line(key, phrases) for key, phrases in lines if key not in keys]
        return '\n'.join([f'{name}:', *(f'  - {row}' for row in [*rows, *rest])])

    return '\n\n'.join(block(*section) for section in sections) if any(parse_lines(text) for _, _, text in sections) else ''


def system_prompt(sections, sentence_example=SENTENCE_EXAMPLE, groups=()):
    """どちらの段にも送るシステムプロンプト: 指示文、断り、ひな形（picture の view には、組 groups から1つずつ選ぶよう書く）"""
    view = view_rule(groups) if groups else ''
    return f'{INSTRUCTIONS}\n\n{CAUTION}\n\nFormat:\n{skeleton(sections, sentence_example, view)}'


def reference_words(present):
    """入力のある人物などの段落 [(段落, 入力)] から、その人物を指す語（A, B を除いた名前と、女性は she・her、男性は he・his・him。
    else は行のキー）"""
    def words(section, text):
        base = base_name(section)
        if base == OTHERS:
            return [key for key, _ in phrases_of(text) if key]
        return [base, *(('she', 'her') if base in FEMALE else ('he', 'his', 'him') if base in MALE else ())]

    return list(dict.fromkeys(word for section, text in present for word in words(section, text)))


def characters_note(characters, words):
    """誰がいるか（characters の値）と、その人物を指す語を伝える1文（人物が分からなければ ''）"""
    return CHARACTERS_NOTE.format(characters=characters, words=', '.join(words)) if characters else ''


def words_block(words):
    """よく使う語句（frequent_words）を段落ごと・キーごとに並べ、表せなければ縛られずに書いてよいという断りを添えた文
    （キーの無い語句だけの段落（actionの文）は1行。語句が無ければ ''）"""
    def line(key, phrases):
        return f'{key}: {", ".join(phrases)}' if key else ', '.join(phrases)

    def listed(section, groups):
        if [key for key, _ in groups] == ['']:  # キーの無い語句だけ（action の文）は1行
            return line(section, groups[0][1])
        return '\n'.join([f'{section}:', *(f'  {line(*group)}' for group in groups)])

    return ('\n'.join([WORDS_INTRO, *(listed(*section) for section in words)]) + f'\n\n{WORDS_NOTE}') if words else ''


def user_prompt(samples, written='', note='', words=(), rule='', intro=WRITTEN_INTRO):
    """見本と頼む文。書いてあるもの（written_skeleton）と、誰がいるか（characters_note）があれば、頼む文の前に置く。
    書いてあるものの前には intro（既定は、そのまま残して空いている所を埋めるよう頼む WRITTEN_INTRO。🔄 では REWRITE_INTRO）を置く。
    よく使う語句（frequent_words）を渡せば、見本のあと（書いてあるものの前）に置く（museには1回で頼むので。Qwenは2段目に渡す）。
    rule（museでは、中身は画像からだけ書くという1文。muse.CONTENT_RULE）を渡せば、頼む文の直前に置く"""
    words_part = f'{words_block(words)}\n\n' if words else ''
    written_part = f'{intro}\n\n{written}\n\n' if written else ''
    note_part = f'{note}\n\n' if note else ''
    rule_part = f'{rule}\n\n' if rule else ''
    return ('Example captions of other images in the same set:\n\n' + '\n\n---\n\n'.join(samples)
            + f'\n\n---\n\n{words_part}{written_part}{note_part}{rule_part}Write the caption for this image.')


def frequent_words(captions, keys=None, sections=WORD_SECTIONS, count=WORD_COUNT):
    """キャプションでよく使う語句を、段落ごと・キーごとに [(段落, [(キー, [語句])])]（キーごとに多い順に count 個まで。
    語句の無いキーと段落は除く）

    語句はカンマで区切ったもの。キーの無い語句（action の文など）のキーは ''。キーの並びは keys（段落 → ひな形の
    確定タグのキー）の順で、ひな形に無いキーはそのあとに、頼む文に近い方から数えた順。同じ数なら、頼む文に近い
    （後ろの）キャプションのものが先。人物は A, B を除いた名前でまとめ（girl A・girl B → girl）、characters（自動で
    作るキー）と、picture の view（ボタンの組から選ばせる）と、sections に無い段落は数えない
    """
    keys = keys or {}
    counts = {section: {} for section in sections}  # 段落 → キー → 語句の数（キーは数えた順）
    for caption in reversed(captions):
        for block, lines in parse_caption(caption):
            if (by_key := counts.get(base := base_name(block))) is not None:
                for key, phrases in map(parse_line, lines):
                    if key not in AUTO_KEYS and (base, key) != VIEW:
                        by_key.setdefault(key, Counter()).update(phrases)

    def groups(section):
        by_key, template = counts[section], keys.get(section, [])
        order = [*(key for key in template if key in by_key), *(key for key in by_key if key not in template)]
        return [(key, [phrase for phrase, _ in by_key[key].most_common(count)]) for key in order if by_key[key]]

    return [(section, found) for section in sections if (found := groups(section))]


def words_prompt(thinking, words):
    """2段目に渡す文: 見出し（DRAFT_INTRO）を付けた1段目の思考（下書き）のあとに、よく使う語句（words_block）を並べ、
    最後に、下書きを画像と照らして書くよう頼む（DRAFT_TASK）。語句が無ければ、見出しを付けた思考と頼み方だけ。
    思考が空なら（下書きが無いので）見出しも頼み方も付けず、語句だけ"""
    thinking = thinking.strip()
    block = words_block(words)
    if not thinking:
        return block
    return '\n\n'.join([DRAFT_INTRO, thinking, '---', *([block] if block else []), DRAFT_TASK])


def is_sparse(action):
    """見本にしない行か: actionの入力の、空行を除いた行がSPARSE_ACTION_LINES以下（空も）"""
    return sum(1 for line in action.splitlines() if line.strip()) <= SPARSE_ACTION_LINES


def pick_samples(captions_above, count=SAMPLE_COUNT):
    """上にある行のキャプション（表の並び）から、空でないものを近い順に count 個（並びは表のまま。足りなければある分だけ）"""
    return [caption for caption in reversed(captions_above) if caption][:count][::-1]


def pick_random_samples(captions, count=SAMPLE_COUNT):
    """キャプションの中から、空でないものをランダムに count 個（押すたびに選び直す。足りなければある分だけ）"""
    present = [caption for caption in captions if caption]
    return random.sample(present, min(count, len(present)))


def pick_tiered_samples(tiers, count=SAMPLE_COUNT):
    """先の段から順に、空でないキャプションをランダムに選んで count 個にする（その段で足りない分は次の段から）

    tiers: [[[(行, キャプション)]]]（段ごとの、行の組）。組が2つ以上ある段は、どの組からも同じ数ずつ選ぶ（どれかの組が尽きるか、
    残りの枠を組の数で割れなくなるまで。余りは次の段へ）。同じ行が後の段や後の組にあっても選ぶのは1回。
    並びは後の段が先で、最初の段が最後（いちばん似た見本を、頼む文の直前に置く。段の中は混ぜる）。足りなければある分だけ
    """
    chosen, picked = set(), []
    for groups in tiers:
        pools, seen = [], set(chosen)
        for group in groups:
            pool = [(row, caption) for row, caption in group if caption and row not in seen]
            seen.update(row for row, _ in pool)
            pools.append(pool)
        each = min(min(map(len, pools)), (count - len(chosen)) // len(pools))
        taken = [pair for pool in pools for pair in random.sample(pool, each)]
        chosen.update(row for row, _ in taken)
        picked.append(random.sample([caption for _, caption in taken], len(taken)))
    return [caption for captions in reversed(picked) for caption in captions]


# ---- 答えの分け方と、空の欄への入れ方 ----

def parse_caption(text):
    """答えのキャプションを [(段落, [行])] に分ける。段落は行頭の「名前:」、行はその下の字下げした行（先頭の「- 」は除く）"""
    blocks = []
    for raw in text.replace('\r\n', '\n').split('\n'):
        line = raw.strip()
        if not line or line.startswith('```'):
            continue
        if not raw[0].isspace() and line.endswith(':') and not line.startswith('-'):
            blocks.append((line[:-1].strip(), []))
        elif blocks:
            blocks[-1][1].append(line.lstrip('-').strip())
    return blocks


def match_section(name, sections, present=()):
    """答えの段落名を表の段落に当てる: 同じ名前。無ければ A, B を除いた名前が同じ段落（いくつもあれば、その行で入力のある段落
    （present）が1つならそれ、ほかは表で先のもの。1人の行は A, B を除いた名前で書き出すので、見本も答えも guy: になる）。無ければ None
    """
    if name in sections:
        return name
    same = [section for section in sections if base_name(section) == base_name(name)]
    written = [section for section in same if section in present]
    return written[0] if len(written) == 1 else same[0] if same else None


def with_key(text, key, value, keys):
    """key の行を「key: value」にする。確定タグのキーはその並びの位置に、ほかのキーは末尾に置く"""
    if key in keys:
        return with_line(text, key, value, keys)
    return '\n'.join([*(line for line in text.splitlines() if parse_line(line)[0] != key), f'{key}: {value}'])


def is_tag(phrase, key=''):
    """答えの語句がタグか。none・nan などと、「無い」を言っているだけの語句（extra: no extra elements・view: no specific view）は
    タグではない（大文字・小文字、前後の括弧（(none)）、文末の . は問わない）"""
    p = phrase.strip(' .()').lower()
    vague_key = bool(key) and re.fullmatch(rf'no(?: {VAGUE})+ {re.escape(key.lower())}s?', p)
    return not (p in NO_TAGS or VAGUE_THINGS.fullmatch(p) or vague_key)


def tidy_view(lines, groups, targeted=TARGETED):
    """答えの picture の行のうち、view の語句をボタンと同じに整える: 組 groups ごとに最初の1つだけ残し、どの組にも無い
    語句は捨てる（語句が残らなければ行ごと）。大文字・小文字と、ハイフン・空白の違いは問わず、ボタンの語句の書き方に
    そろえる。targeted の語句は、後ろの対象も残す（Close up face → close-up face）。ほかの行はそのまま
    """
    def plain(phrase):
        return re.sub(r'[\s-]+', ' ', phrase.strip(' .').lower())

    def choice(phrase):
        """(組の番号, ボタンの書き方の語句)。どの組にも無ければ None"""
        p = plain(phrase)
        for number, group in enumerate(groups):
            for member in group:
                m = plain(member)
                if p == m:
                    return number, member
                if member in targeted and p.startswith(f'{m} '):
                    return number, f'{member}{p[len(m):]}'
        return None

    def tidy(line):
        key, phrases = parse_line(line)
        if key != VIEW[1]:
            return line
        chosen = {}  # 組の番号 → 語句（最初の1つ。答えの並びのまま）
        for number, phrase in filter(None, map(choice, phrases)):
            chosen.setdefault(number, phrase)
        return f'{key}: {", ".join(chosen.values())}' if chosen else None

    return [line for line in map(tidy, lines) if line is not None]


def words_of(phrase):
    """語句の語（小文字の英数字の並び。重なりを比べるときに使う）"""
    return re.findall(r'[a-z0-9]+', phrase.lower())


def overlaps(a, b):
    """語句aとbの、どちらかがもう片方を語の単位で含むか（tiled floorとWhite tiled floor。大文字・小文字は問わない）"""
    def within(part, whole):
        return any(whole[i:i + len(part)] == part for i in range(len(whole) - len(part) + 1))

    wa, wb = words_of(a), words_of(b)
    return bool(wa and wb) and (within(wa, wb) or within(wb, wa))


def drop_overlaps(blocks, texts):
    """答え[(段落, [行])]のpictureのextraから、キャプションのほかの所と重なる語句（overlaps）を外す（語句が残らなければ行ごと）

    ほかの所は、答えのほかの行と、その行の入力texts（{段落: 入力}）の、pictureのextra以外の全部（pictureのほかのキー・
    action・人物の段落）。placeに書くかextraに書くかは決めず、重なったらextraから外す（同じことを2か所に書かない）
    """
    def phrases(section, lines):
        return [phrase for key, found in map(parse_line, lines) if (section, key) != EXTRA for phrase in found]

    seen = [*(phrase for section, lines in blocks for phrase in phrases(section, lines)),
            *(phrase for section, text in texts.items() for phrase in phrases(section, text.splitlines()))]

    def kept(section, line):
        key, found = parse_line(line)
        if (section, key) != EXTRA:
            return line
        left = [phrase for phrase in found if not any(overlaps(phrase, other) for other in seen)]
        return f'{key}: {", ".join(left)}' if left else None

    return [(section, [line for line in (kept(section, line) for line in lines) if line is not None])
            for section, lines in blocks]


def drop_bullet(line):
    """行頭の空白とmdの箇条書きの「- 」を外す（parse_lineと同じく、「-」の後ろに空白が無くても外す。control.jsのdropBulletと同じ）"""
    return re.sub(r'^\s*-*\s*', '', line)


def tidy_sentences(lines):
    """答えのactionの行を整える: 各行の行頭の空白とmdの箇条書きの「- 」を外してから（キーのある行も。1行に続けた文の頭も）、
    文（キーの無い行）は1文ずつに分け（. ! ?と空白の後ろ）、行末のカンマを外して、. ! ?で終わらない文に「.」を足し、
    昇順（大文字・小文字は問わない）に並べる。キーのある行は、そのまま前に置く（手で書いた文を確定するときと同じ。
    control.jsのorderSentences）"""
    keyed = [drop_bullet(line) for line in lines if parse_line(line)[0]]
    parts = [re.sub(r'[\s,]+(?=[.!?]?$)', '', drop_bullet(part)) for line in lines if not parse_line(line)[0]
             for part in re.split(r'(?<=[.!?])\s+', line.strip())]
    sentences = [part if part.endswith(SENTENCE_END) else f'{part}.' for part in parts if re.search(r'[^\s,.!?]', part)]
    return [*keyed, *sorted(sentences, key=str.lower)]


def is_sentence(line):
    """キーの無い、語句のある行（文）か"""
    key, phrases = parse_line(line)
    return not key and bool(phrases)


def fill_section(text, lines, keys, overwrite=False):
    """入力 text に、答えの行 lines を入れる。入れるのは値の無いキー（自動のキーは除く）と、文が1つも無いときの文だけ
    （overwrite（🔄）なら、答えにあるキーは値があっても置き換え、答えに文があれば前の文を置き換える）

    答えの none・nan は捨て、語句が残らなかったキー・文は入れない（overwrite でも、それで消すことはない）。
    (入れたあとの入力, 入れたもの {'keys': {キー: 値}, 'sentences': [文]}) を返す（押し直したときに置き換える下書き）
    """
    answer = [(key, [phrase for phrase in phrases if is_tag(phrase, key)]) for key, phrases in map(parse_line, lines)]
    if overwrite and any(not key and phrases for key, phrases in answer):
        text = '\n'.join(line for line in text.splitlines() if not is_sentence(line))
    present = [parse_line(line) for line in text.splitlines()]
    filled = set() if overwrite else {key for key, phrases in present if key and phrases}
    has_sentence = any(not key and phrases for key, phrases in present)
    added = {'keys': {}, 'sentences': []}
    for key, phrases in answer:
        if not phrases or key in AUTO_KEYS or (key and key in filled) or (not key and has_sentence):
            continue
        value = ', '.join(phrases)
        if key:
            text = with_key(text, key, value, keys)
            filled.add(key)
            added['keys'][key] = value
        else:
            text = '\n'.join(filter(None, [text, value]))
            added['sentences'].append(value)
    return text, added


def clear_drafts(text, drafted):
    """前に Qwen が入れて、そのあと直していないもの（drafted と同じ値のキーと、同じ並びの文）を消す（押し直す前に）

    drafted は fill_section が返した「入れたもの」。直したキー・足した文は、自分で書いたものとして残す
    """
    keys, sentences = drafted.get('keys', {}), drafted.get('sentences', [])
    parsed = [(line, *parse_line(line)) for line in text.splitlines()]
    present = [', '.join(phrases) for _, key, phrases in parsed if not key and phrases]
    drop_sentences = bool(sentences) and present == sentences

    def is_draft(key, phrases):
        return bool(phrases) and (keys.get(key) == ', '.join(phrases) if key else drop_sentences)

    return '\n'.join(line for line, key, phrases in parsed if not is_draft(key, phrases))


def keep_word_marks(before, after, auto_marks, keys):
    """🔄 の上書きで外れた単語のマーク（①など）の語句を、押す前の入力 before から after に足し直す（{段落: 入力} を返す）

    足すのは外れたマークに当たっていた語句だけ（答えにも当たる語句があれば、外れないので足さない）。
    キーのある語句はそのキーの値の末尾に、キーなしの語句は文の行として末尾に。keys は {段落: 確定タグのキー}
    """
    lost = [auto_marks[i] for i in set(auto_marks_of(before, auto_marks)) - set(auto_marks_of(after, auto_marks))]

    def hits(section, key, phrases):
        return [phrase for phrase in phrases
                if any(base_name(section) == m['section'] and key == m['key'] and matches_pattern(m['phrase'], phrase) for m in lost)]

    def restored(section):
        text = after[section]
        for key, phrases in map(parse_line, before.get(section, '').splitlines()):
            words = hits(section, key, phrases)
            if not words:
                continue
            if key:
                current = [phrase for k, ps in map(parse_line, text.splitlines()) if k == key for phrase in ps]
                text = with_key(text, key, ', '.join(dict.fromkeys([*current, *words])), keys[section])
            else:
                text = '\n'.join(filter(None, [text, ', '.join(words)]))
        return text

    return {section: restored(section) for section in after}


# ---- ComfyUI（pj_loratrain の loratrain/backends.py と同じ呼び方） ----

def jpeg_of(path):
    """画像を長辺 IMAGE_SIDE に縮めた JPEG のバイト列にする"""
    with Image.open(path) as image:
        image = image.convert('RGB')
        image.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
        buffer = io.BytesIO()
        image.save(buffer, 'JPEG', quality=90)
        return buffer.getvalue()


def http_json(url, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def upload(url, image, name):
    """画像を ComfyUI の input/pictag/ に上書きで置き、LoadImage に渡す名前を返す"""
    boundary = uuid.uuid4().hex

    def field(key, value):
        return f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()

    body = b''.join([
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
        f'Content-Type: image/jpeg\r\n\r\n'.encode(), image, b'\r\n',
        field('subfolder', UPLOAD_FOLDER), field('overwrite', 'true'), f'--{boundary}--\r\n'.encode()])
    request = urllib.request.Request(f'{url}/upload/image', data=body,
                                     headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
    with urllib.request.urlopen(request, timeout=60) as response:
        saved = json.load(response)
    return f"{saved['subfolder']}/{saved['name']}" if saved.get('subfolder') else saved['name']


def sampling_inputs(temperature, seed):
    """TextGenerateのsampling_modeをonにして、温度とシードを渡す入力。DynamicComboの中の値は
    「sampling_mode.値の名前」の平らなキーで渡す（ComfyUIが辞書に組み直す）"""
    values = {'temperature': temperature, **SAMPLING, 'seed': seed}
    return {'sampling_mode': 'on', **{f'sampling_mode.{key}': value for key, value in values.items()}}


def comfy_graph(image_name, prompt, system, thinking, seed):
    """ComfyUI に送るノードのつながり: Qwen を読む → LoRA を当てる → 画像を読む → 文章を作る → 受け取る

    thinking が True なら1段目（思考オンで、思考を受け取る）、False なら2段目（思考オフで、生成テキストを受け取る）。
    温度は1段目がTHINK_TEMPERATURE、2段目がANSWER_TEMPERATURE。seedはその段のシード
    """
    def node(class_type, **inputs):
        return {'class_type': class_type, 'inputs': inputs}

    lora = {'loras.0.lora_name': TE_LORA, 'loras.0.strength': TE_LORA_STRENGTH, 'loras.0.enabled': True}
    sampling = sampling_inputs(THINK_TEMPERATURE if thinking else ANSWER_TEMPERATURE, seed)
    return {'clip': node('CLIPLoader', clip_name=CLIP, type=CLIP_TYPE, device='default'),
            'lora': node('LoadLoraTextEncoder', clip=['clip', 0], **lora),
            'img': node('LoadImage', image=image_name),
            'tg': node('TextGenerate', clip=['lora', 0], prompt=prompt, max_length=THINK_LENGTH if thinking else MAX_LENGTH,
                       **sampling, image=['img', 0], thinking=thinking, use_default_template=True,
                       system_prompt=system, mtp='auto'),
            'show': node('PreviewAny', source=['tg', 1 if thinking else 0])}


def new_seed():
    """段のシード（頼むたびに引き直す。同じ入力でも毎回違う文になる）"""
    return random.randrange(SEED_LIMIT)


def generate(url, image, name, prompt, system, words=(), timeout=TIMEOUT):
    """画像を送って Qwen に2段で書かせ、答えの文面を返す: 1段目（思考オン）に prompt を、2段目（思考オフ）に
    1段目の思考と、よく使う語句（words）を渡す。シードは段ごとに引き直す（失敗は RuntimeError、時間切れは TimeoutError。
    どちらも段ごと）"""
    image_name = upload(url, image, name)
    thinking = run(url, comfy_graph(image_name, prompt, system, thinking=True, seed=new_seed()), timeout)
    answer = comfy_graph(image_name, words_prompt(thinking, words), system, thinking=False, seed=new_seed())
    return run(url, answer, timeout)


def run(url, graph, timeout=TIMEOUT):
    """ノードのつながりを ComfyUI で実行し、受け取った文面を返す（失敗は RuntimeError、時間切れは TimeoutError）"""
    prompt_id = http_json(f'{url}/prompt', {'prompt': graph})['prompt_id']
    deadline = time.time() + timeout
    while time.time() < deadline:
        entry = http_json(f'{url}/history/{prompt_id}').get(prompt_id)
        status = (entry or {}).get('status', {})
        if status.get('completed') is not None:
            if status.get('status_str') != 'success':
                messages = status.get('messages', [])
                detail = messages[-1][1].get('exception_message', '') if messages else ''
                raise RuntimeError(f'ComfyUI での実行に失敗しました: {detail}'.rstrip(': '))
            return ''.join(entry['outputs']['show']['text'])
        time.sleep(0.25)
    raise TimeoutError(f'ComfyUI の答えが {timeout} 秒で返りませんでした')
