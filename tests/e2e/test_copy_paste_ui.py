"""段落の欄の copy all・paste if formatted（Playwright）: 確定タグのある段落の欄の先頭（looks・place の上）に1行。
copy all は欄の入力を全部クリップボードへ、paste if formatted はクリップボードの全部の行が「キー: 語句」なら欄の入力を置き換える"""
import pytest

import app as pictag
from helpers import Api, make_images, word_tokenizer
from tokens import TokenCounter

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = pytest.mark.e2e

# OS のクリップボードには触れず、ページの中だけで持つ（テストを流している間も、手元でコピーしたものを消さない）
FAKE_CLIPBOARD = """
(() => {
    let text = '';
    Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
        writeText: async value => { text = String(value); },
        readText: async () => text,
    }});
})();
"""

A_GIRL = "looks: standing, smile\nbody: long hair\ngirl is waving"
B_GIRL = "looks: sitting\nclothes: dress"
NOT_FORMATTED = "形式が合わないので貼りませんでした（全部の行が「キー: 語句」のときだけ貼ります）"


@pytest.fixture(autouse=True)
def tokens(monkeypatch):
    # 実物のトークナイザーは取りに行かず、空白と記号で区切る小さなもので数える
    monkeypatch.setattr(pictag, "token_counter", TokenCounter(word_tokenizer()))


@pytest.fixture
def project(tool, tmp_path):
    """a・b・c の 3 枚。a は girl と picture、b は girl に入力があり、c は空。保存して、画面で開けるようにする"""
    api = Api(pictag.app.test_client())
    api.load(make_images(tmp_path / "imgs" / "proj", {name: (100, 100) for name in ("a.png", "b.png", "c.png")}))
    api.write(api.row_index("a.png"), A_GIRL)
    api.write(api.row_index("a.png"), "place: hilltop\nview: from side", section="picture")
    api.write(api.row_index("b.png"), B_GIRL)
    api.save()
    return api


# ---- 画面操作のヘルパー ----

def open_project(page):
    page.add_init_script(FAKE_CLIPBOARD)
    page.goto(page.base_url)
    page.select_option("#projectSelect", "proj")
    expect(page.locator("#gridBody tr")).to_have_count(3)


def cell(page, name, section="girl"):
    return page.locator(f'#gridBody tr[data-name="{name}"] td.cell[data-section="{section}"]')


def filled(page, name, section="girl"):
    """欄の値のある行（確定タグの空のキーは除く）"""
    return cell(page, name, section).locator(".ln:not(.empty)")


def copy_all(page, name, section="girl"):
    cell(page, name, section).locator(".clips .copy-all").click()


def paste(page, name, section="girl"):
    cell(page, name, section).locator(".clips .paste-formatted").click()


def clipboard(page):
    return page.evaluate("navigator.clipboard.readText()")


def set_clipboard(page, text):
    page.evaluate("text => navigator.clipboard.writeText(text)", text)


def update_of(phrase):
    """phrase を送る update_text の応答（貼った入力が届いたのを待つ）"""
    return lambda r: r.url.endswith("/update_text") and phrase in (r.request.post_data or "")


def stored(project, name, section="girl"):
    """サーバーにある入力"""
    return next(r for r in project.rows() if r["サムネイル"] == name)["texts"][section]


# ---- テスト ----

def test_buttons_are_one_line_above_the_first_key(page, project):
    # 確定タグのある段落の欄の先頭（girl は looks、picture は place の上）に1行。確定タグの無い段落（action）には無い
    open_project(page)
    for section, first in (("girl", "looks:"), ("picture", "place:")):
        clips = cell(page, "a.png", section).locator(".clips")
        expect(clips.locator("button")).to_have_text(["copy all", "paste if formatted"])
        key = cell(page, "a.png", section).locator(".ln").first
        expect(key.locator(".key")).to_have_text(first)
        assert clips.bounding_box()["y"] + clips.bounding_box()["height"] <= key.bounding_box()["y"] + 0.5
    expect(cell(page, "a.png", "action").locator(".clips")).to_have_count(0)


def test_buttons_stay_in_place_when_the_cell_opens(page, project):
    # 開いた入力欄でも、同じ所（looks の名前の上）に残す。ボタンの外（行の右端）を押しても欄は開かない
    open_project(page)
    clips = cell(page, "b.png").locator(".clips")
    before = clips.bounding_box()
    offset = before["y"] - cell(page, "b.png").bounding_box()["y"]
    clips.click(position={"x": before["width"] - 2, "y": before["height"] / 2})
    expect(cell(page, "b.png").locator("textarea")).to_have_count(0)
    cell(page, "b.png").locator(".text").click()
    expect(cell(page, "b.png").locator(".field-key").first).to_have_text("looks:")
    after = clips.bounding_box()
    # 欄の中の位置で比べる（窓の下の方の行を開くと、入力欄が見えるように表がスクロールすることがある）
    assert abs(after["y"] - cell(page, "b.png").bounding_box()["y"] - offset) < 0.5
    assert after["y"] + after["height"] <= cell(page, "b.png").locator(".field-key").first.bounding_box()["y"] + 0.5


def test_copy_all_puts_the_whole_input_of_the_cell_on_the_clipboard(page, project):
    # キーの無い文（その他）も含めて、欄の入力のとおり。空の欄はコピーしない（クリップボードはそのまま）
    open_project(page)
    copy_all(page, "a.png")
    expect(page.locator("#status")).to_have_text("a.pngのgirlをコピーしました")
    assert clipboard(page) == A_GIRL
    copy_all(page, "c.png")
    expect(page.locator("#status")).to_have_text("c.pngのgirlに入力が無いので、コピーしませんでした")
    assert clipboard(page) == A_GIRL


def test_paste_if_formatted_replaces_the_input_with_the_key_lines(page, project):
    # 全部の行が「キー: 語句」なら、欄の今の入力（clothes: dress も）を置き換える。確定タグのキーは並びどおり、無いキーは「その他」
    open_project(page)
    set_clipboard(page, "body: long hair\nlooks: standing, smile\npose: arms up")
    with page.expect_response(update_of("arms up")):
        paste(page, "b.png")
    expect(filled(page, "b.png")).to_have_text(["looks: standing, smile", "body: long hair", "pose: arms up"])
    expect(page.locator("#status")).to_have_text("b.pngのgirlに貼りました")
    assert stored(project, "b.png") == "looks: standing, smile\nbody: long hair\npose: arms up"


def test_paste_if_formatted_reads_the_draft_form_and_leaves_out_characters(page, project):
    # 頭の空白と「- 」は外して読む。段落の名前だけの行（girl:）と、自動のキー（characters）は入れない
    open_project(page)
    set_clipboard(page, "girl:\n  - looks: standing\n  - face: blue eyes")
    with page.expect_response(update_of("blue eyes")):
        paste(page, "c.png")
    assert stored(project, "c.png") == "looks: standing\nface: blue eyes"

    set_clipboard(page, "picture:\n  - place: beach\n  - characters: 1girl\n  - view: from above")
    with page.expect_response(update_of("beach")):
        paste(page, "b.png", "picture")
    assert stored(project, "b.png", "picture") == "place: beach\nview: from above"


def test_paste_if_formatted_leaves_the_input_when_a_line_has_no_key(page, project):
    # キーの無い行が1つでもあるとき・空のときは貼らない（欄もサーバーの入力もそのまま）
    open_project(page)
    for text in ("looks: kneeling\ngirl is waving", "", "a.png"):
        set_clipboard(page, text)
        page.evaluate("setStatus('')")
        paste(page, "b.png")
        expect(page.locator("#status")).to_have_text(NOT_FORMATTED)
        expect(filled(page, "b.png")).to_have_text(["looks: sitting", "clothes: dress"])
    assert stored(project, "b.png") == B_GIRL


def test_buttons_take_the_text_being_written_first(page, project):
    # 書いている途中で押すと、書いた分を確定してから。copy all は確定した入力を、paste if formatted は確定した入力を置き換える
    open_project(page)
    cell(page, "a.png").locator(".text").click()
    cell(page, "a.png").locator('textarea[data-key="looks"]').fill("jumping")
    copy_all(page, "a.png")
    expect(page.locator("#status")).to_have_text("a.pngのgirlをコピーしました")
    expect(cell(page, "a.png").locator("textarea")).to_have_count(0)
    assert clipboard(page) == "looks: jumping\nbody: long hair\ngirl is waving"

    cell(page, "b.png").locator(".text").click()
    cell(page, "b.png").locator('textarea[data-key="looks"]').fill("kneeling")
    set_clipboard(page, "looks: standing")
    with page.expect_response(update_of("standing")):
        paste(page, "b.png")
    expect(filled(page, "b.png")).to_have_text(["looks: standing"])
    assert stored(project, "b.png") == "looks: standing"
