"""共用辞書の管理（画面の「共用辞書」タブの API）。入力は映画の有名なシーン（tests/scenes.py）"""
import json

import app as pictag
from scenes import load_scenes

COUPLES = ["titanic.png", "roman_holiday.png", "lalaland.png"]


def movies(tmp_path):
    return tmp_path / "imgs" / "movies"


def shared_of(base_dir):
    return json.loads((base_dir / "data_work" / "shared.json").read_text(encoding="utf-8"))


def entry(api, key, phrase):
    """辞書の「キー: 語句」を段落ごとに {段落: (使用回数, 共用辞書に入っているか)}"""
    return {p["section"]: (p["count"], p["shared"]) for p in api.dictionary()["phrases"]
            if (p["key"], p["phrase"]) == (key, phrase)}


def girl_texts(api):
    return {r["サムネイル"]: r["texts"]["girl"] for r in api.rows()}


# ---- 登録 ----

def test_register_puts_the_key_phrase_of_every_section_using_it(api, tmp_path, base_dir):
    load_scenes(api, movies(tmp_path), COUPLES)
    res = api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "standing"}]})
    assert res["success"], res
    assert entry(api, "looks", "standing") == {"girl": (2, True), "guy": (2, True)}
    assert entry(api, "looks", "sitting") == {"girl": (1, False), "guy": (1, False)}
    assert {"section": "guy", "key": "looks", "phrase": "standing"} in shared_of(base_dir)["phrases"]


def test_register_words_of_sentences(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    assert api.post("/register_entries", {"words": ["spread", "waist"]})["success"]
    words = {w["word"]: w["shared"] for w in api.dictionary()["words"]}
    assert words["spread"] and words["waist"] and not words["arms"]


def test_register_fails_for_a_phrase_nobody_uses(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    res = api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "flying"}]})
    assert not res["success"] and "flying" in res["message"]


def test_add_a_new_phrase_by_hand(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    res = api.post("/add_entry", {"section": "girl", "key": "looks", "phrase": " kneeling "})
    assert res["success"], res
    assert entry(api, "looks", "kneeling") == {"girl": (0, True)}


def test_add_works_before_a_project_is_opened(api, base_dir):
    assert api.post("/add_entry", {"section": "picture", "key": "place", "phrase": "ship bow"})["success"]
    assert shared_of(base_dir)["phrases"] == [{"section": "picture", "key": "place", "phrase": "ship bow"}]


def test_add_rejects_a_phrase_with_a_comma(api):
    res = api.post("/add_entry", {"section": "girl", "key": "looks", "phrase": "standing, sitting"})
    assert not res["success"] and "カンマ" in res["message"]


# ---- 削除 ----

def test_unregister_keeps_a_phrase_in_use_and_drops_an_unused_one(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "standing"}]})
    api.post("/add_entry", {"section": "girl", "key": "looks", "phrase": "kneeling"})

    res = api.post("/unregister_entries", {"phrases": [{"key": "looks", "phrase": "standing"},
                                                       {"key": "looks", "phrase": "kneeling"}]})
    assert res["success"], res
    assert entry(api, "looks", "standing") == {"girl": (1, False), "guy": (1, False)}  # 使っているので候補には残る
    assert entry(api, "looks", "kneeling") == {}


def test_unregister_words(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    api.post("/register_entries", {"words": ["spread"]})
    assert api.post("/unregister_entries", {"words": ["spread"]})["success"]
    assert {w["word"]: w["shared"] for w in api.dictionary()["words"]}["spread"] is False


# ---- 改名 ----

def test_rename_replaces_in_shared_and_in_the_open_project(api, tmp_path, base_dir):
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png"])
    api.write(rows["roman_holiday.png"], "looks: standnig, smile\nclothes: white blouse")
    api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "standnig"}]})

    res = api.post("/rename_entry", {"key": "looks", "old": "standnig", "new": "standing", "in_project": True})
    assert res["success"] and res["changed"] == 1, res
    assert girl_texts(api)["roman_holiday.png"] == "looks: standing, smile\nclothes: white blouse"
    assert entry(api, "looks", "standnig") == {}
    assert entry(api, "looks", "standing") == {"girl": (2, True), "guy": (1, False)}
    assert {"section": "girl", "key": "looks", "phrase": "standnig"} not in shared_of(base_dir)["phrases"]


def test_rename_can_leave_the_project_inputs_alone(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "smile"}]})

    res = api.post("/rename_entry", {"key": "looks", "old": "smile", "new": "grin", "in_project": False})
    assert res["success"] and res["changed"] == 0, res
    assert "smile" in girl_texts(api)["titanic.png"]
    assert entry(api, "looks", "grin") == {"girl": (0, True)}
    assert entry(api, "looks", "smile") == {"girl": (1, False)}


def test_rename_a_phrase_that_is_only_used_in_the_project(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    res = api.post("/rename_entry", {"key": "clothes", "old": "cardigan", "new": "shawl", "in_project": True})
    assert res["success"] and res["changed"] == 1, res
    assert girl_texts(api)["titanic.png"] == "looks: standing, smile\nhead: red/long hair, eyes closed\nclothes: long dress, shawl"
    assert entry(api, "clothes", "shawl") == {"girl": (1, False)}


def test_rename_rejects_unknown_same_or_bad_names(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    for old, new in [("flying", "soaring"), ("smile", "smile"), ("smile", "smile, grin")]:
        res = api.post("/rename_entry", {"key": "looks", "old": old, "new": new, "in_project": True})
        assert not res["success"] and res["message"], (old, new)
    assert "smile" in girl_texts(api)["titanic.png"]


# ---- キーを移す ----

def test_move_phrases_in_sections_of_the_same_name_and_in_shared(api, tmp_path):
    # A, B を除いた名前が同じ段落（dog A・dog B）の全行と、共用辞書のその段落の語句を移す。ほかの段落（girl）は変えない
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "lady_and_tramp.png"])
    api.write(rows["titanic.png"], "looks: lying, smile")
    api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "lying"}]})

    res = api.post("/move_phrases", {"section": "dog", "from_key": "looks", "to_key": "body", "phrases": ["lying"]})
    assert res["success"] and res["changed"] == 1, res
    texts = {r["サムネイル"]: r["texts"] for r in api.rows()}
    assert texts["lady_and_tramp.png"]["dog A"] == "body: tan fur, long ears, lying"
    assert texts["lady_and_tramp.png"]["dog B"] == "body: gray/scruffy fur, lying"
    assert texts["titanic.png"]["girl"] == "looks: lying, smile"
    assert entry(api, "body", "lying") == {"dog A": (1, True), "dog B": (1, True)}
    assert entry(api, "looks", "lying") == {"girl": (1, True)}


def test_move_phrases_rejects_the_same_key_unknown_phrases_or_bad_names(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    for payload in [{"section": "girl", "from_key": "looks", "to_key": "looks", "phrases": ["smile"]},  # 同じキー
                    {"section": "girl", "from_key": "looks", "to_key": "body", "phrases": ["flying"]},  # どこにも無い
                    {"section": "cat", "from_key": "looks", "to_key": "body", "phrases": ["smile"]},  # 無い段落
                    {"section": "girl", "from_key": "looks", "to_key": "", "phrases": ["smile"]},  # 移す先のキーが無い
                    {"section": "girl", "from_key": "looks", "to_key": "body", "phrases": []}]:  # 語句が無い
        res = api.post("/move_phrases", payload)
        assert not res["success"] and res["message"], payload
    assert girl_texts(api)["titanic.png"].startswith("looks: standing, smile\n")


def saved_girl(base_dir, project, image):
    """保存済みの表の girl の入力"""
    table = json.loads((base_dir / "data_out" / project / "table.json").read_text(encoding="utf-8"))
    return next(r["texts"].get("girl", "") for r in table["rows"] if r["image"] == image)


def test_move_phrases_also_rewrites_other_saved_projects_and_keeps_their_previous_table(api, tmp_path, base_dir):
    # ほかの保存済みのプロジェクトの全行もすぐ書き直す（表とキャプション。前の表は table.json.bak に控える）。
    # 語句の無いプロジェクトは書かない。開いているプロジェクトは保存まで書かない
    load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png"])
    api.save()
    load_scenes(api, tmp_path / "imgs" / "plain", ["roman_holiday.png"])
    api.save()
    load_scenes(api, tmp_path / "imgs" / "open", ["titanic.png"])
    out = base_dir / "data_out"
    before = (out / "first" / "table.json").read_text(encoding="utf-8")
    plain = (out / "plain" / "table.json").stat().st_mtime_ns

    res = api.post("/move_phrases", {"section": "girl", "from_key": "head", "to_key": "face", "phrases": ["eyes closed"]})
    assert res["success"] and (res["changed"], res["other_rows"], res["other_projects"]) == (1, 1, 1), res
    moved = "looks: standing, smile\nhead: red/long hair\nclothes: long dress, cardigan\nface: eyes closed"
    assert girl_texts(api)["titanic.png"] == moved
    assert saved_girl(base_dir, "first", "titanic.png") == moved
    assert "  - face: eyes closed\n" in (out / "first" / "captions" / "titanic.caption").read_text(encoding="utf-8")
    assert (out / "first" / "table.json.bak").read_text(encoding="utf-8") == before
    assert (out / "plain" / "table.json").stat().st_mtime_ns == plain and not (out / "plain" / "table.json.bak").exists()
    table = out / "open" / "table.json"
    assert not table.exists() or "face: eyes closed" not in table.read_text(encoding="utf-8")
    assert entry(api, "head", "eyes closed") == {} and entry(api, "face", "eyes closed") == {"girl": (2, False)}


def test_move_phrases_works_when_only_another_project_has_them(api, tmp_path, base_dir):
    load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png"])
    api.save()
    load_scenes(api, tmp_path / "imgs" / "open", ["roman_holiday.png"])
    res = api.post("/move_phrases", {"section": "girl", "from_key": "head", "to_key": "face", "phrases": ["eyes closed"]})
    assert res["success"] and (res["changed"], res["other_rows"], res["other_projects"]) == (0, 1, 1), res
    assert saved_girl(base_dir, "first", "titanic.png") == (
        "looks: standing, smile\nhead: red/long hair\nclothes: long dress, cardigan\nface: eyes closed")


# ---- キーの中で置き換える（帯の語句の操作の置換） ----

def test_replace_phrases_in_sections_of_the_same_name_and_in_shared(api, tmp_path):
    # A, B を除いた名前が同じ段落（dog A・dog B）の全行と、共用辞書のその段落の語句を置き換える。ほかの段落（girl）は変えない
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "lady_and_tramp.png"])
    api.write(rows["titanic.png"], "looks: lying, smile")
    api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "lying"}]})

    res = api.post("/replace_phrases", {"section": "dog", "key": "looks", "phrases": ["lying"], "to_phrase": "lying down"})
    assert res["success"] and res["changed"] == 1, res
    texts = {r["サムネイル"]: r["texts"] for r in api.rows()}
    assert texts["lady_and_tramp.png"]["dog A"] == "looks: lying down\nbody: tan fur, long ears"
    assert texts["lady_and_tramp.png"]["dog B"] == "looks: lying down\nbody: gray/scruffy fur"
    assert texts["titanic.png"]["girl"] == "looks: lying, smile"
    assert entry(api, "looks", "lying down") == {"dog A": (1, True), "dog B": (1, True)}
    assert entry(api, "looks", "lying") == {"girl": (1, True)}


def test_replace_phrases_can_merge_them_into_a_phrase_already_there(api, tmp_path):
    # 置換後の語句は今ある語句でもよく、その語句にまとめる（前の語句に置換後の語句が入っていてもよい）
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png"])
    api.write(rows["titanic.png"], "looks: grin, standing, smiling")
    api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "grin"}]})

    res = api.post("/replace_phrases", {"section": "girl", "key": "looks", "phrases": ["grin", "smile", "smiling"],
                                        "to_phrase": "smile"})
    assert res["success"] and res["changed"] == 1, res
    assert girl_texts(api)["titanic.png"] == "looks: smile, standing"
    assert girl_texts(api)["roman_holiday.png"].startswith("looks: sitting, smile\n")
    assert entry(api, "looks", "grin") == {}
    assert entry(api, "looks", "smile") == {"girl": (2, True)}


def test_replace_phrases_rejects_the_same_phrase_unknown_phrases_or_bad_names(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    for payload in [{"section": "girl", "key": "looks", "phrases": ["smile"], "to_phrase": "smile"},  # 今と同じ
                    {"section": "girl", "key": "looks", "phrases": ["flying"], "to_phrase": "smile"},  # どこにも無い
                    {"section": "cat", "key": "looks", "phrases": ["smile"], "to_phrase": "grin"},  # 無い段落
                    {"section": "girl", "key": "", "phrases": ["smile"], "to_phrase": "grin"},  # キーが無い
                    {"section": "girl", "key": "looks", "phrases": [], "to_phrase": "grin"},  # 語句が無い
                    {"section": "girl", "key": "looks", "phrases": ["smile"], "to_phrase": " "},  # 置換後の語句が無い
                    {"section": "girl", "key": "looks", "phrases": ["smile"], "to_phrase": "grin, smirk"}]:  # 置換後は1つ
        res = api.post("/replace_phrases", payload)
        assert not res["success"] and res["message"], payload
    assert girl_texts(api)["titanic.png"].startswith("looks: standing, smile\n")

# ---- 選んだ行だけで移す・置換する（帯の語句の操作で、全選択でないとき） ----

def test_move_phrases_in_the_given_rows_only_and_not_in_shared_or_other_projects(api, tmp_path, base_dir):
    # rowsを渡すと、開いているプロジェクトのその行だけを移す（A, Bを除いた名前が同じ段落すべて。保存はまだ）。
    # 共用辞書と、ほかの保存済みのプロジェクトは変えない
    load_scenes(api, tmp_path / "imgs" / "first", ["roman_holiday.png"])
    api.save()
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png", "shining.png"])
    api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "standing"}]})
    saved = (base_dir / "data_out" / "first" / "table.json").read_text(encoding="utf-8")
    shared = shared_of(base_dir)

    res = api.post("/move_phrases", {"section": "girl", "from_key": "looks", "to_key": "body", "phrases": ["standing", "sitting"],
                                     "rows": [rows["roman_holiday.png"], rows["shining.png"]]})
    assert res["success"] and (res["changed"], res["other_rows"], res["other_projects"]) == (2, 0, 0), res
    assert [r["サムネイル"] for r in res["rows"]] == ["roman_holiday.png", "shining.png"]
    texts = {r["サムネイル"]: r["texts"] for r in api.rows()}
    assert texts["roman_holiday.png"]["girl A"] == ("looks: smile\nhead: black/short hair\n"
                                                    "clothes: white blouse, long skirt, neckerchief\nbody: sitting")
    for section in ["girl A", "girl B"]:
        assert texts["shining.png"][section] == ("looks: staring\nhead: brown/short hair\n"
                                                 "clothes: light blue dress, white socks\nbody: standing")
    assert texts["titanic.png"]["girl A"] == "looks: standing, smile\nhead: red/long hair, eyes closed\nclothes: long dress, cardigan"
    assert shared_of(base_dir) == shared
    assert (base_dir / "data_out" / "first" / "table.json").read_text(encoding="utf-8") == saved


def test_replace_phrases_in_the_given_rows_only_and_not_in_shared(api, tmp_path, base_dir):
    # rowsを渡すと、開いているプロジェクトのその行だけを置き換える（語句の無い行はそのまま）。共用辞書は変えない
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png", "shining.png"])
    api.post("/register_entries", {"phrases": [{"key": "head", "phrase": "brown/short hair"}]})
    shared = shared_of(base_dir)

    res = api.post("/replace_phrases", {"section": "girl", "key": "head", "phrases": ["brown/short hair", "black/short hair"],
                                        "to_phrase": "bob cut", "rows": [rows["shining.png"], rows["titanic.png"]]})
    assert res["success"] and res["changed"] == 1, res
    assert [r["サムネイル"] for r in res["rows"]] == ["shining.png", "titanic.png"]
    texts = {r["サムネイル"]: r["texts"] for r in api.rows()}
    for section in ["girl A", "girl B"]:
        assert texts["shining.png"][section] == "looks: standing, staring\nhead: bob cut\nclothes: light blue dress, white socks"
    assert texts["roman_holiday.png"]["girl A"].startswith("looks: sitting, smile\nhead: black/short hair\n")  # 選んでいない行
    assert texts["titanic.png"]["girl A"] == "looks: standing, smile\nhead: red/long hair, eyes closed\nclothes: long dress, cardigan"
    assert shared_of(base_dir) == shared


def test_move_and_replace_in_rows_reject_bad_rows_or_rows_without_the_phrases(api, tmp_path):
    # 行の指定が正しくない（リストでない・空・無い行）か、選んだ行に語句が無ければ、何も変えずに知らせる
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png"])
    move = {"section": "girl", "from_key": "looks", "to_key": "body", "phrases": ["sitting"]}
    replace = {"section": "girl", "key": "looks", "phrases": ["sitting"], "to_phrase": "kneeling"}
    for url, payload in [("/move_phrases", move), ("/replace_phrases", replace)]:
        for bad in ["0", [], [99]]:
            res = api.post(url, {**payload, "rows": bad})
            assert not res["success"] and res["message"] == "行の指定が正しくありません", (url, bad)
        res = api.post(url, {**payload, "rows": [rows["titanic.png"]]})
        assert not res["success"] and res["message"] == "選んだ行のgirlのlooksに「sitting」はありません", url
    assert girl_texts(api)["roman_holiday.png"].startswith("looks: sitting, smile\n")


# ---- actionの文の置換（キーが無いので、キーなしの文の語句を置き換える） ----

def action_texts(api):
    return {r["サムネイル"]: r["texts"]["action"] for r in api.rows()}


def test_replace_sentences_of_action_without_the_period_and_reorder_the_rows_changed(api, tmp_path):
    # actionはキーなし（keyが空）の文の語句を置き換える。文末の「.」を外して比べ、元の語句の「.」は置き換えた語句にも付ける。
    # 置き換えた行だけ、確定したときと同じく昇順に並べ直し、同じ文は1つにする。共用辞書の語句も置き換える
    rows = load_scenes(api, movies(tmp_path), COUPLES)
    api.write(rows["titanic.png"], "guy holds girl's waist.\ngirl spreads arms.", section="action")
    api.write(rows["roman_holiday.png"], "girl opens arms.\ngirl spreads arms.\nguy sits behind girl.", section="action")
    api.write(rows["lalaland.png"], "zebra dances.\nguy holds girl's hand.", section="action")  # 置き換えない行は並べ直さない
    api.post("/register_entries", {"phrases": [{"key": "", "phrase": "girl spreads arms."}]})

    res = api.post("/replace_phrases", {"section": "action", "key": "", "phrases": ["girl spreads arms."],
                                        "to_phrase": "girl opens arms"})
    assert res["success"] and res["changed"] == 2, res
    texts = action_texts(api)
    assert texts["titanic.png"] == "girl opens arms.\nguy holds girl's waist."
    assert texts["roman_holiday.png"] == "girl opens arms.\nguy sits behind girl."
    assert texts["lalaland.png"] == "zebra dances.\nguy holds girl's hand."
    assert entry(api, "", "girl opens arms.") == {"action": (2, True)}
    assert entry(api, "", "girl spreads arms.") == {}


def test_replace_sentences_of_action_rejects_the_same_sentence_or_unknown_ones(api, tmp_path):
    rows = load_scenes(api, movies(tmp_path), ["titanic.png"])
    api.write(rows["titanic.png"], "girl spreads arms.", section="action")
    for payload, message in [
            ({"phrases": ["girl spreads arms"], "to_phrase": "girl spreads arms."}, "置換後の語句が今と同じです"),  # 「.」は外して比べる
            ({"phrases": ["girl flies"], "to_phrase": "girl jumps"},
             "action に「girl flies」はありません（開いているプロジェクトにも共用辞書にも）"),
            ({"phrases": ["girl spreads arms"], "to_phrase": "girl: jumps"}, "キーのない文に「:」は使えません（キーと読まれます）")]:
        res = api.post("/replace_phrases", {"section": "action", "key": "", **payload})
        assert not res["success"] and res["message"] == message, payload
    assert action_texts(api)["titanic.png"] == "girl spreads arms."


def test_replace_sentences_of_action_takes_a_whole_sentence_with_commas(api, tmp_path):
    # 文の全体（カンマ入り）も置き換えられる（カンマで続く文のその部分も）。置換後の文もカンマを使える（カンマの前後の空白はそろえる）
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png"])
    api.write(rows["titanic.png"], "guy is standing, with bicycle.\nguy is standing.", section="action")
    api.write(rows["roman_holiday.png"], "guy is standing, with bicycle, smiling.", section="action")

    res = api.post("/replace_phrases", {"section": "action", "key": "", "phrases": ["guy is standing, with bicycle."],
                                        "to_phrase": "guy rides bicycle"})
    assert res["success"] and res["changed"] == 2, res
    assert action_texts(api)["titanic.png"] == "guy is standing.\nguy rides bicycle."
    assert action_texts(api)["roman_holiday.png"] == "guy rides bicycle, smiling."
    res = api.post("/replace_phrases", {"section": "action", "key": "", "phrases": ["guy is standing"], "to_phrase": "guy sits ,with dog"})
    assert res["success"] and res["changed"] == 1, res
    assert action_texts(api)["titanic.png"] == "guy rides bicycle.\nguy sits, with dog."


# ---- 排他制限のグループ ----

def test_group_registers_its_phrases_and_is_listed(api, tmp_path, base_dir):
    load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png", "lady_and_tramp.png"])
    assert api.dictionary()["groups"] == []

    res = api.post("/group_phrases", {"key": "looks", "phrases": ["standing", "sitting", "lying"]})
    assert res["success"], res
    assert api.dictionary()["groups"] == [{"key": "looks", "phrases": ["standing", "sitting", "lying"]}]
    assert shared_of(base_dir)["groups"] == [{"key": "looks", "phrases": ["standing", "sitting", "lying"]}]
    assert entry(api, "looks", "lying") == {"dog A": (1, True), "dog B": (1, True)}  # 使っている段落で共用辞書に入る


def test_kind_needs_known_phrases_of_one_key(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    for key, phrases in [("looks", []), ("", ["girl spread arms", "guy hold girl's waist from behind"]),
                         ("looks", ["standing", "flying"])]:  # 語句なし / キーなしの文 / 辞書に無い語句（語句1つは付与できる）
        res = api.post("/group_phrases", {"key": key, "phrases": phrases})
        assert not res["success"] and res["message"], (key, phrases)
    assert api.dictionary()["groups"] == []


def test_ungroup_takes_phrases_out(api, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png", "lady_and_tramp.png"])
    api.post("/group_phrases", {"key": "looks", "phrases": ["standing", "sitting", "lying"]})
    assert api.post("/ungroup_phrases", {"phrases": [{"key": "looks", "phrase": "lying"}]})["success"]
    assert api.dictionary()["groups"] == [{"key": "looks", "phrases": ["standing", "sitting"]}]


def test_bulk_add_skips_rows_that_have_a_group_mate(api, tmp_path):
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png", "singin_rain.png"])
    api.post("/group_phrases", {"key": "looks", "phrases": ["standing", "sitting"]})

    res = api.bulk_add(list(rows.values()), "looks: sitting")
    assert res["success"] and res["skipped"] == 1, res
    girl = girl_texts(api)
    assert girl["titanic.png"].startswith("looks: standing, smile\n")  # standing があるので足さない
    assert girl["roman_holiday.png"].startswith("looks: sitting, smile\n")
    assert girl["singin_rain.png"] == "looks: sitting"


def test_group_with_a_suffix_takes_in_phrases_that_end_with_it(api, tmp_path):
    # 名前と suffix を付けたグループは、名前で終わる同じキーの語句もいつも仲間（一括入力で足さない）。仲間の語句で選んで名前を変えられる
    rows = load_scenes(api, movies(tmp_path), COUPLES)
    for name, text in [("titanic.png", "face: smiling face"), ("roman_holiday.png", "face: surprised face"),
                       ("lalaland.png", "face: crying face")]:
        api.write(rows[name], text)
    res = api.post("/group_phrases", {"key": "face", "phrases": ["smiling face", "surprised face"], "name": " face", "affix": "suffix"})
    assert res["success"], res
    assert api.dictionary()["groups"] == [{"key": "face", "phrases": ["smiling face", "surprised face"], "name": " face", "affix": "suffix"}]
    res = api.bulk_add(list(rows.values()), "face: smiling face")
    assert res["success"] and res["skipped"] == 2, res  # surprised face と crying face（決まりで仲間）の行には足さない
    res = api.post("/name_group", {"key": "face", "phrase": "crying face", "name": "", "affix": ""})  # 決まりの仲間で選んでも同じグループ
    assert res["success"] and api.dictionary()["groups"] == [{"key": "face", "phrases": ["smiling face", "surprised face"]}], res


def test_a_kind_can_have_one_phrase_and_need_not_be_exclusive(api, tmp_path):
    # kind は語句1つでも付与できる。排他制限でない kind の仲間がある行にも、一括入力で足す。あとから排他制限にもできる
    rows = load_scenes(api, movies(tmp_path), COUPLES)
    res = api.post("/group_phrases", {"key": "head", "phrases": ["red/long hair"], "name": "hair", "affix": "suffix", "exclusive": False})
    assert res["success"], res
    res = api.bulk_add(list(rows.values()), "head: wavy hair")
    assert res["success"] and res["skipped"] == 0, res
    res = api.post("/name_group", {"key": "head", "phrase": "wavy hair", "name": "hair", "affix": "suffix", "exclusive": True})
    assert res["success"], res
    assert api.dictionary()["groups"] == [{"key": "head", "phrases": ["red/long hair"], "name": "hair", "affix": "suffix"}]
    res = api.post("/group_phrases", {"key": "head", "phrases": ["red/long hair"], "exclusive": "yes"})
    assert not res["success"] and res["message"], res


def test_a_kind_named_like_a_key_needs_a_prefix_or_suffix(api, tmp_path):
    # 前後の決まりの無い kind の名前は、キー（.looks のような、キーの kind）と同じにできない。._looks・.looks_ はよい
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    res = api.post("/group_phrases", {"key": "looks", "phrases": ["smile"], "name": "looks", "affix": ""})
    assert not res["success"] and "キー" in res["message"], res
    res = api.post("/group_phrases", {"key": "looks", "phrases": ["smile"], "name": "looks", "affix": "suffix"})
    assert res["success"], res
    res = api.post("/name_group", {"key": "looks", "phrase": "smile", "name": "body", "affix": ""})
    assert not res["success"] and "キー" in res["message"], res


def test_group_rejects_a_bad_name_or_rule(api, tmp_path):
    rows = load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png"])
    api.write(rows["titanic.png"], "face: smiling face")
    api.write(rows["roman_holiday.png"], "face: surprised face")
    for naming in [{"name": " face", "affix": "middle"}, {"name": "a\nface", "affix": "suffix"}]:  # 決まりの種類・改名の入った名前
        res = api.post("/group_phrases", {"key": "face", "phrases": ["smiling face", "surprised face"], **naming})
        assert not res["success"] and res["message"], naming
    res = api.post("/name_group", {"key": "face", "phrase": "smiling face", "name": "face", "affix": "suffix"})
    assert not res["success"] and res["message"], res  # グループに入っていない語句
    assert api.dictionary()["groups"] == []


def test_groups_and_registrations_survive_a_restart(api, tmp_path, base_dir):
    load_scenes(api, movies(tmp_path), ["titanic.png", "roman_holiday.png"])
    api.post("/group_phrases", {"key": "looks", "phrases": ["standing", "sitting"]})
    fresh = pictag.CaptionTool(base_dir=base_dir)
    assert fresh.shared["groups"] == [{"key": "looks", "phrases": ["standing", "sitting"]}]
    assert {"section": "girl", "key": "looks", "phrase": "sitting"} in fresh.shared["phrases"]


def test_shared_file_without_groups_still_loads(base_dir):
    (base_dir / "data_work").mkdir()
    (base_dir / "data_work" / "shared.json").write_text(json.dumps(
        {"phrases": [{"section": "girl", "key": "looks", "phrase": "standing"}], "words": []}), encoding="utf-8")
    fresh = pictag.CaptionTool(base_dir=base_dir)
    assert fresh.shared["groups"] == []
    assert fresh.shared["phrases"] == [{"section": "girl", "key": "looks", "phrase": "standing"}]


def test_shared_file_with_an_old_postfix_kind_reads_it_as_suffix_and_saves_suffix(base_dir):
    # 0.5.36 までの共用辞書: kind の postfix は suffix として読み、次に共用辞書を保存すると suffix で書く（手で直さなくてよい）
    (base_dir / "data_work").mkdir()
    path = base_dir / "data_work" / "shared.json"
    path.write_text(json.dumps({"phrases": [], "words": [], "groups": [
        {"key": "face", "phrases": ["smiling face"], "name": " face", "affix": "postfix"}]}), encoding="utf-8")
    fresh = pictag.CaptionTool(base_dir=base_dir)
    assert fresh.shared["groups"] == [{"key": "face", "phrases": ["smiling face"], "name": " face", "affix": "suffix"}]
    fresh.save_shared()
    assert json.loads(path.read_text(encoding="utf-8"))["groups"][0]["affix"] == "suffix"


def test_delete_group_removes_a_kind_by_its_key_and_label_and_keeps_its_phrases(api, tmp_path):
    # kind を消す（キー・名前・前後の決まりで決める）。語句は辞書と入力にそのまま。無い kind なら断る
    load_scenes(api, movies(tmp_path), COUPLES)
    assert api.post("/group_phrases", {"key": "looks", "phrases": ["standing", "sitting"], "name": "posture", "affix": ""})["success"]
    assert api.post("/group_phrases", {"key": "head", "phrases": ["red/long hair"], "name": "hiar", "affix": "suffix"})["success"]
    res = api.post("/delete_group", {"key": "looks", "name": "posture", "affix": ""})
    assert res["success"], res
    assert [g["name"] for g in api.dictionary()["groups"]] == ["hiar"]
    assert any(p["key"] == "looks" and p["phrase"] == "standing" for p in api.dictionary()["phrases"])
    res = api.post("/delete_group", {"key": "looks", "name": "posture", "affix": ""})
    assert not res["success"] and res["message"] == "その kind はありません"


def test_orphan_kinds_are_removed_at_startup(api, base_dir, tmp_path):
    # 起動時: 仲間の語句が1つも無い kind（一覧の語句も決まりに合う語句も、どの保存済みのプロジェクトでも使っておらず、共用辞書にも無い）
    # を消して保存する
    load_scenes(api, movies(tmp_path), COUPLES)
    api.save()
    path = base_dir / "data_work" / "shared.json"
    kept = [{"key": "looks", "phrases": ["standing"], "name": "posture"},  # 保存済みのプロジェクトで使っている
            {"key": "body", "phrases": [], "name": " hair", "affix": "suffix"},  # 決まりに合う語句（blonde/short hair など）を使っている
            {"key": "place", "phrases": ["ship deck"], "name": "ship"}]  # 共用辞書に入っている
    orphans = [{"key": "body", "phrases": [], "name": "hiar", "affix": "suffix"},  # 決まりに合う語句が無い
               {"key": "looks", "phrases": ["kneeling"], "name": "pose"}]  # どこにも無い語句だけ
    path.write_text(json.dumps({"phrases": [{"section": "picture", "key": "place", "phrase": "ship deck"}], "words": [],
                                "groups": kept + orphans}), encoding="utf-8")
    fresh = pictag.CaptionTool(base_dir=base_dir)
    assert fresh.drop_orphan_kinds() == ["._hiar", ".pose"]  # 消した kind の印（ログに出す）
    assert fresh.shared["groups"] == kept
    assert json.loads(path.read_text(encoding="utf-8"))["groups"] == kept


def test_shared_file_without_the_girl_template_gets_it_and_keeps_its_own(base_dir):
    # girl の組ができる前の共用辞書: ファイルに無い組は既定から補い、ファイルにある組はそのまま
    (base_dir / "data_work").mkdir()
    (base_dir / "data_work" / "shared.json").write_text(json.dumps(
        {"templates": {"picture": ["place", "view"], "subject": ["looks", "clothes", "body"]}, "phrases": [], "words": []}),
        encoding="utf-8")
    fresh = pictag.CaptionTool(base_dir=base_dir)
    assert fresh.shared["templates"] == {"picture": ["place", "view"], "subject": ["looks", "clothes", "body"],
                                         "girl": ["looks", "head", "clothes", "body"]}


# ---- 初期化（辞書画面の「辞書を初期化」） ----

DEFAULTS = {"picture": ["place", "characters", "vibes", "view", "extra", "overlay"], "subject": ["looks", "clothes", "body"],
            "girl": ["looks", "head", "clothes", "body"]}


def test_reset_shared_returns_it_to_the_defaults_and_keeps_the_old_one_as_bak(api, tool, tmp_path, base_dir):
    # 共用辞書（登録した語句・単語・kind・確定タグの並び）を既定に戻し、前の共用辞書は shared.json.bak に控える。入力はそのまま
    # なので、使っている語句は辞書に残る（共用辞書には無い）。girl の並びが face だったころの共用辞書も、既定の並び（head）に戻る
    load_scenes(api, movies(tmp_path), COUPLES)
    assert api.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "standing"}], "words": ["girl"]})["success"]
    assert api.post("/group_phrases", {"key": "looks", "phrases": ["standing", "sitting"], "name": "posture", "affix": ""})["success"]
    tool.shared = {**tool.shared, "templates": {**tool.shared["templates"], "girl": ["looks", "face", "clothes", "body"]}}
    tool.save_shared()
    old, texts = (base_dir / "data_work" / "shared.json").read_bytes(), girl_texts(api)
    res = api.post("/reset_shared", {})
    assert res["success"], res
    assert res["message"] == "共用辞書を初期化しました（入力はそのまま。前の共用辞書は shared.json.bak に控えました）"
    assert shared_of(base_dir) == {"templates": DEFAULTS, "phrases": [], "words": [], "groups": []}
    assert (base_dir / "data_work" / "shared.json.bak").read_bytes() == old
    assert res["dictionary"]["templates"] == DEFAULTS and res["dictionary"]["groups"] == []
    assert entry(api, "looks", "standing") == {"girl": (2, False), "guy": (2, False)}
    assert girl_texts(api) == texts


def test_reset_shared_without_a_shared_file_keeps_the_older_bak(api, base_dir):
    # 共用辞書のファイルがまだ無ければ控えない（前からある控えは、そのまま）。プロジェクトを開く前でもできる
    work = base_dir / "data_work"
    work.mkdir(exist_ok=True)
    (work / "shared.json.bak").write_text("older", encoding="utf-8")
    res = api.post("/reset_shared", {})
    assert res["success"], res
    assert res["message"] == "共用辞書を初期化しました（入力はそのまま）"
    assert (work / "shared.json.bak").read_text(encoding="utf-8") == "older"
    assert shared_of(base_dir) == {"templates": DEFAULTS, "phrases": [], "words": [], "groups": []}


# ---- 場面がそのままキャプションになる ----

TITANIC_CAPTION = "\n".join([
    "picture:",
    "  - place: ship bow, open ocean, sunset",
    "  - characters: 1 girl + 1 guy",
    "  - vibes: romantic, windy",
    "  - view: from side, third-person POV",
    "",
    "action:",
    "  - girl spread arms, guy hold girl's waist from behind",
    "",
    "girl:",
    "  - looks: standing, smile",
    "  - head: red/long hair, eyes closed",
    "  - clothes: long dress, cardigan",
    "",
    "guy:",
    "  - looks: standing",
    "  - clothes: white shirt, suspenders",
    "  - body: blonde/short hair",
])


def test_a_scene_becomes_a_krea2_caption(api, tool, tmp_path):
    load_scenes(api, movies(tmp_path), ["titanic.png"])
    api.save()
    assert (tool.captions_dir / "titanic.caption").read_text(encoding="utf-8") == TITANIC_CAPTION


def test_scenes_with_lettered_subjects(api, tool, tmp_path):
    load_scenes(api, movies(tmp_path), ["lady_and_tramp.png", "shining.png"])
    api.save()
    tramp = (tool.captions_dir / "lady_and_tramp.caption").read_text(encoding="utf-8")
    shining = (tool.captions_dir / "shining.caption").read_text(encoding="utf-8")
    assert "  - characters: 2 dogs (dog A, dog B)\n" in tramp
    assert "  - characters: 2 girls (girl A, girl B)\n" in shining
    assert "\n\ngirl B:\n  - looks: standing, staring\n" in shining


# ---- 起動時: 前のキー face を head へまとめる（0.6.9 で girl の face を head にした。どの段落も） ----

GIRL_WITH_FACE = "looks: standing, smile\nface: eyes closed, open mouth\nclothes: long dress, cardigan\nbody: red/long hair"
GIRL_WITH_HEAD = "looks: standing, smile\nhead: eyes closed, open mouth\nclothes: long dress, cardigan\nbody: red/long hair"


def saved_table(base_dir, project):
    return json.loads((base_dir / "data_out" / project / "table.json").read_text(encoding="utf-8"))


def test_merge_renamed_key_moves_face_into_head_in_every_saved_project_and_in_shared(api, tool, tmp_path, base_dir):
    # 保存済みの全プロジェクトの、どの段落（girl・girl B・guy も）の face: の語句も head: へ（表・キャプション・単語のマークの設定。
    # 前の表は table.json.bak に控える）。face の無いプロジェクトは書かない。共用辞書の確定タグの並び・語句・kind の face も head に
    tool.shared = {**tool.shared, "templates": {**tool.shared["templates"], "girl": ["looks", "face", "clothes", "body"],
                                                "dog": ["looks", "face", "body"]},
                   "phrases": [{"section": "girl", "key": "face", "phrase": "eyes closed"},
                               {"section": "guy", "key": "face", "phrase": "smile"}],
                   "groups": [{"key": "face", "phrases": ["eyes closed", "open mouth"]}]}
    tool.save_shared()
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png"])
    api.write(rows["titanic.png"], GIRL_WITH_FACE)
    api.write(rows["titanic.png"], "looks: standing\nface: smile", section="guy")
    api.post("/set_auto_mark", {"index": 0, "mark": {"section": "girl", "key": "face", "phrase": "eyes closed"}})
    api.post("/set_auto_mark", {"index": 1, "mark": {"section": "guy", "key": "face", "phrase": "smile"}})
    api.save()
    rows = load_scenes(api, tmp_path / "imgs" / "twins", ["shining.png"])
    api.write(rows["shining.png"], "looks: standing, staring\nface: open mouth", section="girl B")
    api.save()
    load_scenes(api, tmp_path / "imgs" / "plain", ["roman_holiday.png"])
    api.save()
    out = base_dir / "data_out"
    before = (out / "first" / "table.json").read_text(encoding="utf-8")
    plain = (out / "plain" / "table.json").stat().st_mtime_ns

    assert pictag.CaptionTool(base_dir=base_dir).merge_renamed_key() == 2  # 起動し直したとき
    first = saved_table(base_dir, "first")
    assert first["rows"][0]["texts"]["girl"] == GIRL_WITH_HEAD
    assert first["rows"][0]["texts"]["guy"] == "looks: standing\nhead: smile"
    assert saved_table(base_dir, "twins")["rows"][0]["texts"]["girl B"] == "looks: standing, staring\nhead: open mouth"
    caption = (out / "first" / "captions" / "titanic.caption").read_text(encoding="utf-8")
    assert "  - head: eyes closed, open mouth\n" in caption and "\n\nguy:\n  - looks: standing\n  - head: smile" in caption
    assert "face:" not in caption
    assert first["auto_marks"][:2] == [{"section": "girl", "key": "head", "phrase": "eyes closed"},
                                       {"section": "guy", "key": "head", "phrase": "smile"}]
    assert (out / "first" / "table.json.bak").read_text(encoding="utf-8") == before
    assert (out / "plain" / "table.json").stat().st_mtime_ns == plain and not (out / "plain" / "table.json.bak").exists()
    shared = shared_of(base_dir)
    assert (shared["templates"]["girl"], shared["templates"]["dog"]) == (["looks", "head", "clothes", "body"], ["looks", "head", "body"])
    assert shared["phrases"] == [{"section": "girl", "key": "head", "phrase": "eyes closed"},
                                 {"section": "guy", "key": "head", "phrase": "smile"}]
    assert [(g["key"], g["phrases"]) for g in shared["groups"]] == [("head", ["eyes closed", "open mouth"])]


def test_merge_renamed_key_writes_nothing_when_no_face_is_left(api, tmp_path, base_dir):
    # 2回目の起動からは書かない（表も前の表の控えも共用辞書も）
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png"])
    api.write(rows["titanic.png"], GIRL_WITH_FACE)
    api.save()
    assert pictag.CaptionTool(base_dir=base_dir).merge_renamed_key() == 1
    out = base_dir / "data_out" / "first"
    files = [p for p in [out / "table.json", out / "table.json.bak", base_dir / "data_work" / "shared.json"] if p.exists()]
    stamps = {p: p.stat().st_mtime_ns for p in files}
    assert pictag.CaptionTool(base_dir=base_dir).merge_renamed_key() == 0
    assert {p: p.stat().st_mtime_ns for p in files} == stamps


# ---- 起動時に1回だけ: headのある段落のlooksから、顔と髪の部位の今の状態（eyes closedなど）をheadへ移す（0.6.14） ----

GIRL_PARTS_IN_LOOKS = ("looks: standing, eyes closed, smile, parted lips, eye contact, hand on cheek, hair ribbon\n"
                       "head: red/long hair\nclothes: long dress, blue hair tie")
GIRL_PARTS_IN_HEAD = ("looks: standing, smile, eye contact, hand on cheek, hair ribbon\n"
                      "head: red/long hair, eyes closed, parted lips\nclothes: long dress, blue hair tie")


def test_move_head_part_states_moves_them_from_looks_to_head_in_every_saved_project_and_in_shared(api, tool, tmp_path,
                                                                                                    base_dir):
    # 保存済みの全プロジェクトの、headのある段落（girl・girl B）のlooksの語句のうち、顔と髪の部位を名指しするものをheadへ
    # （表・キャプション・単語のマークの設定。前の表はtable.json.bakに控える）。人物全体のもの（smile）と、飾り（hair ribbon。
    # clothesのblue hair tieも見ない）・手（hand on cheek）・視線（eye contact）の語句はlooksに残す。headの無い段落（guy）は
    # 変えない。移すものの無いプロジェクトは書かない。共用辞書の語句も移す
    tool.shared = {**tool.shared, "phrases": [{"section": "girl", "key": "looks", "phrase": "eyes closed"},
                                              {"section": "girl", "key": "looks", "phrase": "smile"},
                                              {"section": "guy", "key": "looks", "phrase": "open mouth"},
                                              {"section": "girl", "key": "clothes", "phrase": "blue hair tie"}]}
    tool.save_shared()
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png"])
    api.write(rows["titanic.png"], GIRL_PARTS_IN_LOOKS)
    api.write(rows["titanic.png"], "looks: standing, open mouth\nbody: short hair", section="guy")
    api.post("/set_auto_mark", {"index": 0, "mark": {"section": "girl", "key": "looks", "phrase": "eyes closed"}})
    api.post("/set_auto_mark", {"index": 1, "mark": {"section": "girl", "key": "looks", "phrase": "smile"}})
    api.save()
    rows = load_scenes(api, tmp_path / "imgs" / "twins", ["shining.png"])
    api.write(rows["shining.png"], "looks: standing, tongue out\nclothes: light blue dress", section="girl B")
    api.save()
    load_scenes(api, tmp_path / "imgs" / "plain", ["roman_holiday.png"])
    api.save()
    out = base_dir / "data_out"
    before = (out / "first" / "table.json").read_text(encoding="utf-8")
    plain = (out / "plain" / "table.json").stat().st_mtime_ns

    assert pictag.CaptionTool(base_dir=base_dir).move_head_part_states() == 2  # 起動し直したとき
    first = saved_table(base_dir, "first")
    assert first["rows"][0]["texts"]["girl"] == GIRL_PARTS_IN_HEAD
    assert first["rows"][0]["texts"]["guy"] == "looks: standing, open mouth\nbody: short hair"
    twins = saved_table(base_dir, "twins")["rows"][0]["texts"]
    assert twins["girl B"] == "looks: standing\nhead: tongue out\nclothes: light blue dress"
    assert twins["girl A"].startswith("looks: standing, staring\n")
    caption = (out / "first" / "captions" / "titanic.caption").read_text(encoding="utf-8")
    assert "  - head: red/long hair, eyes closed, parted lips\n" in caption
    assert first["auto_marks"][:2] == [{"section": "girl", "key": "head", "phrase": "eyes closed"},
                                       {"section": "girl", "key": "looks", "phrase": "smile"}]
    assert (out / "first" / "table.json.bak").read_text(encoding="utf-8") == before
    assert (out / "plain" / "table.json").stat().st_mtime_ns == plain and not (out / "plain" / "table.json.bak").exists()
    assert shared_of(base_dir)["phrases"] == [{"section": "girl", "key": "head", "phrase": "eyes closed"},
                                              {"section": "girl", "key": "looks", "phrase": "smile"},
                                              {"section": "guy", "key": "looks", "phrase": "open mouth"},
                                              {"section": "girl", "key": "clothes", "phrase": "blue hair tie"}]


def test_move_head_part_states_moves_only_once(api, tmp_path, base_dir):
    # 2回目の起動からは移さない: 1回目のあとにlooksに書いた部位の語句は、書いたとおりに残す（表も前の表の控えも共用辞書も書かない）
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["roman_holiday.png"])
    api.write(rows["roman_holiday.png"], "looks: sitting, open mouth\nhead: black/short hair")
    api.save()
    assert pictag.CaptionTool(base_dir=base_dir).move_head_part_states() == 1
    assert saved_table(base_dir, "first")["rows"][0]["texts"]["girl"] == "looks: sitting\nhead: black/short hair, open mouth"
    rows = load_scenes(api, tmp_path / "imgs" / "second", ["roman_holiday.png"])
    api.write(rows["roman_holiday.png"], "looks: sitting, open mouth\nhead: black/short hair")
    api.save()
    out = base_dir / "data_out" / "second"
    files = [p for p in [out / "table.json", out / "table.json.bak", base_dir / "data_work" / "shared.json"] if p.exists()]
    stamps = {p: p.stat().st_mtime_ns for p in files}
    assert pictag.CaptionTool(base_dir=base_dir).move_head_part_states() == 0
    assert saved_table(base_dir, "second")["rows"][0]["texts"]["girl"] == "looks: sitting, open mouth\nhead: black/short hair"
    assert {p: p.stat().st_mtime_ns for p in files} == stamps


# ---- 画像の上に描いた物（0.6.18で、pictureのextraからoverlayに分けた） ----

OLD_PICTURE = ["place", "characters", "vibes", "view", "extra"]  # 0.6.17までの確定タグのpicture
OVERLAYS_IN_EXTRA = "place: beach, wooden deck\nextra: blue sky, palm tree, speech bubble, Japanese text"
OVERLAYS_MOVED = "place: beach, wooden deck\nextra: blue sky, palm tree\noverlay: speech bubble, Japanese text"


def test_move_overlays_moves_them_from_extra_to_overlay_in_every_saved_project_and_in_shared(api, tool, tmp_path, base_dir):
    # 起動したときに、共用辞書の確定タグのpictureにoverlayを足し（extraの次）、保存済みの全プロジェクトの、pictureのextraの
    # 語句のうち、画像の上に描いた物（吹き出し・文字など）をoverlayへ移す（表・キャプション・単語のマークの設定。前の表は
    # table.json.bakに控える）。場面の物（blue sky・palm tree）はextraに残し、ほかの段落（guyのextra）は見ない。
    # 移すものの無いプロジェクトは書かない。共用辞書の語句も移す
    tool.shared = {**tool.shared, "templates": {**tool.shared["templates"], "picture": OLD_PICTURE},
                   "phrases": [{"section": "picture", "key": "extra", "phrase": "speech bubble"},
                               {"section": "picture", "key": "extra", "phrase": "palm tree"},
                               {"section": "guy", "key": "extra", "phrase": "text"}]}
    tool.save_shared()
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png"])
    api.write(rows["titanic.png"], OVERLAYS_IN_EXTRA, section="picture")
    api.write(rows["titanic.png"], "extra: text", section="guy")
    api.post("/set_auto_mark", {"index": 0, "mark": {"section": "picture", "key": "extra", "phrase": "speech bubble"}})
    api.post("/set_auto_mark", {"index": 1, "mark": {"section": "picture", "key": "extra", "phrase": "palm tree"}})
    api.save()
    load_scenes(api, tmp_path / "imgs" / "plain", ["roman_holiday.png"])
    api.save()
    out = base_dir / "data_out"
    before = (out / "first" / "table.json").read_text(encoding="utf-8")
    plain = (out / "plain" / "table.json").stat().st_mtime_ns

    assert pictag.CaptionTool(base_dir=base_dir).move_overlays() == 1  # 起動し直したとき
    first = saved_table(base_dir, "first")
    assert first["rows"][0]["texts"]["picture"] == OVERLAYS_MOVED
    assert first["rows"][0]["texts"]["guy"] == "extra: text"
    caption = (out / "first" / "captions" / "titanic.caption").read_text(encoding="utf-8")
    assert "  - extra: blue sky, palm tree\n  - overlay: speech bubble, Japanese text\n" in caption
    assert first["auto_marks"][:2] == [{"section": "picture", "key": "overlay", "phrase": "speech bubble"},
                                       {"section": "picture", "key": "extra", "phrase": "palm tree"}]
    assert (out / "first" / "table.json.bak").read_text(encoding="utf-8") == before
    assert (out / "plain" / "table.json").stat().st_mtime_ns == plain and not (out / "plain" / "table.json.bak").exists()
    shared = shared_of(base_dir)
    assert shared["templates"]["picture"] == [*OLD_PICTURE, "overlay"]
    assert shared["phrases"] == [{"section": "picture", "key": "overlay", "phrase": "speech bubble"},
                                 {"section": "picture", "key": "extra", "phrase": "palm tree"},
                                 {"section": "guy", "key": "extra", "phrase": "text"}]


def test_move_overlays_moves_only_once(api, tmp_path, base_dir):
    # 2回目の起動からは移さない: 1回目のあとにextraに書いた吹き出しは、書いたとおりに残す（表も前の表の控えも共用辞書も書かない）
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["roman_holiday.png"])
    api.write(rows["roman_holiday.png"], "extra: vespa, speech bubble", section="picture")
    api.save()
    assert pictag.CaptionTool(base_dir=base_dir).move_overlays() == 1
    assert saved_table(base_dir, "first")["rows"][0]["texts"]["picture"] == "extra: vespa\noverlay: speech bubble"
    rows = load_scenes(api, tmp_path / "imgs" / "second", ["roman_holiday.png"])
    api.write(rows["roman_holiday.png"], "extra: vespa, speech bubble", section="picture")
    api.save()
    out = base_dir / "data_out" / "second"
    files = [p for p in [out / "table.json", out / "table.json.bak", base_dir / "data_work" / "shared.json"] if p.exists()]
    stamps = {p: p.stat().st_mtime_ns for p in files}
    assert pictag.CaptionTool(base_dir=base_dir).move_overlays() == 0
    assert saved_table(base_dir, "second")["rows"][0]["texts"]["picture"] == "extra: vespa, speech bubble"
    assert {p: p.stat().st_mtime_ns for p in files} == stamps


# ---- 記号のエフェクト（0.6.25で、ハート・星・キラキラの記号もpictureのoverlayにした） ----

def test_move_effect_symbols_moves_them_from_extra_to_overlay_even_after_the_overlays_were_moved(api, tool, tmp_path, base_dir):
    # 起動したときに1回だけ、保存済みの全プロジェクトの、pictureのextraの語句のうち、記号として描いたハート・星・キラキラを
    # overlayへ移す（0.6.18の移し替えを終えたデータでも。表・キャプション・単語のマークの設定と、共用辞書の語句）。星空の星は
    # extraに残し、ほかの段落（guyのextra）は見ない。2回目の起動からは移さない（1回目のあとにextraに書いた記号は、書いたとおりに残す）
    (base_dir / "data_work").mkdir(parents=True, exist_ok=True)
    (base_dir / "data_work" / "overlays_moved").write_text("extra -> overlay\n", encoding="utf-8")
    tool.shared = {**tool.shared, "phrases": [{"section": "picture", "key": "extra", "phrase": "floating hearts"},
                                              {"section": "picture", "key": "extra", "phrase": "starry sky"}]}
    tool.save_shared()
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png"])
    api.write(rows["titanic.png"], "extra: starry sky, floating hearts, sparkles\noverlay: speech bubble", section="picture")
    api.write(rows["titanic.png"], "extra: floating hearts", section="guy")
    api.post("/set_auto_mark", {"index": 0, "mark": {"section": "picture", "key": "extra", "phrase": "sparkles"}})
    api.save()
    out = base_dir / "data_out"

    assert pictag.CaptionTool(base_dir=base_dir).move_effect_symbols() == 1  # 起動し直したとき
    first = saved_table(base_dir, "first")
    assert first["rows"][0]["texts"]["picture"] == "extra: starry sky\noverlay: speech bubble, floating hearts, sparkles"
    assert first["rows"][0]["texts"]["guy"] == "extra: floating hearts"
    caption = (out / "first" / "captions" / "titanic.caption").read_text(encoding="utf-8")
    assert "  - extra: starry sky\n  - overlay: speech bubble, floating hearts, sparkles\n" in caption
    assert first["auto_marks"][0] == {"section": "picture", "key": "overlay", "phrase": "sparkles"}
    assert shared_of(base_dir)["phrases"] == [{"section": "picture", "key": "overlay", "phrase": "floating hearts"},
                                              {"section": "picture", "key": "extra", "phrase": "starry sky"}]

    rows = load_scenes(api, tmp_path / "imgs" / "second", ["roman_holiday.png"])
    api.write(rows["roman_holiday.png"], "extra: vespa, floating hearts", section="picture")
    api.save()
    assert pictag.CaptionTool(base_dir=base_dir).move_effect_symbols() == 0
    assert saved_table(base_dir, "second")["rows"][0]["texts"]["picture"] == "extra: vespa, floating hearts"


def test_migrate_saved_data_moves_effect_symbols_on_start_after_the_overlays_were_moved(api, tmp_path, base_dir):
    # 起動したときに、0.6.18の移し替えを終えたデータでも、pictureのextraの記号のエフェクトをoverlayへ移す
    (base_dir / "data_work").mkdir(parents=True, exist_ok=True)
    (base_dir / "data_work" / "overlays_moved").write_text("extra -> overlay\n", encoding="utf-8")
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["roman_holiday.png"])
    api.write(rows["roman_holiday.png"], "extra: vespa, floating hearts", section="picture")
    api.save()
    pictag.migrate_saved_data(pictag.CaptionTool(base_dir=base_dir))
    assert saved_table(base_dir, "first")["rows"][0]["texts"]["picture"] == "extra: vespa\noverlay: floating hearts"


# ---- extraの人物の重なり（0.6.26で、人物の段落に書いたことをextraでくり返した語句を外すようにした） ----

def test_drop_extra_character_overlaps_drops_them_from_extra_in_every_saved_project_once(api, tmp_path, base_dir):
    # 起動したときに1回だけ、保存済みの全プロジェクトの、pictureのextraの語句のうち、同じ行の人物の段落の語句と重なるもの
    # （sweat dropsとsweat dropping、white socks）を外す（表・キャプション。前の表はtable.json.bakに控える）。placeやactionと
    # 重なる語句（palm tree）と、ほかの行の人物と重なる語句は残す。外すもののないプロジェクトは書かない。2回目の起動からは外さない
    # （1回目のあとにextraに書いた語句は、書いたとおりに残す）
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png", "roman_holiday.png"])
    api.write(rows["titanic.png"], "place: beach, palm tree\nextra: palm tree, sweat drops, white socks", section="picture")
    api.write(rows["titanic.png"], "looks: sweat dropping\nclothes: white socks", section="guy")
    api.write(rows["titanic.png"], "guy stands under palm tree.", section="action")
    api.write(rows["roman_holiday.png"], "extra: sweat drops", section="picture")
    api.save()
    load_scenes(api, tmp_path / "imgs" / "plain", ["roman_holiday.png"])
    api.save()
    out = base_dir / "data_out"
    before = (out / "first" / "table.json").read_text(encoding="utf-8")
    plain = (out / "plain" / "table.json").stat().st_mtime_ns

    assert pictag.CaptionTool(base_dir=base_dir).drop_extra_character_overlaps() == 1  # 起動し直したとき
    texts = {row["image"]: row["texts"] for row in saved_table(base_dir, "first")["rows"]}
    assert texts["titanic.png"]["picture"] == "place: beach, palm tree\nextra: palm tree"
    assert texts["roman_holiday.png"]["picture"] == "extra: sweat drops"
    caption = (out / "first" / "captions" / "titanic.caption").read_text(encoding="utf-8")
    assert "  - extra: palm tree\n" in caption and "sweat drops" not in caption
    assert (out / "first" / "table.json.bak").read_text(encoding="utf-8") == before
    assert (out / "plain" / "table.json").stat().st_mtime_ns == plain and not (out / "plain" / "table.json.bak").exists()

    rows = load_scenes(api, tmp_path / "imgs" / "second", ["titanic.png"])
    api.write(rows["titanic.png"], "extra: sweat drops", section="picture")
    api.write(rows["titanic.png"], "looks: sweat dropping", section="guy")
    api.save()
    assert pictag.CaptionTool(base_dir=base_dir).drop_extra_character_overlaps() == 0
    assert saved_table(base_dir, "second")["rows"][0]["texts"]["picture"] == "extra: sweat drops"


def test_migrate_saved_data_drops_extra_character_overlaps_on_start(api, tmp_path, base_dir):
    # 起動したときに、pictureのextraの、同じ行の人物の段落と重なる語句を外す
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["titanic.png"])
    api.write(rows["titanic.png"], "extra: palm tree, sweat drops", section="picture")
    api.write(rows["titanic.png"], "looks: sweat dropping", section="guy")
    api.save()
    pictag.migrate_saved_data(pictag.CaptionTool(base_dir=base_dir))
    assert saved_table(base_dir, "first")["rows"][0]["texts"]["picture"] == "extra: palm tree"


def test_migrate_saved_data_moves_part_states_and_overlays_on_start(api, tmp_path, base_dir):
    # 起動したときに、前のデータを今の形にする（girlのlooksの部位の状態はheadへ、pictureのextraの吹き出しはoverlayへ）
    rows = load_scenes(api, tmp_path / "imgs" / "first", ["roman_holiday.png"])
    api.write(rows["roman_holiday.png"], "extra: vespa, speech bubble", section="picture")
    api.write(rows["roman_holiday.png"], "looks: sitting, open mouth\nhead: short hair")
    api.save()
    pictag.migrate_saved_data(pictag.CaptionTool(base_dir=base_dir))
    texts = saved_table(base_dir, "first")["rows"][0]["texts"]
    assert texts["picture"] == "extra: vespa\noverlay: speech bubble"
    assert texts["girl"] == "looks: sitting\nhead: short hair, open mouth"
