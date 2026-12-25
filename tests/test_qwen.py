"""Qwen（ComfyUI の TextGenerate）で空の欄を下書きする: 送る文面・答えの分け方・空の欄への入れ方・API
（museに1回で頼む--museのAPIも。答えの分け方・入れ方はQwenと同じ）"""
import base64
import random
import re

import pytest

import app as pictag
from helpers import FakeComfy, FakeMuse, make_images
from muse import CONTENT_RULE
from public_samples import SCENES
from qwen import (CAUTION, EXAMPLE_COUNT, INSTRUCTIONS, REWRITE_INTRO, SAMPLE_COUNT, WORD_ROW_COUNT, characters_note, clear_drafts,
                  comfy_graph, drop_overlaps, fill_section, frequent_words, is_sparse, keep_word_marks, match_section,
                  overlaps, parse_caption, pick_random_samples, pick_samples, pick_tiered_samples, reference_words,
                  skeleton, system_prompt, tidy_sentences, tidy_view, user_prompt, view_groups, view_rule, words_prompt,
                  written_skeleton)

PICTURE = ["place", "characters", "vibes", "view", "extra"]
SUBJECT = ["looks", "clothes", "body"]
# ひな形のpictureのextraとelseに添える、書くもの
EXTRA_LINE = ("  - extra: (other notable things that place does not name, such as speech bubbles, text or objects; "
              "nothing about the characters)")
ELSE_LINE = "  - (only main characters that are not people, such as an animal or a monster; e.g. dog: brown fur, sitting)"
# ひな形の人物の段落のキーに添える、書くもの（looksは一時的なもの（視線はactionへ）、face・clothes・bodyは普遍的なもの）
LOOKS_LINE = "  - looks: (temporary states only, such as expression; gaze such as looking at viewer goes to action)"
FACE_LINE = "  - face: (permanent features of the face only; a smile goes to looks)"
CLOTHES_LINE = "  - clothes: (what the character always wears, including accessories such as a hair tie)"
BODY_LINE = "  - body: (permanent features of the body, such as dark skin)"


def fill_text(text, lines, keys):
    """fill_section で入れたあとの入力（入れたものは見ない）"""
    return fill_section(text, lines, keys)[0]


# ---- 送る文面 ----

def test_skeleton_lists_keys_without_values_and_shows_keyless_sections_an_example():
    sections = [("picture", PICTURE), ("action", []), ("girl", SUBJECT), ("else", [])]
    assert skeleton(sections) == ("picture:\n  - place:\n  - characters:\n  - vibes:\n  - view:\n"
                                  f"{EXTRA_LINE}\n\n"
                                  "action:\n  - (e.g. girl is running.)\n\n"
                                  f"girl:\n{LOOKS_LINE}\n{CLOTHES_LINE}\n{BODY_LINE}\n\n"
                                  f"else:\n{ELSE_LINE}")


def test_skeleton_takes_the_sentence_example():
    # 文の例は、プロジェクトで多い方の動詞の形に合わせて渡せる（else の例は変わらない）
    assert skeleton([("action", []), ("else", [])], "(e.g. boy sits.)") == (
        f"action:\n  - (e.g. boy sits.)\n\nelse:\n{ELSE_LINE}")


def test_skeleton_tells_what_goes_in_extra_and_else():
    # 名前だけだと「おまけ」「そのほか」と読まれ、extraに人物の服（white socks）、elseに物（window: large glass pane）が
    # 入るので、書くものを括弧で添える。extraはplaceに書かない目に付く物（人物のことは書かない）、elseは人物でない主役だけ。
    # extraの説明はpictureのextraにだけ（ほかの段落のextraには書かない）。viewの選び方とも並ぶ
    assert skeleton([("picture", ["place", "view", "extra"]), ("girl", ["looks", "extra"]), ("else", [])],
                    view="(rule)") == ("picture:\n  - place:\n  - view: (rule)\n"
                                       f"{EXTRA_LINE}\n\n"
                                       f"girl:\n{LOOKS_LINE}\n  - extra:\n\n"
                                       f"else:\n{ELSE_LINE}")


def test_skeleton_tells_temporary_looks_and_permanent_face_clothes_body():
    # 人物の段落（girl・girl A・guy…）のキーに書くものを添える: looksは一時的なもの（表情。looking at viewerのような視線は
    # actionへ）、face・clothes・bodyは普遍的なもの（smileはlooks、hair tieはclothes、dark skinはbody）。人物でない段落
    # （picture）のキーには添えない
    assert skeleton([("girl A", ["looks", "face", "clothes", "body"]), ("guy", SUBJECT), ("picture", ["place"])]) == (
        f"girl A:\n{LOOKS_LINE}\n{FACE_LINE}\n{CLOTHES_LINE}\n{BODY_LINE}\n\n"
        f"guy:\n{LOOKS_LINE}\n{CLOTHES_LINE}\n{BODY_LINE}\n\n"
        "picture:\n  - place:")


def test_skeleton_writes_how_to_choose_on_the_view_of_picture_only():
    # picture の view にだけ、選び方を書く（ほかの段落の view には書かない）
    assert skeleton([("picture", ["place", "view"]), ("girl", ["view"])], view="(rule)") == (
        "picture:\n  - place:\n  - view: (rule)\n\ngirl:\n  - view:")


def test_view_rule_asks_one_from_each_camera_group_and_the_povs():
    # ボタンと同じ組: 🎥 の向き・高さ・大きさと、👀 の POV（third-person と人物ごと）から1つずつ
    groups = view_groups(["third-person POV", "girl POV", "guy POV"])
    assert view_rule(groups) == ("(one from each group: [from front | from side | from behind], "
                                 "[from above | eye level | from below], [close-up | portrait | medium shot | long shot], "
                                 "[third-person POV | girl POV | guy POV])")


def test_system_prompt_writes_the_view_rule_when_given_the_groups():
    groups = view_groups(["third-person POV", "girl POV"])
    assert f"  - view: {view_rule(groups)}\n" in system_prompt([("picture", PICTURE)], groups=groups)
    assert "  - view:\n" in system_prompt([("picture", PICTURE)])  # 組を渡さなければ、値の無いキーのまま


def test_system_prompt_is_instructions_caution_and_skeleton():
    # 指示文のあとに、何行かはもう正しく書けているかもしれない、と断ってから、ひな形
    sections = [("girl", SUBJECT)]
    assert CAUTION == "caution: It is possible that some parts (a few lines) have been filled in correctly."
    assert system_prompt(sections) == f"{INSTRUCTIONS}\n\n{CAUTION}\n\nFormat:\n{skeleton(sections)}"


def test_system_prompt_sends_actions_to_action_and_states_to_each_character():
    # 行動（していること・姿勢（girl is standing.）・視線（guy is looking at viewer.）・関わり）だけを action へ、
    # 状態（表情・見た目・服）は人物の段落へ、と指示する（視線を人物の段落へと書くと、looksに入ってactionに入らない）
    prompt = system_prompt([("action", []), ("girl", SUBJECT)])
    assert ("Put only actions in action (what the characters are doing, including their posture and gaze, "
            "and how they interact)") in prompt
    assert "Expressions, appearance and clothing belong to each character's section, never to action" in prompt


def test_system_prompt_puts_temporary_states_in_looks_and_permanent_features_elsewhere():
    # 人物の段落の中では、looksは一時的なもの（表情）だけ、face・clothes・bodyは普遍的なものだけ、と指示する
    # （looksにdark skinのような普遍的なものが入らないように。視線はactionへ）
    prompt = system_prompt([("girl", SUBJECT)])
    assert ("Within a character's section, looks is only for temporary states such as expression; "
            "face, clothes and body are only for permanent features.") in prompt


def test_user_prompt_lists_samples_and_asks_for_this_image():
    assert user_prompt(["girl:\n  - looks: sitting", "girl:\n  - looks: standing"]) == (
        "Example captions of other images in the same set:\n\n"
        "girl:\n  - looks: sitting\n\n---\n\ngirl:\n  - looks: standing\n\n---\n\nWrite the caption for this image.")


def test_user_prompt_sends_what_is_written_and_asks_to_fill_in_the_rest():
    # 書いてあるもの（written_skeleton）があれば頼む文の前に置き、書いてあるものは変えずに、空いている所を埋めてと頼む
    assert user_prompt(["girl:\n  - looks: sitting"], "girl:\n  - looks: smile\n  - clothes:") == (
        "Example captions of other images in the same set:\n\n"
        "girl:\n  - looks: sitting\n\n---\n\n"
        "Part of the caption for this image is already written. Keep what is written as it is, "
        "and fill in the empty parts by looking at the image:\n\n"
        "girl:\n  - looks: smile\n  - clothes:\n\n"
        "Write the caption for this image.")


def test_user_prompt_tells_who_is_in_the_image_right_before_the_request():
    # 人物が分かれば（その行に書いてあれば）、誰がいるかと、その人物を指す語を、頼む文の直前に伝える
    note = "The characters in this image: 1 girl. Use these words for them: girl, she, her."
    assert user_prompt(["girl:\n  - looks: sitting"], "girl:\n  - looks: smile", note) == (
        "Example captions of other images in the same set:\n\n"
        "girl:\n  - looks: sitting\n\n---\n\n"
        "Part of the caption for this image is already written. Keep what is written as it is, "
        "and fill in the empty parts by looking at the image:\n\n"
        "girl:\n  - looks: smile\n\n"
        f"{note}\n\n"
        "Write the caption for this image.")


def test_user_prompt_for_one_request_puts_the_frequent_words_after_the_samples():
    # museには1回で頼むので、よく使う語句（Qwenの2段目に渡すのと同じ一覧と断り）も、見本のあと・書いてあるものの前に置く
    words = [("girl", [("looks", ["smile", "standing"])]), ("action", [("", ["girl waves."])])]
    note = "The characters in this image: 1 girl. Use these words for them: girl, she, her."
    assert user_prompt(["girl:\n  - looks: sitting"], "girl:\n  - looks: smile", note, words) == (
        "Example captions of other images in the same set:\n\n"
        "girl:\n  - looks: sitting\n\n---\n\n"
        "Words often used in other captions of the same set:\n"
        "girl:\n  looks: smile, standing\n"
        "action: girl waves.\n\n"
        "Use these words when they fit the image. If they cannot express something in the image, "
        "do not be bound by them and describe it in your own words.\n\n"
        "Part of the caption for this image is already written. Keep what is written as it is, "
        "and fill in the empty parts by looking at the image:\n\n"
        "girl:\n  - looks: smile\n\n"
        f"{note}\n\n"
        "Write the caption for this image.")


def test_user_prompt_puts_the_rule_right_before_the_request():
    # 渡した1文（museでは、中身は画像からだけ書くという断り）は、誰がいるかのあと、頼む文の直前に置く
    note = "The characters in this image: 1 girl. Use these words for them: girl, she, her."
    assert user_prompt(["girl:\n  - looks: sitting"], "", note, (), "Write only what you can see.") == (
        "Example captions of other images in the same set:\n\n"
        "girl:\n  - looks: sitting\n\n---\n\n"
        f"{note}\n\n"
        "Write only what you can see.\n\n"
        "Write the caption for this image.")


def test_user_prompt_can_ask_to_rewrite_using_what_is_written_as_a_reference():
    # 🔄 では、書いてあるものを送るが「そのまま残して」とは頼まず、参考にして全部書き直すよう頼む（答えで置き換えるので）
    assert user_prompt(["girl:\n  - looks: sitting"], "girl:\n  - looks: smile", intro=REWRITE_INTRO) == (
        "Example captions of other images in the same set:\n\n"
        "girl:\n  - looks: sitting\n\n---\n\n"
        "Part of the caption for this image is already written. Use what is written as a reference, "
        "and rewrite the whole caption by looking at the image:\n\n"
        "girl:\n  - looks: smile\n\n"
        "Write the caption for this image.")


def test_frequent_words_counts_phrases_of_picture_action_girl_and_guy_by_key():
    # 段落ごと・キーごとに、カンマで区切った語句を多い順に（同じ数なら、頼む文に近い＝後ろのキャプションのものが先）。
    # キーの無い文（action）のキーは ''。girl A・girl B は girl にまとめ、characters（自動で作る行）と、
    # ほかの段落（dog など）は数えない
    captions = [
        "picture:\n  - place: beach, night\n  - characters: 2 girls (girl A, girl B)\n\n"
        "action:\n  - girl A waves, girl B sits.\n\n"
        "girl A:\n  - looks: smile\n\ngirl B:\n  - looks: smile, standing\n  - clothes: red dress\n\n"
        "dog:\n  - body: brown fur",
        "picture:\n  - place: beach\n  - characters: 1 girl + 1 guy\n\naction:\n  - girl A waves\n\n"
        "girl:\n  - looks: sitting\n\nguy:\n  - looks: standing",
    ]
    assert frequent_words(captions) == [("picture", [("place", ["beach", "night"])]),
                                        ("action", [("", ["girl A waves", "girl B sits."])]),
                                        ("girl", [("looks", ["smile", "sitting", "standing"]), ("clothes", ["red dress"])]),
                                        ("guy", [("looks", ["standing"])])]


def test_frequent_words_orders_keys_as_the_template_then_the_other_keys():
    # キーはひな形（確定タグのキー）の順。ひな形に無いキーはそのあとに、頼む文に近い方から数えた順
    captions = ["girl:\n  - hat: red cap\n  - body: long hair",
                "girl:\n  - clothes: dress\n  - looks: smile, sitting"]
    template = {"girl": ["looks", "face", "clothes", "body"]}
    assert frequent_words(captions, template) == [
        ("girl", [("looks", ["smile", "sitting"]), ("clothes", ["dress"]), ("body", ["long hair"]), ("hat", ["red cap"])])]
    assert frequent_words(captions) == [  # ひな形が無ければ、数えた順
        ("girl", [("clothes", ["dress"]), ("looks", ["smile", "sitting"]), ("hat", ["red cap"]), ("body", ["long hair"])])]


def test_frequent_words_takes_ten_per_key_and_leaves_out_keys_and_sections_without_words():
    caption = ("girl:\n  - looks: " + ", ".join(f"p{i}" for i in range(12)) + "\n  - face:\n  - body: "
               + ", ".join(f"b{i}" for i in range(12)))
    assert frequent_words([caption], {"girl": ["looks", "face", "clothes", "body"]}) == [
        ("girl", [("looks", [f"p{i}" for i in range(10)]), ("body", [f"b{i}" for i in range(10)])])]
    assert frequent_words([]) == []


def test_frequent_words_leaves_out_the_view_of_picture():
    # picture の view はボタンの組から選ばせる（ひな形に書く）ので、語句は数えない
    captions = ["picture:\n  - place: beach\n  - view: from side, third-person POV"]
    assert frequent_words(captions) == [("picture", [("place", ["beach"])])]


def test_words_prompt_gives_the_thinking_as_draft_notes_then_the_frequent_words_by_key_and_the_task():
    # 2段目には、1段目の思考に下書きだという見出しを付け（温度を上げて考えたので、推測・くり返し・違うキーの語句が混じる）、
    # ほかのキャプションでよく使う語句をキーごとに足し（キーの無い語句だけの段落は1行。表せなければ縛られずに書いてよい、と
    # 添える）、最後に、下書きを画像と照らして、見えるものだけを属するキーに1回だけ書くよう頼む
    words = [("picture", [("place", ["beach", "night"]), ("view", ["from side"])]),
             ("action", [("", ["girl waves", "guy sits."])]),
             ("girl", [("looks", ["smile"]), ("", ["girl is tall."])])]
    assert words_prompt("The girl is on a beach.", words) == (
        "Draft notes written while looking at this image (they may include guesses, repeated phrases and phrases "
        "under the wrong key):\n\n"
        "The girl is on a beach.\n\n---\n\n"
        "Words often used in other captions of the same set:\n"
        "picture:\n  place: beach, night\n  view: from side\n"
        "action: girl waves, guy sits.\n"
        "girl:\n  looks: smile\n  girl is tall.\n\n"
        "Use these words when they fit the image. If they cannot express something in the image, "
        "do not be bound by them and describe it in your own words.\n\n"
        "Write the caption from the draft notes. Check each phrase against the image, keep only what you can see, "
        "put it under the key it belongs to, and use it only once.")


def test_words_prompt_without_words_is_the_draft_notes_and_the_task():
    # 語句が無ければ、見出しを付けた思考と、頼む文だけ。思考が空なら（下書きが無いので）見出しも頼む文も付けず、語句だけ
    assert words_prompt("The girl is on a beach.", []) == (
        "Draft notes written while looking at this image (they may include guesses, repeated phrases and phrases "
        "under the wrong key):\n\n"
        "The girl is on a beach.\n\n---\n\n"
        "Write the caption from the draft notes. Check each phrase against the image, keep only what you can see, "
        "put it under the key it belongs to, and use it only once.")
    words_only = words_prompt("", [("girl", [("looks", ["smile"])])])
    assert words_only.startswith("Words often used") and "draft notes" not in words_only.lower()


def test_comfy_graph_thinks_first_then_writes_the_caption_without_thinking():
    # どちらの段も Qwen3.5 9B（moss_image）にテキストエンコーダーの LoRA を当て、同じ画像とシステムプロンプトを渡す。
    # 1段目は思考オンで、思考（2つ目の出力）を受け取る。2段目は思考オフで、生成テキスト（1つ目の出力）を受け取る
    first = comfy_graph("pictag/a.jpg", "ask", "system", thinking=True, seed=11)
    second = comfy_graph("pictag/a.jpg", "thought and words", "system", thinking=False, seed=22)
    for graph in (first, second):
        assert graph["clip"] == {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "qwen3.5_9b_int8_convrot.safetensors", "type": "moss_image", "device": "default"}}
        assert graph["lora"] == {"class_type": "LoadLoraTextEncoder", "inputs": {
            "clip": ["clip", 0], "loras.0.lora_name": "te/qwen35-9b-expanding_rank4_fp32.safetensors",
            "loras.0.strength": 1.0, "loras.0.enabled": True}}
        assert graph["img"] == {"class_type": "LoadImage", "inputs": {"image": "pictag/a.jpg"}}
        tg = graph["tg"]["inputs"]
        assert (tg["clip"], tg["image"], tg["system_prompt"]) == (["lora", 0], ["img", 0], "system")
        assert (tg["use_default_template"], tg["mtp"]) == (True, "auto")
    assert (first["tg"]["inputs"]["prompt"], second["tg"]["inputs"]["prompt"]) == ("ask", "thought and words")
    assert (first["tg"]["inputs"]["thinking"], first["tg"]["inputs"]["max_length"]) == (True, 1536)
    assert (second["tg"]["inputs"]["thinking"], second["tg"]["inputs"]["max_length"]) == (False, 700)
    assert first["show"] == {"class_type": "PreviewAny", "inputs": {"source": ["tg", 1]}}
    assert second["show"] == {"class_type": "PreviewAny", "inputs": {"source": ["tg", 0]}}


def test_comfy_graph_thinks_at_temperature_0_9_and_writes_at_0_6():
    # 考える間（1段目）は温度を0.9に上げ、答え（2段目）は0.6で書く。温度のほかの値は ComfyUI の既定（画面で
    # Sampling Mode を on にしたときと同じ）。DynamicCombo の中の値は「sampling_mode.値の名前」の平らなキーで渡す
    def sampling(graph):
        return {key: value for key, value in graph["tg"]["inputs"].items() if key.startswith("sampling_mode")}

    defaults = {"sampling_mode.top_k": 64, "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.05,
                "sampling_mode.repetition_penalty": 1.05, "sampling_mode.presence_penalty": 0.0}
    assert sampling(comfy_graph("pictag/a.jpg", "ask", "system", thinking=True, seed=11)) == {
        "sampling_mode": "on", "sampling_mode.temperature": 0.9, **defaults, "sampling_mode.seed": 11}
    assert sampling(comfy_graph("pictag/a.jpg", "thought", "system", thinking=False, seed=22)) == {
        "sampling_mode": "on", "sampling_mode.temperature": 0.6, **defaults, "sampling_mode.seed": 22}


def test_characters_note_names_the_characters_and_the_words_for_them():
    # 指す語は、名前（A, B を除く）と、女性（girl・woman）は she・her、男性（guy・man・boy）は he・his・him。else は行のキー
    words = reference_words([("girl A", "looks: smile"), ("girl B", "looks: smile"), ("guy", "looks: standing"),
                             ("alien", "body: green skin"), ("else", "dog: brown fur\ncat: black")])
    assert words == ["girl", "she", "her", "guy", "he", "his", "him", "alien", "dog", "cat"]
    assert characters_note("2 girls (girl A, girl B) + 1 guy", words[:7]) == (
        "The characters in this image: 2 girls (girl A, girl B) + 1 guy. "
        "Use these words for them: girl, she, her, guy, he, his, him.")
    assert characters_note("", []) == ""  # 人物が分からなければ伝えない


def test_written_skeleton_puts_what_is_written_into_the_skeleton():
    # 書いてある語句はそのキーに（同じキーの行はまとめる）、値の無いキーは空のまま。確定タグに無いキーと文は後ろに。
    # 何も書いていない段落は、キーだけ（キーの無い段落は名前だけ）
    sections = [("picture", PICTURE, "view: from side, guy POV"), ("action", [], "girl waves."),
                ("girl", SUBJECT, "pose: kneeling\nlooks: smile\nlooks: looking at viewer"), ("guy", SUBJECT, ""),
                ("else", [], "")]
    assert written_skeleton(sections) == (
        "picture:\n  - place:\n  - characters:\n  - vibes:\n  - view: from side, guy POV\n  - extra:\n\n"
        "action:\n  - girl waves.\n\n"
        "girl:\n  - looks: smile, looking at viewer\n  - clothes:\n  - body:\n  - pose: kneeling\n\n"
        "guy:\n  - looks:\n  - clothes:\n  - body:\n\n"
        "else:")


def test_written_skeleton_is_empty_when_nothing_is_written():
    # 語句の無い行（view: だけ）は、書いていないのと同じ
    assert written_skeleton([("picture", PICTURE, "view:\n "), ("action", [], ""), ("girl", SUBJECT, "")]) == ""


def test_qwen_picks_eight_examples_and_twenty_four_rows_for_words():
    # 見本は8行、よく使う語句を数える行は24行（合わせて32行を選ぶ。サンプル数の偏りを是正する）
    assert (EXAMPLE_COUNT, WORD_ROW_COUNT, SAMPLE_COUNT) == (8, 24, 32)


def test_is_sparse_when_action_has_two_lines_or_fewer_without_empty_lines():
    # 見本にしない行: actionの行が、空行を除いて2行以下（空も）。3行あれば見本にする
    assert is_sparse("") and is_sparse("girl sits.") and is_sparse("girl sits.\n\n \nguy stands.\n")
    assert not is_sparse("girl sits.\n\nguy stands.\ndog barks.")


def test_pick_samples_takes_the_nearest_ten_non_empty_captions_in_table_order():
    captions = [f"c{i}" if i % 3 else "" for i in range(20)]  # 空の行が混ざる
    assert pick_samples(captions, count=10) == ["c5", "c7", "c8", "c10", "c11", "c13", "c14", "c16", "c17", "c19"]
    assert pick_samples(["c1", "", "c2"], count=10) == ["c1", "c2"]  # 足りなければある分だけ（足りない分は公開の例）


def test_pick_random_samples_takes_ten_different_non_empty_captions():
    captions = [f"c{i}" if i % 3 else "" for i in range(30)]  # 空でないものは 20 個
    picked = pick_random_samples(captions, count=10)
    assert len(set(picked)) == 10 and set(picked) <= set(captions) - {""}
    assert sorted(pick_random_samples([f"c{i}" for i in range(9)] + [""], count=10)) == [f"c{i}" for i in range(9)]  # ある分だけ


def test_pick_tiered_samples_fills_from_the_first_tier_then_the_next():
    # 先の段からランダムに選び、足りない分は次の段から（同じ行は1回）。並びは後の段が先、最初の段が最後（頼む文の直前）
    same = [(i, f"a{i}") for i in range(3)]  # 最初の段（3 行）
    shared = [(0, "a0")] + [(i, f"s{i}") for i in range(3, 8)]  # 次の段（5 行。a0 は前の段で選び済み）
    rest = same + shared[1:] + [(i, f"r{i}") for i in range(8, 30)]
    picked = pick_tiered_samples([[same], [shared], [rest]], count=10)
    assert len(set(picked)) == 10
    assert sorted(picked[-3:]) == ["a0", "a1", "a2"]
    assert sorted(picked[2:7]) == ["s3", "s4", "s5", "s6", "s7"]
    assert all(p.startswith("r") for p in picked[:2])
    assert pick_tiered_samples([[[(0, "a")]], [[(1, "b"), (2, "")]]], count=10) == ["b", "a"]  # 足りなければある分だけ


def test_pick_tiered_samples_takes_the_same_number_from_each_group_of_a_tier():
    # 1つの段に組がいくつかあれば、どの組からも同じ数ずつ（どれかが尽きるか、残りの枠を組の数で割れなくなるまで）。余りは次の段へ
    words = [(f"w{i}", f"w{i}") for i in range(10)]
    many = [(f"m{i}", f"m{i}") for i in range(3)]
    picked = pick_tiered_samples([[words, many], [words], [many]], count=9)
    assert len(set(picked)) == 9
    assert sum(p.startswith("m") for p in picked[-6:]) == 3  # 組の段: 複数が尽きるまで 3 ずつ（頼む文の近く）
    assert all(p.startswith("w") for p in picked[:3])  # 残りの 3 は次の段（単語）から
    many = [(f"m{i}", f"m{i}") for i in range(10)]
    picked = pick_tiered_samples([[words, many], [words], [many]], count=7)
    assert sum(p.startswith("m") for p in picked) == 3  # 7 は 2 で割れないので 3 ずつ、余りの 1 は単語の段から


# ---- 答えの分け方と、空の欄への入れ方 ----

VIEW_GROUPS = view_groups(["third-person POV", "girl POV", "girl A POV"])


def test_tidy_view_keeps_the_first_phrase_of_each_group_and_drops_the_others():
    # ボタンと同じく、組ごとに1つ（答えの先の方）。どの組にも無い語句は捨てる。ほかの行はそのまま
    lines = ["  - place: beach",
             "  - view: from side, wide shot, from front, girl A POV, from above, eye level, third-person POV"]
    assert tidy_view(lines, VIEW_GROUPS) == ["  - place: beach", "view: from side, girl A POV, from above"]


def test_tidy_view_writes_the_phrases_as_the_buttons_do():
    # 大文字・小文字と、ハイフン・空白の違いは問わず、ボタンの語句の書き方にそろえる。close-up の後ろの対象は残す
    assert tidy_view(["view: From Front, eye-level, Close up face, third person pov"], VIEW_GROUPS) == [
        "view: from front, eye level, close-up face, third-person POV"]


def test_tidy_view_drops_the_view_without_phrases_of_the_groups():
    assert tidy_view(["place: beach", "view: wide shot, none"], VIEW_GROUPS) == ["place: beach"]


def test_parse_caption_splits_sections_and_lines():
    text = ("```\npicture:\n  - place: hilltop, dusk\n  - characters: 1 girl\n\naction:\n  - girl waves.\n\n"
            "girl A:\n  - looks: standing\n  clothes: red dress\n```")
    assert parse_caption(text) == [("picture", ["place: hilltop, dusk", "characters: 1 girl"]),
                                   ("action", ["girl waves."]),
                                   ("girl A", ["looks: standing", "clothes: red dress"])]


@pytest.mark.parametrize("name, sections, present, expected", [
    ("girl", ["picture", "girl", "guy"], [], "girl"),
    ("girl A", ["picture", "girl", "guy"], [], "girl"),  # A, B を除いた名前で1つに決まる
    # 1つの行の人は A, B を除いた名前でも書き出す（girl A だけ → girl）ので、girl は「その行で入力のある girl が1つならそれ」
    ("girl", ["picture", "girl A", "girl B"], ["girl B"], "girl B"),
    ("girl", ["picture", "girl A", "girl B"], [], "girl A"),  # 無ければ（2つあっても）表で先のもの
    ("girl", ["picture", "girl A", "girl B"], ["girl A", "girl B"], "girl A"),
    ("stick figure", ["picture", "girl"], [], None),
])
def test_match_section(name, sections, present, expected):
    assert match_section(name, sections, present) == expected


def test_fill_text_fills_keys_without_values_and_keeps_the_rest():
    lines = ["place: hilltop, dusk", "characters: 1 girl", "view: from front", "extra: lens flare"]
    # characters は自動で作るので入れない。値のある view は変えない。確定タグの並びの位置に入れる
    assert fill_text("view: from side", lines, PICTURE) == "place: hilltop, dusk\nview: from side\nextra: lens flare"


def test_fill_text_adds_sentences_only_when_there_are_none():
    assert fill_text("", ["girl waves.", "guy smiles."], []) == "girl waves.\nguy smiles."
    assert fill_text("girl sits.", ["girl waves."], []) == "girl sits."


def test_fill_text_treats_none_and_nan_as_no_tag():
    # Qwen がたまに返す「none」「nan」（ごくまれに「non presented」）は、タグが無いものとして入れない
    # （大文字・小文字、前後の括弧、文末の . は問わない。ほかの語句は入れる）
    assert fill_text("", ["looks: nan", "clothes: None, red dress", "body: NaN"], SUBJECT) == "clothes: red dress"
    assert fill_text("", ["looks: NONE", "clothes: NAN", "body: (none)"], SUBJECT) == ""
    assert fill_text("", ["none"], []) == ""
    assert fill_text("", ["(none)", "(None)."], []) == ""
    assert fill_text("", ["none.", "girl waves."], []) == "girl waves."
    assert fill_text("", ["looks: Non presented", "body: (non presented)."], SUBJECT) == ""


@pytest.mark.parametrize("line", [
    "extra: no extra elements", "extra: No other details.", "extra: no notable features", "extra: no elements",
    "view: no specific view", "vibes: no particular vibes", "place: no specific place",
    "extra: nothing", "extra: N/A", "extra: not applicable", "extra: unknown",
])
def test_fill_section_drops_answers_that_only_say_nothing(line):
    # 「無い」を言っているだけの答え（no + あいまいな語 + 物・そのキーの名前、nothing・n/a など）も、タグが無いものとして入れない
    assert fill_text("", [line], PICTURE) == ""


def test_fill_section_keeps_visible_absence():
    # 見て分かる「無い」（no shoes・no glasses・no clothes）は残す。捨てるのは「無い」の語句だけ
    assert fill_text("", ["clothes: no shoes, no clothes", "looks: no glasses"], SUBJECT) == (
        "looks: no glasses\nclothes: no shoes, no clothes")
    assert fill_text("", ["extra: no extra elements, speech bubble"], PICTURE) == "extra: speech bubble"


def test_fill_section_returns_what_it_put_in():
    text, added = fill_section("looks: sitting", ["looks: standing", "clothes: red dress", "girl waves."], SUBJECT)
    assert text == "looks: sitting\nclothes: red dress\ngirl waves."
    assert added == {"keys": {"clothes": "red dress"}, "sentences": ["girl waves."]}  # 値のあった looks は入れていない


def test_clear_drafts_removes_only_drafts_left_as_qwen_wrote_them():
    # 前に Qwen が入れて、そのあと直していないキーと文だけを消す（直したもの・自分で書いたものは残す）
    drafted = {"keys": {"looks": "standing", "clothes": "red dress"}, "sentences": ["girl waves."]}
    text = "looks: standing\nclothes: red dress, hat\nbody: long hair\ngirl waves."
    assert clear_drafts(text, drafted) == "clothes: red dress, hat\nbody: long hair"
    assert clear_drafts("girl waves.\nguy smiles.", drafted) == "girl waves.\nguy smiles."  # 文を足していたら残す
    assert clear_drafts("looks: standing", {}) == "looks: standing"


def test_fill_text_adds_keys_outside_the_template_at_the_end():
    assert fill_text("dog: brown fur", ["dog: white fur", "cat: black"], []) == "dog: brown fur\ncat: black"
    assert fill_text("looks: sitting", ["clothes: red dress", "pose: arms up"], SUBJECT) == (
        "looks: sitting\nclothes: red dress\npose: arms up")


def test_fill_section_overwrite_replaces_answered_keys_and_sentences():
    # 🔄: 答えにあるキーは値があっても置き換え、答えに文があれば前の文を置き換える。答えに無いキー（body）は残す
    text, added = fill_section("looks: sitting\nbody: long hair\ngirl sits.",
                               ["looks: standing", "clothes: red dress", "girl waves."], SUBJECT, overwrite=True)
    assert text == "looks: standing\nclothes: red dress\nbody: long hair\ngirl waves."
    assert added == {"keys": {"looks": "standing", "clothes": "red dress"}, "sentences": ["girl waves."]}


def test_fill_section_overwrite_keeps_what_the_answer_does_not_have():
    # 答えに文が無ければ前の文は残す。none・nan と自動のキー（characters）では消さない
    text, added = fill_section("looks: sitting\ngirl sits.", ["looks: none", "characters: 1 girl"], SUBJECT, overwrite=True)
    assert text == "looks: sitting\ngirl sits." and added == {"keys": {}, "sentences": []}


WORD_MARKS = [{"section": "action", "key": "", "phrase": "*spread arms*"}, None,
              {"section": "girl", "key": "looks", "phrase": "ponytail"}]
KEYS = {"picture": PICTURE, "action": [], "girl A": SUBJECT}


def test_keep_word_marks_adds_back_the_words_the_overwrite_dropped():
    # 🔄 で外れた単語のマーク（①など）は、押す前の入力で当たっていた語句を足し直す
    # （キーのある語句はそのキーの値の末尾に、キーなしの語句は文の行として末尾に。当たらなかった語句（smile）は足さない）
    before = {"picture": "", "action": "girl spread arms", "girl A": "looks: ponytail, smile"}
    after = {"picture": "place: beach", "action": "girl waves.", "girl A": "looks: long hair\nclothes: red dress"}
    assert keep_word_marks(before, after, WORD_MARKS, KEYS) == {
        "picture": "place: beach", "action": "girl waves.\ngirl spread arms",
        "girl A": "looks: long hair, ponytail\nclothes: red dress"}


def test_keep_word_marks_adds_nothing_when_the_answer_keeps_the_mark():
    # 答えにも同じマークに当たる語句があれば、外れないので足さない（重ならない）
    before = {"picture": "", "action": "girl spread arms", "girl A": "looks: ponytail"}
    after = {"picture": "", "action": "girl spread arms wide.", "girl A": "looks: ponytail, smile"}
    assert keep_word_marks(before, after, WORD_MARKS, KEYS) == after


def test_overlaps_when_either_phrase_contains_the_other_by_words():
    # どちらかがもう片方を、語の単位で含めば重なり（大文字・小文字は問わない）。語の途中で合うだけ（paneとpanel）や、
    # 語が同じでも並びが続いていないもの（floor lampとtiled floor）は重ならない
    assert overlaps("tiled floor", "White tiled floor") and overlaps("white socks", "socks")
    assert overlaps("girl is standing by the window.", "Window")
    assert not overlaps("panel", "pane") and not overlaps("floor lamp", "tiled floor")


def test_drop_overlaps_leaves_out_extra_phrases_found_elsewhere_in_the_caption():
    # 答えのpictureのextraから、キャプションのほかの所（答えのほかの行と、その行の入力。pictureのほかのキー・action・
    # 人物の段落）と重なる語句を外す。placeかextraかは決めず、重なったらextraから外す。今のextraとは比べない
    blocks = [("picture", ["place: modern room, Tiled floor", "extra: tiled floor, large glass pane, socks, window"]),
              ("action", ["girl is standing by the window."]),
              ("girl", ["looks: standing", "extra: hairclip"])]  # pictureでない段落のextraは外さない
    texts = {"picture": "extra: large glass pane", "girl": "clothes: white socks"}
    assert drop_overlaps(blocks, texts) == [
        ("picture", ["place: modern room, Tiled floor", "extra: large glass pane"]),
        ("action", ["girl is standing by the window."]),
        ("girl", ["looks: standing", "extra: hairclip"])]
    # 語句が残らなければ、extraの行ごと外す
    assert drop_overlaps([("picture", ["extra: tiled floor"])], {"picture": "place: tiled floor"}) == [("picture", [])]


def test_tidy_sentences_splits_ends_and_orders_the_sentences_of_action():
    # actionの文は1文ずつに分け（. ! ?と空白の後ろ）、. ! ?で終わらない文に「.」を足し（行末のカンマと「, .」も「.」に）、
    # 昇順（大文字・小文字は問わない）に並べる。キーのある行は、そのまま前に置く（手で書いた文を確定するときと同じ）
    assert tidy_sentences(["guy waves", "Girl sits! boy runs,", "pose: standing", "dog barks, ."]) == [
        "pose: standing", "boy runs.", "dog barks.", "Girl sits!", "guy waves."]


def test_tidy_sentences_drops_the_leading_spaces_and_bullets_before_ordering():
    # actionの各行（キーのある行も）は、行頭の空白とmdの箇条書きの「- 」を外してから並べる（行を読むときと同じく、「-」の後ろに
    # 空白が無くても外す。1行に続けた文の頭の「- 」も）
    assert tidy_sentences(["  - guy waves.", "- Girl sits!", "  - pose: standing", "boy runs. - dog barks", "-cat naps"]) == [
        "pose: standing", "boy runs.", "cat naps.", "dog barks.", "Girl sits!", "guy waves."]


# ---- API（偽の ComfyUI で） ----

ANSWER = ("picture:\n  - place: hilltop\n  - characters: 1 girl\n  - view: from side\n\naction:\n  - girl waves.\n\n"
          "girl A:\n  - looks: standing\n  - clothes: red dress\n\nstick figure:\n  - looks: none")


@pytest.fixture
def comfy():
    fake = FakeComfy(ANSWER)
    yield fake
    fake.close()


ASK = f"r{SAMPLE_COUNT:02}.png"  # 頼む行（上に見本の数だけ、キャプションのある行がある）
SPARE = f"r{SAMPLE_COUNT + 1:02}.png"  # 空の行（見本を足すときに書く）
# 見本にする行のaction（3行。2行以下の行は見本にしない。主語が無いので、動詞の形の数には入らない）
SAMPLE_ACTION = "arms up.\nhead tilted.\nlegs crossed."


def write_sample(api, name, looks):
    """見本にできる行を書く: girlのlooksと、actionの3行（SAMPLE_ACTION）"""
    row = api.row_index(name)
    api.write(row, f"looks: {looks}")
    api.write(row, SAMPLE_ACTION, section="action")


@pytest.fixture
def qwen_api(api, comfy, tmp_path, monkeypatch):
    """qwen 版で開いたプロジェクト proj: r00〜r17 の 18 枚（見本の数 + 2）。r00〜r15 が見本（girlのlooks: pose0〜15と、
    actionの3行）"""
    monkeypatch.setitem(pictag.app.config, "QWEN_URL", comfy.url)
    api.load(make_images(tmp_path / "imgs" / "proj", {f"r{i:02}.png": (100, 100) for i in range(SAMPLE_COUNT + 2)}))
    for i in range(SAMPLE_COUNT):
        write_sample(api, f"r{i:02}.png", f"pose{i}")
    return api


def stage(comfy, fill=0, step=1):
    """fill 回目に押したときの、step 段目の TextGenerate の入力（1回押すと、1段目・2段目の順に2回頼む）"""
    return comfy.prompts[2 * fill + step - 1]["prompt"]["tg"]["inputs"]


def sample_captions(comfy, fill=0):
    """fill 回目に押したとき、1段目に送った見本（並びのまま）。最後の --- の後ろ（その行に書いてあるものと頼む文）は見ない"""
    prompt = stage(comfy, fill)["prompt"]
    head = "Example captions of other images in the same set:\n\n"
    return prompt.rsplit("\n\n---\n\n", 1)[0].removeprefix(head).split("\n\n---\n\n")


def sample_numbers(comfy, fill=0):
    """送った見本の looks: poseN の N（並びのまま。公開の例には無い）"""
    return [int(i) for caption in sample_captions(comfy, fill) for i in re.findall(r"looks: pose(\d+)", caption)]


def word_numbers(comfy, fill=0):
    """2段目に送った girl の looks の語句 poseN の N（多い順。同じ数なら頼む文に近い行のものが先）"""
    line = re.search(r"^girl:\n  looks: (.*)$", stage(comfy, fill, 2)["prompt"], re.M)
    return [int(i) for i in re.findall(r"pose(\d+)", line.group(1))] if line else []


def test_qwen_fill_sends_format_samples_and_image_then_fills_empty_keys(qwen_api, comfy, tool):
    table = qwen_api.table()
    assert table["qwen"] is True and table["drafter"] == "qwen"
    row = qwen_api.row_index(ASK)
    qwen_api.write(row, "looks: sitting")
    res = qwen_api.qwen_fill(row)
    assert res["success"], res
    assert res["public"] == 0  # 上に32行あれば、公開の例は使わない
    texts = res["row"]["texts"]
    assert texts["picture"] == "place: hilltop\nview: from side"  # characters は自動なので入れない
    assert texts["action"] == "girl waves."
    assert texts["girl"] == "looks: sitting\nclothes: red dress"  # girl A → girl。値のあった looks は変えない
    assert res["filled"] == ["picture", "action", "girl"]
    assert res["row"]["edited_at"]  # Qwen の下書きも、その行の書き換えとして数える（📍）
    assert res["row"]["qwen_hint"] == ANSWER  # 表に無い段落（stick figure）も、答えにはそのまま残る

    first, second = stage(comfy), stage(comfy, step=2)
    assert f"girl:\n{LOOKS_LINE}\n{FACE_LINE}\n{CLOTHES_LINE}\n{BODY_LINE}" in first["system_prompt"]  # face は girl だけ
    assert f"guy:\n{LOOKS_LINE}\n{CLOTHES_LINE}\n{BODY_LINE}" in first["system_prompt"]
    assert second["system_prompt"] == first["system_prompt"]  # 2段目にも同じシステムプロンプト
    assert sample_numbers(comfy) == [24, 25, 26, 27, 28, 29, 30, 31]  # 選んだ上の32行のうち、近い8行が見本（表の並びのまま）
    assert word_numbers(comfy) == [23, 22, 21, 20, 19, 18, 17, 16, 15, 14]  # 残りの24行の語句を多い順に10個（同じ数なら近い順）
    assert second["prompt"].startswith("Draft notes written while looking at this image")  # 1段目の思考は下書きとして渡す
    assert f"):\n\n{comfy.thinking}\n\n---\n\nWords often used" in second["prompt"]  # 見出しのあとに思考、そのあとに語句
    assert second["prompt"].endswith("and use it only once.")  # 最後に、下書きを画像と照らして書くよう頼む
    assert "Words often used" not in first["prompt"] and "Example captions" not in second["prompt"]  # 見本は1段目、語句は2段目だけ
    assert CONTENT_RULE not in first["prompt"] + second["prompt"]  # 中身は画像からだけ書くという1文は、muse版だけ
    assert second["max_length"] > 507  # キャプションの上限より長く書ける
    stem = ASK.removesuffix(".png")
    assert len(comfy.uploads) == 1  # 画像は1回だけ送る（2段目も同じ画像）
    assert f'filename="proj_{stem}.jpg"'.encode() in comfy.uploads[0] and b"\xff\xd8\xff" in comfy.uploads[0]  # JPEG で送る
    assert (tool.data_work_target / "qwen" / f"{stem}.txt").read_text(encoding="utf-8") == ANSWER


def test_qwen_fill_lists_the_words_of_each_key_in_the_template_order(qwen_api, comfy):
    # 2段目の語句は、段落ごと・キーごとに多い順で 10 個まで。キーは書いた順ではなく、ひな形（確定タグのキー）の順
    for i in range(SAMPLE_COUNT):
        qwen_api.write(qwen_api.row_index(f"r{i:02}.png"), f"body: hair{i}\nlooks: pose{i}")
    assert qwen_api.qwen_fill(qwen_api.row_index(ASK))["success"]
    poses = ", ".join(f"pose{i}" for i in range(23, 13, -1))  # 残りの24行のうち、近い10行
    hairs = ", ".join(f"hair{i}" for i in range(23, 13, -1))
    assert f"girl:\n  looks: {poses}\n  body: {hairs}\n" in stage(comfy, step=2)["prompt"]


def test_qwen_fill_draws_a_new_seed_for_every_request(qwen_api, comfy):
    # シードは段ごと・押すたびに引き直す（同じ入力でも毎回違う下書きになる）。TextGenerate のシードは 0〜2**64-1
    for name in (ASK, SPARE):
        assert qwen_api.qwen_fill(qwen_api.row_index(name))["success"]
    seeds = [stage(comfy, fill, step)["sampling_mode.seed"] for fill in (0, 1) for step in (1, 2)]
    assert all(isinstance(seed, int) and 0 <= seed < 2 ** 64 for seed in seeds)
    assert len(set(seeds)) == 4


ANSWER_VIEW = ("picture:\n  - place: hilltop\n  - view: from side, from front, wide shot, third-person POV\n\n"
               "action:\n  - girl waves.")


def test_qwen_fill_asks_one_view_from_each_group_and_keeps_one_of_each(qwen_api, comfy):
    # picture の view は、ボタンと同じ組（POV はプロジェクトの人物の段落）から1つずつ選ばせ（どちらの段にも）、
    # 答えも組ごとに1つにして、どの組にも無い語句は捨てる（hint_by_qwen は答えのまま）
    comfy.answer = ANSWER_VIEW
    res = qwen_api.qwen_fill(qwen_api.row_index(ASK))
    assert res["success"], res
    assert res["row"]["texts"]["picture"] == "place: hilltop\nview: from side, third-person POV"
    assert res["row"]["qwen_hint"] == ANSWER_VIEW
    rule = view_rule(view_groups(["third-person POV", "girl POV", "guy POV"]))
    assert all(f"  - view: {rule}\n" in stage(comfy, step=step)["system_prompt"] for step in (1, 2))


ANSWER_EXTRA = ("picture:\n  - place: modern room, tiled floor\n  - extra: Tiled floor, large glass pane, socks\n\n"
                "girl:\n  - looks: standing\n  - clothes: white socks")


def test_qwen_fill_leaves_out_extra_phrases_found_elsewhere_in_the_caption(qwen_api, comfy):
    # 答えのpictureのextraには、place・人物の段落など、キャプションのほかの所と重なる語句を入れない（hint_by_qwenは答えのまま）
    comfy.answer = ANSWER_EXTRA
    res = qwen_api.qwen_fill(qwen_api.row_index(ASK))
    assert res["success"], res
    assert res["row"]["texts"]["picture"] == "place: modern room, tiled floor\nextra: large glass pane"
    assert res["row"]["texts"]["girl"] == "looks: standing\nclothes: white socks"
    assert res["row"]["qwen_hint"] == ANSWER_EXTRA


ANSWER_ACTION = "action:\n  - guy sits\n  - girl waves. girl smiles,"


def test_qwen_fill_ends_and_orders_the_sentences_of_action(qwen_api, comfy):
    # 答えのactionの文は、1文ずつに分けて「.」で終え、昇順に並べて入れる（hint_by_qwenは答えのまま）
    comfy.answer = ANSWER_ACTION
    res = qwen_api.qwen_fill(qwen_api.row_index(ASK))
    assert res["success"], res
    assert res["row"]["texts"]["action"] == "girl smiles.\ngirl waves.\nguy sits."
    assert res["row"]["qwen_hint"] == ANSWER_ACTION


ANSWER2 = ("picture:\n  - place: beach\n\naction:\n  - girl runs.\n\n"
           "girl:\n  - looks: sitting\n  - clothes: blue coat")


def test_pressing_again_replaces_only_the_previous_draft(qwen_api, comfy):
    # 押し直したら、前に Qwen が入れてそのあと直していない欄だけを、新しい答えで置き換える（開き直しても覚えている）
    row = qwen_api.row_index(ASK)
    qwen_api.qwen_fill(row)  # picture: place・view、action、girl: looks・clothes
    qwen_api.save()
    qwen_api.open_project("proj")
    qwen_api.write(row, "looks: standing\nclothes: red dress, hat")  # clothes だけ直す
    comfy.answer = ANSWER2
    res = qwen_api.qwen_fill(row)
    assert res["success"], res
    texts = res["row"]["texts"]
    assert texts["girl"] == "looks: sitting\nclothes: red dress, hat"  # 直していない looks は置き換え、直した clothes は残す
    assert texts["action"] == "girl runs."
    assert texts["picture"] == "place: beach"  # 新しい答えに無い view は、前の下書きごと消える


def test_qwen_fill_sends_what_is_written_but_not_the_previous_draft(qwen_api, comfy):
    # 何も書いていなければ今までの文面。書いてあれば、それを入れたひな形も送る（前に Qwen が入れて直していないものは送らない）
    row = qwen_api.row_index(ASK)
    qwen_api.qwen_fill(row)
    first = stage(comfy)["prompt"]
    assert "already written" not in first and "The characters in this image" not in first
    qwen_api.write(row, "looks: standing\nclothes: red dress, hat")  # Qwen の looks はそのまま、clothes だけ直す
    qwen_api.write(row, "view: guy POV", section="picture")  # Qwen の place・view を消して書く
    qwen_api.qwen_fill(row)
    # 自分で書いた人物（girl）が分かるので、characters を入れ、空の人物の段落（guy）は送らず、誰がいるかを頼む文の直前に伝える
    assert ("already written. Keep what is written as it is, and fill in the empty parts by looking at the image:\n\n"
            "picture:\n  - place:\n  - characters: 1 girl\n  - vibes:\n  - view: guy POV\n  - extra:\n\n"
            "action:\n\n"  # 直していない Qwen の文も送らない
            "girl:\n  - looks:\n  - face:\n  - clothes: red dress, hat\n  - body:\n\n"
            "The characters in this image: 1 girl. Use these words for them: girl, she, her.\n\n"
            "Write the caption for this image.") in stage(comfy, 1)["prompt"]
    assert "already written" not in stage(comfy, 1, 2)["prompt"]  # 書いてあるものは1段目だけ


@pytest.mark.parametrize("mode", pictag.QWEN_MODES)
def test_every_qwen_button_sends_what_is_written(qwen_api, comfy, mode):
    # 🤖・🔖・🔄・🎲 のどれでも送る（🔄 は頼み方が違う。次のテスト）
    row = qwen_api.row_index(ASK)
    qwen_api.write(row, "view: from side, guy POV", section="picture")
    assert qwen_api.qwen_fill(row, mode=mode)["success"]
    assert "  - view: from side, guy POV\n" in stage(comfy)["prompt"]


@pytest.mark.parametrize("mode", [mode for mode in pictag.QWEN_MODES if mode != "overwrite"])
def test_qwen_buttons_but_overwrite_ask_to_keep_what_is_written(qwen_api, comfy, mode):
    # 🤖・🔖・🎲 は、書いてあるものはそのまま残して、空いている所を埋めるよう頼む
    row = qwen_api.row_index(ASK)
    qwen_api.write(row, "view: from side, guy POV", section="picture")
    assert qwen_api.qwen_fill(row, mode=mode)["success"]
    prompt = stage(comfy)["prompt"]
    assert "Keep what is written as it is" in prompt and "rewrite the whole caption" not in prompt


def test_overwrite_sends_what_is_written_as_a_reference(qwen_api, comfy):
    # 🔄 も書いてあるものと誰がいるかの1文を送るが、「そのまま残して」とは頼まず、参考にして全部書き直すよう頼む
    # （答えで置き換えるので）。書いてある文も、答えに文があれば置き換わる。答えの文を直して押し直しても同じ頼み方
    row = qwen_api.row_index(ASK)
    qwen_api.write(row, "view: from side, guy POV", section="picture")
    qwen_api.write(row, "looks: sitting")  # 人物の段落に書いてあるので、誰がいるかの1文を付ける
    qwen_api.write(row, "girl reads a book.\ngirl is smiling.", section="action")
    res = qwen_api.qwen_fill(row, mode="overwrite")
    assert res["success"], res
    prompt = stage(comfy)["prompt"]
    assert "Keep what is written as it is" not in prompt
    assert ("already written. Use what is written as a reference, and rewrite the whole caption by looking at the image:"
            "\n\npicture:\n") in prompt
    assert "  - view: from side, guy POV\n" in prompt
    assert "action:\n  - girl reads a book.\n  - girl is smiling.\n\n" in prompt
    assert prompt.endswith("\n\nThe characters in this image: 1 girl. Use these words for them: girl, she, her.\n\n"
                           "Write the caption for this image.")
    assert res["row"]["texts"]["action"] == "girl waves."  # 答えの文で置き換わる
    qwen_api.write(row, "girl waves happily.", section="action")  # 答えの文を直してから、もう一度押す
    assert qwen_api.qwen_fill(row, mode="overwrite")["success"]
    again = stage(comfy, 1)["prompt"]
    assert "Keep what is written as it is" not in again and "rewrite the whole caption" in again
    assert "action:\n  - girl waves happily.\n\n" in again


def test_qwen_sentence_example_follows_the_majority_verb_form(qwen_api, comfy):
    # ひな形の文の例は、action の文で多い方の動詞の形（文が無い・同じ数なら girl is running.）
    qwen_api.qwen_fill(qwen_api.row_index(ASK))  # 文はまだ無い。答えで action に「girl waves.」（does の形）が入る
    assert "action:\n  - (e.g. girl is running.)" in stage(comfy)["system_prompt"]
    qwen_api.qwen_fill(qwen_api.row_index(SPARE))
    assert "action:\n  - (e.g. girl runs.)" in stage(comfy, 1)["system_prompt"]


def test_overwrite_replaces_filled_fields_and_keeps_word_mark_words(qwen_api):
    # 🔄: 答えにあるキーと文は、入力があっても置き換える（答えに無い body は残す。ボタンで選んだ view も答えで置き換わる）。
    # 上書きで外れる単語のマーク（①）の語句は足し直す
    row = qwen_api.row_index(ASK)
    qwen_api.write(row, "view: from behind", section="picture")
    qwen_api.write(row, "girl spread arms", section="action")
    qwen_api.write(row, "looks: sitting\nbody: long hair")
    qwen_api.post("/set_auto_mark", {"index": 0, "mark": {"section": "action", "key": "", "phrase": "*spread arms*"}})
    res = qwen_api.qwen_fill(row, mode="overwrite")
    assert res["success"], res
    texts = res["row"]["texts"]
    assert texts["picture"] == "place: hilltop\nview: from side"
    assert texts["action"] == "girl waves.\ngirl spread arms"
    assert texts["girl"] == "looks: standing\nclothes: red dress\nbody: long hair"
    assert res["filled"] == ["picture", "action", "girl"]


def test_qwen_answer_stays_for_hint_by_qwen_after_reopening(qwen_api):
    qwen_api.qwen_fill(qwen_api.row_index(ASK))
    qwen_api.save()
    qwen_api.open_project("proj")
    asked = next(r for r in qwen_api.rows() if r["サムネイル"] == ASK)
    assert asked["qwen_hint"] == ANSWER


def test_qwen_fill_fills_up_with_public_samples_when_short(qwen_api, comfy):
    # 見本（8個）に足りなければ、足りない分を公開の例（映画の場面）から。公開の例は頼む文から遠い前の方。
    # 語句は、見本にしなかった残りの行からだけ（公開の例からは取らない。残りが無ければ、2段目は見出しを付けた思考と頼む文だけ）
    res = qwen_api.qwen_fill(qwen_api.row_index("r02.png"))  # 上は2行
    assert res["success"] and res["public"] == 6, res
    samples = sample_captions(comfy)
    assert len(samples) == 8 and "third-person POV" in samples[0]
    assert sample_numbers(comfy) == [0, 1]
    assert stage(comfy, step=2)["prompt"] == words_prompt(comfy.thinking, [])  # 語句の一覧は付けない
    res = qwen_api.qwen_fill(qwen_api.row_index("r10.png"))  # 上は10行
    assert res["success"] and res["public"] == 0, res
    assert (sample_numbers(comfy, 1), word_numbers(comfy, 1)) == ([2, 3, 4, 5, 6, 7, 8, 9], [1, 0])


def test_qwen_fill_works_without_any_samples(api, comfy, tmp_path, monkeypatch):
    # キャプションのある行が1つも無くても、公開の例（8個）を見本にして押せる（4つのボタンのどれでも）
    monkeypatch.setitem(pictag.app.config, "QWEN_URL", comfy.url)
    api.load(make_images(tmp_path / "imgs" / "proj", {"a.png": (100, 100)}))
    for fill, mode in enumerate(pictag.QWEN_MODES):
        res = api.qwen_fill(api.row_index("a.png"), mode=mode)
        assert res["success"] and res["public"] == 8, res
        assert len(sample_captions(comfy, fill)) == 8
        assert stage(comfy, fill, 2)["prompt"] == words_prompt(comfy.thinking, [])  # 語句の一覧は付けない


def test_public_samples_follow_the_majority_verb_form(api, comfy, tmp_path, monkeypatch):
    # 公開の例の action の文（s を省いた現在形）は、プロジェクトで多い方の形に直して渡す（決まらなければ書いてあるまま）
    monkeypatch.setitem(pictag.app.config, "QWEN_URL", comfy.url)
    monkeypatch.setattr(pictag, "SCENES", {"titanic.png": SCENES["titanic.png"]})  # 見る場面だけにする
    api.load(make_images(tmp_path / "imgs" / "proj", {"a.png": (100, 100)}))
    row = api.row_index("a.png")
    api.qwen_fill(row)  # action の文がまだ無い
    assert "girl spread arms, guy hold girl's waist from behind" in stage(comfy)["prompt"]
    api.write(row, "girl is sitting.\nguy is standing.", section="action")
    api.qwen_fill(row)
    assert "girl is spreading arms, guy is holding girl's waist from behind" in stage(comfy, 1)["prompt"]
    api.write(row, "girl sits.", section="action")
    api.qwen_fill(row)
    assert "girl spreads arms, guy holds girl's waist from behind" in stage(comfy, 2)["prompt"]


def test_qwen_fill_takes_the_nearest_rows_with_enough_action(qwen_api, comfy):
    # 🤖: 上にある行から近い順に選ぶとき、actionの行（空行を除く）が2行以下の行は飛ばす（情報が少ないので見本にしない）
    for i in (29, 30):
        qwen_api.write(qwen_api.row_index(f"r{i:02}.png"), "arms up.\nhead tilted.", section="action")
    res = qwen_api.qwen_fill(qwen_api.row_index(ASK))
    assert res["success"], res
    assert sample_numbers(comfy) == [22, 23, 24, 25, 26, 27, 28, 31]


@pytest.mark.parametrize("mode", pictag.QWEN_MODES)
def test_qwen_fill_never_takes_rows_with_two_action_lines_or_fewer(qwen_api, comfy, mode):
    # 4つのボタンのどれでも、actionが2行以下の行（空も）は、見本にも語句を数える行にもしない
    sparse = {3, 9, 15}
    for i in sparse:
        qwen_api.write(qwen_api.row_index(f"r{i:02}.png"), "arms up." if i == 3 else "", section="action")
    res = qwen_api.qwen_fill(qwen_api.row_index(ASK), mode=mode)
    assert res["success"], res
    used = sample_numbers(comfy) + word_numbers(comfy)  # 残りの29行のうち、見本8行と語句10行
    assert len(set(used)) == 18 and not sparse & set(used)


def test_qwen_fill_random_takes_samples_from_the_whole_project(qwen_api, comfy, monkeypatch):
    # 🎲: その行と削除済みを除く、キャプションのある行からランダムに32個（下の行も）。そのうち8個が見本、残りから語句
    row = qwen_api.row_index("r05.png")
    res = qwen_api.qwen_fill(row, mode="random")  # ほかの行はr00〜r04・r06〜r31の31行だけ
    assert res["success"] and res["public"] == 0, res
    used = sample_numbers(comfy) + word_numbers(comfy)  # 見本8個と、残り23行のうち10行の語句
    assert len(set(used)) == 18 and set(used) <= {*range(5), *range(6, 32)}
    write_sample(qwen_api, SPARE, f"pose{SAMPLE_COUNT + 1}")
    monkeypatch.setattr(random, "sample", lambda population, k: list(population)[:k])  # 選ぶ順を表の並びにする
    res = qwen_api.qwen_fill(row, mode="random")
    assert res["success"] and res["public"] == 0, res
    # ほかに32行なので全部選び、最後の8行が見本。その行（5）は入らない
    assert sample_numbers(comfy, 1) == [25, 26, 27, 28, 29, 30, 31, 33]


def test_qwen_fill_mark_takes_rows_with_the_same_marks_first(qwen_api, comfy):
    # 🔖: 複数のマーク（★●▲■…）を共有する行 → 排他のマーク（A〜H）が同じ行 → ほかの行からランダム、の順に32個
    # （複数のマークを共有する行が頼む文の直前）。マークは番号（0 = A・★、1 = B）
    write_sample(qwen_api, SPARE, f"pose{SAMPLE_COUNT + 1}")  # その行のほかに33行
    index = {i: qwen_api.row_index(f"r{i:02}.png") for i in range(SAMPLE_COUNT)}
    ask = qwen_api.row_index(ASK)
    qwen_api.post("/set_mark", {"rows": [index[1], index[2], ask], "mark": 0})
    qwen_api.post("/set_mark", {"rows": [index[4]], "mark": 1})
    qwen_api.post("/set_marks", {"rows": [index[3], ask], "mark": 0, "on": True})
    res = qwen_api.qwen_fill(ask, mode="mark")
    assert res["success"], res
    used = sample_numbers(comfy)
    assert used[-1] == 3 and sorted(used[-3:-1]) == [1, 2]  # 見本の8個: ★の行が最後、その前にAの行
    assert len({*used, *word_numbers(comfy)}) == 18  # 見本8行と、残りの24行のうち10行の語句


@pytest.mark.parametrize("mode", ["mark", "overwrite"])  # 🔄 も 🔖 と同じ見本
def test_qwen_fill_mark_orders_word_and_many_marks_before_the_one_mark(qwen_api, comfy, mode):
    # 🔖: 単語のマーク（①〜⑯。設定した語句が入力にある）と複数のマーク（★●▲■…）の両方を共有する行 → 単語だけ・複数だけを
    # 共有する行を同じ数ずつ → 単語の残り → 複数の残り → 排他のマーク（A〜H）が同じ行 → ほかの行（先の段ほど頼む文の近く）
    index = {i: qwen_api.row_index(f"r{i:02}.png") for i in range(SAMPLE_COUNT)}
    ask = qwen_api.row_index(ASK)
    qwen_api.write(ask, "looks: pose1x")
    # ①は pose1・pose10〜19 の行と頼む行に付く
    qwen_api.post("/set_auto_mark", {"index": 0, "mark": {"section": "girl", "key": "looks", "phrase": "pose1*"}})
    qwen_api.post("/set_marks", {"rows": [*(index[i] for i in (2, 3, 4, 10, 11)), ask], "mark": 0, "on": True})  # ★
    qwen_api.post("/set_mark", {"rows": [index[5], index[6], ask], "mark": 0})  # A
    res = qwen_api.qwen_fill(ask, mode=mode)
    assert res["success"], res
    # ほかの行は32行なので全部選ぶ。遠い順に並べ直すと段が分かる（見本は近い8行。語句は残りの近い順に10行分まで。
    # いちばん遠い14行は入らない）
    used = word_numbers(comfy)[::-1] + sample_numbers(comfy)
    words_only = {1, *range(12, 20)}
    assert len(set(used)) == 18 and set(used) <= set(range(32))
    assert set(used[-2:]) == {10, 11}  # 単語と複数の両方（見本）
    assert {2, 3, 4} <= set(used[-8:-2]) and len(set(used[-8:-2]) & words_only) == 3  # 複数だけ3行と、単語だけ3行（見本）
    assert set(used[-14:-8]) <= words_only  # 単語の残り6行（複数の残りは無い）
    assert set(used[-16:-14]) == {5, 6}  # 排他
    assert set(used[:2]) <= {0, 7, 8, 9, *range(20, 32)}  # ほかの行


def test_qwen_fill_rejects_an_unknown_mode(qwen_api, comfy):
    assert qwen_api.qwen_fill(qwen_api.row_index(ASK), mode="zzz")["success"] is False
    assert comfy.prompts == []


def test_qwen_fill_reports_when_comfyui_is_not_reachable(qwen_api, monkeypatch):
    monkeypatch.setitem(pictag.app.config, "QWEN_URL", "http://127.0.0.1:9")  # 誰も待っていないポート
    res = qwen_api.qwen_fill(qwen_api.row_index(ASK))
    assert res["success"] is False and "ComfyUI" in res["message"]


def test_qwen_fill_reports_a_failed_run(qwen_api, comfy):
    comfy.status = "error"
    res = qwen_api.qwen_fill(qwen_api.row_index(ASK))
    assert res["success"] is False and "out of memory" in res["message"]


def test_without_the_qwen_option_there_is_no_qwen(api, tmp_path):
    api.load(make_images(tmp_path / "imgs" / "proj", {"a.png": (100, 100)}))
    assert api.table()["qwen"] is False
    assert api.qwen_fill(0)["success"] is False


# ---- API（選んだ行のキャプションを消す。⏹の右の🧹） ----

def test_clear_rows_empties_every_section_and_keeps_the_marks_and_the_edited_time(qwen_api):
    # 選んだ行の入力（キャプション）を、全部の段落で消す。マーク（排他・複数）と、書き換えた時刻（📍）は変えない。
    # 選んでいない行はそのまま
    index = {r["サムネイル"]: r["index"] for r in qwen_api.rows()}
    picked = [index["r03.png"], index["r05.png"]]
    qwen_api.write(picked[0], "view: from side", section="picture")
    qwen_api.post("/set_mark", {"rows": picked, "mark": 1})
    qwen_api.post("/set_marks", {"rows": [picked[1]], "mark": 2, "on": True})
    before = {r["index"]: r for r in qwen_api.rows()}
    res = qwen_api.post("/clear_rows", {"rows": picked})
    assert res["success"], res
    after = {r["index"]: r for r in qwen_api.rows()}
    for i in picked:
        assert before[i]["texts"]["girl"] and not any(after[i]["texts"].values())
        assert [after[i][k] for k in ("mark", "marks", "edited_at")] == [before[i][k] for k in ("mark", "marks", "edited_at")]
    assert after[index["r04.png"]]["texts"] == before[index["r04.png"]]["texts"]
    assert [r["texts"] for r in res["rows"]] == [after[i]["texts"] for i in picked]  # 消した行を返す


def test_clear_rows_forgets_the_previous_draft_and_keeps_the_answer(qwen_api, comfy):
    # 前にQwenが入れたもの（前の下書き）の記録も消す。残すと、あとで同じ語句を自分で書いたとき、前の下書きと見なして
    # 消してしまう。Qwenの答え（hint_by_qwen）は残す
    row = qwen_api.row_index(ASK)
    qwen_api.qwen_fill(row)  # girl: looks: standing, clothes: red dress
    res = qwen_api.post("/clear_rows", {"rows": [row]})
    assert res["rows"][0]["qwen_hint"] == ANSWER
    qwen_api.write(row, "looks: standing")  # 前の下書きと同じ語句を、自分で書く
    comfy.answer = ANSWER.replace("looks: standing", "looks: sitting")
    texts = qwen_api.qwen_fill(row)["row"]["texts"]
    assert texts["girl"] == "looks: standing\nclothes: red dress"  # 自分で書いたものは残り、空のキーだけ入る


def test_clear_rows_needs_rows_of_the_table(qwen_api):
    for rows in ([], [9999], None):
        assert qwen_api.post("/clear_rows", {"rows": rows}) == {"success": False, "message": "行の指定が正しくありません"}


# ---- API（偽のmuseで。--muse） ----

@pytest.fixture
def muse():
    fake = FakeMuse(ANSWER)
    yield fake
    fake.close()


@pytest.fixture
def muse_api(api, muse, tmp_path, monkeypatch):
    """--museで開いたプロジェクトproj（行はqwen_apiと同じ）"""
    monkeypatch.setitem(pictag.app.config, "MUSE_URL", muse.url)
    api.load(make_images(tmp_path / "imgs" / "proj", {f"r{i:02}.png": (100, 100) for i in range(SAMPLE_COUNT + 2)}))
    for i in range(SAMPLE_COUNT):
        write_sample(api, f"r{i:02}.png", f"pose{i}")
    return api


def test_muse_fill_asks_once_with_everything_and_fills_empty_keys(muse_api, muse, tool):
    # --museでは、同じボタンでmuseに頼む。Qwenのように2段に分けず、見本・よく使う語句・書いてあるもの・頼む文と画像を
    # 1回で送る（システムプロンプトはQwenと同じ）。答えの入れ方と置き場もQwenと同じ
    table = muse_api.table()
    assert table["qwen"] is True and table["drafter"] == "muse"
    row = muse_api.row_index(ASK)
    muse_api.write(row, "looks: sitting")
    res = muse_api.qwen_fill(row)
    assert res["success"], res
    texts = res["row"]["texts"]
    assert texts["picture"] == "place: hilltop\nview: from side"
    assert texts["action"] == "girl waves."
    assert texts["girl"] == "looks: sitting\nclothes: red dress"
    assert res["row"]["qwen_hint"] == ANSWER
    [sent] = muse.requests  # 1回だけ頼む
    assert f"girl:\n{LOOKS_LINE}\n{FACE_LINE}\n{CLOTHES_LINE}\n{BODY_LINE}" in sent["system"]
    image, text = sent["messages"][0]["content"]
    assert base64.b64decode(image["source"]["data"]).startswith(b"\xff\xd8\xff")  # 画像はJPEGで
    examples, rest = text["text"].rsplit("\n\n---\n\n", 1)
    assert re.findall(r"looks: pose(\d+)", examples) == [str(i) for i in range(24, 32)]  # 近い8行が見本
    assert rest.startswith("Words often used in other captions of the same set:\n")  # 見本のあとに、よく使う語句
    assert re.search(r"^girl:\n  looks: pose23, pose22, ", rest, re.M)  # 残りの24行の語句（多い順）
    assert rest.index("Words often used") < rest.index("looks: sitting")  # 語句のあとに、書いてあるもの
    # 最後に頼む文。その直前に、中身は画像からだけ書き、見本からは言い回しだけを取るという1文（muse版だけ）
    assert rest.endswith("Write only what you can see in this image. Take wording from the examples, but never content: "
                         "posture, expression, gaze, actions and objects must come from this image.\n\n"
                         "Write the caption for this image.")
    assert "Draft notes" not in text["text"]  # Qwenの2段目の頼み方は使わない
    stem = ASK.removesuffix(".png")
    assert (tool.data_work_target / "qwen" / f"{stem}.txt").read_text(encoding="utf-8") == ANSWER


def test_muse_overwrite_sends_what_is_written_as_a_reference(muse_api, muse):
    # museでも、🔄 は書いてあるものを送るが、「そのまま残して」とは頼まず、参考にして全部書き直すよう頼む
    row = muse_api.row_index(ASK)
    muse_api.write(row, "looks: sitting")
    muse_api.write(row, "girl reads a book.", section="action")
    assert muse_api.qwen_fill(row, mode="overwrite")["success"]
    [sent] = muse.requests
    text = sent["messages"][0]["content"][1]["text"]
    assert "Keep what is written as it is" not in text
    assert ("already written. Use what is written as a reference, and rewrite the whole caption by looking at the image:"
            "\n\npicture:\n") in text
    assert "action:\n  - girl reads a book.\n\n" in text
    assert text.index("Words often used") < text.index("rewrite the whole caption")  # 語句のあとに、書いてあるもの


def test_muse_fill_tells_to_start_muse_when_it_is_not_running(muse_api, monkeypatch):
    monkeypatch.setitem(pictag.app.config, "MUSE_URL", "http://127.0.0.1:9")  # 誰も待っていないポート
    res = muse_api.qwen_fill(muse_api.row_index(ASK))
    assert res["success"] is False and "muse start" in res["message"]


def test_muse_fill_reports_a_rejected_request(muse_api, muse):
    muse.error = "image input is not supported"
    res = muse_api.qwen_fill(muse_api.row_index(ASK))
    assert res["success"] is False and "image input is not supported" in res["message"]


@pytest.mark.parametrize("argv, expected", [
    ([], {"QWEN_URL": None, "MUSE_URL": None}),
    (["--qwen"], {"QWEN_URL": "http://127.0.0.1:8189", "MUSE_URL": None}),
    (["--qwen", "--comfyui-url", "http://127.0.0.1:9000/"], {"QWEN_URL": "http://127.0.0.1:9000", "MUSE_URL": None}),
    (["--muse"], {"QWEN_URL": None, "MUSE_URL": "http://127.0.0.1:8001"}),  # museのサーバー（museの設定のport）
])
def test_drafter_options(argv, expected):
    assert pictag.drafter_urls(argv) == expected


def test_qwen_and_muse_are_one_or_the_other(capsys):
    with pytest.raises(SystemExit):
        pictag.drafter_urls(["--qwen", "--muse"])
    assert "not allowed with argument" in capsys.readouterr().err
