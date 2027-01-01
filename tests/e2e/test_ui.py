"""画面操作（Playwright）"""
import re
from datetime import datetime

import pytest

import app as pictag
from helpers import Api, caption_of, make_images, phrase_op, word_tokenizer
from tokens import TokenCounter

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def tokens(monkeypatch):
    # 実物のトークナイザーは取りに行かず、空白と記号で区切る小さなもので数える
    monkeypatch.setattr(pictag, "token_counter", TokenCounter(word_tokenizer()))


def count(caption):
    """テスト用のトークナイザーでのトークン数"""
    return TokenCounter(word_tokenizer()).count(caption)


@pytest.fixture
def imgs(tmp_path):
    return make_images(tmp_path / "imgs" / "proj", {"a.png": (100, 100), "b.png": (100, 100), "c.png": (800, 800)})


# ---- 画面操作のヘルパー ----

def load_dir(page, imgs):
    page.goto(page.base_url)
    page.fill("#imageDir", str(imgs))
    page.click("#loadButton")
    expect(page.locator("#gridBody tr").first).to_be_attached()


def open_side(page):
    """右端の列（hint・preview・hint_by_qwen）を開く（最初は「hint ▶」の幅に畳んである。開いたかはプロジェクトごとに覚える）"""
    page.locator("#gridHead th.side-folded .fold-side").click()
    expect(page.locator("#gridHead th.side-folded")).to_have_count(0)


def row(page, name):
    return page.locator(f'#gridBody tr[data-name="{name}"]')


def cell(page, name, section="girl"):
    return row(page, name).locator(f'td.cell[data-section="{section}"]')


def filled(page, name, section="girl"):
    """欄の値のある行（確定タグの空のキーは除く）"""
    return cell(page, name, section).locator(".ln:not(.empty)")


def open_editor(page, name, section="girl"):
    """入力欄を開き、「その他」の欄（確定タグの無い段落は、ただ1つの欄）を返す。入力欄の外（欄の左上の端。pictureは文字の部分の
    charactersの行）を押すので、最初の値の無いキーの欄（無ければ最後の欄）の末尾から打てる"""
    target = cell(page, name, section)
    (target.locator(".ln.auto") if section == "picture" else target).click(position={"x": 1, "y": 1})
    return field(page, name, "", section)


def field(page, name, key, section="girl"):
    """開いた入力欄の、キーの欄（key が空なら「その他」の欄）"""
    return cell(page, name, section).locator(f'textarea[data-key="{key}"]')


def write(page, name, text, section="girl"):
    """入力欄に書いて確定する（キーの欄は空にし、全部を「その他」の欄に書く。「その他」の無い段落（picture）は、
    キーの行をそのキーの欄に書く。フォーカスを外すと送信する）"""
    other = open_editor(page, name, section)
    cell(page, name, section).locator("textarea").first.wait_for()
    for key_field in cell(page, name, section).locator('textarea:not([data-key=""])').all():
        key_field.fill("")
    if other.count():
        other.fill(text)
    else:
        for line in text.split("\n"):
            key, _, value = line.partition(":")
            field(page, name, key.strip(), section).fill(value.strip())
    page.evaluate("document.activeElement.blur()")
    expect(filled(page, name, section)).to_have_text(text.split("\n"))


def tokens_of(page, name):
    return row(page, name).locator(".tokens")


def section_names(page):
    return page.locator("#gridHead .section-name").all_inner_texts()


def wait_for_phrase(page, phrase):
    page.wait_for_function("phrase => state.phrases.some(p => p.phrase === phrase)", arg=phrase)


def wait_for_word(page, word):
    page.wait_for_function("word => state.words.some(w => w.word === word)", arg=word)


def suggestion_labels(page):
    """出ている候補の文字（件数を除く。しまっていれば空）"""
    return page.evaluate("() => document.getElementById('suggestions').hidden ? [] : "
                         "[...document.querySelectorAll('#suggestions li')].map(li => li.firstChild.textContent)")


def expect_labels(page, expected):
    """出ている候補の文字が expected（上から順に）になるのを待つ"""
    for _ in range(40):
        if suggestion_labels(page) == expected:
            return
        page.wait_for_timeout(50)
    assert suggestion_labels(page) == expected


# ---- テスト ----

def test_browse_button_loads_the_chosen_folder(page, imgs, monkeypatch):
    monkeypatch.setattr(pictag, "ask_directory", lambda initial: str(imgs))  # 窓は開かず、選んだことにする
    page.goto(page.base_url)
    page.click("#browseButton")
    expect(page.locator("#gridBody tr")).to_have_count(3)
    expect(page.locator("#imageDir")).to_have_value(str(imgs))


def test_browse_cancelled_leaves_things_as_they_are(page, monkeypatch):
    monkeypatch.setattr(pictag, "ask_directory", lambda initial: "")
    page.goto(page.base_url)
    page.click("#browseButton")
    expect(page.locator("#status")).to_have_text("フォルダの選択をやめました")
    expect(page.locator("#browseButton")).to_be_enabled()
    expect(page.locator("#emptyNote")).to_be_visible()


def test_load_shows_rows_sections_and_template_keys(page, imgs):
    load_dir(page, imgs)
    assert section_names(page) == ["picture", "action", "girl", "guy"]
    expect(page.locator("#gridBody tr")).to_have_count(3)
    expect(tokens_of(page, "a.png")).to_have_text("0/507")
    expect(page.locator('#projectSelect option[value="proj"]')).to_be_attached()

    # 確定タグのキーは空の欄にも薄く出る（action は確定タグなし）
    expect(cell(page, "a.png", "picture").locator(".ln.empty")).to_have_text(["place:", "characters:", "vibes:", "view:", "extra:",
                                                                               "overlay:"])
    expect(cell(page, "a.png").locator(".ln.empty")).to_have_text(["looks:", "head:", "clothes:", "body:"])  # head は girl だけ
    expect(cell(page, "a.png", "guy").locator(".ln.empty")).to_have_text(["looks:", "clothes:", "body:"])
    expect(cell(page, "a.png", "action").locator(".ln")).to_have_count(0)


def test_fixed_sections_have_no_remove_button(page, imgs):
    load_dir(page, imgs)
    expect(page.locator('#gridHead th[data-section="picture"] .remove-section')).to_have_count(0)
    expect(page.locator('#gridHead th[data-section="action"] .remove-section')).to_have_count(0)
    expect(page.locator('#gridHead th[data-section="girl"] .remove-section')).to_have_count(1)


def test_editor_puts_each_template_key_in_its_own_field_under_its_name(page, imgs, tool):
    load_dir(page, imgs)
    write(page, "a.png", "body: long hair\ngirl is smiling")
    open_editor(page, "a.png")
    expect(cell(page, "a.png").locator(".field-key")).to_have_text(["looks:", "head:", "clothes:", "body:", "その他:"])
    expect(field(page, "a.png", "body")).to_have_value("long hair")  # キーの後ろの値だけ
    expect(field(page, "a.png", "")).to_have_value("girl is smiling")  # キーの無い文などは「その他」
    expect(field(page, "a.png", "looks")).to_be_focused()  # 最初の値の無いキー

    field(page, "a.png", "looks").press_sequentially("standing")
    field(page, "a.png", "looks").evaluate("el => el.blur()")
    text = "looks: standing\nbody: long hair\ngirl is smiling"
    expect(filled(page, "a.png")).to_have_text(text.split("\n"))
    expect(cell(page, "a.png").locator(".ln.empty")).to_have_text(["head:", "clothes:"])
    expect(tokens_of(page, "a.png")).to_have_text(f"{count(caption_of(text))}/507")
    # 値の無いキーは保存しない
    assert tool.df.set_index("サムネイル").loc["a.png", "girl"] == text


def test_moving_between_fields_keeps_the_editor_open(page, imgs):
    load_dir(page, imgs)
    open_editor(page, "a.png")
    field(page, "a.png", "looks").fill("standing")
    body = field(page, "a.png", "body")
    body.click()  # 欄を移っても閉じない
    body.press_sequentially("long hair")
    body.press("Enter")  # キーの欄の改行は、語句の区切り
    body.press_sequentially("black hair")
    cell(page, "a.png").locator(".field-key", has_text="clothes").click()  # キーの名前を押すと、その欄へ（閉じない）
    expect(field(page, "a.png", "clothes")).to_be_focused()
    field(page, "a.png", "clothes").press("Escape")
    expect(filled(page, "a.png")).to_have_text(["looks: standing", "body: long hair, black hair"])


def test_key_lines_written_in_the_other_field_join_their_key(page, imgs):
    # 「その他」に書いた確定タグのキーの行は、そのキーにまとめる（確定タグに無いキーの行と文は、そのまま後ろに）
    load_dir(page, imgs)
    open_editor(page, "a.png")
    field(page, "a.png", "looks").fill("standing")
    other = field(page, "a.png", "")
    other.fill("girl is smiling\nlooks: smiling\neyes: blue eyes")
    other.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["looks: standing, smiling", "girl is smiling", "eyes: blue eyes"])

    open_editor(page, "a.png")
    expect(field(page, "a.png", "looks")).to_have_value("standing, smiling")
    expect(field(page, "a.png", "")).to_have_value("girl is smiling\neyes: blue eyes")


def test_cell_shows_values_under_their_key_like_the_editor(page, imgs):
    # クリックする前も入力欄と同じく、キーの名前の下に値（値の無いキーは名前だけ）。キーの無い文などは「その他:」の下
    load_dir(page, imgs)
    write(page, "a.png", "looks: standing\nbody: long hair\ngirl is smiling")
    looks = cell(page, "a.png").locator(".ln", has_text="looks:")
    expect(looks.locator(".key")).to_have_text("looks:")
    expect(looks.locator(".val")).to_have_text("standing")
    key, value = looks.locator(".key").bounding_box(), looks.locator(".val").bounding_box()
    assert value["y"] >= key["y"] + key["height"] - 0.5  # 値はキーの名前の次の行
    expect(cell(page, "a.png").locator(".ln.empty")).to_have_text(["head:", "clothes:"])
    expect(cell(page, "a.png").locator(".ln.empty .val")).to_have_count(0)
    expect(cell(page, "a.png").locator(".others")).to_have_text("その他:")

    write(page, "b.png", "looks: standing")
    expect(cell(page, "b.png").locator(".others")).to_have_count(0)  # ほかの行が無ければ出さない
    write(page, "a.png", "pose: standing", section="action")
    expect(cell(page, "a.png", "action").locator(".key")).to_have_count(0)  # 確定タグの無い段落は今のまま


def test_picture_editor_has_no_other_field_because_of_extra(page, imgs):
    # 確定タグに extra のある段落（picture）は「その他」の欄を出さない。前に書いたほかの行があるときだけ、消えないように出す
    load_dir(page, imgs)
    open_editor(page, "a.png", "picture")
    expect(cell(page, "a.png", "picture").locator(".field-key")).to_have_text(["place:", "vibes:", "view:", "extra:", "overlay:"])
    expect(field(page, "a.png", "", "picture")).to_have_count(0)
    expect(field(page, "a.png", "place", "picture")).to_be_focused()
    page.keyboard.press("Escape")

    phrase_op(page, "add", "picture", "", "an old photo")  # 入力欄を開いた行は選択状態
    expect(cell(page, "a.png", "picture").locator(".others")).to_have_text("その他:")
    cell(page, "a.png", "picture").locator(".text").click()
    expect(field(page, "a.png", "", "picture")).to_have_value("an old photo")


def test_hovering_a_cell_opens_its_editor_without_focus_and_leaving_closes_it(page, imgs):
    # マウスを乗せた欄は入力欄になる（フォーカスは移さず、行の選択も変えない）。打たずに離れたら表示に戻る。
    # 押しても編集を始めない所（copy allなどの行・pictureのボタンの所）は、乗せても開かない
    load_dir(page, imgs)
    write(page, "a.png", "looks: standing")  # 書いたaの行を選ぶ
    cell(page, "a.png").hover()
    expect(field(page, "a.png", "looks")).to_have_value("standing")
    expect(page.locator("td.cell textarea:focus")).to_have_count(0)
    cell(page, "b.png").hover()  # 別の欄へ移ると、前の欄は表示に戻る
    expect(field(page, "b.png", "looks")).to_have_value("")
    expect(row(page, "b.png")).not_to_have_class(re.compile(r"\bselected\b"))
    expect(row(page, "a.png")).to_have_class(re.compile(r"\bselected\b"))
    expect(cell(page, "a.png").locator("textarea")).to_have_count(0)
    expect(filled(page, "a.png")).to_have_text(["looks: standing"])
    page.locator("#gridHead").hover()  # 表の外へ出ても戻る
    expect(page.locator("td.cell textarea")).to_have_count(0)

    for spot in [cell(page, "a.png").locator(".clips .copy-all"), choice(page, "a.png", "from behind")]:
        spot.hover()
        expect(page.locator("td.cell textarea")).to_have_count(0)
    cell(page, "a.png", "picture").locator(".text").hover()
    expect(field(page, "a.png", "place", "picture")).to_be_visible()


def test_clicking_a_field_of_the_hovered_editor_puts_the_caret_where_clicked(page, imgs):
    # 乗せて開いた入力欄は、押した所から打てる（打ち始めた行を選ぶ）
    load_dir(page, imgs)
    write(page, "a.png", "looks: standing")
    write(page, "b.png", "looks: sitting")  # 選ぶのはbの行
    cell(page, "a.png").hover()
    looks = field(page, "a.png", "looks")
    looks.click(position={"x": 1, "y": 10})  # 値の頭
    expect(looks).to_be_focused()
    assert looks.evaluate("el => el.selectionStart") == 0
    expect(row(page, "a.png")).to_have_class(re.compile(r"\bselected\b"))
    expect(row(page, "b.png")).not_to_have_class(re.compile(r"\bselected\b"))
    page.keyboard.type("happy, ")
    looks.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["looks: happy, standing"])


def test_typing_cell_stays_open_while_other_cells_open_on_hover(page, imgs):
    # 打っている欄は、マウスが離れても開いたまま。ほかの欄も乗せれば入力欄になり、押せば打つ欄が移る（打っていた欄は確定する）
    load_dir(page, imgs)
    write(page, "b.png", "looks: sitting")
    open_editor(page, "a.png")
    page.keyboard.type("waving")  # 最初の値の無いキー（looks）
    cell(page, "b.png").hover()
    expect(field(page, "b.png", "looks")).to_have_value("sitting")
    expect(field(page, "a.png", "looks")).to_be_focused()
    expect(field(page, "a.png", "looks")).to_have_value("waving")
    field(page, "b.png", "looks").click()
    expect(field(page, "b.png", "looks")).to_be_focused()
    expect(filled(page, "a.png")).to_have_text(["looks: waving"])
    expect(row(page, "b.png")).to_have_class(re.compile(r"\bselected\b"))


def test_editor_keeps_the_shape_of_the_cell(page, imgs):
    # 入力欄は表示中の欄と同じ形（値はキーの名前の下、値の無いキーは名前の右に欄。枠と余白なし。charactersの行もそのまま）。
    # 増えるのは、ほかの行の無い欄の「その他」の1行だけ。pictureのボタンも残る
    load_dir(page, imgs)
    long = "standing, smiling, looking at viewer, arms behind back"
    write(page, "a.png", "place: ship bow\nvibes: romantic", section="picture")  # charactersが入る前に（writeは値のある行を比べる）
    write(page, "a.png", f"looks: {long}\nbody: long hair\ngirl is waving")
    write(page, "b.png", f"looks: {long}")
    write(page, "a.png", "girl waves.\nguy smiles.", section="action")
    for name, section, more in [("a.png", "girl", 0), ("b.png", "girl", 21), ("a.png", "picture", 0), ("a.png", "action", 0)]:
        text = cell(page, name, section).locator(".text")
        page.locator("#gridHead").hover()
        before = text.bounding_box()["height"]
        text.hover()
        expect(cell(page, name, section).locator("textarea").first).to_be_visible()
        assert abs(text.bounding_box()["height"] - before - more) < 0.5, (name, section)
    expect(cell(page, "a.png", "picture").locator(".choices")).to_be_visible()
    expect(cell(page, "a.png", "picture").locator(".ln.auto")).to_have_text("characters: 1 girl")


def test_view_buttons_stay_while_typing_picture_and_commit_the_typing(page, imgs):
    # pictureのボタンは入力欄の間も残る。打っている途中で押すと、打った分を確定してから選ぶ
    load_dir(page, imgs)
    cell(page, "a.png", "picture").locator(".text").hover()
    field(page, "a.png", "place", "picture").click()
    page.keyboard.type("qqq")
    choice(page, "a.png", "from behind").click()
    expect(picture_view(page, "a.png")).to_have_text("view: from behind")
    expect(cell(page, "a.png", "picture").locator(".ln", has_text="place:")).to_have_text("place: qqq")


def test_hovered_cell_is_drawn_again_when_its_row_changes(page, imgs):
    # 乗せて開いた欄も、ほかの欄の入力で変わった所（characters）は描き直す（開いたまま）
    load_dir(page, imgs)
    open_editor(page, "a.png")
    page.keyboard.type("waving")
    cell(page, "a.png", "picture").locator(".text").hover()
    expect(field(page, "a.png", "place", "picture")).to_be_visible()
    page.keyboard.press("Control+Enter")  # girlを確定（マウスはpictureの上のまま）
    expect(cell(page, "a.png", "picture").locator(".ln.auto")).to_have_text("characters: 1 girl")
    expect(field(page, "a.png", "place", "picture")).to_be_visible()


def test_edit_updates_tokens_and_preview_then_saves(page, imgs, tool):
    load_dir(page, imgs)
    text = "looks: standing\nbody: long hair, black hair"
    write(page, "a.png", text)

    caption = caption_of(text)
    assert caption == "picture:\n  - characters: 1 girl\n\ngirl:\n  - looks: standing\n  - body: long black hair"
    expect(tokens_of(page, "a.png")).to_have_text(f"{count(caption)}/507")
    expect(tokens_of(page, "a.png")).to_have_attribute("title", caption)
    expect(page.locator("#saveButton")).to_have_text("保存 *")

    page.click("#saveButton")
    expect(page.locator("#status")).to_have_text("保存しました")
    expect(page.locator("#saveButton")).to_have_text("保存")
    assert (tool.captions_dir / "a.caption").read_text(encoding="utf-8") == caption


def test_ctrl_s_saves(page, imgs, tool):
    load_dir(page, imgs)
    write(page, "b.png", "looks: standing")
    page.keyboard.press("Control+s")
    expect(page.locator("#status")).to_have_text("保存しました")
    assert (tool.captions_dir / "b.caption").read_text(encoding="utf-8") == caption_of("looks: standing")


def test_messages_show_the_time(page, imgs):
    page.clock.set_fixed_time(datetime(2026, 10, 19, 9, 5, 3))
    load_dir(page, imgs)
    expect(page.locator("#status")).to_have_text("「proj」を開きました（3 枚）")
    expect(page.locator("#statusTime")).to_have_text("09:05:03")

    page.clock.set_fixed_time(datetime(2026, 10, 19, 14, 32, 5))
    page.click("#saveButton")
    expect(page.locator("#status")).to_have_text("保存しました")
    expect(page.locator("#statusTime")).to_have_text("14:32:05")  # 出たままでも、いつのメッセージか分かる


def test_suggestion_count_is_the_open_project_then_the_others_in_brackets(page, imgs, tmp_path):
    # 候補の件数は「開いているプロジェクトの件数（ほかのプロジェクトだけの件数）」。ほかに残っているかが分かる
    other = Api(pictag.app.test_client())
    other.load(make_images(tmp_path / "imgs" / "other", {"x.png": (64, 64), "y.png": (64, 64)}))
    for row in range(2):
        other.write(row, "body: long hair")
    other.save()
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair")
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'long hair' && p.count === 3)")  # b.png の分を数え直すまで

    editor = open_editor(page, "a.png")
    editor.fill("")
    editor.press_sequentially("body: lh")
    expect(page.locator("#suggestions li.active .count")).to_have_text("1（2）")


def test_choosing_a_suggestion_in_the_middle_of_a_word_replaces_the_rest_of_the_word(page, imgs):
    # カーソルが語の途中（floo|r）でも、候補を選ぶと語の残り（r）も置き換える。空白の先の語（arms）は残す
    load_dir(page, imgs)
    write(page, "b.png", "place: floor background", section="picture")
    write(page, "b.png", "girl spread arms.", section="action")
    wait_for_phrase(page, "floor background")
    page.wait_for_function("() => state.words.some(w => w.word === 'spread')")

    open_editor(page, "a.png", "picture")
    place = field(page, "a.png", "place", "picture")
    place.fill("floor")
    place.evaluate("el => { el.setSelectionRange(4, 4); el.dispatchEvent(new Event('input')); }")  # floo|r
    expect(page.locator("#suggestions li.active")).to_contain_text("floor background")
    place.press("Enter")
    expect(place).to_have_value("floor background, ")
    place.evaluate("el => el.blur()")

    action = open_editor(page, "a.png", "action")
    action.fill("girl sprd arms")
    action.evaluate("el => { el.setSelectionRange(8, 8); el.dispatchEvent(new Event('input')); }")  # girl spr|d arms
    expect(page.locator("#suggestions li.active")).to_contain_text("spread")
    action.press("Enter")
    expect(action).to_have_value("girl spread arms")


def test_choosing_a_phrase_in_the_middle_of_a_phrase_takes_the_rest_only_if_the_phrase_has_it(page, imgs):
    # カーソルが語句の途中（green| bracelet）で選んだ語句が、カーソルの後ろに続く語句の残り（bracelet。次のカンマまで）を語として
    # 含むなら、残りも置き換える（語句ごと選んだ語句に）。含まなければ、残りは別の語句のまま（green shirt, bracelet）
    load_dir(page, imgs)
    write(page, "b.png", "clothes: green jade bracelet, green shirt, green bracelet with charm, green hairpin")
    wait_for_phrase(page, "green hairpin")
    open_editor(page, "a.png")
    clothes = field(page, "a.png", "clothes")
    for text, at, chosen, expected in [
            ("green bracelet", 5, "green jade bracelet", "green jade bracelet, "),  # green| bracelet
            ("green bracelet", 6, "green jade bracelet", "green jade bracelet, "),  # green |bracelet
            ("green bracelet", 5, "green shirt", "green shirt, bracelet"),
            ("green bracelet", 5, "green bracelet with charm", "green bracelet with charm, "),  # 残りが末尾でなくてもよい
            ("green hair", 5, "green hairpin", "green hairpin, hair"),  # 語として含むときだけ（hairpinのhairは語ではない）
            ("green Bracelet", 5, "green jade bracelet", "green jade bracelet, "),  # 大文字と小文字は問わない
            ("green bracelet, red ring", 5, "green jade bracelet", "green jade bracelet, red ring")]:  # 置き換えるのは次のカンマまで
        clothes.fill(text)
        clothes.evaluate(f"el => {{ el.setSelectionRange({at}, {at}); el.dispatchEvent(new Event('input')); }}")
        expect(page.locator("#suggestions li", has_text=chosen).first).to_be_visible()
        for _ in range(suggestion_labels(page).index(chosen)):
            clothes.press("ArrowDown")
        clothes.press("Enter")
        expect(clothes).to_have_value(expected)


def test_suggestion_completes_phrase_of_the_line_key(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair")
    wait_for_phrase(page, "long hair")

    editor = open_editor(page, "a.png")
    editor.fill("")
    editor.press_sequentially("body: lh")
    expect(page.locator("#suggestions li.active")).to_contain_text("long hair")
    editor.press("Enter")
    assert editor.input_value() == "body: long hair, "
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["body: long hair"])


def test_phrase_chosen_inside_a_line_is_separated_by_commas(page, imgs):
    # キーのある行の途中で語句を選ぶと、カンマの直後なら前に空白、後ろに語が続けばカンマで区切る（行末は今どおり ", "）
    load_dir(page, imgs)
    write(page, "b.png", "looks: short hair")
    wait_for_phrase(page, "short hair")

    editor = open_editor(page, "a.png")
    for at in [len("looks: cool,"), len("looks: cool, ")]:  # カンマの直後 / カンマと空白の後
        editor.fill("looks: cool, 40 yo")
        editor.evaluate(f"el => el.setSelectionRange({at}, {at})")
        editor.press("ArrowRight")
        editor.press("ArrowLeft")  # カーソルを動かすと候補が出る
        expect(page.locator("#suggestions:visible li.active")).to_contain_text("short hair")
        editor.press("Tab")
        assert editor.input_value() == "looks: cool, short hair, 40 yo"


def test_a_click_right_after_a_word_chosen_by_double_click_adds_the_candidate_after_it(page, imgs):
    # 語（smile）をダブルクリックすると語が選ばれて全部の候補が出て、選ぶと置き換える。そのあと語のすぐ右をクリックすると、選んだ範囲は
    # 外れてカーソルは語のすぐ右。ここで候補を選ぶと、置き換えずに後ろに足す（smile, wink）
    load_dir(page, imgs)
    write(page, "b.png", "head: wink")
    wait_for_phrase(page, "wink")
    open_editor(page, "a.png")
    head = field(page, "a.png", "head")
    head.fill("smile")
    head.dblclick(position={"x": 12, "y": 10})
    expect(page.locator("#suggestions:visible li", has_text="wink")).to_be_visible()
    assert head.evaluate("el => [el.selectionStart, el.selectionEnd]") == [0, 5]
    end_x = head.evaluate("""el => { const s = getComputedStyle(el), c = document.createElement('canvas').getContext('2d');
        c.font = s.font; return parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth) + c.measureText(el.value).width; }""")
    head.click(position={"x": end_x + 1, "y": 10})  # 選んだ範囲は、クリックの後で外れる
    page.wait_for_function("() => state.suggest && state.suggest.ctx.queryStart === 5")  # 外れた後のカーソルの位置で出し直す
    assert head.evaluate("el => [el.selectionStart, el.selectionEnd]") == [5, 5]
    page.locator("#suggestions:visible li", has_text="wink").click()
    assert head.input_value() == "smile, wink, "
    page.evaluate("document.activeElement.blur()")
    expect(filled(page, "a.png")).to_have_text(["head: smile, wink"])


def test_choosing_a_candidate_replaces_the_selected_text(page, imgs):
    # 範囲を選んだ状態で候補を選ぶと、選んだ文字と置き換える（区切りは行の途中で選んだときと同じ）
    load_dir(page, imgs)
    write(page, "b.png", "looks: long hair")
    wait_for_phrase(page, "long hair")

    editor = open_editor(page, "a.png")
    editor.fill("looks: cool, short hair, 40 yo")
    start = len("looks: cool, ")
    editor.evaluate(f"el => el.setSelectionRange({start}, {start})")
    for _ in "short hair":
        editor.press("Shift+ArrowRight")  # short hair を選ぶ
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("long hair")
    editor.press("Tab")
    assert editor.input_value() == "looks: cool, long hair, 40 yo"


def test_line_start_does_not_suggest_phrases_already_in_the_cell(page, imgs):
    # 行頭の「キー: 語句」の候補に、その欄の同じキーにもう入っている語句は出さない
    load_dir(page, imgs)
    write(page, "b.png", "looks: cold eyes")
    write(page, "a.png", "looks: cool")
    wait_for_phrase(page, "cool")

    editor = open_editor(page, "a.png")
    editor.press("Control+End")
    editor.press("Enter")
    editor.press_sequentially("co")
    suggestions = page.locator("#suggestions:visible")
    expect(suggestions).to_contain_text("looks: cold eyes")
    expect(suggestions).not_to_contain_text("looks: cool")


def test_suggestion_at_line_start_adds_key_and_phrase(page, imgs):
    # 「その他」の欄の行頭で「キー: 語句」を選ぶと、確定タグのキーならその欄に足す（ほかのキーは今までどおりその行に）
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair\neyes: blue eyes")
    wait_for_phrase(page, "blue eyes")

    editor = open_editor(page, "a.png")
    editor.press_sequentially("lh")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("body: long hair")
    editor.press("Tab")
    expect(field(page, "a.png", "body")).to_have_value("long hair")
    assert editor.input_value() == ""  # 打ちかけは消す
    expect(editor).to_be_focused()

    editor.press_sequentially("blue")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("eyes: blue eyes")
    editor.press("Tab")
    assert editor.input_value() == "eyes: blue eyes"


def test_key_chosen_in_the_other_field_moves_to_its_field(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair")
    wait_for_phrase(page, "long hair")

    editor = open_editor(page, "a.png")
    editor.press_sequentially("bod")
    expect(page.locator("#suggestions:visible li.active")).to_have_text("body:")
    editor.press("Tab")
    expect(field(page, "a.png", "body")).to_be_focused()  # そのキーの欄へ移り、その語句の候補を出す
    assert editor.input_value() == ""  # 打ちかけは消す
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("long hair")


def test_key_field_suggests_phrases_of_its_key(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair")
    wait_for_phrase(page, "long hair")

    open_editor(page, "a.png")
    looks = field(page, "a.png", "looks")
    looks.press_sequentially("lh")  # looks の欄 → 候補は looks の語句だけ（無い）
    expect(page.locator("#suggestions")).to_be_hidden()
    body = field(page, "a.png", "body")
    body.press_sequentially("lh")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("long hair")
    body.press("Enter")
    assert body.input_value() == "long hair, "
    body.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["looks: lh", "body: long hair"])


def test_a_whole_phrase_typed_stays_the_first_candidate_and_enter_keeps_it(page, imgs):
    # 語句を最後まで打つと、その語句が候補の先頭に出る（打っている語句は「もう入っている語句」に数えない。打った文字とぴったり同じ候補は、
    # 件数の多いほかの候補より上）。Enterはその語句のまま確定し、ほかの語句に変わらない。語句の途中を直しているときも、その語句を候補に出す
    load_dir(page, imgs)
    write(page, "b.png", "looks: smiling at viewer")
    write(page, "c.png", "looks: smiling at viewer, smiling")
    wait_for_phrase(page, "smiling")
    open_editor(page, "a.png")
    looks = field(page, "a.png", "looks")
    looks.press_sequentially("smilin")
    expect(page.locator("#suggestions:visible li.active")).to_have_text(re.compile(r"^smiling at viewer"))  # 打ちかけは件数の多い順
    looks.press_sequentially("g")
    expect(page.locator("#suggestions:visible li.active")).to_have_text(re.compile(r"^smiling\d"))  # ぴったり同じ語句が先頭
    looks.press("Enter")
    assert looks.input_value() == "smiling, "
    looks.fill("smiling")
    looks.evaluate("el => el.setSelectionRange(4, 4)")
    looks.press("ArrowLeft")  # smi|ling（語句の途中を直している）
    expect(page.locator("#suggestions:visible li")).to_have_count(2)  # 直している語句（smiling）も出す


def test_phrase_op_keeps_a_whole_phrase_typed_as_the_first_candidate(page, imgs):
    # 語句の操作（移す）の語句の欄も同じ: 最後まで打った語句が候補の先頭で、Enterはその語句のまま確定する
    load_dir(page, imgs)
    write(page, "b.png", "looks: smiling at viewer")
    write(page, "c.png", "looks: smiling at viewer, smiling")
    wait_for_phrase(page, "smiling")
    page.select_option("#moveMode", "move")
    page.select_option("#moveSection", "girl")
    page.select_option("#moveFrom", "looks")
    phrase = page.locator("#movePhrase")
    phrase.press_sequentially("smilin")
    expect(page.locator("#suggestions:visible li.active")).to_have_text(re.compile(r"^smiling at viewer"))
    phrase.press_sequentially("g")
    expect(page.locator("#suggestions:visible li.active")).to_have_text(re.compile(r"^smiling\d"))
    phrase.press("Enter")
    assert phrase.input_value() == "smiling, "


def test_enter_after_accepting_makes_a_new_line(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair, bare hands")
    wait_for_phrase(page, "bare hands")

    editor = open_editor(page, "a.png")
    editor.fill("")
    editor.press_sequentially("body: lh")
    editor.press("Enter")  # 確定（", " が付き、残りの候補が出る）
    editor.press("Enter")  # 打ちかけが無いので改行
    editor.press_sequentially("looks: standing")
    assert editor.input_value() == "body: long hair, \nlooks: standing"


def test_down_on_the_last_suggestion_closes_them_and_moves_down(page, imgs):
    # 候補の一番下で ↓ を押すと、候補を閉じて、ふつうのテキストのように下の行へカーソルが動く
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair, bare hands")
    wait_for_phrase(page, "bare hands")

    editor = open_editor(page, "a.png")
    editor.fill("body: \nlooks: standing")
    editor.evaluate("el => el.setSelectionRange(6, 6)")  # body: の行末
    editor.press_sequentially("a")
    expect(page.locator("#suggestions:visible li")).to_have_count(2)
    editor.press("ArrowDown")  # 一番下の候補へ
    expect(page.locator("#suggestions li").last).to_have_class(re.compile(r"\bactive\b"))
    editor.press("ArrowDown")  # 一番下で ↓
    expect(page.locator("#suggestions")).to_be_hidden()
    assert editor.evaluate("el => el.value.slice(0, el.selectionStart).split('\\n').length") == 2  # 下の行
    assert editor.input_value() == "body: a\nlooks: standing"


def test_phrase_suggestions_are_split_by_kind(page, imgs):
    # 語句の候補は同じ種類の段落で使ったものだけ。女性（girl・woman）・男性（guy・man・boy）はそれぞれまとめ、ほかは種類ごと
    load_dir(page, imgs)
    for name in ["woman", "dog"]:
        page.fill("#sectionName", name)
        page.click("#sectionForm button")
    expect(page.locator("#gridHead .section-name")).to_have_count(6)
    write(page, "a.png", "looks: standing")
    write(page, "a.png", "looks: muscular", section="guy")
    wait_for_phrase(page, "muscular")
    suggestions = page.locator("#suggestions:visible")

    for section, shown, other in [("girl", "standing", "muscular"), ("woman", "standing", "muscular"),
                                  ("guy", "muscular", "standing")]:
        open_editor(page, "b.png", section).fill("looks: ")
        expect(suggestions).to_contain_text(shown)
        expect(suggestions).not_to_contain_text(other)
    open_editor(page, "b.png", "dog").fill("looks: ")  # dog ではまだ使っていない
    expect(page.locator("#suggestions")).to_be_hidden()

    editor = open_editor(page, "b.png")  # 行頭の「キー: 語句」も同じ
    editor.fill("")
    editor.press_sequentially("mus")
    expect(page.locator("#suggestions")).to_be_hidden()
    editor.fill("")
    editor.evaluate("el => el.blur()")

    row(page, "a.png").locator("td.thumb .tokens").click()  # 帯の語句の操作の追加も同じ
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "guy")
    page.select_option("#moveFrom", "looks")
    page.locator("#movePhrase").press_sequentially("s")
    expect(suggestions).to_contain_text("muscular")
    expect(suggestions).not_to_contain_text("standing")


def test_action_suggests_words_inside_a_sentence(page, imgs):
    load_dir(page, imgs)
    write(page, "a.png", "girl spread arms.\nguy grab girl's waist.", section="action")
    wait_for_word(page, "spread")

    editor = open_editor(page, "b.png", section="action")
    editor.press_sequentially("she sp")  # 文の途中（2語目から）は、単語が全部の文より上
    expect(page.locator("#suggestions li.active")).to_contain_text("spread")
    editor.press("Enter")
    assert editor.input_value() == "she spread, "  # 行末なら ", "（欄を離れると行末のカンマは消える）
    editor.press_sequentially("wa")
    expect(page.locator("#suggestions li.active")).to_contain_text("waist")


def test_action_suggests_sentences_by_the_whole_line(page, imgs):
    # 文の途中でも、行頭から打った文字（空白とカンマは除く）で文をあいまい検索する（girl it → girlit）。選ぶと行の頭から置き換える
    load_dir(page, imgs)
    write(page, "a.png", "girl is talking.", section="action")
    wait_for_phrase(page, "girl is talking.")

    editor = open_editor(page, "b.png", section="action")
    shown = page.locator("#suggestions:visible li.active")
    editor.press_sequentially("girl it")  # 合う単語が無いので、文が上
    expect(shown).to_contain_text("girl is talking.")
    editor.press("Enter")
    assert editor.input_value() == "girl is talking."
    editor.fill("")
    editor.press_sequentially("girl, i")  # 行頭から打った文字（空白とカンマを潰す。girli）で始まる文は、文の途中でも単語より上
    expect_labels(page, ["girl is talking.", "is", "girl", "talking"])

    editor.fill("girl arms")
    editor.evaluate("el => el.setSelectionRange(5, 5)")  # girl |arms
    editor.press_sequentially("it")
    expect(page.locator("#suggestions")).to_be_hidden()  # 後ろに語が続く所では文を出さない（it に合う単語も無い）


def test_add_keyless_text_suggests_sentences_by_the_whole_line(page, imgs):
    load_dir(page, imgs)
    write(page, "a.png", "girl is talking.", section="action")
    wait_for_phrase(page, "girl is talking.")
    row(page, "b.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "action")
    bulk = page.locator("#movePhrase")
    bulk.press_sequentially("girl it")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("girl is talking")
    bulk.press("Tab")
    assert bulk.input_value() == "girl is talking"  # 帯の語句の操作では、文末の「.」を外して出す（実行するときに足す）


def write_bicycle(page):
    """action に guy is standing. と guy is standing, with bicycle. を入れる（別の画像に）"""
    write(page, "a.png", "guy is standing.", section="action")
    write(page, "c.png", "guy is standing, with bicycle.", section="action")
    wait_for_word(page, "bicycle")


def test_action_suggests_whole_sentences_and_the_rest_of_a_sentence_others_go_on_from(page, imgs):
    # action の文の候補は、使っている文（カンマで分けない。ピリオドの有り無しだけ違う文は1つ）。ほかの文がカンマで続く文
    # （guy is standing.）は「.」を外して出し、選ぶとその続き（「.」が上、あとは使用回数の多い順）だけを出す。
    # 続きを選ぶと、行の頭からその文にする。Enter は一番上の続きを選ぶ
    load_dir(page, imgs)
    write_bicycle(page)
    editor = open_editor(page, "b.png", section="action")
    editor.press_sequentially("gust")
    expect_labels(page, ["guy is standing", "guy is standing, with bicycle."])
    editor.press("Enter")
    assert editor.input_value() == "guy is standing"
    expect_labels(page, [".", ", with bicycle."])
    editor.press("Enter")
    assert editor.input_value() == "guy is standing."

    editor.fill("")
    editor.press_sequentially("gust")
    editor.press("Enter")
    expect_labels(page, [".", ", with bicycle."])
    editor.press("ArrowDown")
    editor.press("Enter")
    assert editor.input_value() == "guy is standing, with bicycle."

    editor.fill("")
    editor.press_sequentially("gust")
    expect_labels(page, ["guy is standing", "guy is standing, with bicycle."])
    editor.press("ArrowDown")
    editor.press("Enter")
    assert editor.input_value() == "guy is standing, with bicycle."


def test_action_puts_sentences_first_at_the_line_start_and_words_first_inside_a_sentence(page, imgs):
    # 行頭（1語目）は文の候補が全部の単語より上（by で bicycle より guy is standing, with bicycle. が上）。
    # 文の途中（2語目から）は、行頭から打った文字で始まる文のほかは、単語が文より上
    load_dir(page, imgs)
    write_bicycle(page)
    editor = open_editor(page, "b.png", section="action")
    editor.press_sequentially("by")
    expect_labels(page, ["guy is standing, with bicycle.", "bicycle"])
    editor.press("Enter")
    assert editor.input_value() == "guy is standing, with bicycle."

    editor.fill("")
    editor.press_sequentially("guy is standing, with by")
    expect_labels(page, ["bicycle", "guy is standing, with bicycle."])
    editor.fill("")
    editor.press_sequentially("she rides b")
    expect_labels(page, ["bicycle"])


def test_action_suggests_the_rest_of_a_sentence_after_a_chosen_word_and_its_comma(page, imgs):
    # 単語を選ぶと後ろに ", " が付く。行頭から打った所（後ろのカンマと空白は除く）が文の「.」の前かカンマの前と同じなら、
    # 続きを出す（「.」も）。Enter は、打ちかけが無くても一番上の続きを選ぶ
    load_dir(page, imgs)
    write_bicycle(page)
    editor = open_editor(page, "b.png", section="action")
    editor.press_sequentially("guy is stan")  # 行頭から打った文字で始まる文が上で、単語はその下
    expect_labels(page, ["guy is standing", "guy is standing, with bicycle.", "standing"])
    editor.press("ArrowDown")
    editor.press("ArrowDown")
    editor.press("Enter")
    assert editor.input_value() == "guy is standing, "
    expect_labels(page, [".", ", with bicycle."])
    editor.press("ArrowDown")
    editor.press("Enter")
    assert editor.input_value() == "guy is standing, with bicycle."

    editor.fill("")
    editor.press_sequentially("guy is standing, ")
    expect_labels(page, [".", ", with bicycle."])
    editor.press("Enter")
    assert editor.input_value() == "guy is standing."

    editor.fill("")
    editor.press_sequentially("guy is standing ")  # 空白だけで終わる所（次の語を打つ所）では、続きを出さない
    expect(page.locator("#suggestions")).to_be_hidden()

    editor.fill("guy is standin with")
    editor.evaluate("el => el.setSelectionRange(14, 14)")  # guy is standin| with
    editor.press_sequentially("g")  # 後ろに語が続く所でも、続きを出さない（単語だけ）
    expect_labels(page, ["standing"])


def test_action_puts_sentences_starting_with_the_typed_text_above_words_inside_a_sentence(page, imgs):
    # 文の途中でも、行頭から打った文字で始まる文（空白とカンマを潰して比べる。大文字と小文字は問わない）は、単語より上
    # （guy is looking a → guy is looking at girl.。単語のatはその下）。Enterはその文を選び、行の頭から置き換える
    load_dir(page, imgs)
    write(page, "a.png", "guy is looking at girl.", section="action")
    write(page, "c.png", "girl waves at guy.\nguy is hugging girl, with smile.", section="action")
    wait_for_word(page, "smile")
    editor = open_editor(page, "b.png", section="action")
    editor.press_sequentially("guy is looking a")
    expect_labels(page, ["guy is looking at girl.", "at", "waves"])
    editor.press("Enter")
    assert editor.input_value() == "guy is looking at girl."
    editor.fill("")
    editor.press_sequentially("Guy is, looking a")  # 大文字とカンマも問わない
    expect_labels(page, ["guy is looking at girl.", "at", "waves"])
    editor.fill("")
    editor.press_sequentially("guy is hugging girl w")  # 文の中のカンマも潰して比べる
    expect_labels(page, ["guy is hugging girl, with smile.", "with", "waves"])


def test_add_keyless_text_suggests_sentences_of_action_like_the_cell(page, imgs):
    # 帯の語句の操作の追加も同じ: 行頭は文が上、ほかの文がカンマで続く文は選ぶと続きを出す。ただし、どの文も文末の「.」を外して出し、
    # 「.」だけの続きは出さない（「.」は実行するときに足す）
    load_dir(page, imgs)
    write_bicycle(page)
    row(page, "b.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "action")
    bulk = page.locator("#movePhrase")
    bulk.press_sequentially("by")
    expect_labels(page, ["guy is standing, with bicycle", "bicycle"])
    bulk.fill("")
    bulk.press_sequentially("gust")
    expect_labels(page, ["guy is standing", "guy is standing, with bicycle"])
    bulk.press("Tab")
    assert bulk.input_value() == "guy is standing"
    expect_labels(page, [", with bicycle"])
    bulk.press("Tab")
    assert bulk.input_value() == "guy is standing, with bicycle"


def test_phrase_op_suggests_action_sentences_without_the_period_and_adds_it_when_run(page, imgs):
    # 帯の語句の操作でactionを選んだときは、文の候補の文末の「.」を外し、「.」だけの続きも出さない（置換の候補も「.」無し）。
    # 追加・削除は、実行するときに文末に「.」を足して送る（入力欄で確定したときと同じ文になる）
    load_dir(page, imgs)
    write(page, "a.png", "guy is standing.", section="action")
    write(page, "c.png", "guy is looking at girl.\nguy is standing, with bicycle.", section="action")
    wait_for_word(page, "bicycle")
    row(page, "b.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "action")
    bulk = page.locator("#movePhrase")
    bulk.press_sequentially("gu")
    expect_labels(page, ["guy is standing", "guy is looking at girl", "guy is standing, with bicycle", "guy"])
    bulk.press("Tab")
    assert bulk.input_value() == "guy is standing"
    expect_labels(page, [", with bicycle"])  # 続きの「.」は出さない
    bulk.fill("")
    bulk.press_sequentially("guy is looking a")  # 文の途中でも、行頭から打った文字で始まる文が上
    expect_labels(page, ["guy is looking at girl", "at", "standing"])
    bulk.press("Tab")
    assert bulk.input_value() == "guy is looking at girl"
    page.click("#moveButton")
    expect(page.locator("#status")).to_have_text("1行に追加しました")
    expect(filled(page, "b.png", "action")).to_have_text(["guy is looking at girl."])  # 文末に「.」を足して送る
    page.select_option("#moveMode", "remove")
    bulk.press_sequentially("guy is looking at girl")
    page.click("#moveButton")
    expect(page.locator("#status")).to_have_text("1行から削除しました")
    expect(filled(page, "b.png", "action")).to_have_count(0)  # 「.」を足して送るので、「.」の付いた文が消える
    page.select_option("#moveMode", "replace")
    page.select_option("#moveSection", "action")
    bulk.press_sequentially("gu")
    expect_labels(page, ["guy is standing", "guy is looking at girl", "guy is standing, with bicycle"])  # 置換も「.」無し。文だけ


def test_phrase_op_replace_on_action_suggests_whole_sentences_and_replaces_one(page, imgs):
    # 帯の置換でactionを選んだときの候補は、文の全体とカンマの前まで（カンマの後ろだけの語句と単語は出さない）。選んだ文（カンマ入り）
    # の全体を置き換える
    load_dir(page, imgs)
    write(page, "a.png", "guy is standing.", section="action")
    write(page, "c.png", "guy is looking at girl.\nguy is standing, with bicycle.", section="action")
    wait_for_word(page, "bicycle")
    page.click("#selectAllButton")
    page.select_option("#moveMode", "replace")
    page.select_option("#moveSection", "action")
    phrase = page.locator("#movePhrase")
    phrase.press_sequentially("with")
    expect_labels(page, ["guy is standing, with bicycle"])
    phrase.fill("")
    phrase.press_sequentially("guy is stan")
    expect_labels(page, ["guy is standing", "guy is standing, with bicycle"])
    phrase.press("ArrowDown")
    phrase.press("Enter")
    assert phrase.input_value() == "guy is standing, with bicycle"
    to_phrase = page.locator("#moveNew")
    to_phrase.fill("guy rides bicycle")
    to_phrase.press("Enter")  # 置換
    expect(page.locator("#status")).to_have_text(
        "actionのguy is standing, with bicycleをguy rides bicycleに置き換えました（開いているプロジェクトの1行。保存はまだです）")
    expect(filled(page, "c.png", "action")).to_have_text(["guy is looking at girl.", "guy rides bicycle."])
    expect(filled(page, "a.png", "action")).to_have_text(["guy is standing."])


def test_phrase_op_add_and_remove_on_action_keep_a_sentence_with_commas_whole(page, imgs):
    # 帯の追加は、カンマのある文を1行のまま足す。削除は同じ文の行だけ消す（その文にカンマで続く文の行は残す）
    load_dir(page, imgs)
    write(page, "a.png", "guy is standing.", section="action")
    expect(page.locator("#moveButton")).to_have_text("実行1行")  # 入力欄を開いた行は選択中
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "action")
    phrase = page.locator("#movePhrase")
    for sentence in ["guy is standing, with dog", "guy is standing, with bicycle"]:
        phrase.fill(sentence)
        page.click("#moveButton")
        expect(phrase).to_have_value("")
    expect(page.locator("#status")).to_have_text("1行に追加しました")
    expect(filled(page, "a.png", "action")).to_have_text(
        ["guy is standing.", "guy is standing, with dog.", "guy is standing, with bicycle."])
    page.select_option("#moveMode", "remove")
    phrase.fill("guy is standing, with bicycle")
    page.click("#moveButton")
    expect(filled(page, "a.png", "action")).to_have_text(["guy is standing.", "guy is standing, with dog."])
    phrase.fill("guy is standing")
    page.click("#moveButton")
    expect(filled(page, "a.png", "action")).to_have_text(["guy is standing, with dog."])


def test_enter_after_a_period_breaks_the_line(page, imgs):
    # 「.」で終えた所（文を書き終えた所）では、文の候補が出ていても Enter は改行（書いた文と同じ文も候補に出る）。
    # 候補を選ぶのは、↑↓ で選んでから Enter か、Tab
    load_dir(page, imgs)
    write(page, "a.png", "she is standing.", section="action")
    write(page, "c.png", "she is standing on the beach.", section="action")
    wait_for_phrase(page, "she is standing on the beach.")

    editor = open_editor(page, "b.png", section="action")
    active = page.locator("#suggestions:visible li.active")
    editor.press_sequentially("she is standing.")
    expect(active).to_contain_text("she is standing.")
    editor.press("Enter")
    assert editor.input_value() == "she is standing.\n"

    editor.fill("")
    editor.press_sequentially("she is on the beach.")  # 長い文が一番上でも、置き換えない
    expect(active).to_contain_text("she is standing on the beach.")
    editor.press("Enter")
    assert editor.input_value() == "she is on the beach.\n"

    editor.fill("")
    editor.press_sequentially("she is standing.")
    editor.press("ArrowDown")
    expect(active).to_contain_text("she is standing on the beach.")
    editor.press("Enter")
    assert editor.input_value() == "she is standing on the beach."

    editor.fill("")
    editor.press_sequentially("she is on the beach.")
    editor.press("Tab")
    assert editor.input_value() == "she is standing on the beach."


def test_add_and_remove_do_not_run_on_enter(page, imgs):
    # 語句の操作の追加・削除では、Enterで実行しない（実行のボタンだけ。候補が出ていればEnterで選ぶ）。「.」で終えた所では候補を出さない
    load_dir(page, imgs)
    write(page, "a.png", "she is standing.", section="action")
    wait_for_phrase(page, "she is standing.")
    row(page, "b.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "action")
    page.evaluate("() => { window.bulkSubmits = 0; "
                  "document.getElementById('moveForm').addEventListener('submit', () => window.bulkSubmits++); }")
    bulk = page.locator("#movePhrase")
    bulk.press_sequentially("she is standing")  # 使っている文の「.」の前まで打った（帯では、続きの「.」は出さず、「.」を外した文を出す）
    expect_labels(page, ["she is standing", "standing"])
    bulk.press_sequentially(".")
    expect(page.locator("#suggestions")).to_be_hidden()
    bulk.press("Enter")
    page.select_option("#moveMode", "remove")
    bulk.press("Enter")
    assert page.evaluate("window.bulkSubmits") == 0
    assert bulk.input_value() == "she is standing."
    page.select_option("#moveMode", "add")
    page.click("#moveButton")
    expect(filled(page, "b.png", "action")).to_have_text(["she is standing."])


def write_spread(page):
    """action に spread（2回）と、ほかの単語（1回ずつ）を入れる"""
    write(page, "a.png", "girl spread arms.", section="action")
    write(page, "c.png", "guy spread legs.", section="action")
    wait_for_word(page, "legs")


def test_two_spaces_after_a_word_show_words_and_a_third_hides_them(page, imgs):
    load_dir(page, imgs)
    write_spread(page)

    editor = open_editor(page, "b.png", section="action")
    suggestions = page.locator("#suggestions")
    shown = page.locator("#suggestions:visible li.active")  # しまった一覧の項目は残るので、見えているものだけ
    editor.press_sequentially("girl ")
    expect(suggestions).to_be_hidden()  # スペース1つでは出さない
    editor.press_sequentially(" ")
    expect(shown).to_contain_text("spread")  # 打たなくても、よく使う順
    editor.press_sequentially(" ")
    expect(suggestions).to_be_hidden()  # 3つ目でしまう
    editor.press("Backspace")
    expect(shown).to_contain_text("spread")
    editor.press("Tab")
    assert editor.input_value() == "girl spread, "  # 2つのスペースは1つにまとめる


def test_two_spaces_inside_a_sentence_insert_a_word_between(page, imgs):
    load_dir(page, imgs)
    write_spread(page)

    editor = open_editor(page, "b.png", section="action")
    editor.fill("girl arms")
    editor.evaluate("el => el.setSelectionRange(5, 5)")  # girl␣|arms
    editor.press_sequentially(" ")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("spread")
    editor.press("Tab")
    assert editor.input_value() == "girl spread arms"  # 後ろの語とは空白1つで分ける


def test_word_chosen_before_a_comma_keeps_that_comma(page, imgs):
    load_dir(page, imgs)
    write_spread(page)

    editor = open_editor(page, "b.png", section="action")
    editor.fill("girl spread, ")
    editor.evaluate("el => el.setSelectionRange(11, 11)")  # girl spread|,
    editor.press_sequentially(" ar")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("arms")
    editor.press("Tab")
    assert editor.input_value() == "girl spread arms, "  # 後ろにカンマがあれば足さない（重ねない）


def test_spaces_do_not_hide_phrase_suggestions_of_a_key(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair")
    wait_for_phrase(page, "long hair")

    editor = open_editor(page, "a.png")
    editor.fill("")
    editor.press_sequentially("body:   ")  # キーのある行は、スペース3つでも今のまま出す
    expect(page.locator("#suggestions li.active")).to_contain_text("long hair")


def test_two_spaces_after_a_phrase_of_a_key_field_show_its_phrases(page, imgs):
    # キーの欄でも、語の後にスペース2つで、カンマを打ったときと同じ候補を出す（キーのある行なので、3つ目でもしまわない）。
    # 選ぶと、続いたスペースは ", " になる
    load_dir(page, imgs)
    write(page, "b.png", "looks: short hair")
    wait_for_phrase(page, "short hair")

    open_editor(page, "a.png")
    looks = field(page, "a.png", "looks")
    shown = page.locator("#suggestions:visible li.active")  # しまった一覧の項目は残るので、見えているものだけ
    looks.press_sequentially("smile ")
    expect(page.locator("#suggestions")).to_be_hidden()  # スペース1つでは、smile の打ちかけのまま（似た語句が無い）
    looks.press_sequentially(" ")
    expect(shown).to_contain_text("short hair")  # smile に似ていなくても出す
    looks.press_sequentially(" ")
    expect(shown).to_contain_text("short hair")  # 3つ目でもしまわない
    looks.press("Tab")
    assert looks.input_value() == "smile, short hair, "


def test_two_spaces_inside_a_key_line_put_a_phrase_between(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair")
    wait_for_phrase(page, "long hair")

    editor = open_editor(page, "a.png")
    editor.fill("body: tall, slim")
    at = len("body: tall")
    editor.evaluate(f"el => el.setSelectionRange({at}, {at})")  # body: tall|, slim
    editor.press_sequentially("  ")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("long hair")
    editor.press("Tab")
    assert editor.input_value() == "body: tall, long hair, slim"  # 後ろのカンマとは重ねない


def test_add_key_text_shows_phrases_after_two_spaces(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "looks: short hair")
    wait_for_phrase(page, "short hair")
    row(page, "a.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "girl")
    page.select_option("#moveFrom", "looks")
    bulk = page.locator("#movePhrase")
    bulk.press_sequentially("smile  ")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("short hair")
    bulk.press("Tab")
    assert bulk.input_value() == "smile, short hair, "


def test_letters_after_two_spaces_of_a_key_field_narrow_its_phrases(page, imgs):
    # キーのある行のスペース2つはカンマと同じ: その後ろに打った文字で、次の語句を絞る
    load_dir(page, imgs)
    write(page, "b.png", "looks: short hair, big eyes")
    wait_for_phrase(page, "big eyes")

    open_editor(page, "a.png")
    looks = field(page, "a.png", "looks")
    looks.press_sequentially("smile  b")
    shown = page.locator("#suggestions:visible")
    expect(shown.locator("li.active")).to_contain_text("big eyes")
    expect(shown).not_to_contain_text("short hair")
    looks.press("Enter")  # 打ちかけがあるので Enter で決まる
    assert looks.input_value() == "smile, big eyes, "


def test_two_spaces_in_a_key_line_become_a_comma_when_leaving(page, imgs):
    # 候補を選ばなくても、キーのある行の語の間のスペース2つは、確定するとカンマになる（キーの無い文は空白1つ）
    load_dir(page, imgs)
    open_editor(page, "a.png")
    field(page, "a.png", "looks").fill("smile  big eyes")
    other = field(page, "a.png", "")
    other.fill("girl is  smiling\neyes: blue  round")
    other.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["looks: smile, big eyes", "girl is smiling", "eyes: blue, round"])


def test_add_key_text_turns_two_spaces_into_a_comma(page, imgs):
    load_dir(page, imgs)
    row(page, "a.png").locator("td.thumb .tokens").click()
    phrase_op(page, "add", "girl", "looks", "smile  big eyes")
    expect(filled(page, "a.png")).to_have_text(["looks: smile, big eyes"])


def test_add_keyless_text_shows_words_after_two_spaces(page, imgs):
    load_dir(page, imgs)
    write_spread(page)
    row(page, "b.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "action")
    bulk = page.locator("#movePhrase")
    bulk.press_sequentially("girl  ")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("spread")
    bulk.press("Tab")
    assert bulk.input_value() == "girl spread, "


def test_leaving_the_editor_tidies_commas_and_spaces(page, imgs):
    load_dir(page, imgs)
    editor = open_editor(page, "a.png", section="action")
    editor.fill("\n".join([
        "a,, b", "c, , d", "e,  ,f",  # カンマの連なりは1つに
        "g,h", "i,  j", "k , l",      # カンマの後ろは空白1つ
        ", m  n,",                    # 頭のカンマは消す。語の間の空白は1つ（actionの文は「.」で終える）
    ]))
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png", "action")).to_have_text(["a, b.", "c, d.", "e, f.", "g, h.", "i, j.", "k, l.", "m n."])

    editor = open_editor(page, "a.png")
    editor.fill("looks:  , standing,,smiling\nbody: long  hair ,  bare hands,")  # キーのある行の語の間のスペース2つはカンマと同じ
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["looks: standing, smiling", "body: long, hair, bare hands"])


def test_leaving_the_editor_fixes_periods_between_letters(page, imgs):
    # 「.」はタグの頭に置かない: キーのある行は cute.smile → cute, smile、語句の頭の「.」は外す（1.5 のような数は残す）。
    # キーの無い文（action）は、文字と文字の間の「.」（smiles.girl）で行を分ける
    load_dir(page, imgs)
    editor = open_editor(page, "a.png")
    editor.fill("looks: cute.smile, .wink\nbody: 1.5m tall")
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["looks: cute, smile, wink", "body: 1.5m tall"])
    action = open_editor(page, "a.png", section="action")
    action.fill("girl smiles.girl waves")
    action.evaluate("el => el.blur()")
    expect(filled(page, "a.png", "action")).to_have_text(["girl smiles.", "girl waves."])


def test_leaving_the_editor_merges_a_repeated_key(page, imgs):
    # 行頭で重なった同じキーは1つにまとめる（looks: looks : → looks:。値の無いキーは保存しない）
    load_dir(page, imgs)
    editor = open_editor(page, "a.png")
    editor.fill("looks: looks :\nclothes:clothes: clothes : skirt\nbody: body: long hair")
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["clothes: skirt", "body: long hair"])
    expect(cell(page, "a.png").locator(".ln.empty")).to_have_text(["looks:", "head:"])


def test_leaving_action_ends_sentences_with_periods(page, imgs):
    # actionのキーの無い文は、1文ずつに分けて「.」で終え（「, .」と行末のカンマも「.」）、昇順に並べる。
    # キーのある行は、書いた順のまま前に置き、行末のカンマを消す。ほかの段落も行末のカンマを消す
    load_dir(page, imgs)
    editor = open_editor(page, "a.png", section="action")
    editor.fill("girl spread arms, \nguy dancing, .\ngirl smiles,. guy waves\npose: standing, \nboy jumps,")
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png", "action")).to_have_text(
        ["pose: standing", "boy jumps.", "girl smiles.", "girl spread arms.", "guy dancing.", "guy waves."])

    editor = open_editor(page, "a.png")
    editor.fill("smiling, ")
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png")).to_have_text(["smiling"])


def test_leaving_the_editor_tidies_periods(page, imgs):
    # 続いた「.」は1つ（「...」も）。「.」の前の空白は消す（候補で選んだ単語の後ろの空白）。文の間の「. 」と .5 のような数は残す
    load_dir(page, imgs)
    editor = open_editor(page, "a.png", section="action")
    editor.fill("girl sits..\nguy stands .\ngirl smiles. . guy waves...\npose: standing ..\nball size .5")
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png", "action")).to_have_text(
        ["pose: standing.", "ball size .5.", "girl sits.", "girl smiles.", "guy stands.", "guy waves."])


def test_leaving_action_puts_sentences_in_ascending_order(page, imgs):
    # actionの文は、昇順（大文字・小文字は問わない）に並べる。「.」の無い文には「.」を足す（! ?で終わる文はそのまま）
    load_dir(page, imgs)
    editor = open_editor(page, "a.png", section="action")
    editor.fill("guy waves\nGirl sits!\nboy runs? dog barks")
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png", "action")).to_have_text(["boy runs?", "dog barks.", "Girl sits!", "guy waves."])


def test_leaving_action_drops_the_leading_spaces_and_bullets_before_ordering(page, imgs):
    # actionの各行（キーのある行も）は、行頭の空白とmdの箇条書きの「- 」を外してから並べる（下書きの答えの形を貼っても、
    # 頭に寄らずに並ぶ）。「-」の後ろに空白が無くても外す（行を読むときと同じ）
    load_dir(page, imgs)
    editor = open_editor(page, "a.png", section="action")
    editor.fill("  - guy waves.\n- Girl sits!\n  - pose: standing\nboy runs. - dog barks\n-cat naps")
    editor.evaluate("el => el.blur()")
    expect(filled(page, "a.png", "action")).to_have_text(
        ["pose: standing", "boy runs.", "cat naps.", "dog barks.", "Girl sits!", "guy waves."])
    expect(open_editor(page, "a.png", section="action")).to_have_value(
        "pose: standing\nboy runs.\ncat naps.\ndog barks.\nGirl sits!\nguy waves.")


def test_text_is_tidied_to_english(page, imgs):
    # 英字にそろえる: 全角の英数字・記号・空白は半角、アクセントは外す、「、」「。」と曲がった引用符・ダッシュは英字の記号、タブは空白。
    # そろえても英字（半角の英数字・記号・空白。入力欄は改行も）にならないかな・漢字などは消す
    load_dir(page, imgs)
    assert page.evaluate("englishOnly('ｌｏｎｇ　ｈａｉｒ，ｃａｆé、girl’s “wave” — ok。\\t黒髪\\nnext 😀')") == (
        "long hair,cafe,girl's \"wave\" - ok. \nnext ")
    assert page.evaluate("englishOnly('a\\nb', false)") == "ab"  # 1行の欄は改行も消す


def test_fields_for_captions_take_english_only(page, imgs):
    # キャプションや辞書に入る欄は、打ったそばから英字にそろえ、英字以外を消したときだけ知らせる。IME の変換中は待つ
    load_dir(page, imgs)
    editor = open_editor(page, "a.png", section="action")
    editor.fill("girl ｓｍｉｌｅｓ")
    expect(editor).to_have_value("girl smiles")
    expect(page.locator("#status")).not_to_have_text(re.compile("英字以外"))  # 半角に直しただけなら知らせない
    editor.fill("girl smiles 笑顔")
    expect(editor).to_have_value("girl smiles ")
    expect(page.locator("#status")).to_have_text("英字以外は入れられません（笑顔 を外しました）")

    editor.fill("")
    editor.evaluate("el => { el.value = 'あ'; el.dispatchEvent(new InputEvent('input', {isComposing: true})); }")
    expect(editor).to_have_value("あ")  # 変換中は触らない
    editor.evaluate("el => el.dispatchEvent(new CompositionEvent('compositionend'))")
    expect(editor).to_have_value("")  # 確定したら直す
    page.keyboard.press("Escape")

    open_editor(page, "a.png")
    field(page, "a.png", "looks").fill("ｓｔａｎｄｉｎｇ")
    expect(field(page, "a.png", "looks")).to_have_value("standing")
    page.keyboard.press("Escape")

    page.select_option("#moveMode", "replace")  # 置換後の語句の欄は置換のときだけ出る
    for selector in ["#movePhrase", "#moveNew", "#sectionName"]:  # 帯の語句の操作の語句・置換後の語句・段落を追加
        page.locator(selector).fill("ｄｏｇ犬")
        expect(page.locator(selector)).to_have_value("dog")
    page.once("dialog", lambda dialog: dialog.accept("ｂｏｙ"))  # 段落の改名
    page.locator('#gridHead th[data-section="guy"] .section-name').dblclick()
    expect(page.locator('#gridHead th[data-section="boy"]')).to_be_attached()


def test_editor_shows_space_and_newline_marks_that_are_not_text(page, imgs):
    load_dir(page, imgs)
    write(page, "a.png", "body: long hair")
    editor = open_editor(page, "a.png")
    marks = cell(page, "a.png").locator(".ws-marks")
    expect(marks).to_have_count(5)  # 欄ごとに重ねる（girl は looks・head・clothes・body・その他）
    expect(marks.locator(".sp")).to_have_count(1)  # 開いたときから出す
    editor.fill("girl  is\nsmiling")
    expect(marks.locator(".sp")).to_have_count(3)
    expect(marks.locator(".nl")).to_have_count(1)
    assert editor.input_value() == "girl  is\nsmiling"  # 印は文字に入らない
    editor.evaluate("el => el.blur()")
    expect(marks).to_have_count(0)  # 表示中の欄には出さない


def test_marks_wrap_where_the_editor_wraps(page, imgs):
    load_dir(page, imgs)
    editor = open_editor(page, "a.png", section="action")
    editor.fill(", ".join(["girl spread arms wide"] * 12))  # 何行にも折り返す長さ（action の列は picture が空けた幅だけ広い）
    # 印の層を中身の高さにすると、入力欄と同じ高さになる（同じ所で折り返している）
    heights = editor.evaluate("""el => {
        const layer = el.nextElementSibling;
        layer.style.bottom = 'auto';
        return [el.offsetHeight, layer.offsetHeight];
    }""")
    assert heights[0] > 100 and heights[0] == heights[1]


def test_phrase_text_shows_space_marks_and_clears_them(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair")
    wait_for_phrase(page, "long hair")
    row(page, "a.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "girl")
    page.select_option("#moveFrom", "body")
    page.locator("#movePhrase").press_sequentially("long hair")
    marks = page.locator("#moveForm .ws-marks .sp")
    expect(marks).to_have_count(1)
    page.click("#moveButton")
    expect(filled(page, "a.png")).to_have_text(["body: long hair"])
    expect(marks).to_have_count(0)  # 欄を空にしたら印も消す


def test_freeze_puts_words_into_shared_dictionary(page, imgs, tool):
    load_dir(page, imgs)
    write(page, "a.png", "body: long hair")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("#freezeButton")
    expect(page.locator("#status")).to_have_text("共用辞書に 1 件入れました")
    assert {"section": "girl", "key": "body", "phrase": "long hair"} in tool.shared["phrases"]


def test_add_and_remove_phrases_on_the_selected_rows(page, imgs):
    # 帯の語句の操作の追加・削除: 選んだ行の段落のキーに語句を足す・消す。消す語句の無い行は何もしない（空打ち）
    load_dir(page, imgs)
    row(page, "a.png").locator("td.thumb .tokens").click()
    row(page, "c.png").locator("td.thumb .tokens").click(modifiers=["Shift"])
    expect(page.locator("#moveButton")).to_have_text("実行3行")

    phrase_op(page, "add", "girl", "looks", "standing")
    expect(page.locator("#status")).to_have_text("3行に追加しました")
    for name in ["a.png", "b.png", "c.png"]:
        expect(filled(page, name)).to_have_text(["looks: standing"])

    row(page, "b.png").locator("td.thumb .tokens").click(modifiers=["Control"])
    expect(page.locator("#moveButton")).to_have_text("実行2行")
    phrase_op(page, "remove", "girl", "looks", "standing")
    expect(filled(page, "a.png")).to_have_count(0)
    expect(filled(page, "b.png")).to_have_text(["looks: standing"])
    expect(filled(page, "c.png")).to_have_count(0)

    page.fill("#movePhrase", "")
    page.click("#moveButton")
    expect(page.locator("#status")).to_have_text("語句を入力してください")
    phrase_op(page, "remove", "girl", "looks", "standing")  # もう無い語句を消しても、何もしない
    expect(page.locator("#status")).to_have_text("2行から削除しました")
    expect(filled(page, "b.png")).to_have_text(["looks: standing"])


def test_phrase_choices_survive_save(page, imgs):
    load_dir(page, imgs)
    row(page, "a.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "girl")
    page.select_option("#moveFrom", "clothes")
    page.click("#saveButton")
    expect(page.locator("#status")).to_have_text("保存しました")
    expect(page.locator("#moveMode")).to_have_value("add")
    expect(page.locator("#moveSection")).to_have_value("girl")
    expect(page.locator("#moveFrom")).to_have_value("clothes")


def test_sections_add_rename_remove(page, imgs):
    load_dir(page, imgs)
    page.fill("#sectionName", "dog")
    page.click("#sectionForm button")
    expect(page.locator("#gridHead .section-name")).to_have_count(5)
    assert section_names(page) == ["picture", "action", "girl", "guy", "dog"]
    # 足した段落も人物用の確定タグを使う
    expect(cell(page, "a.png", "dog").locator(".ln.empty")).to_have_text(["looks:", "clothes:", "body:"])

    page.once("dialog", lambda dialog: dialog.accept("dog A"))
    page.locator('#gridHead th[data-section="dog"] .section-name').dblclick()
    expect(page.locator('#gridHead th[data-section="dog A"]')).to_be_attached()

    page.once("dialog", lambda dialog: dialog.accept())
    page.locator('#gridHead th[data-section="dog A"] .remove-section').click()
    expect(page.locator("#gridHead .section-name")).to_have_count(4)


def fold_button(page, section):
    return page.locator(f'#gridHead th[data-section="{section}"] .fold-section')


def test_section_column_folds_narrow_and_opens_again(page, imgs):
    # 見出しの左端の ◀ で列を細く畳み（入力のある行に ●）、▶ で元の幅に戻す
    load_dir(page, imgs)
    write(page, "a.png", "looks: standing")
    width = "el => el.getBoundingClientRect().width"
    expect(fold_button(page, "girl")).to_have_text("◀")
    fold_button(page, "girl").click()
    expect(fold_button(page, "girl")).to_have_text("▶")
    expect(cell(page, "a.png")).to_have_text("●")
    expect(cell(page, "b.png")).to_have_text("")
    assert cell(page, "a.png").evaluate(width) < 40

    fold_button(page, "girl").click()
    expect(filled(page, "a.png")).to_have_text(["looks: standing"])
    assert cell(page, "a.png").evaluate(width) >= 220


def test_fold_button_sits_at_the_left_end_of_the_section_head(page, imgs):
    # 段落の列の ◀ は見出しの左端（◀ picture）。サムネイルの ▶ と、右端の列を開いたときの ◀ は、見出しの右端のまま
    load_dir(page, imgs)
    for section in ["picture", "girl", "action"]:
        head = page.locator(f'#gridHead th[data-section="{section}"]').bounding_box()
        fold = fold_button(page, section).bounding_box()
        name = page.locator(f'#gridHead th[data-section="{section}"] .section-name').bounding_box()
        assert fold["x"] - head["x"] <= 10, section  # 見出しの余白だけ
        assert fold["x"] + fold["width"] <= name["x"], section  # 名前の左
    open_side(page)
    for button, th in [(".thumb-zoom", "th.thumb-head"), (".fold-side", "th.hint-head")]:
        right = page.locator(f"#gridHead {th} {button}").bounding_box()
        head = page.locator(f"#gridHead {th}").bounding_box()
        assert head["x"] + head["width"] - (right["x"] + right["width"]) <= 10, button  # 右端（見出しの余白だけ）


def test_clicking_a_folded_cell_opens_the_column_and_starts_editing(page, imgs):
    load_dir(page, imgs)
    fold_button(page, "guy").click()
    expect(fold_button(page, "guy")).to_have_text("▶")
    cell(page, "b.png", "guy").click()
    expect(field(page, "b.png", "looks", "guy")).to_be_focused()
    expect(fold_button(page, "guy")).to_have_text("◀")


def test_folded_columns_are_remembered_per_project(page, imgs, tmp_path):
    load_dir(page, imgs)
    fold_button(page, "guy").click()
    expect(fold_button(page, "guy")).to_have_text("▶")
    load_dir(page, imgs)  # 読み込み直しても畳んだまま
    expect(fold_button(page, "guy")).to_have_text("▶")
    load_dir(page, make_images(tmp_path / "imgs" / "other", {"x.png": (100, 100)}))  # ほかのプロジェクトは開いたまま
    expect(fold_button(page, "guy")).to_have_text("◀")


def test_rename_button_renames_the_project_and_its_folders(page, imgs, tool):
    # ヘッダの「読み込み」と「保存」の間の 改名…: 画像フォルダ・data_out・data_work の名前を変えて開き直す。
    # 保存していない変更があれば止める。畳んだ列など、プロジェクトごとにブラウザに覚えたものは新しい名前へ移す
    page.goto(page.base_url)
    button = page.locator("#renameProjectButton")
    expect(button).to_be_disabled()  # 開くまでは押せない
    ids = page.locator("header button").evaluate_all("buttons => buttons.map(b => b.id)")
    assert ids.index("loadButton") + 1 == ids.index("renameProjectButton") == ids.index("saveButton") - 1

    load_dir(page, imgs)
    fold_button(page, "guy").click()
    expect(fold_button(page, "guy")).to_have_text("▶")
    open_side(page)
    write(page, "a.png", "looks: smile")
    button.click()
    expect(page.locator("#status")).to_have_text("保存してから改名してください")
    expect(page.locator("#renameDialog")).to_be_hidden()
    page.click("#saveButton")
    expect(page.locator("#saveButton")).to_have_text("保存")

    button.click()
    name = page.locator("#renameName")
    expect(name).to_have_value("proj")  # 今の名前が入っている
    name.fill("other")
    name.press("Escape")  # やめる
    expect(page.locator("#renameDialog")).to_be_hidden()
    button.click()
    expect(name).to_have_value("proj")
    name.fill("renamed")
    name.press("Enter")
    renamed = (imgs.parent / "renamed").resolve()
    expect(page.locator("#status")).to_have_text("「proj」を「renamed」に改名しました")
    expect(page.locator("#projectSelect")).to_have_value("renamed")
    expect(page.locator("#imageDir")).to_have_value(str(renamed))
    assert renamed.is_dir() and not imgs.exists() and not (imgs.parent / "other").exists()
    assert (tool.data_out_dir / "renamed").is_dir() and (tool.data_work_dir / "renamed").is_dir()
    expect(filled(page, "a.png")).to_have_text(["looks: smile"])
    expect(fold_button(page, "guy")).to_have_text("▶")  # 畳んだ列も新しい名前で覚えている
    expect(page.locator("#gridHead th.side-folded")).to_have_count(0)  # 右端の列を開いたことも


def test_loading_tells_which_images_got_their_extension_in_the_name(page, imgs):
    # 拡張子だけ違う画像は、読み込むときに名前を変えて保存し、帯で知らせる。畳んだ hint も新しい名前へ移す
    page.goto(page.base_url)
    page.evaluate("() => localStorage.setItem('pictag:folded-hints:proj', JSON.stringify(['a.png']))")
    make_images(imgs, {"a.jpg": (100, 100)})
    load_dir(page, imgs)
    status = page.locator("#status")
    expect(status).to_have_text("「proj」を開きました（4 枚）。拡張子だけ違う画像の名前を変えて保存しました: a.png → a_png.png")
    expect(status).to_have_class("warn")
    expect(row(page, "a_png.png")).to_be_visible()
    expect(row(page, "a.png")).to_have_count(0)
    assert page.evaluate("() => JSON.parse(localStorage.getItem('pictag:folded-hints:proj'))") == ["a_png.png"]

    make_images(imgs, {"b.jpg": (100, 100)})  # 開いている間に増えたものは、保存（読み直す）で分ける
    page.click("#saveButton")
    expect(status).to_have_text("保存しました。拡張子だけ違う画像の名前を変えて保存しました: b.png → b_png.png")
    expect(row(page, "b_png.png")).to_be_visible()


def test_folding_picture_keeps_the_thumbnail_size(page, imgs):
    # サムネイルは picture の欄の高さに合わせるが、畳んだ picture には合わせない（畳む前の大きさのまま）
    load_dir(page, imgs)
    thumb = row(page, "a.png").locator("td.thumb img")
    size = thumb.evaluate("el => el.getBoundingClientRect().width")
    fold_button(page, "picture").click()
    expect(fold_button(page, "picture")).to_have_text("▶")
    assert thumb.evaluate("el => el.getBoundingClientRect().width") == size


def test_zoomed_thumbnails_are_remembered_per_project(page, imgs):
    load_dir(page, imgs)
    zoom = page.locator("#gridHead .thumb-zoom")
    expect(zoom).to_have_text("▶")
    thumb = row(page, "a.png").locator("td.thumb img")
    size = thumb.evaluate("el => el.getBoundingClientRect().width")
    zoom.click()
    expect(zoom).to_have_text("◀")
    load_dir(page, imgs)  # 読み込み直しても広げたまま
    expect(zoom).to_have_text("◀")
    assert abs(thumb.evaluate("el => el.getBoundingClientRect().width") - size * 1.5) <= 1


def test_dead_rows_toggle_and_remove(page, imgs):
    load_dir(page, imgs)
    page.click("#saveButton")
    expect(page.locator("#status")).to_have_text("保存しました")
    (imgs / "a.png").rename(imgs.parent / "a.png.bak")
    page.click("#loadButton")
    expect(row(page, "a.png")).to_have_class("dead")

    page.uncheck("#showDead")
    expect(row(page, "a.png")).to_be_hidden()
    page.check("#showDead")
    expect(row(page, "a.png")).to_be_visible()

    page.once("dialog", lambda dialog: dialog.accept())
    page.click("#removeDeadButton")
    expect(page.locator("#gridBody tr")).to_have_count(2)
    expect(row(page, "a.png")).to_have_count(0)


def test_delete_images_at_the_left_end_of_the_second_row_sends_the_selected_images_to_the_trash(page, imgs, trash):
    # 2段目は左から 画像削除・削除済み表示・削除済みを消す、その右に 段落を追加の欄・追加・共用辞書へ・語句の操作・
    # 📍・💯（窓の幅1440pxで1段）。画像削除は行を選んでいないときは押せず、1秒長押しで選んだ行の画像をごみ箱へ移して、
    # その行を削除済みにする（短く押すと説明だけ）。削除済みにした行は選択から外す
    page.set_viewport_size({"width": 1440, "height": 800})
    load_dir(page, imgs)
    order = ["#deleteImagesButton", "#showDead", "#removeDeadButton", "#sectionName", "#sectionForm button",
             "#freezeButton", "#moveForm", "#resumeButton", "#tokenJumpButton"]
    boxes = [page.locator(s).bounding_box() for s in order]
    assert [b["x"] for b in boxes] == sorted(b["x"] for b in boxes)
    assert all(b["y"] < boxes[0]["y"] + boxes[0]["height"] for b in boxes)  # 下の段に落ちない
    button = page.locator("#deleteImagesButton")
    expect(button).to_have_text("画像削除")
    expect(button).to_be_disabled()
    row(page, "a.png").locator("td.thumb .tokens").click()
    row(page, "c.png").locator("td.thumb .tokens").click(modifiers=["Control"])
    expect(button).to_be_enabled()
    button.click()
    expect(page.locator("#status")).to_have_text("1秒長押しすると、選んだ行の画像をごみ箱へ移します（行は削除済みになり、入力は残ります）")
    button.hover()
    page.mouse.down()
    page.wait_for_timeout(1300)
    page.mouse.up()
    expect(page.locator("#status")).to_have_text("2 枚の画像をごみ箱へ移しました（行は削除済み。入力は残ります）")
    expect(row(page, "a.png")).to_have_class(re.compile(r"\bdead\b"))
    expect(row(page, "c.png")).to_have_class(re.compile(r"\bdead\b"))
    expect(page.locator("#gridBody tr.selected")).to_have_count(0)
    expect(button).to_be_disabled()
    assert sorted(p.name for p in trash.iterdir()) == ["a.png", "c.png"]


def test_image_dialog_shows_original(page, imgs):
    load_dir(page, imgs)
    row(page, "c.png").locator("td.thumb img").click()
    expect(page.locator("#imageDialog")).to_be_visible()
    expect(page.locator("#imageFull")).to_have_attribute("src", "/image/c.png")
    page.wait_for_function("() => document.getElementById('imageFull').naturalWidth === 800")
    page.keyboard.press("Escape")
    expect(page.locator("#imageDialog")).to_be_hidden()


def test_text_is_shown_as_text_not_html(page, imgs):
    load_dir(page, imgs)
    write(page, "a.png", "<b>bold</b>")
    expect(cell(page, "a.png").locator("b")).to_have_count(0)


def test_tokens_over_the_limit_are_marked(page, imgs, monkeypatch):
    monkeypatch.setattr(pictag, "TOKEN_LIMIT", 5)
    load_dir(page, imgs)
    write(page, "a.png", "looks: standing")
    expect(tokens_of(page, "a.png")).to_have_text(f"{count(caption_of('looks: standing'))}/5")
    expect(tokens_of(page, "a.png")).to_have_class("tokens over")


def test_project_select_opens_saved_project(page, tmp_path):
    a = make_images(tmp_path / "imgs" / "proj_a", {"a.png": (100, 100)})
    b = make_images(tmp_path / "imgs" / "proj_b", {"b.png": (100, 100)})
    load_dir(page, a)
    write(page, "a.png", "looks: standing")
    page.click("#saveButton")
    expect(page.locator("#status")).to_have_text("保存しました")
    page.fill("#imageDir", str(b))
    page.click("#loadButton")
    expect(row(page, "b.png")).to_be_attached()

    page.select_option("#projectSelect", "proj_a")
    expect(filled(page, "a.png")).to_have_text(["looks: standing"])


def picture_view(page, name):
    return cell(page, name, "picture").locator(".ln", has_text="view:")


def choice(page, name, phrase):
    """view のボタン（語句で指す。ボタンの表示は絵文字）"""
    return cell(page, name, "picture").locator(f'.choice[data-phrase="{phrase}"]')


def test_picture_shows_characters_automatically(page, imgs):
    load_dir(page, imgs)
    write(page, "a.png", "looks: standing")
    characters = cell(page, "a.png", "picture").locator(".ln.auto")
    expect(characters).to_have_text("characters: 1 girl")

    page.fill("#sectionName", "dog")
    page.click("#sectionForm button")
    write(page, "a.png", "looks: sitting", section="dog")
    expect(characters).to_have_text("characters: 1 girl + 1 dog")
    expect(cell(page, "b.png", "picture").locator(".ln.auto")).to_have_text("characters:")


def test_else_has_no_template_keys_and_its_keys_join_characters(page, imgs):
    # else は人物でない物（dog: / cat:）の段落: 確定タグも POV のボタンも無く、characters にはキーを数なしで足す
    load_dir(page, imgs)
    page.fill("#sectionName", "else")
    page.click("#sectionForm button")
    expect(page.locator("#gridHead .section-name")).to_have_count(5)
    expect(cell(page, "a.png", "else").locator(".ln")).to_have_count(0)
    expect(open_editor(page, "a.png", "else")).to_have_value("")
    page.keyboard.press("Escape")

    write(page, "a.png", "looks: standing")
    write(page, "a.png", "dog: brown fur, sitting\ncat: black", section="else")
    expect(cell(page, "a.png", "picture").locator(".ln.auto")).to_have_text("characters: 1 girl + dog + cat")
    expect(cell(page, "a.png", "picture").locator(".choice-row.pov .choice")).to_have_text(["☓", "👥", "👧", "👨"])
    wait_for_phrase(page, "black")
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "else")
    assert set(option_values(page, "#moveFrom")) == {"", "cat", "dog"}  # 確定タグは無く、使ったキーだけ


def test_leaving_the_editor_puts_lines_after_a_bare_key_on_its_line(page, imgs):
    # 値の無いキーの行（mirror:）の次からのキーの無い行は、空行か次のキーの行まで、そのキーの行に空白でつなぐ（else の物ごとの文）
    load_dir(page, imgs)
    page.fill("#sectionName", "else")
    page.click("#sectionForm button")
    expect(page.locator("#gridHead .section-name")).to_have_count(5)
    editor = open_editor(page, "a.png", "else")
    editor.fill("mirror:\nface reflects on mirror.\nball reflects on mirror.\n\nlamp: bright\ncurtain:\n- red, long")
    editor.evaluate("el => el.blur()")
    expect(cell(page, "a.png", "else").locator(".ln")).to_have_text(
        ["mirror: face reflects on mirror. ball reflects on mirror.", "lamp: bright", "curtain: red, long"])


def test_girl_a_and_b_have_head_after_looks_and_guy_does_not(page, imgs):
    # head（顔と髪）は girl だけ（A, B の付いた girl も）。ほかの段落は looks / clothes / body
    load_dir(page, imgs)
    page.fill("#sectionName", "girl")
    page.click("#sectionForm button")
    expect(page.locator("#gridHead .section-name")).to_have_count(5)
    for section in ["girl A", "girl B"]:
        expect(cell(page, "a.png", section).locator(".ln.empty")).to_have_text(["looks:", "head:", "clothes:", "body:"])
    expect(cell(page, "a.png", "guy").locator(".ln.empty")).to_have_text(["looks:", "clothes:", "body:"])


def test_adding_girl_twice_names_them_a_and_b(page, imgs):
    load_dir(page, imgs)
    page.fill("#sectionName", "girl")
    page.click("#sectionForm button")
    expect(page.locator("#gridHead .section-name")).to_have_count(5)
    assert section_names(page) == ["picture", "action", "girl A", "girl B", "guy"]  # 同じ種類は隣に並べる
    write(page, "a.png", "looks: smile", section="girl A")  # 入力のある girl が2人の行は、A, B の付いたボタン
    write(page, "a.png", "looks: sitting", section="girl B")
    expect(choice(page, "a.png", "girl B POV")).to_have_text("👧 B")
    pov = cell(page, "a.png", "picture").locator(".choice-row.pov .choice")
    expect(pov).to_have_text(["☓", "👥", "👧 A", "👧 B", "👨"])  # third-person が先頭


def test_view_buttons_toggle_and_clear(page, imgs):
    load_dir(page, imgs)
    choice(page, "a.png", "from behind").click()
    expect(picture_view(page, "a.png")).to_have_text("view: from behind")
    expect(choice(page, "a.png", "from behind")).to_have_class(re.compile(r"\bon\b"))
    choice(page, "a.png", "from front").click()
    expect(picture_view(page, "a.png")).to_have_text("view: from front")
    choice(page, "a.png", "from above").click()
    choice(page, "a.png", "girl POV").click()
    expect(picture_view(page, "a.png")).to_have_text("view: from front, from above, girl POV")

    cell(page, "a.png", "picture").locator('.choice.clear[data-group="camera0"]').click()
    expect(picture_view(page, "a.png")).to_have_text("view: from above, girl POV")
    choice(page, "a.png", "girl POV").click()
    expect(picture_view(page, "a.png")).to_have_text("view: from above")


def test_view_buttons_show_emoji_and_shot_sizes_are_one_group(page, imgs):
    load_dir(page, imgs)
    expect(choice(page, "a.png", "from front")).to_have_text("🧍")
    expect(choice(page, "a.png", "medium shot")).to_have_attribute("title", "medium shot")  # 語句はマウスを載せると見える
    choice(page, "a.png", "medium shot").click()
    choice(page, "a.png", "third-person POV").click()
    expect(picture_view(page, "a.png")).to_have_text("view: medium shot, third-person POV")
    choice(page, "a.png", "long shot").click()  # ショットの大きさは1つだけ。POV とは同時に選べる
    expect(picture_view(page, "a.png")).to_have_text("view: third-person POV, long shot")


def test_eye_level_sits_between_above_and_below(page, imgs):
    load_dir(page, imgs)
    vertical = cell(page, "a.png", "picture").locator('.choice:not(.clear)[data-group="camera1"]')
    expect(vertical).to_have_text(["🦅", "👁️", "🐛"])
    choice(page, "a.png", "eye level").click()
    expect(picture_view(page, "a.png")).to_have_text("view: eye level")
    choice(page, "a.png", "from below").click()  # 上下の組は1つだけ
    expect(picture_view(page, "a.png")).to_have_text("view: from below")


def test_close_up_with_a_target_lights_the_button_and_is_replaced(page, imgs):
    load_dir(page, imgs)
    write(page, "a.png", "view: close-up face, from below", section="picture")
    close_up = choice(page, "a.png", "close-up")
    expect(close_up).to_have_class(re.compile(r"\bon\b"))
    expect(close_up).to_have_attribute("title", "close-up face")  # 入っている語句が見える
    choice(page, "a.png", "portrait").click()
    expect(picture_view(page, "a.png")).to_have_text("view: from below, portrait")
    choice(page, "a.png", "close-up").click()  # 戻すと close-up だけ（対象は手で書き足す）
    expect(picture_view(page, "a.png")).to_have_text("view: from below, close-up")


def test_pov_buttons_show_letters_and_are_colored_by_gender(page, imgs):
    load_dir(page, imgs)
    expect(choice(page, "a.png", "guy POV")).to_have_text("👨")  # guy は最初からある
    page.fill("#sectionName", "guy")
    page.click("#sectionForm button")
    write(page, "a.png", "looks: sitting", section="guy A")  # 入力のある guy が2人の行は、A, B の付いたボタン
    write(page, "a.png", "looks: smile", section="guy B")
    expect(choice(page, "a.png", "guy B POV")).to_have_text("👨 B")
    expect(choice(page, "a.png", "third-person POV")).to_have_text("👥")

    girl, guy = choice(page, "a.png", "girl POV"), choice(page, "a.png", "guy A POV")
    expect(girl).to_have_class(re.compile(r"\bfemale\b"))
    expect(guy).to_have_class(re.compile(r"\bmale\b"))
    background = "el => getComputedStyle(el).backgroundColor"
    assert girl.evaluate(background) != guy.evaluate(background)


def test_pov_buttons_name_a_lone_person_without_the_letter(page, imgs):
    # 表に guy A・guy B があっても、その行で入力のある guy が1人（か0人）なら 👀 は guy POV だけ（キャプションも guy:）
    load_dir(page, imgs)
    page.fill("#sectionName", "guy")
    page.click("#sectionForm button")
    write(page, "a.png", "looks: sitting", section="guy A")

    def pov(name):
        return cell(page, name, "picture").locator(".choice-row.pov .choice")

    expect(pov("a.png")).to_have_text(["☓", "👥", "👧", "👨"])
    expect(pov("b.png")).to_have_text(["☓", "👥", "👧", "👨"])  # guy の入力が無い行も
    choice(page, "a.png", "guy POV").click()
    expect(picture_view(page, "a.png")).to_have_text("view: guy POV")
    write(page, "a.png", "looks: smile", section="guy B")  # 2人目を書くと、A, B の付いたボタン
    expect(pov("a.png")).to_have_text(["☓", "👥", "👧", "👨 A", "👨 B"])
    choice(page, "a.png", "guy B POV").click()  # POV は1つだけ（前の guy POV は外れる）
    expect(picture_view(page, "a.png")).to_have_text("view: guy B POV")


def test_emoji_buttons_are_as_wide_as_the_clear_button(page, imgs):
    load_dir(page, imgs)
    picture = cell(page, "a.png", "picture")
    clear = picture.locator(".choice.clear").first.bounding_box()["width"]
    for phrase in ["from front", "from above", "long shot", "third-person POV", "girl POV"]:
        assert abs(choice(page, "a.png", phrase).bounding_box()["width"] - clear) < 0.5, phrase


def test_view_button_applies_to_selected_rows(page, imgs):
    load_dir(page, imgs)
    row(page, "a.png").locator("td.thumb .tokens").click()
    row(page, "b.png").locator("td.thumb .tokens").click(modifiers=["Shift"])
    choice(page, "a.png", "close-up").click()  # 語句で指すので、表示が絵文字でもそのまま
    for name in ["a.png", "b.png"]:
        expect(picture_view(page, name)).to_have_text("view: close-up")
    expect(picture_view(page, "c.png")).to_have_class("ln empty")


def test_view_keeps_free_text(page, imgs):
    load_dir(page, imgs)
    write(page, "a.png", "view: focus on hands", section="picture")
    choice(page, "a.png", "close-up").click()
    expect(picture_view(page, "a.png")).to_have_text("view: focus on hands, close-up")


def test_adding_sections_quickly_keeps_the_next_name(page, imgs):
    load_dir(page, imgs)
    page.fill("#sectionName", "dog")
    page.click("#sectionForm button")
    page.fill("#sectionName", "cat")  # 1つ目の応答を待たずに次を打つ
    page.click("#sectionForm button")
    expect(page.locator("#gridHead .section-name")).to_have_count(6)
    assert section_names(page) == ["picture", "action", "girl", "guy", "dog", "cat"]


def test_clicking_beside_view_buttons_does_not_open_editor(page, imgs):
    load_dir(page, imgs)
    pov_row = cell(page, "a.png", "picture").locator(".choice-row").last
    box = pov_row.bounding_box()
    pov_row.click(position={"x": box["width"] - 4, "y": box["height"] / 2})  # 最後のボタンの右の余白
    expect(cell(page, "a.png", "picture").locator("textarea")).to_have_count(0)

    cell(page, "a.png", "picture").locator(".text").click()
    expect(field(page, "a.png", "place", "picture")).to_have_count(1)


def test_side_column_starts_folded_to_hint_and_remembers_opening(page, imgs):
    # 右端の列（hint・preview・hint_by_qwen）は見ることが少ないので、最初は「hint ▶」の幅に畳む（欄は空）。「hint ▶」で開き、
    # 開いた見出しの右端の ◀ で畳む。開いたか畳んだかは、プロジェクトごとにブラウザに覚える
    (imgs / "a.txt").write_text("1girl, solo, smile", encoding="utf-8")
    load_dir(page, imgs)
    head = page.locator("#gridHead th.hint-head")
    expect(head).to_have_text("hint ▶")
    expect(page.locator("#gridBody td.hint")).to_have_count(3)
    expect(page.locator("#gridBody td.hint *")).to_have_count(0)  # 欄は空（＋ hint も出さない）
    open_side(page)
    expect(page.locator("#gridHead .side-view.on")).to_have_text("hint")
    expect(head.locator(".fold-side")).to_have_text("◀")
    expect(row(page, "a.png").locator("td.hint textarea")).to_have_value("1girl, solo, smile")
    load_dir(page, imgs)  # 読み込み直しても開いたまま
    expect(row(page, "a.png").locator("td.hint textarea")).to_have_value("1girl, solo, smile")
    head.locator(".fold-side").click()  # ◀ で畳む
    expect(head).to_have_text("hint ▶")
    expect(page.locator("#gridBody td.hint textarea")).to_have_count(0)
    load_dir(page, imgs)  # 読み込み直しても畳んだまま
    expect(head).to_have_text("hint ▶")
    expect(page.locator("#gridBody td.hint *")).to_have_count(0)


def test_hint_column_shows_same_name_txt_read_only(page, imgs, tool):
    (imgs / "a.txt").write_text("1girl, solo, smile", encoding="utf-8")
    load_dir(page, imgs)
    open_side(page)
    expect(page.locator("#gridHead .side-view.on")).to_have_text("hint")  # hint があれば、最初は hint を出す
    hint = row(page, "a.png").locator("td.hint textarea")
    expect(hint).to_have_value("1girl, solo, smile")
    expect(hint).to_have_attribute("readonly", "")
    hint.click()
    assert hint.evaluate("el => [el.selectionStart, el.selectionEnd]") == [0, len("1girl, solo, smile")]
    expect(row(page, "a.png").locator("td.cell textarea")).to_have_count(0)  # 入力欄は開かない
    expect(row(page, "b.png").locator("td.hint textarea")).to_have_count(0)  # hint の無い画像は空の欄を出さない


def test_hint_shows_the_whole_text_and_can_be_folded(page, imgs):
    long_hint = ", ".join(f"tag{i}" for i in range(150))
    (imgs / "a.txt").write_text(long_hint, encoding="utf-8")
    load_dir(page, imgs)
    open_side(page)
    hint = row(page, "a.png").locator("td.hint textarea")
    expect(hint).to_have_value(long_hint)
    assert hint.evaluate("el => el.scrollHeight <= el.clientHeight + 1")  # 全文が見える（中でスクロールしない）

    row(page, "a.png").locator(".hint-toggle").click()  # 畳む
    expect(row(page, "a.png").locator("td.hint textarea")).to_have_count(0)
    expect(row(page, "a.png").locator(".hint-toggle")).to_have_text("＋ hint")

    load_dir(page, imgs)  # 読み込み直しても畳んだまま
    expect(row(page, "a.png").locator("td.hint textarea")).to_have_count(0)
    row(page, "a.png").locator(".hint-toggle").click()  # 開く
    expect(row(page, "a.png").locator("td.hint textarea")).to_have_value(long_hint)


CAPTION_A = "picture:\n  - characters: 1 girl\n\ngirl:\n  - looks: standing"


def test_without_hint_files_the_column_shows_the_caption_preview(page, imgs):
    # hint が無ければ、同じ列に preview（書き出すキャプション）を出す。欄を書き換えると、その行の preview もすぐ変わる
    load_dir(page, imgs)
    open_side(page)
    expect(page.locator("#gridHead th.hint-head .side-name")).to_have_text("preview")
    expect(page.locator("#gridHead .side-view")).to_have_count(0)  # 切り替えるものが無いのでボタンにしない
    preview = row(page, "a.png").locator("td.hint textarea")
    expect(preview).to_have_count(0)  # 入力の無い行の preview は空
    write(page, "a.png", "looks: standing")
    expect(preview).to_have_value(CAPTION_A)
    expect(preview).to_have_attribute("readonly", "")


def test_folded_side_column_stays_empty_while_writing(page, imgs):
    # 畳んだ右端の列は、欄を書き換えても空のまま（preview を出す列でも、開くまで描かない）
    load_dir(page, imgs)
    write(page, "a.png", "looks: standing")
    expect(cell(page, "a.png").locator(".ln:not(.empty)")).to_have_text(["looks: standing"])
    expect(row(page, "a.png").locator("td.hint *")).to_have_count(0)
    open_side(page)
    expect(row(page, "a.png").locator("td.hint textarea")).to_have_value(CAPTION_A)


def test_hint_and_preview_buttons_switch_the_column(page, imgs):
    # hint があれば、見出しの hint / preview のボタンで列の中身を切り替える（どちらを出すかはプロジェクトごとに覚える）
    (imgs / "a.txt").write_text("1girl, solo, smile", encoding="utf-8")
    load_dir(page, imgs)
    open_side(page)
    side = row(page, "a.png").locator("td.hint textarea")
    hint_button, preview_button = (page.locator(f'#gridHead .side-view[data-view="{view}"]') for view in ["hint", "preview"])
    expect(hint_button).to_have_class(re.compile(r"\bon\b"))
    expect(side).to_have_value("1girl, solo, smile")

    preview_button.click()
    expect(preview_button).to_have_class(re.compile(r"\bon\b"))
    expect(side).to_have_count(0)  # 入力の無い行の preview は空
    expect(row(page, "a.png").locator(".hint-toggle")).to_have_count(0)  # 畳むのは hint だけ
    load_dir(page, imgs)  # 読み込み直しても preview のまま
    expect(preview_button).to_have_class(re.compile(r"\bon\b"))
    write(page, "a.png", "looks: standing")
    expect(side).to_have_value(CAPTION_A)

    hint_button.click()
    expect(side).to_have_value("1girl, solo, smile")


def test_switching_hint_and_preview_keeps_the_first_whole_row_where_it_was(page, tmp_path):
    # hint と preview は行ごとに高さが違う。切り替えても、見えていた最初の行（上が切れていない行）を押す前と同じ位置に見せる
    tall = make_images(tmp_path / "imgs" / "tall", {f"r{i}.png": (100, 100) for i in range(8)})
    for i in range(8):  # hint は長く（行が高い）、preview は入力が無いので空（行が低い）
        (tall / f"r{i}.txt").write_text(", ".join(f"tag{j}" for j in range(200)), encoding="utf-8")
    load_dir(page, tall)
    open_side(page)
    head_bottom = "() => $('gridHead').querySelector('th').getBoundingClientRect().bottom"

    def below_head(name):
        return row(page, name).evaluate("tr => tr.getBoundingClientRect().top") - page.evaluate(head_bottom)

    page.evaluate("y => { $('imagesView').scrollTop += y; }", below_head("r3.png") - 30)  # r3 を見出しの 30px 下に
    assert abs(below_head("r3.png") - 30) <= 1
    for view in ["preview", "hint"]:  # 行き来しても同じ
        page.locator(f'#gridHead .side-view[data-view="{view}"]').click()
        expect(page.locator(f'#gridHead .side-view[data-view="{view}"]')).to_have_class(re.compile(r"\bon\b"))
        assert abs(below_head("r3.png") - 30) <= 2, view  # 押す前と同じ、見出しの 30px 下


def tall_rows(tmp_path, tags):
    """hint の長い 8 枚（行の高さは hint の列の幅で変わる。ほかの列を畳む・開くと hint の列の幅が変わる）"""
    tall = make_images(tmp_path / "imgs" / "tall", {f"r{i}.png": (100, 100) for i in range(8)})
    for i in range(8):
        (tall / f"r{i}.txt").write_text(", ".join(f"tag{j}" for j in range(tags)), encoding="utf-8")
    return tall


def below_head(page, name):
    """行の上端の、列の見出しの下端からの距離"""
    head = page.evaluate("() => $('gridHead').querySelector('th').getBoundingClientRect().bottom")
    return row(page, name).evaluate("tr => tr.getBoundingClientRect().top") - head


def test_folding_a_column_keeps_the_first_whole_row_where_it_was(page, tmp_path):
    # 列を畳む・開くと hint の列の幅が変わり、行の高さが変わる。見えていた最初の行（上が切れていない行）を、押す前と同じ位置に見せる
    page.set_viewport_size({"width": 1800, "height": 900})
    load_dir(page, tall_rows(tmp_path, 200))
    open_side(page)
    page.evaluate("y => { $('imagesView').scrollTop += y; }", below_head(page, "r3.png") - 30)  # r3 を見出しの 30px 下に
    assert abs(below_head(page, "r3.png") - 30) <= 1
    for expected in ["▶", "◀"]:  # 畳んで、開く
        fold_button(page, "action").click()
        expect(fold_button(page, "action")).to_have_text(expected)
        assert abs(below_head(page, "r3.png") - 30) <= 2, expected


def test_folding_the_side_column_keeps_the_first_whole_row_where_it_was(page, tmp_path):
    # 右端の列を畳む・開くと行の高さが変わる（hint の長い行）。見えていた最初の行（上が切れていない行）を、押す前と同じ位置に見せる
    page.set_viewport_size({"width": 1800, "height": 900})
    load_dir(page, tall_rows(tmp_path, 200))
    open_side(page)
    page.evaluate("y => { $('imagesView').scrollTop += y; }", below_head(page, "r3.png") - 30)  # r3 を見出しの 30px 下に
    assert abs(below_head(page, "r3.png") - 30) <= 1
    for expected in ["hint ▶", "◀"]:  # 畳んで、開く
        page.locator("#gridHead th.hint-head .fold-side").click()
        expect(page.locator("#gridHead th.hint-head .fold-side")).to_have_text(expected)
        assert abs(below_head(page, "r3.png") - 30) <= 2, expected


def test_pin_shows_the_row_written_last_right_below_the_head(page, tmp_path):
    # 2段目の右端の 📍（続きへ）: 最後に書き換えた行を、列の見出しのすぐ下に見せる。記録が無いうちは押せない。
    # その行が絞り込みで隠れていれば、絞り込みは変えずに知らせるだけ
    page.set_viewport_size({"width": 1440, "height": 800})
    load_dir(page, tall_rows(tmp_path, 200))
    open_side(page)
    pin = page.locator("#tools #resumeButton")
    expect(pin).to_have_text("📍")
    expect(pin).to_be_disabled()
    expect(page.locator("#removeDeadButton")).to_have_text("削除済みを消す")  # 📍 の場所を空けるため短く
    write(page, "r5.png", "looks: smile")
    write(page, "r2.png", "looks: sitting")
    page.evaluate("() => { $('imagesView').scrollTop = 0; }")
    expect(pin).to_have_attribute("title", re.compile("r2.png"))
    pin.click()
    assert abs(below_head(page, "r2.png")) <= 1
    page.locator('#markFilters .filter-btn:not(.without)[data-kind="one"][data-mark="0"]').click()  # A の行だけ（無い）
    pin.click()
    expect(page.locator("#status")).to_contain_text("r2.png")
    expect(page.locator("#status")).to_contain_text("隠れて")


def test_token_jump_shows_the_lowest_shown_row_with_100_tokens_or_more_right_below_the_head(page, tmp_path):
    # 📍のすぐ右の💯: 表に見えている行（絞り込みに合う行）のうち、トークン数が100以上の一番下の行を、列の見出しのすぐ下に見せる。
    # 当てはまる行が無ければ押せない。行先の画像の名前はボタンの説明に出す
    page.set_viewport_size({"width": 1440, "height": 800})
    load_dir(page, tall_rows(tmp_path, 200))
    open_side(page)
    jump = page.locator("#tools #tokenJumpButton")
    expect(jump).to_have_text("💯")
    expect(jump).to_be_disabled()
    pin, box = page.locator("#resumeButton").bounding_box(), jump.bounding_box()
    assert 0 <= box["x"] - (pin["x"] + pin["width"]) <= 4 and abs(box["y"] - pin["y"]) < 1  # 📍のすぐ右
    many = "looks: " + ", ".join(f"w{i}" for i in range(60))
    write(page, "r2.png", many)
    write(page, "r5.png", many)
    write(page, "r6.png", "looks: smile")
    expect(jump).to_have_attribute("title", re.compile("r5.png"))
    tokens = {name: int(row(page, name).locator("td.thumb .tokens").inner_text().split("/")[0]) for name in ["r5.png", "r6.png"]}
    assert tokens["r5.png"] >= 100 > tokens["r6.png"]
    page.evaluate("() => { $('imagesView').scrollTop = 0; }")
    jump.click()
    assert abs(below_head(page, "r5.png")) <= 1
    set_tokens = "([name, n]) => { state.rows.find(r => r['サムネイル'] === name).tokens = n; renderTable(); }"  # 表を描き直すと、行先も変わる
    page.evaluate(set_tokens, ["r5.png", 99])  # 99は当てはまらない
    expect(jump).to_have_attribute("title", re.compile("r2.png"))
    page.evaluate(set_tokens, ["r5.png", 100])  # 100ちょうどは当てはまる
    expect(jump).to_have_attribute("title", re.compile("r5.png"))
    row(page, "r2.png").locator('.mark-btn[data-kind="one"][data-mark="0"]').click()  # 絞り込みで隠れた行は数えない
    a_filter = page.locator('#markFilters .filter-btn:not(.without)[data-kind="one"][data-mark="0"]')
    a_filter.click()
    expect(row(page, "r5.png")).to_be_hidden()
    expect(jump).to_have_attribute("title", re.compile("r2.png"))
    page.evaluate("() => { $('imagesView').scrollTop = 0; }")
    jump.click()
    assert abs(below_head(page, "r2.png")) <= 1
    row(page, "r2.png").locator('.mark-btn[data-kind="one"][data-mark="0"]').click()  # Aを外すと隠れて、当てはまる行が無くなる
    expect(row(page, "r2.png")).to_be_hidden()
    expect(jump).to_be_disabled()
    a_filter.click()  # 絞り込みを外すと、また押せる
    expect(jump).to_have_attribute("title", re.compile("r5.png"))
    expect(jump).to_be_enabled()


def test_token_jump_counts_deleted_rows_only_while_they_are_shown(page, tmp_path, trash):
    # 削除済みの行は、削除済み表示のときだけ💯の行先になる（削除済み表示を切り替えると、行先も変わる）
    page.set_viewport_size({"width": 1440, "height": 800})
    load_dir(page, tall_rows(tmp_path, 10))
    expect(page.locator("#showDead")).to_be_checked()
    many = "looks: " + ", ".join(f"w{i}" for i in range(60))
    write(page, "r2.png", many)
    write(page, "r6.png", many)
    jump = page.locator("#tokenJumpButton")
    expect(jump).to_have_attribute("title", re.compile("r6.png"))
    row(page, "r2.png").locator("td.thumb .tokens").click()
    row(page, "r6.png").locator("td.thumb .tokens").click()
    expect(page.locator("#moveButton")).to_have_text("実行1行")
    page.locator("#deleteImagesButton").hover()
    page.mouse.down()
    page.wait_for_timeout(1300)
    page.mouse.up()
    expect(row(page, "r6.png")).to_have_class(re.compile(r"\bdead\b"))
    expect(jump).to_have_attribute("title", re.compile("r6.png"))  # 削除済み表示のときは数える
    page.locator("#showDead").uncheck()
    expect(jump).to_have_attribute("title", re.compile("r2.png"))
    page.locator("#showDead").check()
    expect(jump).to_have_attribute("title", re.compile("r6.png"))


def test_token_jump_pressed_while_writing_waits_for_the_new_token_count(page, tmp_path):
    # 入力中にそのまま💯を押しても、送った入力のトークン数が戻ってから行先を決める（入力した行が100以上になれば、その行へ）
    page.set_viewport_size({"width": 1440, "height": 800})
    load_dir(page, tall_rows(tmp_path, 200))
    open_side(page)
    many = "looks: " + ", ".join(f"w{i}" for i in range(60))
    write(page, "r2.png", many)
    jump = page.locator("#tokenJumpButton")
    expect(jump).to_have_attribute("title", re.compile("r2.png"))
    page.evaluate("""() => { const send = postJson;
        postJson = async (url, payload) => {
            if (url === '/update_text') await new Promise(r => setTimeout(r, 500));  // 入力の戻りを0.5秒遅らせる
            return send(url, payload);
        }; }""")
    other = open_editor(page, "r6.png")
    for key_field in cell(page, "r6.png", "girl").locator('textarea:not([data-key=""])').all():
        key_field.fill("")
    other.fill(many)
    page.evaluate("() => { $('imagesView').scrollTop = 0; }")
    jump.click()  # 押すと入力欄から外れて、入力を送る（戻りは0.5秒後）
    page.wait_for_function("""() => {
        const head = $('gridHead').querySelector('th').getBoundingClientRect().bottom;
        const tr = rowElement(state.rows.find(r => r['サムネイル'] === 'r6.png').index);
        return Math.abs(tr.getBoundingClientRect().top - head) <= 1;
    }""", timeout=3000)


def test_opening_a_folded_cell_keeps_that_row_where_it_was(page, tmp_path):
    # 畳んだ列の欄をクリックすると、列が開いて編集が始まる。クリックした行を、押す前と同じ位置に見せる
    page.set_viewport_size({"width": 1800, "height": 900})
    load_dir(page, tall_rows(tmp_path, 120))
    open_side(page)
    fold_button(page, "guy").click()
    page.evaluate("y => { $('imagesView').scrollTop += y; }", below_head(page, "r2.png") - 30)
    before = below_head(page, "r3.png")
    cell(page, "r3.png", "guy").click()
    expect(field(page, "r3.png", "looks", "guy")).to_be_focused()
    assert abs(below_head(page, "r3.png") - before) <= 2


def option_values(page, selector):
    return page.locator(f"{selector} option").evaluate_all("els => els.map(e => e.value)")


def test_editing_selects_the_row(page, imgs):
    load_dir(page, imgs)
    cell(page, "b.png").click()
    expect(row(page, "b.png")).to_have_class("selected")
    expect(page.locator("#moveButton")).to_have_text("実行1行")


def test_phrase_form_is_always_shown_and_asks_for_rows_when_none_is_selected(page, imgs):
    # 帯の語句の操作は、行を選んでいないときも出ている（実行0行）。行を選ばずに実行すると、行を選ぶよう伝え、何も変えない
    load_dir(page, imgs)
    expect(page.locator("#moveForm")).to_be_visible()
    expect(page.locator("#moveButton")).to_have_text("実行0行")
    for mode, target in [("move", "body"), ("replace", "smile"), ("add", None), ("remove", None)]:
        page.evaluate("() => setStatus('')")
        phrase_op(page, mode, "girl", "looks", "standing", target)
        expect(page.locator("#status")).to_have_text("行を選んでください")
    expect(filled(page, "a.png")).to_have_count(0)


def test_phrase_keys_follow_the_mode_and_the_section(page, imgs):
    # キーの選択肢: 移す・置換は段落のキー（actionは（キーなし）だけ）。移す先は、移す元のほかのキー（同じキーの置き換えは置換で）。
    # 追加・削除は確定タグ・使ったキー・（キーなし）
    load_dir(page, imgs)
    expect(page.locator("#moveMode")).to_have_value("move")  # 最初は移す・先頭の段落・先頭のキー
    expect(page.locator("#moveSection")).to_have_value("picture")
    expect(page.locator("#moveFrom")).to_have_value("place")
    assert option_values(page, "#moveTo") == ["vibes", "view", "extra", "overlay"]
    page.select_option("#moveSection", "girl")
    assert option_values(page, "#moveFrom") == ["looks", "head", "clothes", "body"]
    page.select_option("#moveFrom", "head")
    assert option_values(page, "#moveTo") == ["looks", "clothes", "body"]
    page.select_option("#moveSection", "action")
    assert option_values(page, "#moveFrom") == [""] and option_values(page, "#moveTo") == []
    page.select_option("#moveMode", "add")
    for section, keys in [("picture", ["place", "vibes", "view", "extra", "overlay", ""]),
                          ("girl", ["looks", "head", "clothes", "body", ""]), ("guy", ["looks", "clothes", "body", ""]),
                          ("action", [""])]:
        page.select_option("#moveSection", section)
        assert option_values(page, "#moveFrom") == keys, section


def test_phrase_sections_join_a_and_b_only_for_move_and_replace(page, imgs):
    # 段落の選択肢: 移す・置換はA, Bを除いた名前（girl＝girl A・girl B）、追加・削除は段落ごと。モードを変えると、
    # 選んでいた段落の名前に合わせる（girl B → girl → girl A）
    load_dir(page, imgs)
    page.fill("#sectionName", "girl")
    page.click("#sectionForm button")
    expect(page.locator("#gridHead .section-name")).to_have_count(5)
    joined, each = ["picture", "action", "girl", "guy"], ["picture", "action", "girl A", "girl B", "guy"]
    for mode, sections in [("move", joined), ("replace", joined), ("add", each), ("remove", each)]:
        page.select_option("#moveMode", mode)
        assert option_values(page, "#moveSection") == sections, mode
    page.select_option("#moveSection", "girl B")
    page.select_option("#moveMode", "move")
    expect(page.locator("#moveSection")).to_have_value("girl")
    page.select_option("#moveMode", "add")
    expect(page.locator("#moveSection")).to_have_value("girl A")


def test_move_on_action_asks_for_replace(page, imgs):
    # actionはキーが無いので、移す先のキーが無い。移すで実行すると、置換を使うよう伝える（何も変えない）
    load_dir(page, imgs)
    write(page, "a.png", "girl waves.", section="action")
    expect(page.locator("#moveButton")).to_have_text("実行1行")  # 入力欄を開いた行は選択中
    page.select_option("#moveSection", "action")
    page.fill("#movePhrase", "girl waves")
    page.click("#moveButton")
    expect(page.locator("#status")).to_have_text("actionはキーが無いので、置換を使ってください")
    expect(filled(page, "a.png", "action")).to_have_text(["girl waves."])


def test_add_phrase_suggestions_follow_the_key(page, imgs):
    load_dir(page, imgs)
    write(page, "b.png", "body: long hair")
    wait_for_phrase(page, "long hair")
    row(page, "a.png").locator("td.thumb .tokens").click()
    page.select_option("#moveMode", "add")
    page.select_option("#moveSection", "girl")
    page.select_option("#moveFrom", "body")
    page.locator("#movePhrase").press_sequentially("lh")
    expect(page.locator("#suggestions li.active")).to_contain_text("long hair")
    page.locator("#movePhrase").press("Enter")
    assert page.locator("#movePhrase").input_value() == "long hair, "
    page.click("#moveButton")
    expect(filled(page, "a.png")).to_have_text(["body: long hair"])


def test_deselect_needs_a_long_press(page, imgs):
    load_dir(page, imgs)
    row(page, "a.png").locator("td.thumb .tokens").click()
    row(page, "c.png").locator("td.thumb .tokens").click(modifiers=["Shift"])
    page.click("#deselectButton")
    expect(page.locator("#status")).to_have_text("1秒長押しすると、選択を解除します")
    expect(page.locator("#moveButton")).to_have_text("実行3行")

    page.locator("#deselectButton").hover()
    page.mouse.down()
    page.wait_for_timeout(1300)
    page.mouse.up()
    expect(page.locator("#status")).to_have_text("選択を解除しました")
    expect(page.locator("#deselectButton")).to_be_hidden()
    expect(page.locator("#gridBody tr.selected")).to_have_count(0)


def test_selecting_rows_does_not_shift_the_table(page, imgs):
    # 行を選んでも、帯の高さは変わらず、表はずれない（窓の幅1440px。2段目の語句の操作はいつも出ている。3段目は選択解除が出ても1段）
    page.set_viewport_size({"width": 1440, "height": 800})
    load_dir(page, imgs)
    before = page.locator("#grid").bounding_box()["y"]
    row(page, "a.png").locator("td.thumb .tokens").click()
    expect(page.locator("#moveButton")).to_have_text("実行1行")
    assert page.locator("#grid").bounding_box()["y"] == before


def test_phrase_form_lines_up_and_keeps_its_width_in_every_mode(page, imgs):
    # 2段目の帯の語句の操作: モード（移動・置換・追加・削除）・段落・キー・語句・→・移す先のキー・実行N行の順に、📍と同じ1行に並ぶ
    # （窓の幅1440px）。移す先のキーは移すのときだけ出し、置換ではその場所に置換後の語句を出す。追加・削除では→も隠す。
    # 隠した欄も場所は取り、実行の位置は変わらない。一括入力の欄は語句の操作に、選択N行は実行のボタン（実行N行）にまとめた
    page.set_viewport_size({"width": 1440, "height": 800})
    load_dir(page, imgs)
    expect(page.locator("#moveMode option")).to_have_text(["移動", "置換", "追加", "削除"])
    expect(page.locator("#moveButton")).to_have_text("実行0行")
    expect(page.locator("#bulkForm")).to_have_count(0)
    expect(page.locator("#selectionInfo")).to_have_count(0)
    order = ["#moveMode", "#moveSection", "#moveFrom", "#movePhrase", "#moveArrow", "#moveTo", "#moveButton",
             "#resumeButton", "#tokenJumpButton"]
    boxes = [page.locator(s).bounding_box() for s in order]
    assert [b["x"] for b in boxes] == sorted(b["x"] for b in boxes)
    assert all(b["y"] < boxes[0]["y"] + boxes[0]["height"] for b in boxes)  # 下の段に落ちない
    button = page.locator("#moveButton").bounding_box()
    shown = {"move": ["#moveArrow", "#moveTo"], "replace": ["#moveArrow", "#moveNew"], "add": [], "remove": []}
    for mode, visible in shown.items():
        page.select_option("#moveMode", mode)
        for selector in ["#moveArrow", "#moveTo", "#moveNew"]:
            if selector in visible:
                expect(page.locator(selector)).to_be_visible()
            else:
                expect(page.locator(selector)).to_be_hidden()
        assert page.locator("#moveButton").bounding_box() == button, mode  # 実行の位置は変わらない
    target, new = page.locator("#moveTo").bounding_box(), page.locator("#moveNew").bounding_box()
    assert abs(target["x"] - new["x"]) < 0.5  # 置換後の語句は、移す先のキーの場所に出る


def test_select_all_and_deselect_sit_by_select_visible_and_mark_clears_on_the_filter_bar(page, imgs):
    # 3段目の帯で「表示中を選択」の右に全選択、その右に選択解除（行を選んでいる間だけ）を、同じ大きさで並べる。
    # マークのクリアは3段目の帯（絞り込みと一緒）の右端に、2つを縦に積む（絞り込みのボタンの2段と同じく、帯の高さの中に収める）
    load_dir(page, imgs)
    expect(page.locator("#selectVisibleButton")).to_have_text("表示中を選択")
    expect(page.locator("#selectAllButton")).to_have_text("全選択")
    expect(page.locator("#deselectButton")).to_be_hidden()
    expect(page.locator("#markTools .clear-marks .hold")).to_have_count(2)
    row(page, "a.png").locator("td.thumb .tokens").click()
    boxes = [page.locator(s).bounding_box() for s in ["#selectVisibleButton", "#selectAllButton", "#deselectButton"]]
    for left, right in zip(boxes, boxes[1:]):
        assert abs(left["y"] - right["y"]) < 0.5 and abs(left["height"] - right["height"]) < 0.5
        assert 0 < right["x"] - (left["x"] + left["width"]) <= 12  # すぐ右
    clear = page.locator("#markTools .clear-marks").bounding_box()
    tools = page.locator("#markTools").bounding_box()
    assert tools["x"] + tools["width"] - (clear["x"] + clear["width"]) <= 13  # 右端（帯の余白 12px）
    one, many = (page.locator(f'#markTools .clear-marks .hold[data-column="{c}"]').bounding_box() for c in ["mark", "marks"])
    assert abs(one["x"] - many["x"]) < 0.5 and abs(one["width"] - many["width"]) < 0.5  # 縦に積み、幅をそろえる
    assert one["y"] + one["height"] <= many["y"] and many["y"] + many["height"] <= tools["y"] + tools["height"] - 8  # 帯の中で上下に
    filters = page.locator("#markFilters").bounding_box()
    assert abs(clear["height"] - filters["height"]) <= 2  # 絞り込みのボタンの2段と同じ高さ


def test_hold_button_fills_while_pressed_and_resets_when_released_early(page, imgs):
    load_dir(page, imgs)
    row(page, "a.png").locator("td.thumb .tokens").click()
    button = page.locator("#deselectButton")
    button.hover()
    page.mouse.down()
    expect(button).to_have_class("hold holding")
    page.wait_for_timeout(500)
    width = button.evaluate("el => parseFloat(getComputedStyle(el, '::before').width)")
    assert 0 < width < button.evaluate("el => el.getBoundingClientRect().width")  # 途中まで伸びている
    page.mouse.up()
    expect(button).to_have_class("hold")
    expect(page.locator("#moveButton")).to_have_text("実行1行")  # 1秒未満で離したので解除しない
