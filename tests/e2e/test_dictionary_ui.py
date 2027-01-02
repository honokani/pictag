"""共用辞書の画面（Playwright）。入力は映画の有名なシーン（tests/scenes.py）"""
import json
import re

import pytest

import app as pictag
from helpers import Api, phrase_op
from scenes import load_scenes

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = pytest.mark.e2e

COUPLES = ["titanic.png", "roman_holiday.png", "lalaland.png"]


@pytest.fixture
def movies(tool, tmp_path):
    """3つの場面を入力して保存したプロジェクト movies"""
    api = Api(pictag.app.test_client())
    load_scenes(api, tmp_path / "imgs" / "movies", COUPLES)
    api.save()
    return api


# ---- 画面操作のヘルパー ----

def open_movies(page):
    page.goto(page.base_url)
    page.select_option("#projectSelect", "movies")
    expect(page.locator("#gridBody tr")).to_have_count(3)


def show_dictionary(page):
    page.click('.tab[data-view="dictionary"]')
    expect(page.locator("#dictView")).to_be_visible()


def show_images(page):
    page.click('.tab[data-view="images"]')
    expect(page.locator("#imagesView")).to_be_visible()


def dict_row(page, key, text):
    return page.locator(f'#dictBody tr[data-key="{key}"][data-text="{text}"]')


def cell(page, name, section="girl"):
    return page.locator(f'#gridBody tr[data-name="{name}"] td.cell[data-section="{section}"]')


def looks_field(page, name, section="girl"):
    """開いた入力欄の looks の欄"""
    return cell(page, name, section).locator('textarea[data-key="looks"]')


def line_of(page, name, key, section="girl"):
    return cell(page, name, section).locator(".ln", has_text=f"{key}:")


def select_row(page, name, modifiers=()):
    """行のサムネイルの数字を押して、その行を選ぶ（Controlで足す）"""
    page.locator(f'#gridBody tr[data-name="{name}"] td.thumb .tokens').click(modifiers=list(modifiers))


def hold(page, button):
    button.hover()
    page.mouse.down()
    page.wait_for_timeout(1300)
    page.mouse.up()


def group_postures(page):
    """共用辞書の画面で looks の standing と sitting に kind .posture（前後の決まりなし・排他制限）を付与して、画像の画面へ戻る"""
    show_dictionary(page)
    page.fill("#dictFilter", ".looks")
    dict_row(page, "looks", "standing").locator(".dict-phrase").click()
    dict_row(page, "looks", "sitting").locator(".dict-phrase").click(modifiers=["Control"])
    page.click("#dictGroupButton")
    page.fill("#groupName", "posture")
    page.check('#groupDialog input[name="groupAffix"][value=""]')
    page.click('#groupDialog button[value="ok"]')
    expect(dict_row(page, "looks", "standing").locator(".group-badge")).to_have_text(".posture")
    expect(dict_row(page, "looks", "sitting").locator(".group-badge")).to_have_text(".posture")
    show_images(page)


# ---- テスト ----

def test_tab_switches_between_images_and_dictionary(page, movies):
    open_movies(page)
    show_dictionary(page)
    expect(page.locator("#imagesView")).to_be_hidden()
    expect(page.locator("#tools")).to_be_hidden()

    standing = dict_row(page, "looks", "standing")  # 段落をまたいで1行
    expect(standing.locator(".dict-sections")).to_have_text("girl, guy")
    expect(standing.locator(".num")).to_have_text("4（0）")  # 開いているプロジェクトの回数（ほかのプロジェクトの回数）
    expect(standing.locator(".dict-shared")).to_have_text("")
    expect(dict_row(page, "", "spread")).to_have_attribute("data-kind", "word")

    show_images(page)
    expect(page.locator("#dictView")).to_be_hidden()
    expect(page.locator("#tools")).to_be_visible()


def test_filter_by_text_key_and_shared(page, movies):
    open_movies(page)
    show_dictionary(page)
    page.fill("#dictFilter", "stand")
    expect(page.locator("#dictBody tr")).to_have_count(1)

    page.fill("#dictFilter", "")
    page.fill("#dictFilter", ".vibes")
    expect(page.locator("#dictBody .dict-phrase")).to_have_text(["carefree", "cheerful", "dreamy", "romantic", "windy"])
    page.select_option("#dictShared", "in")
    expect(page.locator("#dictBody tr")).to_have_count(0)
    expect(page.locator("#dictEmpty")).to_be_visible()


def test_search_button_and_enter_narrow_to_rows_with_the_words_as_typed(page, movies):
    # 打っている間は、あいまいに合う行（fzf のよう）。「対象を表示」の右の「検索」か Enter で、打った語がそのまま入っている行だけ
    # （大文字と小文字は区別しない。「以外を表示」なら入っていない行）。また打つと、あいまいに戻る
    open_movies(page)
    show_dictionary(page)
    rows = page.locator("#dictBody tr")
    expect(rows.first).to_be_visible()
    total = rows.count()
    xs = [page.locator(s).bounding_box()["x"]
          for s in ("#dictResetButton", "#dictFilter", "#dictFilterMode", "#dictSearchButton", "#dictShared")]
    assert xs == sorted(xs)  # 左から リセット・検索の欄・対象を表示・検索・共用辞書

    page.fill("#dictFilter", "SS")
    fuzzy = rows.count()
    assert fuzzy > 2  # standing（.looks の s）など
    page.click("#dictSearchButton")
    expect(page.locator("#dictBody .dict-phrase")).to_have_text(["long dress", "yellow dress"])
    page.select_option("#dictFilterMode", "out")
    expect(rows).to_have_count(total - 2)
    page.select_option("#dictFilterMode", "in")

    page.fill("#dictFilter", "ss")
    expect(rows).to_have_count(fuzzy)
    page.press("#dictFilter", "Enter")
    expect(page.locator("#dictBody .dict-phrase")).to_have_text(["long dress", "yellow dress"])


def test_a_word_that_starts_with_a_dot_looks_only_at_kind_names(page, movies):
    # 「.」で始まる語は、kind（キーを含む）の名前とだけ比べる（語句の中の「.」とは比べない）。「.」の無い語は、語句と kind の名前の両方
    movies.write(movies.row_index("titanic.png"), "girl waves. guy smiles.", section="action")
    movies.save()
    open_movies(page)
    show_dictionary(page)
    expect(dict_row(page, "", "girl waves. guy smiles.")).to_be_visible()  # 辞書を読むまで待つ
    page.fill("#dictFilter", ".smiles")
    expect(page.locator("#dictBody tr")).to_have_count(0)
    page.fill("#dictFilter", ".action smiles")
    expect(page.locator("#dictBody .dict-phrase")).to_have_text(["girl waves. guy smiles."])


def test_reset_puts_the_search_the_mode_and_the_shared_filter_back(page, movies):
    # 検索の欄の左の「リセット」: 検索の文字を消し、「対象を表示」と「共用辞書: すべて」に戻す
    open_movies(page)
    show_dictionary(page)
    rows = page.locator("#dictBody tr")
    expect(rows.first).to_be_visible()
    total = rows.count()
    page.fill("#dictFilter", "stand")
    page.select_option("#dictFilterMode", "out")
    page.select_option("#dictShared", "in")
    expect(rows).to_have_count(0)
    page.click("#dictResetButton")
    expect(page.locator("#dictFilter")).to_have_value("")
    expect(page.locator("#dictFilterMode")).to_have_value("in")
    expect(page.locator("#dictShared")).to_have_value("")
    expect(rows).to_have_count(total)


def test_register_selected_rows_and_unregister_with_a_long_press(page, movies):
    open_movies(page)
    show_dictionary(page)
    page.fill("#dictFilter", "stand")
    dict_row(page, "looks", "standing").locator(".dict-phrase").click()
    expect(page.locator("#dictSelInfo")).to_have_text("選択 1 件")
    page.click("#dictRegisterButton")
    expect(dict_row(page, "looks", "standing").locator(".shared-mark")).to_be_visible()
    expect(page.locator("#status")).to_have_text("1 件を共用辞書に入れました")

    unregister = page.locator("#dictUnregisterButton")
    unregister.click()  # 短く押しただけでは消えない
    expect(page.locator("#status")).to_have_text("0.7秒長押しすると、選んだ語句を共用辞書から消します")
    expect(dict_row(page, "looks", "standing").locator(".shared-mark")).to_be_visible()
    hold(page, unregister)
    expect(page.locator("#status")).to_have_text("1 件を共用辞書から消しました（入力はそのまま）")
    expect(dict_row(page, "looks", "standing").locator(".shared-mark")).to_have_count(0)
    expect(dict_row(page, "looks", "standing").locator(".num")).to_have_text("4（0）")  # 使っているので一覧に残る


def test_reset_the_shared_dictionary_with_a_long_press(page, movies, tool, base_dir):
    # 辞書を初期化（帯の右端。0.7秒長押し）: 共用辞書を既定に戻す（入力はそのまま。前の共用辞書はshared.json.bak）。girlの並びが
    # face だったころの共用辞書も、既定の並び（head）に戻り、表の空の欄にも出る
    assert movies.post("/register_entries", {"phrases": [{"key": "looks", "phrase": "standing"}], "words": []})["success"]
    tool.shared = {**tool.shared, "templates": {**tool.shared["templates"], "girl": ["looks", "face", "clothes", "body"]}}
    tool.save_shared()
    open_movies(page)
    expect(cell(page, "titanic.png").locator(".ln.empty")).to_have_text(["face:", "body:"])
    show_dictionary(page)
    page.fill("#dictFilter", "stand")
    expect(dict_row(page, "looks", "standing").locator(".shared-mark")).to_be_visible()

    reset = page.locator("#dictInitButton")
    expect(reset).to_have_text("辞書を初期化")
    reset.click()  # 短く押しただけでは消えない
    expect(page.locator("#status")).to_have_text("0.7秒長押しすると、共用辞書を初期化します（入力はそのまま）")
    expect(dict_row(page, "looks", "standing").locator(".shared-mark")).to_be_visible()
    hold(page, reset)
    expect(page.locator("#status")).to_have_text(
        "共用辞書を初期化しました（入力はそのまま。前の共用辞書は shared.json.bak に控えました）")
    expect(dict_row(page, "looks", "standing").locator(".shared-mark")).to_have_count(0)
    expect(dict_row(page, "looks", "standing")).to_have_count(1)  # 使っているので一覧に残る
    assert (base_dir / "data_work" / "shared.json.bak").exists()
    show_images(page)
    expect(cell(page, "titanic.png").locator(".ln.empty")).to_have_text(["body:"])


def test_add_a_new_phrase_by_hand(page, movies):
    open_movies(page)
    show_dictionary(page)
    page.select_option("#dictAddSection", "girl")
    page.select_option("#dictAddKey", "looks")
    page.fill("#dictAddText", "kneeling")
    page.click("#dictAddForm button[type=submit]")
    kneeling = dict_row(page, "looks", "kneeling")
    expect(kneeling.locator(".num")).to_have_text("0（0）")
    expect(kneeling.locator(".shared-mark")).to_be_visible()
    expect(page.locator("#dictAddText")).to_have_value("")


def test_dictionary_works_before_opening_a_project(page):
    page.goto(page.base_url)
    show_dictionary(page)
    expect(page.locator("#dictEmpty")).to_be_visible()
    page.select_option("#dictAddSection", "picture")
    page.select_option("#dictAddKey", "place")
    page.fill("#dictAddText", "ship bow")
    page.click("#dictAddForm button[type=submit]")
    expect(dict_row(page, "place", "ship bow").locator(".shared-mark")).to_be_visible()


def test_count_shows_this_project_and_the_other_projects(page, movies, tmp_path):
    # 回数: プロジェクトを開いているときは「開いているプロジェクトの回数（ほかのプロジェクトの回数）」（候補と同じ書き方）
    other = Api(pictag.app.test_client())
    load_scenes(other, tmp_path / "imgs" / "others", ["titanic.png"])
    other.save()
    open_movies(page)
    show_dictionary(page)
    expect(dict_row(page, "looks", "standing").locator(".num")).to_have_text("4（2）")
    expect(dict_row(page, "looks", "sitting").locator(".num")).to_have_text("2（0）")
    expect(dict_row(page, "", "spread").locator(".num")).to_have_text("1（1）")  # キーなしの文の単語も


def test_count_before_opening_a_project_is_the_total(page, movies):
    # プロジェクトを開く前は、今までどおり全部のプロジェクトの回数だけ
    page.goto(page.base_url)
    show_dictionary(page)
    expect(dict_row(page, "looks", "standing").locator(".num")).to_have_text("4")


def test_rename_replaces_the_inputs_of_the_open_project(page, movies):
    open_movies(page)
    show_dictionary(page)
    dict_row(page, "clothes", "cardigan").locator(".dict-rename").click()
    editor = page.locator("#dictBody .rename-input")
    editor.fill("shawl")
    editor.press("Enter")
    expect(dict_row(page, "clothes", "shawl").locator(".num")).to_have_text("1（0）")
    expect(dict_row(page, "clothes", "cardigan")).to_have_count(0)
    expect(page.locator("#status")).to_have_text(
        "「cardigan」を「shawl」にしました（開いているプロジェクトの 1 行を置き換えました。保存はまだです）")

    show_images(page)
    expect(line_of(page, "titanic.png", "clothes")).to_have_text("clothes: long dress, shawl")
    expect(page.locator("#saveButton")).to_have_text("保存 *")


def test_rename_is_cancelled_by_escape(page, movies):
    open_movies(page)
    show_dictionary(page)
    dict_row(page, "clothes", "cardigan").locator(".dict-rename").click()
    editor = page.locator("#dictBody .rename-input")
    editor.fill("shawl")
    editor.press("Escape")
    expect(page.locator("#dictBody .rename-input")).to_have_count(0)
    expect(dict_row(page, "clothes", "cardigan")).to_have_count(1)
    expect(page.locator("#saveButton")).to_have_text("保存")


def test_dictionary_fields_take_english_only(page, movies):
    # 共用辞書に入る欄（足す語句・改名）も英字だけ（全角は半角に、日本語は消す）
    open_movies(page)
    show_dictionary(page)
    page.locator("#dictAddText").fill("ｓｈａｗｌ肩掛け")
    expect(page.locator("#dictAddText")).to_have_value("shawl")
    dict_row(page, "clothes", "cardigan").locator(".dict-rename").click()
    editor = page.locator("#dictBody .rename-input")
    editor.fill("ｓｈａｗｌ")
    expect(editor).to_have_value("shawl")


def test_selected_phrase_can_be_replaced_by_a_mate_of_its_group(page, movies):
    # 範囲を選んで候補を選ぶと置き換える。選んだ語句は無くなるものとして見るので、同じグループの語句も候補に出る
    open_movies(page)
    group_postures(page)
    cell(page, "roman_holiday.png").click()
    editor = looks_field(page, "roman_holiday.png")
    start = editor.input_value().index("sitting")
    editor.focus()
    editor.evaluate(f"el => el.setSelectionRange({start}, {start})")
    for _ in "sitting":
        editor.press("Shift+ArrowRight")  # sitting を選ぶ
    standing = page.locator("#suggestions:visible li", has_text="standing")
    expect(standing).to_be_visible()
    standing.click()
    assert editor.input_value() == "standing, smile"


def test_group_hides_mates_from_suggestions_and_marks_conflicts(page, movies):
    open_movies(page)
    group_postures(page)

    # roman_holiday の girl は sitting。同じグループの standing は looks の候補に出ない
    cell(page, "roman_holiday.png").click()
    editor = looks_field(page, "roman_holiday.png")
    editor.focus()
    editor.evaluate("el => el.setSelectionRange(el.value.length, el.value.length)")
    page.keyboard.type(", ")
    expect(page.locator("#suggestions li").first).to_be_visible()
    texts = page.locator("#suggestions li").all_inner_texts()
    assert not any(t.startswith("standing") for t in texts), texts
    assert any(t.startswith("dancing") for t in texts), texts
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")

    # 排他制限の kind の語句が2つある行には ⚠（kind の語句を title に出す）
    cell(page, "lalaland.png").click()
    lalaland = looks_field(page, "lalaland.png")
    lalaland.fill("standing, sitting, dancing")
    lalaland.evaluate("el => el.blur()")
    conflict = cell(page, "lalaland.png").locator(".ln.conflict")
    expect(conflict).to_have_text("looks: standing, sitting, dancing")
    expect(conflict).to_have_attribute("title", "kind .posture（排他制限）: sitting / standing")  # 一覧の並び（abc 順）
    expect(page.locator("#gridBody .ln.conflict")).to_have_count(1)


def test_head_rows_come_right_after_looks_rows(page, movies):
    # 確定タグのキーの並び（picture → 人物）。girl だけにある head は、girl の組の並びどおり looks の次
    open_movies(page)
    show_dictionary(page)
    expect(dict_row(page, "head", "red/long hair")).to_have_count(1)
    keys = page.locator("#dictBody tr").evaluate_all("rows => [...new Set(rows.map(r => r.dataset.key))]")
    assert keys.index("head") == keys.index("looks") + 1 and keys.index("clothes") == keys.index("head") + 1


def test_naming_a_kind_with_a_suffix_takes_in_phrases_that_end_with_it(page, movies):
    # kind を付与すると窓が出る（やめると付与しない。名前は必ず要る）。suffix の「 face」なら印は「._ face」で、
    # 「 face」で終わる語句（crying face）もいつも仲間。印をダブルクリックすると名前などを変えられる（名前は外せない）
    for name, text in [("titanic.png", "face: smiling face, crying face"), ("roman_holiday.png", "face: surprised face")]:
        movies.write(movies.row_index(name), text)
    movies.save()
    open_movies(page)
    show_dictionary(page)
    page.fill("#dictFilter", ".face")
    dict_row(page, "face", "smiling face").locator(".dict-phrase").click()
    dict_row(page, "face", "surprised face").locator(".dict-phrase").click(modifiers=["Control"])
    page.click("#dictGroupButton")
    page.click('#groupDialog button[value="cancel"]')
    expect(page.locator("#dictBody .group-badge")).to_have_count(0)
    page.click("#dictGroupButton")
    page.click('#groupDialog button[value="ok"]')  # 名前が空
    expect(page.locator("#status")).to_have_text("kind の名前を入れてください")
    expect(page.locator("#dictBody .group-badge")).to_have_count(0)

    page.click("#dictGroupButton")
    expect(page.locator('#groupDialog input[value="suffix"]')).to_be_checked()  # 初めは suffix
    page.fill("#groupName", " face")
    page.click('#groupDialog button[value="ok"]')
    for text in ["smiling face", "surprised face", "crying face"]:
        expect(dict_row(page, "face", text).locator(".group-badge")).to_have_text("._ face")

    show_images(page)
    expect(cell(page, "titanic.png").locator(".ln.conflict")).to_have_attribute(
        "title", "kind ._ face（「 face」で終わる語句も。排他制限）: smiling face / surprised face")

    show_dictionary(page)
    dict_row(page, "face", "crying face").locator(".group-badge").dblclick()
    expect(page.locator("#groupName")).to_have_value(" face")
    page.fill("#groupName", "expression")
    page.check('#groupDialog input[name="groupAffix"][value=""]')
    page.click('#groupDialog button[value="ok"]')
    expect(dict_row(page, "face", "smiling face").locator(".group-badge")).to_have_text(".expression")
    expect(dict_row(page, "face", "crying face").locator(".group-badge")).to_have_count(0)  # 決まりが無くなれば仲間でない


def test_dictionary_table_takes_the_left_40_percent_and_the_right_shows_images_a_row_and_kinds(page, movies):
    # 表は左 40%（改名の列の右端が境目。語句の列が残りの幅、段落は 60px でキーの左、ほかの列は中身の幅）。
    # 右 60% の上に画像、真ん中に画像の画面の行（簡易表示）、下に kind。
    # 見出しは「段落」「回数▲▼（▲▼）」「辞書」、kind はキーと語句の間。action だけで使うキーなしの文は、キーの列に action と出す。
    # 回数（4（0）など）は折り返さない
    page.set_viewport_size({"width": 1800, "height": 800})
    open_movies(page)
    show_dictionary(page)
    expect(page.locator("#dictBody .dict-key", has_text="action").first).to_be_visible()  # 行を描くまで待つ
    expect(page.locator("#dictBody .dict-key", has_text="（キーなし）")).to_have_count(0)
    heads = page.locator("#dictGrid thead th")
    expect(heads).to_have_text(["", "段落", "キー▲▼", "kind▲▼", "語句▲▼", "回数▲▼（▲▼）", "辞書", ""])
    expect(page.locator("#dictBody tr").first.locator("td").nth(1)).to_have_class("dict-sections")  # 行の中も同じ並び
    widths = heads.evaluate_all("ths => ths.map(th => th.getBoundingClientRect().width)")
    assert widths[0] <= 30 and abs(widths[1] - 60) <= 1  # チェックが入る分だけ / 段落は 60px
    assert widths[2] <= 130 and widths[3] <= 110 and widths[4] == max(widths)  # キーと kind は中身の幅、語句の列が残りの幅
    assert widths[5] <= 130 and widths[6] <= 50 and widths[7] <= 64  # 回数（見出しの ▲▼（▲▼））、「辞書」と、改名のボタンが入る幅
    assert page.locator("#dictBody td.num").evaluate_all("""tds => tds.every(td => {
        const range = document.createRange(); range.selectNodeContents(td); return range.getClientRects().length === 1; })""")
    rename = heads.nth(7).bounding_box()
    assert abs(rename["x"] + rename["width"] - 720) <= 20  # 境目（左の縦のスクロールバーの分だけ手前）
    images, shown, kinds = (page.locator(s).bounding_box() for s in ("#dictImages", "#dictRowView", "#dictKinds"))
    assert all(abs(box["x"] - 720) <= 2 for box in (images, shown, kinds))
    assert images["y"] < shown["y"] < kinds["y"]  # 右の上・真ん中・下


def test_choosing_a_phrase_shows_its_images_and_a_click_shows_the_row_of_the_image(page, movies):
    # 語句の行を選ぶと、開いているプロジェクトでその語句を使っている画像を右上に出す（最後に選んだ行の画像）。
    # 画像をクリックすると、右上と右下の間に、画像の画面のその行のサムネイルと段落の欄をそのまま出す（トークン数・🔄🎲📝🪙・マーク・右端の列は
    # 出さない。別の語句を選んでも残す）。
    # 画像のダブルクリックか、出した行のサムネイルの下の jump で、画像の画面のその行へ
    open_movies(page)
    show_dictionary(page)
    page.fill("#dictFilter", ".looks")
    thumbs = page.locator("#dictImageList .dict-thumb")
    expect(thumbs).to_have_count(0)
    dict_row(page, "looks", "smile").locator(".dict-phrase").click()
    expect(thumbs).to_have_count(2)
    assert sorted(thumbs.evaluate_all("els => els.map(e => e.title)")) == ["roman_holiday.png", "titanic.png"]
    dict_row(page, "looks", "dancing").locator(".dict-phrase").click(modifiers=["Control"])
    expect(thumbs).to_have_count(1)  # 最後に選んだ行（dancing）の画像
    dict_row(page, "looks", "smile").locator(".dict-phrase").click()  # 選んである行: 選択はそのままで、画像はその行の
    expect(thumbs).to_have_count(2)
    expect(page.locator("#dictBody tr.selected")).to_have_count(2)

    view = page.locator("#dictRowView")
    page.locator('#dictImageList .dict-thumb[title="roman_holiday.png"]').click()
    expect(page.locator("#dictView")).to_be_visible()  # クリックでは画面を変えない
    shown = view.locator('tbody tr[data-name="roman_holiday.png"]')
    expect(shown.locator('td.cell[data-section="girl"]')).to_contain_text("looks: sitting, smile")
    expect(view.locator("thead th")).to_have_count(5)  # サムネイルと、段落4つ
    expect(view.locator("thead th")).to_contain_text(["サムネイル", "picture", "action", "girl", "guy"])
    expect(shown.locator("td")).to_have_count(5)
    expect(view.locator("td.marks, td.hint, th.hint-head, .thumb-line")).to_have_count(0)  # 上の1行（トークン数と🔄🎲📝🪙）・マーク・右端の列は出さない

    dict_row(page, "looks", "dancing").locator(".dict-phrase").click()  # 別の語句を選んでも残す
    expect(thumbs).to_have_count(1)
    expect(shown).to_be_visible()
    shown.locator("td.thumb button", has_text="jump").click()  # 出した行のサムネイルの下の jump → 画像の画面のその行へ
    expect(page.locator("#imagesView")).to_be_visible()
    expect(page.locator('#gridBody tr[data-name="roman_holiday.png"]')).to_be_in_viewport()
    widths = lambda scope: page.locator(f'{scope} tr[data-name="roman_holiday.png"] td').evaluate_all(
        "tds => tds.map(td => [td.className, Math.round(td.getBoundingClientRect().width)])")
    in_grid = [w for w in widths("#gridBody") if w[0].split()[0] in ("thumb", "cell")]

    show_dictionary(page)
    assert widths("#dictRowView tbody") == in_grid  # 列の幅も画像の画面と同じ
    page.locator('#dictImageList .dict-thumb[title="lalaland.png"]').dblclick()  # 一覧のダブルクリックでも
    expect(page.locator("#imagesView")).to_be_visible()
    expect(page.locator('#gridBody tr[data-name="lalaland.png"]')).to_be_in_viewport()


ROW_NOTE = "右上の画像をクリックすると、画像の画面のその行（サムネイルと段落の欄）をここに出します"


def show_row_of(page, name):
    """共用辞書の画面で looks の smile を選び、右上の画像 name をクリックして簡易表示に出す"""
    page.fill("#dictFilter", ".looks")
    dict_row(page, "looks", "smile").locator(".dict-phrase").click()
    page.locator(f'#dictImageList .dict-thumb[title="{name}"]').click()
    expect(page.locator(f'#dictRowView tbody tr[data-name="{name}"]')).to_be_visible()


def test_the_row_view_has_jump_and_close_under_the_thumbnail(page, movies):
    # 簡易表示は、出しているときは上の行（ファイル名と説明）を出さない。サムネイルの下に「jump」「閉じる」。
    # jump で画像の画面のその行へ、閉じるで簡易表示を消す（何も出していないときの説明に戻る）
    open_movies(page)
    show_dictionary(page)
    note = page.locator("#dictRowNote")
    expect(note).to_have_text(ROW_NOTE)
    show_row_of(page, "roman_holiday.png")
    expect(note).to_be_hidden()
    thumb = page.locator("#dictRowView td.thumb")
    expect(thumb.locator("button")).to_have_text(["jump", "閉じる"])
    image = thumb.locator("img").bounding_box()
    assert all(button.bounding_box()["y"] >= image["y"] + image["height"] for button in thumb.locator("button").all())
    thumb.locator("button", has_text="閉じる").click()
    expect(page.locator("#dictRowTable")).to_be_hidden()
    expect(note).to_have_text(ROW_NOTE)
    page.locator('#dictImageList .dict-thumb[title="titanic.png"]').click()
    thumb.locator("button", has_text="jump").click()
    expect(page.locator("#imagesView")).to_be_visible()
    expect(page.locator('#gridBody tr[data-name="titanic.png"]')).to_be_in_viewport()


def topmost_is_in(page, at, inside):
    """at の真ん中で一番上に見えている要素が、inside の中か"""
    return page.evaluate("""([at, inside]) => { const r = document.querySelector(at).getBoundingClientRect();
        return document.querySelector(inside).contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }""",
                         [at, inside])


def test_the_thumbnail_of_the_row_view_shows_a_big_image_over_the_left_table_only(page, movies):
    # 簡易表示のサムネイルを押すと、元の画像を左の表の場所だけに大きく重ねる（右側は隠さない）。右上で別の画像を押すと、その画像に
    # 変わる。大きい画像のクリック・Esc・サムネイルをもう一度押す・閉じる・jump で閉じる
    open_movies(page)
    show_dictionary(page)
    show_row_of(page, "roman_holiday.png")
    big, thumb = page.locator("#dictBigImage"), page.locator("#dictRowView td.thumb")
    expect(big).to_be_hidden()
    thumb.locator("img").click()
    expect(big).to_be_visible()
    expect(big.locator("img")).to_have_attribute("src", "/image/roman_holiday.png")
    box, left = big.bounding_box(), page.locator("#dictLeft").bounding_box()
    assert all(abs(box[k] - left[k]) <= 1 for k in ("x", "y", "width", "height"))
    assert topmost_is_in(page, "#dictGrid thead", "#dictBigImage")  # 表の見出しより上
    assert topmost_is_in(page, "#dictRowView", "#dictRight") and topmost_is_in(page, "#dictKinds", "#dictRight")

    page.locator('#dictImageList .dict-thumb[title="titanic.png"]').click()  # 右上で別の画像 → 大きい画像もその画像
    expect(big.locator("img")).to_have_attribute("src", "/image/titanic.png")
    big.click()
    expect(big).to_be_hidden()
    thumb.locator("img").click()
    expect(big).to_be_visible()
    page.keyboard.press("Escape")
    expect(big).to_be_hidden()
    thumb.locator("img").click()
    expect(big).to_be_visible()
    thumb.locator("img").click()  # もう一度押すと閉じる
    expect(big).to_be_hidden()
    thumb.locator("img").click()
    thumb.locator("button", has_text="閉じる").click()
    expect(big).to_be_hidden()
    page.locator('#dictImageList .dict-thumb[title="titanic.png"]').click()
    thumb.locator("img").click()
    thumb.locator("button", has_text="jump").click()
    expect(page.locator("#imagesView")).to_be_visible()
    show_dictionary(page)
    expect(big).to_be_hidden()


def test_the_kind_list_colors_the_phrases_that_follow_the_rule(page, movies):
    # 右下の kind の仲間の語句: suffix・prefix の決まりに合う語句（closed eyes）には色を付け、合わないが付与した語句（wink eye）は今のまま
    movies.write(movies.row_index("titanic.png"), "face: closed eyes, wink eye")
    movies.save()
    open_movies(page)
    show_dictionary(page)
    page.fill("#dictFilter", ".face")
    dict_row(page, "face", "closed eyes").locator(".dict-phrase").click()
    dict_row(page, "face", "wink eye").locator(".dict-phrase").click(modifiers=["Control"])
    page.click("#dictGroupButton")
    page.fill("#groupName", " eyes")  # suffix（初め）
    page.click('#groupDialog button[value="ok"]')
    members = page.locator("#dictKindList .dict-kind").first.locator(".kind-member")
    expect(members).to_have_text(["closed eyes", "wink eye"])
    expect(members.first).to_have_class(re.compile(r"\brule\b"))
    expect(members.nth(1)).not_to_have_class(re.compile(r"\brule\b"))
    colors = members.evaluate_all("els => els.map(e => getComputedStyle(e).backgroundColor)")
    assert colors[0] != colors[1]


def test_a_kind_for_phrases_taken_in_by_a_rule_takes_them_out_of_that_kind(page, movies):
    # 前後の決まりで入っているだけの語句を選んで「kindを付与する」と、窓が出る。名前を付けると、その kind の一覧に入り、
    # 一覧はほかの kind の決まりより先なので、._eyes から外れる。色（._eyes）と状態（.eye state）はぶつからず、色どうしはぶつかる。
    # .eye state の語句と一緒に選ぶと、窓を出さずに .eye state に移る（2つの kind を1つにまとめない）
    for name, text in [("titanic.png", "face: brown eyes, closed eyes"), ("roman_holiday.png", "face: blue eyes, open eyes"),
                       ("lalaland.png", "face: brown eyes, blue eyes, half closed eyes")]:
        movies.write(movies.row_index(name), text)
    movies.save()
    open_movies(page)
    show_dictionary(page)
    page.fill("#dictFilter", ".face")
    dict_row(page, "face", "brown eyes").locator(".dict-phrase").click()
    page.click("#dictGroupButton")
    page.fill("#groupName", "eyes")  # suffix（初め）
    page.click('#groupDialog button[value="ok"]')
    for text in ["brown eyes", "blue eyes", "closed eyes", "open eyes"]:
        expect(dict_row(page, "face", text).locator(".group-badge")).to_have_text("._eyes")

    dict_row(page, "face", "closed eyes").locator(".dict-phrase").click()
    dict_row(page, "face", "open eyes").locator(".dict-phrase").click(modifiers=["Control"])
    page.click("#dictGroupButton")
    expect(page.locator("#groupDialog")).to_be_visible()  # 決まりで入っているだけなので、今ある kind に足さずに窓を出す
    page.fill("#groupName", "eye state")
    page.check('#groupDialog input[name="groupAffix"][value=""]')
    page.click('#groupDialog button[value="ok"]')
    for text in ["closed eyes", "open eyes"]:
        expect(dict_row(page, "face", text).locator(".group-badge")).to_have_text(".eye state")
    for text in ["brown eyes", "blue eyes"]:
        expect(dict_row(page, "face", text).locator(".group-badge")).to_have_text("._eyes")
    kinds = page.locator("#dictKindList .dict-kind")
    eye_colors = kinds.nth(0).locator(".kind-member")
    expect(eye_colors.filter(has_text=re.compile(r"^closed eyes$"))).to_have_count(0)  # ._eyes の仲間から外れる
    expect(eye_colors.filter(has_text=re.compile(r"^half closed eyes$"))).to_have_count(1)
    expect(kinds.nth(1).locator(".kind-member")).to_have_text(["closed eyes", "open eyes"])

    dict_row(page, "face", "open eyes").locator(".dict-phrase").click()
    dict_row(page, "face", "half closed eyes").locator(".dict-phrase").click(modifiers=["Control"])
    page.click("#dictGroupButton")
    expect(dict_row(page, "face", "half closed eyes").locator(".group-badge")).to_have_text(".eye state")
    expect(page.locator("#groupDialog")).to_be_hidden()
    expect(dict_row(page, "face", "brown eyes").locator(".group-badge")).to_have_text("._eyes")
    expect(eye_colors.filter(has_text=re.compile(r"^half closed eyes$"))).to_have_count(0)
    expect(kinds.nth(1).locator(".kind-member")).to_have_text(["closed eyes", "open eyes", "half closed eyes"])

    show_images(page)
    expect(cell(page, "titanic.png").locator(".ln.conflict")).to_have_count(0)
    expect(cell(page, "roman_holiday.png").locator(".ln.conflict")).to_have_count(0)
    expect(cell(page, "lalaland.png").locator(".ln.conflict")).to_have_attribute("title", re.compile(r"^kind \._eyes"))


def test_the_kind_list_turns_the_exclusive_restriction_on_and_off(page, movies):
    # 右下の kind の一覧の「排他制限」のチェックで、その kind の排他制限を付け外しする（名前と前後の決まりはそのまま）
    open_movies(page)
    group_postures(page)
    show_dictionary(page)
    check = page.locator("#dictKindList .dict-kind").first.locator("input.kind-exclusive")
    badge = dict_row(page, "looks", "standing").locator(".group-badge")
    expect(check).to_be_checked()
    expect(badge).to_have_attribute("title", re.compile("（排他制限）"))
    check.uncheck()
    expect(page.locator("#status")).to_have_text("kind .posture の排他制限を外しました")
    expect(badge).not_to_have_attribute("title", re.compile("排他制限"))
    expect(badge).to_have_text(".posture")
    expect(check).not_to_be_checked()
    check.check()
    expect(page.locator("#status")).to_have_text("kind .posture に排他制限を付けました")
    expect(badge).to_have_attribute("title", re.compile("（排他制限）"))


def test_the_kind_list_deletes_a_kind_with_a_long_press(page, movies):
    # 右下のkindの「消す」: 短く押すと説明だけ、0.7秒長押しでkindを消す（語句は表と入力にそのまま）
    open_movies(page)
    group_postures(page)
    show_dictionary(page)
    delete = page.locator("#dictKindList .dict-kind").first.locator(".kind-delete")
    delete.click()
    expect(page.locator("#status")).to_have_text("0.7秒長押しすると、このkindを消します（語句はそのまま）")
    expect(page.locator("#dictKindList .dict-kind")).to_have_count(1)
    hold(page, delete)
    expect(page.locator("#status")).to_have_text("kind .posture を消しました（語句はそのまま）")
    expect(page.locator("#dictKindList .dict-kind")).to_have_count(0)
    expect(dict_row(page, "looks", "standing").locator(".group-badge")).to_have_count(0)
    show_images(page)
    expect(line_of(page, "titanic.png", "looks")).to_have_text("looks: standing, smile")


def test_the_kind_name_field_suggests_kind_names_and_tags(page, movies):
    # kind の窓の名前の欄: ダブルクリックで過去タグ（今ある kind の名前を先に、後ろに辞書の語句と単語）を出し、打つと fzf のように絞る。
    # 候補は欄の右に出す（欄の下の選択を覆わない）。Enter で入れるのは、ダブルクリックで出した一覧か ↑↓ で選んだとき（クリックでも入る）。
    # 打った名前のままの Enter は窓の「決める」。kind は印の形で見せ、名前だけを入れる。Esc は候補だけを閉じる（窓は閉じない）。
    # 今ある kind を選ぶと、その kind の前後の決まり（suffix など）と排他制限も窓に入る（辞書のタグを選んだときは、窓の設定はそのまま）
    open_movies(page)
    group_postures(page)
    show_dictionary(page)
    page.fill("#dictFilter", ".clothes")
    dict_row(page, "clothes", "long dress").locator(".dict-phrase").click()
    page.click("#dictGroupButton")
    name = page.locator("#groupName")
    items = page.locator("#groupDialog .suggestions li")
    expect(page.locator('#groupDialog input[name="groupAffix"][value="suffix"]')).to_be_checked()  # 初めは suffix
    page.uncheck("#groupExclusive")
    name.dblclick()
    expect(items.first).to_have_text(".posture")  # kind の名前が先
    assert items.count() > 1  # 後ろに辞書のタグ
    box, field = page.locator("#groupDialog .suggestions").bounding_box(), name.bounding_box()
    assert box["x"] >= field["x"] + field["width"] and abs(box["y"] - field["y"]) <= 1  # 欄の右
    page.keyboard.press("Enter")
    expect(name).to_have_value("posture")
    expect(page.locator('#groupDialog input[name="groupAffix"][value=""]')).to_be_checked()  # .posture は前後の決まりなし
    expect(page.locator("#groupExclusive")).to_be_checked()  # .posture は排他制限あり
    expect(page.locator("#groupDialog")).to_be_visible()

    name.fill("dres")
    expect(items).to_contain_text(["long dress", "yellow dress"])
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(name).to_have_value("yellow dress")
    name.fill("dres")
    expect(items.first).to_be_visible()
    page.keyboard.press("Escape")
    expect(items.first).to_be_hidden()
    expect(page.locator("#groupDialog")).to_be_visible()  # Esc は候補だけを閉じる
    name.fill("yel")
    items.first.click()
    expect(name).to_have_value("yellow dress")
    expect(page.locator('#groupDialog input[name="groupAffix"][value=""]')).to_be_checked()  # 辞書のタグでは変えない

    name.fill("hair")  # 打った名前のままの Enter は、候補を入れずに「決める」
    expect(items.first).to_be_visible()
    page.keyboard.press("Enter")
    expect(page.locator("#groupDialog")).to_be_hidden()
    expect(dict_row(page, "clothes", "long dress").locator(".group-badge")).to_have_text(".hair")


def test_the_kind_list_shows_every_kind_and_renames_it(page, movies):
    # 右下に全部の kind を表で（キー・名称（印）・排他制限・改名と消す・タグ（仲間の語句））。kind の数の説明は出さない
    # （kind が無いときだけ説明を出す）。改名で窓が出る
    open_movies(page)
    show_dictionary(page)
    expect(page.locator("#dictKindsNote")).to_have_text("kind はまだありません（左の表で語句を選び、「kindを付与する」）")
    group_postures(page)
    show_dictionary(page)
    expect(page.locator("#dictKindsNote")).to_be_hidden()
    expect(page.locator("#dictKindList thead th")).to_have_text(["キー", "名称", "排他制限", "", "タグ"])
    kind = page.locator("#dictKindList .dict-kind").first
    expect(kind.locator("td")).to_have_count(5)
    expect(kind.locator("td").first).to_have_text("looks")
    expect(kind.locator(".group-badge")).to_have_text(".posture")
    expect(kind.locator(".kind-member")).to_have_text(["sitting", "standing"])
    kind.locator(".kind-edit").click()
    expect(page.locator("#groupName")).to_have_value("posture")
    page.fill("#groupName", "pose")
    page.click('#groupDialog button[value="ok"]')
    expect(kind.locator(".group-badge")).to_have_text(".pose")


def test_a_kind_row_or_its_tag_in_the_kind_list_searches_for_it(page, movies):
    # 右下の kind の行を押すと、左上の検索にその kind の印を入れ、タグを押すとそのタグを入れて検索する（検索ボタンと同じ文字どおりの
    # 一致で、「対象を表示」「共用辞書: すべて」に戻す）。排他制限のチェック・改名・消すでは検索しない
    assert movies.post("/group_phrases", {"key": "clothes", "phrases": ["tie", "neckerchief"], "name": "neckwear",
                                          "affix": "", "exclusive": False})["success"]
    open_movies(page)
    show_dictionary(page)
    kind = page.locator("#dictKindList .dict-kind").first
    expect(kind.locator(".group-badge")).to_have_text(".neckwear")
    page.fill("#dictFilter", "white")
    page.select_option("#dictFilterMode", "out")
    page.select_option("#dictShared", "in")
    kind.locator(".kind-member", has_text=re.compile("^tie$")).click()
    expect(page.locator("#dictFilter")).to_have_value("tie")
    expect(page.locator("#dictFilterMode")).to_have_value("in")
    expect(page.locator("#dictShared")).to_have_value("")
    phrases = page.locator("#dictBody .dict-phrase")
    expect(phrases).to_have_text(["tie"])  # 文字どおり（あいまいなら white shirt なども合う）

    kind.locator("td.kind-key").click()
    expect(page.locator("#dictFilter")).to_have_value(".neckwear")
    expect(phrases).to_have_count(2)
    assert sorted(phrases.all_text_contents()) == ["neckerchief", "tie"]

    page.click("#dictResetButton")
    kind.locator("input.kind-exclusive").check()
    expect(page.locator("#status")).to_have_text("kind .neckwear に排他制限を付けました")
    kind.locator(".kind-delete").click()
    expect(page.locator("#status")).to_have_text("0.7秒長押しすると、このkindを消します（語句はそのまま）")
    kind.locator(".kind-edit").click()
    page.keyboard.press("Escape")
    expect(page.locator("#dictFilter")).to_have_value("")


def test_rename_and_delete_buttons_do_not_wrap_in_a_narrow_window(page, movies):
    # 窓が狭くても、左の表の「改名」と、右下の kind の表の「改名」「消す」は折り返さない
    page.set_viewport_size({"width": 1280, "height": 800})
    open_movies(page)
    group_postures(page)
    show_dictionary(page)
    expect(page.locator("#dictBody .dict-rename").first).to_be_visible()
    one_line = """els => els.length > 0 && els.every(el => {
        const range = document.createRange(); range.selectNodeContents(el); return range.getClientRects().length === 1; })"""
    assert page.locator("#dictBody .dict-rename").evaluate_all(one_line)
    assert page.locator("#dictKindList .kind-edit, #dictKindList .kind-delete").evaluate_all(one_line)


def test_the_kind_list_buttons_are_70_percent_as_high_as_a_normal_button(page, movies):
    # 右下の kind の表の「改名」「消す」は、ふつうのボタン（左の表の「改名」）の 7 割の高さ。文字の大きさはそのまま
    open_movies(page)
    group_postures(page)
    show_dictionary(page)
    normal = page.locator("#dictBody .dict-rename").first
    expect(normal).to_be_visible()
    size = "el => [el.getBoundingClientRect().height, getComputedStyle(el).fontSize]"
    normal_height, normal_font = normal.evaluate(size)
    kind = page.locator("#dictKindList .dict-kind").first
    for button in (kind.locator(".kind-edit"), kind.locator(".kind-delete")):
        height, font = button.evaluate(size)
        assert abs(height - 0.7 * normal_height) < 1, (height, normal_height)
        assert font == normal_font


def test_click_selects_one_row_and_ctrl_or_shift_select_more(page, movies):
    # ふつうのクリックはその行だけを選ぶ。Ctrl（と左端のチェック）で足し引き、Shift で範囲を足す。
    # 選んである行をふつうにクリックしても選択はそのままで、最後に選んだ行（右に画像を出す行）がその行になる
    open_movies(page)
    show_dictionary(page)
    page.fill("#dictFilter", ".looks")
    rows = page.locator("#dictBody tr")
    expect(rows.nth(2)).to_be_visible()
    selected = page.locator("#dictBody tr.selected")
    rows.nth(0).locator(".dict-phrase").click()
    rows.nth(1).locator(".dict-phrase").click()
    expect(selected).to_have_count(1)
    rows.nth(0).locator(".dict-phrase").click(modifiers=["Control"])
    expect(selected).to_have_count(2)
    rows.nth(1).locator(".dict-phrase").click()
    expect(selected).to_have_count(2)
    assert page.evaluate("() => dict.focus") == rows.nth(1).get_attribute("data-id")
    rows.nth(2).locator(".dict-phrase").click()
    expect(selected).to_have_count(1)
    rows.nth(0).locator(".dict-phrase").click(modifiers=["Shift"])
    expect(selected).to_have_count(3)
    rows.nth(2).locator(".dict-check").click()
    expect(selected).to_have_count(2)


def test_dictionary_rows_sort_and_search_tags_and_kinds_together(page, movies):
    # キー・kind・語句の見出しの ▲▼ で並べ替える（同じものをもう一度押すと元の並び。kind の無い行は後ろ）。
    # 検索の欄は、空白で区切った語の全部が、語句・キー（.looks）・kind（.posture）のどれかにあいまいに合う行（以外を表示なら合わない行）
    open_movies(page)
    group_postures(page)
    show_dictionary(page)
    page.fill("#dictFilter", "")
    texts = lambda: page.locator("#dictBody tr").evaluate_all("rows => rows.map(r => r.dataset.text)")
    default = texts()
    page.click('#dictGrid button.sort[data-sort="text"][data-dir="-1"]')
    assert page.evaluate("""() => { const t = [...document.querySelectorAll('#dictBody tr')].map(r => r.dataset.text);
        return t.every((x, i) => i === 0 || t[i - 1].localeCompare(x, undefined, {sensitivity: 'base'}) >= 0); }""")
    page.click('#dictGrid button.sort[data-sort="text"][data-dir="-1"]')
    assert texts() == default
    page.click('#dictGrid button.sort[data-sort="kind"][data-dir="1"]')
    assert texts()[:2] == ["sitting", "standing"]  # kind のある行が先（その中は元の並び）
    page.click('#dictGrid button.sort[data-sort="kind"][data-dir="1"]')

    page.fill("#dictFilter", ".looks stan")
    expect(page.locator("#dictBody .dict-phrase")).to_have_text(["standing"])
    page.fill("#dictFilter", ".posture")
    expect(page.locator("#dictBody .dict-phrase")).to_have_text(["sitting", "standing"])
    page.select_option("#dictFilterMode", "out")
    expect(page.locator("#dictBody tr .group-badge")).to_have_count(0)
    expect(page.locator("#dictBody tr").first).to_be_visible()


def test_dictionary_rows_sort_by_the_count_of_this_project_and_of_the_others(page, movies, tmp_path):
    # 回数の見出しの ▲▼（▲▼）: 前の ▲▼ は開いているプロジェクトの回数、括弧の中はほかのプロジェクトの回数で並べる
    # （▲ は少ない順、▼ は多い順。同じ数は元の並び。同じものをもう一度押すと元の並び）
    other = Api(pictag.app.test_client())
    load_scenes(other, tmp_path / "imgs" / "others", ["titanic.png"])
    other.save()
    open_movies(page)
    show_dictionary(page)
    expect(dict_row(page, "looks", "standing").locator(".num")).to_have_text("4（2）")
    texts = lambda: page.locator("#dictBody tr").evaluate_all("rows => rows.map(r => r.dataset.text)")
    counts = lambda at: [int(re.findall(r"\d+", t)[at])
                         for t in page.locator("#dictBody td.num").evaluate_all("tds => tds.map(td => td.textContent)")]
    default = texts()
    page.click('#dictGrid button.sort[data-sort="here"][data-dir="-1"]')
    assert counts(0) == sorted(counts(0), reverse=True) and counts(0)[0] == 4
    page.click('#dictGrid button.sort[data-sort="others"][data-dir="-1"]')
    assert counts(1) == sorted(counts(1), reverse=True) and texts()[0] == "standing"  # ほかのプロジェクトで2回
    page.click('#dictGrid button.sort[data-sort="others"][data-dir="1"]')
    assert counts(1) == sorted(counts(1)) and texts()[-1] == "standing"
    page.click('#dictGrid button.sort[data-sort="others"][data-dir="1"]')
    assert texts() == default


def test_a_kind_from_one_phrase_that_is_not_exclusive_marks_no_conflict(page, movies):
    # 語句1つでも kind を付与できる。排他制限を外した kind は、同じ行に仲間が2つあっても ⚠ を付けない
    movies.write(movies.row_index("titanic.png"), "body: red/long hair, wavy hair")
    movies.save()
    open_movies(page)
    show_dictionary(page)
    page.fill("#dictFilter", ".body")
    dict_row(page, "body", "red/long hair").locator(".dict-phrase").click()
    page.click("#dictGroupButton")
    expect(page.locator("#groupExclusive")).to_be_checked()  # 初めは排他制限あり
    expect(page.locator("#groupDialog label:has(#groupExclusive)")).to_have_text("排他制限")
    page.fill("#groupName", "hair")
    page.uncheck("#groupExclusive")
    page.click('#groupDialog button[value="ok"]')
    expect(dict_row(page, "body", "wavy hair").locator(".group-badge")).to_have_text("._hair")
    show_images(page)
    expect(cell(page, "titanic.png").locator(".ln.conflict")).to_have_count(0)


def test_add_reports_rows_skipped_by_a_group(page, movies):
    open_movies(page)
    group_postures(page)
    page.click("#selectVisibleButton")
    phrase_op(page, "add", "girl", "looks", "sitting")
    expect(page.locator("#status")).to_have_text("3行に追加しました（2行は、排他制限のkindの別の語句があるので足していません）")
    expect(line_of(page, "titanic.png", "looks")).to_have_text("looks: standing, smile")
    expect(line_of(page, "roman_holiday.png", "looks")).to_have_text("looks: sitting, smile")


def test_mark_keys_do_nothing_on_the_dictionary(page, movies):
    open_movies(page)
    page.click("#selectVisibleButton")
    show_dictionary(page)
    page.locator("#dictCount").click()  # 入力欄の外にフォーカス
    page.keyboard.press("1")
    show_images(page)
    expect(page.locator('#gridBody .mark-btn.on')).to_have_count(0)


def test_move_phrases_of_a_section_to_another_key_on_every_row_with_select_all(page, movies):
    # 帯の語句の操作の移す: 全選択なら今までどおり、段落（A, Bも）のキーの語句を、開いているプロジェクトの全行で移す（保存はまだ）。
    # 語句の候補はその段落のそのキーの語句
    open_movies(page)
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'smile')")  # 辞書は表のあとに読む
    page.click("#selectAllButton")
    page.select_option("#moveSection", "girl")
    page.select_option("#moveFrom", "looks")
    phrase = page.locator("#movePhrase")
    phrase.press_sequentially("smi")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("smile")
    phrase.press("Enter")
    page.select_option("#moveTo", "head")
    page.click("#moveButton")
    expect(page.locator("#status")).to_have_text("girlのlooksのsmileをheadに移しました（開いているプロジェクトの2行。保存はまだです）")
    expect(line_of(page, "roman_holiday.png", "looks")).to_have_text("looks: sitting")
    expect(line_of(page, "roman_holiday.png", "head")).to_have_text("head: black/short hair, smile")
    expect(line_of(page, "titanic.png", "looks")).to_have_text("looks: standing")
    expect(line_of(page, "roman_holiday.png", "looks", "guy")).to_have_text("looks: sitting")  # ほかの段落は変えない
    expect(page.locator("#saveButton")).to_have_text("保存 *")
    expect(phrase).to_have_value("")


def test_move_phrases_also_rewrites_other_projects_and_says_so(page, movies, tmp_path):
    # 全選択で移すと、ほかの保存済みのプロジェクトの全行もすぐ書き直し、メッセージで伝える（開いているプロジェクトは保存まで書かない）
    other = Api(pictag.app.test_client())
    load_scenes(other, tmp_path / "imgs" / "others", ["titanic.png"])
    other.save()
    open_movies(page)
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'eyes closed')")  # 辞書は表のあとに読む
    page.click("#selectAllButton")
    phrase_op(page, "move", "girl", "head", "eyes closed", "looks")
    expect(page.locator("#status")).to_have_text("girlのheadのeyes closedをlooksに移しました"
                                                 "（開いているプロジェクトの1行。保存はまだです。ほかの1プロジェクトの1行は書き換えて保存しました）")
    expect(line_of(page, "titanic.png", "looks")).to_have_text("looks: standing, smile, eyes closed")


def test_replace_puts_the_new_phrase_where_the_target_key_was_and_works_on_every_row_with_select_all(page, movies):
    # 語句の操作の置換: 移す先のキーを隠し、その場所に置換後の語句の欄を出す（移すに戻すと移す先のキー）。置換後の語句は今ある語句でもよい。
    # 全選択なら今までどおり、開いているプロジェクトの全行と共用辞書
    open_movies(page)
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'red/long hair')")  # 辞書は表のあとに読む
    page.click("#selectAllButton")
    page.select_option("#moveMode", "replace")
    page.select_option("#moveSection", "girl")
    page.select_option("#moveFrom", "head")
    to_phrase = page.locator("#moveNew")
    expect(page.locator("#moveTo")).to_be_hidden()
    expect(to_phrase).to_be_visible()
    page.locator("#movePhrase").fill("eyes closed")
    to_phrase.fill("ｒｅｄ")  # 英字だけの欄。候補はその段落のそのキーの語句
    expect(to_phrase).to_have_value("red")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("red/long hair")
    to_phrase.press("Enter")  # 候補を選ぶ（行末に付く「, 」は送るときに外す）
    to_phrase.press("Enter")  # 置換
    expect(page.locator("#status")).to_have_text(
        "girlのheadのeyes closedをred/long hairに置き換えました（開いているプロジェクトの1行。保存はまだです）")
    expect(line_of(page, "titanic.png", "head")).to_have_text("head: red/long hair")  # 今あるred/long hairにまとめる
    expect(line_of(page, "roman_holiday.png", "head")).to_have_text("head: black/short hair")
    expect(page.locator("#saveButton")).to_have_text("保存 *")
    expect(page.locator("#movePhrase")).to_have_value("")
    expect(to_phrase).to_have_value("")
    expect(page.locator("#moveMode")).to_have_value("replace")  # 続けて置換できる
    page.select_option("#moveMode", "move")
    expect(to_phrase).to_be_hidden()
    expect(page.locator("#moveTo")).to_be_visible()


def test_replace_sentences_of_action_with_no_key(page, movies):
    # actionはキーが無いので、キーは「（キーなし）」だけ（文の置き換えは置換で）。候補は文末の「.」を外して出す。
    # 置き換えた行のactionは、確定したときと同じく昇順に並べ直す（ほかの行は変えない）
    movies.write(movies.row_index("titanic.png"), "guy holds girl's waist.\ngirl spreads arms.", section="action")
    movies.write(movies.row_index("roman_holiday.png"), "zebra rides scooter.\ngirl waves.", section="action")
    movies.save()
    open_movies(page)
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'girl spreads arms.')")  # 辞書は表のあとに読む
    page.click("#selectAllButton")
    page.select_option("#moveMode", "replace")
    page.select_option("#moveSection", "action")
    expect(page.locator("#moveFrom")).to_have_value("")
    expect(page.locator("#moveFrom option")).to_have_text(["（キーなし）"])
    to_phrase = page.locator("#moveNew")
    phrase = page.locator("#movePhrase")
    phrase.press_sequentially("girl spr")
    expect(page.locator("#suggestions:visible li.active")).to_have_text(re.compile(r"^girl spreads arms\d"))  # 「.」は外す
    phrase.press("Enter")  # 候補を選ぶ
    to_phrase.fill("girl opens arms")
    to_phrase.press("Enter")  # 置換
    expect(page.locator("#status")).to_have_text(
        "actionのgirl spreads armsをgirl opens armsに置き換えました（開いているプロジェクトの1行。保存はまだです）")
    expect(cell(page, "titanic.png", "action").locator(".ln")).to_have_text(["girl opens arms.", "guy holds girl's waist."])
    expect(cell(page, "roman_holiday.png", "action").locator(".ln")).to_have_text(["zebra rides scooter.", "girl waves."])
    expect(page.locator("#saveButton")).to_have_text("保存 *")


def test_move_phrases_only_in_the_selected_rows_without_select_all(page, movies, tool):
    # 全選択でないときの移す: 選んだ行だけ（共用辞書は変えない。保存はまだ）
    open_movies(page)
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'smile')")  # 辞書は表のあとに読む
    shared = json.dumps(tool.shared, sort_keys=True)
    select_row(page, "roman_holiday.png")
    phrase_op(page, "move", "girl", "looks", "smile", "head")
    expect(page.locator("#status")).to_have_text("girlのlooksのsmileをheadに移しました（選んだ行のうち1行。保存はまだです）")
    expect(line_of(page, "roman_holiday.png", "looks")).to_have_text("looks: sitting")
    expect(line_of(page, "roman_holiday.png", "head")).to_have_text("head: black/short hair, smile")
    expect(line_of(page, "titanic.png", "looks")).to_have_text("looks: standing, smile")  # 選んでいない行
    expect(page.locator("#saveButton")).to_have_text("保存 *")
    assert json.dumps(tool.shared, sort_keys=True) == shared


def test_replace_phrases_only_in_the_selected_rows_without_select_all(page, movies):
    # 全選択でないときの置換: 選んだ行だけ（語句の無い選んだ行と、選んでいない行は変えない）
    open_movies(page)
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'black/short hair')")  # 辞書は表のあとに読む
    select_row(page, "titanic.png")
    select_row(page, "roman_holiday.png", ["Control"])
    phrase_op(page, "replace", "girl", "head", "black/short hair, brown/long hair", "bob cut")
    expect(page.locator("#status")).to_have_text(
        "girlのheadのblack/short hair・brown/long hairをbob cutに置き換えました（選んだ行のうち1行。保存はまだです）")
    expect(line_of(page, "roman_holiday.png", "head")).to_have_text("head: bob cut")
    expect(line_of(page, "titanic.png", "head")).to_have_text("head: red/long hair, eyes closed")
    expect(line_of(page, "lalaland.png", "head")).to_have_text("head: brown/long hair")  # 選んでいない行
