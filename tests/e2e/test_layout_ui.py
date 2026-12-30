"""列幅とマークの並び（Playwright）"""
import re

import pytest

import app as pictag
from helpers import make_images, word_tokenizer
from tokens import TokenCounter

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = pytest.mark.e2e


@pytest.fixture(autouse=True)
def tokens(monkeypatch):
    # 実物のトークナイザーは取りに行かず、空白と記号で区切る小さなもので数える
    monkeypatch.setattr(pictag, "token_counter", TokenCounter(word_tokenizer()))


@pytest.fixture
def imgs(tmp_path):
    return make_images(tmp_path / "imgs" / "proj", {"a.png": (100, 100), "b.png": (100, 100)})


def load_dir(page, imgs, width=1800):
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(page.base_url)
    page.fill("#imageDir", str(imgs))
    page.click("#loadButton")
    expect(page.locator("#gridBody tr")).to_have_count(2)


def td(page, selector, name="a.png"):
    return page.locator(f'#gridBody tr[data-name="{name}"] {selector}')


def width(locator):
    return locator.bounding_box()["width"]


def overflow(page):
    """表の横のはみ出し（px）"""
    return page.evaluate("() => $('imagesView').scrollWidth - $('imagesView').clientWidth")


def open_side(page):
    """右端の列（hint・preview）を開く（最初は「hint ▶」の幅に畳んである）"""
    page.locator("#gridHead th.side-folded .fold-side").click()
    expect(page.locator("#gridHead th.side-folded")).to_have_count(0)


def picture_widths(page):
    """picture の欄の幅と、🎥 の行を1行に並べたときの幅（ショットの大きさの組の右端 + 10px + 枠線。折り返していても、行の中身の幅を足して出す）"""
    return page.evaluate("""() => {
        const td = document.querySelector('#gridBody tr[data-name="a.png"] td.cell[data-section="picture"]');
        const row = td.querySelector('.choice-row.camera');
        const items = [...row.children].map(el => el.getBoundingClientRect().width);
        const line = items.reduce((sum, w) => sum + w, 0) + parseFloat(getComputedStyle(row).columnGap) * (items.length - 1);
        const left = row.getBoundingClientRect().left - td.getBoundingClientRect().left;
        return [td.getBoundingClientRect().width, left + line + 10 + parseFloat(getComputedStyle(td).borderRightWidth)];
    }""")


def test_marks_are_four_columns_of_twelve(page, imgs):
    load_dir(page, imgs)

    def box(selector):
        return td(page, selector).bounding_box()

    a, star, one = box('.mark-btn[data-kind="one"][data-mark="0"]'), box('.mark-btn[data-kind="many"][data-mark="0"]'), box('.mark-auto[data-mark="0"]')
    thirteen = box('.mark-auto[data-mark="12"]')
    last_one, last_many = box('.mark-btn[data-kind="one"][data-mark="11"]'), box('.mark-btn[data-kind="many"][data-mark="11"]')
    twelve, last_auto = box('.mark-auto[data-mark="11"]'), box('.mark-auto[data-mark="23"]')
    # 左からA〜L、★〜♤、①〜⑫、⑬〜㉔（12個ずつ縦に並べる）
    assert abs(a["y"] - star["y"]) < 0.5 and abs(a["y"] - one["y"]) < 0.5 and abs(a["y"] - thirteen["y"]) < 0.5
    assert a["x"] < star["x"] < one["x"] < thirteen["x"]
    assert a["y"] < box('.mark-btn[data-kind="one"][data-mark="1"]')["y"] < last_one["y"]
    assert all(abs(last_one["y"] - b["y"]) < 0.5 for b in (last_many, twelve, last_auto))
    assert width(td(page, "td.marks")) <= 116  # ボタン4つ分


def test_picture_column_is_66_percent_of_one_camera_line_and_keeps_its_width_while_editing(page, imgs):
    # 🎥 の行を1行に並べた幅（ショットの大きさの組の右端 + 10px）の 66%。🎥 はショットの大きさの組だけ2段目に折り返す
    # （右端の列を開いているとき。畳んでいるときは、空いた幅を足す）
    load_dir(page, imgs)
    open_side(page)
    picture, line = picture_widths(page)
    assert abs(picture - line * 0.66) <= 1.5
    groups = [td(page, ".choice-row.camera .group").nth(i).bounding_box()["y"] for i in range(3)]
    assert abs(groups[1] - groups[0]) < 1 and groups[2] > groups[0] + 10
    cell = td(page, 'td.cell[data-section="picture"]')
    cell.locator(".text").click()
    expect(cell.locator("textarea").first).to_be_visible()
    assert abs(width(cell) - picture) < 0.5


def test_hint_takes_the_rest_of_the_width(page, imgs):
    (imgs / "a.txt").write_text("1girl, solo, smile", encoding="utf-8")
    load_dir(page, imgs)
    open_side(page)
    assert overflow(page) == 0
    picture, line = picture_widths(page)
    assert abs(picture - line * 0.66) <= 1.5
    natural = 220 + line - picture  # pictureが空けた幅を足したactionの幅
    action = width(td(page, 'td.cell[data-section="action"]'))
    assert abs(action - natural * 0.84) <= 1.5  # actionはその84%
    for section in ["girl", "guy"]:  # ほかの段落は、tokenの欄（56px）をサムネイルの欄にまとめて空いた幅と、actionの空けた16%を等分して受け取る
        assert abs(width(td(page, f'td.cell[data-section="{section}"]')) - (220 + (56 + natural - action) / 2)) <= 1.5, section
    assert abs(width(td(page, "td.thumb")) - (width(td(page, "td.thumb img")) + 13)) <= 0.5  # 上の1行はサムネイルの幅に収まる
    assert width(td(page, "td.hint")) > 400  # 残りは hint（最小は 220）


def test_tokens_sit_in_one_line_above_the_thumbnail(page, imgs):
    # tokenの列は無く、サムネイルの欄の上の1行に「トークン数/上限」（ファイル名は出さない。サムネイルに載せると見える）
    load_dir(page, imgs)
    expect(page.locator("#gridHead th").nth(1)).to_have_text("マーク")
    line, img = td(page, "td.thumb .thumb-line"), td(page, "td.thumb img")
    expect(line.locator(".tokens")).to_have_text("0/507")
    expect(line).not_to_contain_text("a.png")
    expect(img).to_have_attribute("title", "a.png")
    box = line.bounding_box()
    assert box["y"] + box["height"] <= img.bounding_box()["y"] + 0.5 and box["height"] < 24  # サムネイルの上に1行


def test_clicking_the_thumbnail_cell_outside_the_image_selects_the_row(page, imgs):
    # 行を選ぶのは、サムネイルの欄の画像とボタンの外（上の1行のトークン数や、サムネイルの下の空き）
    load_dir(page, imgs)
    td(page, "td.thumb .tokens").click()
    expect(page.locator("#gridBody tr.selected")).to_have_count(1)
    expect(page.locator('#gridBody tr[data-name="a.png"]')).to_have_class(re.compile(r"\bselected\b"))
    box = td(page, "td.thumb", "b.png").bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] - 4)  # サムネイルの下の空き
    expect(page.locator('#gridBody tr[data-name="b.png"]')).to_have_class(re.compile(r"\bselected\b"))
    expect(page.locator("#gridBody tr.selected")).to_have_count(1)


def test_thumbnail_is_a_square_as_tall_as_the_picture_cell_but_the_overlay_line(page, imgs):
    # pictureの欄の中身（キーの名前の行からボタンの下まで）から、overlayの行を除いた高さの正方形（overlayは多くの行で空なので、
    # その1行ではサムネイルの欄を広げない）。マークの列（12段）の方が高い行では、行はサムネイルより高い
    load_dir(page, imgs)
    img = td(page, "td.thumb img").bounding_box()
    text = td(page, 'td.cell[data-section="picture"] .text').bounding_box()
    choices = td(page, 'td.cell[data-section="picture"] .choices').bounding_box()
    overlay = td(page, 'td.cell[data-section="picture"] .text .key[data-key="overlay"]')
    expect(overlay).to_contain_text("overlay:")
    assert abs(img["width"] - img["height"]) < 0.5
    assert abs(img["height"] - (choices["y"] + choices["height"] - text["y"] - overlay.bounding_box()["height"])) <= 1.5


def test_thumbnail_keeps_its_size_when_picture_values_are_written(page, imgs):
    # 表示中の欄はキーの名前の下に値を出すが、サムネイルは値の行の分では大きくしない（列を広げない）
    load_dir(page, imgs)
    size = td(page, "td.thumb img").bounding_box()["height"]
    text = td(page, 'td.cell[data-section="picture"] .text').bounding_box()["height"]
    for name in ["a.png", "b.png"]:  # サムネイルは見えている行でいちばん低い picture に合わせるので、全行に書く
        td(page, 'td.cell[data-section="picture"] .text', name).click()
        td(page, 'textarea[data-key="place"]', name).fill("ship bow")
        td(page, 'textarea[data-key="vibes"]', name).fill("romantic")
        page.evaluate("document.activeElement.blur()")
    page.locator('#gridHead th[data-section="guy"] .fold-section').click()  # 表を描き直す（サムネイルを測り直す）
    assert td(page, 'td.cell[data-section="picture"] .text').bounding_box()["height"] > text + 30  # 値の行が増えた
    assert abs(td(page, "td.thumb img").bounding_box()["height"] - size) < 0.5


def test_without_hint_the_preview_takes_the_rest_of_the_width(page, imgs):
    load_dir(page, imgs)  # hint が無くても、同じ列に preview を出す
    open_side(page)
    assert overflow(page) == 0
    picture, line = picture_widths(page)
    natural = 220 + line - picture
    action = width(td(page, 'td.cell[data-section="action"]'))
    assert abs(action - natural * 0.84) <= 1.5  # hintがあるときと同じ
    for section in ["girl", "guy"]:
        assert abs(width(td(page, f'td.cell[data-section="{section}"]')) - (220 + (56 + natural - action) / 2)) <= 1.5, section
    assert width(td(page, "td.hint")) > 400  # 残りは preview
    assert abs(picture - line * 0.66) <= 1.5  # picture は広げない


# 表が画面の幅いっぱいで（右に地の色を出さない）、はみ出していない
FILLED = ("() => Math.abs($('grid').getBoundingClientRect().right - $('imagesView').clientWidth) <= 1 && "
          "$('imagesView').scrollWidth <= $('imagesView').clientWidth")


def test_side_column_starts_folded_as_narrow_as_hint_and_gives_the_rest_to_columns_but_action(page, imgs):
    # 右端の列（hint・preview）は最初は「hint ▶」の幅に畳む。表は画面の幅いっぱいのままで、空いた幅は picture から else までの
    # 畳んでいない列（action を除く）に等分して渡す（端数は右端の列へ）。長い語句を書いても、段落の列は広げない
    (imgs / "a.txt").write_text("1girl, solo, smile", encoding="utf-8")
    load_dir(page, imgs)
    head = page.locator("#gridHead th.hint-head")
    expect(head).to_have_text("hint ▶")
    td(page, 'td.cell[data-section="girl"] .text').click()
    td(page, 'textarea[data-key="looks"]').fill(", ".join(f"long phrase number {i}" for i in range(12)))
    page.evaluate("document.activeElement.blur()")
    expect(td(page, 'td.cell[data-section="girl"] textarea')).to_have_count(0)
    assert width(head) <= width(head.locator(".fold-side")) + 20  # 「hint ▶」と左右の余白（と等分の端数）だけ
    assert page.evaluate(FILLED)
    girl, guy = (width(td(page, f'td.cell[data-section="{s}"]')) for s in ["girl", "guy"])
    action = width(td(page, 'td.cell[data-section="action"]'))
    share = action / 0.84 - action  # actionの空けた16%（actionは元の幅の84%）
    give = girl - 220 - (56 + share) / 2  # tokenの欄をまとめて空いた幅（56px）とactionの空けた幅を、girlとguyで等分した上に
    assert give > 100 and abs(guy - girl) <= 1  # girl と guy に同じだけ
    picture, line = picture_widths(page)
    assert abs(picture - give - line * 0.66) <= 1.5  # picture にも同じだけ
    assert abs(action - (220 + line - (picture - give)) * 0.84) <= 1.5  # actionには渡さない（元の幅の84%のまま）

    page.locator('#gridHead th[data-section="guy"] .fold-section').click()  # 畳んだ列には渡さず、picture と girl で分ける
    expect(page.locator('#gridHead th[data-section="guy"]')).to_have_class("folded")
    assert page.evaluate(FILLED)
    assert width(td(page, 'td.cell[data-section="girl"]')) - 220 - 56 - share > give + (220 - 28) / 2 - 1.5  # まとめて空いた幅はgirlだけに


def test_folded_action_gives_none_of_its_share(page, imgs):
    # actionを畳んでいるときは、actionの空けた16%は配らない（girlとguyは、tokenの欄をまとめて空いた幅だけを受け取る）
    load_dir(page, imgs)
    open_side(page)
    page.locator('#gridHead th[data-section="action"] .fold-section').click()
    expect(page.locator('#gridHead th[data-section="action"]')).to_have_class("folded")
    for section in ["girl", "guy"]:
        assert round(width(td(page, f'td.cell[data-section="{section}"]'))) == 220 + 28, section


def test_folded_side_column_shares_the_rest_again_when_the_width_changes(page, imgs):
    # 窓の幅を変えたときと、共用辞書の画面から戻ったときも、空いた幅を配り直す（右に地の色を出さず、はみ出さない）
    load_dir(page, imgs)
    girl = td(page, 'td.cell[data-section="girl"]')
    before = width(girl)
    page.set_viewport_size({"width": 1500, "height": 800})
    page.wait_for_function(FILLED)
    narrowed = width(girl)
    assert before - narrowed >= 300 / 3 - 1.5  # 狭めた分を picture・girl・guy で分けて減らす（picture が高くなればサムネイルの分も）
    assert abs(width(td(page, 'td.cell[data-section="guy"]')) - narrowed) <= 1
    page.click('.tab[data-view="dictionary"]')
    page.click('.tab[data-view="images"]')
    page.wait_for_function(FILLED)
    assert abs(width(girl) - narrowed) <= 1  # 戻っても同じ（窓の幅を変えたときも、サムネイルまで測り直している）
    assert width(page.locator("#gridHead th.hint-head")) <= width(page.locator("#gridHead .fold-side")) + 20


def test_thumbnail_zoom_does_not_borrow_from_the_folded_side_column(page, imgs):
    # 右端の列を畳んでいるときは、増えた幅を picture より右の畳んでいない段落の列だけで分ける（畳んだ右端の列は変えない）
    load_dir(page, imgs)
    head = page.locator("#gridHead th.hint-head")
    img = td(page, "td.thumb img")
    columns = {"action": td(page, 'td.cell[data-section="action"]'), "girl": td(page, 'td.cell[data-section="girl"]'),
               "guy": td(page, 'td.cell[data-section="guy"]')}
    size, side = width(img), width(head)
    before = {name: width(column) for name, column in columns.items()}
    page.locator("#gridHead .thumb-zoom").click()
    expect(page.locator("#gridHead .thumb-zoom")).to_have_text("◀")
    assert abs(width(img) - size * 1.5) <= 1
    for name, column in columns.items():  # 増えた幅（0.5 倍）を3つの列で分ける
        assert abs(before[name] - width(column) - size * 0.5 / 3) <= 1.5, name
    assert abs(width(head) - side) < 0.5


def test_thumbnail_zooms_in_with_width_from_unfolded_columns_right_of_picture(page, imgs):
    # サムネイルの見出しの ▶ で 1.5 倍に広げる。増えた幅は、picture より右の畳んでいない列（開いている右端の列も）から同じだけずつ借りる。
    # ◀ で戻す
    load_dir(page, imgs)
    open_side(page)
    page.locator('#gridHead th[data-section="guy"] .fold-section').click()  # 畳んだ列からは借りない
    expect(page.locator('#gridHead th[data-section="guy"]')).to_have_class("folded")
    img = td(page, "td.thumb img")
    columns = {"picture": td(page, 'td.cell[data-section="picture"]'), "action": td(page, 'td.cell[data-section="action"]'),
               "girl": td(page, 'td.cell[data-section="girl"]'), "guy": td(page, 'td.cell[data-section="guy"]'),
               "side": td(page, "td.hint")}
    size = width(img)
    before = {name: width(column) for name, column in columns.items()}

    page.locator("#gridHead .thumb-zoom").click()
    expect(page.locator("#gridHead .thumb-zoom")).to_have_text("◀")
    assert abs(width(img) - size * 1.5) <= 1
    lent = {name: before[name] - width(column) for name, column in columns.items()}
    for name in ["action", "girl", "side"]:  # 増えた幅（0.5 倍）を3つの列で分ける
        assert abs(lent[name] - size * 0.5 / 3) <= 1.5, name
    assert abs(lent["picture"]) < 0.5 and abs(lent["guy"]) < 0.5  # picture と畳んだ列は変えない
    assert overflow(page) == 0

    page.locator("#gridHead .thumb-zoom").click()
    expect(page.locator("#gridHead .thumb-zoom")).to_have_text("▶")
    assert abs(width(img) - size) <= 0.5


def test_save_button_stays_at_the_top_right(page, imgs):
    # 保存はいつも上の帯の右上の端。メッセージはその左に出し、長くても保存は動かない
    load_dir(page, imgs, width=1200)
    header = page.locator("header.bar")
    padding = header.evaluate("el => parseFloat(getComputedStyle(el).paddingRight)")
    for message in ["保存しました", "とても長いメッセージ " * 12]:
        page.evaluate("text => setStatus(text, 'ok')", message)
        head = header.bounding_box()
        save = page.locator("#saveButton").bounding_box()
        status = page.locator("#status").bounding_box()
        assert abs(head["x"] + head["width"] - padding - (save["x"] + save["width"])) <= 1, message  # 右の端
        assert save["y"] - head["y"] <= 10, message  # 上の端
        assert status["x"] + status["width"] <= save["x"], message  # メッセージは保存の左
