"""下書きの画面（Playwright）: 🔄🎲📝🪙と、右端の列のhint_by_qwen・preview_lst（ComfyUIとmuseは偽物）"""
import random
import re
from itertools import pairwise

import pytest

import app as pictag
from draft import SAMPLE_COUNT
from helpers import Api, FakeComfy, FakeMuse, make_images, word_tokenizer
from tokens import TokenCounter

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = pytest.mark.e2e

ANSWER = ("picture:\n  - place: hilltop\n  - characters: 1 girl\n\naction:\n  - girl waves.\n\n"
          "girl:\n  - looks: standing\n  - clothes: red dress")
ASK = f"r{SAMPLE_COUNT:02}.png"  # 頼む行（上に見本の数だけ、キャプションのある行がある）
SPARE = f"r{SAMPLE_COUNT + 1:02}.png"  # 空の行（見本を足すときに書く）
LAST = f"r{SAMPLE_COUNT - 1:02}.png"  # 最後の見本の行
# 見本にする行のaction（3行。2行以下の行は見本にしない）
SAMPLE_ACTION = "arms up.\nhead tilted.\nlegs crossed."


def write_sample(api, name, looks):
    """見本にできる行を書く: girlのlooksと、actionの3行（SAMPLE_ACTION）"""
    row = api.row_index(name)
    api.write(row, f"looks: {looks}")
    api.write(row, SAMPLE_ACTION, section="action")


def keep_samples(api, count):
    """見本にできる行（actionが3行以上）を、r00からcount行だけにする（ほかの見本の行のactionを消して保存する）"""
    for i in range(count, SAMPLE_COUNT):
        api.write(api.row_index(f"r{i:02}.png"), "", section="action")
    api.save()


def row_of(api, name):
    """画像名の行（画面に渡す1行）"""
    return next(r for r in api.rows() if r["サムネイル"] == name)


@pytest.fixture(autouse=True)
def tokens(monkeypatch):
    # 実物のトークナイザーは取りに行かず、空白と記号で区切る小さなもので数える
    monkeypatch.setattr(pictag, "token_counter", TokenCounter(word_tokenizer()))


@pytest.fixture
def comfy():
    fake = FakeComfy(ANSWER)
    yield fake
    fake.close()


@pytest.fixture
def project(tool, tmp_path):
    """r00〜r17 の 18 枚（見本の数 + 2）。r00〜r15 が見本（girlのlooks: pose0〜15と、actionの3行）。保存して、画面で開けるようにする"""
    api = Api(pictag.app.test_client())
    api.load(make_images(tmp_path / "imgs" / "proj", {f"r{i:02}.png": (100, 100) for i in range(SAMPLE_COUNT + 2)}))
    for i in range(SAMPLE_COUNT):
        write_sample(api, f"r{i:02}.png", f"pose{i}")
    api.save()
    return api


@pytest.fixture
def comfyui_mode(comfy, monkeypatch):
    """--qwen で起動したことにする（宛先は偽の ComfyUI）"""
    monkeypatch.setitem(pictag.app.config, "COMFYUI_URL", comfy.url)


@pytest.fixture
def muse():
    fake = FakeMuse(ANSWER)
    yield fake
    fake.close()


@pytest.fixture
def muse_mode(muse, monkeypatch):
    """--museで起動したことにする（宛先は偽のmuse）"""
    monkeypatch.setitem(pictag.app.config, "MUSE_URL", muse.url)


def open_project(page):
    page.goto(page.base_url)
    page.select_option("#projectSelect", "proj")
    expect(page.locator("#gridBody tr")).to_have_count(SAMPLE_COUNT + 2)


def open_side(page):
    """右端の列（hint_by_qwen・preview・preview_lst）を開く（最初は「hint ▶」の幅に畳んである）"""
    page.locator("#gridHead th.side-folded .fold-side").click()
    expect(page.locator("#gridHead th.side-folded")).to_have_count(0)


def row(page, name):
    return page.locator(f'#gridBody tr[data-name="{name}"]')


def rewriter(page, name):
    """🔄: 同じマークの行（単語①と複数★の両方 → 単語①だけ・複数★だけを同じ数ずつ → 単語① → 複数★ → 排他A）を先に、
    足りなければランダムに、合わせて32行から見本にし、答えで欄を上書きする"""
    return row(page, name).locator('.draft-btn[data-mode="mark_overwrite"]')


def dice(page, name):
    """🎲: ほかの行からランダムに32行を選んで見本にし、答えで欄を上書きする"""
    return row(page, name).locator('.draft-btn[data-mode="random_overwrite"]')


def memo(page, name):
    """📝: 🔄と同じく見本を選び、答えをhint_by_qwenに入れるだけ（欄は変えない）"""
    return row(page, name).locator('.draft-btn[data-mode="mark_draft"]')


def coin(page, name):
    """🪙: 🎲と同じく見本を選び、答えをhint_by_qwenに入れるだけ（欄は変えない）"""
    return row(page, name).locator('.draft-btn[data-mode="random_draft"]')


MODES = ["mark_overwrite", "random_overwrite", "mark_draft", "random_draft"]  # 🔄・🎲・📝・🪙


def side_view(page, view):
    """右端の列の見出しの、出すものを切り替えるボタン（hint_by_qwen・preview・preview_lst）"""
    return page.locator(f'#gridHead .side-view[data-view="{view}"]')


def side_field(page, name):
    """その行の、右端の列の欄（読むだけ）"""
    return row(page, name).locator("td.hint textarea")


def apply_button(page, name):
    """その行の、右端の列の欄の1行上の←apply（hint_by_qwen・preview_lst）"""
    return row(page, name).locator("td.hint .apply-btn")


def head_button(page, mode):
    """ツールバー2段目の、選んだ行に上から1行ずつ頼むボタン（📍の右）"""
    return page.locator(f'#draftBatch button[data-mode="{mode}"]')


def select(page, *names):
    """行を選ぶ（上の1行のトークン数のクリック。2行目からはCtrlで足す）"""
    for n, name in enumerate(names):
        row(page, name).locator("td.thumb .tokens").click(modifiers=["Control"] if n else [])


def test_draft_buttons_sit_right_of_the_tokens_above_the_thumbnail(page, project, comfyui_mode):
    # tokenと下書きの列は無く、サムネイルの欄の上の1行に「トークン数/上限 | 🔄🎲📝🪙」（ボタンは横に並べる）。空いた幅（tokenの56pxと
    # 下書きの列の28px）は、girlからelseまでの畳んでいない列に等分する（1行がサムネイルより広い分は、サムネイルの欄が使う）
    open_project(page)
    open_side(page)  # 右端の列を開く（畳んでいると、残りの幅も段落の列へ配るため）
    head = page.locator("#gridHead th")
    expect(head.nth(0)).to_contain_text("サムネイル")
    expect(head.nth(1)).to_have_text("マーク")
    expect(page.locator("td.meta, td.draft, th.draft-head")).to_have_count(0)
    expect(rewriter(page, ASK)).to_have_text("🔄")
    expect(dice(page, ASK)).to_have_text("🎲")
    expect(memo(page, ASK)).to_have_text("📝")
    expect(coin(page, ASK)).to_have_text("🪙")
    expect(row(page, ASK).locator(".draft-btn")).to_have_count(4)
    line = row(page, ASK).locator("td.thumb .thumb-line")
    expect(line.locator(".tokens")).to_have_text(re.compile(r"^\d+/507$"))
    expect(line.locator(".thumb-sep")).to_have_text("|")
    boxes = [line.locator(".tokens").bounding_box(), line.locator(".thumb-sep").bounding_box(),
             *(button(page, ASK).bounding_box() for button in (rewriter, dice, memo, coin))]
    for left, right in pairwise(boxes):  # 左からトークン数・|・🔄・🎲・📝・🪙を1行に
        assert right["x"] >= left["x"] + left["width"] - 0.5
        assert abs(right["y"] + right["height"] / 2 - (left["y"] + left["height"] / 2)) <= 3
    img = row(page, ASK).locator("td.thumb img").bounding_box()
    assert max(b["y"] + b["height"] for b in boxes) <= img["y"] + 0.5  # サムネイルの上
    width = "el => el.getBoundingClientRect().width"
    thumb = row(page, ASK).locator("td.thumb").evaluate(width)
    girl, guy = (row(page, ASK).locator(f'td.cell[data-section="{s}"]').evaluate(width) for s in ("girl", "guy"))
    assert abs(girl - guy) <= 1
    assert abs((girl - 220) + (guy - 220) + (thumb - (img["width"] + 13)) - (56 + 28)) <= 2  # actionは縮めない（100%）ので、actionの分は無い
    expect(dice(page, LAST)).to_be_enabled()  # ほかのキャプションのある行は31行


def test_a_line_wider_than_the_thumbnail_takes_its_overflow_from_the_spare(page, project, comfyui_mode):
    # pictureを畳んだまま開くと、サムネイルは既定の96pxで、上の1行（トークン数/上限 | 🔄🎲📝🪙）の方が広い。サムネイルの欄は
    # 1行の幅に広がり、空いた幅（56 + 28px）からその分を引いた残りを、girlからelseまでの畳んでいない列に等分する（actionは、
    # pictureが測れていないので220px）
    open_project(page)
    page.locator('#gridHead th[data-section="picture"] .fold-section').click()  # 畳んだ列はブラウザに覚える
    open_project(page)
    open_side(page)
    width = "el => el.getBoundingClientRect().width"
    img, line, thumb = (row(page, ASK).locator(s).evaluate(width) for s in ("td.thumb img", "td.thumb .thumb-line", "td.thumb"))
    assert img == 96 and line > img + 20  # 1行の方が広い
    assert abs(thumb - (line + 13)) <= 1  # サムネイルの欄は1行の幅（と左右の余白・枠線）
    girl, guy = (row(page, ASK).locator(f'td.cell[data-section="{s}"]').evaluate(width) for s in ("girl", "guy"))
    action = row(page, ASK).locator('td.cell[data-section="action"]').evaluate(width)
    assert abs(action - 220) <= 0.5
    assert abs(girl - guy) <= 1
    assert abs((girl - 220) + (guy - 220) + (thumb - (img + 13)) - (56 + 28)) <= 2


def test_buttons_fill_up_with_public_samples_when_short(page, project, comfyui_mode):
    # 選んだ32行のうち8行を見本に、残りの行からよく使う語句を渡す。見本（8行）が足りなくても押せる。
    # 足りない分は公開の例（映画の場面）で補う（titleと、押したあとの知らせに出す）
    open_project(page)
    expect(rewriter(page, ASK)).to_have_attribute("title", re.compile("32行を選び、8行を見本に、残りの行からよく使う語句を渡す"))
    expect(rewriter(page, ASK)).to_have_attribute("title", re.compile("単語①と複数★の両方"))
    expect(dice(page, ASK)).to_have_attribute("title", re.compile("ほかの行からランダムに32行を選び"))
    expect(rewriter(page, ASK)).not_to_have_attribute("title", re.compile("公開の例"))  # 見本にできるほかの行が32行
    keep_samples(project, 1)  # 見本にできる行をr00だけにする
    open_project(page)
    expect(rewriter(page, ASK)).to_be_enabled()
    expect(rewriter(page, ASK)).to_have_attribute("title", re.compile("が1行なので、公開の例（映画の場面）を7行足す"))
    expect(coin(page, "r00.png")).to_have_attribute("title", re.compile("が0行なので、公開の例（映画の場面）を8行足す"))  # 自分の行は見本にしない
    rewriter(page, ASK).click()
    # 知らせには公開の例の数だけを添える（答えの見える所・preview_lstの案内は出さない）
    expect(page.locator("#status")).to_have_text(re.compile(r"を上書きしました（見本のうち7行は公開の例）$"))


def test_draft_buttons_are_redrawn_when_a_caption_changes(page, project, comfyui_mode):
    # ほかの行のキャプションが変わると、見本にできる行の数も変わるので、上の1行の🔄🎲📝🪙を描き直す（titleの、公開の例で補う行の数）
    keep_samples(project, 1)
    open_project(page)
    expect(rewriter(page, ASK)).to_have_attribute("title", re.compile("公開の例（映画の場面）を7行足す"))  # 見本にできるのはr00の1行
    action = row(page, "r00.png").locator('td.cell[data-section="action"]')
    action.click()
    action.locator('textarea[data-key=""]').fill("girl waves.")  # actionが2行以下の行は見本にしない
    page.evaluate("document.activeElement.blur()")
    for button in (rewriter, dice, memo, coin):
        expect(button(page, ASK)).to_have_attribute("title", re.compile("公開の例（映画の場面）を8行足す"))


def test_buttons_count_only_rows_with_enough_action(page, project, comfyui_mode):
    # actionの行（空行を除く）が2行以下の行は見本にしないので、titleの数にも入れない（見本の行9行のうち、r01が2行だけ）
    keep_samples(project, 9)
    project.write(project.row_index("r01.png"), "arms up.\nhead tilted.", section="action")
    project.save()
    open_project(page)
    expect(rewriter(page, ASK)).not_to_have_attribute("title", re.compile("公開の例"))  # 見本にできる行が8行
    project.write(project.row_index("r02.png"), "", section="action")
    project.save()
    open_project(page)
    expect(rewriter(page, ASK)).to_have_attribute(
        "title", re.compile(r"見本にできる行（actionが3行以上）が7行なので、公開の例（映画の場面）を1行足す"))


def test_dice_overwrites_with_samples_from_the_whole_project(page, project, comfyui_mode, comfy, monkeypatch):
    write_sample(project, SPARE, f"pose{SAMPLE_COUNT + 1}")
    project.save()
    monkeypatch.setattr(random, "sample", lambda population, k: list(population)[:k])  # 選ぶ順を表の並びにする
    open_project(page)
    dice(page, "r05.png").click()
    # 🎲も答えで欄を上書きする（書いてあったlooksとactionも、答えで置き換わる）
    expect(girl_lines(page, "r05.png")).to_have_text(["looks: standing", "clothes: red dress"])
    expect(row(page, "r05.png").locator('td.cell[data-section="action"] .ln')).to_have_text(["girl waves."])
    assert f"looks: pose{SAMPLE_COUNT + 1}" in comfy.prompts[0]["prompt"]["tg"]["inputs"]["prompt"]  # 下の行も選び、見本に入る


@pytest.mark.parametrize("button", [memo, coin])
def test_draft_only_buttons_keep_the_fields_and_apply_puts_the_answer_in(page, project, comfyui_mode, button):
    # 📝・🪙: 答えを右端の列のhint_by_qwenに入れるだけで、欄は変えない。hint_by_qwenの欄の1行上の←applyを0.7秒長押しすると、
    # 🔄と同じく答えで欄を上書きする（短く押すと説明だけ）。答えの無い行には出さない
    project.write(project.row_index(ASK), "looks: sitting")
    project.save()
    open_project(page)
    button(page, ASK).click()
    expect(page.locator("#status")).to_have_text(
        f"{ASK}の答えをhint_by_qwenに入れました（欄は変えていません。hint_by_qwenの←applyで欄に入れます）")
    expect(page.locator("#status")).to_have_class("ok")
    expect(girl_lines(page, ASK)).to_have_text(["looks: sitting"])
    expect(row(page, ASK).locator('td.cell[data-section="action"] .ln:not(.empty)')).to_have_count(0)

    open_side(page)
    expect(side_view(page, "hint_by_qwen")).to_have_class(re.compile(r"\bon\b"))  # 右端の列は、最初はhint_by_qwen
    expect(side_field(page, ASK)).to_have_value(ANSWER)
    expect(row(page, LAST).locator("td.hint *")).to_have_count(0)  # 答えの無い行は空（←applyも出さない）
    apply = apply_button(page, ASK)
    expect(apply).to_have_text("←apply")
    expect(apply).to_have_attribute("title", re.compile("^0.7秒長押しで、hint_by_qwenの答えで、この行の欄を上書きする"))
    top, field = apply.bounding_box(), side_field(page, ASK).bounding_box()
    assert top["y"] + top["height"] <= field["y"] + 0.5 and abs(top["x"] - field["x"]) <= 2  # 欄の1行上の左
    apply.click()
    expect(page.locator("#status")).to_have_text("0.7秒長押しすると、hint_by_qwenの答えで、この行の欄を上書きします")
    expect(girl_lines(page, ASK)).to_have_text(["looks: sitting"])
    hold(page, apply_button(page, ASK))
    expect(girl_lines(page, ASK)).to_have_text(["looks: standing", "clothes: red dress"])
    expect(row(page, ASK).locator('td.cell[data-section="action"] .ln')).to_have_text(["girl waves."])
    expect(page.locator("#status")).to_have_text(
        f"{ASK}のpicture・action・girlを、hint_by_qwenの答えで上書きしました")
    expect(page.locator("#saveButton")).to_have_text("保存 *")


def test_preview_lst_keeps_the_fields_before_an_overwrite_and_apply_swaps_them(page, project, comfyui_mode):
    # 🔄で欄が変わると、変わる前の入力をpreview_lstに残す（キャプションの形。1つだけ）。preview_lstの←applyを0.7秒長押しすると、
    # その入力に戻し、戻す前の入力がpreview_lstに入る（押すたびに入れ替わる）
    project.write(project.row_index(ASK), "looks: sitting")
    project.save()
    before = row_of(project, ASK)["caption"]
    open_project(page)
    open_side(page)
    side_view(page, "preview_lst").click()
    expect(side_view(page, "preview_lst")).to_have_attribute("title", re.compile("^🔄🎲か←applyで欄が変わる前の入力"))
    expect(row(page, ASK).locator("td.hint *")).to_have_count(0)  # まだ上書きしていない
    rewriter(page, ASK).click()
    expect(girl_lines(page, ASK)).to_have_text(["looks: standing", "clothes: red dress"])
    expect(side_field(page, ASK)).to_have_value(before)
    after = row_of(project, ASK)["caption"]
    expect(apply_button(page, ASK)).to_have_attribute("title", re.compile("^0.7秒長押しで、この行の欄をpreview_lstの入力に戻す"))
    hold(page, apply_button(page, ASK))
    expect(girl_lines(page, ASK)).to_have_text(["looks: sitting"])
    expect(side_field(page, ASK)).to_have_value(after)
    expect(page.locator("#status")).to_have_text(
        f"{ASK}のpicture・action・girlを、preview_lstの入力に戻しました")
    hold(page, apply_button(page, ASK))
    expect(girl_lines(page, ASK)).to_have_text(["looks: standing", "clothes: red dress"])
    expect(side_field(page, ASK)).to_have_value(before)


def test_preview_lst_of_an_empty_row_has_apply_to_bring_it_back(page, project, comfyui_mode):
    # 空の行を🔄で上書きすると、preview_lstは空の欄と←apply（0.7秒長押しで空に戻す）
    open_project(page)
    open_side(page)
    side_view(page, "preview_lst").click()
    rewriter(page, SPARE).click()
    expect(girl_lines(page, SPARE)).to_have_text(["looks: standing", "clothes: red dress"])
    expect(side_field(page, SPARE)).to_have_value("")
    hold(page, apply_button(page, SPARE))
    expect(filled_lines(page, SPARE)).to_have_count(0)
    expect(side_field(page, SPARE)).not_to_have_value("")  # 戻す前の入力がpreview_lstに入る


def test_side_view_buttons_are_hint_by_qwen_preview_and_preview_lst(page, project, comfyui_mode):
    # qwen版・muse版の右端の列: 見出しのhint_by_qwen・preview・preview_lstで中身を切り替える（hintは無い。どれを出すかは
    # プロジェクトごとに覚える）。previewは書き出すキャプションで、←applyは無い
    open_project(page)
    open_side(page)
    buttons = page.locator("#gridHead .side-view")
    expect(buttons).to_have_text(["hint_by_qwen", "preview", "preview_lst"])
    side_view(page, "preview").click()
    expect(side_view(page, "preview")).to_have_class(re.compile(r"\bon\b"))
    expect(side_field(page, "r00.png")).to_have_value(row_of(project, "r00.png")["caption"])
    expect(row(page, "r00.png").locator("td.hint .apply-btn")).to_have_count(0)
    open_project(page)  # 開き直してもpreviewのまま
    expect(side_view(page, "preview")).to_have_class(re.compile(r"\bon\b"))


def below_head(page, name):
    """行の上端の、列の見出しの下端からの距離"""
    head = page.evaluate("() => $('gridHead').querySelector('th').getBoundingClientRect().bottom")
    return row(page, name).evaluate("tr => tr.getBoundingClientRect().top") - head


def test_switching_side_views_keeps_the_first_whole_row_where_it_was(page, project, comfyui_mode, tool):
    # hint_by_qwen・preview・preview_lstは行ごとに高さが違う。切り替えても、見えていた最初の行（上が切れていない行）を押す前と
    # 同じ位置に見せる
    answers = tool.data_work_target / "qwen"
    answers.mkdir(exist_ok=True)
    for i in range(8):  # 答えは長く（行が高い）、previewは短く、preview_lstはまだ無いので空（行が低い）
        (answers / f"r{i:02}.txt").write_text("\n".join(f"line {j}" for j in range(60)), encoding="utf-8")
    open_project(page)
    open_side(page)
    page.evaluate("y => { $('imagesView').scrollTop += y; }", below_head(page, "r03.png") - 30)  # r03を見出しの30px下に
    assert abs(below_head(page, "r03.png") - 30) <= 1
    for view in ["preview", "preview_lst", "hint_by_qwen"]:  # 行き来しても同じ
        side_view(page, view).click()
        expect(side_view(page, view)).to_have_class(re.compile(r"\bon\b"))
        assert abs(below_head(page, "r03.png") - 30) <= 2, view  # 押す前と同じ、見出しの30px下


LONG_LINE = "looks: " + ", ".join(f"long phrase number {i}" for i in range(40))


def test_side_fields_do_not_wrap_and_scroll_sideways(page, project, comfyui_mode, comfy):
    # 右端の列（hint_by_qwen・preview・preview_lst）の欄は折り返さない。長い行は横にスクロールして見る（列は広げない。縦は
    # 全部の行が見える）
    project.write(project.row_index(ASK), LONG_LINE)
    project.save()
    comfy.answer = f"girl:\n  - {LONG_LINE}\n  - clothes: red dress"
    open_project(page)
    open_side(page)
    width = row(page, ASK).locator("td.hint").evaluate("el => el.getBoundingClientRect().width")
    rewriter(page, ASK).click()  # 答え（hint_by_qwen）と、変わる前の入力（preview_lst）にも長い行
    expect(girl_lines(page, ASK)).to_have_text([LONG_LINE, "clothes: red dress"])
    for view in ["hint_by_qwen", "preview", "preview_lst"]:
        side_view(page, view).click()
        field = side_field(page, ASK)
        expect(field).to_have_attribute("wrap", "off")
        assert field.evaluate("el => el.scrollWidth > el.clientWidth + 100"), view  # 折り返さず、横にはみ出す
        assert field.evaluate("el => el.scrollHeight <= el.clientHeight + 1"), view  # 縦は全部の行が見える
        assert abs(row(page, ASK).locator("td.hint").evaluate("el => el.getBoundingClientRect().width") - width) <= 1, view


def test_apply_waits_while_the_row_is_written(page, project, comfyui_mode):
    # その行をQwen・museが書いている間は、←applyを押せない（答えが来たときに、入れたものを上書きしてしまうので）
    held = []
    open_project(page)
    memo(page, ASK).click()
    expect(page.locator("#status")).to_contain_text("hint_by_qwenに入れました")
    open_side(page)
    expect(apply_button(page, ASK)).to_be_enabled()
    page.route("**/draft_fill", lambda route: held.append(route))  # 答えが返るまでを止めておく
    rewriter(page, ASK).click()
    expect(apply_button(page, ASK)).to_be_disabled()
    held[0].continue_()
    expect(girl_lines(page, ASK)).to_have_text(["looks: standing", "clothes: red dress"])
    expect(apply_button(page, ASK)).to_be_enabled()


def test_muse_uses_the_same_buttons_and_names_the_answer_hint_by_muse(page, project, muse_mode, muse):
    # --museでは、同じ🔄🎲📝🪙がmuseに頼む。見出し・ボタン・知らせはmuseと書き、答えの列の名前はhint_by_muse
    open_project(page)
    expect(page.locator("#gridHead th.thumb-head")).to_have_attribute("title", re.compile("🔄🎲📝🪙: museに下書きを頼む"))
    expect(rewriter(page, ASK)).to_have_attribute("title", re.compile("^museで、この行の"))
    rewriter(page, ASK).click()
    expect(girl_lines(page, ASK)).to_have_text(["looks: standing", "clothes: red dress"])
    expect(page.locator("#status")).to_have_text(re.compile(rf"^{re.escape(ASK)}の[^（]+を上書きしました$"))  # 答えの見える所は添えない
    open_side(page)
    side = side_view(page, "hint_by_qwen")
    expect(side).to_have_text("hint_by_muse")
    expect(side).to_have_attribute("title", re.compile("^museが返した文面"))
    expect(side_field(page, ASK)).to_have_value(ANSWER)
    expect(apply_button(page, ASK)).to_have_attribute("title", re.compile("^0.7秒長押しで、hint_by_museの答えで"))
    memo(page, SPARE).click()
    expect(page.locator("#status")).to_have_text(
        f"{SPARE}の答えをhint_by_museに入れました（欄は変えていません。hint_by_museの←applyで欄に入れます）")
    assert len(muse.requests) == 2


def test_rewriter_overwrites_fields_that_have_input(page, project, comfyui_mode):
    # 🔄は入力のある欄もQwenの答えで置き換える
    project.write(project.row_index(ASK), "looks: sitting")
    project.write(project.row_index(ASK), "girl sits.", section="action")
    project.save()
    open_project(page)
    expect(rewriter(page, ASK)).to_have_attribute("title", re.compile("上書き"))
    rewriter(page, ASK).click()
    girl = row(page, ASK).locator('td.cell[data-section="girl"] .ln:not(.empty)')
    expect(girl).to_have_text(["looks: standing", "clothes: red dress"])
    expect(row(page, ASK).locator('td.cell[data-section="action"] .ln')).to_have_text(["girl waves."])
    expect(page.locator("#status")).to_have_class("ok")
    expect(page.locator("#status")).to_contain_text("上書き")


def test_without_the_qwen_option_there_are_no_draft_buttons(page, project):
    open_project(page)
    expect(page.locator("#gridBody .draft-btn, #gridBody .thumb-sep")).to_have_count(0)  # 上の1行はトークン数だけ
    open_side(page)
    expect(page.locator("#gridHead .side-view")).to_have_count(0)  # 右端の列は preview の文字だけ（今と同じ）
    expect(page.locator("#gridHead th.hint-head .side-name")).to_have_text("preview")
    expect(page.locator("#draftBatch")).to_be_hidden()  # 📍の右の、選んだ行に頼むボタンも無い


def test_rename_waits_until_the_draft_is_written(page, project, comfyui_mode):
    # Qwen が書いている間は改名しない（答えを data_work/<名前>/qwen/ に書くため）
    held = []
    page.route("**/draft_fill", lambda route: held.append(route))  # 答えが返るまでを止めておく
    open_project(page)
    rewriter(page, ASK).click()
    expect(page.locator("#status")).to_have_text(f"{ASK}をQwenが書いています…")
    page.click("#renameProjectButton")
    expect(page.locator("#status")).to_have_text("Qwenが書き終わってから改名してください")
    expect(page.locator("#renameDialog")).to_be_hidden()
    held[0].continue_()
    girl = row(page, ASK).locator('td.cell[data-section="girl"] .ln:not(.empty)')
    expect(girl).to_have_text(["looks: standing", "clothes: red dress"])


ANSWER3 = ("picture:\n  - place: hilltop\n\naction:\n  - girl waves.\n  - girl smiles.\n  - girl sits.\n\n"
           "girl:\n  - looks: standing")


def test_head_buttons_sit_right_of_the_pin_with_stop_and_clear_at_the_right_end(page, project, comfyui_mode):
    # 📍・💯の右に🔄・🎲・📝・🪙を横に並べ、その右に⏹、右端に🧹。行を選んでいないときは押せない（⏹は頼んでいる間だけ押せる）
    open_project(page)
    buttons = page.locator("#draftBatch button")
    expect(buttons).to_have_text(["🔄", "🎲", "📝", "🪙", "⏹", "🧹"])
    jump = page.locator("#tokenJumpButton").bounding_box()
    boxes = [buttons.nth(i).bounding_box() for i in range(6)]
    assert boxes[0]["x"] >= jump["x"] + jump["width"]
    assert all(b["x"] >= a["x"] + a["width"] and abs(b["y"] - a["y"]) < 1 for a, b in pairwise(boxes))  # 横に1列
    for i in range(6):
        expect(buttons.nth(i)).to_be_disabled()
    select(page, ASK)
    for mode in MODES:
        expect(head_button(page, mode)).to_be_enabled()
    expect(page.locator("#draftStopButton")).to_be_disabled()
    expect(page.locator("#clearRowsButton")).to_be_enabled()


def test_head_buttons_fill_the_selected_rows_one_by_one_from_the_top(page, project, comfyui_mode, comfy):
    # 選んだ行に上から1行ずつ、行のボタンと同じ処理で頼む。1行ごとに見本を選び直すので、2行目の見本には、
    # 1行目に入れた行（actionが3行になった）も入る（同じ★の行なので、見本に先に選ぶ）。ボタンの下に進み（終わると
    # (終了：今/全部)）と、今選んでいる行（頼む行/選んだ行）
    comfy.answer = ANSWER3
    project.post("/set_marks", {"rows": [project.row_index(ASK), project.row_index(SPARE)], "mark": 0, "on": True})
    project.save()
    open_project(page)
    select(page, SPARE, ASK)  # 選んだ順ではなく、表の上から
    head_button(page, "mark_overwrite").click()
    expect(page.locator("#status")).to_have_text("Qwen: 選んだ2行を書き終えました")
    expect(page.locator("#draftProgress")).to_have_text("(終了：2/2) 2/2")
    expect(row(page, SPARE).locator('td.cell[data-section="action"] .ln')).to_have_text(
        ["girl sits.", "girl smiles.", "girl waves."])
    names = [re.search(rb'filename="proj_(r\d+)\.jpg"', body).group(1).decode() for body in comfy.uploads]
    assert names == [ASK.removesuffix(".png"), SPARE.removesuffix(".png")]
    first, second = (comfy.prompts[i]["prompt"]["tg"]["inputs"]["prompt"] for i in (0, 2))  # それぞれの1段目
    assert "place: hilltop" not in first and "place: hilltop" in second


def test_stop_ends_after_the_current_row_and_an_error_stops_too(page, project, comfyui_mode, comfy):
    # ⏹: 頼んでいる行が終わったところで止める（その行は入り、次の行からは頼まない）。進みは止めた所のまま
    held = []
    page.route("**/draft_fill", lambda route: held.append(route))  # 答えが返るまでを止めておく
    open_project(page)
    select(page, "r03.png", "r05.png", ASK)
    head_button(page, "random_overwrite").click()
    expect(page.locator("#draftProgress")).to_have_text("(実行中：1/3) 3/3")
    for mode in MODES:
        expect(head_button(page, mode)).to_be_disabled()  # 頼んでいる間は⏹だけ押せる
    expect(page.locator("#clearRowsButton")).to_be_disabled()
    page.locator("#draftStopButton").click()
    held[0].continue_()
    expect(page.locator("#status")).to_have_text("Qwen: 3行のうち1行で止めました")
    expect(page.locator("#draftProgress")).to_have_text("(終了：1/3) 3/3")
    assert len(held) == 1
    page.unroute("**/draft_fill")

    # エラーが出たら、そこで止める（帯にエラー。進みはその行のまま）
    comfy.status = "error"
    head_button(page, "mark_draft").click()
    expect(page.locator("#status")).to_contain_text("out of memory")
    expect(page.locator("#draftProgress")).to_have_text("(終了：1/3) 3/3")
    expect(head_button(page, "mark_draft")).to_be_enabled()  # 終わった
    assert len(comfy.uploads) == 2  # 止めた1行と、エラーの1行


def test_progress_stays_beside_the_rows_selected_while_running(page, project, comfyui_mode, trash):
    # ボタンの下: 頼んでいる間は(実行中：今/全部)、終わると(終了：今/全部)で、次に押すまで残す。その右に、今選んでいる行の
    # 頼む行（表示中で削除済みでない行）/選んだ行（選んでいないときは出さない）。頼んでいる間に行を選び直したり、
    # マークを付けたりしても、進みは消えない
    project.post("/delete_images", {"names": ["r07.png"]})  # 削除済みの行
    project.save()
    held = []
    page.route("**/draft_fill", lambda route: route.continue_() if held else held.append(route))  # 1行目の答えだけ止めておく
    open_project(page)
    page.check("#showDead")
    progress = page.locator("#draftProgress")
    expect(progress).to_have_text("")
    select(page, "r03.png", "r05.png")
    expect(progress).to_have_text("2/2")
    head_button(page, "mark_overwrite").click()
    expect(progress).to_have_text("(実行中：1/2) 2/2")
    select(page, "r06.png", "r07.png", "r08.png")
    expect(progress).to_have_text("(実行中：1/2) 2/3")  # 削除済みの r07 は頼まない
    row(page, "r06.png").locator('td.marks .mark-btn[data-kind="one"][data-mark="0"]').click()  # ほかの作業
    expect(row(page, "r08.png").locator('td.marks .mark-btn.on[data-kind="one"][data-mark="0"]')).to_have_count(1)
    expect(progress).to_have_text("(実行中：1/2) 2/3")
    held[0].continue_()
    expect(page.locator("#status")).to_have_text("Qwen: 選んだ2行を書き終えました")
    expect(progress).to_have_text("(終了：2/2) 2/3")
    select(page, "r04.png")
    expect(progress).to_have_text("(終了：2/2) 1/1")
    select(page, "r04.png")  # もう一度押すと、選んでいない
    expect(progress).to_have_text("(終了：2/2)")


def hold(page, button):
    """0.7秒長押し（押している間はボタンの中で帯が伸び、満タンで実行）"""
    button.hover()
    page.mouse.down()
    page.wait_for_timeout(1300)
    page.mouse.up()


def filled_lines(page, name):
    """その行の、入力のある欄の行（全部の段落）"""
    return row(page, name).locator("td.cell .ln:not(.empty)")


def girl_lines(page, name):
    """その行の、girlの欄の入力のある行"""
    return row(page, name).locator('td.cell[data-section="girl"] .ln:not(.empty)')


def test_clear_button_clears_the_selected_rows_on_a_long_press_and_keeps_the_marks(page, project, comfyui_mode, trash):
    # ⏹の右の🧹: 0.7秒長押しで、選んだ行（表示中。削除済みは除く）のキャプションを、全部の段落で消す。マークは残す。
    # 短く押すと説明だけ
    index = {r["サムネイル"]: r["index"] for r in project.rows()}
    project.post("/set_mark", {"rows": [index["r03.png"]], "mark": 0})
    project.post("/delete_images", {"names": ["r07.png"]})  # 削除済みの行
    project.save()
    open_project(page)
    page.check("#showDead")
    select(page, "r03.png", "r05.png", "r07.png")
    button = page.locator("#clearRowsButton")
    button.click()
    expect(page.locator("#status")).to_have_text("0.7秒長押しすると、選んだ行のキャプションを消します（マークは残ります）")
    expect(girl_lines(page, "r03.png")).to_have_text(["looks: pose3"])  # 短く押しただけでは消えない
    hold(page, button)
    expect(page.locator("#status")).to_have_text("選んだ2行のキャプションを消しました（マークは残しています）")
    expect(filled_lines(page, "r03.png")).to_have_count(0)
    expect(filled_lines(page, "r05.png")).to_have_count(0)
    expect(girl_lines(page, "r07.png")).to_have_text(["looks: pose7"])  # 削除済みの行は消さない
    expect(girl_lines(page, "r04.png")).to_have_text(["looks: pose4"])  # 選んでいない行はそのまま
    expect(row(page, "r03.png").locator('td.marks .mark-btn.on[data-kind="one"][data-mark="0"]')).to_have_count(1)


def test_clear_button_waits_until_the_draft_is_written(page, project, comfyui_mode):
    # Qwen・museが書いている間は消さない（答えが来たときに、消した行へ入れてしまうので）
    held = []
    page.route("**/draft_fill", lambda route: held.append(route))  # 答えが返るまでを止めておく
    open_project(page)
    rewriter(page, ASK).click()
    expect(page.locator("#status")).to_have_text(f"{ASK}をQwenが書いています…")
    select(page, "r03.png")
    hold(page, page.locator("#clearRowsButton"))
    expect(page.locator("#status")).to_have_text("Qwenが書き終わってから消してください")
    expect(girl_lines(page, "r03.png")).to_have_text(["looks: pose3"])
    held[0].continue_()
    expect(row(page, ASK).locator('td.cell[data-section="girl"] .ln:not(.empty)')).to_have_text(
        ["looks: standing", "clothes: red dress"])
