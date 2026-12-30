"""マーキング（排他の列A〜L、複数可の列★●▲■◆♥♣♠◇♡♧♤）。作業用の印で、キャプションには書き出さない

中では番号（0〜11）で持ち、見せる記号はmarks.pyの表で決める（記号を差し替えても、保存したデータは変わらない）
"""
import json

import pytest

from helpers import caption_of, make_images
from marks import auto_marks_of, matches_pattern

ONE = list("ABCDEFGHIJKL")
MANY = ["★", "●", "▲", "■", "◆", "♥", "♣", "♠", "◇", "♡", "♧", "♤"]
AUTO = list("①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳㉑㉒㉓㉔")  # 単語は24個（⑳の次は㉑〜㉔）
SMILE = {"section": "girl", "key": "looks", "phrase": "smile"}


@pytest.fixture
def imgs(tmp_path):
    return make_images(tmp_path / "imgs" / "proj", {"a.png": (100, 100), "b.png": (100, 100), "c.png": (100, 100)})


def marks(tool, column):
    return tool.df.set_index("サムネイル")[column].to_dict()


def set_mark(api, rows, mark):
    return api.post("/set_mark", {"rows": rows, "mark": mark})


def set_marks(api, rows, mark, on=True):
    return api.post("/set_marks", {"rows": rows, "mark": mark, "on": on})


def test_set_and_clear_exclusive_mark(api, tool, imgs):
    api.load(imgs)
    res = set_mark(api, [0, 1], 0)
    assert res["success"] and [r["mark"] for r in res["rows"]] == [0, 0]
    set_mark(api, [1], 11)  # 12個目（L）
    assert marks(tool, "mark") == {"a.png": "0", "b.png": "11", "c.png": ""}
    set_mark(api, [0], None)
    assert marks(tool, "mark") == {"a.png": "", "b.png": "11", "c.png": ""}


def test_multi_marks_toggle_and_keep_number_order(api, tool, imgs):
    api.load(imgs)
    set_marks(api, [0, 1], 2)
    set_marks(api, [0], 11)  # 12個目（♤）。番号は数の順（文字の順なら11が2より先）
    res = set_marks(api, [0], 0)
    assert res["rows"][0]["marks"] == [0, 2, 11]
    set_marks(api, [0, 1], 2, on=False)
    assert marks(tool, "marks") == {"a.png": "0,11", "b.png": "", "c.png": ""}


@pytest.mark.parametrize("url, payload", [
    ("/set_mark", {"rows": [0], "mark": 12}),  # 0〜11の外
    ("/set_mark", {"rows": [0], "mark": "A"}),  # 記号ではなく番号で
    ("/set_mark", {"rows": [0], "mark": True}),  # 真偽は番号ではない
    ("/set_mark", {"rows": [99], "mark": 0}),
    ("/set_marks", {"rows": [0], "mark": -1, "on": True}),
    ("/set_marks", {"rows": [0], "mark": 0, "on": "yes"}),
    ("/set_marks", {"rows": "0", "mark": 0, "on": True}),
])
def test_bad_mark_requests_are_rejected(api, tool, imgs, url, payload):
    api.load(imgs)
    res = api.post(url, payload)
    assert res["success"] is False and res["message"]
    assert set(marks(tool, "mark").values()) == {""} and set(marks(tool, "marks").values()) == {""}


def test_marks_survive_save_and_reload_as_numbers(api, tool, imgs, base_dir):
    api.load(imgs)
    set_mark(api, [0], 9)  # 足した番号（J）も
    set_marks(api, [0], 10)
    set_marks(api, [0], 3)
    api.save()
    table = json.loads((base_dir / "data_out" / "proj" / "table.json").read_text(encoding="utf-8"))
    assert table["rows"][0]["mark"] == 9 and table["rows"][0]["marks"] == [3, 10]
    assert "mark" not in table["rows"][1] and "marks" not in table["rows"][1]  # 無い行は書かない

    api.open_project("proj")
    assert marks(tool, "mark")["a.png"] == "9" and marks(tool, "marks")["a.png"] == "3,10"


def test_old_tables_with_symbols_are_read_as_numbers(api, tool, imgs, base_dir):
    # 0.4.4 までの table.json は記号（A〜D・★●▲■）で持っていた。読むときに番号へ直す（記号の表を変えても読めるように、昔の表で）
    api.load(imgs)
    api.save()
    path = base_dir / "data_out" / "proj" / "table.json"
    table = json.loads(path.read_text(encoding="utf-8"))
    table["rows"][0].update({"mark": "B", "marks": "★■"})
    table["rows"][1].update({"mark": "D"})
    path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")

    api.open_project("proj")
    assert marks(tool, "mark") == {"a.png": "1", "b.png": "3", "c.png": ""}
    assert marks(tool, "marks") == {"a.png": "0,3", "b.png": "", "c.png": ""}


def test_marks_are_not_written_to_captions(api, tool, imgs):
    api.load(imgs)
    api.write(0, "looks: standing")
    set_mark(api, [0], 0)
    set_marks(api, [0], 0)
    api.save()
    assert (tool.captions_dir / "a.caption").read_text(encoding="utf-8") == caption_of("looks: standing")


def test_clear_marks_clears_one_column_on_every_row(api, tool, imgs):
    api.load(imgs)
    set_mark(api, [0, 1, 2], 3)
    set_marks(api, [0, 2], 1)
    assert api.post("/clear_marks", {"column": "mark"})["success"]
    assert set(marks(tool, "mark").values()) == {""}
    assert marks(tool, "marks") == {"a.png": "1", "b.png": "", "c.png": "1"}
    api.post("/clear_marks", {"column": "marks"})
    assert set(marks(tool, "marks").values()) == {""}
    assert api.post("/clear_marks", {"column": "girl"})["success"] is False


def test_table_data_has_marks_as_numbers_and_their_symbols(api, imgs):
    api.load(imgs)
    set_mark(api, [0], 0)
    set_marks(api, [0], 4)
    body = api.table()
    assert body["mark_choices"] == {"one": ONE, "many": MANY, "auto": AUTO}  # 番号の順の記号
    assert [(r["mark"], r["marks"]) for r in body["data"]] == [(0, [4]), (None, []), (None, [])]
    assert body["sections"] == ["picture", "action", "girl", "guy"]


@pytest.mark.parametrize("name", ["mark", "marks"])
def test_mark_column_names_are_reserved(api, tool, imgs, name):
    api.load(imgs)
    assert api.add_section(name)["success"] is False


# ---- 単語のマーク（①〜㉔。語句を設定すると、その語句のある行に付く。行には持たない） ----

def set_auto(api, index, mark):
    return api.post("/set_auto_mark", {"index": index, "mark": mark})


def test_auto_marks_are_set_per_project_and_saved_in_the_table(api, imgs, base_dir):
    # 設定は「A, B を除いた段落の名前・キー・語句」。プロジェクトごとに table.json へ保存する
    api.load(imgs)
    assert api.table()["auto_marks"] == [None] * 24
    res = set_auto(api, 2, {"section": " girl ", "key": "looks", "phrase": " smile "})
    assert res["success"] and res["auto_marks"] == [None, None, SMILE] + [None] * 21
    api.save()
    path = base_dir / "data_out" / "proj" / "table.json"
    assert json.loads(path.read_text(encoding="utf-8"))["auto_marks"][2] == SMILE

    api.open_project("proj")
    assert api.table()["auto_marks"][2] == SMILE
    assert set_auto(api, 2, None)["auto_marks"] == [None] * 24  # 外す


def test_tables_without_auto_marks_have_none_set(api, imgs, base_dir):
    api.load(imgs)
    api.save()
    path = base_dir / "data_out" / "proj" / "table.json"
    table = json.loads(path.read_text(encoding="utf-8"))
    del table["auto_marks"]  # 0.4.4 までの table.json には無い
    path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    api.open_project("proj")
    assert api.table()["auto_marks"] == [None] * 24


def test_word_marks_go_up_to_twenty_four_and_older_tables_are_read(api, imgs, base_dir):
    # 単語のマークは①〜㉔の24個（排他・複数は12個）。8個・16個だったときのtable.jsonも読める（足りない番号は設定なし）
    api.load(imgs)
    assert set_auto(api, 23, SMILE)["auto_marks"][23] == SMILE
    api.save()
    path = base_dir / "data_out" / "proj" / "table.json"
    for count in (8, 16):  # 0.5.5までは8個、0.6.16までは16個
        table = json.loads(path.read_text(encoding="utf-8"))
        table["auto_marks"] = [SMILE] + [None] * (count - 1)
        path.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
        api.open_project("proj")
        assert api.table()["auto_marks"] == [SMILE] + [None] * 23, count
    assert set_mark(api, [0], 12)["success"] is False  # 排他は0〜11


@pytest.mark.parametrize("payload", [
    {"index": 24, "mark": SMILE},  # 0〜23の外
    {"index": True, "mark": SMILE},  # 真偽は番号ではない
    {"index": 0, "mark": {**SMILE, "key": "a,b"}},  # キーにカンマは使えない（キーなしは空）
    {"index": 0, "mark": {**SMILE, "phrase": " "}},
    {"index": 0, "mark": {**SMILE, "section": ""}},
    {"index": 0, "mark": "smile"},
])
def test_bad_auto_mark_requests_are_rejected(api, imgs, payload):
    api.load(imgs)
    res = api.post("/set_auto_mark", payload)
    assert res["success"] is False and res["message"]
    assert api.table()["auto_marks"] == [None] * 24


@pytest.mark.parametrize("pattern, phrase, expected", [
    ("smile", "smile", True),
    ("smile", "slight smile", False),  # 語句そのもの
    ("girl spread arms", "girl spread arms.", True),  # 文末の . は外して比べる
    ("girl spread arms.", "girl spread arms", True),
    ("*girl spread arms*", "girl spread arms wildly.", True),  # * は何文字でも
    ("*hair", "black hair", True),
    ("*hair", "hair clip", False),
    ("a*c", "abc", True),
    ("a.c", "abc", False),  # * のほかの記号は文字のまま
])
def test_word_mark_patterns(pattern, phrase, expected):
    assert matches_pattern(pattern, phrase) is expected


def test_word_marks_of_a_row_look_at_the_key_in_sections_of_the_same_name():
    # 単語のマーク: 設定した語句が、A, B を除いた名前の段落のそのキー（キーなしは文）の語句に合えば付く
    marks = [{"section": "girl", "key": "looks", "phrase": "smile"}, None,
             {"section": "action", "key": "", "phrase": "*spread arms*"},
             {"section": "guy", "key": "looks", "phrase": "smile"},
             {"section": "girl", "key": "body", "phrase": "smile"}] + [None] * 3
    texts = {"girl A": "looks: standing, smile", "action": "girl spread arms wide.", "guy": "looks: sitting"}
    assert auto_marks_of(texts, marks) == [0, 2]


def test_word_marks_can_be_set_for_sections_without_keys(api, imgs):
    # action など確定タグの無い段落は、キーなし（空）で文に合わせる
    api.load(imgs)
    res = set_auto(api, 0, {"section": "action", "key": "", "phrase": "*spread arms*"})
    assert res["success"], res
    assert res["auto_marks"][0] == {"section": "action", "key": "", "phrase": "*spread arms*"}


ANY_SMILE = {"section": "any", "key": "", "phrase": "smile"}


def test_any_word_mark_hits_a_phrase_in_any_section_and_key():
    # 段落をanyにすると、その行のどの段落・どのキー（キーなしの文も）でも、合う語句があれば付く
    marks = [ANY_SMILE, {"section": "any", "key": "", "phrase": "*spread arms*"},
             {"section": "any", "key": "", "phrase": "classroom"}, {"section": "any", "key": "", "phrase": "frown"}]
    texts = {"picture": "place: classroom", "action": "girl spread arms wide.", "guy A": "looks: sitting, smile"}
    assert auto_marks_of(texts, marks) == [0, 1, 2]


def test_any_word_mark_is_set_without_a_key(api, imgs):
    # anyはキーを選ばない（どのキーも見る）ので、キーは空で持つ。anyという段落が無くても決められる
    api.load(imgs)
    res = set_auto(api, 0, {**ANY_SMILE, "key": "looks"})
    assert res["success"], res
    assert res["auto_marks"][0] == ANY_SMILE


def test_any_is_not_a_section_name(api, imgs):
    # anyは単語のマークの「どの段落でも」に使う名前なので、段落の名前にできない（足すのも、改名も）
    api.load(imgs)
    assert api.add_section("any")["success"] is False
    assert api.post("/rename_section", {"old": "guy", "new": "any"})["success"] is False


# ---- 行の①〜㉔を押す（その番号の語句を行に入れる） ----

SPREAD = {"section": "action", "key": "", "phrase": "*spread arms*"}


def put_word(api, rows, index):
    return api.post("/add_word_mark", {"rows": rows, "index": index})


def test_pressing_a_row_word_mark_puts_its_phrase_in_the_row(api, imgs):
    # 行の ① を押すと、① の語句をその段落のそのキーに足す（① が付く）。付いている行には何もしない。1行だけなら、その行の書き換え
    api.load(imgs)
    set_auto(api, 0, SMILE)
    a = api.row_index("a.png")
    api.write(a, "looks: long hair")
    res = put_word(api, [a], 0)
    assert res["success"] and res["phrase"] == "smile" and res["skipped"] == 0, res
    assert res["rows"][0]["texts"]["girl"] == "looks: long hair, smile"
    stamp = res["rows"][0]["edited_at"]
    res = put_word(api, [a], 0)
    assert res["skipped"] == 1 and res["rows"][0]["texts"]["girl"] == "looks: long hair, smile"
    assert res["rows"][0]["edited_at"] == stamp


def test_a_word_mark_with_a_star_puts_the_most_used_matching_sentence(api, imgs):
    # * を含む語句は、合う語句のうち使用回数が最も多いもの。キーなしは文の行として足す
    api.load(imgs)
    a, b, c = (api.row_index(n) for n in ("a.png", "b.png", "c.png"))
    api.write(b, "girl spread arms wildly", section="action")
    api.write(c, "girl spread arms wildly\ngirl spread arms", section="action")
    api.write(a, "girl sits", section="action")
    set_auto(api, 0, SPREAD)
    res = put_word(api, [a], 0)
    assert res["phrase"] == "girl spread arms wildly"
    assert res["rows"][0]["texts"]["action"] == "girl sits\ngirl spread arms wildly"


def test_a_tie_puts_the_phrase_that_comes_first_in_the_list(api, imgs):
    # 同数なら、候補の一覧で上（名前の順で先）のもの
    api.load(imgs)
    b, c = api.row_index("b.png"), api.row_index("c.png")
    api.write(b, "girl spread arms wide", section="action")
    api.write(c, "girl spread arms up", section="action")
    set_auto(api, 0, SPREAD)
    assert put_word(api, [api.row_index("a.png")], 0)["phrase"] == "girl spread arms up"


def test_a_word_mark_goes_to_the_section_with_input_in_each_row(api, imgs):
    # girl A・girl B があれば、その行で入力のある girl が1つならそれ、ほかは表で先の girl A。複数行は書き換えとして数えない
    api.load(imgs)
    api.add_section("girl")  # girl → girl A、足したのは girl B
    set_auto(api, 0, SMILE)
    a, b = api.row_index("a.png"), api.row_index("b.png")
    api.write(a, "looks: sitting", section="girl B")
    rows = {r["サムネイル"]: r for r in put_word(api, [a, b], 0)["rows"]}
    assert rows["a.png"]["texts"]["girl B"] == "looks: sitting, smile" and rows["a.png"]["texts"]["girl A"] == ""
    assert rows["b.png"]["texts"]["girl A"] == "looks: smile"
    assert rows["b.png"]["edited_at"] == ""


def test_a_word_mark_is_not_put_where_another_phrase_of_its_group_is(api, imgs):
    # 排他制限のグループの別の語句がある行には入れない（一括入力と同じ）。入れなかった行の数を返す
    api.load(imgs)
    a, b, c = (api.row_index(n) for n in ("a.png", "b.png", "c.png"))
    api.write(a, "looks: frown")
    api.write(c, "looks: smile")  # グループにできるのは使っている語句だけ
    assert api.post("/group_phrases", {"key": "looks", "phrases": ["smile", "frown"]})["success"]
    set_auto(api, 0, SMILE)
    res = put_word(api, [a, b], 0)
    assert res["skipped"] == 1
    rows = {r["サムネイル"]: r for r in res["rows"]}
    assert rows["a.png"]["texts"]["girl"] == "looks: frown" and rows["b.png"]["texts"]["girl"] == "looks: smile"


@pytest.mark.parametrize("index, mark, message", [
    (1, None, "語句"),  # 語句を決めていない番号
    (0, SPREAD, "合う語句"),  # * に合う語句がまだ無い
])
def test_a_word_mark_without_a_phrase_to_put_is_rejected(api, imgs, index, mark, message):
    api.load(imgs)
    if mark:
        set_auto(api, index, mark)
    res = put_word(api, [api.row_index("a.png")], index)
    assert res["success"] is False and message in res["message"]


def test_an_any_word_mark_is_not_put_in_rows(api, imgs):
    # anyは入れる段落が決まらないので、行の印を押しても語句を入れない（知らせるだけ）
    api.load(imgs)
    set_auto(api, 0, ANY_SMILE)
    res = put_word(api, [api.row_index("a.png")], 0)
    assert res["success"] is False and "入れる段落が決まらない" in res["message"]
    assert next(r for r in api.rows() if r["サムネイル"] == "a.png")["texts"]["girl"] == ""
