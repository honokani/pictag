"""共用辞書の管理（登録・削除・改名）と排他制限のグループ（関数単体）"""
import pytest

from groups import blocked_by, clean_groups, drop_orphan_groups, group_of, normalize_groups
from words import (check_phrase, delete_group, empty_shared, group_phrases, move_phrases, move_registered, name_group, register_phrases,
                   register_words, rename_phrase, rename_registered, replace_phrases, replace_registered, replace_registered_sentences,
                   replace_sentences, ungroup_phrases, unregister_phrases, unregister_words, without_period)

POSTURES = ["standing", "sitting", "lying"]
SUBJECT_KEYS = ["looks", "clothes", "body"]


def test_normalize_merges_groups_sharing_a_phrase_and_drops_empty_ones():
    groups = [{"key": "looks", "phrases": ["standing", "sitting"]},
              {"key": "clothes", "phrases": ["suit", "sitting"]},  # 別のキーとはまとめない
              {"key": "looks", "phrases": ["lying", "kneeling"]},
              {"key": "looks", "phrases": ["sitting", "lying"]},  # 1つ目と3つ目をつなぐ
              {"key": "body", "phrases": ["short hair"]},  # 語句が1つの kind も残す
              {"key": "body", "phrases": []}]  # 語句の無い kind は消える
    assert normalize_groups(groups) == [
        {"key": "looks", "phrases": ["standing", "sitting", "lying", "kneeling"]},
        {"key": "clothes", "phrases": ["suit", "sitting"]},
        {"key": "body", "phrases": ["short hair"]},
    ]


def test_group_of_and_blocked_by():
    groups = [{"key": "looks", "phrases": POSTURES}]
    assert group_of(groups, "looks", "sitting") == groups[0]
    assert group_of(groups, "body", "sitting") is None

    text = "looks: sitting, smile\nclothes: suit"
    assert blocked_by(groups, text, "looks", "standing") == "sitting"
    assert blocked_by(groups, text, "looks", "sitting") is None  # 自分自身とはぶつからない
    assert blocked_by(groups, text, "looks", "eyes closed") is None  # グループの外
    assert blocked_by(groups, "clothes: standing", "looks", "lying") is None  # 別のキーの行


FACES = {"key": "face", "phrases": ["smiling face", "surprised face"], "name": " face", "affix": "suffix"}
EYES = {"key": "eyes", "phrases": ["eyes closed", "eyes open"], "name": "eyes ", "affix": "prefix"}


def test_a_group_with_a_suffix_or_prefix_takes_in_every_phrase_that_has_it():
    # suffix は名前で終わる語句、prefix は名前で始まる語句（同じキー）をいつも仲間にする。名前の空白もそのまま比べる
    groups = [FACES, EYES]
    assert group_of(groups, "face", "crying face") == FACES
    assert group_of(groups, "face", "smileface") is None  # 「 face」で終わらない
    assert group_of(groups, "looks", "crying face") is None  # 別のキー
    assert group_of(groups, "eyes", "eyes half closed") == EYES
    assert blocked_by(groups, "face: crying face, blush", "face", "smiling face") == "crying face"
    assert blocked_by(groups, "face: smileface", "face", "smiling face") is None


def test_normalize_keeps_the_first_name_and_groups_with_a_rule():
    groups = [FACES,
              {"key": "face", "phrases": ["smiling face", "grin"], "name": "mouth"},  # 一覧が重なれば、先にあった方の名前
              {"key": "face", "phrases": ["crying face", "pout"]},  # 1つ目の決まり（ face で終わる）に合うだけでは重ならない（一覧が先）
              {"key": "eyes", "phrases": ["eyes closed"], "name": "eyes ", "affix": "prefix"}]  # 決まりがあれば語句が1つでも残す
    assert normalize_groups(groups) == [
        {"key": "face", "phrases": ["smiling face", "surprised face", "grin"], "name": " face", "affix": "suffix"},
        {"key": "face", "phrases": ["crying face", "pout"]},
        {"key": "eyes", "phrases": ["eyes closed"], "name": "eyes ", "affix": "prefix"}]


EYE_COLORS = {"key": "face", "phrases": ["brown eyes"], "name": "eyes", "affix": "suffix"}  # ._eyes
EYE_STATES = {"key": "face", "phrases": ["closed eyes", "open eyes", "half closed eyes"], "name": "eye state"}


@pytest.mark.parametrize("groups", [[EYE_COLORS, EYE_STATES], [EYE_STATES, EYE_COLORS]])
def test_a_phrase_listed_in_a_kind_is_not_taken_in_by_the_rule_of_another(groups):
    # 一覧に入れた語句は、ほかの kind の前後の決まりより先（kind の並びによらない）。._eyes の決まりに合う closed eyes も、
    # .eye state の一覧に入れれば .eye state の仲間で、色（brown eyes）とはぶつからない。色どうし・状態どうしはぶつかる
    assert group_of(groups, "face", "closed eyes") == EYE_STATES
    assert group_of(groups, "face", "blue eyes") == EYE_COLORS  # どの一覧にも無ければ、決まりで
    assert blocked_by(groups, "face: brown eyes", "face", "closed eyes") is None
    assert blocked_by(groups, "face: closed eyes", "face", "brown eyes") is None
    assert blocked_by(groups, "face: brown eyes, closed eyes", "face", "blue eyes") == "brown eyes"
    assert blocked_by(groups, "face: brown eyes, closed eyes", "face", "open eyes") == "closed eyes"
    assert normalize_groups(groups) == groups  # 決まりに合うだけでは、まとめない


def test_clean_groups_keeps_only_a_valid_name_and_rule():
    loaded = [FACES, {"key": "body", "phrases": ["x", "y"], "name": 3, "affix": "sideways"}]
    assert clean_groups(loaded) == [FACES, {"key": "body", "phrases": ["x", "y"]}]


def test_clean_groups_reads_an_old_postfix_as_suffix():
    # 0.5.36 までの共用辞書の postfix は、suffix として読む（決まりだけで仲間を持つ kind も消さない）
    old = {"key": "face", "phrases": [], "name": " face", "affix": "postfix"}
    assert clean_groups([old]) == [{**old, "affix": "suffix"}]


def test_kinds_with_the_same_label_in_a_key_are_merged():
    # 同じキーで名前と前後の決まりが同じ kind（印が同じ）は、仲間の語句が重ならなくても1つにまとめる（先の kind の位置と排他制限）。
    # キーが違う kind、前後の決まりが違う kind は別のまま
    first = {"key": "body", "phrases": ["ponytail"], "name": "hair"}
    second = {"key": "body", "phrases": ["braids"], "name": "hair", "exclusive": False}
    other_key = {"key": "looks", "phrases": ["bun"], "name": "hair"}
    suffix = {"key": "body", "phrases": ["long hair"], "name": "hair", "affix": "suffix"}
    assert normalize_groups([first, second, other_key, suffix]) == [
        {"key": "body", "phrases": ["ponytail", "braids"], "name": "hair"}, other_key, suffix]


def test_renaming_a_kind_to_the_label_of_another_merges_them():
    # .hair があるときに作った ._hair を .hair にすると、1つにまとまる（仲間の語句が重ならなくても）
    shared = {**empty_shared(), "groups": [{"key": "body", "phrases": ["ponytail"], "name": "hair"},
                                            {"key": "body", "phrases": ["wavy hair"], "name": "hair", "affix": "suffix"}]}
    assert name_group(shared, "body", "wavy hair", "hair", "", True)["groups"] == [
        {"key": "body", "phrases": ["ponytail", "wavy hair"], "name": "hair"}]


def test_delete_group_removes_only_the_kind_with_that_key_and_label():
    # キー・名前・前後の決まりで決めた kind だけを消す（仲間の語句が無い kind も消せる）
    groups = [{"key": "body", "phrases": [], "name": "hiar", "affix": "suffix"},
              {"key": "body", "phrases": ["ponytail"], "name": "hiar"},
              {"key": "looks", "phrases": [], "name": "hiar", "affix": "suffix"}]
    shared = {**empty_shared(), "groups": groups}
    assert delete_group(shared, "body", "hiar", "suffix")["groups"] == groups[1:]
    assert delete_group(shared, "body", "hiar", "")["groups"] == [groups[0], groups[2]]


def test_drop_orphan_groups_removes_kinds_without_any_member():
    # 仲間の語句が1つも無い kind（一覧の語句も、前後の決まりに合う語句も、ある語句の中に無い）を除く。キーも見る
    phrases = {("looks", "standing"), ("body", "red/long hair"), ("face", "smile")}
    kept = [{"key": "looks", "phrases": ["standing", "kneeling"], "name": "posture"},  # 1つでもあれば残す
            {"key": "body", "phrases": [], "name": " hair", "affix": "suffix"}]  # 決まりに合う語句がある
    orphans = [{"key": "body", "phrases": [], "name": "hiar", "affix": "suffix"},
               {"key": "looks", "phrases": ["kneeling"], "name": "pose"},
               {"key": "looks", "phrases": ["smile"], "name": "smile"}]  # 別のキーの語句は仲間でない
    assert drop_orphan_groups(kept + orphans, phrases) == kept


def test_group_phrases_with_a_name_and_name_group():
    shared = group_phrases(empty_shared(), "face", ["smiling face", "surprised face"], " face", "suffix")
    assert shared["groups"] == [FACES]
    shared = group_phrases(shared, "face", ["crying face", "pout"])  # 今あるグループ（決まりで重なる）に足すと、名前はそのまま
    phrases = ["smiling face", "surprised face", "crying face", "pout"]
    assert shared["groups"] == [{**FACES, "phrases": phrases}]
    shared = name_group(shared, "face", "pout", "mouth", "")  # 仲間の語句でグループを選び、名前を変える（前後の決まりなし）
    assert shared["groups"] == [{"key": "face", "phrases": phrases, "name": "mouth"}]
    assert name_group(shared, "face", "pout", "  ", "suffix")["groups"] == [{"key": "face", "phrases": phrases}]  # 空白だけなら番号


def test_naming_a_kind_for_phrases_moves_them_out_of_the_list_of_another_kind():
    # 名前を付けて付与すると、語句をほかの kind の一覧から外して、この kind の一覧に入れる（._eyes を作るときに選んだ
    # closed eyes も、.eye state に移る）。名前を付けずに付与すると、語句の入っている kind（決まりで入っていても）に足す
    shared = {**empty_shared(), "groups": [{**EYE_COLORS, "phrases": ["brown eyes", "closed eyes"]}]}
    moved = group_phrases(shared, "face", ["closed eyes", "open eyes"], "eye state", "", True)
    states = {"key": "face", "phrases": ["closed eyes", "open eyes"], "name": "eye state"}
    assert moved["groups"] == [EYE_COLORS, states]
    assert group_of(moved["groups"], "face", "closed eyes") == states
    joined = group_phrases(moved, "face", ["blue eyes"])  # 決まりで ._eyes に入っている
    assert joined["groups"] == [{**EYE_COLORS, "phrases": ["brown eyes", "blue eyes"]}, states]
    winked = group_phrases(moved, "face", ["closed eyes", "wink"])  # closed eyes は .eye state（._eyes の決まりにも合うが、一覧が先）
    assert winked["groups"] == [EYE_COLORS, {**states, "phrases": ["closed eyes", "open eyes", "wink"]}]
    # 付与した語句（決まりに合わずに一覧に入れた語句）と一緒に選ぶと、決まりで入っていた語句も、付与した語句の kind に移る（2つの
    # kind を1つにまとめない）。一覧に入れていても、その kind の決まりに合う語句（brown eyes）は、決まりで入っているのと同じ
    squinted = group_phrases(moved, "face", ["open eyes", "squinting eyes"])
    assert squinted["groups"] == [EYE_COLORS, {**states, "phrases": ["closed eyes", "open eyes", "squinting eyes"]}]
    browned = group_phrases(moved, "face", ["open eyes", "brown eyes"])
    assert browned["groups"] == [{**EYE_COLORS, "phrases": []}, {**states, "phrases": ["closed eyes", "open eyes", "brown eyes"]}]
    same = group_phrases(moved, "face", ["half closed eyes"], "eyes", "suffix", True)  # 名前の候補で ._eyes を選んだとき
    assert same["groups"] == [{**EYE_COLORS, "phrases": ["brown eyes", "half closed eyes"]}, states]


def test_register_adds_only_new_entries():
    shared = register_phrases(empty_shared(), [("girl", "looks", "standing"), ("guy", "looks", "standing")])
    again = register_phrases(shared, [("girl", "looks", "standing"), ("girl", "looks", "sitting")])
    assert again["phrases"] == [{"section": "girl", "key": "looks", "phrase": "standing"},
                                {"section": "guy", "key": "looks", "phrase": "standing"},
                                {"section": "girl", "key": "looks", "phrase": "sitting"}]
    words = register_words(again, [("action", "spread"), ("action", "spread")])
    assert words["words"] == [{"section": "action", "word": "spread"}]


def test_unregister_removes_key_phrase_of_every_section_and_from_groups():
    shared = register_phrases(empty_shared(), [("girl", "looks", "standing"), ("guy", "looks", "standing"),
                                               ("girl", "looks", "sitting"), ("girl", "body", "standing")])
    shared = group_phrases(shared, "looks", ["standing", "sitting"])
    out = unregister_phrases(shared, [("looks", "standing")])
    assert out["phrases"] == [{"section": "girl", "key": "looks", "phrase": "sitting"},
                              {"section": "girl", "key": "body", "phrase": "standing"}]
    assert out["groups"] == [{"key": "looks", "phrases": ["sitting"]}]  # 語句が1つになった kind も残る


def test_unregister_words_of_every_section():
    shared = register_words(empty_shared(), [("action", "spread"), ("girl", "spread"), ("action", "arms")])
    assert unregister_words(shared, ["spread"])["words"] == [{"section": "action", "word": "arms"}]


def test_rename_registered_merges_duplicates_and_renames_in_groups():
    shared = register_phrases(empty_shared(), [("girl", "looks", "standnig"), ("girl", "looks", "standing"),
                                               ("guy", "looks", "standnig")])
    shared = group_phrases(shared, "looks", ["standnig", "sitting"])
    out = rename_registered(shared, "looks", "standnig", "standing")
    assert out["phrases"] == [{"section": "girl", "key": "looks", "phrase": "standing"},
                              {"section": "guy", "key": "looks", "phrase": "standing"}]
    assert out["groups"] == [{"key": "looks", "phrases": ["standing", "sitting"]}]


def test_move_phrases_to_the_line_of_another_key():
    text = "looks: black ponytail hair, smile\nbody: bare hands"
    assert move_phrases(text, "looks", "body", ["black ponytail hair"], SUBJECT_KEYS) == (
        "looks: smile\nbody: bare hands, black ponytail hair")
    assert move_phrases("looks: a, b, c", "looks", "body", ["a", "c", "a"], SUBJECT_KEYS) == "looks: b\nbody: a, c"


def test_move_phrases_puts_a_new_key_line_in_template_order_and_drops_an_emptied_line():
    text = "looks: black ponytail hair\nclothes: school uniform\ngirl is smiling"
    assert move_phrases(text, "looks", "body", ["black ponytail hair"], SUBJECT_KEYS) == (
        "clothes: school uniform\nbody: black ponytail hair\ngirl is smiling")


def test_move_phrases_already_in_the_destination_only_leave_the_source():
    text = "looks: smile, black ponytail hair\nbody: black ponytail hair"
    assert move_phrases(text, "looks", "body", ["black ponytail hair"], SUBJECT_KEYS) == "looks: smile\nbody: black ponytail hair"


def test_move_phrases_to_a_key_outside_the_template_keeps_its_line_or_goes_last():
    text = "looks: smile, ponytail\nhair: black\ngirl is smiling"
    assert move_phrases(text, "looks", "hair", ["ponytail"], SUBJECT_KEYS) == "looks: smile\nhair: black, ponytail\ngirl is smiling"
    assert move_phrases("looks: ponytail\nbody: bare hands", "looks", "hair", ["ponytail"], SUBJECT_KEYS) == (
        "body: bare hands\nhair: ponytail")


def test_move_phrases_leaves_text_without_them_alone():
    text = "looks: smile\nclothes: ponytail\nponytail"  # 別のキーとキーなしの文の語句は動かさない
    assert move_phrases(text, "looks", "body", ["ponytail"], SUBJECT_KEYS) == text


def test_move_registered_changes_the_key_in_the_chosen_sections_only():
    shared = register_phrases(empty_shared(), [("dog A", "looks", "lying"), ("dog B", "looks", "lying"),
                                               ("girl", "looks", "lying"), ("dog A", "body", "lying")])
    out = move_registered(shared, lambda section: section.startswith("dog"), "looks", "body", ["lying"])
    assert out["phrases"] == [{"section": "dog A", "key": "body", "phrase": "lying"},  # 重なれば1つに
                              {"section": "dog B", "key": "body", "phrase": "lying"},
                              {"section": "girl", "key": "looks", "phrase": "lying"}]


def test_rename_phrase_in_input_lines_of_the_key_only():
    text = "looks: standnig, smile\nclothes: standnig\nlooks: standing, standnig"
    assert rename_phrase(text, "looks", "standnig", "standing") == (
        "looks: standing, smile\nclothes: standnig\nlooks: standing")


def test_replace_phrases_in_input_lines_of_the_key_only():
    text = "looks: dark hair, smile\nbody: dark hair\ndark hair"  # 別のキーとキーなしの文の語句は変えない
    assert replace_phrases(text, "looks", ["dark hair"], "black hair") == "looks: black hair, smile\nbody: dark hair\ndark hair"
    assert replace_phrases("looks: a, b, c", "looks", ["c", "a"], "x") == "looks: x, b"  # 1つにまとめる（前の方の位置に）
    assert replace_phrases("looks: grin, smile", "looks", ["grin"], "smile") == "looks: smile"  # 今ある語句にもまとめられる


def test_replace_registered_in_the_chosen_sections_only_and_keeps_groups():
    shared = register_phrases(empty_shared(), [("girl", "looks", "grin"), ("girl", "looks", "smile"),
                                               ("guy", "looks", "grin")])
    shared = group_phrases(shared, "looks", ["grin", "frown"])
    out = replace_registered(shared, lambda section: section == "girl", "looks", ["grin"], "smile")
    assert out["phrases"] == [{"section": "girl", "key": "looks", "phrase": "smile"},  # 重なれば1つに
                              {"section": "guy", "key": "looks", "phrase": "grin"}]
    assert out["groups"] == [{"key": "looks", "phrases": ["grin", "frown"]}]  # グループは段落をまたぐので変えない


def test_without_period_drops_one_period_at_the_end():
    assert without_period(" girl sits. ") == "girl sits"
    assert without_period("girl sits") == "girl sits"
    assert without_period("girl waves!") == "girl waves!"


def test_replace_sentences_compares_phrases_without_the_period_and_keeps_it():
    # キーなしの文の語句（カンマの区切り）を、文末の「.」を外して比べる。「.」で終わる語句を置き換えたら、置き換えた語句にも付ける
    text = "girl sits on chair, holding cup.\ngirl holds cup.\nlooks: holding cup"  # キーのある行は変えない
    assert replace_sentences(text, ["holding cup"], "holding mug") == (
        "girl sits on chair, holding mug.\ngirl holds cup.\nlooks: holding cup")
    assert replace_sentences(text, ["girl sits on chair"], "girl stands") == (
        "girl stands, holding cup.\ngirl holds cup.\nlooks: holding cup")
    assert replace_sentences(text, ["girl holds cup", "holding cup"], "girl drinks tea") == (
        "girl sits on chair, girl drinks tea.\ngirl drinks tea.\nlooks: holding cup")
    assert replace_sentences("girl waves.", ["girl waves"], "girl waves hello!") == "girl waves hello!"  # . ! ?で終わる語句には足さない
    assert replace_sentences("girl grins, girl smiles", ["girl grins"], "girl smiles") == "girl smiles"  # 同じ行で重なれば1つに


def test_replace_registered_sentences_in_the_chosen_sections_only():
    shared = register_phrases(empty_shared(), [("action", "", "girl sits."), ("action", "", "girl stands."),
                                               ("action", "pose", "girl sits"), ("else", "", "girl sits.")])
    out = replace_registered_sentences(shared, lambda section: section == "action", ["girl sits"], "girl stands")
    assert out["phrases"] == [{"section": "action", "key": "", "phrase": "girl stands."},  # 「.」は元のまま。重なれば1つに
                              {"section": "action", "key": "pose", "phrase": "girl sits"},  # キーのある語句は変えない
                              {"section": "else", "key": "", "phrase": "girl sits."}]  # ほかの段落は変えない


def test_replace_sentences_replaces_a_run_of_phrases_so_a_sentence_with_commas_too():
    # oldsとnewはカンマの入った文でもよい（カンマで区切った語句の続きに合えば置き換える。長く合う方が先）。カンマの前までの文は、
    # その文にカンマで続く文のその部分も置き換える
    text = "guy is standing.\nguy is standing, with bicycle.\ngirl waves, guy is standing, with bicycle, smiling.\nlooks: guy is standing"
    assert replace_sentences(text, ["guy is standing, with bicycle"], "guy rides bicycle") == (
        "guy is standing.\nguy rides bicycle.\ngirl waves, guy rides bicycle, smiling.\nlooks: guy is standing")
    assert replace_sentences(text, ["guy is standing"], "guy stands") == (
        "guy stands.\nguy stands, with bicycle.\ngirl waves, guy stands, with bicycle, smiling.\nlooks: guy is standing")
    assert replace_sentences(text, ["guy is standing", "guy is standing, with bicycle"], "guy rides bicycle") == (
        "guy rides bicycle.\nguy rides bicycle.\ngirl waves, guy rides bicycle, smiling.\nlooks: guy is standing")
    # newもカンマを使える。同じ語句が重なれば1つに（文末の「.」は外して比べ、行の「.」は残す）
    assert replace_sentences("guy is standing.\nguy is standing, with bicycle.", ["guy is standing"],
                             "guy is standing, with bicycle") == "guy is standing, with bicycle.\nguy is standing, with bicycle."


def test_replace_registered_sentences_splits_a_phrase_that_became_a_sentence_with_commas():
    # 共用辞書の語句は、文をカンマで分けた語句。カンマの入った文に置き換えたら、カンマで分けた語句にする（重なれば1つに）
    shared = register_phrases(empty_shared(), [("action", "", "guy is standing."), ("action", "", "with dog.")])
    out = replace_registered_sentences(shared, lambda section: section == "action", ["guy is standing"], "guy sits, with dog")
    assert out["phrases"] == [{"section": "action", "key": "", "phrase": "guy sits"},
                              {"section": "action", "key": "", "phrase": "with dog."}]


def test_group_phrases_extends_the_group_a_phrase_is_in():
    shared = group_phrases(empty_shared(), "looks", ["standing", "sitting"])
    shared = group_phrases(shared, "looks", ["lying", "sitting"])
    assert shared["groups"] == [{"key": "looks", "phrases": POSTURES}]


def test_ungroup_keeps_a_kind_with_one_phrase_and_drops_an_empty_one():
    shared = group_phrases(empty_shared(), "looks", POSTURES)
    shared = ungroup_phrases(shared, [("looks", "lying"), ("looks", "sitting")])
    assert shared["groups"] == [{"key": "looks", "phrases": ["standing"]}]
    assert ungroup_phrases(shared, [("looks", "standing")])["groups"] == []


def test_a_kind_that_is_not_exclusive_blocks_nothing():
    # 排他制限でない kind（分類だけ）は、同じ行に仲間があってもぶつからない。排他制限は kind ごと（書いていなければ排他制限あり）
    hair = {"key": "body", "phrases": ["long hair", "black hair"], "exclusive": False}
    assert blocked_by([hair], "body: long hair", "body", "black hair") is None
    assert blocked_by([{"key": "body", "phrases": ["long hair", "black hair"]}], "body: long hair", "body", "black hair") == "long hair"
    assert clean_groups([hair, {"key": "looks", "phrases": ["a", "b"], "exclusive": "no"}]) == [
        hair, {"key": "looks", "phrases": ["a", "b"]}]  # 形の正しくない値は排他制限のまま


def test_group_phrases_and_name_group_set_whether_a_kind_is_exclusive():
    shared = group_phrases(empty_shared(), "body", ["long hair"], "hair", "suffix", False)  # 語句1つでも kind にできる
    assert shared["groups"] == [{"key": "body", "phrases": ["long hair"], "name": "hair", "affix": "suffix", "exclusive": False}]
    shared = name_group(shared, "body", "black hair", "hair", "suffix", True)  # 決まりの仲間で選び、排他制限にする
    assert shared["groups"] == [{"key": "body", "phrases": ["long hair"], "name": "hair", "affix": "suffix"}]


@pytest.mark.parametrize("key, phrase, message", [
    ("looks", "  ", "語句を入力してください"),
    ("looks", "standing, sitting", "カンマ"),
    ("looks", "standing\nsitting", "改行"),
    ("", "girl: smile", "「:」"),
])
def test_check_phrase_rejects(key, phrase, message):
    with pytest.raises(ValueError, match=message):
        check_phrase(key, phrase)


def test_check_phrase_trims_and_allows_colon_after_a_key():
    assert check_phrase("looks", "  standing ") == "standing"
    assert check_phrase("looks", ".smile") == "smile"  # 語句の頭の「.」は外す（「.」で始まるのは kind の名前）
    assert check_phrase("extra", "3:4 ratio") == "3:4 ratio"


def test_empty_shared_has_no_groups():
    assert empty_shared()["groups"] == []
