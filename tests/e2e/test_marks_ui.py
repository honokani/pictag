"""マーキングの画面操作（Playwright）。排他のA〜L、複数可の★●▲■◆♥♣♠◇♡♧♤、単語の①〜㉔（ボタンのdata-markは番号）"""
import re

import pytest

from helpers import make_images, phrase_op

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = pytest.mark.e2e

ONE = "ABCDEFGHIJKL"
MANY = "★●▲■◆♥♣♠◇♡♧♤"
AUTO = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳㉑㉒㉓㉔"
ON = re.compile(r"\bon\b")


@pytest.fixture
def imgs(tmp_path):
    return make_images(tmp_path / "imgs" / "proj", {"a.png": (100, 100), "b.png": (100, 100), "c.png": (100, 100)})


def load_dir(page, imgs, rows=3):
    page.goto(page.base_url)
    page.fill("#imageDir", str(imgs))
    page.click("#loadButton")
    expect(page.locator("#gridBody tr")).to_have_count(rows)


def row(page, name):
    return page.locator(f'#gridBody tr[data-name="{name}"]')


def mark(page, name, symbol):
    """行のマークのボタン（記号で指す。ボタンは種類と番号を持つ）"""
    kind, number = ("one", ONE.index(symbol)) if symbol in ONE else ("many", MANY.index(symbol))
    return row(page, name).locator(f'.mark-btn[data-kind="{kind}"][data-mark="{number}"]')


def select(page, name, modifiers=None):
    row(page, name).locator("td.thumb .tokens").click(modifiers=modifiers or [])


def auto(page, name, number):
    """行の単語のマーク（入力から付く。押すとその語句を入れる）"""
    return row(page, name).locator(f'.mark-auto[data-mark="{number}"]')


def kind_and_number(symbol):
    return next((k, s.index(symbol)) for k, s in [("one", ONE), ("many", MANY), ("auto", AUTO)] if symbol in s)


def filter_button(page, symbol, kind=None):
    """3段目の帯の絞り込みのボタン（記号で指す。段の左端の ☓ は symbol="none" と kind で）"""
    if symbol == "none":
        return page.locator(f'#markFilters .filter-btn[data-kind="{kind}"][data-mark="none"]')
    kind, number = kind_and_number(symbol)
    return page.locator(f'#markFilters .filter-btn:not(.without)[data-kind="{kind}"][data-mark="{number}"]')


def without_button(page, symbol):
    """3段目の帯の下の段の ☓（記号の真下。その印の無い行）"""
    kind, number = kind_and_number(symbol)
    return page.locator(f'#markFilters .filter-btn.without[data-kind="{kind}"][data-mark="{number}"]')


def write(page, name, text, section="girl"):
    """入力欄の「その他」に書いて確定する（確定タグのキーの行は、そのキーにまとまる）"""
    cell = row(page, name).locator(f'td.cell[data-section="{section}"]')
    cell.click()
    cell.locator('textarea[data-key=""]').fill(text)
    page.evaluate("document.activeElement.blur()")
    expect(cell.locator(".ln:not(.empty)").first).to_be_visible()


def test_twelve_exclusive_and_twelve_multi_marks(page, imgs):
    load_dir(page, imgs)
    expect(row(page, "a.png").locator('.mark-btn[data-kind="one"]')).to_have_text(list(ONE))
    expect(row(page, "a.png").locator('.mark-btn[data-kind="many"]')).to_have_text(list(MANY))
    mark(page, "a.png", "L").click()
    mark(page, "a.png", "♤").click()
    expect(mark(page, "a.png", "L")).to_have_class("mark-btn on")
    expect(mark(page, "a.png", "♤")).to_have_class("mark-btn on")


def test_mark_buttons_toggle_on_one_row(page, imgs):
    load_dir(page, imgs)
    mark(page, "a.png", "A").click()
    expect(mark(page, "a.png", "A")).to_have_class("mark-btn on")
    mark(page, "a.png", "B").click()  # 排他: A が外れて B
    expect(mark(page, "a.png", "A")).to_have_class("mark-btn")
    expect(mark(page, "a.png", "B")).to_have_class("mark-btn on")
    mark(page, "a.png", "B").click()
    expect(mark(page, "a.png", "B")).to_have_class("mark-btn")

    mark(page, "a.png", "★").click()
    mark(page, "a.png", "●").click()  # 複数: 両方付く
    expect(mark(page, "a.png", "★")).to_have_class("mark-btn on")
    expect(mark(page, "a.png", "●")).to_have_class("mark-btn on")
    expect(page.locator("#saveButton")).to_have_text("保存 *")


def test_mark_button_inside_selection_marks_all_selected_rows(page, imgs):
    load_dir(page, imgs)
    select(page, "a.png")
    select(page, "b.png", ["Shift"])
    mark(page, "b.png", "C").click()
    expect(mark(page, "a.png", "C")).to_have_class("mark-btn on")
    expect(mark(page, "b.png", "C")).to_have_class("mark-btn on")
    expect(mark(page, "c.png", "C")).to_have_class("mark-btn")


def test_number_keys_no_longer_mark(page, imgs):
    # マークのショートカット（1〜4・0・5〜8）は外した（マークが増えて数字キーでは足りない）。案内も出さない
    load_dir(page, imgs)
    select(page, "a.png")
    page.keyboard.press("1")
    page.keyboard.press("5")
    expect(row(page, "a.png").locator(".mark-btn.on")).to_have_count(0)
    expect(page.locator("#keyHelp")).to_have_count(0)


def test_filter_then_select_visible_and_add(page, imgs):
    load_dir(page, imgs)
    mark(page, "a.png", "A").click()
    mark(page, "c.png", "A").click()

    filter_button(page, "A").click()
    expect(row(page, "b.png")).to_be_hidden()
    page.click("#selectVisibleButton")
    expect(page.locator("#moveButton")).to_have_text("実行2行")

    phrase_op(page, "add", "picture", "view", "from above")
    filter_button(page, "A").click()  # もう一度押すと外す
    for name, expected in [("a.png", 1), ("b.png", 0), ("c.png", 1)]:
        expect(row(page, name).locator('td.cell[data-section="picture"] .ln', has_text="view: from above")).to_have_count(expected)


def test_select_all_takes_rows_hidden_by_the_filter_and_stays_pressed_until_the_selection_changes(page, imgs):
    # 全選択（表示中を選択と選択解除の間）: 絞り込みで隠れた行も選び、押された見た目になる（追加は隠れた行にも足す）。
    # 行のクリック・表示中を選択（全行が見えていても）・選択解除で外れる
    load_dir(page, imgs)
    mark(page, "a.png", "A").click()
    filter_button(page, "A").click()
    expect(row(page, "b.png")).to_be_hidden()
    button = page.locator("#selectAllButton")
    expect(button).to_have_attribute("aria-pressed", "false")
    button.click()
    expect(page.locator("#moveButton")).to_have_text("実行3行")
    expect(button).to_have_attribute("aria-pressed", "true")
    phrase_op(page, "add", "picture", "view", "from above")
    expect(page.locator("#status")).to_have_text("3行に追加しました")
    filter_button(page, "A").click()  # 絞り込みを外しても、選んだ行は同じなので全選択のまま
    for name in ["a.png", "b.png", "c.png"]:
        expect(row(page, name).locator('td.cell[data-section="picture"] .ln', has_text="view: from above")).to_have_count(1)
    expect(button).to_have_attribute("aria-pressed", "true")

    row(page, "b.png").locator("td.thumb .tokens").click()
    expect(button).to_have_attribute("aria-pressed", "false")
    button.click()
    page.click("#selectVisibleButton")
    expect(page.locator("#moveButton")).to_have_text("実行3行")
    expect(button).to_have_attribute("aria-pressed", "false")
    button.click()
    page.locator("#deselectButton").hover()
    page.mouse.down()
    page.wait_for_timeout(1300)
    page.mouse.up()
    expect(page.locator("#moveButton")).to_have_text("実行0行")
    expect(button).to_have_attribute("aria-pressed", "false")


def test_run_button_counts_the_rows_the_phrase_op_changes(page, imgs):
    # 語句の操作の実行のボタンは、押すと書き換わる行の数を出す（実行N行。選んだ行の数の表示は、このボタンにまとめた）。
    # 全選択なら、絞り込みで隠れた行も数える。全選択から行を外すと、選んだ行のうち表に見えている行だけを数え、実行もその行だけに効く
    load_dir(page, imgs)
    run = page.locator("#moveButton")
    expect(run).to_have_text("実行0行")
    mark(page, "a.png", "A").click()
    mark(page, "c.png", "A").click()
    filter_button(page, "A").click()
    expect(row(page, "b.png")).to_be_hidden()
    page.click("#selectAllButton")
    expect(run).to_have_text("実行3行")
    select(page, "a.png", ["Control"])  # 全選択から外れる（隠れたb.pngは選んだまま）
    expect(run).to_have_text("実行1行")
    phrase_op(page, "add", "picture", "view", "from above")
    expect(page.locator("#status")).to_have_text("1行に追加しました")
    filter_button(page, "A").click()  # 絞り込みを外すと、隠れていたb.pngも数える
    expect(run).to_have_text("実行2行")
    for name, expected in [("a.png", 0), ("b.png", 0), ("c.png", 1)]:
        expect(row(page, name).locator('td.cell[data-section="picture"] .ln', has_text="view: from above")).to_have_count(expected)


def test_run_button_drops_a_selected_row_hidden_by_its_mark(page, imgs):
    # 選んだ行が、マークを外して絞り込みから隠れたら、実行N行の数から外す
    load_dir(page, imgs)
    mark(page, "a.png", "A").click()
    mark(page, "c.png", "A").click()
    filter_button(page, "A").click()
    page.click("#selectVisibleButton")
    run = page.locator("#moveButton")
    expect(run).to_have_text("実行2行")
    open_image(page, "a.png")
    image_mark(page, "A").click()  # 画像の窓のマークは、見ている行だけに付け外しする
    expect(row(page, "a.png")).to_be_hidden()
    expect(run).to_have_text("実行1行")


def test_run_button_drops_a_selected_row_hidden_by_its_input(page, imgs):
    # 選んだ行が、入力を変えて単語のマークが外れ、絞り込みから隠れたら、実行N行の数から外す
    load_dir(page, imgs)
    write(page, "a.png", "looks: smile")
    write(page, "c.png", "looks: smile")
    setting = page.locator('#autoMarks .auto-mark[data-mark="0"]')
    setting.click(button="right")
    page.select_option("#autoMarkSection", "girl")
    page.select_option("#autoMarkKey", "looks")
    page.locator("#autoMarkPhrase").fill("smile")
    page.locator('#autoMarkForm button[type="submit"]').click()
    expect(page.locator("#autoMarkForm")).to_be_hidden()
    setting.click()  # 左クリックは絞り込み（①の行だけ）
    expect(row(page, "b.png")).to_be_hidden()
    page.click("#selectVisibleButton")
    run = page.locator("#moveButton")
    expect(run).to_have_text("実行2行")
    cell = row(page, "a.png").locator('td.cell[data-section="girl"]')
    cell.click()  # 選んだ行の中なので、選択はそのまま
    cell.locator('textarea[data-key="looks"]').fill("")
    page.evaluate("document.activeElement.blur()")
    expect(row(page, "a.png")).to_be_hidden()  # ①が外れて隠れる
    expect(run).to_have_text("実行1行")


def test_filter_none_and_ctrl_a(page, imgs):
    load_dir(page, imgs)
    mark(page, "a.png", "■").click()
    filter_button(page, "none", "many").click()  # ☓: 複数の印の無い行
    expect(row(page, "a.png")).to_be_hidden()
    page.locator("#grid").click(position={"x": 5, "y": 5})  # 入力欄の外にフォーカス
    page.keyboard.press("Control+a")
    expect(page.locator("#moveButton")).to_have_text("実行2行")


def test_clear_needs_a_long_press(page, imgs):
    load_dir(page, imgs)
    mark(page, "a.png", "A").click()
    mark(page, "a.png", "★").click()
    clear_one = page.locator('.clear-marks .hold[data-column="mark"]')
    expect(clear_one).to_have_text("A〜L をクリア")

    clear_one.click()  # 短く押しただけでは消えない
    expect(page.locator("#status")).to_have_text("0.7秒長押しすると、全行のマークを消します")
    expect(mark(page, "a.png", "A")).to_have_class("mark-btn on")

    clear_one.hover()
    page.mouse.down()
    page.wait_for_timeout(1300)
    page.mouse.up()
    expect(page.locator("#status")).to_have_text("全行の A〜L を消しました")
    expect(mark(page, "a.png", "A")).to_have_class("mark-btn")
    expect(mark(page, "a.png", "★")).to_have_class("mark-btn on")  # 複数の列は残る


def test_marks_survive_save(page, imgs):
    load_dir(page, imgs)
    mark(page, "b.png", "D").click()
    mark(page, "b.png", "◆").click()
    page.click("#saveButton")
    expect(page.locator("#status")).to_have_text("保存しました")
    expect(mark(page, "b.png", "D")).to_have_class("mark-btn on")
    expect(mark(page, "b.png", "◆")).to_have_class("mark-btn on")


def test_auto_marks_follow_the_phrase_chosen_by_right_click(page, imgs):
    # 右の2列（①〜㉔）は自動: 帯の①〜㉔を右クリックして段落・キー・語句を選ぶと、その語句のある行に付く（行のマークは押しても変わらない）
    load_dir(page, imgs)
    write(page, "a.png", "looks: smile")
    write(page, "c.png", "looks: standing")
    expect(row(page, "a.png").locator(".mark-auto")).to_have_text(list(AUTO))
    setting = page.locator('#autoMarks .auto-mark[data-mark="0"]')
    expect(setting).to_have_class(re.compile(r"\bunset\b"))  # 設定の無いものは薄く

    setting.click(button="right")
    form = page.locator("#autoMarkForm")
    expect(form).to_be_visible()
    page.select_option("#autoMarkSection", "girl")
    page.select_option("#autoMarkKey", "looks")
    phrase = page.locator("#autoMarkPhrase")
    phrase.fill("ｓｍｉｌｅ")  # 英字だけの欄
    expect(phrase).to_have_value("smile")
    phrase.fill("")
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'smile')")
    phrase.press_sequentially("smi")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("smile")  # その段落のそのキーの語句
    phrase.press("Enter")
    form.locator('button[type="submit"]').click()
    expect(form).to_be_hidden()
    expect(setting).to_have_attribute("title", "① girl / looks / smile（右クリックで変える）")
    expect(auto(page, "a.png", 0)).to_have_class(ON)
    expect(auto(page, "b.png", 0)).not_to_have_class(ON)
    expect(page.locator("#saveButton")).to_have_text("保存 *")

    write(page, "b.png", "looks: smile")  # 入力が変われば付き直す
    expect(auto(page, "b.png", 0)).to_have_class(ON)
    auto(page, "b.png", 0).click()  # 付いている行で押しても変わらない
    expect(auto(page, "b.png", 0)).to_have_class(ON)

    setting.click()  # 左クリックは絞り込み
    expect(row(page, "c.png")).to_be_hidden()
    expect(row(page, "a.png")).to_be_visible()
    setting.click()

    setting.click(button="right")
    page.locator("#autoMarkClear").click()  # 外す
    expect(form).to_be_hidden()
    expect(auto(page, "a.png", 0)).not_to_have_class(ON)
    expect(setting).to_have_class(re.compile(r"\bunset\b"))


def test_pressing_a_row_word_mark_puts_its_phrase(page, imgs):
    # 行の ① を押すと、① の語句がその行に入って ① が付く。マウスを載せると設定（段落 / キー / 語句）だけが見える。
    # 語句を決めていない番号は何も出さず、押すと案内だけ
    load_dir(page, imgs)
    page.locator('#autoMarks .auto-mark[data-mark="0"]').click(button="right")
    page.select_option("#autoMarkSection", "girl")
    page.select_option("#autoMarkKey", "looks")
    page.locator("#autoMarkPhrase").fill("smile")
    page.locator('#autoMarkForm button[type="submit"]').click()
    expect(page.locator("#autoMarkForm")).to_be_hidden()
    expect(auto(page, "a.png", 0)).to_have_attribute("title", "girl / looks / smile")
    auto(page, "a.png", 0).click()
    expect(auto(page, "a.png", 0)).to_have_class(ON)
    expect(row(page, "a.png").locator('td.cell[data-section="girl"] .ln:not(.empty)')).to_have_text(["looks: smile"])
    expect(page.locator("#saveButton")).to_have_text("保存 *")
    expect(auto(page, "a.png", 1)).not_to_have_attribute("title", re.compile("."))
    auto(page, "a.png", 1).click()
    expect(page.locator("#status")).to_contain_text("右クリック")
    expect(auto(page, "a.png", 1)).not_to_have_class(ON)


def test_word_marks_match_sentences_of_action_without_keys(page, imgs):
    # 帯の名前は「単語」。action のように確定タグの無い段落は「（キーなし）」で文に合わせる（文末の . は外し、* は何文字でも）
    load_dir(page, imgs)
    expect(page.locator("#autoMarks")).to_contain_text("単語")
    write(page, "a.png", "girl spread arms wildly", section="action")
    write(page, "b.png", "girl spread legs.", section="action")  # 文末に . のある文
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'girl spread legs.')")
    setting = page.locator('#autoMarks .auto-mark[data-mark="0"]')
    setting.click(button="right")
    page.select_option("#autoMarkSection", "action")
    expect(page.locator("#autoMarkKey option")).to_have_text(["（キーなし）"])
    phrase = page.locator("#autoMarkPhrase")
    phrase.press_sequentially("legs")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("girl spread legs")  # 候補はその段落の文（. は外す）
    expect(page.locator("#suggestions:visible li.active")).not_to_contain_text("legs.")
    phrase.fill("*spread arms*")
    page.locator('#autoMarkForm button[type="submit"]').click()
    expect(page.locator("#autoMarkForm")).to_be_hidden()
    expect(setting).to_have_attribute("title", "① action / （キーなし） / *spread arms*（右クリックで変える）")
    expect(auto(page, "a.png", 0)).to_have_class(ON)
    expect(auto(page, "b.png", 0)).not_to_have_class(ON)


def test_any_word_mark_hits_a_phrase_anywhere_in_the_row(page, imgs):
    # 段落の選択肢の末尾にany。anyにするとキーは選ばず（どのキーも、キーなしの文も）、その行のどこかに合う語句があれば付く。
    # 語句の候補は、どの段落・どのキーの語句も出す。行の印を押しても語句は入れない（入れる段落が決まらない）
    load_dir(page, imgs)
    write(page, "a.png", "looks: smile")
    write(page, "b.png", "looks: smile", section="guy")
    page.wait_for_function("() => state.phrases.some(p => p.phrase === 'smile')")
    setting = page.locator('#autoMarks .auto-mark[data-mark="0"]')
    setting.click(button="right")
    expect(page.locator("#autoMarkSection option").last).to_have_text("any")
    page.select_option("#autoMarkSection", "any")
    expect(page.locator("#autoMarkKey")).to_be_disabled()
    expect(page.locator("#autoMarkKey option")).to_have_text(["（どのキーも・文も）"])
    phrase = page.locator("#autoMarkPhrase")
    phrase.press_sequentially("smi")
    expect(page.locator("#suggestions:visible li.active")).to_contain_text("smile")  # どの段落の語句も候補に
    phrase.press("Enter")
    page.locator('#autoMarkForm button[type="submit"]').click()
    expect(page.locator("#autoMarkForm")).to_be_hidden()
    expect(setting).to_have_attribute("title", "① any / smile（右クリックで変える）")
    expect(auto(page, "a.png", 0)).to_have_class(ON)  # girlのlooks
    expect(auto(page, "b.png", 0)).to_have_class(ON)  # guyのlooks
    expect(auto(page, "c.png", 0)).not_to_have_class(ON)
    auto(page, "c.png", 0).click()  # 行の印を押しても入れない
    expect(page.locator("#status")).to_contain_text("入れる段落が決まらない")
    expect(auto(page, "c.png", 0)).not_to_have_class(ON)


def test_filter_buttons_show_rows_with_any_of_the_pressed_marks(page, imgs):
    # 3段目の帯: 排他・複数・単語の段ごとに、左端の ☓（その段の印の無い行）と記号のボタン。押すとその印の行だけ、もう一度押すと外す
    # いくつ押しても、押した印のどれかがある行を出す
    load_dir(page, imgs)
    for kind, symbols in [("one", ONE), ("many", MANY), ("auto", AUTO)]:
        expect(page.locator(f'#markFilters .filter-group[data-kind="{kind}"] .filter-btn:not(.without)')).to_have_text(["☓", *symbols])
    mark(page, "a.png", "A").click()
    mark(page, "b.png", "★").click()
    filter_button(page, "A").click()
    expect(filter_button(page, "A")).to_have_class(ON)
    expect(row(page, "a.png")).to_be_visible()
    expect(row(page, "b.png")).to_be_hidden()
    filter_button(page, "★").click()  # どれか1つでも
    expect(row(page, "b.png")).to_be_visible()
    expect(row(page, "c.png")).to_be_hidden()
    filter_button(page, "A").click()  # もう一度押すと外す
    filter_button(page, "★").click()
    expect(filter_button(page, "A")).not_to_have_class(ON)
    expect(page.locator("#gridBody tr:visible")).to_have_count(3)
    filter_button(page, "none", "one").click()  # ☓: 排他の印の無い行
    expect(row(page, "a.png")).to_be_hidden()
    expect(row(page, "b.png")).to_be_visible()
    expect(row(page, "c.png")).to_be_visible()


def test_cross_under_each_mark_shows_rows_without_it(page, imgs):
    # 3段目の帯の下の段: 記号ごとに、真下に ☓（その印の無い行）。☓ は全部に掛ける（左端の ☓ も）。印のボタンは、押した印のどれか
    load_dir(page, imgs)
    for kind, symbols in [("one", ONE), ("many", MANY), ("auto", AUTO)]:
        expect(page.locator(f'#markFilters .filter-group[data-kind="{kind}"] .filter-btn.without')).to_have_text(["☓"] * len(symbols))
    for symbol in ["A", "♤", "㉔"]:
        top, below = filter_button(page, symbol).bounding_box(), without_button(page, symbol).bounding_box()
        assert abs(top["x"] - below["x"]) < 0.5 and below["y"] >= top["y"] + top["height"] - 0.5
    mark(page, "a.png", "A").click()
    mark(page, "b.png", "B").click()
    mark(page, "b.png", "★").click()

    without_button(page, "★").click()  # ★ の無い行
    expect(without_button(page, "★")).to_have_class(ON)
    expect(row(page, "b.png")).to_be_hidden()
    expect(row(page, "a.png")).to_be_visible()
    expect(row(page, "c.png")).to_be_visible()
    filter_button(page, "B").click()  # B があって ★ の無い行（無い）
    expect(page.locator("#gridBody tr:visible")).to_have_count(0)
    filter_button(page, "B").click()
    without_button(page, "★").click()  # もう一度押すと外す
    expect(page.locator("#gridBody tr:visible")).to_have_count(3)

    without_button(page, "A").click()
    without_button(page, "B").click()  # A も B も無い行
    expect(row(page, "c.png")).to_be_visible()
    expect(page.locator("#gridBody tr:visible")).to_have_count(1)
    without_button(page, "A").click()
    without_button(page, "B").click()
    filter_button(page, "A").click()
    filter_button(page, "none", "one").click()  # 左端の ☓（排他の印の無い行）も全部に掛ける: A の行で、排他の印の無い行（無い）
    expect(page.locator("#gridBody tr:visible")).to_have_count(0)


def test_unset_word_mark_button_shows_a_hint_instead_of_filtering(page, imgs):
    load_dir(page, imgs)
    filter_button(page, "①").click()
    expect(page.locator("#status")).to_have_text("右クリックで、段落・キー・語句を選びます（その語句のある行に付きます）")
    expect(filter_button(page, "①")).not_to_have_class(ON)
    expect(page.locator("#gridBody tr:visible")).to_have_count(3)
    page.locator("#status").evaluate("el => el.textContent = ''")
    without_button(page, "㉔").click()  # 下の段の ☓ も同じ
    expect(page.locator("#status")).to_have_text("右クリックで、段落・キー・語句を選びます（その語句のある行に付きます）")
    expect(without_button(page, "㉔")).not_to_have_class(ON)


# ---- 大きい画像の窓（行のサムネイルの画像を押すと開く）: ←→で移り、画像の下でマークを付け外しする ----

def image_mark(page, symbol):
    """大きい画像の窓の、画像の下のマークのボタン（記号で指す）"""
    kind, number = ("one", ONE.index(symbol)) if symbol in ONE else ("many", MANY.index(symbol))
    return page.locator(f'#imageMarks .mark-btn[data-kind="{kind}"][data-mark="{number}"]')


def open_image(page, name):
    row(page, name).locator("td.thumb img").click()
    expect(page.locator("#imageDialog")).to_be_visible()
    expect(page.locator("#imageTitle")).to_have_text(name)


def test_image_dialog_moves_through_the_visible_rows_with_the_arrows_and_the_keys(page, imgs):
    # 窓の左端・右端の←→とキーボードの←→で、表に見えている行（絞り込みに合う行）を表の順に移る。端の画像では押せない（止まる）
    load_dir(page, imgs)
    open_image(page, "a.png")
    expect(page.locator("#imagePrev")).to_be_disabled()
    page.click("#imageNext")
    expect(page.locator("#imageTitle")).to_have_text("b.png")
    expect(page.locator("#imageFull")).to_have_attribute("src", "/image/b.png")
    expect(page.locator("#imagePrev")).to_be_enabled()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#imageTitle")).to_have_text("c.png")
    expect(page.locator("#imageNext")).to_be_disabled()
    page.keyboard.press("ArrowRight")  # 端では止まる
    expect(page.locator("#imageTitle")).to_have_text("c.png")
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#imageTitle")).to_have_text("b.png")
    page.click("#imagePrev")
    expect(page.locator("#imageTitle")).to_have_text("a.png")
    page.keyboard.press("Escape")
    expect(page.locator("#imageDialog")).to_be_hidden()

    mark(page, "a.png", "A").click()  # 絞り込みで隠れた行（b）は飛ばす
    expect(mark(page, "a.png", "A")).to_have_class(ON)
    mark(page, "c.png", "A").click()
    expect(mark(page, "c.png", "A")).to_have_class(ON)
    filter_button(page, "A").click()
    expect(row(page, "b.png")).to_be_hidden()
    open_image(page, "a.png")
    page.keyboard.press("ArrowRight")
    expect(page.locator("#imageTitle")).to_have_text("c.png")
    expect(page.locator("#imageNext")).to_be_disabled()
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#imageTitle")).to_have_text("a.png")


def test_image_dialog_marks_toggle_only_the_shown_row(page, imgs):
    # 画像の下のA〜L・★〜♤は、見ている画像の行だけに付け外しする（選択中の行でも、ほかの選択中の行には付けない）。
    # 付いているマークは押された見た目で、A〜Lは1つだけ。行を移ると、その行のマークに変わる
    load_dir(page, imgs)
    select(page, "a.png")
    select(page, "b.png", ["Control"])
    expect(page.locator("#moveButton")).to_have_text("実行2行")
    open_image(page, "a.png")
    expect(page.locator('#imageMarks .mark-btn[data-kind="one"]')).to_have_text(list(ONE))
    expect(page.locator('#imageMarks .mark-btn[data-kind="many"]')).to_have_text(list(MANY))
    expect(page.locator("#imageMarks .mark-btn.on")).to_have_count(0)
    image_mark(page, "A").click()
    expect(image_mark(page, "A")).to_have_class(ON)
    expect(mark(page, "a.png", "A")).to_have_class(ON)
    expect(mark(page, "b.png", "A")).not_to_have_class(ON)  # 選択中でも、見ていない行には付けない
    image_mark(page, "B").click()  # A〜Lは1つだけ
    expect(image_mark(page, "B")).to_have_class(ON)
    expect(image_mark(page, "A")).not_to_have_class(ON)
    image_mark(page, "B").click()  # もう一度押すと外す
    expect(image_mark(page, "B")).not_to_have_class(ON)
    expect(mark(page, "a.png", "B")).not_to_have_class(ON)
    image_mark(page, "★").click()
    image_mark(page, "♤").click()
    expect(page.locator("#imageMarks .mark-btn.on")).to_have_text(["★", "♤"])
    image_mark(page, "★").click()
    expect(page.locator("#imageMarks .mark-btn.on")).to_have_text(["♤"])
    expect(mark(page, "a.png", "♤")).to_have_class(ON)
    expect(mark(page, "b.png", "♤")).not_to_have_class(ON)
    page.click("#imageNext")  # bのマークに変わる（何も無い）
    expect(page.locator("#imageTitle")).to_have_text("b.png")
    expect(page.locator("#imageMarks .mark-btn.on")).to_have_count(0)
    page.click("#imagePrev")
    expect(page.locator("#imageMarks .mark-btn.on")).to_have_text(["♤"])


def test_image_dialog_keeps_the_arrows_and_the_buttons_in_place_whatever_the_image_size(page, tmp_path):
    # 窓の大きさは画像に関わらず一定。画像は窓の中の枠の真ん中に、縦横の比を保って収める（はみ出すときだけ縮め、小さい画像は拡大しない）。
    # ←→は枠の左端・右端（縦は真ん中）、枠の下に 行へ・A〜L・★〜♤ を1列に並べ、どの画像でも同じ位置。→と同じ場所を押し続けても、
    # 窓は閉じずに次の画像へ移る（最後の画像では→が押せず、そのまま）。長いファイル名は1行で切り、位置を変えない。窓は画面に収まる
    page.set_viewport_size({"width": 1440, "height": 800})
    sizes = {"a.png": (1600, 500), "b.png": (500, 1600), "c.png": (120, 80), "d.png": (1000, 1000)}
    load_dir(page, make_images(tmp_path / "imgs" / "proj", sizes), rows=4)
    marks = page.locator("#imageMarks .mark-btn")

    def layout():
        boxes = [page.locator(s).bounding_box() for s in ["#imageDialog", "#imageTitle", "#imageStage", "#imagePrev", "#imageNext", "#imageJump"]]
        return boxes + [marks.nth(i).bounding_box() for i in range(len(ONE) + len(MANY))]

    def same(boxes, base):
        return all(abs(b[k] - a[k]) <= 0.5 for a, b in zip(base, boxes) for k in ["x", "y", "width", "height"])

    def fits(name):
        w, h = sizes[name]
        page.wait_for_function("([w, h]) => { const img = document.getElementById('imageFull'); "
                               "return img.naturalWidth === w && img.naturalHeight === h; }", arg=[w, h])
        img, stage = page.locator("#imageFull").bounding_box(), page.locator("#imageStage").bounding_box()
        scale = min(1, stage["width"] / w, stage["height"] / h)
        assert abs(img["width"] - w * scale) <= 1 and abs(img["height"] - h * scale) <= 1, name  # 比を保ち、小さい画像は拡大しない
        assert abs(img["x"] + img["width"] / 2 - (stage["x"] + stage["width"] / 2)) <= 1, name  # 真ん中
        assert abs(img["y"] + img["height"] / 2 - (stage["y"] + stage["height"] / 2)) <= 1, name

    open_image(page, "a.png")
    expect(page.locator("#imageJump")).to_have_text("行へ")
    fits("a.png")
    base = layout()
    dialog, title, stage, prev, nxt, jump = base[:6]
    assert stage["x"] <= prev["x"] <= stage["x"] + 8  # 枠の左端
    assert stage["x"] + stage["width"] - 8 <= nxt["x"] + nxt["width"] <= stage["x"] + stage["width"]  # 枠の右端
    for box in (prev, nxt):
        assert abs(box["y"] + box["height"] / 2 - (stage["y"] + stage["height"] / 2)) <= 1  # 縦の真ん中
    bar = [jump] + base[6:]
    assert all(b["y"] >= stage["y"] + stage["height"] for b in bar)  # 枠の下
    middles = [b["y"] + b["height"] / 2 for b in bar]
    assert max(middles) - min(middles) <= 1  # 1列
    assert [b["x"] for b in bar] == sorted(b["x"] for b in bar)  # 行へ・A〜L・★〜♤の順
    view = page.viewport_size
    assert dialog["x"] >= 0 and dialog["y"] >= 0
    assert dialog["x"] + dialog["width"] <= view["width"] and dialog["y"] + dialog["height"] <= view["height"]  # 画面に収まる
    point = (nxt["x"] + nxt["width"] / 2, nxt["y"] + nxt["height"] / 2)
    for name in ["b.png", "c.png", "d.png"]:
        page.mouse.click(*point)  # →と同じ場所を押す
        expect(page.locator("#imageTitle")).to_have_text(name)
        fits(name)
        assert same(layout(), base), name
    expect(page.locator("#imageNext")).to_be_disabled()
    page.mouse.click(*point)  # 最後の画像: →は押せず、窓は閉じない
    expect(page.locator("#imageDialog")).to_be_visible()
    expect(page.locator("#imageTitle")).to_have_text("d.png")
    page.evaluate("() => { document.getElementById('imageTitle').textContent = 'a very-long file name '.repeat(30) + '.png'; }")
    assert same(layout(), base)  # 長いファイル名（空白やハイフン入り）も折り返さず、位置は変えない
    assert page.evaluate("() => { const d = document.getElementById('imageDialog'); return d.scrollWidth <= d.clientWidth; }")  # 窓の外へはみ出さない


def below_head(page, name):
    """行の上端の、列の見出しの下端からの距離"""
    head = page.evaluate("() => $('gridHead').querySelector('th').getBoundingClientRect().bottom")
    return row(page, name).evaluate("tr => tr.getBoundingClientRect().top") - head


def test_image_dialog_jump_shows_the_shown_row_right_below_the_head_behind_the_dialog(page, tmp_path):
    # A〜Lの左の「行へ」: 背後の表を、窓で見ている画像の行へ動かす（列の見出しのすぐ下に出す）。窓は開いたままで、閉じても表はそのまま。
    # 見ている行が絞り込みで隠れたら（窓でマークを外したときなど）押せない
    page.set_viewport_size({"width": 1440, "height": 800})
    names = [f"r{i:02d}.png" for i in range(30)]
    load_dir(page, make_images(tmp_path / "imgs" / "proj", {name: (100, 100) for name in names}), rows=30)
    open_image(page, "r00.png")
    for _ in range(12):
        page.keyboard.press("ArrowRight")
    expect(page.locator("#imageTitle")).to_have_text("r12.png")
    jump = page.locator("#imageJump")
    expect(jump).to_be_enabled()
    assert below_head(page, "r12.png") > 100  # 押す前は下の方
    jump.click()
    expect(page.locator("#imageDialog")).to_be_visible()  # 窓は開いたまま
    assert abs(below_head(page, "r12.png")) <= 1
    page.keyboard.press("Escape")
    expect(page.locator("#imageDialog")).to_be_hidden()
    assert abs(below_head(page, "r12.png")) <= 1  # 閉じても表は戻らない

    mark(page, "r03.png", "A").click()
    expect(mark(page, "r03.png", "A")).to_have_class(ON)
    filter_button(page, "A").click()
    expect(row(page, "r04.png")).to_be_hidden()
    open_image(page, "r03.png")
    expect(jump).to_be_enabled()
    image_mark(page, "A").click()  # Aを外すと、絞り込みで隠れる
    expect(row(page, "r03.png")).to_be_hidden()
    expect(jump).to_be_disabled()
