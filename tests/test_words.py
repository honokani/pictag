"""使用中の語句（全プロジェクトの入力から作る辞書）と、入力への語句の足し引き"""
import pytest

from words import (add_phrase, add_sentence, check_section_name, count_sentence_words, count_words, empty_shared, freeze,
                   merge_key, phrase_entries, remove_phrase, remove_sentence, set_choice)


def test_count_words_counts_each_section_key_and_phrase():
    counter = count_words([
        ("girl", "body: long hair, black hair"),
        ("girl", "body: long hair\ngirl walks a dog"),
        ("dog", "fur: brown"),
    ])
    assert counter == {
        ("girl", "body", "long hair"): 2,
        ("girl", "body", "black hair"): 1,
        ("girl", "", "girl walks a dog"): 1,
        ("dog", "fur", "brown"): 1,
    }


def test_phrase_entries_are_sorted_by_use():
    counter = count_words([("girl", "body: black hair"), ("girl", "body: long hair"), ("girl", "body: long hair")])
    assert phrase_entries(counter, empty_shared()) == [
        {"section": "girl", "key": "body", "phrase": "long hair", "count": 2, "here": 0, "shared": False},
        {"section": "girl", "key": "body", "phrase": "black hair", "count": 1, "here": 0, "shared": False},
    ]


def test_phrase_entries_count_uses_in_the_open_project_apart():
    # count はほかのプロジェクトも含めた使用回数、here は開いているプロジェクトの分
    total = count_words([("girl", "body: long hair")] * 3)
    here = count_words([("girl", "body: long hair")])
    assert phrase_entries(total, empty_shared(), here) == [
        {"section": "girl", "key": "body", "phrase": "long hair", "count": 3, "here": 1, "shared": False}]


@pytest.mark.parametrize("text, key, phrase, expected", [
    ("", "body", "long hair", "body: long hair"),
    ("looks: standing", "body", "long hair", "looks: standing\nbody: long hair"),
    ("body: long hair", "body", "black hair", "body: long hair, black hair"),
    ("body: long hair", "body", "long hair", "body: long hair"),
    ("looks: standing", "", "girl walks a dog", "looks: standing\ngirl walks a dog"),
    ("girl walks a dog", "", "girl walks a dog", "girl walks a dog"),
])
def test_add_phrase(text, key, phrase, expected):
    assert add_phrase(text, key, phrase) == expected


@pytest.mark.parametrize("text, key, phrase, expected", [
    ("body: long hair, black hair", "body", "long hair", "body: black hair"),
    ("looks: standing\nbody: long hair", "body", "long hair", "looks: standing"),
    ("looks: standing", "body", "long hair", "looks: standing"),
    ("girl walks a dog\nlooks: standing", "", "girl walks a dog", "looks: standing"),
    ("smile, blush", "", "smile", "blush"),
])
def test_remove_phrase(text, key, phrase, expected):
    assert remove_phrase(text, key, phrase) == expected


def test_add_sentence_adds_a_sentence_with_commas_as_one_line():
    # actionのキーなしの文は、カンマで分けず1行で足す。同じ文（カンマの前後の空白と文末の「.」は問わない）の行があれば変えない
    assert add_sentence("", "guy is standing, with bicycle.") == "guy is standing, with bicycle."
    assert add_sentence("guy is standing.", "guy is standing, with bicycle.") == "guy is standing.\nguy is standing, with bicycle."
    assert add_sentence("guy is standing, with bicycle.", "guy is standing ,with bicycle") == "guy is standing, with bicycle."


def test_remove_sentence_removes_only_the_same_sentence():
    # 同じ文の行だけ消す（その文にカンマで続く文の行と、キーのある行は残す）
    text = "guy is standing.\nguy is standing, with bicycle.\nlooks: guy is standing"
    assert remove_sentence(text, "guy is standing.") == "guy is standing, with bicycle.\nlooks: guy is standing"
    assert remove_sentence(text, "guy is standing ,with bicycle.") == "guy is standing.\nlooks: guy is standing"


@pytest.mark.parametrize("name", ["", "  ", "two\nlines", "サムネイル", "is_dead", "girl:"])
def test_invalid_section_names_are_rejected(name):
    with pytest.raises(ValueError):
        check_section_name(name)


def test_section_name_is_stripped():
    assert check_section_name("  girl ") == "girl"


def test_count_sentence_words_splits_lines_without_key():
    counter = count_sentence_words([
        ("action", "girl spread arms\nguy grab girl's waist"),
        ("action", "looks: standing\ngirl smiles, waves"),
    ])
    assert counter == {("action", w): n for w, n in [
        ("girl", 2), ("spread", 1), ("arms", 1), ("guy", 1), ("grab", 1), ("girl's", 1), ("waist", 1),
        ("smiles", 1), ("waves", 1)]}


def test_freeze_adds_used_entries_once():
    shared = {"templates": {}, "phrases": [{"section": "girl", "key": "body", "phrase": "long hair"}], "words": []}
    phrases = count_words([("girl", "body: long hair, black hair")])
    words = count_sentence_words([("action", "girl smiles")])
    frozen, added = freeze(shared, phrases, words)
    assert added == 3
    assert frozen["phrases"] == [{"section": "girl", "key": "body", "phrase": "long hair"},
                                 {"section": "girl", "key": "body", "phrase": "black hair"}]
    assert frozen["words"] == [{"section": "action", "word": "girl"}, {"section": "action", "word": "smiles"}]


def test_phrase_entries_include_shared_phrases_with_zero_count():
    shared = {"templates": {}, "phrases": [{"section": "girl", "key": "body", "phrase": "short hair"}], "words": []}
    entries = phrase_entries(count_words([("girl", "body: long hair")]), shared)
    assert entries == [
        {"section": "girl", "key": "body", "phrase": "long hair", "count": 1, "here": 0, "shared": False},
        {"section": "girl", "key": "body", "phrase": "short hair", "count": 0, "here": 0, "shared": True},
    ]


CAMERA = ["from front", "from side", "from behind"]


@pytest.mark.parametrize("text, phrase, on, expected", [
    ("", "from behind", True, "view: from behind"),
    ("view: from above, from front", "from behind", True, "view: from above, from behind"),
    ("view: from above, from behind", "from behind", False, "view: from above"),
    ("view: from behind", "from behind", False, ""),
    ("place: classroom", "from side", True, "place: classroom\nview: from side"),
])
def test_set_choice_keeps_one_phrase_of_the_group(text, phrase, on, expected):
    assert set_choice(text, "view", phrase, CAMERA, on) == expected


SHOTS = ["close-up", "portrait", "medium shot", "long shot"]


@pytest.mark.parametrize("text, phrase, on, expected", [
    ("view: close-up face, from below", "portrait", True, "view: from below, portrait"),  # 対象の付いた close-up も置き換える
    ("view: close-up face, from below", "close-up", False, "view: from below"),
    ("view: close-up hands", "close-up", True, "view: close-up"),
    ("view: close-upper body", "portrait", True, "view: close-upper body, portrait"),  # 「close-up 」で始まるものだけ
    ("view: portrait orientation", "medium shot", True, "view: portrait orientation, medium shot"),  # close-up だけ
])
def test_set_choice_treats_close_up_with_a_target_as_close_up(text, phrase, on, expected):
    assert set_choice(text, "view", phrase, SHOTS, on, targeted=["close-up"]) == expected


# ---- 前のキーをまとめる（起動時に face を head へ） ----

GIRL_KEYS = ["looks", "head", "clothes", "body"]


@pytest.mark.parametrize("text, keys, expected", [
    # face の行を、確定タグの並びの head の位置へ（ほかの行はそのまま）
    ("looks: standing, smile\nface: eyes closed, open mouth\nclothes: long dress\nbody: long hair", GIRL_KEYS,
     "looks: standing, smile\nhead: eyes closed, open mouth\nclothes: long dress\nbody: long hair"),
    # head の行があれば、その後ろへ（もうある語句は重ねない）
    ("looks: smile\nhead: red/long hair\nface: eyes closed, red/long hair", GIRL_KEYS, "looks: smile\nhead: red/long hair, eyes closed"),
    # face の行がいくつあっても1つの head の行に。語句の無い face の行も消す
    ("face: eyes closed\nlooks: smile\nface:\n  - face: open mouth", GIRL_KEYS, "looks: smile\nhead: eyes closed, open mouth"),
    ("looks: smile\nface:", GIRL_KEYS, "looks: smile"),
    # 確定タグに head の無い段落（guy など）も head へ（head の行があればそこ、無ければ末尾）
    ("looks: standing\nface: smile\nbody: short hair", ["looks", "clothes", "body"], "looks: standing\nbody: short hair\nhead: smile"),
    ("head: smile\nlooks: standing\nface: grin", ["looks", "clothes", "body"], "head: smile, grin\nlooks: standing"),
    # face が無ければ変えない
    ("looks: smile\nbody: long hair", GIRL_KEYS, "looks: smile\nbody: long hair"),
])
def test_merge_key_moves_every_phrase_of_the_old_key_into_the_new_one(text, keys, expected):
    assert merge_key(text, "face", "head", keys) == expected


# ---- 顔と髪の部位の今の状態（0.6.14で、headのある段落ではlooksからheadにした） ----

def test_names_head_part_finds_phrases_naming_a_part_of_the_face_or_hair():
    # 顔と髪の部位（eyes・mouth・lips・teeth・tongue・cheeks・hairなど）を名指しする語句。人物全体のもの（smile・anxious face・
    # wet in rain）は除く。部位を名指ししても、飾り（clothesに書く。blue hair tie）・手（しぐさ。hand on cheek）・視線（actionに
    # 書く。eye contact）の語句は除く。ほかの語の一部（chair・hairband・earrings）では合わせない
    from words import names_head_part
    assert [p for p in ["eyes closed", "half-closed eyes", "open mouth", "parted lips", "clenched teeth", "tongue out",
                        "blushing cheeks", "wet hair", "red/long hair", "Messy Hair"] if not names_head_part(p)] == []
    assert [p for p in ["smile", "blush", "anxious face", "wet in rain", "sweat dropping", "blue hair tie", "hair ribbon",
                        "red hair ornament", "hand on cheek", "finger to lips", "eye contact", "looking at viewer",
                        "chair", "hairband", "earrings"] if names_head_part(p)] == []


@pytest.mark.parametrize("text, expected", [
    # looksの行の、部位を名指しする語句だけをheadの行の後ろへ（ほかのキーの語句（clothesのblue hair tie）は見ない）
    ("looks: standing, eyes closed, smile, hair ribbon\nhead: red/long hair\nclothes: blue hair tie",
     "looks: standing, smile, hair ribbon\nhead: red/long hair, eyes closed\nclothes: blue hair tie"),
    # headの行が無ければ、確定タグの並びの位置に作る。語句が無くなったlooksの行は消す
    ("looks: tongue out\nclothes: dress", "head: tongue out\nclothes: dress"),
    # 移すものが無ければ変えない
    ("looks: standing, smile\nclothes: blue hair tie", "looks: standing, smile\nclothes: blue hair tie"),
])
def test_move_head_parts_moves_the_states_of_parts_from_looks_to_head(text, expected):
    from words import move_head_parts
    assert move_head_parts(text, "looks", "head", ["looks", "head", "clothes", "body"]) == expected


# ---- 画像の上に描いた物（0.6.18で、pictureのextra（場面の物）からoverlayに分けた） ----

PICTURE_KEYS = ["place", "characters", "vibes", "view", "extra", "overlay"]


def test_names_overlay_finds_phrases_naming_what_is_drawn_over_the_picture():
    # 吹き出し（speech・thoughtとbubble・balloon）、文字（末尾がtextで、on・withなどで場面の物に書いたものでない）、字幕・擬音・
    # 効果音・透かし・署名、隠し（censorで始まる語）。場面の物（soap bubbles・hot air balloon・sign with text・textured wall・
    # mosaic floor・black bar stool）とレンズの光（lens flare）は除く
    from words import names_overlay
    assert [p for p in ["speech bubble", "Speech Bubbles", "empty thought bubble", "speech balloon", "text", "Japanese text",
                        "speech bubble with text", "subtitles", "onomatopoeia", "sfx", "sound effects", "watermark",
                        "artist signature", "censored", "mosaic censoring", "black censor bar"] if not names_overlay(p)] == []
    assert [p for p in ["blue sky", "palm tree", "soap bubbles", "bubble tea", "hot air balloon", "sign with text",
                        "text on sign", "neon text sign", "textured wall", "mosaic floor", "black bar stool", "lens flare"]
            if names_overlay(p)] == []


def test_names_effect_symbol_finds_hearts_stars_and_sparkles_drawn_as_symbols():
    # 記号として描いたハート・星・キラキラ: ハート・キラキラの語が語句の終わりか、そのあとに場所・つなぎ・記号の印の語が続くもの
    # （pink hearts・hearts in the air・heart symbols）と、星の語がそうで、floating・effect・symbolなどの印が付くもの
    # （floating stars・star effect）。星だけの語句（夜空の星）・ハートなどの形の物（heart balloon）・人物の部位を含む語句
    # （sparkles in eyes）・光の効果は除く。画像の上に描いた物（names_overlay）にも入る
    from words import names_effect_symbol, names_overlay
    symbols = ["hearts", "pink hearts", "Floating Hearts", "hearts in the air", "hearts and stars", "heart symbols", "spoken heart",
               "heart (symbol)", "star effect", "star symbols", "floating stars", "sparkles", "pink sparkles", "sparkle effects"]
    assert [p for p in symbols if not names_effect_symbol(p)] == []
    assert [p for p in symbols if not names_overlay(p)] == []
    assert [p for p in ["stars", "twinkling stars", "stars in the sky", "starry sky", "shooting star", "heart balloon",
                        "floating heart balloons", "heart-shaped balloon", "star-shaped pillow", "sparkling eyes",
                        "sparkles in eyes", "light effects", "lens flare"] if names_effect_symbol(p)] == []


@pytest.mark.parametrize("text, expected", [
    # extraの行の、画像の上に描いた物の語句だけを、確定タグの並びの位置（extraの次）のoverlayの行へ。ほかのキーの語句は見ない
    ("place: beach, text\nview: from side\nextra: palm tree, speech bubble, Japanese text",
     "place: beach, text\nview: from side\nextra: palm tree\noverlay: speech bubble, Japanese text"),
    # overlayの行があれば、その後ろへ。語句が無くなったextraの行は消す
    ("extra: sound effects\noverlay: speech bubble", "overlay: speech bubble, sound effects"),
    # 移すものが無ければ変えない
    ("place: beach\nextra: blue sky, palm tree", "place: beach\nextra: blue sky, palm tree"),
])
def test_move_named_moves_what_is_drawn_over_the_picture_from_extra_to_overlay(text, expected):
    from words import move_named, names_overlay
    assert move_named(text, "extra", "overlay", PICTURE_KEYS, names_overlay) == expected


def test_add_template_key_puts_a_key_after_another_in_the_template_once():
    # 確定タグの組に足す（afterの次に。afterが無ければ末尾。もうあれば変えない。組が無ければ変えない）
    from words import add_template_key
    shared = {**empty_shared(), "templates": {"picture": ["place", "characters", "vibes", "view", "extra"],
                                              "subject": ["looks", "clothes", "body"]}}
    added = add_template_key(shared, "picture", "extra", "overlay")
    assert added["templates"] == {"picture": PICTURE_KEYS, "subject": ["looks", "clothes", "body"]}
    assert add_template_key(added, "picture", "extra", "overlay") == added
    middle = {**shared, "templates": {"picture": ["place", "extra", "view"]}}
    assert add_template_key(middle, "picture", "extra", "overlay")["templates"]["picture"] == ["place", "extra", "overlay", "view"]
    moved = {**shared, "templates": {"picture": ["place", "view"]}}
    assert add_template_key(moved, "picture", "extra", "overlay")["templates"]["picture"] == ["place", "view", "overlay"]
    assert add_template_key(shared, "girl", "looks", "overlay") == shared
    assert empty_shared()["templates"]["picture"] == PICTURE_KEYS  # 新しい辞書は、はじめからextraの次にoverlay
